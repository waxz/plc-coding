"""S7 communication (PUT/GET, port 102) with the soft CPU, as snap7, the web monitor and HMIs speak it to an S7-1500.

    %I, %Q, %M     the CPU's own bytes
    %DBn           data blocks that have a number and "S7_Optimized_Access := 'FALSE'", in S7's standard layout

As on a CPU, an optimized data block has no addresses and is not reachable here (OPC UA reaches it by name). The
numbers come from tia-project.json, or softplc.json {"numbers": {"Data": 5}}. S7 has no login: it listens on this
machine only unless told otherwise.

The requests are answered between two cycles: the areas are locked while the program runs.
"""
import os
import struct

from .layout import BYTE_SIZED, WORDS, _Cursor
from .values import ALIASES, NANOSECONDS, Array, Struct, Unsupported

MAX_BYTES = 65536
RUN, STOP = 8, 4


def fields(value):
    """([(byte, bit, kind, length, get, set)], size) of a data block's value, in S7's standard layout."""
    cursor = _Cursor()
    found = [place[1:] for place in places(value, "", cursor)]
    cursor.to_byte()
    return found, cursor.byte


def places(value, name="", cursor=None):
    """(name, byte, bit, kind, length, get, set) of each elementary member, named as cpu.leaves() does. At one whose
    layout is not known it raises Unsupported: what comes before has its place, what follows has none."""
    cursor = cursor or _Cursor()

    def emit(path, value, type_, get, put):
        if isinstance(value, Struct):
            if value.kind not in ("struct", "udt", "fb"):
                raise Unsupported(f"the layout of a system data type ({value.kind}) is not known")
            cursor.to_word()
            for key in value.values:
                name = value.names[key]
                if not name.startswith("_"):
                    yield from emit(f'{path}."{name}"', value.get(name), value.types[key], lambda s=value, n=name: s.get(n), lambda v, s=value, n=name: s.set(n, v))
            cursor.to_word()
            return
        if isinstance(value, Array):
            cursor.to_word()
            for n, item in enumerate(value.items):
                at = value.low + n
                yield from emit(f"{path}[{n}]", item, value.element, lambda a=value, i=at: a.get(i), lambda v, a=value, i=at: a.set(i, v))
            cursor.to_word()
            return
        kind = type_
        if isinstance(type_, tuple) and type_[0] == "named":
            kind = ALIASES.get(type_[1].upper())
        length = 0
        if kind == "Bool":
            yield path, cursor.byte, cursor.bit, kind, 1, get, put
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
        yield path, cursor.byte, None, str(kind), length, get, put
        cursor.byte += length

    yield from emit(name, value, None, None, None)


def _encode(kind, length, value):
    if kind == "String":
        text = str(value).encode("latin-1", "replace")[:length - 2]
        return bytes([length - 2, len(text)]) + text + bytes(length - 2 - len(text))
    if kind == "WString":
        text = str(value)[:(length - 4) // 2]
        return (struct.pack(">HH", (length - 4) // 2, len(text)) + text.encode("utf-16-be", "replace")).ljust(length, b"\0")[:length]
    if kind == "WChar":
        return struct.pack(">H", ord(str(value)[:1] or "\0") & 0xFFFF)
    if kind in NANOSECONDS:
        value = int(value) * 1_000_000  # milliseconds in here
    if kind == "Char":
        return (str(value) or "\0")[:1].encode("latin-1", "replace")
    if kind in BYTE_SIZED:
        return struct.pack(">B", int(value) & 0xFF)
    fmt = WORDS[kind]
    if fmt in "fd":
        return struct.pack(">" + fmt, float(value))
    size = struct.calcsize(fmt)
    return (int(value) & ((1 << 8 * size) - 1)).to_bytes(size, "big")


def _decode(kind, data):
    if kind == "String":
        return bytes(data[2:2 + min(data[1], len(data) - 2)]).decode("latin-1")
    if kind == "WString":
        held = min(struct.unpack_from(">H", data, 2)[0], (len(data) - 4) // 2)
        return bytes(data[4:4 + 2 * held]).decode("utf-16-be", "replace")
    if kind == "WChar":
        return chr(struct.unpack(">H", bytes(data))[0])
    if kind in NANOSECONDS:
        return struct.unpack(">" + WORDS[kind], bytes(data))[0] // 1_000_000
    if kind == "Char":
        return bytes(data[:1]).decode("latin-1")
    if kind in BYTE_SIZED:
        return struct.unpack(">" + BYTE_SIZED[kind], bytes(data))[0]
    return struct.unpack(">" + WORDS[kind], bytes(data))[0]


def is_optimized(program, block):
    """Whether TIA would give the block optimized access: its default, unless its source (or, for an instance
    data block, its function block's) says FALSE."""
    for found in (block, program.block(block.type[1], ("FB",)) if block.type and block.type[0] == "named" else None):
        said = getattr(found, "optimized", None)
        if said is not None:
            return said
    return True


class _DataBlock:
    """A data block's bytes beside its value: what a client wrote goes in, what the program changed comes out."""

    def __init__(self, value):
        self.fields, size = fields(value)
        self.bytes = bytearray(max(size + size % 2, 2))
        self.publish()
        self.published = bytes(self.bytes)

    def take(self):
        if self.bytes == self.published:
            return
        for byte, bit, kind, length, _, put in self.fields:
            if bit is None:
                if self.bytes[byte:byte + length] != self.published[byte:byte + length]:
                    put(_decode(kind, self.bytes[byte:byte + length]))
            elif (self.bytes[byte] ^ self.published[byte]) >> bit & 1:
                put(bool(self.bytes[byte] >> bit & 1))

    def publish(self):
        for byte, bit, kind, length, get, _ in self.fields:
            if bit is None:
                self.bytes[byte:byte + length] = _encode(kind, length, get())
            elif get():
                self.bytes[byte] |= 1 << bit
            else:
                self.bytes[byte] &= ~(1 << bit) & 0xFF
        self.published = bytes(self.bytes)


class S7Server:
    """A link of the serving loop (opcua.Server): before_cycle() and after_cycle() around every cycle."""

    def __init__(self, cpu, host="127.0.0.1", port=102, say=print):
        self.cpu, self.host, self.port, self.say = cpu, host, port, say
        self.server, self.blocks, self.areas, self.held = None, {}, [], False

    def start(self):
        try:
            from snap7.server import Server
            from snap7.type import SrvArea
        except ImportError:
            raise RuntimeError("serving over S7 needs python-snap7: pip install python-snap7") from None
        self.server = Server()
        self.areas = [(SrvArea.PE, 0), (SrvArea.PA, 0), (SrvArea.MK, 0)]
        for (area, index), data in zip(self.areas, (self.cpu.inputs, self.cpu.outputs, self.cpu.memory)):
            self.server.register_area(area, index, data)  # the CPU's own bytes, not a copy
        unserved = []
        for block in self.cpu.program.blocks.values():
            if block.kind != "DB":
                continue
            number = self.cpu.program.number(block)
            try:
                if is_optimized(self.cpu.program, block):
                    continue
                if not number:
                    raise Unsupported("it has no number")
                found = _DataBlock(self.cpu.dbs[block.name.upper()])
                if len(found.bytes) > MAX_BYTES:
                    raise Unsupported("it is longer than 64 KB")
            except Unsupported as error:
                unserved.append(f"{block.name} ({error})")
                continue
            self.blocks[int(number)] = found
            self.areas.append((SrvArea.DB, int(number)))
            self.server.register_area(SrvArea.DB, int(number), found.bytes)
        try:
            self.server.start_to(self.host, self.port)
        except Exception as error:
            hint = ""
            if os.name == "posix" and self.port < 1024:
                hint = "; a port below 1024 needs root on Linux: use a higher one, such as --s7-port 1102"
            raise RuntimeError(f"S7 on port {self.port}: {error}{hint}") from error
        self.say(f"softplc: S7 on {self.host}:{self.port}, I, Q, M and data blocks {', '.join(f'DB{n}' for n in sorted(self.blocks)) or 'none'}")
        if unserved:
            self.say(f"softplc: not reachable over S7: {', '.join(unserved[:10])}{' ...' if len(unserved) > 10 else ''}")
        return self

    def before_cycle(self):
        for area, index in self.areas:
            self.server.lock_area(area, index)
        self.held = True
        for block in self.blocks.values():
            block.take()

    def after_cycle(self):
        try:
            for block in self.blocks.values():
                block.publish()
            self.server.set_cpu_status(RUN if self.cpu.state == "RUN" else STOP)
        finally:
            self.release()

    def release(self):
        if self.held:
            self.held = False
            for area, index in self.areas:
                self.server.unlock_area(area, index)

    def stop(self):
        if self.server:
            self.release()
            self.server.stop()
