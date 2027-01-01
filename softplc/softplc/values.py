"""Siemens data types as Python values: defaults, the wrap-around on assignment, and byte encodings.

    Bool -> bool; SInt..ULInt, Byte..LWord, Time (ms), Char -> int / str; Real, LReal -> float;
    String -> str; a struct, UDT or FB instance -> Struct; an array -> Array.

Integer arithmetic is done in Python and wrapped to the target's width when stored, as an S7-1500 does
for Int := Int + Int (it also clears ENO, which is not modelled).
"""
import struct as _struct

INTEGERS = {  # name: (bits, signed)
    "SInt": (8, True), "Int": (16, True), "DInt": (32, True), "LInt": (64, True),
    "USInt": (8, False), "UInt": (16, False), "UDInt": (32, False), "ULInt": (64, False),
    "Byte": (8, False), "Word": (16, False), "DWord": (32, False), "LWord": (64, False),
    "Time": (32, True), "LTime": (64, True), "Date": (16, False), "Time_Of_Day": (32, False),
    "LTime_Of_Day": (64, False), "LDT": (64, True),
    "S5Time": (16, False),
}
REALS = {"Real", "LReal"}
NANOSECONDS = ("LTime", "LTime_Of_Day", "LDT")  # what a CPU counts in nanoseconds: milliseconds in here
MILLISECONDS = ("Time", "Time_Of_Day", *NANOSECONDS)


REFERENCES = ("VARIANT", "ANY", "POINTER")  # what the caller passes, not a copy


class Fault(Exception):
    """A runtime error the CPU would answer with STOP (no error OB in this runner)."""


class Unsupported(Exception):
    """Something the runner does not model: named, never guessed."""


class Struct:
    """Members by name, case-insensitive as in TIA; .types keeps each member's declared type."""

    overlays = {}  # AT: names that are another member's memory (memory.Overlay); not among .values

    def __init__(self, kind="struct", block=None):
        self.kind, self.block = kind, block  # kind: struct | udt | fb | system; block: the FB or instruction
        self.values, self.types, self.names = {}, {}, {}

    def add(self, name, type_, value):
        key = name.upper()
        self.values[key], self.types[key], self.names[key] = value, type_, name

    def has(self, name):
        return name.upper() in self.values or name.upper() in self.overlays

    def get(self, name):
        try:
            return self.values[name.upper()]
        except KeyError:
            if name.upper() in self.overlays:
                return self.overlays[name.upper()].read()
            raise Fault(f"no member {name}") from None

    def set(self, name, value):
        key = name.upper()
        if key not in self.values:
            if key in self.overlays:
                return self.overlays[key].write(value)
            raise Fault(f"no member {name}")
        self.values[key] = coerce(value, self.types[key])

    def items(self):
        return [(self.names[k], v) for k, v in self.values.items()]

    def plain(self):
        return {self.names[k]: plain(v) for k, v in self.values.items()}

    def __repr__(self):
        return f"Struct({self.kind}, {self.plain()})"


class Array:
    def __init__(self, low, items, element):
        self.low, self.items, self.element = low, items, element

    def _at(self, index):
        position = int(index) - self.low
        if not 0 <= position < len(self.items):
            raise Fault(f"array index {index} out of [{self.low}..{self.low + len(self.items) - 1}]")
        return position

    def get(self, index):
        return self.items[self._at(index)]

    def set(self, index, value):
        self.items[self._at(index)] = coerce(value, self.element)

    def plain(self):
        return [plain(v) for v in self.items]


class Reference:
    """What REF(x) gives: where x is, as the way to it from what holds it, so that it stays right when a structure on
    the way is assigned whole. None is NULL."""

    def __init__(self, root, path, type_, text):
        self.root, self.path, self.type, self.text = root, path, type_, text  # path: names and indices

    def holder(self):
        """(what holds the variable, its name or index there)"""
        found = self.root
        for key in self.path[:-1]:
            found = found.get(key)
        return found, self.path[-1]

    def __eq__(self, other):
        return isinstance(other, Reference) and self.root is other.root and self.path == other.path

    def __hash__(self):
        return hash((id(self.root), self.path))

    def plain(self):
        return f"REF({self.text})"


def copied(value, type_=None):
    """The value as an assignment or an input gets it: a struct or an array is copied whole. An instance and
    what a Variant points to stay what they are."""
    if type_ == "Variant" or (isinstance(type_, tuple) and type_[0] == "named" and type_[1].upper() in REFERENCES):
        return value
    if isinstance(value, Array):
        items = [copied(v) for v in value.items] if value.items and isinstance(value.items[0], (Struct, Array)) \
            else list(value.items)
        return Array(value.low, items, value.element)
    if isinstance(value, Struct) and value.kind in ("struct", "udt"):
        found = Struct(value.kind, value.block)
        found.types, found.names = value.types, value.names
        found.values = {k: copied(v) for k, v in value.values.items()}
        return found
    return value


class Opaque(Struct):
    """A variable of a system type the runner does not model (a technology object, say): it may be declared and
    passed on, and the first use of it stops the run with the type's name."""

    def __init__(self, type_):
        super().__init__("opaque")
        self.type = type_

    def has(self, name):
        raise Unsupported(f"the data type {self.type}")

    get = has

    def set(self, name, value):
        raise Unsupported(f"the data type {self.type}")


def plain(value):
    return value.plain() if isinstance(value, (Struct, Array, Reference)) else value


def elementary(type_):
    return type_ if isinstance(type_, str) else None


def coerce(value, type_):
    """The value as stored in a variable of this type."""
    name = elementary(type_)
    if name is None and isinstance(type_, tuple) and type_[0] == "named" and type_[1].upper() in ALIASES:
        name = ALIASES[type_[1].upper()]
    if name is None or isinstance(value, (Struct, Array)):
        return value
    if name == "Bool":
        return bool(value)
    if name in INTEGERS:
        bits, signed = INTEGERS[name]
        if isinstance(value, bool):
            value = int(value)
        if isinstance(value, float):
            if name in MILLISECONDS and value != int(value):
                value = round(value)
            value = int(value)  # an implicit Real -> Int is refused by TIA; the checker says so
        mask = (1 << bits) - 1
        value &= mask
        if signed and value >> (bits - 1):
            value -= 1 << bits
        return value
    if name == "Real":
        return _struct.unpack(">f", _struct.pack(">f", float(value)))[0]
    if name == "LReal":
        return float(value)
    if name in ("String", "WString"):
        return str(value)[:getattr(type_, "length", None) or 254]
    if name in ("Char", "WChar"):
        return (str(value) or "\0")[:1]
    return value


# system types that are another name for an elementary one
ALIASES = {"HW_ANY": "Word", "HW_IO": "Word", "HW_DEVICE": "Word", "HW_SUBMODULE": "Word", "HW_INTERFACE": "Word",
           "HW_HSC": "Word", "HW_PWM": "Word", "CONN_OUC": "Word", "CONN_ANY": "Word", "CONN_PRG": "Byte",
           "PORT": "UInt", "DB_ANY": "UInt", "OB_ANY": "Int", "EVENT_ANY": "DWord"}


def default(name):
    if name == "Bool":
        return False
    if name in INTEGERS:
        return 0
    if name in REALS:
        return 0.0
    if name in ("String", "WString"):
        return ""
    if name in ("Char", "WChar"):
        return " "
    raise Unsupported(f"data type {name}")


# ---- bytes, for I, Q, M and absolute DB addresses (big-endian, as S7) ----
FORMATS = {"SInt": "b", "Int": "h", "DInt": "i", "LInt": "q", "USInt": "B", "UInt": "H", "UDInt": "I",
           "ULInt": "Q", "Byte": "B", "Word": "H", "DWord": "I", "LWord": "Q", "Real": "f", "LReal": "d",
           "Time": "i", "LTime": "q", "Char": "c"}


def read_area(area, address, type_):
    if address.bits == 1:
        byte, bit = divmod(address.first, 8)
        return bool(area[byte] >> bit & 1)
    fmt = FORMATS.get(type_)
    if fmt is None:
        raise Unsupported(f"{type_} at an absolute address")
    byte = address.first // 8
    value = _struct.unpack(">" + fmt, bytes(area[byte:byte + _struct.calcsize(fmt)]))[0]
    return value.decode("latin-1") if fmt == "c" else value


def write_area(area, address, type_, value):
    if address.bits == 1:
        byte, bit = divmod(address.first, 8)
        area[byte] = area[byte] | (1 << bit) if value else area[byte] & ~(1 << bit)
        return
    fmt = FORMATS.get(type_)
    if fmt is None:
        raise Unsupported(f"{type_} at an absolute address")
    value = coerce(value, type_)
    data = _struct.pack(">" + fmt, value.encode("latin-1") if fmt == "c" else value)
    area[address.first // 8:address.first // 8 + len(data)] = data
