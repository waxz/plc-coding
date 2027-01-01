"""ReadFromArrayDB, WriteToArrayDB, ReadFromArrayDBL and WriteToArrayDBL: one element of an ARRAY data block
(DATA_BLOCK "X" Array[0..10] of Int), as the TIA help for V20 describes them; not compared with a CPU.

- The function's result is 0 or an error code, and an error changes nothing: 16#8282 the index is outside, 16#80B4 the
  variable has another data type than the elements, 16#8154 (reading) or 16#8135 (writing) not an ARRAY data block.
- The DBL ones work on the load memory, which here is the same memory: a rising edge of REQ starts the job (BUSY), the
  next call finishes it (DONE for that call). On a CPU it takes longer.
"""
from . import Block, Function, Registry
from ..values import Array, Fault, Struct, Unsupported, coerce, copied

INDEX, TYPE = 0x8282, 0x80B4
NOT_ARRAY = {"ReadFromArrayDB": 0x8154, "WriteToArrayDB": 0x8135}


def same_type(a, b):
    def key(type_):
        return ("named", type_[1].upper()) if isinstance(type_, tuple) and type_[0] == "named" else str(type_).upper()
    return a is not None and key(a) == key(b)


def array_of(cpu, place, name):
    """The array of the data block that DB names, or None when it is another kind of block. A DB_ANY holds its number."""
    found = place.get()
    if isinstance(found, (Array, Struct)):
        return found if isinstance(found, Array) and any(found is db for db in cpu.dbs.values()) else None
    try:
        return array_of(cpu, type(place)(lambda: cpu.dbs[cpu.numbered(int(found))], None), name)
    except (Fault, TypeError, ValueError):
        raise Unsupported(f"{name}: DB has to name a data block") from None


def transfer(array, index, value, write):
    """0, or why not: INDEX or TYPE."""
    if not same_type(value.type, array.element):
        return TYPE
    if not array.low <= index < array.low + len(array.items):
        return INDEX
    if write:
        array.set(index, copied(value.get()))
    else:
        value.set(copied(array.get(index)))
    return 0


class ArrayDb(Function):
    by_reference = True

    def __init__(self, name, write):
        self.name, self.write = name, write

    def call(self, cpu, args):
        if any(key not in args for key in ("DB", "INDEX", "VALUE")):
            raise Unsupported(f"{self.name} needs DB, INDEX and VALUE")
        array = array_of(cpu, args["DB"], self.name)
        if array is None:
            return coerce(NOT_ARRAY[self.name], "Int")
        return coerce(transfer(array, int(args["INDEX"].get()), args["VALUE"], self.write), "Int")


class _ArrayDbl(Block):
    places = ("DB", "VALUE")  # taken as they are written
    write = False
    members = {"REQ": ("Bool", False), "INDEX": ("DInt", 0), "BUSY": ("Bool", False), "DONE": ("Bool", False),
               "ERROR": ("Int", 0), "_REQ": ("Bool", False)}

    def run(self, cpu, state):
        if len(state.written) != len(self.places):
            raise Unsupported(f"{self.name} needs DB and VALUE")
        now = bool(state.get("REQ"))
        edge = now and not state.get("_REQ")
        state.set("_REQ", now)
        state.set("DONE", False)
        if state.get("BUSY"):
            state.set("BUSY", False)
            array = array_of(cpu, state.written["DB"], self.name)
            status = 0x8235 if array is None else transfer(array, state.get("INDEX"), state.written["VALUE"], self.write)
            state.set("ERROR", 0x8382 if status == INDEX else status)
            state.set("DONE", not status)
        elif edge:
            state.set("BUSY", True)
            state.set("ERROR", 0)


class ReadFromArrayDBL(_ArrayDbl):
    name, types = "ReadFromArrayDBL", ("ReadFromArrayDBL",)


class WriteToArrayDBL(_ArrayDbl):
    name, types, write = "WriteToArrayDBL", ("WriteToArrayDBL",), True


def install(registry: Registry):
    registry.add(ArrayDb("ReadFromArrayDB", False))
    registry.add(ArrayDb("WriteToArrayDB", True))
    registry.add(ReadFromArrayDBL)
    registry.add(WriteToArrayDBL)
