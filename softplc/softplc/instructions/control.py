"""Program control: WAIT, INIT_RD, GET_ERR_ID and GET_ERROR, as the TIA help for V20 describes them; not compared
with a CPU.

- GET_ERR_ID and GET_ERROR anywhere in a block make that block handle its own errors: a read outside an array gives 0
  and a write outside one is not done, instead of the CPU's STOP. They tell the first such error since they were last
  asked, and leave their variable as it is when there was none. So it is for a reference that is NULL. Any other fault
  still stops the CPU, and so does one in a block that this block calls.
- Of the ErrorStruct, ERROR_ID, FLAGS, REACTION and CODE_ADDRESS (the block's kind and number) are filled in; the rest
  is about the CPU's own machine code and stays 0.
- INIT_RD in a startup OB gives every data block its start values and clears M. All of a CPU's other data has its start
  values then anyway. Elsewhere it returns 16#80B5, and 0 when REQ is FALSE (seen on a CPU; the help doesn't say).
- WAIT takes time only with a CPU type (timing.py): otherwise the clock here moves between cycles.
"""
from . import Function, Registry
from ..values import Struct, Unsupported, coerce

READ_OUTSIDE, WRITE_OUTSIDE, NO_REFERENCE = 0x2522, 0x2523, 0x2533
IGNORED, SUBSTITUTED = 0, 1  # what the CPU did: REACTION
NAMES = ("GET_ERROR", "GET_ERR_ID")
KINDS = {"OB": 1, "FC": 2, "FB": 3}


class LocalErrors:
    """The error that a call of a block with GET_ERROR or GET_ERR_ID has not been asked for yet."""

    def __init__(self):
        self.id = self.reaction = 0

    def note(self, id_, write):
        if not self.id:
            self.id, self.reaction = id_, IGNORED if write else SUBSTITUTED


def handles_errors(block):
    """Is one of the two called in the block?"""
    found = getattr(block, "handles_errors", None)
    if found is None:
        def named(node):
            if isinstance(node, tuple) and len(node) == 4 and node[0] == "ref" and node[1][0] == "word" and node[1][1].upper() in NAMES:
                return True
            return isinstance(node, (tuple, list)) and any(named(part) for part in node)
        found = block.handles_errors = named(getattr(block, "body", None) or [])
    return found


def asks_for_error(node):
    """#id := GET_ERR_ID(): without an error the variable keeps its value."""
    return node[0] == "ref" and node[1][0] == "word" and node[1][1].upper() == "GET_ERR_ID" and len(node[2]) == 1


class GetErrorId(Function):
    name, with_frame = "GET_ERR_ID", True

    def call(self, cpu, args, frame):
        found, frame.errors.id = frame.errors.id, 0
        return found


class GetError(Function):
    name, with_frame, by_reference = "GET_ERROR", True, True

    def call(self, cpu, args, frame):
        places = [*args.get(None, []), *(place for key, place in args.items() if key)]
        found = places[0].get() if len(places) == 1 else None
        if not (isinstance(found, Struct) and found.has("ERROR_ID") and found.has("CODE_ADDRESS")):
            raise Unsupported("GET_ERROR of something other than an ErrorStruct")
        errors = frame.errors
        if not errors.id:
            return
        found.set("ERROR_ID", errors.id)
        found.set("FLAGS", 0)
        found.set("REACTION", errors.reaction)
        found.get("CODE_ADDRESS").set("BLOCK_TYPE", KINDS.get(frame.block.kind, 0))
        found.get("CODE_ADDRESS").set("CB_NUMBER", cpu.program.number(frame.block) or 0)
        errors.id = 0


def _one(args, name, *keys):
    given = [*args.get(None, []), *(args[k] for k in keys if k in args)]
    if len(given) != 1:
        raise Unsupported(f"{name} needs {keys[0]}")
    return given[0]


class InitRetain(Function):
    name = "INIT_RD"

    def call(self, cpu, args):
        asked = _one(args, self.name, "REQ")
        if not asked:
            return 0
        if not cpu.starting:
            return coerce(0x80B5, "Int")
        cpu.start_values()
        return 0


class Wait(Function):
    name = "WAIT"

    def call(self, cpu, args):
        microseconds = int(_one(args, self.name, "WT"))
        if cpu.meter and microseconds > 0:
            cpu.meter.waited(microseconds)


def install(registry: Registry):
    registry.add_struct("CREF", [("BLOCK_TYPE", "Byte"), ("CB_NUMBER", "UInt"), ("OFFSET", "UDInt")])
    registry.add_struct("NREF", [("AREA", "Byte"), ("DB_NUMBER", "UInt"), ("OFFSET", "UDInt")])
    registry.add_struct("ErrorStruct", [
        ("ERROR_ID", "Word"), ("FLAGS", "Byte"), ("REACTION", "Byte"), ("CODE_ADDRESS", ("named", "CREF", False)),
        ("MODE", "Byte"), ("OPERAND_NUMBER", "UInt"), ("POINTER_NUMBER_LOCATION", "UInt"), ("SLOT_NUMBER_SCOPE", "UInt"),
        ("DATA_ADDRESS", ("named", "NREF", False))])
    for function in (GetErrorId, GetError, InitRetain, Wait):
        registry.add(function)
