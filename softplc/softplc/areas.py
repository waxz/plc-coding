"""A tag of a PLC data type or an array at an address (%I100.0 : "MyStatus"): a view of the bytes of I, Q or M.

Its members lie as in S7's standard layout (layout.py). Reading one reads the area and writing one writes it, so
the tag and an absolute access to the same bytes always agree."""
from sclang.addresses import Address

from .values import FORMATS, Array, Fault, Struct, Unsupported, copied, read_area, write_area

BITS = {"SInt": 8, "USInt": 8, "Byte": 8, "Char": 8, "Int": 16, "UInt": 16, "Word": 16, "Date": 16,
        "DInt": 32, "UDInt": 32, "DWord": 32, "Real": 32, "Time": 32, "Time_Of_Day": 32,
        "LInt": 64, "ULInt": 64, "LWord": 64, "LReal": 64, "LTime": 64}


class _View:
    """What both views do with a part: an elementary one is read from the area, another one is a view itself."""

    def _read(self, part, type_):
        return read_area(self.area, part, type_) if isinstance(part, Address) else part

    def _write(self, part, type_, value):
        if isinstance(part, Address):
            write_area(self.area, part, type_, value)
        else:
            part.assign(value)


class AreaStruct(_View, Struct):
    def __init__(self, area):
        self.area, self.parts = area, {}
        super().__init__("udt")

    values = property(lambda self: {k: self._read(p, self.types[k]) for k, p in self.parts.items()},
                      lambda self, _: None)  # Struct's own dict is not used

    def has(self, name):
        return name.upper() in self.parts

    def get(self, name):
        key = name.upper()
        if key not in self.parts:
            raise Fault(f"no member {name}")
        return self._read(self.parts[key], self.types[key])

    def set(self, name, value):
        key = name.upper()
        if key not in self.parts:
            raise Fault(f"no member {name}")
        self._write(self.parts[key], self.types[key], value)

    def assign(self, value):
        value = copied(value)  # the source may be this memory too
        for key in self.parts:
            self.set(key, value.get(key))


class AreaArray(_View, Array):
    def __init__(self, area, low, element):
        self.area, self.parts = area, []
        super().__init__(low, None, element)

    items = property(lambda self: [self._read(p, self.element) for p in self.parts], lambda self, _: None)

    def _at(self, index):
        position = int(index) - self.low
        if not 0 <= position < len(self.parts):
            raise Fault(f"array index {index} out of [{self.low}..{self.low + len(self.parts) - 1}]")
        return position

    def get(self, index):
        return self._read(self.parts[self._at(index)], self.element)

    def set(self, index, value):
        self._write(self.parts[self._at(index)], self.element, value)

    def assign(self, value):
        value = copied(value)
        for n in range(len(self.parts)):
            self.set(self.low + n, value.items[n])


def view(cpu, address, type_):
    """The view of a variable of this type that starts at the address."""
    return view_of(cpu, cpu.area(address), type_, address.first, address.area)


def view_of(cpu, area, type_, first=0, letter="M"):
    """The view of a variable of this type on any bytes (memory.Window too), from a bit on."""
    at = first

    def word():
        nonlocal at
        at = (at + 15) // 16 * 16

    def place(value, type_):
        """value: a fresh variable of the type, which has the members and bounds worked out."""
        nonlocal at
        if isinstance(value, Struct) and value.kind in ("struct", "udt"):
            word()
            made = AreaStruct(area)
            made.names, made.types = value.names, value.types
            for key, member in value.values.items():
                made.parts[key] = place(member, value.types[key])
            word()
            return made
        if isinstance(value, Array):
            word()
            made = AreaArray(area, value.low, value.element)
            made.parts = [place(item, value.element) for item in value.items]
            word()
            return made
        if type_ == "Bool":
            found = Address(letter, 0, at, 1)
            at += 1
            return found
        if not isinstance(type_, str) or type_ not in BITS or type_ not in FORMATS:
            raise Unsupported(f"{type_} in a tag of a PLC data type")
        at = (at + 7) // 8 * 8
        if BITS[type_] > 8:
            word()
        found = Address(letter, 0, at, BITS[type_])
        at += BITS[type_]
        return found

    return place(cpu.make(type_), type_)
