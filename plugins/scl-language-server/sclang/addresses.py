"""Siemens absolute addresses: read them, and check them against the tag's data type.

    %I0.0  %QB1  %MW10  %MD20  %IW256:P  %DB5.DBX2.1  %DB5.DBW4

Rules (S7-1200/1500): a bit address has a bit 0..7 and fits Bool only; B, W, D and L addresses are
8, 16, 32 and 64 bits wide and fit a data type of that width. Measured against TIA: not yet; the
widths are those of the TIA help's data type pages. A 64-bit tag in I, Q or M is also written with a
bit address at a byte's start (%M10.0), as a PLC data type is.
"""
import re
from dataclasses import dataclass, replace

WIDTH = {"X": 1, "": 1, "B": 8, "W": 16, "D": 32, "L": 64}
TYPE_BITS = {
    **{t: 1 for t in ("BOOL",)},
    **{t: 8 for t in ("BYTE", "SINT", "USINT", "CHAR")},
    **{t: 16 for t in ("WORD", "INT", "UINT", "WCHAR", "S5TIME", "DATE")},
    **{t: 32 for t in ("DWORD", "DINT", "UDINT", "REAL", "TIME", "TIME_OF_DAY", "TOD")},
    **{t: 64 for t in ("LWORD", "LINT", "ULINT", "LREAL", "LTIME", "LTIME_OF_DAY", "LTOD", "LDT")},
}
AREA = {"I": "I", "E": "I", "Q": "Q", "A": "Q", "M": "M"}  # E/A: the German mnemonics
SHAPE = re.compile(r"%\s*([IQMEA])([XBWDL]?)\s*(\d+)(?:\.(\d+))?\s*(:P)?$", re.I)
DB_SHAPE = re.compile(r"%DB(\d+)\.DB([XBWDL])(\d+)(?:\.(\d+))?$", re.I)


@dataclass(frozen=True)
class Address:
    area: str  # I, Q, M or DB
    db: int  # data block number, 0 for I, Q, M
    first: int  # first bit
    bits: int  # width in bits
    peripheral: bool = False

    @property
    def after(self):
        return self.first + self.bits

    def overlaps(self, other):
        return (self.area, self.db, self.peripheral) == (other.area, other.db, other.peripheral) \
            and self.first < other.after and other.first < self.after


def read(text):
    """(Address, None) for a valid address, (None, problem) for a malformed one, (None, None) if it is
    not an absolute address at all (a symbol, an empty field)."""
    text = (text or "").strip()
    if not text.startswith("%"):
        return None, None
    found = SHAPE.match(text)
    db = None
    if not found:
        db = DB_SHAPE.match(text)
        if not db:
            return None, f"{text} is not an address TIA understands"
        number, size, byte, bit = db.groups()
        area, peripheral = "DB", False
    else:
        letter, size, byte, bit, peripheral = found.groups()
        area, number, peripheral = AREA[letter.upper()], 0, bool(peripheral)
    size = size.upper()
    byte = int(byte)
    if size in ("", "X"):
        if bit is None:
            return None, f"{text} needs a bit number: write {text}.0 to {text}.7"
        if int(bit) > 7:
            return None, f"{text}: a byte has bits 0 to 7"
        return Address(area, int(number), byte * 8 + int(bit), 1, peripheral), None
    if bit is not None:
        return None, f"{text}: a {WIDTH[size]}-bit address has no bit number"
    return Address(area, int(number), byte * 8, WIDTH[size], peripheral), None


def span(type_name, address):
    """The memory a tag of this type at this address takes: a 64-bit one written %M10.0 takes 64 bits."""
    if address is not None and address.bits == 1 and address.first % 8 == 0 \
            and TYPE_BITS.get((type_name or "").strip().upper()) == 64:
        return replace(address, bits=64)
    return address


def fits(type_name, address):
    """None when the data type fits the address, else what is wrong. Unknown types are not judged."""
    wanted = TYPE_BITS.get((type_name or "").strip().upper())
    if wanted is None or address is None:
        return None
    if wanted == span(type_name, address).bits:
        return None
    shown = "a bit" if address.bits == 1 else f"{address.bits} bits"
    return f"{type_name} is {'a bit' if wanted == 1 else f'{wanted} bits'} wide, but the address is {shown}"


def type_problem(type_name, symbols):
    """(severity, message) when a tag's data type is a PLC data type that is not there, or one without its quotes."""
    text = (type_name or "").strip()
    if len(text) > 2 and text[0] == text[-1] == '"':
        return None if text[1:-1].upper() in symbols.types else ("warning", f"no PLC data type {text} in this PLC")
    known = symbols.types.get(text.upper())
    return ("error", f'{text} is a PLC data type: write it in quotes, "{known.name}"') if known else None


def misplaced(type_name, address):
    """What is wrong with where a tag of a PLC data type lies, or None. Measured in TIA V21: it takes such a tag in M,
    and then refuses to compile any block that uses it ("The entered address does not match the data type Bool")."""
    if (type_name or "").strip().startswith('"') and address is not None and address.area == "M":
        return "TIA compiles a tag of a PLC data type only in %I or %Q, not in %M: make a data block of that type instead"
    return None


def table(data):
    """[(name, data type, address, line)] of the tags of a tag table's XML (bytes or text)."""
    from . import xmltree
    root = xmltree.parse(data)
    found = []
    for tag in root.iter("SW.Tags.PlcTag"):
        attributes = tag.find("AttributeList")
        if attributes is None:
            continue
        name = attributes.find("Name")
        found.append((name.text.strip() if name is not None else "", attributes.findtext("DataTypeName"),
                      attributes.findtext("LogicalAddress"), name.line if name is not None else tag.line))
    return found


def table_findings(data, symbols=None):
    """Malformed addresses, data types that do not fit, and overlaps within one tag table; with the PLC's symbols its
    PLC data types too."""
    findings, taken = [], []
    for name, type_name, written, line in table(data):
        unknown = symbols and type_problem(type_name, symbols)
        if unknown:
            findings.append({"line": line, "column": 1, "severity": unknown[0], "message": f'"{name}": {unknown[1]}'})
        where, problem = read(written)
        if problem:
            findings.append({"line": line, "column": 1, "severity": "error", "message": f'"{name}": {problem}'})
            continue
        if where is None:
            continue
        wrong = fits(type_name, where) or misplaced(type_name, where)
        if wrong:
            findings.append({"line": line, "column": 1, "severity": "error", "message": f'"{name}" ({written}): {wrong}'})
        where = span(type_name, where)
        other = next((t for t in taken if where.overlaps(t[0]) and t[1] != name), None)
        if other:
            findings.append({"line": line, "column": 1, "severity": "warning",
                             "message": f'"{name}" ({written}) shares memory with "{other[1]}" ({other[2]}): '
                                        "writing one changes the other"})
        taken.append((where, name, written))
    return findings
