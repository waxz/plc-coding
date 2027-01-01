"""The variables of a PLC's folder with their S7 addresses, for the monitor (plc_watch.py).

S7 communication (PUT/GET) knows addresses, not names. A tag has its address in the tag table. A data block's member
has one when the block is not optimized, and its number is known: TIA gives that, so a compare, pull or push keeps the
numbers in .tia-sync/numbers.json. What has no address is said with the reason; an address is never guessed, because
a wrong one shows another variable's value without a sign of it.
"""
import datetime
import json
import re
import struct
from pathlib import Path

NUMBERS = "numbers.json"  # in .tia-sync: {PLC: {block: number}}
NONE = "no S7 address: "  # how each such reason begins; the page and the editors look for it
#: the type of a tag on the wire (bridge/plc.py, S7_FORMAT) for those that are not one of its own
CARRIED = {"Char": "USInt", "WChar": "UInt", "Date": "UInt", "S5Time": "Word", "Time_Of_Day": "UDInt", "LTime": "LInt",
           "LTime_Of_Day": "ULInt", "LDT": "LInt"}
NANOSECONDS = ("LTime", "LTime_Of_Day")  # milliseconds on the page
LETTER = {1: "B", 2: "W", 4: "D", 8: "L"}
CHUNKS = ((8, "L", "LWord"), (4, "D", "DWord"), (2, "W", "Word"), (1, "B", "Byte"))


def address_text(at):
    """%I0.1, %QW2, %MD4: a tag's address as TIA writes it."""
    size = {1: "", 8: "B", 16: "W", 32: "D", 64: "L"}.get(at.bits, "")
    byte = at.first // 8
    return f"%{at.area}{size}{byte}" + (f".{at.first % 8}" if at.bits == 1 else "") + (":P" if at.peripheral else "")


def key(name):
    """"Data".speed and "Data"."speed" alike, in any case; an index stays with its name."""
    return "\n".join((quoted or bare.strip()).upper() + index.replace(" ", "") for quoted, bare, index in
                     re.findall(r'(?:"([^"]*)"|([^."\[\]]+))((?:\[[\d, ]+\])*)', name))


def numbers_of(folder):
    """{block in upper case: number} as TIA gave them at the last compare, pull or push."""
    from sclang import plcs
    folder = Path(folder).resolve()
    project = plcs.project_of(folder)
    try:
        kept = json.loads((Path(project[0] if project else folder) / ".tia-sync" / NUMBERS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    name = plcs.name_of(folder)
    found = kept.get(name) or (next(iter(kept.values())) if len(kept) == 1 and not name else {})
    return {block.upper(): number for block, number in found.items()}


def numbers_stamp(folder):
    """Another one when the numbers were read anew."""
    from sclang import plcs
    project = plcs.project_of(Path(folder).resolve())
    try:
        return (Path(project[0] if project else folder) / ".tia-sync" / NUMBERS).stat().st_mtime_ns
    except OSError:
        return 0


def edited(folder):
    """The names, in upper case, of the blocks, types and tags that are not as TIA has them, and of what is built from
    them: a member put into a data block here moves those behind it, and in the PLC they are still where they were."""
    from project_sync import Folder, declares, read
    from sclang import plcs
    project = plcs.project_of(Path(folder).resolve())
    sync = Folder(project[0] if project else folder)
    name = plcs.name_of(folder) or sync.manifest["device"]
    if not sync.manifest["objects"] or not name:
        return set()  # never compared with TIA: nothing to tell from
    changed, uses = set(sync.changed()), {}
    found = set()
    for relative, text in sync.sources(name).items():
        if relative.endswith(".xml"):
            if relative in changed and "/tags/" in f"/{relative}":
                there = _addresses(read(sync.base(relative)))
                found |= {tag for tag, address in _addresses(text).items() if there.get(tag) != address}
            continue
        declared = {n.upper() for _, n in declares(relative, text)}
        for one in declared:
            uses[one] = {n.upper() for n in re.findall(r'"([^"\n]+)"', text)} - {one}
        if relative in changed:
            found |= declared
    while True:
        more = {n for n, used in uses.items() if n not in found and used & found}
        if not more:
            return found
        found |= more


def _addresses(text):
    """{tag in upper case: address} of a tag table."""
    import xml.etree.ElementTree as ElementTree
    try:
        tags = ElementTree.fromstring((text or "").lstrip("\ufeff").encode()).iter("SW.Tags.PlcTag")
        return {(t.findtext("AttributeList/Name") or "").upper(): t.findtext("AttributeList/LogicalAddress") for t in tags}
    except ElementTree.ParseError:
        return {}


def keep_numbers(state, device, numbers):
    """Notes a PLC's block numbers. state: the folder's .tia-sync"""
    path = Path(state) / NUMBERS
    try:
        kept = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        kept = {}
    if numbers and kept.get(device) != numbers:
        kept[device] = numbers
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(kept, indent=1, sort_keys=True), encoding="utf-8")


class Place:
    """Where one variable is, as tags of the bridge's S7 connection ("%DB1.DBW2:Int")."""

    def __init__(self, area, byte, bit, kind, length):
        from bridge.plc import S7_FORMAT
        if kind not in ("Bool", "String", "WString") and CARRIED.get(kind, kind) not in S7_FORMAT:
            raise KeyError(kind)
        self.kind, self.length = kind, length
        head = f"%{area}" if not area.startswith("DB") else f"%{area}.DB"  # area: I, Q, M or DB5
        if kind == "Bool":
            self.address = f"{head}{'X' if area.startswith('DB') else ''}{byte}.{bit}"
            self.tags = [self.address + ":Bool"]
        elif kind in ("String", "WString"):
            self.address = f"{head}B{byte}"
            self.tags, at, end = [], byte, byte + length
            while at < end:
                size, letter, type_name = next(c for c in CHUNKS if c[0] <= end - at)
                self.tags.append(f"{head}{letter}{at}:{type_name}")
                at += size
        else:
            self.address = f"{head}{LETTER[length]}{byte}"
            self.tags = [f"{self.address}:{CARRIED.get(kind, kind)}"]

    def value(self, read):
        """The value as the page shows it; read: {tag: value}"""
        if self.kind in ("String", "WString"):
            from softplc.s7 import _decode
            sizes = {c[2]: c[0] for c in CHUNKS}
            return _decode(self.kind, b"".join(read[t].to_bytes(sizes[t.partition(":")[2]], "big") for t in self.tags))
        value = read[self.tags[0]]
        if self.kind in NANOSECONDS:
            return value // 1_000_000
        if self.kind == "LDT":
            try:
                return str(datetime.datetime(1970, 1, 1) + datetime.timedelta(microseconds=value // 1000))
            except OverflowError:
                return value
        return value

    def write(self, value):
        """{tag: value} for a value as the page gives it."""
        if self.kind in ("String", "WString", "LDT"):
            raise ValueError(f"a {self.kind} is not written over S7 here: choose OPC UA")
        if self.kind in ("Char", "WChar") and isinstance(value, str) and len(value) == 1:
            value = ord(value)
        if self.kind in NANOSECONDS:
            value = int(value) * 1_000_000
        return {self.tags[0]: value}


class Names:
    """.listed: [{name, address, type}] of the data block members and tags, named as OPC UA names them, [] when the
    folder can't be loaded; find(name): its Place, or ValueError with the reason."""

    def __init__(self, folder=None):
        self.listed, self.places, self.reasons, self.problem = [], {}, {}, ""
        if not folder:
            self.problem = "the PLC's files are not known here"
            return
        try:
            self._load(folder)
        except Exception as error:  # no softplc, or a folder that doesn't load: names can still be typed
            self.listed, self.problem = [], f"the PLC's files can't be read ({str(error)[:150] or type(error).__name__})"

    def _load(self, folder):
        from softplc import program
        from softplc.cpu import Cpu
        cpu = Cpu(program.load(folder)).start()  # the DBs exist once started
        numbers, tags, blocks = numbers_of(folder), {}, {}
        try:
            moved = edited(folder)
        except (OSError, ValueError) as error:
            moved, self.problem = None, f"the files can't be compared with what TIA has ({str(error)[:150]})"
        for block in cpu.program.blocks.values():
            if block.kind == "DB" and block.name.upper() in cpu.dbs:
                blocks[block.name.upper()] = self._block(cpu, block, numbers, moved)
        for tag in cpu.program.tags.values():
            tags[key(f'"{tag.name}"')] = self._tag(cpu, tag, moved)
        for name, _, _, kind in cpu.leaves():
            at = key(name)
            place = self.places.get(at)
            first = re.match(r'"([^"]*)"', name)[1].upper()
            simple = cpu.program.tags.get(first) if name.count('"') == 2 and "[" not in name else None
            if not place:
                self.reasons[at] = tags.get(first) or blocks.get(first) or "its place in the block is not known"
            self.listed.append({"name": name, "address": address_text(simple.address) if simple else place.address if place else "",
                                "type": str(kind)})

    def _walk(self, value, name, area, base=0):
        """Notes the places of a structure's members; returns why the rest has none, or "" """
        from softplc.s7 import places
        from softplc.values import Unsupported
        try:
            for inner, byte, bit, kind, length, _, _ in places(value, name):
                try:
                    self.places[key(inner)] = Place(area, base + byte, bit, kind, length)
                except KeyError:
                    self.reasons[key(inner)] = f"{kind} is not read over S7 here"
        except Unsupported as error:
            return str(error)
        return ""

    def _block(self, cpu, block, numbers, moved):
        """Why members of this data block have no address."""
        from softplc.s7 import is_optimized
        if is_optimized(cpu.program, block):
            return f'"{block.name}" has optimized access, so S7 can\'t reach it'
        if moved is None:
            return self.problem
        if block.name.upper() in moved:
            return f'"{block.name}" is not as TIA has it, so its addresses in the PLC may be others: deploy it'
        number = numbers.get(block.name.upper()) or cpu.program.number(block)
        if not number:
            return f'the number of "{block.name}" is not known: compare with TIA once'
        return self._walk(cpu.dbs[block.name.upper()], f'"{block.name}"', f"DB{int(number)}")

    def _tag(self, cpu, tag, moved):
        at = tag.address
        if moved is None:
            return self.problem
        if tag.name.upper() in moved:
            return f'"{tag.name}" has another address in TIA: deploy it'
        if at.area not in ("I", "Q", "M"):
            return f"{at.area} is not read over S7 here"
        if not isinstance(tag.type, str):
            return self._walk(cpu.tag_place(tag).get(), f'"{tag.name}"', at.area, at.first // 8)
        if tag.type != "Bool" and at.bits // 8 not in LETTER:
            return f"{tag.type} is not read over S7 here"
        try:
            self.places[key(f'"{tag.name}"')] = Place(at.area, at.first // 8, at.first % 8, tag.type, max(at.bits // 8, 1))
        except KeyError:
            return f"{tag.type} is not read over S7 here"
        return ""

    def find(self, name):
        if name.strip().startswith("%"):  # an address as it is: %MW10, %DB1.DBD4:Real
            return Typed(name.strip())
        at = key(name)
        if at in self.places:
            return self.places[at]
        raise ValueError(NONE + (self.reasons.get(at) or self.problem or "the PLC's files have no such variable"))


class Typed(Place):
    """An address that was typed in place of a name."""

    def __init__(self, text):
        from bridge.plc import s7_tag
        try:
            self.kind = s7_tag(text)[4]
        except (KeyError, struct.error):
            raise ValueError(f"{NONE}{text}: this type is not read over S7 here") from None
        except ValueError as error:
            raise ValueError(f"{NONE}{error}") from None
        self.address, self.tags = text, [text]
