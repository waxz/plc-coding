"""One checksum per project and per PLC, to see whether two TIA projects hold the same.

The files of a project folder differ even between two saves of the same project (TIA writes ids and times
into them), so this hashes what the project holds: every block, data type, tag table and watch table as TIA
exports it, the block numbers, the modules and the settings. The project is only read.

Through the bridge it runs on the TIA PC (bridge/server.py): the sources stay there, checksums come back.
"""
import hashlib
import json
import re
import tempfile

import project_sync
from tia import TiaError
from tia_project import DEFAULT_TABLES, _io


def _hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _alike(row):
    """(name, text) without what TIA itself writes differently in another project: ids and order, the default
    tag table's name in the language of TIA, and values ("T#5ms" as "T#5MS", "true" as "TRUE") once it has read a source."""
    name, text = row["name"], row["text"]
    if row["kind"] == "tag" and name in DEFAULT_TABLES:
        text = text.replace(f"<Name>{name}</Name>", f"<Name>{DEFAULT_TABLES[0]}</Name>", 1)
        name = DEFAULT_TABLES[0]
    return name, project_sync.canonical(text) or VALUE.sub(_value, text)


# a comment, text or name in quotes (left alone), or a value TIA writes in its own way
VALUE = re.compile(r"""//[^\n]*|\(\*.*?\*\)|'[^'\n]*'|"[^"\n]*"|\b(?:L?TIME|L?T)#[\w.]+|\b(?:TRUE|FALSE)\b|\b(?:2|8|16)#[\dA-F_]+""", re.I | re.S)


def _value(match):
    text = match[0]
    if text[0] in "/('\"":
        return text
    text = text.upper()
    base, _, digits = text.partition("#")
    return f"{base}#{digits.replace('_', '').lstrip('0') or '0'}" if base in ("2", "8", "16") else text


def _together(parts):
    return _hash("\n".join(f"{name} {parts[name]}" for name in sorted(parts)))


def of_plc(tia, name, devices, work, say=lambda text: None):
    """{"checksum", "objects": {what: checksum}, "unread": {what: why}}"""
    objects, unread = {}, {}
    with tempfile.TemporaryDirectory(dir=work) as folder:
        _, rows = project_sync.exported(tia, project_sync.Folder(folder), name, say, work=work)
        for row in rows:
            if row.get("skipped"):
                unread[row["name"]] = row["skipped"]
            else:  # the same whatever order TIA lists the tags in
                what, text = _alike(row)
                objects[f"{row['kind']} {what}"] = _hash(text)
    for block in tia.plc(name).blocks.list():
        if block.get("system"):  # TIA numbers these
            continue
        objects[f"number {block['name']}"] = _hash(str(block.get("number")))
    settings = {}
    for setting in tia.run("device", "attribute", "--device", name):
        # who made it is not what it does; an empty one is there or not with the version it was made in
        if setting["writable"] and setting["name"] != "Author" and str(setting["value"] or "").strip():
            settings.setdefault(setting["item"], []).append([setting["name"], str(setting["value"])])
    for item, values in settings.items():
        objects[f"settings {item}"] = _hash(json.dumps(sorted(values)))
    for what, read in (("io", lambda: {k: [a["start"], a["length"]] for k, a in _io(tia, name)[0].items()}),
                       ("technology", lambda: {t["name"]: t for t in tia.run("technology", "list", "--device", name)})):
        try:
            objects.update({f"{what} {key}": _hash(json.dumps(value, sort_keys=True)) for key, value in read().items()})
        except TiaError as error:  # an older tia.exe
            unread[what] = str(error).splitlines()[0][:160]
    station = next((d for d in devices if any(i["name"] == name for i in d["items"])), {"items": []})
    for item in station["items"]:
        objects[f"module {item['name']}"] = _hash(json.dumps(
            [item.get("type_identifier"), sorted(a.get("address") or "" for a in item.get("addresses") or [])]))
    return {"checksum": _together(objects), "objects": objects, "unread": unread}


def of_project(tia, work=None, say=lambda text: None, only=None):
    """{"checksum", "plcs": {name: of_plc()}} of the open project, or of one PLC in it."""
    names, devices = [p["name"] for p in tia.project_info()["plcs"]], tia.devices()
    if only:
        if only not in names:
            raise ValueError(f"no PLC {only} in this project (it has {', '.join(names)})")
        names = [only]
    found = {}
    for name in names:
        say(f"{name}…")
        found[name] = of_plc(tia, name, devices, work, say)
    return {"checksum": _together({n: p["checksum"] for n, p in found.items()}), "plcs": found}


def compare(first, second):
    """What differs between two results of of_project. "identical" is only said when everything could be read."""
    plcs, unread = {}, 0
    for name in sorted({*first["plcs"], *second["plcs"]}):
        a, b = first["plcs"].get(name), second["plcs"].get(name)
        if a is None or b is None:
            plcs[name] = {"same": False, "only_in": "first" if b is None else "second"}
            continue
        # what one side could not read is not known to differ
        skipped = {**b["unread"], **a["unread"]}
        known = lambda what: what.split(" ", 1)[1] not in skipped or what.startswith("number ")  # noqa: E731
        both = {what for what in {*a["objects"], *b["objects"]} if known(what)}
        # a timer's data block has a number of its own in one and lies under "System blocks" in the other
        both -= {w for w in both if w.startswith("number ") and (w in a["objects"]) != (w in b["objects"])
                 and (w[7:] in skipped or all(f"block {w[7:]}" in side["objects"] for side in (a, b)))}
        different = sorted(w for w in both if w in a["objects"] and w in b["objects"] and a["objects"][w] != b["objects"][w])
        only = {side: sorted(w for w in both if w in mine["objects"] and w not in other["objects"])
                for side, mine, other in (("first", a, b), ("second", b, a))}
        unread += len(skipped)
        plcs[name] = {"same": not (different or only["first"] or only["second"]), "checksums": [a["checksum"], b["checksum"]],
                      "compared": len(both), "different": different, "only_in_first": only["first"],
                      "only_in_second": only["second"], "unread": skipped}
    same = all(p["same"] for p in plcs.values())
    return {"checksums": [first["checksum"], second["checksum"]], "identical": same and not unread,
            "same_as_far_as_read": same, "unread": unread, "plcs": plcs}
