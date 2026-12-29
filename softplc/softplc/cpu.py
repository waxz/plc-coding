"""The CPU: memory (I, Q, M, DBs), the OB schedule, the clock, and the extensions' hooks.

    cpu = Cpu(program.load("../examples/motor"))
    cpu.start()                     # startup OBs, then RUN
    cpu.write('"Cmd".start', True)
    cpu.advance(0.5)                # 50 cycles of 10 ms, in simulated time: as fast as Python runs
    cpu.read('"Motor_DB".running')

OBs: program cycle (OB1, "Main", or any OB not otherwise known), startup (OB100 or "Startup"), cyclic
interrupts ("Cyclic interrupt", every 100 ms as TIA makes it, and OB30..38, periods as S7's defaults unless softplc.json says otherwise). Any OB can be set
in softplc.json: {"obs": {"MyOb": {"kind": "cyclic", "every_ms": 20}}}.

A Fault (division by zero, an index out of range, an endless loop) puts the CPU in STOP with the
reason, as a CPU without an error OB would.
"""
import re

from . import areas, extensions as _extensions
from .instructions import clock, default_registry
from .interpreter import Frame, Interpreter
from .profiler import Profiler
from .sanitizer import Sanitizer
import time

from .values import ALIASES, REFERENCES, Array, Fault, Opaque, Struct, Unsupported, coerce, default, read_area, write_area

CYCLIC_DEFAULT_MS = {30: 5000, 31: 2000, 32: 1000, 33: 500, 34: 200, 35: 100, 36: 50, 37: 20, 38: 10}
DEPTH_LIMIT = 24  # nesting depth of calls (S7-1500: 24 per priority class)


class Cpu:
    def __init__(self, program, registry=None, extensions=(), cycle_ms=10, obs=None, sanitize=False, profile=False):
        self.program = program
        self.registry = registry or default_registry()
        self.cycle_ms = cycle_ms
        self.now_ms = 0
        self.started_at = clock.started_at()  # what RD_SYS_T counts from
        self.state, self.reason = "STOP", ""
        self.cycles = 0
        self.inputs, self.outputs, self.memory = bytearray(65536), bytearray(65536), bytearray(65536)
        self.dbs = {}  # UPPER name -> Struct
        self.views = {}  # UPPER name of a tag of a PLC data type -> its view (areas.py)
        self.depth = 0
        self.sanitizer = Sanitizer(self) if sanitize else None  # sanitizer.py
        self.profiler = Profiler(self) if profile else None  # profiler.py
        self.interpreter = Interpreter(self)
        self.extensions = []
        self.ob_settings = obs or {}
        self.realtime = False  # set by instructions that talk to the world (TCP): cycles then follow the wall clock
        self._wall = None
        self.resources = []  # sockets and the like: closed by close()
        for extension in extensions:
            self.add(extension)

    # ---- extensions ----
    def add(self, extension):
        """An Extension (softplc/extensions.py): its instructions are registered now, its hooks run each cycle."""
        extension = _extensions.make(extension)
        self.extensions.append(extension)
        extension.install(self)
        return extension

    # ---- memory ----
    def area(self, address):
        if address.area == "I":
            return self.inputs
        if address.area == "Q":
            return self.outputs
        if address.area == "M":
            return self.memory
        raise Unsupported(f"absolute access to {address.area}")

    def tag_place(self, tag):
        """Where a tag is read and written. One of a PLC data type is a view of its bytes (areas.py)."""
        from .interpreter import Place
        if isinstance(tag.type, str):
            area = self.area(tag.address)
            return Place(lambda: read_area(area, tag.address, tag.type),
                         lambda v: write_area(area, tag.address, tag.type, v), tag.type)
        key = tag.name.upper()
        if key not in self.views:
            self.views[key] = areas.view(self, tag.address, tag.type)
        found = self.views[key]
        return Place(lambda: found, found.assign, tag.type)

    def make(self, type_, init=None, frame=None):
        """A new value of a declared type (sclang's type forms)."""
        if isinstance(type_, str):
            if type_.upper() in self.registry.structs:  # DTL
                return self.make(("named", type_, False), None, frame)
            value = default(type_)
            if init is not None:
                value = coerce(self.interpreter.value(init, frame or Frame(None)), type_)
            return value
        if type_ is None:
            raise Unsupported("a variable of a type the parser did not read")
        kind = type_[0]
        if kind == "array":
            _, element, bounds = type_
            if not bounds or any(b is None for b in bounds):
                raise Unsupported("an array with bounds that are not numbers")
            return self._array(element, bounds)
        if kind == "struct":
            found = Struct()
            for var in type_[1].values():
                found.add(var.name, var.type, self.make(var.type, var.init, frame))
            return found
        if kind == "named":
            name = type_[1]
            if name.upper() in REFERENCES:
                return None  # a reference: what the caller passes
            if name.upper() in ALIASES:
                return default(ALIASES[name.upper()])
            system_struct = self.registry.structs.get(name.upper())
            if system_struct is not None:
                return self.make(system_struct, None, frame)
            udt = self.program.types.get(name.upper())
            if udt is not None:
                found = self.make(udt.type, None, frame) if udt.type else self._members(udt, ("MEMBER", "VAR"))
                found.kind = "udt"
                return found
            block = self.program.block(name, ("FB",))
            if block is not None:
                return self.instance(block)
            system = self.registry.instance_type(name)
            if system is not None:
                return system.new()
            if name.upper().startswith(("STRING", "WSTRING")):
                return ""
            if not type_[2]:
                return Opaque(name)
            raise Unsupported(f'the data type "{name}"')
        raise Unsupported(f"a type of kind {kind}")

    def _array(self, element, bounds):
        low, high = bounds[0]
        rest = bounds[1:]
        items = [self._array(element, rest) if rest else self.make(element) for _ in range(high - low + 1)]
        return Array(low, items, ("array", element, rest) if rest else element)

    def _members(self, block, sections):
        found = Struct()
        found.sections = {}
        for var in block.vars.values():
            if var.section in sections:
                # an Array[*] in-out has the caller's bounds: nothing until a call gives it an array
                open_array = var.section == "VAR_IN_OUT" and var.type and var.type[0] == "array" and None in var.type[2]
                found.add(var.name, var.type, None if open_array else self.make(var.type, var.init, Frame(block)))
                found.sections[var.name.upper()] = var.section
        return found

    def instance(self, block):
        found = self._members(block, ("VAR_INPUT", "VAR_OUTPUT", "VAR_IN_OUT", "VAR"))
        found.kind, found.block = "fb", block
        return found

    def temps(self, block, parameters=False):
        sections = ("VAR_TEMP", "VAR_INPUT", "VAR_OUTPUT", "VAR_IN_OUT") if parameters else ("VAR_TEMP",)
        found = self._members(block, sections)
        if self.sanitizer:  # what a call has to write before it is read, or before it returns
            found.unset = {key for key, section in found.sections.items()
                           if section in ("VAR_TEMP", "VAR_OUTPUT") and isinstance(found.types[key], str)}
        return found  # optimized blocks: temps start at 0 in every call

    def enter(self, block):
        self.depth += 1
        if self.sanitizer:
            self.sanitizer.enter(block)
        if self.profiler:
            self.profiler.enter(block)
        if self.depth > DEPTH_LIMIT:
            raise Fault(f"calls nested deeper than {DEPTH_LIMIT} at {block.name}")

    def leave(self):
        self.depth -= 1
        if self.sanitizer:
            self.sanitizer.leave()
        if self.profiler:
            self.profiler.leave()

    def _build_dbs(self):
        self.dbs = {}
        for block in self.program.blocks.values():
            if block.kind != "DB":
                continue
            if block.type is not None and block.type[0] == "named":
                db = self.make(block.type)
            elif block.type is not None:
                db = self.make(block.type)
            else:
                db = self._members(block, ("VAR", "VAR_INPUT", "VAR_OUTPUT", "VAR_IN_OUT", "MEMBER"))
            self.dbs[block.name.upper()] = db
            if block.start:  # start values after BEGIN: plain words are the DB's members
                self.interpreter.run(block.start, Frame(block, None, Struct(), words=db))

    # ---- the OBs ----
    def obs(self):
        """{"startup": [...], "cycle": [...], "cyclic": [(block, every_ms)]} in number order."""
        found = {"startup": [], "cycle": [], "cyclic": []}
        for block in self.program.blocks.values():
            if block.kind != "OB":
                continue
            setting = self.ob_settings.get(block.name, {})
            number = self.program.number(block)
            kind = setting.get("kind")
            if kind is None:
                if number == 100 or block.name.lower() == "startup":
                    kind = "startup"
                elif number in CYCLIC_DEFAULT_MS:
                    kind = "cyclic"
                else:
                    kind = "cycle"
            if kind == "cyclic":
                found["cyclic"].append((block, setting.get("every_ms") or (100 if block.name.lower() == "cyclic interrupt" else CYCLIC_DEFAULT_MS.get(number, 100))))
            elif kind in found:
                found[kind].append(block)
        for key in ("startup", "cycle"):
            found[key].sort(key=lambda b: self.program.number(b) or 123)  # as TIA numbers the others
        return found

    def start(self):
        """Builds memory, runs the startup OBs, goes to RUN. Returns self."""
        self._build_dbs()
        self.schedule = self.obs()
        self._next_cyclic = {block.name: every for block, every in self.schedule["cyclic"]}
        for extension in self.extensions:
            extension.started(self)
        self.state, self.reason = "RUN", ""
        for block in self.schedule["startup"]:
            if not self._run_ob(block):
                break
        return self

    def stop(self, reason="stopped"):
        self.state, self.reason = "STOP", reason

    def resume(self):
        """STOP back to RUN: memory is kept, the startup OBs run again (a warm restart)."""
        self._next_cyclic = {block.name: self.now_ms + every for block, every in self.schedule["cyclic"]}
        self.state, self.reason, self._wall = "RUN", "", None
        for block in self.schedule["startup"]:
            if not self._run_ob(block):
                break

    def _run_ob(self, block):
        try:
            if getattr(block, "untranslatable", None):
                raise Unsupported(block.untranslatable)
            self.depth = 0
            if self.sanitizer:
                self.sanitizer.start(block)
            if self.profiler:
                self.profiler.enter(block)
            self.interpreter.run(block.body, Frame(block, None, self.temps(block)))
            return True
        except (Fault, Unsupported, RecursionError) as error:
            what = "not supported" if isinstance(error, Unsupported) else "fault"
            self.stop(f"{what} in {block.name}: {error}")
            return False
        finally:
            while self.profiler and self.profiler.stack:
                self.profiler.leave()

    def cycle(self):
        """One cycle: inputs from the extensions, the program cycle OBs, the cyclic interrupts that are due,
        outputs to the extensions; then the clock moves on by the cycle time."""
        if self.state != "RUN":
            self.now_ms += self.cycle_ms
            return
        began = time.perf_counter()
        for extension in self.extensions:
            extension.before_cycle(self)
        for block in self.schedule["cycle"]:
            if not self._run_ob(block):
                break
        for block, every in self.schedule["cyclic"]:
            while self.state == "RUN" and self._next_cyclic[block.name] <= self.now_ms + self.cycle_ms:
                self._run_ob(block)
                self._next_cyclic[block.name] += every
        for extension in self.extensions:
            extension.after_cycle(self)
        if self.profiler:
            self.profiler.cycle(time.perf_counter() - began)
        self.cycles += 1
        self.now_ms += self.cycle_ms
        if self.realtime:  # wait for the wall clock, so a partner on the network sees real time
            if self._wall is None:
                self._wall = time.monotonic() - self.now_ms / 1000
            late = self._wall + self.now_ms / 1000 - time.monotonic()
            if late > 0:
                time.sleep(late)

    def close(self):
        """Closes what the program opened (TCP connections)."""
        for resource in self.resources:
            try:
                resource.close()
            except Exception:  # noqa: BLE001 - closing what may already be gone
                pass
        self.resources = []

    def advance(self, seconds):
        """Cycles until the clock has moved on by this much (simulated time)."""
        end = self.now_ms + seconds * 1000
        while self.now_ms < end:
            self.cycle()

    # ---- tags by name, as a test script or an HMI names them ----
    def place(self, text):
        text = text.strip()
        if text.startswith("%"):
            from sclang import addresses
            spelled, _, kind = text.partition(":")  # %IW64:Int - the type, where the width is not enough
            if kind.upper() == "P":
                spelled, kind = text, ""
            address, problem = addresses.read(spelled)
            if address is None:
                raise Fault(problem or f"{text} is not an address")
            kind = kind or {1: "Bool", 8: "Byte", 16: "Int", 32: "DInt", 64: "LInt"}[address.bits]
            area = self.area(address)
            from .interpreter import Place
            return Place(lambda: read_area(area, address, kind), lambda v: write_area(area, address, kind, v), kind)
        from sclang.parser import Parser
        parser = Parser(text)
        node = parser.reference()
        if not parser.done():
            raise Fault(f"{text}: not one variable")
        return self.interpreter.place(node, Frame(None))

    def read(self, text):
        value = self.place(text).get()
        return value.plain() if hasattr(value, "plain") else value

    def write(self, text, value):
        self.place(text).set(value)

    def leaves(self):
        """[(name as OPC UA shows it, getter, setter, type)] of every DB member and tag: what a server exposes."""
        found = []

        def walk(prefix, value, holder, key, type_):
            if isinstance(value, Struct):
                for name, member in value.items():
                    if name.startswith("_"):
                        continue
                    walk(f'{prefix}."{name}"', member, value, name, value.types[name.upper()])
            elif isinstance(value, Array):
                # as an S7-1500's OPC UA server names them: by position from 0, whatever the declared bounds
                # (seen on PLCSIM 2026-12-28: ADDR of Array[1..4] is "ADDR"[0] to "ADDR"[3] there)
                for n, item in enumerate(value.items):
                    walk(f"{prefix}[{n}]", item, value, value.low + n, value.element)
            elif holder is not None and isinstance(type_, str):
                if isinstance(holder, Array):
                    found.append((prefix, lambda h=holder, k=key: h.get(k), lambda v, h=holder, k=key: h.set(k, v), type_))
                else:
                    found.append((prefix, lambda h=holder, k=key: h.get(k), lambda v, h=holder, k=key: h.set(k, v), type_))

        for key, db in self.dbs.items():
            name = next(b.name for b in self.program.blocks.values() if b.name.upper() == key)
            walk(f'"{name}"', db, None, None, None)
        for tag in self.program.tags.values():
            if not isinstance(tag.type, str):
                walk(f'"{tag.name}"', self.tag_place(tag).get(), None, None, None)
                continue
            area = self.area(tag.address)
            found.append((f'"{tag.name}"', lambda t=tag, a=area: read_area(a, t.address, t.type),
                          lambda v, t=tag, a=area: write_area(a, t.address, t.type, v), tag.type))
        return found


def plain_name(text):
    """'"Data".speed' and '"Data"."speed"' alike."""
    return re.sub(r'"', "", text)
