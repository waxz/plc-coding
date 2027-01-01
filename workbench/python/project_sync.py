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
import contextlib
import json
import re
import shutil
import tempfile
import xml.etree.ElementTree as ElementTree
from pathlib import Path

import s7_names
from sclang import order as upload_order
from sclang import plcs

PUSHABLE = (".udt", ".scl", ".db", ".awl")
LANGUAGES = {"SCL": ".scl", "DB": ".db", "STL": ".awl", "LAD": ".xml", "FBD": ".xml"}  # LAD/FBD as SimaticML
ORDER = {".udt": 0, ".xml": 1, ".scl": 2, ".awl": 2, ".db": 3}  # types, tags, code, then instance blocks
STATE = ".tia-sync"
OTHER = "compare-other"  # in STATE: what a project that the folder is not synced with holds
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


# the tag table every PLC has, as TIA names it in its languages
DEFAULT_TABLES = ("Default tag table", "默认变量表", "Standard-Variablentabelle", "Table de variables standard",
                  "Tabla de variables estándar", "Tabella delle variabili standard")


def is_default(relative):
    return Path(relative).suffix.lower() == ".xml" and Path(relative).stem in DEFAULT_TABLES and "/tags/" in f"/{relative}"


# a tag TIA makes by itself, in the default table, for an address that a source names without one (%MW50): "Tag__" and a
# time stamp. Nobody wrote it, and every import makes others
MADE = re.compile(r"Tag__\d{15,}")
QUOTED_MADE = re.compile(r'"(Tag__\d{15,})"')


def blank(text):
    """A tag table without a tag or constant that somebody made."""
    names = re.findall(r"<SW\.Tags\.PlcTag .*?<Name>(.*?)</Name>", text, re.S)
    return all(MADE.fullmatch(name) for name in names) and "<SW.Tags.PlcUserConstant " not in text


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
        # a record under the TIA project's name for the folder's only PLC: it is this one
        if len(self.folders) == 1 and self.manifest["device"] and self.manifest["device"] not in self.folders:
            self.manifest["device"] = next(iter(self.folders))
        self.linked = {}  # relative path -> the library's file
        for name, folder in self.folders.items():
            for library in plcs.libraries_of(self.root / self.source / folder) or []:
                if not library["path"].is_dir():
                    raise ValueError(f"the library {library['reference']} is not there ({library['path']}): see {plcs.PROJECT}")
                for file in sorted(library["path"].rglob("*") if library["blocks"] is None else plcs.files_of(library)):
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
        if self.unused(relative, text):
            return None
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

    def fresh(self):
        """Changed files of a PLC that was never pulled or pushed: there is nothing they could have changed from."""
        synced = {self.plc_of(r) for r in self.manifest["objects"]}
        return [r for r in self.changed() if self.plc_of(r) not in synced]

    def inside(self, relative):
        if relative in self.linked:
            return self.linked[relative]
        path = (self.root / relative).resolve()
        if self.root not in path.parents:
            raise ValueError(f"{relative} is outside the folder")
        return path

    def unused(self, relative, text):
        """A default tag table that was only made here, before the PLC was synced: TIA's own takes its place."""
        return is_default(relative) and text is not None and blank(text) and not self.base(relative).is_file()

    def sources(self, device):
        """{relative path: text} of every source file of a PLC, its libraries' too."""
        own = self.of(device)
        top = self.root / own if own else self.root
        found = {}
        for path in sorted(top.rglob("*")) if top.is_dir() else ():
            relative = path.relative_to(self.root).as_posix()
            if path.is_file() and pushable(relative) and self.plc_of(relative) == device and not any(
                    p.startswith(".") or p in APART for p in Path(relative).parts):
                found[relative] = read(path)
        found.update({r: read(p) for r, p in self.linked.items() if self.plc_of(r) == device})
        return {r: text for r, text in found.items() if text is not None}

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
        if take_theirs and foreign(relative, theirs):
            raise ValueError(language(relative))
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
                if pushable(relative) and not alike(read(path), read(self.base(relative))) and not self.unused(relative, read(path)):
                    found.append(relative)
        return found + [r for r in self.linked if not alike(self.local(r), read(self.base(r)))]

    def deleted(self):
        """Files that were pulled and are gone: a push deletes what they held."""
        gone = [r for r in self.manifest["objects"] if r.startswith(self.prefix) and pushable(r)
                and not self.inside(r).exists() and self.base(r).is_file()]
        def moved(relative):
            """Whether another file holds the block, just as TIA last had it: then it was not deleted."""
            was, held = self.base(relative), self.manifest["objects"][relative]
            device = self.plc_of(relative)
            own = self.root / self.of(device)
            for path in own.rglob("*") if own.is_dir() else ():
                other = path.relative_to(self.root).as_posix()
                if (path.is_file() and pushable(other) and not any(p.startswith(".") or p in APART for p in path.relative_to(own).parts)
                        and (held["kind"], held["name"].lower()) in declares(other, read(path))
                        and alike(read(path), read(was))):
                    return True
            return False

        return sorted(r for r in gone if not moved(r))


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


def addresses(tia):
    """{PLC of the TIA project: [its addresses]}."""
    found = {}
    for device in tia.devices():
        for item in device.get("items", []):
            found.setdefault(item.get("name"), []).extend(a["address"] for a in item.get("addresses", []) if a.get("address"))
    return found


def station(tia, root, device, say=lambda text: None):
    """The PLC of the TIA project that a PLC of the folder is: the one the project file names, the one of the same
    name, or the one with its address, which is then written into the project file."""
    model = plcs.read(root) or {"plcs": []}
    own = next((p for p in model["plcs"] if p["name"] == device), None)
    if own is None:
        return device
    names = [p["name"] for p in tia.project_info()["plcs"]]
    if own.get("newProjectOnly"):  # a probe: it must never be taken for a PLC of a project that holds a program
        if device in names:
            return device
        raise ValueError(f"{device} is only for a TIA project of its own (Make a TIA Project from the Sources): "
                         "nothing of another project is compared with it or changed")
    taken = {p.get("tia") for p in model["plcs"] if p is not own}
    if own.get("tia") in names:
        return own["tia"]
    if device in names and device not in taken:  # the same name, unless that one is another PLC of the folder
        return device
    address = (own.get("bridge") or {}).get("address")
    held = addresses(tia) if address else {}
    # the only one on both sides, unless its address says that it is another PLC: that one's program would be replaced
    if len(names) == 1 and len(model["plcs"]) == 1 and (not held.get(names[0]) or address in held[names[0]]):
        return names[0]
    there = [n for n in names if address and address in held.get(n, [])]
    if len(there) == 1 and not any(there[0] in (p.get("tia"), p["name"]) for p in model["plcs"]):
        plcs.set_station(root, device, there[0])
        say(f"{device} is {there[0]} in the TIA project: both have the address {address}")
        return there[0]
    raise ValueError(f"no PLC {device} in the project; it has: {', '.join(names)}")


def objects(plc, numbers=None):
    """(kind, name, folder, suffix or None) of everything a pull looks at. numbers: gets {block: number}"""
    for block in plc.blocks.list():
        if numbers is not None and block.get("number") is not None:
            numbers[block["name"]] = block["number"]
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


def addresses_back(plc):
    """f(text, work): a source with %MW50 where TIA wrote "Tag__<time stamp>", a tag it made itself for that address
    (MADE). The name exists in that one project only: no other project, and no simulation, could compile the source."""
    known = {}

    def table_of(work):
        import tagtable
        with tempfile.TemporaryDirectory(dir=work) as into:
            for file in plc.tags.export(Path(into)):
                known.update({t["name"]: t["address"] for t in tagtable.read(file)[1] if MADE.fullmatch(t["name"]) and t["address"]})

    def spelled(text, work):
        names = set(QUOTED_MADE.findall(text or ""))
        if names - known.keys():  # read when it is needed: an import since may have made others
            table_of(work)
        return QUOTED_MADE.sub(lambda m: known.get(m[1], m[0]), text) if names else text
    return spelled


def reason(error):
    """Why TIA did not export something, in one line: its first line only says which call failed."""
    lines = [line.strip() for line in str(error).splitlines() if line.strip()]
    lines = [line for line in lines if not re.fullmatch(r"\d+ exported, \d+ failed", line)] or lines
    if any("nconsistent" in line for line in lines):
        lines.append("Compile it in TIA Portal, save, and pull again.")
    return " ".join(lines)[:400]


def exporter(plc, say, first=lambda: None):
    """export_text() of this PLC that compiles once when TIA refuses a block that is not compiled. first: done
    before that; a compile changes the open project, and TIA makes no backup of a changed one."""
    from tia import TiaError
    compiled, spelled = [], addresses_back(plc)

    def text_of(object_name, suffix, work):
        return spelled(exported_text(object_name, suffix, work), work)

    def exported_text(object_name, suffix, work):
        try:
            return export_text(plc, object_name, suffix, work)
        except TiaError as error:
            if compiled or "nconsistent" not in str(error):
                raise
            compiled.append(True)  # once: a block with errors stays as it is
            say(f"{object_name} is not compiled, and TIA exports only what is. Compiling; nothing is saved…")
            first()
            try:
                plc.compile()
            except TiaError:  # a user who may only look
                raise error from None
            return export_text(plc, object_name, suffix, work)
    text_of.spelled = spelled
    return text_of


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


def foreign(relative, theirs):
    """Whether the block is LAD/FBD on one side and a text language on the other: neither fits into the other's file."""
    return relative.lower().endswith(".xml") != (theirs or "").lstrip("\ufeff \r\n").startswith("<")


def language(relative):
    return (f"another language in TIA than in {relative}: LAD/FBD on one side, text on the other. Decide which one stays, "
            "and delete the block on the other side")


def merge(folder, relative, theirs, report):
    """Brings one object's TIA text into the folder."""
    if foreign(relative, theirs) and folder.local(relative) is not None:
        write(folder.state / "theirs" / relative, theirs)
        report["conflicts"].append(relative)
        return
    local_path, base_path = folder.inside(relative), folder.base(relative)
    local, base = folder.local(relative), read(base_path)
    if base is None and local is not None and is_default(relative) and blank(theirs):
        base = theirs  # tags added here before the first sync: only this side has any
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


def exported(tia, folder, device, say, work=None, source=None):
    """(plc name, rows): every object of the PLC as {"file", "name", "kind", "text"} or {"name", "skipped"}.
    work: where TIA may write its exports (default: the temporary folder). source: the PLC's name in the TIA
    project, when it is another one there than in the folder."""
    from tia import TiaError
    where = work
    if not source and not device and len(folder.folders) == 1:
        device = next(iter(folder.folders))  # the folder's only PLC, whatever TIA calls it
    # a name that is none of the folder's PLCs would find none of its files, and make all of TIA's look deleted here
    if not source and folder.folders and device and device not in folder.folders:
        if len(folder.folders) > 1:
            raise ValueError(f"{device} is not a PLC of this folder; it has: {', '.join(folder.folders)}")
        device = next(iter(folder.folders))
    if not source and device in folder.folders:
        source = station(tia, folder.root, device, say)
    name = device if source else device_name(tia, device)
    plc = tia.plc(source or name)
    folder.station = source or name  # its name in the TIA project
    known = {(o["kind"], o["name"].lower()): relative for relative, o in folder.manifest["objects"].items()
             if relative.startswith(folder.of(name))}
    # a file of the person's own that no sync recorded: wherever it lies, it is that block, also when what was
    # recorded is not there any more (the file was moved)
    top = folder.root / folder.of(name)
    for path in sorted(top.rglob("*")) if top.is_dir() else ():
        relative = path.relative_to(folder.root).as_posix()
        if (not path.is_file() or not pushable(relative) or relative in folder.manifest["objects"] or relative in folder.linked
                or any(p.startswith(".") or p in APART for p in path.relative_to(top).parts)):
            continue
        declared = list(declares(relative, read(path) or ""))
        if len(declared) == 1:
            held = known.get(declared[0])
            if not held or not folder.inside(held).is_file():
                known[declared[0]] = relative
    for relative in folder.linked:  # a library's block, unless the PLC has a file of its own for it
        if relative.startswith(folder.of(name)):
            for kind, declared in declares(relative, read(folder.linked[relative])):
                mine = known.get((kind, declared))
                if not mine or not folder.inside(mine).is_file():
                    known[kind, declared] = relative
    used = set()
    text_of = exporter(plc, say)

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
            folder.numbers = {}
            listed = list(objects(plc, folder.numbers))
            together = export_batch(plc, listed, work, say)
            for number, (kind, object_name, group, suffix) in enumerate(listed, 1):
                if not suffix:
                    yield {"name": object_name, "skipped": "protected, or not SCL, STL, LAD, FBD or a data block"}
                    continue
                relative = place(kind, object_name, group, suffix)
                try:
                    text = text_of.spelled(together.get(object_name), work)
                    if text is None:
                        say(f"{number}/{len(listed)} {object_name}")
                        text = text_of(object_name, suffix, work)
                except TiaError as error:
                    yield {"name": object_name, "file": relative, "skipped": reason(error)}
                    continue
                yield {"file": relative, "name": object_name, "kind": kind, "text": text, "suffix": suffix}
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


def keep_default(root):
    """Every PLC has its default tag table, as in TIA: it cannot be deleted or renamed. One that is missing is put back
    as TIA last had it, or made empty. Returns the files written."""
    import tagtable
    folder, made = Folder(root), []
    for name in list(folder.folders) or folder.devices():
        own = folder.of(name)
        tags = folder.root / own / "tags"
        if not (folder.root / own).is_dir():
            continue
        tables = [p for p in sorted(tags.rglob("*.xml"))] if tags.is_dir() else []
        standard = next((p for p in tables if p.stem in DEFAULT_TABLES), None)
        named = {}
        for path in [standard] if standard else tables:
            found = re.search(r"<SW\.Tags\.PlcTagTable\b.*?<Name>(.*?)</Name>", read(path) or "", re.S)
            named[path] = found[1] if found else None
        if standard is None:  # renamed as a file: its name inside still says what it is
            other = next((p for p in tables if named[p] in DEFAULT_TABLES), None)
            if other:
                standard = other.with_name(f"{named[other]}.xml")
                other.rename(standard)
            else:
                was = next((r for r in folder.manifest["objects"] if r.startswith(own) and is_default(r) and folder.base(r).is_file()), None)
                relative = was or f"{own}tags/{DEFAULT_TABLES[0]}.xml"
                standard = folder.root / relative
                write(standard, read(folder.base(relative)) if was else tagtable.write(DEFAULT_TABLES[0], []))
        elif named[standard] and named[standard] != standard.stem:
            write(standard, read(standard).replace(f"<Name>{named[standard]}</Name>", f"<Name>{standard.stem}</Name>", 1))
        else:
            continue
        made.append(standard.relative_to(folder.root).as_posix())
    return made


def bare_table(row, folder):
    """TIA's default tag table without a tag: it cannot be deleted there, and says nothing to anyone who has no file of it."""
    return row.get("kind") == "tag" and blank(row["text"]) and folder.local(row["file"]) is None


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

    standard = next((r for r in seen if is_default(r)), None)
    for path in (folder.root / own / "tags").rglob("*.xml") if standard else ():  # ours, made before TIA's came in its language
        relative = path.relative_to(folder.root).as_posix()
        if relative != standard and folder.unused(relative, read(path)):
            path.unlink()

    # entries outside the TIA source are from version 0.3, which used plc/: nothing to report about them
    report["gone"] = sorted(r for r in set(folder.manifest["objects"]) - set(seen) if r.startswith(own))
    for relative in report["gone"]:  # no longer in TIA: the file stays, its history does not
        folder.base(relative).unlink(missing_ok=True)
    folder.manifest = {"device": name, "devices": devices, "objects": {**others, **seen}}
    folder.save()
    s7_names.keep_numbers(folder.state, name, folder.numbers)
    return report


def pull_all(tia, root, say):
    """pull() of every PLC of the project, as one report."""
    names = [p["name"] for p in tia.project_info()["plcs"]]
    if len(names) < 2:
        return pull(tia, root, None, say)
    report = {}
    mine = {p["tia"]: p["name"] for p in (plcs.read(root) or {"plcs": []})["plcs"] if p.get("tia")}
    for name in (mine.get(n, n) for n in names):
        say(f"{name}…")
        for key, found in pull(tia, root, name, say).items():
            report.setdefault(key, []).extend(f"{name}: {f}" if key == "skipped" else f for f in found)
    return report


def canonical(xml):
    """A SimaticML text without ids and order, or None when it is not XML. A comment that is empty in a language
    is as good as none: TIA adds one for every language of the project. So is a tag that TIA made by itself."""
    def empty(element):
        if element.tag == "SW.Tags.PlcTag":
            return bool(MADE.fullmatch(element.findtext("AttributeList/Name") or ""))
        if element.tag == "ObjectList":
            return all(empty(child) for child in element)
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


def standing(local, base, theirs):
    """How a file stands against what the other side holds, given what both had at the last sync."""
    if local is None and base is not None:
        return "deleted" if alike(base, theirs) else "both"
    return ("only-tia" if local is None else "same" if alike(local, theirs) else
            "tia" if alike(local, base) else "here" if alike(theirs, base) else "both")


def forget(root, name):
    """Drops the sync record of a folder that is no PLC of the project, so that removing it deletes nothing in TIA."""
    folder = Folder(root)
    if name in folder.folders:
        raise ValueError(f"{name} is a PLC of this project")
    own = folder.of(name)
    held = [r for r in folder.manifest["objects"] if r.startswith(own)]
    for relative in held:
        folder.manifest["objects"].pop(relative)
        for kept in (folder.base(relative), folder.state / "theirs" / relative):
            kept.unlink(missing_ok=True)
    folder.manifest.get("devices", {}).pop(safe(name), None)
    if folder.manifest["device"] == name:
        folder.manifest["device"] = next(iter(folder.devices() and {folder.plc_of(r) for r in folder.manifest["objects"]}), "")
    if held:
        folder.save()
    return {"forgotten": len(held)}


def last_comparison(folder, other):
    return json.loads(read(folder.state / f"{OTHER if other else 'compare'}.json") or "{}")


def _remove(folder, relative, other, last):
    """The other side has no such object, and that is what the person wants here too."""
    path = folder.inside(relative)
    if relative not in last.get("absent", []):
        raise ValueError(f"{relative} is on the other side too, or not in the last comparison: compare again")
    if relative in folder.linked:
        raise ValueError(f"{path} belongs to a library that other programs may use")
    if path.is_file():
        write(folder.state / "replaced" / relative, read(path))
        path.unlink()
    if not other:
        folder.base(relative).unlink(missing_ok=True)
        if folder.manifest["objects"].pop(relative, None):
            folder.save()
    return {"file": relative, "status": "removed"}


def _switch(folder, relative, theirs, other, last):
    """Ladder there and text here, or the other way round: their version is a file of its own, instead of this one."""
    suffix = last.get("suffixes", {}).get(relative)
    if not suffix:
        raise ValueError(language(relative))
    new = folder.of(folder.plc_of(relative)) + f"blocks/{Path(relative).stem}{suffix}"
    if folder.inside(new).exists():
        raise ValueError(f"{new} is there already")
    write(folder.inside(new), theirs)
    write(folder.state / "replaced" / relative, read(folder.inside(relative)))
    folder.inside(relative).unlink()
    if not other:
        write(folder.base(new), theirs)
        for old in (folder.base(relative), folder.state / "theirs" / relative):
            old.unlink(missing_ok=True)
        folder.manifest["objects"].pop(relative, None)
        folder.manifest["objects"][new] = last["objects"][relative]
        folder.manifest["device"] = folder.manifest["device"] or last["device"]
        folder.save()
    return {"file": relative, "status": "same", "now": new}


def settle_all(root, files, take, other=False, merged=None):
    """settle() of several: one that fails stops none of the others."""
    found = []
    for file in files:
        try:
            found.append(settle(root, file, take, other, merged))
        except (ValueError, OSError) as error:
            found.append({"file": file, "error": str(error)})
    return found


def settle(root, file, take, other=False, merged=None):
    """One object of the last comparison, decided: "tia" takes the other side's version into the file, "merged"
    the text of the file `merged`, "mine" keeps the file. Against the project's own TIA project its version is the
    new base, so the next push sends what the file has. Against another project (other) only the file changes.

    "delete": the other side has no such object, so the file goes. A block that is ladder on one side only is taken as
    a file of its own ("now" in the result).
    A file that is replaced is kept in .tia-sync/replaced/. TIA is not started. Returns {"file", "status"}.
    """
    folder = Folder(root)
    relative = file.replace("\\", "/")
    path = folder.inside(relative)
    kept = folder.state / (OTHER if other else "compare")
    theirs, last = read(kept / relative), last_comparison(folder, other)
    if take == "delete":
        return _remove(folder, relative, other, last)
    if theirs is None:
        raise ValueError(f"{relative} is not in the last comparison: compare again")
    if take != "mine":
        if relative in folder.linked:
            raise ValueError(f"{path} belongs to a library that other programs may use: change it there by hand")
        if foreign(relative, theirs) and path.is_file():
            if take == "tia":
                return _switch(folder, relative, theirs, other, last)
            raise ValueError(language(relative))
        text = theirs if take == "tia" else read(Path(merged))
        if text is None:
            raise ValueError(f"the merged text of {relative} is not there")
        if re.search(r"^(<{7}|>{7})", text, re.M):
            raise ValueError(f"{relative} still has a conflict that is not merged")
        there = read(path)
        if there is not None and there != text:
            write(folder.state / "replaced" / relative, there)
        write(path, text)
    if not other:
        write(folder.base(relative), theirs)
        (folder.state / "theirs" / relative).unlink(missing_ok=True)
        known = last.get("objects", {}).get(relative)
        if known and (relative not in folder.manifest["objects"] or not folder.manifest["device"]):
            folder.manifest["objects"][relative] = known
            folder.manifest["device"] = folder.manifest["device"] or last["device"]
            folder.save()
    return {"file": relative, "status": standing(folder.local(relative), read(folder.base(relative)), theirs)}


def merge_files(root, file, other=False):
    """The four files of a three-way merge: {"base", "theirs", "mine", "result"}. The result starts with conflict
    markers, which make the editor merge by itself what does not collide; the source is not touched."""
    folder = Folder(root)
    relative = file.replace("\\", "/")
    theirs = folder.state / (OTHER if other else "compare") / relative
    mine = folder.inside(relative)
    if not theirs.is_file() or not mine.is_file():
        raise ValueError(f"{relative} is not on both sides: nothing to merge")
    if relative in folder.linked:
        raise ValueError(f"{mine} belongs to a library that other programs may use: change it there by hand")
    if foreign(relative, read(theirs)):
        raise ValueError(language(relative))
    work = folder.state / "merge"
    base, result = work / "base" / relative, work / "result" / relative
    write(base, read(folder.base(relative)) or "")
    ends = lambda text: text if text.endswith("\n") else text + "\n"
    write(result, f"<<<<<<< yours\n{ends(read(mine))}=======\n{ends(read(theirs))}>>>>>>> theirs\n")
    return {"base": str(base), "theirs": str(theirs), "mine": str(mine), "result": str(result)}


def compare(tia, root, device, say, other=False):
    """The files against the project, like TIA's online/offline comparison. Changes nothing you edit.

    other: the TIA project is not the one the folder is synced with (an upload from the PLC, a colleague's copy).
    What it holds goes to .tia-sync/compare-other/, and nothing that a pull or push relies on is changed.

    Returns {"rows": [{"file", "name", "kind", "status"}]}; what TIA holds is put into
    .tia-sync/compare/<file> to look at. status: same, here (changed in the files), tia (changed in
    the project), both, only-here, only-tia, gone (no longer in TIA), skipped.
    """
    folder = Folder(root)
    if not device and len(folder.devices()) > 1:  # never one of them unasked
        raise ValueError(f"the folder has several PLCs ({', '.join(folder.devices())}): set tiaScl.device to say which one")
    wanted, source = device or folder.manifest["device"] or None, None
    if other:  # the station of an upload may have another name than here; with one PLC there is no doubt
        there = [p["name"] for p in tia.project_info()["plcs"]]
        linked = plcs.station_of(root, wanted) if wanted else None
        source = linked if linked in there else wanted if wanted in there else there[0] if len(there) == 1 else None
        wanted = wanted or source
        if not source:
            raise ValueError(f"no PLC {wanted} in that project; it has: {', '.join(there)}")
    name, rows = exported(tia, folder, wanted, say, source=source)
    own = folder.of(name)
    into = folder.state / (OTHER if other else "compare")
    shutil.rmtree(into, ignore_errors=True)
    found, seen, known, suffixes, synced = [], set(), {}, {}, {}
    for row in rows:
        relative = row.get("file")
        seen.add(relative)
        if "skipped" in row:
            found.append({"file": relative, "name": row["name"], "kind": "block", "status": "skipped", "why": row["skipped"]})
            continue
        if bare_table(row, folder):
            if not other and folder.manifest["objects"].pop(relative, None):  # deleted here, and as gone as it gets there
                folder.base(relative).unlink(missing_ok=True)
                folder.save()
            continue
        write(into / relative, row["text"])
        known[relative] = {"name": row["name"], "kind": row["kind"]}
        if row.get("suffix"):
            suffixes[relative] = row["suffix"]
        local, base = folder.local(relative), read(folder.base(relative))
        if base is None and is_default(relative) and blank(row["text"]) and not other:
            base = row["text"]  # tags added here before the first sync: only this side has any
            write(folder.base(relative), base)
        status = standing(local, base, row["text"])
        mixed = local is not None and foreign(relative, row["text"])
        found.append({"file": relative, "name": row["name"], "kind": row["kind"], "status": status,
                      **({"library": True} if relative in folder.linked else {}), **({"absent": True} if local is None else {}),
                      **({"mixed": True, "why": language(relative)} if mixed else {})})
        if other:
            continue
        # a conflict noted earlier may be over: keep the notes in step with what was just seen
        noted = folder.state / "theirs" / relative
        if status == "same":
            write(folder.base(relative), local)  # as the file has it, or it would count as changed
        if status in ("same", "here") and local is not None:
            synced[relative] = known[relative]
        if status == "both":
            write(noted, row["text"])
        else:
            noted.unlink(missing_ok=True)
    if not other:
        s7_names.keep_numbers(folder.state, name, folder.numbers)  # what S7 needs to read a data block
    if synced:  # which file holds what, as after a pull: else the next compare or pull would not know it
        _record(folder, name, synced)
    for relative in sorted(set(folder.changed()) | {r for r in folder.manifest["objects"] if r.startswith(folder.prefix)}):
        if relative.startswith(own) and relative not in seen and folder.inside(relative).is_file():
            status = "gone" if relative in folder.manifest["objects"] else "only-here"
            if status == "gone" and not other:  # TIA has nothing of it: it is a file to send again
                folder.base(relative).unlink(missing_ok=True)
            found.append({"file": relative, "name": Path(relative).stem, "kind": "block", "status": status,
                          **({"library": True} if relative in folder.linked else {})})
    write(folder.state / f"{OTHER if other else 'compare'}.json", json.dumps({
        "device": name, "objects": known, "suffixes": suffixes,
        "absent": [r["file"] for r in found if r["status"] in ("gone", "only-here")]}, indent=1))
    return {"rows": found, "station": folder.station}


def _record(folder, device, objects):
    """Notes {file: {"name", "kind"}} in the manifest. An entry of the same object whose file is gone is dropped."""
    held = folder.manifest["objects"]
    matched = {(o["kind"], o["name"].lower()): r for r, o in objects.items()}
    for old, o in list(held.items()):
        new = matched.get((o["kind"], o["name"].lower()))
        if new and new != old and folder.plc_of(old) == device and not folder.inside(old).exists():
            del held[old]
            folder.base(old).unlink(missing_ok=True)
    held.update(objects)
    folder.manifest["device"] = folder.manifest["device"] or device
    folder.save()


def _chosen(folder, files, device):
    """(PLC, files to send in the order TIA needs, deleted ones, {new file: the deleted one it replaces}) of a push."""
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
    return device, wanted, removed, replaced


def in_upload_order(folder, device, wanted):
    """(wanted, each file after what it needs; those in a circle). From the sources alone, before TIA is asked."""
    texts = folder.sources(device)
    listed, circles = upload_order.order({r: upload_order.read(r, texts.get(r) or read(folder.inside(r)) or "") for r in wanted})
    return listed, circles


UNKNOWN = re.compile(r'"([^"]+)" is not a block of the project$')  # it may still be in TIA: GRAPH and protected blocks have no file


def preflight(root, files, device=None):
    """What is wrong with a push before TIA is opened: errors of the offline check in what is sent and in what that
    uses, and names that only exist in changed files that are not sent. Returns [{file, line, severity, message}], with
    "unknown": the name, for a block that no file has and TIA may have."""
    from sclang.audit import audit
    folder = Folder(root)
    if not folder.manifest["device"]:
        raise ValueError("pull the project into this folder first")
    device, wanted, removed, replaced = _chosen(folder, files, device)
    texts = folder.sources(device)
    sources = {r: upload_order.read(r, text) for r, text in texts.items()}
    links, changed = upload_order.needs(sources), set(folder.changed()) - set(wanted)
    owner = {name: r for r, source in sources.items() for name in source.declares}
    findings, used, open_ = [], set(wanted), list(wanted)
    while open_:
        for other in set().union(*links.get(open_.pop(), ())) - used:
            used.add(other)
            open_.append(other)
    for relative in wanted:
        source = sources.get(relative)
        for name in sorted(source.firm | source.loose) if source else ():
            other = owner.get(name)
            if other in changed and name not in upload_order.read(other, read(folder.base(other)) or "").declares:
                line = next((n for n, text in enumerate(texts[relative].split("\n"), 1) if f'"{name}"' in text.lower()), 1)
                findings.append({"file": str(folder.inside(relative)), "line": line, "severity": "error",
                                 "message": f'needs "{name}", which TIA does not have yet: send {other} too'})
    at = {folder.inside(r).resolve() for r in used}
    for found in audit([str(folder.root)])["findings"]:
        if found["severity"] == "error" and Path(found["file"]).resolve() in at:
            unknown = UNKNOWN.search(found["message"])
            findings.append({**found, **({"unknown": unknown[1]} if unknown else {})})
    return findings


def push(tia, root, files, project, say, backup, overwrite=False, device=None, doubts=()):
    """overwrite: replace what TIA holds even if it changed there (the backup still has it).
    doubts: findings of preflight() about blocks no file has: refused when TIA does not have them either.
    device: only this PLC's files, when no files are named.

    Returns {"saved", "errors", "warnings", "findings", "conflicts"} for the changed files given.
    """
    from tia import TiaError
    from vscode_bridge import begin_lines, findings, for_import, refused
    folder = Folder(root)
    if not folder.manifest["device"]:
        raise ValueError("pull the project into this folder first")
    device, wanted, removed, replaced = _chosen(folder, files, device)
    wanted, circles = in_upload_order(folder, device, wanted)
    if len(wanted) > 1:
        say(f"Upload order: {', '.join(Path(r).name for r in wanted)}" + (f" (use each other: {', '.join(Path(r).name for r in circles)})" if circles else ""))
    plc = tia.plc(station(tia, root, device, say))
    outcome = {"saved": False, "errors": 0, "warnings": 0, "findings": [], "conflicts": []}
    existing = present(plc)
    lacking = [f for f in doubts if ("block", f["unknown"].lower()) not in existing]
    if lacking:
        return {**outcome, "refused": True, "errors": len(lacking), "findings": lacking, "messages": []}

    with tempfile.TemporaryDirectory() as work, contextlib.ExitStack() as held_open:
        guards = []

        def covered():
            if not guards:
                guards.append(held_open.enter_context(backup(project, say)))
            return guards[0]
        export = exporter(plc, say, covered)
        for relative in [*removed, *wanted]:
            known = folder.manifest["objects"].get(relative)
            if known:
                key = (known["kind"], known["name"].lower())
                theirs = current(plc, known, existing[key], work, export) if key in existing else None
                if not alike(theirs, read(folder.base(relative))):
                    if theirs is not None:
                        write(folder.state / "theirs" / relative, theirs)
                    outcome["conflicts"].append(relative)
            elif relative in replaced:
                pass  # what TIA holds was looked at with the deleted file
            elif relative.lower().endswith(".xml"):  # a new tag table, or a new LAD/FBD block
                kind = "block" if "/blocks/" in f"/{relative}" else "watch" if "/watch/" in f"/{relative}" else "tag"
                key = (kind, Path(relative).stem.lower())
                if key in existing and not (is_default(relative) and blank(
                        current(plc, {"kind": kind, "name": Path(relative).stem}, ".xml", work) or "")):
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

        _send(tia, plc, folder, wanted, removed, existing, work, say, outcome, covered(), device, set(replaced.values()))
    return outcome


TRANSFER = "transfer"  # .tia-sync/transfer: a folder of its own, so that the person's files play no part


def transfer_look(target, into, address, device, say):
    """The first half of an upload into an existing TIA project: its PLC as it is now. target: the session with that
    project; into: the scratch folder; device: the PLC there, or None for the one at the address."""
    names = [p["name"] for p in target.project_info()["plcs"]]
    if not device:
        held = addresses(target)
        there = [n for n in names if address in held.get(n, [])]
        if len(there) != 1:
            raise ValueError(f"{'several PLCs have' if there else 'no PLC has'} the address {address} in the project; it has: {', '.join(names) or 'none'}")
        device = there[0]
    elif device not in names:
        raise ValueError(f"no PLC {device} in the project; it has: {', '.join(names) or 'none'}")
    shutil.rmtree(into, ignore_errors=True)
    write(into / plcs.PROJECT, json.dumps({"version": 1, "sourceFolder": ".", "plcs": [{"name": device, "folder": safe(device)}]}))
    pull(target, into, device, say)
    return device


def transfer_plan(uploaded, into, device, say):
    """The second half: that against what the upload has. Returns what would change in the project: {"replace", "add",
    "delete": [names], "left": [names with why], "rows": the comparison}. transfer_take() then takes all or some of it.
    Nothing is written to a TIA project."""
    names = [p["name"] for p in uploaded.project_info()["plcs"]]
    if device not in names and len(names) != 1:
        raise ValueError(f"the upload has these PLCs: {', '.join(names) or 'none'}")
    rows = compare(uploaded, into, device, say, other=True)["rows"]
    kinds = {r: o["kind"] for r, o in Folder(into).manifest["objects"].items()}
    plan, takes = {"replace": [], "add": [], "delete": [], "left": [], "rows": []}, {}
    for row in rows:
        status, file = row["status"], row["file"]
        if status == "skipped":
            plan["left"].append(f"{row['name']}: {row['why']}")
        elif status in ("only-here", "gone"):
            if kinds.get(file) == "watch":  # a PLC does not hold the project's watch tables
                continue
            takes[file] = "delete"
            plan["delete"].append(row["name"])
        elif status != "same":
            takes[file] = "tia"
            plan["add" if row.get("absent") else "replace"].append(row["name"])
        plan["rows"].append(row)
    write(Path(into) / STATE / "takes.json", json.dumps(takes))
    return plan


def transfer_take(into, only=None):
    """Puts the upload's version of the objects of the last plan into the scratch folder, for a push. only: these files
    of it. An earlier choice that was not written is taken back first. Returns the files."""
    folder = Folder(into)
    takes = json.loads(read(folder.state / "takes.json") or "{}")
    files = list(takes) if only is None else list(only)
    if not files or set(files) - set(takes):
        raise ValueError(f"not in the last comparison with the upload: {', '.join(sorted(set(files) - set(takes))) or 'nothing was chosen'}. Upload again")
    for relative in [*folder.changed(), *folder.deleted()]:
        base = read(folder.base(relative)) if relative in folder.manifest["objects"] else None
        if base is None:
            folder.inside(relative).unlink(missing_ok=True)
        else:
            write(folder.inside(relative), base)
    for relative in files:
        settle(into, relative, takes[relative], other=True)
    return files


def transfer_done(into, files):
    """What was written is not offered again."""
    kept = Path(into) / STATE / "takes.json"
    write(kept, json.dumps({f: take for f, take in json.loads(read(kept)).items() if f not in files}))


def present(plc):
    """{(kind, name): suffix} of what the PLC holds."""
    found = {(kind, n.lower()): suffix for kind, n, _, suffix in objects(plc)}
    found.update({("tag", t["name"].lower()): ".xml" for t in plc.tags.list()})
    try:
        found.update({("watch", t["name"].lower()): ".xml" for t in plc.watch.list()})
    except Exception:  # a tia.exe from before watch tables
        pass
    return found


def current(plc, known, suffix, work, export=None):
    """The object as TIA holds it now. suffix: that of its language in TIA, which need not be the file's: TIA gives no
    source of a LAD block. None (TIA gives it out in no form): None."""
    if suffix is None:
        return None
    if known["kind"] not in ("tag", "watch"):
        if export:
            return export(known["name"], suffix, work)
        return addresses_back(plc)(export_text(plc, known["name"], suffix, work), work)
    with tempfile.TemporaryDirectory(dir=work) as into:
        files = (plc.watch if known["kind"] == "watch" else plc.tags).export(Path(into), name=known["name"])
        return stable(read(Path(files[0]))) if files else None


def _generate(plc, files, say, again=False):
    """Brings each file into the project. Returns [(file, copy, error)] of what TIA refused."""
    from tia import TiaError
    refusals = []
    for relative, copy in files:
        say(f"Generating from {relative}{', once more' if again else ''}…")
        try:
            if not relative.lower().endswith(".xml"):
                plc.import_sources(copy)
            elif "/blocks/" in f"/{relative}":
                plc.blocks.import_files(copy)
            elif "/watch/" in f"/{relative}":
                plc.watch.import_files(copy)
            else:
                plc.tags.import_files(copy)
        except TiaError as error:
            refusals.append((relative, copy, error))
    return refusals


def _stamp(plc, folder, device, wanted, sent, existing, work, say, outcome):
    """Puts the checksum of what TIA holds now into the block that says it in the PLC (source_version.py), if the program
    has one. It is done when the rest compiled: TIA formats a source in its own way, and gives out only a compiled one."""
    import source_version
    from vscode_bridge import findings, for_import
    relative, held = source_version.find(folder.sources(device))
    if not relative or relative not in wanted and ("block", source_version.OB.lower()) not in existing:
        return True
    kinds, now = present(plc), {}
    for one in wanted:
        known = folder.manifest["objects"].get(one)
        name = known["name"].lower() if known else next((n for _, n in declares(one, sent[one])), "")
        kind = known["kind"] if known else next((k for k, _ in declares(one, sent[one])), "")
        if one not in folder.linked and (kind, name) in kinds and one != relative:
            now[one] = current(plc, {"kind": kind, "name": known["name"] if known else _named(one, sent[one])}, kinds[kind, name], work)
        else:
            now[one] = sent[one]
    value = source_version.pushed(folder, device, now)
    if held == value and (relative in wanted or relative not in folder.changed()):
        return True
    say(f"Source version {value}…")
    file = Path(work) / "version" / Path(relative).name
    write(file, source_version.written(read(folder.inside(relative)), value))
    (file.parent / "copy").mkdir()
    refusals = _generate(plc, [(relative, for_import(file, file.parent / "copy"))], say)
    result = {"errors": 1, "warnings": 0, "messages": []} if refusals else plc.compile()
    if result["errors"]:
        outcome.update(errors=result["errors"], findings=findings(result["messages"], {}) or [{"file": str(folder.inside(relative)), "line": 1, "severity": "error",
                       "message": f"the source version was not taken: {refusals[0][2] if refusals else 'it does not compile'}"}])
        return False
    sent[relative] = read(folder.inside(relative))  # the file gets what TIA has
    if relative not in wanted:
        wanted.append(relative)
    return True


def _named(relative, text):
    """The name of a file's object as it is written."""
    return Path(relative).stem if relative.lower().endswith(".xml") else split(text)[0][1]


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
            try:
                getattr(plc, {"block": "blocks", "type": "types", "tag": "tags", "watch": "watch"}[known["kind"]]).delete(known["name"])
            except TiaError:
                if known["kind"] != "tag":
                    raise
                import tagtable  # TIA never lets the default tag table go: it stays, without tags
                empty = Path(work) / f"{safe(known['name'])}.xml"
                write(empty, tagtable.write(known["name"], []))
                plc.tags.import_files(empty)
                say(f"{known['name']} is TIA's default tag table and cannot be deleted: emptied")
    waiting, before = list(zip(wanted, copies)), None
    while waiting:
        # the order is worked out before (sclang/order.py); this is for what it cannot know, such as blocks in a circle:
        # what TIA refuses is tried again as long as that gets any further
        refusals = _generate(plc, waiting, say, again=before is not None)
        if len(refusals) == before:
            outcome.update(errors=len(refusals), findings=[refused(str(error), folder.inside(relative)) for relative, _, error in refusals])
            return
        waiting, before = [(relative, copy) for relative, copy, _ in refusals], len(refusals)
    say("Compiling…")
    result = plc.compile()
    outcome.update(errors=result["errors"], warnings=result["warnings"], messages=result["messages"],
                   findings=findings(result["messages"], begin_lines([folder.inside(r) for r in wanted])))
    if result["errors"]:
        return
    if not _stamp(plc, folder, device, wanted, sent, existing, work, say, outcome):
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
        text = current(plc, known, kinds[known["kind"], known["name"].lower()], work)  # as TIA formats it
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
        s7_names.keep_numbers(folder.state, device, numbers)
        if numbers:
            tia_project.keep_numbers(folder.root, numbers, device)
