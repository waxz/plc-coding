"""A variable's memory in S7's standard layout, read and written by the byte: what AT overlays, "DB".DBW0 and
PEEK/POKE work on. The values stay where they are (Struct, Array); bytes are made from them and put back.

Padding bytes and the unused part of a String hold nothing: they read 0, and what is written there is lost.
"""
import struct

from sclang.addresses import Address

from .layout import BYTE_SIZED, WORDS, _Cursor
from .s7 import _decode, _encode
from .values import ALIASES, Array, Fault, Struct, Unsupported, read_area, write_area

WHOLE = {1: "Byte", 2: "Word", 4: "DWord", 8: "LWord"}


class Layout:
    """Where each elementary value of a variable lies: [(byte, bit, kind, length, path)], and the size in bytes.
    A path is the keys from the variable down to the value: the same for every variable of this shape."""

    def __init__(self, value, type_=None):
        self.fields = []
        cursor = _Cursor()

        def emit(value, type_, path):
            if isinstance(value, Struct):
                if value.kind not in ("struct", "udt", "fb"):
                    raise Unsupported(f"the layout of a system data type ({value.kind}) is not known")
                cursor.to_word()
                for key, item in value.values.items():
                    name = value.names[key]
                    if not name.startswith("_"):
                        emit(item, value.types[key], (*path, name))
                cursor.to_word()
                return
            if isinstance(value, Array):
                cursor.to_word()
                for n, item in enumerate(value.items):
                    emit(item, value.element, (*path, value.low + n))
                cursor.to_word()
                return
            kind = type_
            if isinstance(type_, tuple) and type_[0] == "named":
                kind = ALIASES.get(type_[1].upper())
            if kind == "Bool":
                self.fields.append((cursor.byte, cursor.bit, "Bool", 1, path))
                cursor.bit += 1
                if cursor.bit == 8:
                    cursor.byte, cursor.bit = cursor.byte + 1, 0
                return
            if kind in BYTE_SIZED:
                cursor.to_byte()
                length = 1
            elif kind in WORDS:
                cursor.to_word()
                length = struct.calcsize(WORDS[kind])
            elif kind in ("String", "WString"):
                cursor.to_word()
                length = getattr(type_, "length", None) or 254
                length = 2 + length if kind == "String" else 4 + 2 * length  # two lengths of two bytes, then UTF-16
            else:
                raise Unsupported(f"{type_} has no place in S7's standard layout here")
            self.fields.append((cursor.byte, None, str(kind), length, path))
            cursor.byte += length

        emit(value, type_, ())
        cursor.to_byte()
        self.size = cursor.byte
        self.at = [[] for _ in range(self.size)]  # byte -> the fields that lie on it
        for n, (byte, _, _, length, _) in enumerate(self.fields):
            for here in range(byte, byte + length):
                self.at[here].append(n)


class Mapped:
    """The bytes of one variable. root() gives it now (a Struct or an Array, or for an elementary variable a
    Place), so a member that was assigned as a whole is found again."""

    def __init__(self, layout, root, name):
        self.layout, self.root, self.name = layout, root, name

    def _place(self, path):
        holder = self.root()
        if not path:
            return holder.get, holder.set
        for key in path[:-1]:
            holder = holder.get(key)
        return lambda: holder.get(path[-1]), lambda value: holder.set(path[-1], value)

    def _fields(self, start, count):
        if start < 0 or count < 0 or start + count > self.layout.size:
            raise Fault(f"access to byte {start}..{start + count - 1} of {self.name}, which has {self.layout.size} bytes")
        found = sorted({n for here in range(start, start + count) for n in self.layout.at[here]})
        return [self.layout.fields[n] for n in found]

    def read(self, start, count):
        out = bytearray(count)
        for byte, bit, kind, length, path in self._fields(start, count):
            get, _ = self._place(path)
            if bit is not None:
                out[byte - start] |= bool(get()) << bit
                continue
            data = _encode(kind, length, get())
            for n in range(max(byte, start), min(byte + length, start + count)):
                out[n - start] = data[n - byte]
        return out

    def write(self, start, data):
        for byte, bit, kind, length, path in self._fields(start, len(data)):
            get, set_ = self._place(path)
            if bit is not None:
                set_(bool(data[byte - start] >> bit & 1))
                continue
            held = bytearray(_encode(kind, length, get()))
            for n in range(max(byte, start), min(byte + length, start + len(data))):
                held[n - byte] = data[n - start]
            set_(_decode(kind, held))


class Window:
    """A Mapped as the areas of areas.py and values.read_area see one: bytes by index or slice."""

    def __init__(self, mapped):
        self.mapped = mapped

    def __getitem__(self, at):
        if isinstance(at, slice):
            return self.mapped.read(at.start, at.stop - at.start)
        return self.mapped.read(at, 1)[0]

    def __setitem__(self, at, value):
        if isinstance(at, slice):
            self.mapped.write(at.start, value)
        else:
            self.mapped.write(at, bytes([value & 0xFF]))


class Overlay:
    """b AT w : ... : the variable b is the bytes of the variable w, seen as b's data type."""

    def __init__(self, cpu, owner, target, type_, layout, size, name):
        value = owner.values[target]
        if isinstance(value, (Struct, Array)):
            root = lambda: owner.values[target]  # noqa: E731 - it may be assigned as a whole
        else:
            place = _Held(owner, target)
            root = lambda: place  # noqa: E731
        self.type, self.window = type_, Window(Mapped(layout, root, name))
        shape = cpu.make(type_)
        if isinstance(shape, (Struct, Array)):
            from .areas import view_of
            self.view, self.address = view_of(cpu, self.window, type_), None
        else:
            kind = ALIASES.get(type_[1].upper()) if isinstance(type_, tuple) else type_
            if kind != "Bool" and kind not in WHOLE.values() and kind not in BYTE_SIZED and kind not in WORDS:
                raise Unsupported(f"{name}: an overlay of the data type {type_}")
            self.view, self.address, self.kind = None, Address("M", 0, 0, 1 if kind == "Bool" else size * 8), kind

    def read(self):
        return self.view if self.address is None else read_area(self.window, self.address, self.kind)

    def write(self, value):
        if self.address is None:
            self.view.assign(value)
        else:
            write_area(self.window, self.address, self.kind, value)


class _Held:
    """An elementary member as a Mapped's root."""

    def __init__(self, owner, key):
        self.owner, self.key = owner, key

    def get(self):
        return self.owner.values[self.key]

    def set(self, value):
        self.owner.set(self.key, value)


# ---- PEEK, POKE ----
AREAS = {0x81: "inputs", 0x82: "outputs", 0x83: "memory"}


def area_bytes(cpu, area, number):
    """(bytes to index or slice, what to call it) of a memory area of PEEK and POKE."""
    if area in AREAS:
        return getattr(cpu, AREAS[area]), f"%{'IQM'[area - 0x81]}"
    if area == 0x84:
        return Window(cpu.mapped_number(number)), f"DB{number}"
    raise Fault(f"PEEK/POKE: there is no area 16#{area:02X} (16#81 I, 16#82 Q, 16#83 M, 16#84 a data block)")


def read_bytes(cpu, area, number, start, count):
    held, name = area_bytes(cpu, area, number)
    if start < 0 or (area in AREAS and start + count > len(held)):
        raise Fault(f"PEEK: byte {start} is outside {name}")
    return bytes(held[start:start + count])


def write_bytes(cpu, area, number, start, data):
    held, name = area_bytes(cpu, area, number)
    if start < 0 or (area in AREAS and start + len(data) > len(held)):
        raise Fault(f"POKE: byte {start} is outside {name}")
    held[start:start + len(data)] = data
