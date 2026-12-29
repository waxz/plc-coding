"""A TIA project's blocks, data types and tag tables as files in a folder, and back.

    <root>/tia-source/<PLC>/blocks|types|tags/...   the files you edit and keep in git
    <root>/.tia-sync/base/...                each file as it was when it last agreed with TIA
    <root>/.tia-sync/theirs/...              TIA's version, where both sides changed

Only files under tia-source/ are pushed. Code from elsewhere is first staged there (see stage).

Three versions decide what happens: the file, the base, and what TIA holds now.

- Pull never overwrites a file you changed, and never deletes a file.
- Push takes only files you changed, refuses if TIA changed the same object, and saves the
  project (after a backup) only if it then compiles without errors.

Text is compared and stored with "\\n" line ends; TIA gets CRLF (see vscode_bridge.for_import).
A library that plc-project.json lists for a PLC (sclang/plcs.py) is part of it: its files appear here as
<source>/<PLC>/@library/<name>/..., which is only a name; they stay in the library's folder and are never written.
What TIA made of a library file at the last push is its base, and the text that was sent is kept beside it
(.tia-sync/sent), because TIA formats a source in its own way.

The files are the source: a tag table is pushed like a block, and deleting a file deletes the
object in TIA with the next push.
"""
import json
import re
import shutil
import tempfile
import xml.etree.ElementTree as ElementTree
from pathlib import Path

from sclang import plcs

PUSHABLE = (".udt", ".scl", ".db", ".awl")
LANGUAGES = {"SCL": ".scl", "DB": ".db", "STL": ".awl", "LAD": ".xml", "FBD": ".xml"}  # LAD/FBD as SimaticML
ORDER = {".udt": 0, ".xml": 1, ".scl": 2, ".awl": 2, ".db": 3}  # types, tags, code, then instance blocks
STATE = ".tia-sync"
DECLARATION = re.compile(r'^\s*(FUNCTION_BLOCK|FUNCTION|ORGANIZATION_BLOCK|DATA_BLOCK|TYPE)\s+"([^"]+)"', re.M)
SUFFIX_OF = {"TYPE": ".udt", "DATA_BLOCK": ".db"}  # everything else is .scl
LINK = "@library"
APART = ("tia-project", "node_modules", "backups")  # beside a PLC's sources when its folder is the project's
FOLDER = {"watch": "watch"}  # tia-source/<PLC>/watch/ for TIA's watch tables; other kinds take a plural


def pushable(relative):
    suffix = Path(relative).suffix.lower()
    return suffix in PUSHABLE or suffix == ".xml" and any(f"/{part}/" in f"/{relative}" for part in ("tags", "blocks", "watch"))


def order(relative):
    """Types, tag tables, code, instance blocks, then LAD/FBD blocks (they call the others)."""
    suffix = Path(relative).suffix.lower()
    if suffix == ".xml" and "/blocks/" in f"/{relative}":
        return 4
    if suffix == ".xml" and "/watch/" in f"/{relative}":
        return 5  # watch tables name tags and blocks
    return ORDER.get(suffix, 9)


def split(text):
    """[(keyword, name, text of that block)]; a comment above a block goes with it."""
    found, at = [], 0
    for match in DECLARATION.finditer(text):
        if match.start() < at:
            continue
        end = re.compile(rf"^\s*END_{match[1]}\b.*(?:\n|$)", re.M).search(text, match.end())
        stop = end.end() if end else len(text)
        found.append((match[1], match[2], text[at:stop].strip("\n") + "\n"))
        at = stop
    return found


def declares(relative, text):
    """[(kind, name in small letters)] of a source file, as the manifest has them."""
    if relative.lower().endswith(".xml"):
        kind = "block" if "/blocks/" in f"/{relative}" else "watch" if "/watch/" in f"/{relative}" else "tag"
        return [(kind, Path(relative).stem.lower())]
    return [("type" if word == "TYPE" else "block", name.lower()) for word, name, _ in split(text or "")]


def stable(xml):
    """Without the header that says when and with what it was exported: it differs every time."""
    return re.sub(r"[ \t]*<DocumentInfo>.*?</DocumentInfo>\n", "", xml, flags=re.S)


def safe(name):
    """A name from TIA as one file or folder name: it cannot leave the folder it is put in."""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", cleaned or "_"):
        cleaned = "_" + cleaned
    return cleaned or "_"


def read(path):
    """The text of a file as it is compared, or None if there is no file."""
    try:
        return path.read_text(encoding="utf-8-sig", errors="replace")  # universal newlines
    except OSError:
        return None


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


class Folder:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.state = self.root / STATE
        self.source = plcs.source_of(self.root)
        try:
            self.manifest = json.loads((self.state / "manifest.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.manifest = {"device": "", "objects": {}}  # relative path -> {"name", "kind"}
        self.prefix = "" if self.source == "." else self.source + "/"
        model = plcs.read(self.root) or {"plcs": []}
        self.folders = {p["name"]: "/".join(Path(p["folder"].replace("\\", "/")).parts) for p in model["plcs"]}
        self.linked = {}  # relative path -> the library's file
        for name, folder in self.folders.items():
            for library in plcs.libraries_of(self.root / self.source / folder) or []:
                if not library["path"].is_dir():
                    raise ValueError(f"the library {library['reference']} is not there ({library['path']}): see {plcs.PROJECT}")
                for file in sorted(library["path"].rglob("*")):
                    inner = file.relative_to(library["path"]).as_posix()
                    if file.is_file() and pushable(inner):
                        self.linked[f"{self.of(name)}{LINK}/{library['name']}/{inner}"] = file

    def of(self, device):
        """Where a PLC's files are: "tia-source/PLC_1/", or "" when they are the whole folder."""
        inner = self.folders.get(device, safe(device))
        return self.prefix + (inner + "/" if inner else "")

    def local(self, relative):
        """The text of a file as it is compared. A library file that is as it was sent counts as what TIA made of it."""
        text = read(self.inside(relative))
        if relative in self.linked and text is not None and text == read(self.state / "sent" / relative):
            made = read(self.base(relative))
            return text if made is None else made
        return text

    def sent(self, relative):
        if relative in self.linked:
            write(self.state / "sent" / relative, read(self.linked[relative]))

    def save(self):
        write(self.state / "manifest.json", json.dumps(self.manifest, indent=1, sort_keys=True))

    # one record for the whole folder: an object's PLC is the folder it lies in, tia-source/<PLC>/
    def plc_of(self, relative):
        for name in sorted(self.folders, key=lambda n: -len(self.folders[n])):
            if relative.startswith(self.of(name)):
                return name
        parts = relative[len(self.prefix):].split("/") if relative.startswith(self.prefix) else []
        if len(parts) < 2:
            return self.manifest["device"]
        known = self.manifest.get("devices", {})
        return known.get(parts[0], self.manifest["device"] if safe(self.manifest["device"]) == parts[0] else parts[0])

    def devices(self):
        """The PLCs that have been pulled into the folder."""
        held = {self.plc_of(r) for r in self.manifest["objects"] if r.startswith(self.prefix)}
        return sorted(held | ({self.manifest["device"]} - {""}))

    def inside(self, relative):
        if relative in self.linked:
            return self.linked[relative]
        path = (self.root / relative).resolve()
        if self.root not in path.parents:
            raise ValueError(f"{relative} is outside the folder")
        return path

    def base(self, relative):
        return self.state / "base" / relative

    def relative(self, file):
        return Path(file).resolve().relative_to(self.root).as_posix()

    def stage(self, file, overwrite=False, device=None):
        """Copies the blocks of a source file into the TIA source, one file per block.

        Nothing is written if a block there differs and overwrite is false: those are reported as
        {"source file", "staged file"} pairs, to be compared or overwritten.
        """
        held = self.devices()
        if not held:
            raise ValueError("pull the project into this folder first")
        if device and device not in held:
            raise ValueError(f"{device} has not been pulled into this folder; it has: {', '.join(held)}")
        if not device and len(held) > 1:
            raise ValueError(f"the folder has several PLCs ({', '.join(held)}): set tiaScl.device to say which one")
        device = device or held[0]
        file = Path(file)
        text = read(file)
        if text is None:
            raise ValueError(f"{file} cannot be read")
        blocks = split(text)
        if not blocks:
            raise ValueError(f"{file.name} declares no block or data type")
        known = {(o["kind"], o["name"].lower()): relative for relative, o in self.manifest["objects"].items()
                 if self.plc_of(relative) == device}
        shared = {key: r for r, path in self.linked.items() if self.plc_of(r) == device for key in declares(r, read(path))}
        plan = []
        for keyword, name, body in blocks:
            kind = "type" if keyword == "TYPE" else "block"
            relative = shared.get((kind, name.lower())) or known.get((kind, name.lower())) or "/".join(
                (*self.of(device).strip("/").split("/"), kind + "s", safe(name) + SUFFIX_OF.get(keyword, ".scl")))
            relative = relative.lstrip("/")
            if relative in self.linked:
                raise ValueError(f"{device} has {name} from its shared library {relative.split(LINK + '/')[-1].split('/')[0]} already: a copy would be a second one")
            plan.append((relative, body, read(self.inside(relative))))
        differing = [relative for relative, body, there in plan if there is not None and there != body]
        if differing and not overwrite:
            return {"staged": [], "differing": differing}
        for relative, body, there in plan:
            if there != body:
                write(self.inside(relative), body)
        return {"staged": [relative for relative, _, _ in plan], "differing": []}

    def conflicts(self):
        theirs = self.state / "theirs"
        return sorted(p.relative_to(theirs).as_posix() for p in theirs.rglob("*") if p.is_file())

    def resolve(self, file, take_theirs):
        """Ends a conflict: TIA's version becomes the base, and with take_theirs the file too.

        With take_theirs false the file stays as it is (merged by hand, say) and the next push
        sends it over TIA's version.
        """
        relative = self.relative(file)
        theirs = read(self.state / "theirs" / relative)
        if theirs is None:
            raise ValueError(f"{relative} is not in conflict")
        if take_theirs and relative in self.linked:
            raise ValueError(f"{self.linked[relative]} belongs to a library that other programs may use: change it there by hand, "
                             "or keep your file and push it")
        if take_theirs:
            write(self.inside(relative), theirs)
        write(self.base(relative), theirs)
        (self.state / "theirs" / relative).unlink()

    def changed(self):
        """Files that differ from their base, and new ones: what a push would send."""
        found = []
        top = self.root / self.source
        for path in sorted(top.rglob("*")):
            inner = path.relative_to(top).parts
            if path.is_file() and not (self.source == "." and (inner[0] in APART or any(p.startswith(".") for p in inner))):
                relative = self.prefix + "/".join(inner)
                if pushable(relative) and not alike(read(path), read(self.base(relative))):
                    found.append(relative)
        return found + [r for r in self.linked if not alike(self.local(r), read(self.base(r)))]

    def deleted(self):
        """Files that were pulled and are gone: a push deletes what they held."""
        return sorted(r for r in self.manifest["objects"] if r.startswith(self.prefix) and pushable(r)
                      and not self.inside(r).exists() and self.base(r).is_file())


def move_source(root, wanted):
    """Changes the project's source folder. An existing one is moved with the sync record; when the new
    folder is there already, it is used as it is. Returns {"sourceFolder", "was", "moved"}."""
    wanted = str(wanted).replace("\\", "/").strip().strip("/")
    parts = wanted.split("/")
    if not wanted or ":" in wanted or any(p in ("", ".", "..") or p.startswith(".") for p in parts):
        raise ValueError("the source folder is a folder inside the project, such as tia-source")
    folder = Folder(root)
    was = folder.source
    report = {"sourceFolder": wanted, "was": was, "moved": False}
    if wanted == was:
        return report
    if f"{wanted}/".startswith(f"{was}/") or f"{was}/".startswith(f"{wanted}/"):
        raise ValueError(f"the new source folder and {was} cannot lie inside each other")
    target, old = folder.inside(wanted), folder.root / was
    data = plcs.read(folder.root) or plcs._named(folder.root)
    config = folder.root / "tia-project.json"
    described = json.loads(config.read_text(encoding="utf-8-sig")) if config.is_file() else None
    if target.exists() and not target.is_dir():
        raise ValueError(f"{wanted} is a file")
    if old.is_dir() and not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        old.rename(target)
        report["moved"] = True

        def renamed(relative):
            return wanted + relative[len(was):] if relative.startswith(was + "/") else relative

        folder.manifest["objects"] = {renamed(r): o for r, o in folder.manifest["objects"].items()}
        for kind in ("base", "theirs"):
            held = folder.state / kind / was
            if held.is_dir():
                (folder.state / kind / wanted).parent.mkdir(parents=True, exist_ok=True)
                shutil.rmtree(folder.state / kind / wanted, ignore_errors=True)
                held.rename(folder.state / kind / wanted)
        if (folder.state / "manifest.json").is_file():
            folder.save()
    data["sourceFolder"] = wanted
    plcs._save(folder.root, data)
    if described is not None:
        described["sources"] = wanted
        write(config, json.dumps(described, indent=2) + "\n")
    return report


def device_name(tia, wanted):
    names = [p["name"] for p in tia.project_info()["plcs"]]
    if wanted:
        if wanted not in names:
            raise ValueError(f"no PLC {wanted} in the project; it has: {', '.join(names)}")
        return wanted
    if len(names) != 1:
        raise ValueError(f"the project has these PLCs: {', '.join(names) or 'none'}; set tiaScl.device")
    return names[0]


def objects(plc):
    """(kind, name, folder, suffix or None) of everything a pull looks at."""
    for block in plc.blocks.list():
        if block.get("system") and block.get("language") != "DB":
            continue  # TIA brings these itself; the data blocks beside them (timers, edges) are the program's
        # an edge's data block is "protected" as its R_TRIG is, but has a source all the same; TIA refuses one that has none
        suffix = None if block.get("protected") and block.get("language") != "DB" else LANGUAGES.get(block.get("language"))
        yield "block", block["name"], block.get("folder") or "", suffix
    for data_type in plc.types.list():
        yield "type", data_type["name"], data_type.get("folder") or "", ".udt"


def export_text(plc, name, suffix, work):
    if suffix == ".xml":  # a LAD/FBD block: its SimaticML, without the export's date
        with tempfile.TemporaryDirectory(dir=work) as into:
            files = [f for f in plc.blocks.export(Path(into), name=name) if Path(f).stem.lower() == name.lower()] or \
                plc.blocks.export(Path(into), name=name)
            return stable(read(Path(files[0]))) if files else None
    target = Path(work) / f"object{suffix}"
    target.unlink(missing_ok=True)
    plc.export_source(target, name)
    return read(target)


def reason(error):
    """Why TIA did not export something, in one line: its first line only says which call failed."""
    lines = [line.strip() for line in str(error).splitlines() if line.strip()]
    lines = [line for line in lines if not re.fullmatch(r"\d+ exported, \d+ failed", line)] or lines
    if any("nconsistent" in line for line in lines):
        lines.append("Compile it in TIA Portal, save, and pull again.")
    return " ".join(lines)[:400]


def export_batch(plc, listed, work, say):
    """{name: text} of what can be exported several at a time: every command makes TIA Portal look through the
    PLC's blocks again, so one per block takes minutes on a large PLC. What is missing here (a block that does
    not export takes its whole command with it) is exported on its own, which also says why."""
    from tia import TiaError
    found = {}
    for suffix in (".udt", ".scl", ".db", ".awl"):
        names = [name for _, name, _, its in listed if its == suffix]
        if len(names) < 2:
            continue
        say(f"Exporting {len(names)} {suffix} sources together…")
        target = Path(work) / f"batch{suffix}"
        try:
            plc.export_source(target, *names)
        except TiaError as error:
            say(f"Not together ({str(error).splitlines()[0][:120]}): one at a time")
            continue
        text = read(target) or ""
        blocks = split(text)
        # only when the pieces are all of it and each name is there once: else a text could be cut short
        if sorted(n.lower() for _, n, _ in blocks) != sorted(n.lower() for n in names) \
                or "".join("".join(body for _, _, body in blocks).split()) != "".join(text.split()):
            say("Could not take the file apart: one at a time")
            continue
        starts = [0]  # cut where each block begins: what TIA wrote after one stays with it, as in a file of its own
        for _, _, body in blocks[1:]:
            starts.append(text.index(body.rstrip("\n"), starts[-1] + 1))
        texts = {n.lower(): text[start:end] for (_, n, _), start, end in zip(blocks, starts, [*starts[1:], len(text)])}
        found.update({name: texts[name.lower()] for name in names})
    ladder = [name for _, name, _, its in listed if its == ".xml"]
    if len(ladder) >= 5:  # it exports every block, so it pays only from a few on
        say(f"Exporting {len(ladder)} LAD/FBD blocks together…")
        into = Path(work) / "batch-blocks"
        try:
            files = {Path(f).stem.lower(): Path(f) for f in plc.blocks.export(into, check=False) or []}
        except TiaError as error:
            say(f"Not together ({str(error).splitlines()[0][:120]}): one at a time")
            files = {}
        found.update({name: stable(read(files[name.lower()])) for name in ladder if name.lower() in files})
    return found


def merge(folder, relative, theirs, report):
    """Brings one object's TIA text into the folder."""
    local_path, base_path = folder.inside(relative), folder.base(relative)
    local, base = folder.local(relative), read(base_path)
    if relative in folder.linked:  # it is not ours to change: TIA's version is noted, never written over it
        if base is None and local == read(folder.state / "sent" / relative):
            base = local = theirs  # the project was just made from it
        if not alike(local, theirs):
            if alike(base, theirs):
                report["kept"].append(relative)
                return
            write(folder.state / "theirs" / relative, theirs)
            report["conflicts"].append(relative)
            return
    if local is None and base is not None and alike(base, theirs):
        report["kept"].append(relative)  # deleted here only: do not bring it back
        return
    if local is None or alike(local, base):
        if local != theirs:
            write(local_path, theirs)
            report["added" if local is None else "updated"].append(relative)
    elif not alike(local, theirs):
        if alike(base, theirs):
            report["kept"].append(relative)  # changed here only
            return
        write(folder.state / "theirs" / relative, theirs)
        report["conflicts"].append(relative)
        return
    write(base_path, theirs)
    (folder.state / "theirs" / relative).unlink(missing_ok=True)


def exported(tia, folder, device, say, work=None):
    """(plc name, rows): every object of the PLC as {"file", "name", "kind", "text"} or {"name", "skipped"}.
    work: where TIA may write its exports (default: the temporary folder)."""
    from tia import TiaError
    where = work
    name = device_name(tia, device)
    plc = tia.plc(name)
    known = {(o["kind"], o["name"].lower()): relative for relative, o in folder.manifest["objects"].items()
             if relative.startswith(folder.of(name))}
    for relative in folder.linked:  # a library's block, unless the PLC has a file of its own for it
        if relative.startswith(folder.of(name)):
            for kind, declared in declares(relative, read(folder.linked[relative])):
                mine = known.get((kind, declared))
                if not mine or not folder.inside(mine).is_file():
                    known[kind, declared] = relative
    used = set()

    def place(kind, object_name, group, suffix):
        relative = known.get((kind, object_name.lower()))
        parts = [*filter(None, folder.of(name).split("/")), FOLDER.get(kind, kind + "s"), *map(safe, filter(None, group.split("/")))]
        stem, number = safe(object_name), 1
        while not relative or relative.lower() in used:
            relative = "/".join([*parts, stem + (f"~{number}" if number > 1 else "") + suffix])
            number += 1
        used.add(relative.lower())
        return relative

    def rows():
        with tempfile.TemporaryDirectory(dir=where) as work:
            listed = list(objects(plc))
            together = export_batch(plc, listed, work, say)
            for number, (kind, object_name, group, suffix) in enumerate(listed, 1):
                if not suffix:
                    yield {"name": object_name, "skipped": "protected, or not SCL, STL, LAD, FBD or a data block"}
                    continue
                relative = place(kind, object_name, group, suffix)
                try:
                    text = together.get(object_name)
                    if text is None:
                        say(f"{number}/{len(listed)} {object_name}")
                        text = export_text(plc, object_name, suffix, work)
                except TiaError as error:
                    yield {"name": object_name, "file": relative, "skipped": reason(error)}
                    continue
                yield {"file": relative, "name": object_name, "kind": kind, "text": text}
            say("Tag tables…")
            for file in plc.tags.export(Path(work) / "tags"):
                path = Path(file)
                yield {"file": place("tag", path.stem, "", ".xml"), "name": path.stem, "kind": "tag", "text": stable(read(path))}
            say("Watch tables…")
            try:
                watched = plc.watch.export(Path(work) / "watch")
            except TiaError as error:
                watched = []
                try:  # one that TIA will not export must not hide the others
                    tables = [t["name"] for t in plc.watch.list()]
                except TiaError:  # a tia.exe from before watch tables: say so, and go on
                    tables = []
                    yield {"name": "watch tables", "skipped": reason(error)}
                for number, table in enumerate(tables):
                    try:
                        watched += plc.watch.export(Path(work) / f"watch{number}", name=table)
                    except TiaError as why:
                        yield {"name": table, "skipped": reason(why)}
            for file in watched or []:
                path = Path(file)
                yield {"file": place("watch", path.stem, "", ".xml"), "name": path.stem, "kind": "watch",
                       "text": stable(read(path))}

    return name, rows()


def pull(tia, root, device, say):
    folder = Folder(root)
    name, rows = exported(tia, folder, device, say)
    report = {key: [] for key in ("added", "updated", "kept", "conflicts", "skipped", "gone")}
    own = folder.of(name)
    others = {r: o for r, o in folder.manifest["objects"].items() if r.startswith(folder.prefix) and not r.startswith(own)}
    devices = {safe(d): d for d in [*folder.devices(), name]}
    seen = {}
    for row in rows:
        if "skipped" in row:
            report["skipped"].append(f"{row['name']}: {row['skipped']}")
            if row.get("file") in folder.manifest["objects"]:
                seen[row["file"]] = folder.manifest["objects"][row["file"]]
            continue
        merge(folder, row["file"], row["text"], report)
        seen[row["file"]] = {"name": row["name"], "kind": row["kind"]}

    # entries outside the TIA source are from version 0.3, which used plc/: nothing to report about them
    report["gone"] = sorted(r for r in set(folder.manifest["objects"]) - set(seen) if r.startswith(own))
    for relative in report["gone"]:  # no longer in TIA: the file stays, its history does not
        folder.base(relative).unlink(missing_ok=True)
    folder.manifest = {"device": name, "devices": devices, "objects": {**others, **seen}}
    folder.save()
    return report


def pull_all(tia, root, say):
    """pull() of every PLC of the project, as one report."""
    names = [p["name"] for p in tia.project_info()["plcs"]]
    if len(names) < 2:
        return pull(tia, root, None, say)
    report = {}
    for name in names:
        say(f"{name}…")
        for key, found in pull(tia, root, name, say).items():
            report.setdefault(key, []).extend(f"{name}: {f}" if key == "skipped" else f for f in found)
    return report


def canonical(xml):
    """A SimaticML text without ids and order, or None when it is not XML. A comment that is empty in a language
    is as good as none: TIA adds one for every language of the project."""
    def empty(element):
        return element.tag == "MultilingualTextItem" and not (element.findtext("AttributeList/Text") or "").strip()

    def flat(element):
        children = sorted(flat(child) for child in element if not empty(child))
        attributes = sorted((k, v) for k, v in element.attrib.items() if k != "ID")
        return f"{element.tag}{attributes}{(element.text or '').strip()}({''.join(children)})"

    if not (xml or "").lstrip("\ufeff").startswith("<?xml"):
        return None
    try:
        return flat(ElementTree.fromstring(xml.lstrip("\ufeff").encode()))
    except ElementTree.ParseError:
        return None


def alike(one, other):
    """Whether two texts say the same. A tag table lists its tags in no particular order (a station
    upload sorts them differently), and numbers them by that order."""
    if one == other:
        return True
    first = canonical(one)
    return first is not None and first == canonical(other)


def compare(tia, root, device, say):
    """The files against the project, like TIA's online/offline comparison. Changes nothing you edit.

    Returns {"rows": [{"file", "name", "kind", "status"}]}; what TIA holds is put into
    .tia-sync/compare/<file> to look at. status: same, here (changed in the files), tia (changed in
    the project), both, only-here, only-tia, gone (no longer in TIA), skipped.
    """
    folder = Folder(root)
    if not device and len(folder.devices()) > 1:  # never one of them unasked
        raise ValueError(f"the folder has several PLCs ({', '.join(folder.devices())}): set tiaScl.device to say which one")
    name, rows = exported(tia, folder, device or folder.manifest["device"] or None, say)
    own = folder.of(name)
    shutil.rmtree(folder.state / "compare", ignore_errors=True)
    found, seen = [], set()
    for row in rows:
        relative = row.get("file")
        seen.add(relative)
        if "skipped" in row:
            found.append({"file": relative, "name": row["name"], "kind": "block", "status": "skipped", "why": row["skipped"]})
            continue
        write(folder.state / "compare" / relative, row["text"])
        local, base = folder.local(relative), read(folder.base(relative))
        gone_here = local is None and base is not None
        status = (("deleted" if alike(base, row["text"]) else "both") if gone_here else
                  "only-tia" if local is None else "same" if alike(local, row["text"]) else
                  "tia" if alike(local, base) else "here" if alike(row["text"], base) else "both")
        # a conflict noted earlier may be over: keep the notes in step with what was just seen
        noted = folder.state / "theirs" / relative
        if status == "same":
            write(folder.base(relative), local)  # as the file has it, or it would count as changed
        if status == "both":
            write(noted, row["text"])
        else:
            noted.unlink(missing_ok=True)
        found.append({"file": relative, "name": row["name"], "kind": row["kind"], "status": status})
    for relative in sorted(set(folder.changed()) | {r for r in folder.manifest["objects"] if r.startswith(folder.prefix)}):
        if relative.startswith(own) and relative not in seen and folder.inside(relative).is_file():
            status = "gone" if relative in folder.manifest["objects"] else "only-here"
            found.append({"file": relative, "name": Path(relative).stem, "kind": "block", "status": status})
    return {"rows": found}


def push(tia, root, files, project, say, backup, overwrite=False, device=None):
    """overwrite: replace what TIA holds even if it changed there (the backup still has it).
    device: only this PLC's files, when no files are named.

    Returns {"saved", "errors", "warnings", "findings", "conflicts"} for the changed files given.
    """
    from tia import TiaError
    from vscode_bridge import begin_lines, findings, for_import, refused
    folder = Folder(root)
    if not folder.manifest["device"]:
        raise ValueError("pull the project into this folder first")
    changed, deleted = set(folder.changed()), set(folder.deleted())
    chosen = {folder.relative(f) for f in files} if files else {
        r for r in changed | deleted if not device or folder.plc_of(r) == device}
    # a block whose file was deleted because another file has it now (a shared library's, or the PLC's own again)
    # is replaced, not deleted: the two files go together
    replaced = {}  # new file -> the deleted one
    gone = {(folder.plc_of(r), folder.manifest["objects"][r]["kind"], folder.manifest["objects"][r]["name"].lower()): r for r in deleted}
    for relative in changed if gone else ():
        for kind, name in declares(relative, read(folder.inside(relative)) or ""):
            old = gone.get((folder.plc_of(relative), kind, name))
            if old and (old in chosen or relative in chosen):
                replaced[relative] = old
                chosen |= {old, relative}
    wanted = sorted(chosen, key=lambda r: (order(r), r))
    removed = [r for r in wanted if r in deleted]
    wanted = [r for r in wanted if r in changed]
    if not wanted and not removed:
        raise ValueError("no changed file to push")
    held = {}
    for relative in [*removed, *wanted]:
        held.setdefault(folder.plc_of(relative), []).append(relative)
    if len(held) > 1:
        raise ValueError("push one PLC at a time: " + ", ".join(f"{d} has {len(f)} file(s)" for d, f in sorted(held.items())))
    if device and device not in held:
        raise ValueError(f"these files belong to {next(iter(held))}, not to {device}")
    device = next(iter(held))
    plc = tia.plc(device)
    outcome = {"saved": False, "errors": 0, "warnings": 0, "findings": [], "conflicts": []}
    existing = present(plc)

    with tempfile.TemporaryDirectory() as work:
        for relative in [*removed, *wanted]:
            known = folder.manifest["objects"].get(relative)
            if known:
                key = (known["kind"], known["name"].lower())
                theirs = current(plc, known, relative, work) if key in existing else None
                if not alike(theirs, read(folder.base(relative))):
                    if theirs is not None:
                        write(folder.state / "theirs" / relative, theirs)
                    outcome["conflicts"].append(relative)
            elif relative in replaced:
                pass  # what TIA holds was looked at with the deleted file
            elif relative.lower().endswith(".xml"):  # a new tag table, or a new LAD/FBD block
                kind = "block" if "/blocks/" in f"/{relative}" else "watch" if "/watch/" in f"/{relative}" else "tag"
                if (kind, Path(relative).stem.lower()) in existing:
                    outcome["conflicts"].append(relative)
            else:  # a new file must not silently replace a block that was not pulled from it
                declared = [name for _, name, _ in split(read(folder.inside(relative)) or "")]
                if len(declared) != 1:  # after a push the file is rewritten with its one block
                    raise ValueError(f"{folder.linked[relative]}: a library needs one block per file" if relative in folder.linked
                                     else f"{relative}: one block per file; send it to the TIA source to split it")
                if any((kind, declared[0].lower()) in existing for kind in ("block", "type")):
                    outcome["conflicts"].append(relative)
        if outcome["conflicts"] and not overwrite:
            return outcome
        outcome["conflicts"] = []

        with backup(project, say) as guard:
            _send(tia, plc, folder, wanted, removed, existing, work, say, outcome, guard, device, set(replaced.values()))
    return outcome


def present(plc):
    """{(kind, name): suffix} of what the PLC holds."""
    found = {(kind, n.lower()): suffix for kind, n, _, suffix in objects(plc)}
    found.update({("tag", t["name"].lower()): ".xml" for t in plc.tags.list()})
    try:
        found.update({("watch", t["name"].lower()): ".xml" for t in plc.watch.list()})
    except Exception:  # a tia.exe from before watch tables
        pass
    return found


def current(plc, known, relative, work):
    """The object of a file as TIA holds it now."""
    if known["kind"] not in ("tag", "watch"):
        return export_text(plc, known["name"], Path(relative).suffix, work)
    with tempfile.TemporaryDirectory(dir=work) as into:
        files = (plc.watch if known["kind"] == "watch" else plc.tags).export(Path(into), name=known["name"])
        return stable(read(Path(files[0]))) if files else None


def _send(tia, plc, folder, wanted, removed, existing, work, say, outcome, guard, device, replaced=()):
    from tia import TiaError
    from vscode_bridge import begin_lines, findings, for_import, refused
    copies, sent = [], {}
    for number, relative in enumerate(wanted):
        (Path(work) / str(number)).mkdir()
        copies.append(for_import(folder.inside(relative), Path(work) / str(number)))
        sent[relative] = read(copies[-1])
    for relative in removed:
        known = folder.manifest["objects"][relative]
        if relative not in replaced and (known["kind"], known["name"].lower()) in existing:
            say(f"Deleting {known['name']} from the project…")
            getattr(plc, {"block": "blocks", "type": "types", "tag": "tags", "watch": "watch"}[known["kind"]]).delete(known["name"])
    for relative, copy in zip(wanted, copies):
        say(f"Generating from {relative}…")
        try:
            if relative.lower().endswith(".xml") and "/blocks/" in f"/{relative}":
                plc.blocks.import_files(copy)
            elif relative.lower().endswith(".xml") and "/watch/" in f"/{relative}":
                plc.watch.import_files(copy)
            elif relative.lower().endswith(".xml"):
                plc.tags.import_files(copy)
            else:
                plc.import_sources(copy)
        except TiaError as error:
            outcome.update(errors=1, findings=[refused(str(error), folder.inside(relative))])
            return
    say("Compiling…")
    result = plc.compile()
    outcome.update(errors=result["errors"], warnings=result["warnings"], messages=result["messages"],
                   findings=findings(result["messages"], begin_lines([folder.inside(r) for r in wanted])))
    if result["errors"]:
        return
    guard.saving = True
    tia.save_project()
    guard.saved = True
    outcome["saved"] = True
    say("Saved. Reading the pushed objects back…")
    for relative in removed:
        folder.base(relative).unlink(missing_ok=True)
        (folder.state / "theirs" / relative).unlink(missing_ok=True)
        folder.manifest["objects"].pop(relative, None)
    kinds = present(plc)
    for relative in wanted:
        known = folder.manifest["objects"].get(relative)
        if not known and relative.lower().endswith(".xml"):
            known = {"name": Path(relative).stem,
                     "kind": "block" if "/blocks/" in f"/{relative}" else "watch" if "/watch/" in f"/{relative}" else "tag"}
        if not known:
            word, object_name, _ = split(read(folder.inside(relative)))[0]
            known = {"name": object_name, "kind": "type" if word == "TYPE" else "block"}
        if (known["kind"], known["name"].lower()) not in kinds:
            continue
        text = current(plc, known, relative, work)  # as TIA formats it
        if read(folder.inside(relative)) == sent[relative]:
            if relative in folder.linked:
                folder.sent(relative)
            else:
                write(folder.inside(relative), text)
        else:  # edited while TIA compiled: that edit stays, as a change that is not pushed yet
            outcome.setdefault("edited", []).append(relative)
            say(f"{relative} was edited during the push: the edit is kept, and not in TIA yet")
        write(folder.base(relative), text)
        (folder.state / "theirs" / relative).unlink(missing_ok=True)  # an overwritten conflict is over
        folder.manifest["objects"][relative] = known
    folder.save()
    if any(p.lower().endswith(PUSHABLE) for p in [*wanted, *removed]):
        import tia_project
        numbers = {b["name"]: b["number"] for b in plc.blocks.list() if "number" in b}
        if numbers:
            tia_project.keep_numbers(folder.root, numbers, device)
