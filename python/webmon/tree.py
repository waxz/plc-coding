"""The project tree: hardware, program blocks, PLC data types and PLC tags of one export.

`export_extras` asks TIA for what the XML export does not hold (hardware, folders, SCL text);
`load_tree` turns an export folder into the nodes the page draws and the details behind each.
"""
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from .model import _strip_namespaces

BLOCKS = {"SW.Blocks.OB": "OB", "SW.Blocks.FB": "FB", "SW.Blocks.FC": "FC", "SW.Blocks.GlobalDB": "DB",
          "SW.Blocks.InstanceDB": "DB", "SW.Blocks.ArrayDB": "DB"}
SOURCE_SUFFIX = {"SCL": ".scl", "DB": ".db", "STL": ".awl"}


def export_extras(tia, plc, directory):
    """Writes tree.json and the text sources next to an export made by TIA."""
    directory = Path(directory)
    listing = {"project": tia.run("project", "info"), "devices": tia.run("devices"), "plc": plc.name,
               "blocks": plc._run("blocks", "list"), "types": plc._run("types", "list"), "sources": {}}
    plcs = listing["project"].get("plcs", [])
    if not plc.name and plcs:  # the only PLC was taken without naming it
        listing["plc"] = plcs[0]["name"]
    (directory / "sources").mkdir(exist_ok=True)
    wanted = [(b["name"], SOURCE_SUFFIX.get(b["language"])) for b in listing["blocks"] if not b.get("protected")]
    wanted += [(t["name"], ".udt") for t in listing["types"]]
    for number, (name, suffix) in enumerate(wanted):
        if suffix:  # ladder and FBD have no text source
            file = f"sources/{number}{suffix}"
            try:
                plc.export_source(directory / file, name)
                listing["sources"][name] = file
            except Exception:  # e.g. an inconsistent block: its interface is still shown
                pass
    try:  # the CPU's settings, for the hardware editor
        listing["settings"] = tia.run("device", "attribute", *(["--device", plc.name] if plc.name else []))
    except Exception:
        listing["settings"] = []
    (directory / "tree.json").write_text(json.dumps(listing), encoding="utf-8")


def _comment(element):
    for text in element.iter("MultiLanguageText"):
        if text.text:
            return text.text
    return next((t.text for t in element.iter("Text") if t.text), "")


def _members(parent, depth, prefix, rows):
    for member in parent.findall("Member"):
        name = member.get("Name")
        note = member.find("Comment")
        rows.append({"name": name, "path": prefix + name, "type": member.get("Datatype"), "depth": depth,
                     "start": member.findtext("StartValue", ""), "comment": "" if note is None else _comment(note)})
        inner = member.findall("./Sections/Section") or [member]
        for section in inner:
            _members(section, depth + 1, f"{prefix}{name}.", rows)


def _interface(block, prefix):
    rows = []
    for section in block.findall("./AttributeList/Interface/Sections/Section"):
        found = []
        _members(section, 0, prefix, found)
        if found and section.get("Name") not in ("None", "Static"):
            rows.append({"section": section.get("Name")})
        rows.extend(found)
    return rows


def _documents(folder):
    for path in sorted(folder.rglob("*.xml")) if folder.is_dir() else []:
        try:
            yield path, _strip_namespaces(ET.parse(path).getroot())
        except ET.ParseError:
            continue


def load_tree(directory):
    """(nodes, details): nodes are {label, icon, id?, children?}; details are keyed by id."""
    directory = Path(directory)
    try:
        listing = json.loads((directory / "tree.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        listing = {}  # an export without it still shows its blocks, types and tags
    details = {}

    def leaf(label, icon, detail, note=""):
        key = str(len(details))
        details[key] = dict(detail, title=label)
        return {"label": label, "icon": icon, "id": key, "note": note}

    def source(name):
        file = listing.get("sources", {}).get(name)
        return (directory / file).read_text(encoding="utf-8-sig") if file else ""

    def editable(name):
        file = listing.get("sources", {}).get(name)
        return {"kind": "source", "suffix": Path(file).suffix} if file else None

    def foldered(entries):
        """entries: (folder path, node) -> nodes, with the folders as nodes of their own."""
        root, folders = [], {}
        for folder, node in entries:
            into = root
            for depth, part in enumerate(filter(None, re.split(r"[\\/]", folder))):
                key = (depth, folder.split("/")[0], part)
                if key not in folders:
                    folders[key] = {"label": part, "icon": "folder", "children": []}
                    into.append(folders[key])
                into = folders[key]["children"]
            into.append(node)
        return root

    listed = {b["name"]: b for b in listing.get("blocks", [])}
    blocks, read = [], set()
    for path, document in _documents(directory / "blocks"):
        block = next((e for e in document if e.tag in BLOCKS), None)
        if block is None:
            continue
        name = block.findtext("./AttributeList/Name")
        kind, number = BLOCKS[block.tag], block.findtext("./AttributeList/Number", "")
        language = block.findtext("./AttributeList/ProgrammingLanguage", "")
        instance = block.findtext("./AttributeList/InstanceOfName")
        read.add(name)
        facts = [["Type", "Instance DB" if instance else kind], ["Number", number], ["Language", language]]
        if instance:
            facts.append(["Instance of", instance])
        if block.findtext("./AttributeList/MemoryLayout"):
            facts.append(["Access", block.findtext("./AttributeList/MemoryLayout")])
        folder = listed.get(name, {}).get("folder", "")
        blocks.append(((kind, int(number or 0)), folder, leaf(f"{name} [{kind}{number}]", kind, {
            "facts": facts, "members": _interface(block, f"{name}." if kind == "DB" else ""),
            "source": source(name), "edit": editable(name)})))
    for name, info in listed.items():  # listed but not exportable: know-how protected, inconsistent
        if name not in read:
            blocks.append((("ZZ", info["number"]), info.get("folder", ""), leaf(name, "locked", {
                "facts": [["Type", info["type"]], ["Note", "TIA did not export this block (protected or inconsistent)"]],
                "members": [], "source": ""})))
    order = {"OB": 0, "FB": 1, "FC": 2, "DB": 3, "ZZ": 4}
    blocks.sort(key=lambda b: (order[b[0][0]], b[0][1]))

    types = []
    folders = {t["name"]: t.get("folder", "") for t in listing.get("types", [])}
    for path, document in _documents(directory / "types"):
        for struct in document.findall("SW.Types.PlcStruct"):
            name = struct.findtext("./AttributeList/Name")
            types.append((folders.get(name, ""), leaf(name, "UDT", {
                "facts": [["Type", "PLC data type"]], "members": _interface(struct, ""), "source": source(name),
                "edit": editable(name)})))

    tables = []
    for path, document in _documents(directory / "tags"):
        for table in document.findall("SW.Tags.PlcTagTable"):
            name = table.findtext("./AttributeList/Name")
            rows = []
            for tag in table.findall("./ObjectList/SW.Tags.PlcTag"):
                note = tag.find("./ObjectList/MultilingualText")
                rows.append([tag.findtext("./AttributeList/Name"), tag.findtext("./AttributeList/DataTypeName", ""),
                             tag.findtext("./AttributeList/LogicalAddress", ""), "" if note is None else _comment(note)])
            tables.append(leaf(name, "tags", {"facts": [["Tags", str(len(rows))]], "tags": rows,
                                         "edit": {"kind": "tags", "table": name}}, str(len(rows))))

    hardware = []
    for device in listing.get("devices", []):
        configuration = leaf("Device configuration", "device", {
            "facts": [["Station", device["name"]]], "modules": device["items"],
            "settings": [s for s in listing.get("settings") or [] if s.get("writable")],
            "edit": {"kind": "hardware"}})
        modules = [configuration] + [leaf(item["name"], "module", {"facts": [["Order number / type", item["type_identifier"]]]
                                                                  + ([["Slot", str(item["slot"])]] if "slot" in item else [])})
                                     for item in device["items"]]
        hardware.append({"label": device["name"], "icon": "device", "children": modules})

    software = [{"label": "Program blocks", "icon": "folder", "children": foldered((f, n) for _, f, n in blocks)},
                {"label": "PLC data types", "icon": "folder", "children": foldered(types)},
                {"label": "PLC tags", "icon": "folder", "children": tables}]
    nodes = [{"label": "Devices & modules", "icon": "device", "children": hardware},
             {"label": listing.get("plc") or "PLC", "icon": "cpu", "children": software}]
    name = listing.get("project", {}).get("name")
    return ([{"label": name, "icon": "project", "children": nodes}] if name else nodes), details
