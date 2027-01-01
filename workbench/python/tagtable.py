"""PLC tag tables: TIA's SimaticML (one table per file), and CSV or Excel to make them from.

    python -m tagtable import tags.xlsx -o tia-source/PLC_1/tags      one .xml per table (the "Path" column), or --table NAME
    python -m tagtable export "tags/IO.xml" -o io.csv                  a table as CSV (TIA's Excel columns)
    python -m tagtable check  "tags/IO.xml" [more.xml ...]             addresses, types, names, overlaps

Rows are dicts: {name, type, address, comment, accessible, visible, writable} for tags, and
{name, type, value, comment, constant: True} for user constants. Comments keep every language a file has
(comments: {culture: text}); "comment" is the one of the first culture.

Excel (.xlsx) is read with the standard library: the first sheet, or a sheet named like "PLC Tags".
The column names of TIA's own export are understood (Name, Path, Data Type, Logical Address, Comment,
Hmi Visible, Hmi Accessible, Hmi Writeable) and simpler ones (Tag, Type, Address, Description).
"""
import argparse
import csv
import io
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import replace
from pathlib import Path
from xml.sax.saxutils import escape

from sclang import addresses, plcs
from sclang.parser import ELEMENTARY, Parser
from sclang.semantics import NOT_ALONE, REFUSED_TAG

CULTURE = "en-US"
COLUMNS = {  # our key -> names a sheet may use (lower case, spaces and underscores ignored)
    "name": ("name", "tag", "tagname", "symbol", "symbolname", "variable"),
    "table": ("path", "table", "tagtable", "group"),
    "type": ("datatype", "type", "datatypename"),
    "address": ("logicaladdress", "address", "addr", "operand"),
    "comment": ("comment", "description", "text"),
    "visible": ("hmivisible", "visible", "externalvisible", "visibleinhmi"),
    "accessible": ("hmiaccessible", "accessible", "externalaccessible", "accessiblefromhmi"),
    "writable": ("hmiwriteable", "hmiwritable", "writable", "writeable", "externalwritable", "writablefromhmi"),
    "value": ("value", "constantvalue"),
}
TIA_HEADER = ["Name", "Path", "Data Type", "Logical Address", "Comment", "Hmi Visible", "Hmi Accessible", "Hmi Writeable"]


# ---- SimaticML ----
def read(source):
    """(table name, [row]) of a tag table's XML (path, bytes or text)."""
    data = Path(source).read_bytes() if isinstance(source, (str, Path)) and Path(str(source)).is_file() else source
    if isinstance(data, str):
        data = data.encode("utf-8")
    root = ET.fromstring(data)
    table = root.find("SW.Tags.PlcTagTable")
    if table is None:
        raise ValueError("not a PLC tag table (no SW.Tags.PlcTagTable)")
    name = table.findtext("./AttributeList/Name") or ""
    rows = []
    for element in table.iter():
        if element.tag not in ("SW.Tags.PlcTag", "SW.Tags.PlcUserConstant"):
            continue
        attributes = element.find("AttributeList")
        text = lambda key: (attributes.findtext(key) or "") if attributes is not None else ""  # noqa: E731
        comments = {}
        for item in element.iter("MultilingualTextItem"):
            culture = item.findtext("./AttributeList/Culture") or CULTURE
            comments[culture] = item.findtext("./AttributeList/Text") or ""
        row = {"name": text("Name"), "type": text("DataTypeName"), "comment": next(iter(comments.values()), ""),
               "comments": comments}
        if element.tag == "SW.Tags.PlcUserConstant":
            row.update(constant=True, value=text("Value"))
        else:
            row.update(address=text("LogicalAddress"), accessible=_flag(text("ExternalAccessible")),
                       visible=_flag(text("ExternalVisible")), writable=_flag(text("ExternalWritable")))
        rows.append(row)
    return name, rows


def _flag(text, default=True):
    text = str(text).strip().lower()
    if text in ("true", "1", "yes", "x", "ja", "wahr"):
        return True
    if text in ("false", "0", "no", "nein", "falsch"):
        return False
    return default


def write(name, rows):
    """The XML of a tag table, in the shape TIA V21 exports: tags, then user constants."""
    out = ['<?xml version="1.0" encoding="utf-8"?>', "<Document>", '  <Engineering version="V21" />',
           '  <SW.Tags.PlcTagTable ID="0">', "    <AttributeList>", f"      <Name>{escape(name)}</Name>",
           "    </AttributeList>"]
    tags = [r for r in rows if not r.get("constant")]
    constants = [r for r in rows if r.get("constant")]
    ids = (format(n, "X") for n in range(1, 1_000_000))  # TIA numbers them in hex
    if rows:
        out.append("    <ObjectList>")
    for row in tags:
        out.append(f'      <SW.Tags.PlcTag ID="{next(ids)}" CompositionName="Tags">')
        out.append("        <AttributeList>")
        out.append(f"          <DataTypeName>{escape(str(row.get('type', '')))}</DataTypeName>")
        for key, element in (("accessible", "ExternalAccessible"), ("visible", "ExternalVisible"),
                             ("writable", "ExternalWritable")):
            out.append(f"          <{element}>{'true' if row.get(key, True) else 'false'}</{element}>")
        out.append(f"          <LogicalAddress>{escape(str(row.get('address', '')))}</LogicalAddress>")
        out.append(f"          <Name>{escape(str(row.get('name', '')))}</Name>")
        out.append("        </AttributeList>")
        out += _comment(row, ids, "        ")
        out.append("      </SW.Tags.PlcTag>")
    for row in constants:
        out.append(f'      <SW.Tags.PlcUserConstant ID="{next(ids)}" CompositionName="UserConstants">')
        out.append("        <AttributeList>")
        out.append(f"          <DataTypeName>{escape(str(row.get('type', '')))}</DataTypeName>")
        out.append(f"          <Name>{escape(str(row.get('name', '')))}</Name>")
        out.append(f"          <Value>{escape(str(row.get('value', '')))}</Value>")
        out.append("        </AttributeList>")
        out += _comment(row, ids, "        ")
        out.append("      </SW.Tags.PlcUserConstant>")
    if rows:
        out.append("    </ObjectList>")
    out += ["  </SW.Tags.PlcTagTable>", "</Document>"]  # no newline at the end, as TIA writes it
    return "\n".join(out)


def _comment(row, ids, pad):
    comments = dict(row.get("comments") or {})
    first = next(iter(comments), CULTURE)
    if row.get("comment") is not None:
        comments[first] = row["comment"]
    if not comments:  # TIA writes the element with an empty text when there is no comment
        comments = {CULTURE: ""}
    out = [f"{pad}<ObjectList>", f'{pad}  <MultilingualText ID="{next(ids)}" CompositionName="Comment">', f"{pad}    <ObjectList>"]
    for culture, text in comments.items():
        out += [f'{pad}      <MultilingualTextItem ID="{next(ids)}" CompositionName="Items">',
                f"{pad}        <AttributeList>", f"{pad}          <Culture>{escape(culture)}</Culture>",
                f"{pad}          <Text>{escape(text)}</Text>" if text else f"{pad}          <Text />", f"{pad}        </AttributeList>",
                f"{pad}      </MultilingualTextItem>"]
    out += [f"{pad}    </ObjectList>", f"{pad}  </MultilingualText>", f"{pad}</ObjectList>"]
    return out


# ---- CSV and Excel ----
def _key(header):
    plain = re.sub(r"[\s_\-]", "", str(header or "")).lower()
    for key, names in COLUMNS.items():
        if plain in names:
            return key
    return None


def rows_from_table(cells):
    """{table name: [row]} from a sheet as a list of rows of cells, the first row being the header."""
    cells = [r for r in cells if any(str(c or "").strip() for c in r)]
    if not cells:
        return {}
    header = [_key(h) for h in cells[0]]
    if "name" not in header:
        raise ValueError("no Name column (the first row names the columns: Name, Data Type, Logical Address, Comment …)")
    tables = {}
    for line in cells[1:]:
        found = {header[i]: str(c).strip() if c is not None else "" for i, c in enumerate(line)
                 if i < len(header) and header[i]}
        if not found.get("name"):
            continue
        table = found.pop("table", "") or ""
        row = {"name": found["name"], "type": found.get("type", ""), "comment": found.get("comment", "")}
        if found.get("value") and not found.get("address"):
            row.update(constant=True, value=found["value"])
        else:
            address = found.get("address", "")
            if address and not address.startswith("%"):  # "I0.0" or "MW10" written without the %
                address = "%" + address
            row.update(address=address, accessible=_flag(found.get("accessible", "")),
                       visible=_flag(found.get("visible", "")), writable=_flag(found.get("writable", "")))
        tables.setdefault(table, []).append(row)
    return tables


def read_csv(path):
    raw = Path(path).read_bytes()
    text = raw.decode("utf-8-sig") if raw.startswith(b"\xef\xbb\xbf") else _decode(raw)
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    return rows_from_table(list(csv.reader(io.StringIO(text), dialect)))


def _decode(raw):
    for encoding in ("utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", errors="replace")


NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}


def read_xlsx(path, sheet=None):
    """The cells of one sheet of an .xlsx (first sheet, or the one named like "PLC Tags")."""
    with zipfile.ZipFile(path) as book:
        shared = []
        if "xl/sharedStrings.xml" in book.namelist():
            for item in ET.fromstring(book.read("xl/sharedStrings.xml")).findall("m:si", NS):
                shared.append("".join(t.text or "" for t in item.iter(f"{{{NS['m']}}}t")))
        workbook = ET.fromstring(book.read("xl/workbook.xml"))
        relations = ET.fromstring(book.read("xl/_rels/workbook.xml.rels"))
        targets = {r.get("Id"): r.get("Target") for r in relations}
        sheets = [(s.get("name"), targets.get(s.get(f"{{{NS['r']}}}id"))) for s in workbook.find("m:sheets", NS)]
        chosen = next((t for n, t in sheets if sheet and n == sheet), None) or \
            next((t for n, t in sheets if re.sub(r"\s", "", n).lower() in ("plctags", "tags", "tagtable")), None) or sheets[0][1]
        chosen = chosen.lstrip("/")
        chosen = chosen if chosen.startswith("xl/") else "xl/" + chosen
        root = ET.fromstring(book.read(chosen))
    rows = []
    for row in root.iter(f"{{{NS['m']}}}row"):
        line = {}
        for cell in row.findall("m:c", NS):
            reference = cell.get("r", "")
            column = _column(re.match(r"[A-Z]+", reference).group(0)) if reference else len(line)
            kind = cell.get("t")
            value = cell.find("m:v", NS)
            if kind == "s" and value is not None:
                text = shared[int(value.text)]
            elif kind == "inlineStr":
                text = "".join(t.text or "" for t in cell.iter(f"{{{NS['m']}}}t"))
            elif kind == "b" and value is not None:
                text = "True" if value.text == "1" else "False"
            else:
                text = value.text if value is not None else ""
                if text and re.fullmatch(r"-?\d+\.0", text):
                    text = text[:-2]
            line[column] = text
        if line:
            rows.append([line.get(i, "") for i in range(max(line) + 1)])
    return rows


def _column(letters):
    number = 0
    for letter in letters:
        number = number * 26 + ord(letter) - 64
    return number - 1


def import_file(path, sheet=None):
    """{table name: [row]} from a .csv or .xlsx."""
    path = Path(path)
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        return rows_from_table(read_xlsx(path, sheet))
    if path.suffix.lower() in (".csv", ".txt", ".tsv"):
        return read_csv(path)
    if path.suffix.lower() == ".xls":
        raise ValueError("the old .xls format is not read: save it as .xlsx or .csv")
    raise ValueError(f"{path.name}: a .csv or .xlsx is expected")


def export_csv(name, rows):
    """A table as CSV with TIA's Excel columns (and the constants' values after them)."""
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(TIA_HEADER + ["Value"])
    for row in rows:
        flags = ["" if row.get("constant") else str(bool(row.get(k, True))) for k in ("visible", "accessible", "writable")]
        writer.writerow([row.get("name", ""), name, row.get("type", ""), row.get("address", ""), row.get("comment", ""),
                         *flags, row.get("value", "") if row.get("constant") else ""])
    return out.getvalue()


# ---- data types and memory ----
TAG_TYPES = ("Bool Byte Word DWord LWord SInt Int DInt LInt USInt UInt UDInt ULInt Real LReal Char WChar "
             "Time LTime S5Time Date Time_Of_Day LTime_Of_Day LDT").split()  # what a PLC tag can be, besides a UDT
NOT_FOR_TAGS = ("STRING", "WSTRING", "DTL", "DATE_AND_TIME")


def to_block(path, rows, tag):
    """A data block of a tag's PLC data type, under the tag's name, beside the PLC's other sources: "tag".member in the
    code stays as it is. For tags TIA does not compile in bit memory. Returns the file."""
    row = next((r for r in rows if not r.get("constant") and r["name"] == tag), None)
    if row is None or not re.fullmatch(r'"[^"\n]+"', row["type"] or ""):
        raise ValueError(f"{tag} is not a tag of a PLC data type")
    folder = udt_folder(path)
    taken = next((f for f in sorted(folder.rglob("*")) if f.suffix.lower() in (".scl", ".db", ".awl", ".udt")
                  and re.search(rf'^\s*(?:FUNCTION_BLOCK|FUNCTION|ORGANIZATION_BLOCK|DATA_BLOCK|TYPE)\s+"{re.escape(tag)}"',
                                f.read_text(encoding="utf-8-sig", errors="replace"), re.M | re.I)), None)
    if taken:
        raise ValueError(f'"{tag}" is in {taken.name} already')
    blocks = folder / "blocks"
    into = blocks if blocks.is_dir() and any(f.suffix.lower() in (".scl", ".db") for f in blocks.iterdir()) else folder
    file = into / f"{safe_file_name(tag)}.db"
    if file.exists():
        raise ValueError(f"{file.name} is there already")
    file.write_text(f'DATA_BLOCK "{tag}"\n{{ S7_Optimized_Access := \'TRUE\' }}\nVERSION : 0.1\n{row["type"]}\nBEGIN\nEND_DATA_BLOCK\n',
                    encoding="utf-8", newline="\n")
    return file


def udt_folder(table_path):
    """Where a tag table's PLC data types are: the folder above tags/, else the table's own."""
    parent = Path(table_path).parent
    return parent.parent if parent.name.lower() == "tags" else parent


def quoted(rows, types):
    """The rows with a PLC data type that was written without its quotes as TIA writes it."""
    return [{**r, "type": f'"{types[str(r.get("type", "")).strip().upper()]["name"]}"'}
            if str(r.get("type", "")).strip().upper() in types else r for r in rows]


def udts(folder, unsaved=None):
    """{NAME: {name, bits, members: [{name, type, offset, bits}]}} of the .udt and .scl sources under the folder,
    laid out as a tag of that type lies in I, Q or M (standard access). A UDT with a member whose size is not
    known has bits None. The libraries that the PLC uses count too. unsaved: {path: text} of files open in an editor."""
    blocks, unsaved = {}, {Path(p).resolve(): text for p, text in (unsaved or {}).items()}
    there = folder and Path(folder).is_dir()
    for path in [*sorted(Path(folder).rglob("*")), *plcs.library_files_under(folder)] if there else []:
        if path.suffix.lower() not in (".udt", ".scl") or {"bin", "obj", "node_modules"} & set(path.parts):
            continue
        try:
            text = unsaved.get(path.resolve()) if unsaved else None
            for block in Parser(path.read_text(encoding="utf-8-sig", errors="replace") if text is None else text).blocks():
                if block.kind == "UDT" and getattr(block, "type", None):
                    blocks.setdefault(block.name.upper(), block)
        except (OSError, RecursionError):
            continue
    made = {}

    def size(type_, offset, path, members, seen):
        """(start, width in bits) of one value placed at or after offset; None when not known."""
        def note(start, width, shown):
            if path:
                members.append({"name": path, "type": shown, "offset": start, "bits": width})

        def word(at):
            return (at + 15) // 16 * 16

        if isinstance(type_, str):
            key, length = type_.upper(), getattr(type_, "length", None)
            if key in ("STRING", "WSTRING"):
                length = 254 if length is None else length
                width = (length + 2) * 8 if key == "STRING" else (length + 2) * 16
                start = word(offset)
            else:
                width = {"DTL": 96, "DATE_AND_TIME": 64}.get(key) or addresses.TYPE_BITS.get(key)
                if width is None:
                    return None
                start = offset if width == 1 else (offset + 7) // 8 * 8 if width == 8 else word(offset)
            note(start, width, str(type_))
            return start, width
        if not isinstance(type_, tuple):
            return None
        if type_[0] == "ref_to":
            return None
        start = word(offset)
        if type_[0] == "named":
            inner = blocks.get(type_[1].upper())
            if inner is None or inner.name.upper() in seen:
                return None
            note(start, 0, f'"{inner.name}"')
            row = members[-1] if path else None
            placed = size(inner.type, start, path and path + ".", members, seen | {inner.name.upper()}) \
                if inner.type[0] != "struct" else struct(inner.type[1], start, path, members, seen | {inner.name.upper()})
            if placed is None:
                return None
            if row:
                row["bits"] = placed[1]
            return start, placed[1]
        if type_[0] == "struct":
            note(start, 0, "Struct")
            row = members[-1] if path else None
            placed = struct(type_[1], start, path, members, seen)
            if placed and row:
                row["bits"] = placed[1]
            return placed
        _, element, bounds = type_
        if not bounds or None in bounds:
            return None
        shown = "Array[" + ", ".join(f"{low}..{high}" for low, high in bounds) + "] of " + \
            (str(element) if isinstance(element, str) else f'"{element[1]}"' if element[0] == "named" else "Struct")
        note(start, 0, shown)
        row = members[-1] if path else None
        count, inner = 1, bounds[-1][1] - bounds[-1][0] + 1
        for low, high in bounds:
            count *= max(0, high - low + 1)
        if count > 4096:
            return None
        at = start
        for n in range(count):
            if n and inner and n % inner == 0 and len(bounds) > 1:
                at = word(at)
            placed = size(element, at, "", members, seen)
            if placed is None:
                return None
            at = placed[0] + placed[1]
        width = word(at) - start
        if row:
            row["bits"] = width
        return start, width

    def struct(fields, start, path, members, seen):
        at = start
        for var in fields.values():
            placed = size(var.type, at, f"{path.rstrip('.')}.{var.name}" if path else var.name, members, seen)
            if placed is None:
                return None
            at = placed[0] + placed[1]
        return start, (at - start + 15) // 16 * 16

    for key, block in blocks.items():
        members = []
        placed = struct(block.type[1], 0, "", members, {key}) if block.type[0] == "struct" else None
        made[key] = {"name": block.name, "bits": placed[1] if placed else None, "members": members if placed else []}
    return made


def occupied(kind, address_text, types=None):
    """(Address as written, the memory the tag takes) or (None, None)."""
    where, _ = addresses.read(str(address_text))
    if where is None:
        return None, None
    kind = str(kind).strip()
    if kind.startswith('"'):
        udt = (types or {}).get(kind.strip('"').upper())
        if udt and udt["bits"] and where.bits == 1 and where.first % 8 == 0:
            return where, replace(where, bits=udt["bits"])
        return where, where
    return where, addresses.span(kind, where)


def spots(rows, others=(), types=None):
    """Where the tags lie, for the assignment list: [{row (None: another table), name, type, address, area,
    first, bits}]."""
    found = []
    for n, row in [*((None, r) for r in others), *enumerate(rows)]:
        if row.get("constant"):
            continue
        _, taken = occupied(row.get("type", ""), row.get("address", ""), types)
        if taken is not None and taken.area != "DB":
            found.append({"row": n, "name": row.get("name", ""), "type": row.get("type", ""),
                          "address": row.get("address", ""), "area": taken.area, "first": taken.first, "bits": taken.bits})
    return found


# ---- checks ----
def check(rows, others=(), types=None):
    """[{row, field, severity, message}]: rows are indexed from 0. others: rows of the PLC's other tables
    (names and addresses must not clash with them). types: udts() of the PLC, to size and check them."""
    found = []

    def say(row, field, message, severity="error"):
        found.append({"row": row, "field": field, "severity": severity, "message": message})

    seen, taken = {}, []
    for other in others:
        seen.setdefault(other.get("name", "").upper(), ("other", other.get("name")))
        _, span = occupied(other.get("type", ""), other.get("address", ""), types)
        if span is not None:
            taken.append((span, None, f'"{other.get("name")}" ({other.get("address")}, another table)'))
    for n, row in enumerate(rows):
        name = str(row.get("name", "")).strip()
        if not name:
            say(n, "name", "a tag needs a name")
        else:
            key = name.upper()
            if key in seen:
                where = "another table" if seen[key][0] == "other" else f"row {seen[key][0] + 1}"
                say(n, "name", f'"{name}" is already used ({where}): tag names are unique in a PLC, and not case-sensitive')
            else:
                seen[key] = (n, name)
            if key in REFUSED_TAG:
                say(n, "name", f'"{name}" is the name of a system data type: TIA refuses it for a tag')
            elif key in NOT_ALONE:
                say(n, "name", f'"{name}" works only in quotes: alone, TIA reads it as something else', "warning")
            if '"' in name:
                say(n, "name", "a tag name has no quotes")
        kind = str(row.get("type", "")).strip()
        if not kind:
            say(n, "type", "a data type is needed")
        elif kind.upper() in (types or {}):
            say(n, "type", f'{kind} is a PLC data type: write it in quotes, "{types[kind.upper()]["name"]}"')
        elif kind.upper() not in ELEMENTARY and not kind.startswith('"'):
            say(n, "type", f"{kind} is not an elementary data type (a PLC data type is written in quotes)", "warning")
        elif kind.upper() in NOT_FOR_TAGS and not row.get("constant"):
            say(n, "type", f"{kind} has no fixed place in %I, %Q or %M: use it in a data block", "warning")
        udt = types.get(kind.strip('"').upper()) if kind.startswith('"') and types is not None else None
        if kind.startswith('"') and types is not None and udt is None:
            say(n, "type", f"no PLC data type {kind} in this folder", "warning")
        if row.get("constant"):
            if not str(row.get("value", "")).strip():
                say(n, "value", "a constant needs a value")
            continue
        address = str(row.get("address", "")).strip()
        if not address:
            say(n, "address", "a tag needs an address (%I, %Q or %M)")
            continue
        where, problem = addresses.read(address)
        if problem:
            say(n, "address", problem)
            continue
        if where is None:
            say(n, "address", f"{address} is not an absolute address")
            continue
        if where.area == "DB":
            say(n, "address", "a PLC tag lives in %I, %Q or %M, not in a DB")
            continue
        if kind.startswith('"') and (where.bits != 1 or where.first % 8):
            say(n, "address", f"a PLC data type starts at a byte: write %{where.area}{where.first // 8}.0")
        wrong = addresses.fits(kind, where) or addresses.misplaced(kind, where)
        if wrong:
            say(n, "address", wrong)
        taken.append((occupied(kind, address, types)[1], n, f'"{name}" ({address})'))
    for where, n, _ in taken:  # every row is told of all it shares with, earlier and later
        if n is None:
            continue
        shared = [shown for other, m, shown in taken if m != n and where.overlaps(other)]
        if shared:
            more = f" and {len(shared) - 3} more" if len(shared) > 3 else ""
            say(n, "address", f'{rows[n].get("address")} shares memory with {", ".join(shared[:3])}{more}: '
                              "writing one changes the other", "warning")
    return found


# ---- command line ----
def safe_file_name(name):
    return re.sub(r'[<>:"/\\|?*]', "_", name).strip() or "Tag table"


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m tagtable", description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("import", help="CSV or Excel -> tag table XML")
    command.add_argument("source")
    command.add_argument("-o", "--output", required=True, help="a folder (one .xml per table) or a .xml file")
    command.add_argument("--table", help="the table's name, when the sheet has no Path column (default: the file's name)")
    command.add_argument("--sheet", help="the Excel sheet to read")
    command = commands.add_parser("export", help="tag table XML -> CSV (TIA's Excel columns)")
    command.add_argument("table")
    command.add_argument("-o", "--output", required=True)
    command = commands.add_parser("check", help="check tag tables (and the clashes between them)")
    command.add_argument("tables", nargs="+")
    arguments = parser.parse_args(argv)

    if arguments.command == "import":
        tables = import_file(arguments.source, arguments.sheet)
        output = Path(arguments.output)
        errors = 0
        for table, rows in tables.items():
            name = table or arguments.table or Path(arguments.source).stem
            target = output if output.suffix.lower() == ".xml" else output / f"{safe_file_name(name)}.xml"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(write(name, rows), encoding="utf-8")
            problems = check(rows, types=udts(udt_folder(target)))
            errors += sum(p["severity"] == "error" for p in problems)
            print(f"{target}: {len(rows)} entries, {len(problems)} findings")
            for p in problems:
                print(f"  row {p['row'] + 2} ({rows[p['row']]['name']}) {p['field']}: {p['severity']}: {p['message']}")
        return 1 if errors else 0
    if arguments.command == "export":
        name, rows = read(arguments.table)
        Path(arguments.output).write_text(export_csv(name, rows), encoding="utf-8-sig")
        print(f"{arguments.output}: {len(rows)} entries of {name}")
        return 0
    loaded = [(path, *read(path)) for path in arguments.tables]
    errors = 0
    for n, (path, name, rows) in enumerate(loaded):
        others = [r for m, (_, _, other) in enumerate(loaded) if m != n for r in other]
        for p in check(rows, others, udts(udt_folder(path))):
            errors += p["severity"] == "error"
            print(f"{path}: {rows[p['row']]['name'] or '(row ' + str(p['row'] + 1) + ')'} {p['field']}: {p['severity']}: {p['message']}")
    print(f"{len(loaded)} tables: {errors} errors")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
