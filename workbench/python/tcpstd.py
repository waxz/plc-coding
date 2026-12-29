"""The PC side of the TCP library (library/tcpstd), and the generator of its serializers.

    python -m tcpstd generate My.udt [-o MyCodec.scl] [--layout packed|s7|fieldbus] [--types FOLDER] [--rename onx=on]
    python -m tcpstd table    My.udt [--layout ...]            where each member is in the bytes

generate writes two functions for the data type "My", for a payload in a "Tcp_typeBuffer":

    #end := "My_ToBytes"(start := 0, little := FALSE, value := #my, buffer := #tx);                  // UDT -> bytes
    #end := "My_FromBytes"(start := 0, length := #len, little := FALSE, buffer := #rx, value := #my);  // bytes -> UDT

Both return the offset after the image, or -1 when it does not fit (then nothing is written). The byte order is
chosen in the call: little := FALSE is S7's own (high byte first).

Layouts:
    packed     the members in their order without gaps; Bools in a row share bytes, bit 0 first
    s7         S7's standard layout, as Serialize writes it: words, structs and arrays on even bytes
    fieldbus   robot_studio's image: every Bool first, then the values grouped by type, "clock" last

In Python: Layout.of("My.udt").pack({"speed": 1.5}, little=False) and .unpack(data); FORMATS, encode, Parser are the
frames of "Tcp_Format".
"""
import argparse
import re
import struct
import sys
import zlib
from dataclasses import dataclass, replace
from pathlib import Path

from sclang.parser import parse
from tcpframe import crc16

BUFFER = 2048


# ---- frames: library/tcpstd/Tcp_typeFormat ----
@dataclass(frozen=True)
class Format:
    head: bytes = b""
    header: int = 0  # bytes before the payload
    length_at: int = -1
    length_size: int = 0
    length_add: int = 0
    little: bool = False
    type_at: int = -1
    node_at: int = -1
    fixed: int = 0
    max_payload: int = 2048
    crc_from: int = -1
    tail: bytes = b""


FORMATS = {
    "fieldbus": Format(head=b"\x12\x34\x56\x78", header=10, length_at=6, length_size=4, type_at=5, node_at=4,
                       max_payload=65536, tail=b"\x12\x34\x56\x78"),
    "line": Format(tail=b"\r\n"),
    "tcpframe": Format(head=b"\xA5\x5A", header=4, length_at=2, length_size=2, max_payload=1018, crc_from=2),
    "modbus": Format(header=6, length_at=4, length_size=2, max_payload=254),
}
KINDS = {"fieldbus": 1, "line": 2, "tcpframe": 3, "modbus": 4}  # "Tcp_Format"'s


def format_of(name, little=False):
    found = FORMATS[name]
    return replace(found, little=little) if name == "fieldbus" else found


def encode(form, payload, type=0, node=0):
    """One frame, as "Tcp_Build" makes it."""
    if len(payload) > form.max_payload or form.fixed and len(payload) != form.fixed:
        raise ValueError(f"a payload of {len(payload)} bytes does not fit this format")
    header = bytearray(form.header)
    header[:len(form.head)] = form.head
    if form.node_at >= 0:
        header[form.node_at] = node
    if form.type_at >= 0:
        header[form.type_at] = type
    if form.length_at >= 0:
        header[form.length_at:form.length_at + form.length_size] = (len(payload) - form.length_add).to_bytes(
            form.length_size, "little" if form.little else "big")
    body = bytes(header) + bytes(payload)
    if form.crc_from >= 0:
        body += struct.pack(">H", crc16(body[form.crc_from:]))
    return body + form.tail


class Parser:
    """Frames out of a byte stream, with "Tcp_Parser"'s rules: feed(data) -> [(type, node, payload)]."""

    def __init__(self, form):
        self.form, self.buffer, self.dropped, self.bad = form, bytearray(), 0, 0

    def _drop(self, bad=False):
        del self.buffer[:1]
        self.dropped += 1
        self.bad += bad

    def feed(self, data):
        self.buffer += data
        form, buffer, found = self.form, self.buffer, []
        while buffer:
            if not buffer.startswith(form.head[:len(buffer)]):
                self._drop()
                continue
            if len(buffer) < form.header:
                break
            if form.length_at >= 0:
                size = int.from_bytes(buffer[form.length_at:form.length_at + form.length_size],
                                      "little" if form.little else "big") + form.length_add
                if not 0 <= size <= form.max_payload:
                    self._drop(True)
                    continue
            elif form.fixed:
                size = form.fixed
            else:
                size = buffer.find(form.tail, form.header) - form.header
                if size < 0:
                    break
            end = form.header + size
            total = end + (2 if form.crc_from >= 0 else 0) + len(form.tail)
            if len(buffer) < total:
                break
            good = buffer[total - len(form.tail):total] == form.tail
            if form.crc_from >= 0:
                good = good and struct.pack(">H", crc16(buffer[form.crc_from:end])) == buffer[end:end + 2]
            if not good:
                self._drop(True)
                continue
            found.append((buffer[form.type_at] if form.type_at >= 0 else 0,
                          buffer[form.node_at] if form.node_at >= 0 else 0, bytes(buffer[form.header:end])))
            del buffer[:total]
        return found


# ---- the bytes of a data type ----
# type -> (bytes, struct code, what the SCL functions carry it as, bytes -> type, type -> bytes)
TYPES = {
    "Byte": (1, "B", "Byte", "{}", "{}"),
    "USInt": (1, "B", "Byte", "BYTE_TO_USINT({})", "USINT_TO_BYTE({})"),
    "SInt": (1, "b", "Byte", "BYTE_TO_SINT({})", "SINT_TO_BYTE({})"),
    "Char": (1, "c", "Byte", "BYTE_TO_CHAR({})", "CHAR_TO_BYTE({})"),
    "Word": (2, "H", "Word", "{}", "{}"),
    "UInt": (2, "H", "Word", "WORD_TO_UINT({})", "UINT_TO_WORD({})"),
    "Int": (2, "h", "Word", "WORD_TO_INT({})", "INT_TO_WORD({})"),
    "DWord": (4, "I", "DWord", "{}", "{}"),
    "UDInt": (4, "I", "DWord", "DWORD_TO_UDINT({})", "UDINT_TO_DWORD({})"),
    "DInt": (4, "i", "DWord", "DWORD_TO_DINT({})", "DINT_TO_DWORD({})"),
    "Real": (4, "f", "DWord", "DWORD_TO_REAL({})", "REAL_TO_DWORD({})"),
    "Time": (4, "i", "DWord", "DINT_TO_TIME(DWORD_TO_DINT({}))", "DINT_TO_DWORD(TIME_TO_DINT({}))"),
    "LWord": (8, "Q", "LWord", "{}", "{}"),
    "ULInt": (8, "Q", "LWord", "LWORD_TO_ULINT({})", "ULINT_TO_LWORD({})"),
    "LInt": (8, "q", "LWord", "LWORD_TO_LINT({})", "LINT_TO_LWORD({})"),
    "LReal": (8, "d", "LWord", "LWORD_TO_LREAL({})", "LREAL_TO_LWORD({})"),
}
FIELDBUS = {"Bool": "BIT", "Byte": "BYTE", "USInt": "BYTE", "Word": "WORD", "UInt": "WORD", "Int": "INT",
            "DWord": "DWORD", "UDInt": "DWORD", "DInt": "DINT", "Real": "REAL", "LWord": "LWORD", "ULInt": "LWORD",
            "LReal": "LREAL"}
FIELDBUS_ORDER = ["BYTE", "WORD", "INT", "DWORD", "DINT", "REAL", "LWORD", "LREAL"]
LOOP_FROM = 5  # an array of at least this many values is read and written in a FOR loop
LEAF_LIMIT = 4000


@dataclass(frozen=True)
class Leaf:
    path: tuple  # member names and array indices: ("belt", 2, "speed")
    type: str
    byte: int = 0
    bit: int = -1  # of a Bool
    length: int = 0  # of a String

    @property
    def size(self):
        return 2 + self.length if self.type == "String" else 1 if self.type == "Bool" else TYPES[self.type][0]


def scl_path(path):
    text = ""
    for n, part in enumerate(path):
        if isinstance(part, int):
            follows = n and isinstance(path[n - 1], int)
            text = text[:-1] + f", {part}]" if follows else text + f"[{part}]"
        else:
            text += "." + (part if re.fullmatch(r"[A-Za-z_]\w*", part) else f'"{part}"')
    return text


class Layout:
    """Where every elementary member of a data type is in the bytes."""

    def __init__(self, name, type_, types, layout="packed", rename=None):
        self.name, self.kind, self.leaves, self.size = name, layout, [], 0
        self.rename = rename or {}
        self._types = types
        tree = []
        self._walk(type_, (), tree, ())
        if layout == "fieldbus":
            self._fieldbus([item for item in tree if isinstance(item, Leaf)])
        elif layout in ("packed", "s7"):
            self._in_order(tree, layout == "s7")
        else:
            raise ValueError(f"no layout {layout}: packed, s7 or fieldbus")

    @classmethod
    def of(cls, path, layout="packed", types=None, name=None, rename=None):
        """The layout of a data type in a .udt file; the types it uses come from the same file, its folder, or `types`."""
        path = Path(path)
        own = [b for b in parse(path.read_text(encoding="utf-8-sig")) if b.kind == "UDT"]
        known = {}
        for file in sorted(Path(types or path.parent).rglob("*.udt")):
            known.update({b.name.upper(): b for b in parse(file.read_text(encoding="utf-8-sig")) if b.kind == "UDT"})
        known.update({b.name.upper(): b for b in own})
        chosen = [b for b in own if name is None or b.name.upper() == name.upper()]
        if not chosen:
            raise ValueError(f"{path.name}: no data type{' ' + name if name else ''} in it")
        return cls(chosen[-1].name, chosen[-1].type, known, layout, rename)

    def _walk(self, type_, path, tree, seen):
        """Leaves in declaration order, with "align" before and after every struct and array."""
        shown = scl_path(path)[1:] or self.name
        if len(tree) > LEAF_LIMIT * 2:
            raise ValueError(f"{self.name} has more than {LEAF_LIMIT} values")
        if isinstance(type_, str):
            if type_ == "String":
                tree.append(Leaf(path, "String", length=getattr(type_, "length", None) or 254))
            elif type_ == "Bool" or type_ in TYPES:
                tree.append(Leaf(path, str(type_)))
            else:
                raise ValueError(f"{shown}: {type_} is not serialized")
        elif type_ and type_[0] == "struct":
            tree.append("align")
            for member in type_[1].values():
                self._walk(member.type, (*path, member.name), tree, seen)
            tree.append("align")
        elif type_ and type_[0] == "array":
            if not type_[2] or None in type_[2]:
                raise ValueError(f"{shown}: the array's bounds are not numbers")
            tree.append("align")

            def element(bounds, at):
                if not bounds:
                    self._walk(type_[1], at, tree, seen)
                    return
                for n in range(bounds[0][0], bounds[0][1] + 1):
                    element(bounds[1:], (*at, n))
            element(type_[2], path)
            tree.append("align")
        elif type_ and type_[0] == "named" and type_[1].upper() in self._types and type_[1].upper() not in seen:
            self._walk(self._types[type_[1].upper()].type, path, tree, (*seen, type_[1].upper()))
        else:
            raise ValueError(f"{shown}: the data type {type_[1] if type_ else '?'} is not known here")

    def _in_order(self, tree, aligned):
        at, bit = 0, 0
        for item in tree:
            boolean = isinstance(item, Leaf) and item.type == "Bool"
            if bit and not boolean and (aligned or item != "align"):
                at, bit = at + 1, 0
            if item == "align":
                at += at % 2 if aligned else 0
                continue
            if boolean:
                self.leaves.append(replace(item, byte=at, bit=bit))
                at, bit = (at + 1, 0) if bit == 7 else (at, bit + 1)
                continue
            if aligned and (item.type == "String" or item.size > 1):
                at += at % 2
            self.leaves.append(replace(item, byte=at))
            at += item.size
        self.size = at + (1 if bit else 0)

    def _fieldbus(self, leaves):
        for leaf in leaves:
            if leaf.type not in FIELDBUS or not 2 <= len(leaf.path) <= 3 or not isinstance(leaf.path[1], str) or \
                    not all(isinstance(p, int) for p in leaf.path[2:]):
                raise ValueError(f"{scl_path(leaf.path)[1:]}: a fieldbus image has devices with fields of "
                                 f"{', '.join(FIELDBUS)}, or one-dimensional arrays of them")
        at = 0
        for part in ([x for x in leaves if x.path[0] != "clock"], [x for x in leaves if x.path[0] == "clock"]):
            bits = [x for x in part if x.type == "Bool"]
            values = [x for x in part if x.type != "Bool"]
            if not values or values[0].path[0] != "clock":
                values.sort(key=lambda x: FIELDBUS_ORDER.index(FIELDBUS[x.type]))
            place, last = 0, None
            for leaf in [x for x in bits if len(x.path) == 2] + [x for x in bits if len(x.path) == 3]:
                if len(leaf.path) == 3 and leaf.path[:2] != last:  # an array starts on a byte of its own
                    place, last = (place + 7) // 8 * 8, leaf.path[:2]
                self.leaves.append(replace(leaf, byte=at + place // 8, bit=place % 8))
                place += 1
            at += (place + 7) // 8
            for leaf in values:
                self.leaves.append(replace(leaf, byte=at))
                at += leaf.size
        self.size = at

    @property
    def fingerprint(self):
        """The fieldbus's LAYOUT_CHECK value of this image."""
        if self.kind != "fieldbus":
            return None
        first = {}
        for leaf in self.leaves:
            if len(leaf.path) == 3:
                first[leaf.path[:2]] = min(first.get(leaf.path[:2], leaf.path[2]), leaf.path[2])

        def shown(leaf):
            field = self.rename.get(leaf.path[1], leaf.path[1])
            index = f"[{leaf.path[2] - first[leaf.path[:2]]}]" if len(leaf.path) == 3 else ""
            return f"{leaf.byte}.{leaf.bit}:{FIELDBUS[leaf.type]}:{leaf.path[0]}/{field}{index}"
        return zlib.crc32(";".join(map(shown, self.leaves)).encode())

    # ---- in Python ----
    def pack(self, values, little=False):
        """{member: value} (structs as dicts, arrays as lists or {index: value}) -> bytes. What is missing is 0."""
        out, order = bytearray(self.size), "<" if little else ">"
        lows = self._lows()
        for leaf in self.leaves:
            value = values
            for n, part in enumerate(leaf.path):
                if isinstance(value, (list, tuple)):
                    part -= lows[leaf.path[:n]]
                    value = value[part] if 0 <= part < len(value) else None
                else:
                    value = (value or {}).get(part)
                if value is None:
                    break
            if leaf.type == "Bool":
                out[leaf.byte] |= bool(value) << leaf.bit
            elif leaf.type == "String":
                text = (value or "").encode("latin-1", "replace")[:leaf.length]
                out[leaf.byte:leaf.byte + leaf.size] = bytes((leaf.length, len(text))) + text.ljust(leaf.length, b"\0")
            elif leaf.type == "Char":
                out[leaf.byte] = ord((value or "\0")[0]) & 0xFF
            else:
                struct.pack_into(order + TYPES[leaf.type][1], out, leaf.byte, value or 0)
        return bytes(out)

    def unpack(self, data, little=False):
        """bytes -> {member: value}, arrays as lists."""
        if len(data) < self.size:
            raise ValueError(f"{self.name} has {self.size} bytes, not {len(data)}")
        order, found = "<" if little else ">", {}
        for leaf in self.leaves:
            if leaf.type == "Bool":
                value = bool(data[leaf.byte] >> leaf.bit & 1)
            elif leaf.type == "String":
                length = min(data[leaf.byte + 1], leaf.length)
                value = bytes(data[leaf.byte + 2:leaf.byte + 2 + length]).decode("latin-1")
            else:
                value = struct.unpack_from(order + TYPES[leaf.type][1], data, leaf.byte)[0]
                value = value.decode("latin-1") if leaf.type == "Char" else value
            holder = found
            for part in leaf.path[:-1]:
                holder = holder.setdefault(part, {})
            holder[leaf.path[-1]] = value

        def lists(value):
            if not isinstance(value, dict):
                return value
            if value and all(isinstance(k, int) for k in value):
                return [lists(value[k]) for k in sorted(value)]
            return {k: lists(v) for k, v in value.items()}
        return lists(found)

    def _lows(self):
        lows = {}
        for leaf in self.leaves:
            for n, part in enumerate(leaf.path):
                if isinstance(part, int):
                    lows[leaf.path[:n]] = min(part, lows.get(leaf.path[:n], part))
        return lows

    def table(self):
        lines = [f"{self.name}: {self.size} bytes, {self.kind}"
                 + (f", fingerprint {self.fingerprint:08X}" if self.kind == "fieldbus" else "")]
        for leaf in self.leaves:
            place = f"{leaf.byte}.{leaf.bit}" if leaf.type == "Bool" else str(leaf.byte)
            type_ = f"String[{leaf.length}]" if leaf.type == "String" else leaf.type
            lines.append(f"{place:>8}  {type_:<12} {scl_path(leaf.path)[1:]}")
        return "\n".join(lines)

    # ---- in SCL ----
    def _groups(self):
        """[[leaf, ...]]: the Bools of one byte, the values of one array in a row, or one leaf alone."""
        groups = []
        for leaf in self.leaves:
            last = groups[-1][-1] if groups else None
            together = last is not None and last.type == leaf.type and (
                leaf.byte == last.byte if leaf.type == "Bool" else
                leaf.type != "String" and isinstance(leaf.path[-1], int) and leaf.path[:-1] == last.path[:-1]
                and leaf.path[-1] == last.path[-1] + 1 and leaf.byte == last.byte + leaf.size)
            groups[-1].append(leaf) if together else groups.append([leaf])
        found = []
        for group in groups:
            loop = group[0].type != "Bool" and len(group) >= LOOP_FROM
            found += [group] if loop or group[0].type == "Bool" else [[leaf] for leaf in group]
        return found

    def scl(self, source=""):
        """The two functions."""
        reads, writes, loops, bits, texts = [], [], False, False, False
        for group in self._groups():
            leaf, path = group[0], "#value" + scl_path(group[0].path)
            place = f"#start + {leaf.byte}" if leaf.byte else "#start"
            if leaf.type == "Bool":
                bits = True
                writes.append("#bits := 16#00;")
                for one in group:
                    member, mask = "#value" + scl_path(one.path), f"16#{1 << one.bit:02X}"
                    reads.append(f"{member} := (#buffer.data[{place}] AND {mask}) <> 16#00;")
                    writes += [f"IF {member} THEN", f"   #bits := #bits OR {mask};", "END_IF;"]
                writes.append(f"#buffer.data[{place}] := #bits;")
                continue
            if leaf.type == "String":
                texts = loops = True
                first = f"#start + {leaf.byte + 2}"
                reads += [f"#n := BYTE_TO_DINT(#buffer.data[#start + {leaf.byte + 1}]);",
                          f"IF #n > {leaf.length} THEN", f"   #n := {leaf.length};", "END_IF;",
                          f"{path} := '';", "IF #n > 0 THEN",
                          f"   Chars_TO_Strg(Chars := #buffer.data, pChars := {first}, Cnt := DINT_TO_UINT(#n), Strg => {path});",
                          "END_IF;"]
                writes += [f"#buffer.data[{place}] := {leaf.length};",
                           f"#buffer.data[#start + {leaf.byte + 1}] := INT_TO_BYTE(LEN({path}));",
                           f"FOR #i := 0 TO {leaf.length - 1} DO", f"   #buffer.data[{first} + #i] := 16#00;", "END_FOR;",
                           f"IF LEN({path}) > 0 THEN",
                           f"   Strg_TO_Chars(Strg := {path}, pChars := {first}, Cnt => #count, Chars := #buffer.data);",
                           "END_IF;"]
                continue
            size, _, carrier, read, write = TYPES[leaf.type]
            indent = ""
            if len(group) > 1:
                loops, indent = True, "   "
                low, high = leaf.path[-1], group[-1].path[-1]
                head = f"FOR #i := {low} TO {high} DO"
                reads.append(head)
                writes.append(head)
                index = f"#i - {low}" if low > 0 else f"#i + {-low}" if low else "#i"
                offset = f"({index}) * {size}" if size > 1 and low else f"#i * {size}" if size > 1 else index
                place = f"{place} + {offset}"
                path = re.sub(r"-?\d+\]$", "#i]", path)
            if carrier == "Byte":
                reads.append(f"{indent}{path} := {read.format(f'#buffer.data[{place}]')};")
                writes.append(f"{indent}#buffer.data[{place}] := {write.format(path)};")
            else:
                call = f'"Tcp_Get{carrier}"(pos := {place}, little := #little, buffer := #buffer)'
                reads.append(f"{indent}{path} := {read.format(call)};")
                writes.append(f'{indent}"Tcp_Put{carrier}"(pos := {place}, value := {write.format(path)}, '
                              "little := #little, buffer := #buffer);")
            if len(group) > 1:
                reads.append("END_FOR;")
                writes.append("END_FOR;")
        used = {leaf.byte + n for leaf in self.leaves for n in range(leaf.size)}
        for gap in sorted(set(range(self.size)) - used):  # alignment: not what the buffer held before
            writes.append(f"#buffer.data[#start + {gap}] := 16#00;")
        note = f"{self.size} bytes, layout {self.kind}" + (
            f", fingerprint 16#{self.fingerprint:08X}" if self.kind == "fieldbus" else "")

        def function(name, about, inputs, temps, body, check):
            temp = "".join(f"      {t}\n" for t in temps)
            return (f'FUNCTION "{self.name}_{name}" : DInt\n{{ S7_Optimized_Access := \'TRUE\' }}\nVERSION : 0.1\n'
                    f"// {about} ({note}).\n// Returns the offset after it, or -1 when it does not fit: then nothing is written.\n"
                    f"   VAR_INPUT\n{inputs}   END_VAR\n\n"
                    f'   VAR_IN_OUT\n      value : "{self.name}";\n      buffer : "Tcp_typeBuffer";\n   END_VAR\n\n'
                    + (f"   VAR_TEMP\n{temp}   END_VAR\n\n" if temp else "")
                    + f"BEGIN\n   #{self.name}_{name} := -1;\n   IF {check} THEN\n      RETURN;\n   END_IF;\n"
                    + "".join(f"   {line}\n" for line in body)
                    + f"   #{self.name}_{name} := #start + {self.size};\nEND_FUNCTION\n")
        if not re.fullmatch(r"[A-Za-z_]\w*", self.name):
            raise ValueError(f'the data type\'s name "{self.name}" needs quotes in SCL: rename it for the generator')
        start = "      start : DInt;      // the payload's first byte in the buffer\n"
        little = "      little : Bool;     // low byte first; FALSE: high byte first, as S7\n"
        if not any(leaf.type != "Bool" and leaf.size > 1 and leaf.type != "String" for leaf in self.leaves):
            little = "      little : Bool;     // not used: no value of this type has more than one byte\n"
        fits = f"#start < 0 OR #start + {self.size} > {BUFFER}"
        return (f"// Generated by tcpstd.py{' from ' + source if source else ''}. Do not edit: change the data type and generate again.\n\n"
                + function("ToBytes", f'A "{self.name}" into bytes', start + little,
                           ["i : DInt;"] * loops + ["bits : Byte;"] * bits + ["count : UInt;"] * texts, writes, fits)
                + "\n" + function("FromBytes", f'Bytes into a "{self.name}"',
                                  start + "      length : DInt;     // the payload's length\n" + little,
                                  ["i : DInt;"] * any("FOR" in r for r in reads) + ["n : DInt;"] * texts, reads,
                                  f"{fits} OR #length < {self.size}"))


def main(argv=None):
    parser = argparse.ArgumentParser(prog="tcpstd", description="Serializers for library/tcpstd from a PLC data type.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("generate", "table"):
        command = commands.add_parser(name)
        command.add_argument("udt")
        command.add_argument("--name", help="which data type of the file (the last one otherwise)")
        command.add_argument("--layout", choices=("packed", "s7", "fieldbus"), default="packed")
        command.add_argument("--types", help="the folder with the data types it uses (its own folder otherwise)")
        command.add_argument("--rename", action="append", default=[], metavar="MEMBER=FIELD",
                             help="the fieldbus's own name of a member, for the fingerprint")
        if name == "generate":
            command.add_argument("-o", "--output")
    arguments = parser.parse_args(argv)
    try:
        layout = Layout.of(arguments.udt, arguments.layout, arguments.types, arguments.name,
                           dict(r.split("=", 1) for r in arguments.rename))
        text = layout.table() if arguments.command == "table" else layout.scl(Path(arguments.udt).name)
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    if getattr(arguments, "output", None):
        Path(arguments.output).write_text(text, encoding="utf-8")
        print(f"{arguments.output}: {layout.name}, {layout.size} bytes ({layout.kind})")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
