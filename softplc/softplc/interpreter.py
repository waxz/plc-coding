"""Runs sclang's statement trees: SCL as written, and LAD after sclang/lad2scl.py.

Names, as in TIA: #local (temps, parameters, the instance's members), "Global" (a DB, a PLC tag, a block),
a plain word (an instruction such as MIN or TON, a constant, or a DB member in a DB's start values).
Calls: FCs, FBs with their instance (a DB or a multi-instance), system instructions from the registry.
"""
import re
from .instructions.control import NO_REFERENCE, READ_OUTSIDE, WRITE_OUTSIDE, LocalErrors, asks_for_error, handles_errors
from .values import INTEGERS, NANOSECONDS, REALS, Array, Fault, Opaque, Reference, Struct, Unsupported, coerce, copied, plain


class _Exit(Exception):
    pass


class _Continue(Exception):
    pass


class _Return(Exception):
    pass


class _Goto(Fault):
    """On its way out to the statements that have the label; a Fault for a label that is nowhere outside."""

    def __init__(self, label, line):
        super().__init__(f"GOTO {label} (line {line}): no such label here or around it")
        self.label = label


LOOP_LIMIT = 1_000_000  # an endless loop would trip the CPU's cycle watchdog; here it stops the run


class Frame:
    """What #names mean while one block runs."""

    def __init__(self, block, instance=None, local=None, words=None):
        self.block, self.instance = block, instance
        self.local = local or Struct()
        self.words = words  # a DB's members as plain words (its start values)
        self.errors = LocalErrors() if block is not None and handles_errors(block) else None  # GET_ERR_ID

    def find(self, name):
        for holder in (self.local, self.instance):
            if holder is not None and holder.has(name):
                return holder
        return None


class Place:
    """A variable: get(), set(value)."""

    def __init__(self, get, set_, type_=None):
        self.get, self.set, self.type = get, set_, type_


def member_place(struct, name):
    return Place(lambda: struct.get(name), lambda v: struct.set(name, v), struct.types.get(name.upper()))


PEEKS = {"PEEK": "Byte", "PEEK_BOOL": "Bool", "PEEK_WORD": "Word", "PEEK_DWORD": "DWord", "PEEK_LWORD": "LWord"}
ABSOLUTE = re.compile(r"DB([XBWDL])(\d+)", re.I)


def index_place(array, index):
    found = Place(lambda: array.get(index), lambda v: array.set(index, v), array.element)
    found.array, found.index = array, index  # for MOVE_BLK and FILL_BLK, which go on from the element
    return found


SLICES = {"Bool": 1, "Byte": 8, "Word": 16, "DWord": 32}


def slice_place(base, kind, number, name, line):
    """x.%X3, w.%B1: bits of a number, the lowest first."""
    declared = base.type
    if isinstance(declared, tuple) and declared[0] == "named":
        declared = ALIASES.get(declared[1].upper())
    width, whole = SLICES.get(kind), INTEGERS.get(declared, (0,))[0] if isinstance(declared, str) else 0
    if declared == "Bool":
        whole = 1
    if not width or not 0 <= number < whole // width:
        raise Fault(f"{name}: a slice its data type does not have (line {line})")
    mask, shift = (1 << width) - 1, number * width

    def get():
        bits = int(base.get()) >> shift & mask
        return bool(bits) if kind == "Bool" else bits

    def set_(value):
        every = int(base.get()) & ((1 << whole) - 1)
        base.set(coerce(every & ~(mask << shift) | (int(value) & mask) << shift, declared))
    return Place(get, set_, kind)


class Interpreter:
    def __init__(self, cpu):
        self.cpu = cpu
        self.profile = cpu.profiler
        self.watch = cpu.sanitizer  # None, or what every check reports to
        self.meter = cpu.meter  # None, or the CPU type's time (timing.py)
        self.types = {}  # id of an expression -> its type: only the sanitizer asks for them again and again

    # ---- what the sanitizer knows of temporaries and outputs ----
    def read_unset(self, node, frame):
        unset = getattr(frame.local, "unset", None)
        if unset and node[0] == "ref" and node[1][1].upper() in unset and node[1][0] != "quoted":
            name, section = node[1][1], frame.local.sections[node[1][1].upper()]
            what = "temporary" if section == "VAR_TEMP" else "output"
            self.watch.report("unset", f"#{name} is read before anything wrote it in this call: a {what} of an FC or OB "
                              "holds what was in that memory" if what == "output" else
                              f"#{name} is read before anything wrote it in this call: a temporary keeps nothing", name)
            unset.discard(name.upper())

    @staticmethod
    def wrote(node, frame):
        unset = getattr(frame.local, "unset", None)
        if unset and node[0] == "ref":
            unset.discard(node[1][1].upper())

    # ---- statements ----
    def run(self, statements, frame):
        at, jumps = 0, 0
        while at < len(statements):
            try:
                self.statement(statements[at], frame)
            except _Goto as jump:
                target = next((n for n, node in enumerate(statements)
                               if node[0] == "label" and node[1] == jump.label), None)
                if target is None:
                    raise
                jumps += 1
                if jumps > LOOP_LIMIT:
                    raise Fault("a GOTO jumped more than a million times (the cycle watchdog)") from None
                at = target
            at += 1

    def statement(self, node, frame):
        kind = node[0]
        watch = self.watch
        if watch:
            watch.at(node)
        if self.profile:
            self.profile.at(node)
        if kind == "assign":
            _, targets, operator, value, _ = node
            if frame.errors and not frame.errors.id and asks_for_error(value):
                return
            result = self.value(value, frame)
            for target in targets:
                place = self.place(target, frame, "write")
                if operator != ":=":
                    self.read_unset(target, frame)
                    result = self.binary(operator[0], place.get(), result)
                if self.meter:
                    if operator != ":=":
                        self.meter.arithmetic(result)
                    self.meter.moved(result, len(result.items) if isinstance(result, Array) else 1)
                if watch:
                    watch.stored(result, place.type, shown(target))
                self.wrote(target, frame)
                if self.profile:
                    self.profile.access(target, result, 1, frame, shown)
                place.set(copied(result, place.type))
        elif kind == "label":
            pass
        elif kind == "goto":
            raise _Goto(node[1], node[2][0])
        elif kind == "expr":
            self.value(node[1], frame)
        elif kind == "if":
            for condition, body in node[1]:
                if self.meter:
                    self.meter.moved(True)
                if self.value(condition, frame):
                    self.run(body, frame)
                    return
            self.run(node[2], frame)
        elif kind == "case":
            selector = self.value(node[1], frame)
            arms = getattr(node[3], "arms", None)
            if arms is None:
                raise Unsupported("a CASE without its labels")
            for labels, body in arms:
                if labels is None or any(self.value(low, frame) <= selector <= self.value(high, frame)
                                         for low, high in labels):
                    self.run(body, frame)
                    return
        elif kind == "for":
            _, counter, limits, body, _ = node
            place = self.place(counter, frame, "write")
            start, end = (self.value(x, frame) for x in limits[:2])
            step = self.value(limits[2], frame) if len(limits) > 2 else 1
            if step == 0:
                raise Fault("a FOR loop with step 0")
            if watch:
                watch.stored(start, place.type, shown(counter))
                self.wrote(counter, frame)
            place.set(start)
            count = 0
            while (place.get() <= end) if step > 0 else (place.get() >= end):
                try:
                    self.run(body, frame)
                except _Exit:
                    break
                except _Continue:
                    pass
                if watch:
                    watch.at(node)
                    watch.stored(place.get() + step, place.type, shown(counter))
                place.set(place.get() + step)
                if self.meter:  # the increment and the comparison with the end
                    self.meter.arithmetic(0)
                    self.meter.arithmetic(0)
                count += 1
                if count > LOOP_LIMIT:
                    raise Fault("a FOR loop ran more than a million times")
        elif kind == "while":
            repeat = getattr(node[3], "repeat", False)
            count = 0
            while True:
                if not repeat and not self.value(node[1], frame):
                    break
                try:
                    self.run(node[2], frame)
                except _Exit:
                    break
                except _Continue:
                    pass
                if repeat and self.value(node[1], frame):
                    break
                count += 1
                if count > LOOP_LIMIT:
                    raise Fault("a loop ran more than a million times (the cycle watchdog)")
        elif kind == "exit":
            raise _Exit()
        elif kind == "continue":
            raise _Continue()
        elif kind == "return":
            raise _Return()
        else:
            raise Unsupported(f"statement {kind}")

    # ---- expressions ----
    def value(self, node, frame):
        kind = node[0]
        if kind == "lit":
            _, type_, value, _ = node
            if type_ == "Null":
                return None
            if type_ == "string":
                return getattr(value, "text", "")
            if type_ == "DTL" and value is not None:
                return self.cpu.registry.dtl(value)
            if value is None or type_ == "Date_And_Time":
                raise Unsupported(f"a {type_} literal (line {node[3][0]})")
            if type_ in ("LTime_Of_Day", "LDT"):  # the literal is read in nanoseconds
                value = value / 1_000_000 if value % 1_000_000 else value // 1_000_000
            if type_ in NANOSECONDS and value != int(value):
                raise Unsupported(f"a {type_} literal with less than a millisecond (line {node[3][0]})")
            return value
        if kind == "ref":
            if self.watch:
                self.read_unset(node, frame)
            found = self.reference(node, frame, want="value")
            if self.profile and not (node[2] and node[2][-1][0] == "call"):
                self.profile.access(node, found, 0, frame, shown)
            return found
        if kind == "bin":
            _, operator, a, b, _ = node
            if operator == "AND":  # SCL evaluates both sides; so does this
                left, right = self.value(a, frame), self.value(b, frame)
                if self.meter:
                    self.meter.arithmetic(left, logic=True)
                return left and right if isinstance(left, bool) else left & right
            left, right = self.value(a, frame), self.value(b, frame)
            if self.meter:
                self.meter.arithmetic(right if type(right) is float else left, logic=operator in ("OR", "XOR"))
            if self.watch:
                if operator in ("/", "MOD") and right == 0:
                    self.watch.report("division", f"{shown(a)} {operator} {shown(b)}: {shown(b)} is 0", operator)
                elif operator in ("+", "-", "*"):
                    self.watch.computed(self.binary(operator, left, right), self.known_type(node, frame), operator)
            return self.binary(operator, left, right)
        if kind == "un":
            _, operator, operand, _ = node
            value = self.value(operand, frame)
            if self.meter:
                self.meter.arithmetic(value, logic=operator == "NOT")
            if operator == "NOT":
                return (not value) if isinstance(value, bool) else ~value
            return -value if operator == "-" else value
        raise Unsupported(f"an expression the parser did not read ({node!r:.60})")

    def binary(self, operator, a, b):
        if operator == "+":
            return a + b
        if operator == "-":
            return a - b
        if operator == "*":
            return a * b
        if operator == "/":
            if b == 0:
                if isinstance(a, float) or isinstance(b, float):
                    return float("inf") if a > 0 else float("-inf") if a < 0 else float("nan")
                raise Fault("integer division by zero")
            if isinstance(a, int) and isinstance(b, int) and not isinstance(a, bool):
                quotient = abs(a) // abs(b)
                return quotient if (a >= 0) == (b >= 0) else -quotient  # toward zero, as S7
            return a / b
        if operator == "MOD":
            if b == 0:
                raise Fault("MOD by zero")
            return a - b * int(a / b)  # the sign of the dividend, as S7
        if operator == "**":
            return float(a) ** float(b)
        if operator in ("OR", "XOR", "AND"):
            if isinstance(a, bool) and isinstance(b, bool):
                return {"OR": a or b, "XOR": a != b, "AND": a and b}[operator]
            return {"OR": a | b, "XOR": a ^ b, "AND": a & b}[operator]
        if operator == "=":
            return a == b
        if operator == "<>":
            return a != b
        if operator == "<":
            return a < b
        if operator == ">":
            return a > b
        if operator == "<=":
            return a <= b
        if operator == ">=":
            return a >= b
        raise Unsupported(f"operator {operator}")

    # ---- names ----
    def place(self, node, frame, want="place"):
        """want = "write": where it is only to be written, which GET_ERR_ID tells from reading."""
        if node[0] != "ref":
            raise Fault("only a variable can be written")
        return self.reference(node, frame, want)

    def unreachable(self, frame, error, type_, want):
        """In a block that handles its own errors, what is there instead of a variable: start values, and what is
        written to it is lost."""
        frame.errors.note(WRITE_OUTSIDE if error == READ_OUTSIDE and want == "write" else error, want == "write")
        blank = self.cpu.make(type_)
        return Place(lambda: blank, lambda value: None, type_)

    def reference(self, node, frame, want):
        _, (kind, name), steps, pos = node
        cpu = self.cpu
        if kind == "quoted" and name.upper().startswith("%DB"):
            name = cpu.numbered(int(name[3:]))
        current, skip = None, 0  # a Place, or ("callable", what); the steps already taken
        if kind == "local":
            holder = frame.find(name)
            if holder is None:
                constant = frame.block.vars.get(name.upper()) if frame.block else None
                if constant is not None and constant.section == "CONSTANT" and constant.init is not None:
                    current = Place(lambda c=constant: self.value(c.init, frame), _readonly(name))
                else:
                    raise Fault(f"#{name} is not declared (line {pos[0]})")
            else:
                current = member_place(holder, name)
        elif kind == "quoted":
            current = self.global_place(name, steps)
        else:
            if frame.words is not None and frame.words.has(name):
                current = member_place(frame.words, name)
            elif frame.find(name) is not None and not (steps and steps[0][0] == "call" and cpu.registry.function(name)
                                                       and not isinstance(frame.find(name).get(name), Struct)):
                current = member_place(frame.find(name), name)  # MIN(...) stays the function beside a variable "min"
            elif steps and steps[0][0] == "call" and name.upper() == "REF":
                made, skip = self.refer(steps[0][1], frame, pos), 1
                current = Place(lambda: made, _readonly("REF(...)"), ("ref_to", made.type, False))
            elif steps and steps[0][0] == "call" and (cpu.registry.function(name) or cpu.registry.block(name)):
                current = ("instruction", name)
            elif cpu.program.block(name) or name.upper() in cpu.dbs or name.upper() in cpu.program.tags:
                current = self.global_place(name, steps)
            else:
                raise Unsupported(f"{name} (line {pos[0]}): not a variable, block or instruction the runner knows")
        if kind == "quoted" and name.upper() in cpu.dbs and steps and steps[0][0] == "member":
            found = self.absolute_place(name.upper(), steps, pos)
            if found:
                current, skip = found
        for n, step in enumerate(steps):
            if n < skip:
                continue
            if step[0] == "member":
                if isinstance(current, tuple):
                    raise Fault(f"{name}: a member of a block")
                holder = current.get()
                if n == 0 and isinstance(holder, Array) and step[1].upper() == "THIS":
                    continue  # "DB".THIS[2] of an ARRAY data block
                if isinstance(holder, Struct) and holder.kind == "system" and n + 1 < len(steps) \
                        and steps[n + 1][0] == "call" and cpu.registry.block(step[1]):
                    current = ("method", holder, step[1])  # "IEC_Timer_DB".TON(...)
                    continue
                if not isinstance(holder, Struct):
                    raise Fault(f"{name}: .{step[1]} of a value that has no members")
                current = member_place(holder, step[1])
            elif step[0] == "index":
                holder = current.get()
                indices = [self.value(i, frame) for i in step[1]]
                for i, index in enumerate(indices):
                    if not isinstance(holder, Array):
                        raise Fault(f"{name}: an index on a value that is not an array")
                    last = holder.low + len(holder.items) - 1
                    if not holder.low <= index <= last:
                        source = step[1][i]
                        by = "" if source[0] in ("lit", "un") else f" ({shown(source)})"
                        said = (f"index {index}{by} is outside {shown((node[0], node[1], steps[:n], pos))} "
                                f"[{holder.low}..{last}]")
                        if frame.errors is None:  # else the block asks for the error itself: GET_ERROR, GET_ERR_ID
                            if self.watch:
                                self.watch.report("index", said, name, pos[0])
                            raise Fault(f"{said} (line {pos[0]})")
                        current = self.unreachable(frame, READ_OUTSIDE, holder.element, want)
                    else:
                        current = index_place(holder, index)
                    if i + 1 < len(indices):
                        holder = current.get()
            elif step[0] == "call":
                result = self.call(current, step[1], frame, pos)
                current = Place(lambda r=result: r, _readonly(name))
            elif step[0] == "slice":
                current = slice_place(current, step[1], step[3], name, pos[0])
            elif step[0] == "deref":
                held, said = None if isinstance(current, tuple) else current.get(), shown((node[0], node[1], steps[:n], pos))
                if held is None and frame.errors and isinstance(current.type, tuple) and current.type[0] == "ref_to":
                    current = self.unreachable(frame, NO_REFERENCE, current.type[1], want)
                    continue
                if held is None:
                    raise Fault(f"{said} is NULL: it refers to nothing (line {pos[0]})")
                if not isinstance(held, Reference):
                    raise Fault(f"{said} is not a reference (line {pos[0]})")
                holder, key = held.holder()
                current = member_place(holder, key) if isinstance(holder, Struct) else index_place(holder, key)
            else:
                raise Unsupported(f"{name}: {step[0]} access (line {pos[0]})")
        if isinstance(current, tuple):
            raise Fault(f"{name} is a block, not a value (line {pos[0]})")
        return current.get() if want == "value" else current

    def refer(self, arguments, frame, pos):
        """REF(x): a Reference to x, a variable of this call or of a data block, or a part of one."""
        if len(arguments) != 1 or arguments[0][2][0] != "ref":
            raise Fault(f"REF takes one variable (line {pos[0]})")
        node = arguments[0][2]
        _, (kind, name), steps, _ = node
        said = shown(node)
        refused = Unsupported(f"REF({said}) (line {pos[0]}): a reference to something else than a variable of a block "
                              "or of a data block")
        if any(step[0] in ("call", "slice") for step in steps):
            raise refused
        type_ = self.place(node, frame).type  # also says what is wrong with an index on the way
        last = max((n for n, step in enumerate(steps) if step[0] == "deref"), default=-1)
        if last >= 0:  # REF(#p^.a): on from where p leads
            held = self.reference((node[0], node[1], steps[:last], node[3]), frame, want="value")
            root, path = held.root, list(held.path)
        elif kind != "quoted" and frame.find(name) is not None:
            root, path = frame.find(name), [name.upper()]
        elif name.upper() in self.cpu.dbs:
            root, path = self.cpu.dbs[name.upper()], []
            if steps and steps[0][0] == "member" and ABSOLUTE.fullmatch(steps[0][1]) and not root.has(steps[0][1]):
                raise refused
        else:
            raise refused  # a tag, a constant
        for step in steps[last + 1:]:
            path += [step[1].upper()] if step[0] == "member" else [int(self.value(i, frame)) for i in step[1]]
        if not path:
            raise refused  # a whole data block
        self.wrote(node, frame)  # what p^ writes later is not followed
        return Reference(root, tuple(path), type_, said)

    def absolute_place(self, key, steps, pos):
        """"DB".DBX2.3, .DBB0, .DBW2, .DBD4: (Place, how many steps it was), or None for a member."""
        found = ABSOLUTE.fullmatch(steps[0][1])
        if not found or self.cpu.dbs[key].has(steps[0][1]):
            return None
        width, byte, used = found[1].upper(), int(found[2]), 1
        mapped = self.cpu.mapped(key)
        if width == "X":
            bit = steps[1][1] if len(steps) > 1 and steps[1][0] == "member" else ""
            if not (bit.isdigit() and int(bit) < 8):
                raise Fault(f"{key}.{steps[0][1]}: a bit 0..7 is expected (line {pos[0]})")
            bit, used = int(bit), 2
            get = lambda: bool(mapped.read(byte, 1)[0] >> bit & 1)  # noqa: E731

            def put(value):
                held = mapped.read(byte, 1)[0]
                mapped.write(byte, bytes([held | 1 << bit if value else held & ~(1 << bit) & 0xFF]))
            return Place(get, put, "Bool"), used
        count, type_ = {"B": (1, "Byte"), "W": (2, "Word"), "D": (4, "DWord"), "L": (8, "LWord")}[width]
        return Place(lambda: int.from_bytes(mapped.read(byte, count), "big"),
                     lambda v: mapped.write(byte, (int(v) & (1 << 8 * count) - 1).to_bytes(count, "big")), type_), used

    def global_place(self, name, steps):
        cpu, key = self.cpu, name.upper()
        if key in cpu.dbs:
            db = cpu.dbs[key]
            return Place(lambda: db, _readonly(name))
        tag = cpu.program.tags.get(key)
        if tag is not None:
            return cpu.tag_place(tag)
        block = cpu.program.block(name, ("FC", "FB"))
        if block is not None:
            return ("block", block)
        if re.fullmatch(r"Tag__\d{15,}", name):
            raise Fault(f'"{name}" is a tag that TIA made for an address such as %MW50, and only that TIA project has it: '
                        "compare with TIA and take its version, or write the address")
        raise Fault(f'"{name}" is not a DB, a tag or a block')

    # ---- calls ----
    def call(self, target, arguments, frame, pos):
        cpu = self.cpu
        if isinstance(target, tuple) and target[0] == "instruction":
            name = target[1]
            function = cpu.registry.function(name)
            if function is not None:
                if function.with_frame:
                    given = self.references if function.by_reference else self.arguments
                    return function.call(cpu, given(arguments, frame), frame)
                if function.by_reference:
                    return function.call(cpu, self.references(arguments, frame))
                return function.call(cpu, self.arguments(arguments, frame))
            raise Fault(f"{name} needs an instance (line {pos[0]})")
        if isinstance(target, tuple) and target[0] == "method":
            _, state, method = target
            return self.call_system(cpu.registry.block(method), state, arguments, frame)
        if isinstance(target, tuple) and target[0] == "block":
            block = target[1]
            if block.kind == "FC":
                return self.call_fc(block, arguments, frame)
            raise Fault(f'"{block.name}" is an FB: call it with an instance (line {pos[0]})')
        instance = target.get()
        if isinstance(instance, Struct) and instance.kind == "fb":
            return self.call_fb(instance.block, instance, arguments, frame)
        if isinstance(instance, Struct) and instance.kind == "system":
            return self.call_system(instance.block, instance, arguments, frame)
        if isinstance(instance, Opaque):
            raise Unsupported(f"{instance.type} (line {pos[0]})")
        raise Fault(f"a call of something that is not a block (line {pos[0]})")

    def arguments(self, arguments, frame):
        found = {None: []}
        for name, operator, expression, _ in arguments:
            if name is None:
                found[None].append(self.value(expression, frame))
            elif operator == ":=":
                found[name.upper()] = self.value(expression, frame)
        return found

    def known_type(self, node, frame):
        key = id(node)
        if key not in self.types:
            self.types[key] = self.type_of(node, frame)
        return self.types[key]

    def type_of(self, node, frame):
        """The elementary type of an expression, or None where this does not know it. Runs nothing."""
        if node[0] == "lit":
            return node[1] if node[1] in INTEGERS or node[1] in REALS or node[1] == "Bool" else None
        if node[0] == "un":
            return self.type_of(node[2], frame)
        if node[0] == "bin":
            if node[1] in ("=", "<>", "<", ">", "<=", ">="):
                return "Bool"
            found = [self.type_of(part, frame) for part in node[2:4]]
            if None in found:  # a number without a type takes the other side's
                plain_number = [part[0] == "lit" and found[n] is None for n, part in enumerate(node[2:4])]
                return next((t for t in found if t), None) if any(plain_number) else None
            return max(found, key=lambda t: (t in REALS, 64 if t == "LReal" else INTEGERS.get(t, (1,))[0]))
        if node[0] != "ref":
            return None
        _, (kind, name), steps, _ = node
        if steps and steps[-1][0] == "slice":
            return steps[-1][1]
        if steps and steps[-1][0] == "call":
            if len(steps) > 1:
                return None
            if kind == "quoted":
                block = self.cpu.program.block(name, ("FC",))
                return block.result if block is not None and isinstance(block.result, str) else None
            function = self.cpu.registry.function(name)
            if getattr(function, "target", None):
                return function.target
            if name.upper() in PEEKS:
                return PEEKS[name.upper()]
            if name.upper() in ("SHL", "SHR", "ROL", "ROR", "ABS", "SWAP"):
                given = next((a for a in steps[0][1] if a[0] is None or a[0].upper() == "IN"), None)
                return self.type_of(given[2], frame) if given else None
            return None
        kept = frame.errors and frame.errors.id
        found = self.place(node, frame).type
        if frame.errors:
            frame.errors.id = kept  # only asked for its type
        return str(found) if isinstance(found, str) else None

    def references(self, arguments, frame):
        """{UPPER NAME: Place} for a function that writes its parameters (by_reference)."""
        found = {None: []}
        for name, operator, expression, _ in arguments:
            if expression[0] == "ref":
                place = self.place(expression, frame)
                self.wrote(expression, frame)
            else:
                value = self.value(expression, frame)
                place = Place(lambda v=value: v, _readonly(name or "a constant"))
            if place.type is None:
                place.type = self.type_of(expression, frame)  # SHL shifts within the width of what it is given
            if name is None:
                found[None].append(place)
            else:
                found[name.upper()] = place
        return found

    def written_place(self, expression, frame):
        """A variable as a Place, or a P# pointer as a Place that has .pointer."""
        if expression[0] == "lit" and expression[1] == "Pointer":
            place = Place(lambda p=expression[2]: p, _readonly("a pointer"))
            place.pointer = expression[2]
            return place
        place = self.place(expression, frame)
        self.wrote(expression, frame)
        if place.type is None:
            place.type = self.type_of(expression, frame)
        return place

    def _bind(self, state, arguments, frame, outputs_only=False):
        """Inputs and in-outs into the instance; returns [(member, place)] to copy back after the call."""
        after = []
        taken = getattr(getattr(state, "block", None), "places", ()) if state.kind == "system" else ()
        if taken:
            state.written = {}
        for name, operator, expression, _ in arguments:
            if name is None:
                raise Unsupported("a block call without parameter names")
            if name.upper() in taken:
                state.written[name.upper()] = self.written_place(expression, frame)
            elif operator == "=>":
                after.append((name, self.place(expression, frame, "write")))
                self.wrote(expression, frame)
            elif not outputs_only:
                if not state.has(name):
                    raise Fault(f"{name} is not a parameter")
                section = getattr(state, "sections", {}).get(name.upper())
                if section == "VAR_IN_OUT":
                    place = self.place(expression, frame)
                    self.wrote(expression, frame)
                    state.set(name, place.get())
                    after.append((name, place))
                else:
                    state.set(name, copied(self.value(expression, frame), state.types.get(name.upper())))
        return after

    @staticmethod
    def _named(block, arguments):
        """"Convert"(#x): TIA lets the name go when the block has one parameter."""
        if len(arguments) == 1 and arguments[0][0] is None:
            parameters = block.of("VAR_INPUT", "VAR_OUTPUT", "VAR_IN_OUT")
            if len(parameters) == 1:
                output = parameters[0].section == "VAR_OUTPUT"
                return [(parameters[0].name, "=>" if output else ":=", *arguments[0][2:])]
        return arguments

    def call_fb(self, block, instance, arguments, frame):
        arguments = self._named(block, arguments)
        after = self._bind(instance, arguments, frame)
        local = self.cpu.temps(block)
        self.cpu.enter(block)
        try:
            self.run(block.body, Frame(block, instance, local))
        except _Return:
            pass
        finally:
            self.cpu.leave()
        for name, place in after:
            place.set(copied(instance.get(name), place.type))
        return None

    def call_system(self, instruction, state, arguments, frame):
        after = self._bind(state, arguments, frame)
        instruction.run(self.cpu, state)
        for name, place in after:
            place.set(state.get(name))
        return None

    def call_fc(self, block, arguments, frame):
        arguments = self._named(block, arguments)
        local = self.cpu.temps(block, parameters=True)
        result_name = block.name
        local.add(result_name, block.result, coerce(0, block.result) if isinstance(block.result, str) and block.result != "Void" else None)
        after = []
        for name, operator, expression, _ in arguments:
            if name is None:
                raise Unsupported(f'a call of "{block.name}" without parameter names')
            if operator == "=>":
                after.append((name, self.place(expression, frame, "write")))
                self.wrote(expression, frame)
                continue
            section = local.sections.get(name.upper())
            if section is None:
                raise Fault(f'{name} is not a parameter of "{block.name}"')
            declared = local.types.get(name.upper())
            if isinstance(declared, tuple) and declared[0] == "named" and declared[1].upper() == "VARIANT" \
                    and expression[0] == "ref":
                given = self.place(expression, frame).type  # a number keeps its data type behind a Variant
                if isinstance(given, str):
                    local.types[name.upper()] = given
            if section == "VAR_IN_OUT":
                place = self.place(expression, frame)
                self.wrote(expression, frame)
                local.set(name, place.get())
                after.append((name, place))
            else:
                local.set(name, copied(self.value(expression, frame), local.types.get(name.upper())))
        if self.watch and isinstance(block.result, str) and block.result != "Void":
            local.unset.add(result_name.upper())
            local.sections[result_name.upper()] = "VAR_OUTPUT"
        self.cpu.enter(block)
        try:
            self.run(block.body, Frame(block, None, local))
        except _Return:
            pass
        finally:
            if self.watch:
                for key in sorted(k for k in local.unset if local.sections[k] == "VAR_OUTPUT"):
                    what = "result" if key == result_name.upper() else f"output {local.names[key]}"
                    self.watch.report("unset", f'"{block.name}" returned without writing its {what}: '
                                               "the caller gets what was in that memory", key, block.pos[0])
            self.cpu.leave()
        for name, place in after:
            place.set(copied(local.get(name), place.type))
        return local.get(result_name)


def where(error):
    """[(block, line, column)] of the statements that were running when it was raised, the innermost first. Taken from
    the traceback, so that nothing has to be noted while the program runs."""
    found, trace = [], error.__traceback__
    while trace:
        if trace.tb_frame.f_code is Interpreter.statement.__code__:
            node, frame = trace.tb_frame.f_locals["node"], trace.tb_frame.f_locals["frame"]
            at = node[-1] if isinstance(node[-1], tuple) and len(node[-1]) == 2 and isinstance(node[-1][0], int) else None
            if not found or found[-1][0] is not frame:
                found.append([frame, *(at or (getattr(frame.block, "pos", (1,))[0], 1))])
            elif at:  # a statement inside an IF or a loop of the same call
                found[-1][1:] = at
        trace = trace.tb_next
    return [(frame.block, line, column) for frame, line, column in reversed(found)]


def shown(node, indexes=True):
    """An expression as it is written, for messages."""
    if node[0] == "ref":
        _, (kind, name), steps, _ = node
        text = f'"{name}"' if kind == "quoted" else f"#{name}" if kind == "local" else name
        for step in steps:
            text += f".{step[1]}" if step[0] == "member" else "[…]" if step[0] == "index" and not indexes else f"[{', '.join(map(shown, step[1]))}]" if step[0] == "index" \
                else "(...)" if step[0] == "call" else "^" if step[0] == "deref" else ".%"
        return text
    if node[0] == "lit":
        return str(getattr(node[2], "text", node[2]))
    if node[0] == "un":
        return f"{node[1]}{' ' if node[1] == 'NOT' else ''}{shown(node[2])}"
    return f"{shown(node[2])} {node[1]} {shown(node[3])}" if node[0] == "bin" else "..."


def _readonly(name):
    def refuse(value):
        raise Fault(f"{name} cannot be written")
    return refuse


__all__ = ["Interpreter", "Frame", "plain"]
