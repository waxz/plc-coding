"""Writes an edit into the TIA project: back it up, apply, compile, and save only if all of it worked.

Nothing is downloaded to a PLC.
"""
import contextlib
import ipaddress
import shutil
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from .studio import MAX_SOURCE, explain

SUFFIXES = (".scl", ".db", ".udt", ".awl")

import backups


def check(change):
    """Refuses a malformed change before TIA is started for it."""
    kind = change.get("kind")
    if kind == "source":
        if change.get("suffix") not in SUFFIXES or not str(change.get("text", "")).strip() or len(change["text"]) > MAX_SOURCE:
            raise ValueError("the source is missing, too large or of an unknown kind")
    elif kind == "tags":
        rows = change.get("rows")
        if not change.get("table") or not isinstance(rows, list):
            raise ValueError("no tag table or rows")
        names = [str(r.get("name", "")).strip() for r in rows]
        if not all(names) or len({n.lower() for n in names}) != len(names):
            raise ValueError("every tag needs a name of its own")
        if not all(str(r.get("type", "")).strip() for r in rows):
            raise ValueError("every tag needs a data type")
    elif kind == "hardware":
        for key in ("ip", "mask"):
            if change.get(key):
                ipaddress.IPv4Address(change[key])
        module = change.get("module")
        if module and not (module.get("type") and module.get("name") and str(module.get("slot", "")).isdigit()):
            raise ValueError("a new module needs an order number, a name and a slot number")
        if not (change.get("ip") or change.get("settings") or module):
            raise ValueError("nothing was changed")
    else:
        raise ValueError(f"unknown kind of edit: {kind}")


def tag_conflicts(rows, table, others, blocks=()):
    """What is wrong with the rows of a tag table: [{row, severity, message, overwrite}].

    others: (table, name, address) of the tags of the other tables; blocks: names of blocks and types.
    overwrite says that saving may go ahead if asked to: a later row then replaces an earlier one of
    the same name, and a shared address stays shared.
    """
    from sclang.audit import bits
    from sclang.semantics import NOT_ALONE, REFUSED_TAG
    found, names, memory = [], {}, {}

    def say(row, severity, message, overwrite=False):
        found.append({"row": row, "severity": severity, "message": message, "overwrite": overwrite})

    def take(row, name, address, where):
        place = bits(address)
        if not place:
            return
        area, first, after = place
        for start, end, other, at in memory.get(area, []):
            if row is not None and first < end and start < after:
                say(row, "warning", f"{name} ({address}) shares memory with {other} ({at})", overwrite=True)
                break
        memory.setdefault(area, []).append((first, after, name + where, address))

    for owner, name, address in others:
        names[name.lower()] = f"the tag of this name in table {owner}"
        take(None, name, address, f" of table {owner}")
    for block in blocks:
        names[block.lower()] = "the block or data type of this name"
    here = {}
    for number, row in enumerate(rows):
        name, address = str(row.get("name", "")).strip(), str(row.get("address", "")).strip()
        key = name.lower()
        if not name:
            say(number, "error", "a tag needs a name")
            continue
        if key in here:
            say(number, "error", f"{name} is also in row {here[key] + 1}: names are not case-sensitive", overwrite=True)
        elif key in names:
            say(number, "error", f"{name} collides with {names[key]}")
        here[key] = number
        if name.upper() in REFUSED_TAG:
            say(number, "error", f"{name} is the name of a system data type")
        elif name.upper() in NOT_ALONE:
            say(number, "warning", f"{name} only works in quotes: alone, TIA reads it as something else")
        take(number, name, address, "")
    return found


def replaced(rows):
    """One row per name, the later one winning: what "overwrite" saves."""
    last = {str(row.get("name", "")).strip().lower(): row for row in rows}
    return [row for row in rows if last[str(row.get("name", "")).strip().lower()] is row]


def edit_tags(path, rows):
    """Makes the tag table XML hold exactly these rows; rows keep their tag through "original"."""
    tree = ET.parse(path)
    table = tree.getroot().find("SW.Tags.PlcTagTable")
    objects = table.find("ObjectList")
    if objects is None:
        objects = ET.SubElement(table, "ObjectList")
    old = {t.findtext("./AttributeList/Name"): t for t in objects.findall("SW.Tags.PlcTag")}
    culture = next((c.text for c in table.iter("Culture")), "en-US")
    for tag in old.values():
        objects.remove(tag)

    def child(parent, name, **attributes):
        found = parent.find(name)
        return ET.SubElement(parent, name, attributes) if found is None else found

    for position, row in enumerate(rows):
        tag = old.pop(row.get("original"), None)
        if tag is None:
            tag = ET.Element("SW.Tags.PlcTag", {"ID": "0", "CompositionName": "Tags"})
        attributes = child(tag, "AttributeList")
        for key, value in (("DataTypeName", row["type"]), ("LogicalAddress", row.get("address", "")), ("Name", row["name"])):
            child(attributes, key).text = str(value).strip()
        comment = str(row.get("comment", ""))
        item = tag.find("./ObjectList/MultilingualText/ObjectList/MultilingualTextItem/AttributeList")
        if item is None and comment:
            text = child(child(tag, "ObjectList"), "MultilingualText", ID="0", CompositionName="Comment")
            entry = child(child(text, "ObjectList"), "MultilingualTextItem", ID="0", CompositionName="Items")
            item = child(entry, "AttributeList")
            child(item, "Culture").text = culture
        if item is not None:
            child(item, "Text").text = comment
        objects.insert(position, tag)
    for number, element in enumerate(e for e in tree.getroot().iter() if "ID" in e.attrib):
        element.set("ID", format(number, "X"))
    tree.write(path, encoding="utf-8", xml_declaration=True)


def apply(plc, tia, change, work, log):
    """Makes the change in the open project and compiles; raises if the result has errors."""
    sources = []
    if change["kind"] == "source":
        source = work / f"editor{change['suffix']}"
        source.write_text(change["text"].replace("\r\n", "\n"), encoding="utf-8-sig")
        sources = [source]
        log("Generating from the source…")
        plc.import_sources(source)
    elif change["kind"] == "tags":
        files = plc.tags.export(work / "tags", name=change["table"])
        if not files:
            raise ValueError(f"no tag table {change['table']}")
        path = next(Path(work / "tags").rglob("*.xml"))
        edit_tags(path, change["rows"])
        log("Importing the tag table…")
        plc.tags.import_files(path)
    else:
        if change.get("ip"):
            log(f"Setting the address to {change['ip']}…")
            plc.set_ip(change["ip"], mask=change.get("mask") or None)
        for setting in change.get("settings") or []:
            log(f"Setting {setting['item']}.{setting['name']} = {setting['value']}…")
            tia.set_setting(setting["name"], str(setting["value"]), setting["item"], plc.name)
        module = change.get("module")
        if module:
            log(f"Plugging {module['type']} into slot {module['slot']}…")
            plc.plug_module(module["type"], module["name"], int(module["slot"]))
    log("Compiling…")
    warnings = 0
    for hardware in ((True, False) if change["kind"] == "hardware" else (False,)):
        result = plc.compile(hardware=hardware)
        warnings += result["warnings"]
        if result["errors"]:
            raise ValueError("\n".join(explain(result["messages"], sources)) or "compile failed")
    log(f"Compiled without errors ({warnings} warnings).")


def save_into_project(project, device, change, directory, log, export):
    """export(tia, plc, directory) writes what the page shows; it runs after the save."""
    from tia import session
    dry = change.get("dry")
    if dry:
        log("Checking with TIA Portal; nothing will be saved…")
    covered = contextlib.nullcontext(backups.Guard()) if dry else backups.before(project, log)
    with covered as guard, tempfile.TemporaryDirectory() as work, session(project) as tia:
        plc = tia.plc(device)
        apply(plc, tia, change, Path(work), log)
        if dry:
            log("Nothing was saved (check only).")
            return
        guard.saving = True
        tia.save_project()
        guard.saved = True
        log("Project saved. The PLC was not downloaded.")
        export(tia, plc, directory)


class Job:
    """One save at a time, with the log the page shows."""

    def __init__(self):
        self.state, self.log = "idle", []
        self._lock = threading.Lock()

    def start(self, work):
        with self._lock:
            if self.state == "working":
                raise ValueError("a save is already running")
            self.state, self.log = "working", []

        def run():
            try:
                work(self.log.append)
                self.state = "done"
            except Exception as error:
                self.log.append(str(error))
                self.log.append("Nothing was saved." if "Project saved. The PLC was not downloaded." not in self.log
                                else "The project is saved, but reading it again failed: press ⟳ TIA.")
                self.state = "failed"

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        return thread

    def status(self):
        return {"state": self.state, "log": list(self.log)}
