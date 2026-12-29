"""Organization blocks (OBs): which number TIA gives one, and what TIA refuses.

The operating system calls only OBs. A program is reached from OB1, so its sources need one.
Measured with TIA Portal V21 on a CPU 1511-1 PN: an SCL source cannot say the number, TIA takes it from the name.
"""
from .addresses import TYPE_BITS

BY_NAME = {"main": 1, "startup": 100, "cyclic interrupt": 30}  # any other name: one more program cycle OB, from 123 on
START_INFORMATION = 20  # bytes of temporary variables that an OB with standard access starts with


def number(block):
    """What TIA calls the OB: the number in its XML, else that of its name; None: one more program cycle OB."""
    return getattr(block, "number", None) or BY_NAME.get(block.name.lower())


def _bits(type_):
    """The size of an elementary type or of a one-dimensional array of one; None for anything else."""
    if isinstance(type_, tuple) and type_[0] == "array" and len(type_) > 2 and len(type_[2] or ()) == 1 and type_[2][0]:
        one, (low, high) = _bits(type_[1]), type_[2][0]
        return None if one is None else one * (high - low + 1)
    if isinstance(type_, tuple) and type_[0] == "elem":
        type_ = type_[1]
    return TYPE_BITS.get(type_.upper()) if isinstance(type_, str) else None


def findings(block):
    """An OB of an SCL source with standard access: TIA compiles it only with 20 bytes of temporary variables."""
    if block.kind != "OB" or getattr(block, "optimized", None):
        return []
    at = 0
    for var in block.of("VAR_TEMP"):
        size = _bits(var.type)
        if size is None:
            return []  # a structure, a string: large or not, it is not judged here
        if size > 1:
            at = -(-at // (16 if size > 8 else 8)) * (16 if size > 8 else 8)
        at += size
    if -(-at // 8) >= START_INFORMATION:
        return []
    return [{"line": block.pos[0], "column": block.pos[1], "severity": "error",
             "message": f'TIA refuses the OB "{block.name}": without optimized access it needs {START_INFORMATION} bytes of '
                        "temporary variables. Write { S7_Optimized_Access := 'TRUE' } under its first line"}]


def missing(blocks):
    """[finding] when a program has code and no OB that runs it. blocks: [(path, Block)] of one PLC."""
    code = [(path, b) for path, b in blocks if b.kind in ("FB", "FC")]
    if not code or any(b.kind == "OB" and number(b) != 100 for _, b in blocks):
        return []
    path, first = min(code, key=lambda entry: str(entry[0]))
    return [{"file": str(path), "line": first.pos[0], "column": first.pos[1], "severity": "warning",
             "message": f'no OB1: nothing calls "{first.name}" or any other block here. '
                        'Add an ORGANIZATION_BLOCK "Main" that calls the program'}]
