"""S7's standard (not optimized) memory layout: what Serialize writes and Deserialize reads.

Rules (TIA help, "Memory areas of elementary data types" in standard access):
- Bool takes one bit; Bools in a row share a byte, from bit 0 up;
- Byte, Char, SInt, USInt start at the next whole byte;
- every type of 16 bits or more, String, and every struct or array start on an even byte;
- a struct or array ends on an even byte (padding added);
- String[n]: maximum length, actual length, then n characters;
- numbers are big-endian.

Checked here against an independent hand-written layout (the TCP demo's telegram, 32 bytes); not yet
against a CPU's Serialize. That comparison is in the TCP example's PLCSIM run.
"""
import struct

from .values import NANOSECONDS, Array, Fault, Struct, Unsupported, coerce

BYTE_SIZED = {"Byte": "B", "Char": "c", "SInt": "b", "USInt": "B"}
WORDS = {"Int": "h", "UInt": "H", "Word": "H", "DInt": "i", "UDInt": "I", "DWord": "I", "Real": "f",
         "LInt": "q", "ULInt": "Q", "LWord": "Q", "LReal": "d", "Time": "i", "LTime": "q", "Date": "H",
         "Time_Of_Day": "I", "LTime_Of_Day": "Q", "LDT": "q", "S5Time": "H", "WChar": "H"}


class _Cursor:
    def __init__(self, data=None, start=0):
        self.data = data if data is not None else bytearray()
        self.byte, self.bit = start, 0

    def to_byte(self):
        if self.bit:
            self.byte += 1
            self.bit = 0

    def to_word(self):
        self.to_byte()
        if self.byte % 2:
            self.byte += 1


def _kind(type_):
    if isinstance(type_, str):
        return type_
    return type_[0] if type_ else None


def _struct_types(value, type_):
    """[(name, member type)] of a struct value in declaration order."""
    return [(value.names[key], value.types[key]) for key in value.values]


def write(value, type_, out, start):
    """Writes the value at byte `start` of `out` (a list of ints, the Array's items); returns the end."""
    cursor = _Cursor(start=start)
    buffer = {}

    def put(at, data):
        for n, b in enumerate(data):
            buffer[at + n] = b

    def emit(value, type_):
        kind = _kind(type_)
        if isinstance(value, Struct):
            cursor.to_word()
            for name, member in _struct_types(value, type_):
                if name.startswith("_"):
                    continue  # the runner's own state of a system instance
                emit(value.get(name), member)
            cursor.to_word()
            return
        if isinstance(value, Array):
            cursor.to_word()
            for item in value.items:
                emit(item, value.element)
            cursor.to_word()
            return
        if kind == "Bool":
            at = cursor.byte
            buffer[at] = (buffer.get(at, 0) | (1 << cursor.bit)) if value else (buffer.get(at, 0) & ~(1 << cursor.bit))
            cursor.bit += 1
            if cursor.bit == 8:
                cursor.byte, cursor.bit = cursor.byte + 1, 0
            return
        if kind in BYTE_SIZED:
            cursor.to_byte()
            put(cursor.byte, [ord(value[:1] or "\0") & 0xFF] if kind == "Char" else [coerce(value, kind) & 0xFF])
            cursor.byte += 1
            return
        if kind in WORDS:
            cursor.to_word()
            fmt = WORDS[kind]
            number = ord(value[:1] or "\0") if kind == "WChar" else coerce(value, kind) * (1_000_000 if kind in NANOSECONDS else 1)
            put(cursor.byte, struct.pack(">" + fmt, number if fmt not in "fd" else float(number)))
            cursor.byte += struct.calcsize(fmt)
            return
        if kind in ("String",):
            length = getattr(type_, "length", None) or 254
            cursor.to_word()
            text = str(value).encode("latin-1", "replace")[:length]
            put(cursor.byte, [length, len(text)] + list(text) + [0] * (length - len(text)))
            cursor.byte += 2 + length
            return
        if kind == "WString":
            length = getattr(type_, "length", None) or 254
            cursor.to_word()
            text = str(value)[:length]
            put(cursor.byte, struct.pack(">HH", length, len(text)) + text.encode("utf-16-be", "replace").ljust(2 * length, b"\0"))
            cursor.byte += 4 + 2 * length
            return
        raise Unsupported(f"Serialize of a {type_}")

    emit(value, type_)
    cursor.to_byte()
    if cursor.byte > len(out):
        raise Fault(f"Serialize: {cursor.byte - start} bytes do not fit in an array of {len(out)} (from {start})")
    for at in range(start, cursor.byte):  # padding is written as 0
        out[at] = buffer.get(at, 0) & 0xFF
    return cursor.byte


def read(data, start, value, type_):
    """Reads into `value` (a Struct or Array, filled in place) or returns an elementary value; returns
    (value, end)."""
    cursor = _Cursor(start=start)

    def need(count):
        if cursor.byte + count > len(data):
            raise Fault(f"Deserialize: the array ends before the data type does (needs {cursor.byte + count} bytes)")

    def take(value, type_):
        kind = _kind(type_)
        if isinstance(value, Struct):
            cursor.to_word()
            for name, member in _struct_types(value, type_):
                if name.startswith("_"):
                    continue
                found = take(value.get(name), member)
                if not isinstance(found, (Struct, Array)):
                    value.set(name, found)
            cursor.to_word()
            return value
        if isinstance(value, Array):
            cursor.to_word()
            for n, item in enumerate(value.items):
                found = take(item, value.element)
                if not isinstance(found, (Struct, Array)):
                    value.set(value.low + n, found)
            cursor.to_word()
            return value
        if kind == "Bool":
            need(1)
            found = bool(data[cursor.byte] >> cursor.bit & 1)
            cursor.bit += 1
            if cursor.bit == 8:
                cursor.byte, cursor.bit = cursor.byte + 1, 0
            return found
        if kind in BYTE_SIZED:
            cursor.to_byte()
            need(1)
            found = data[cursor.byte]
            cursor.byte += 1
            return chr(found) if kind == "Char" else coerce(found, kind)
        if kind in WORDS:
            cursor.to_word()
            fmt = WORDS[kind]
            size = struct.calcsize(fmt)
            need(size)
            found = struct.unpack(">" + fmt, bytes(data[cursor.byte:cursor.byte + size]))[0]
            cursor.byte += size
            return chr(found) if kind == "WChar" else found // 1_000_000 if kind in NANOSECONDS else found
        if kind == "String":
            length = getattr(type_, "length", None) or 254
            cursor.to_word()
            need(2 + length)
            actual = min(data[cursor.byte + 1], length)
            found = bytes(data[cursor.byte + 2:cursor.byte + 2 + actual]).decode("latin-1")
            cursor.byte += 2 + length
            return found
        if kind == "WString":
            length = getattr(type_, "length", None) or 254
            cursor.to_word()
            need(4 + 2 * length)
            at = cursor.byte
            actual = min(data[at + 2] << 8 | data[at + 3], length)
            cursor.byte += 4 + 2 * length
            return bytes(data[at + 4:at + 4 + 2 * actual]).decode("utf-16-be", "replace")
        raise Unsupported(f"Deserialize of a {type_}")

    found = take(value, type_)
    cursor.to_byte()
    return found, cursor.byte
