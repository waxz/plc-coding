"""Variables of a PLC, read from the XML that TIA exports (blocks with --with-offsets, tag tables).

Classic S7 communication addresses bytes, so only tags in I, Q and M and members of DBs without
optimized access have an address. Offsets are the ones TIA computed; nothing is laid out here.
"""
import re
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from pathlib import Path

# S7 type -> size in bits
SIZES = {
    "Bool": 1, "Byte": 8, "Char": 8, "SInt": 8, "USInt": 8,
    "Word": 16, "Int": 16, "UInt": 16, "DWord": 32, "DInt": 32, "UDInt": 32,
    "LWord": 64, "LInt": 64, "ULInt": 64, "Real": 32, "LReal": 64, "Time": 32,
}
MAX_ARRAY = 1000  # longer arrays are cut off rather than flooding the variable list


@dataclass(frozen=True)
class Variable:
    name: str  # "Settings.limits.low", or a tag name
    group: str  # DB name, or tag table name
    type: str  # a key of SIZES, or String[n]
    area: str  # I, Q, M or DB
    db: int
    byte: int  # -1: no absolute address (a member of an optimized DB): reached by its symbol only
    bit: int
    address: str  # "%DB1.DBW2", or "" without an absolute address
    symbol: str = ""  # for OPC UA: '"Settings".limits.low', '"Lamp"'

    @property
    def absolute(self):
        return self.byte >= 0

    def as_dict(self):
        return asdict(self)


@dataclass
class Project:
    variables: dict  # name -> Variable
    skipped: list  # human-readable reasons


def size_bits(type_name):
    """Bits a value of the type takes, or None if it cannot be monitored."""
    if type_name in SIZES:
        return SIZES[type_name]
    string = re.fullmatch(r"String(?:\[(\d+)\])?", type_name)
    if string:
        length = int(string[1] or 254)
        return (length + 2 + length % 2) * 8  # elements of an array start on even bytes
    return None


def _address(area, db, bits, type_name):
    byte, bit = divmod(bits, 8)
    size = size_bits(type_name)
    letter = "X" if size == 1 else {8: "B", 16: "W", 32: "D"}.get(size, "B")
    tail = f"{byte}.{bit}" if size == 1 else f"{byte}"
    return f"%DB{db}.DB{letter}{tail}" if area == "DB" else f"%{area}{'' if size == 1 else letter}{tail}"


def symbol_of(name, group):
    """The OPC UA spelling: the DB or tag quoted, the members after it ('"Data".arr[3].x')."""
    if name == group or "." not in name or not name.startswith(group + "."):
        return f'"{name}"'
    return f'"{group}"' + name[len(group):]


def _variable(name, group, type_name, area, db, bits):
    if bits is None:  # no offset: an optimized DB's member, by symbol only
        return Variable(name, group, type_name, area, db, -1, 0, "", symbol_of(name, group))
    byte, bit = divmod(bits, 8)
    return Variable(name, group, type_name, area, db, byte, bit, _address(area, db, bits, type_name), symbol_of(name, group))


def _strip_namespaces(root):
    for element in root.iter():
        element.tag = element.tag.rsplit("}", 1)[-1]
    return root


def _offset(member):
    found = member.find("./AttributeList/IntegerAttribute[@Name='Offset']")
    return None if found is None else int(found.text)


def _members(parent, prefix, base, group, db, project, symbolic=False):
    """symbolic: an optimized DB, whose members have no offsets: they are listed by symbol (OPC UA)."""
    for member in parent.findall("Member"):
        name = prefix + member.get("Name")
        type_name = member.get("Datatype")
        offset = _offset(member)
        if offset is None and not symbolic:
            project.skipped.append(f"{name}: no offset in the export")
            continue
        start = None if symbolic else base + offset
        nested = member.findall("./Sections/Section")
        array = re.fullmatch(r"Array\[(-?\d+)\.\.(-?\d+)\] of (.+)", type_name)
        if array:
            low, high, element = int(array[1]), int(array[2]), array[3]
            size = size_bits(element)
            if size is None:
                project.skipped.append(f"{name}: arrays of {element} are not supported")
                continue
            count = high - low + 1
            if count > MAX_ARRAY:
                project.skipped.append(f"{name}: only the first {MAX_ARRAY} of {count} elements")
            for i in range(min(count, MAX_ARRAY)):
                item = f"{name}[{low + i}]"
                project.variables[item] = _variable(item, group, element, "DB", db, None if start is None else start + i * size)
        elif nested:
            for section in nested:
                _members(section, name + ".", start, group, db, project, symbolic)
        elif size_bits(type_name) is None:
            project.skipped.append(f"{name}: type {type_name} is not supported")
        else:
            project.variables[name] = _variable(name, group, type_name, "DB", db, start)


def read_block(path, project):
    """Adds the members of a data block; other blocks are ignored."""
    root = _strip_namespaces(ET.parse(path).getroot())
    block = root.find("SW.Blocks.GlobalDB")
    if block is None:
        block = root.find("SW.Blocks.InstanceDB")
    if block is None:
        return
    attributes = block.find("AttributeList")
    name = attributes.findtext("Name")
    number = int(attributes.findtext("Number"))
    sections = attributes.findall("./Interface/Sections/Section")
    offsets = [_offset(m) for s in sections for m in s.findall("Member")]
    symbolic = attributes.findtext("MemoryLayout") == "Optimized" or bool(offsets and all(o is None for o in offsets))
    if symbolic:
        project.skipped.append(f"{name}: optimized block access: its members have no absolute address, "
                               "so they are read by symbol (OPC UA)")
    for section in sections:
        _members(section, name + ".", 0, name, number, project, symbolic)


def read_tag_table(path, project):
    root = _strip_namespaces(ET.parse(path).getroot())
    for table in root.findall("SW.Tags.PlcTagTable"):
        group = table.findtext("./AttributeList/Name")
        for tag in table.findall("./ObjectList/SW.Tags.PlcTag"):
            name = tag.findtext("./AttributeList/Name")
            type_name = tag.findtext("./AttributeList/DataTypeName")
            address = tag.findtext("./AttributeList/LogicalAddress") or ""
            found = re.fullmatch(r"%([IQM])[BWD]?(\d+)(?:\.([0-7]))?", address)
            if not found or size_bits(type_name) is None:
                project.skipped.append(f"{name}: tag of type {type_name} at '{address}' is not supported")
                continue
            bits = int(found[2]) * 8 + int(found[3] or 0)
            project.variables[name] = _variable(name, group, type_name, found[1], 0, bits)


def load_export(directory):
    """Reads <directory>/blocks/**.xml and <directory>/tags/**.xml."""
    directory = Path(directory)
    project = Project({}, [])
    for path in sorted((directory / "tags").rglob("*.xml")):
        read_tag_table(path, project)
    for path in sorted((directory / "blocks").rglob("*.xml")):
        read_block(path, project)
    return project
