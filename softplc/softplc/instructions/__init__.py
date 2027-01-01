"""The registry of system instructions: what a program can call that is not one of its own blocks.

An instruction is a Function (no memory: MIN, LIMIT, conversions) or a Block (an instance keeps its
state: TON, CTU, R_TRIG; technology objects' MC_* blocks belong here too). Extensions add their own
with ``registry.add(...)``; a name nobody registered stops the run with that name.

    class Blink(Block):
        name, types = "BLINK", ("BLINK",)          # called as BLINK, instance data type BLINK
        members = {"EN": ("Bool", False), "PERIOD": ("Time", 1000), "Q": ("Bool", False)}

        def run(self, cpu, state):
            state.set("Q", (cpu.now_ms // state.get("PERIOD")) % 2 == 1)
"""
from ..values import Struct, Unsupported, coerce


class Function:
    """Stateless. call(cpu, args) -> value. args: {UPPER NAME: value} and positional in args[None].
    With by_reference = True, args holds a Place (get(), set(value), .type) for every parameter written as
    a variable, ":=" or "=>" alike: for in-out and output parameters (Serialize's POS, DEST_ARRAY)."""
    name = ""
    names = ()  # more names it answers to
    by_reference = False
    with_frame = False  # call(cpu, args, frame): one that is about the block that calls it

    def call(self, cpu, args):
        raise NotImplementedError


class Block:
    """With an instance. members: {NAME: (type, start value)}; run(cpu, state) after the inputs are set."""
    name = ""
    types = ()  # instance data type names: TON_TIME, IEC_TIMER, ...
    members = {}

    def new(self):
        state = Struct("system", self)
        for member, (type_, start) in self.members.items():
            state.add(member, type_, coerce(start, type_))
        return state

    def run(self, cpu, state):
        raise NotImplementedError


class Registry:
    def __init__(self):
        self.functions, self.blocks, self.types = {}, {}, {}
        self.structs = {}  # system data types that are structs: TCON_IP_v4, IP_V4 -> sclang type

    def add_struct(self, name, members):
        """A system struct type: members [(name, type)] in sclang's type forms."""
        from sclang.parser import Var
        self.structs[name.upper()] = ("struct", {m.upper(): Var(m, t, "MEMBER", (0, 0)) for m, t in members})

    def add(self, instruction):
        if isinstance(instruction, type):
            instruction = instruction()
        if isinstance(instruction, Function):
            for name in (instruction.name, *instruction.names):
                self.functions[name.upper()] = instruction
        elif isinstance(instruction, Block):
            self.blocks[instruction.name.upper()] = instruction
            for name in instruction.types:
                self.types[name.upper()] = instruction
        else:
            raise TypeError(f"{instruction!r} is neither a Function nor a Block")
        return instruction

    def function(self, name):
        return self.functions.get(name.upper()) or self._pattern(name)

    def block(self, name):
        return self.blocks.get(name.upper())

    def instance_type(self, name):
        """The instruction whose instance has this data type (TON_TIME -> TON), or None."""
        return self.types.get(name.upper())

    def _pattern(self, name):
        for maker in self.patterns:
            found = maker(name)
            if found:
                self.functions[name.upper()] = found
                return found
        return None

    patterns = []


def default_registry():
    from . import arraydb, clock, communication, control, convert, modbus, remote, standard
    registry = Registry()
    standard.install(registry)
    communication.install(registry)
    clock.install(registry)
    remote.install(registry)
    modbus.install(registry)
    convert.install(registry)
    arraydb.install(registry)
    control.install(registry)
    return registry


__all__ = ["Block", "Function", "Registry", "Unsupported", "default_registry"]
