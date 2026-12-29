"""Runs sclang's statement trees: SCL as written, and LAD after sclang/lad2scl.py.

Names, as in TIA: #local (temps, parameters, the instance's members), "Global" (a DB, a PLC tag, a block),
a plain word (an instruction such as MIN or TON, a constant, or a DB member in a DB's start values).
Calls: FCs, FBs with their instance (a DB or a multi-instance), system instructions from the registry.
"""
from .values import INTEGERS, REALS, Array, Fault, Opaque, Struct, Unsupported, coerce, copied, plain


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


def index_place(array, index):
    return Place(lambda: array.get(index), lambda v: array.set(index, v), array.element)


class Interpreter:
    def __init__(self, cpu):
        self.cpu = cpu
        self.profile = cpu.profiler
        self.watch = cpu.sanitizer  # None, or what every check reports to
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
            result = self.value(value, frame)
            for target in targets:
                place = self.place(target, frame)
                if operator != ":=":
                    self.read_unset(target, frame)
                    result = self.binary(operator[0], place.get(), result)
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
            place = self.place(counter, frame)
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
            if type_ == "string":
                return getattr(value, "text", "")
            if value is None:
                raise Unsupported(f"a {type_} literal (line {node[3][0]})")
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
                return left and right if isinstance(left, bool) else left & right
            left, right = self.value(a, frame), self.value(b, frame)
            if self.watch:
                if operator in ("/", "MOD") and right == 0:
                    self.watch.report("division", f"{shown(a)} {operator} {shown(b)}: {shown(b)} is 0", operator)
                elif operator in ("+", "-", "*"):
                    self.watch.computed(self.binary(operator, left, right), self.known_type(node, frame), operator)
            return self.binary(operator, left, right)
        if kind == "un":
            _, operator, operand, _ = node
            value = self.value(operand, frame)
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
    def place(self, node, frame):
        if node[0] != "ref":
            raise Fault("only a variable can be written")
        return self.reference(node, frame, want="place")

    def reference(self, node, frame, want):
        _, (kind, name), steps, pos = node
        cpu = self.cpu
        current = None  # a Place, or ("callable", what)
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
            elif frame.find(name) is not None:
                current = member_place(frame.find(name), name)
            elif steps and steps[0][0] == "call" and (cpu.registry.function(name) or cpu.registry.block(name)):
                current = ("instruction", name)
            elif cpu.program.block(name) or name.upper() in cpu.dbs or name.upper() in cpu.program.tags:
                current = self.global_place(name, steps)
            else:
                raise Unsupported(f"{name} (line {pos[0]}): not a variable, block or instruction the runner knows")
        for n, step in enumerate(steps):
            if step[0] == "member":
                if isinstance(current, tuple):
                    raise Fault(f"{name}: a member of a block")
                holder = current.get()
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
                        if self.watch:
                            self.watch.report("index", said, name, pos[0])
                        raise Fault(f"{said} (line {pos[0]})")
                    current = index_place(holder, index)
                    if i + 1 < len(indices):
                        holder = current.get()
            elif step[0] == "call":
                result = self.call(current, step[1], frame, pos)
                current = Place(lambda r=result: r, _readonly(name))
            else:
                raise Unsupported(f"{name}: {step[0]} access (line {pos[0]})")
        if isinstance(current, tuple):
            raise Fault(f"{name} is a block, not a value (line {pos[0]})")
        return current if want == "place" else current.get()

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
        raise Fault(f'"{name}" is not a DB, a tag or a block')

    # ---- calls ----
    def call(self, target, arguments, frame, pos):
        cpu = self.cpu
        if isinstance(target, tuple) and target[0] == "instruction":
            name = target[1]
            function = cpu.registry.function(name)
            if function is not None:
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
            if name.upper() in ("SHL", "SHR", "ROL", "ROR", "ABS", "SWAP"):
                given = next((a for a in steps[0][1] if a[0] is None or a[0].upper() == "IN"), None)
                return self.type_of(given[2], frame) if given else None
            return None
        found = self.place(node, frame).type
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

    def _bind(self, state, arguments, frame, outputs_only=False):
        """Inputs and in-outs into the instance; returns [(member, place)] to copy back after the call."""
        after = []
        for name, operator, expression, _ in arguments:
            if name is None:
                raise Unsupported("a block call without parameter names")
            if operator == "=>":
                after.append((name, self.place(expression, frame)))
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
                after.append((name, self.place(expression, frame)))
                self.wrote(expression, frame)
                continue
            section = local.sections.get(name.upper())
            if section is None:
                raise Fault(f'{name} is not a parameter of "{block.name}"')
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


def shown(node, indexes=True):
    """An expression as it is written, for messages."""
    if node[0] == "ref":
        _, (kind, name), steps, _ = node
        text = f'"{name}"' if kind == "quoted" else f"#{name}" if kind == "local" else name
        for step in steps:
            text += f".{step[1]}" if step[0] == "member" else "[…]" if step[0] == "index" and not indexes else f"[{', '.join(map(shown, step[1]))}]" if step[0] == "index" \
                else "(...)" if step[0] == "call" else ".%"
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
