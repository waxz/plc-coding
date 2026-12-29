"""One project, several PLCs: the project file, and which PLC a file belongs to.

    <root>/plc-project.json   {"version": 1, "sourceFolder": "tia-source", "libraries": ["library:tcpstd", "../shared/pumps"],
                               "plcs": [{"name", "folder", "libraries", "tia": its name in the TIA project, when that is another}]}
    <root>/<sourceFolder>/<folder>/...   one PLC's blocks, data types and tag tables

The file is optional: tia-source/<PLC>/ is read as one PLC without it. Keys this version does not know are
kept. A file outside every PLC folder is shared by all of them.

"sourceFolder" may be "." (the PLC folders lie in the root), and the folder of an only PLC may be "." too.
"libraries" are folders of source files that stay where they are and belong to the program of every PLC, or of
the one PLC they are listed at: paths from the root, or "library:<folder>" for plc-coding's own library
(workbench/library, or PLC_LIBRARY). As {"path": <that>, "blocks": [names]} only these blocks and data types belong to
it, with what they need from the same library; with no names the library is only known to the project.
"""
import json
import os
import re
from pathlib import Path

PROJECT, SOURCE = "plc-project.json", "tia-source"
OWN = "library:"
SOURCES = (".scl", ".udt", ".db", ".awl")
SKIP = ("node_modules", "backups", "__pycache__", "tia-project", "tests", "hardware", "commissioning")
PARTS = ("src", "source", "sources", "blocks", "types", "tags", "watch", "db", "udt", "program", "lib", "library")


def read(root):
    """The project file of a folder, or None. ValueError when it is there and wrong."""
    path = Path(root) / PROJECT
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError as error:
        raise ValueError(f"{path}: not JSON ({error})") from None
    listed = data.get("plcs") if isinstance(data, dict) else None
    if not isinstance(listed, list) or not all(isinstance(p, dict) and isinstance(p.get("name"), str) and p["name"]
                                               for p in listed):
        raise ValueError(f'{path}: "plcs" must be a list of objects with a "name"')
    if data.get("version", 1) != 1:
        raise ValueError(f"{path}: version {data['version']} is newer than this tool knows")
    data.setdefault("sourceFolder", SOURCE)
    for plc in listed:
        folder = plc.setdefault("folder", plc["name"])
        parts = Path(str(folder).replace("\\", "/")).parts
        if not parts and len(listed) > 1:
            raise ValueError(f'{path}: "." is the folder of an only PLC; with several, each needs its own')
        if ".." in parts or Path(folder).is_absolute():
            raise ValueError(f"{path}: the folder of {plc['name']} must lie inside the source folder")
    for where in (data, *listed):
        held = where.get("libraries", [])
        if not isinstance(held, list) or not all(_reference(r) for r in held):
            raise ValueError(f'{path}: "libraries" must be a list of folders, or of {{"path": folder, "blocks": [names]}}')
    if len({p["name"].lower() for p in listed}) != len(listed) \
            or len({str(p["folder"]).lower().strip("/") for p in listed}) != len(listed):
        raise ValueError(f"{path}: two PLCs share a name or a folder")
    return data


def _reference(entry):
    """The folder of an entry of "libraries", or None when the entry is wrong."""
    path = entry.get("path") if isinstance(entry, dict) else entry
    names = entry.get("blocks", []) if isinstance(entry, dict) else []
    good = isinstance(path, str) and path.strip() and isinstance(names, list) and all(isinstance(n, str) for n in names)
    return path if good else None


def detect(root):
    """A project file's content from the folders: every folder of tia-source is one PLC."""
    source = Path(root) / SOURCE
    names = sorted(p.name for p in source.iterdir() if p.is_dir() and not p.name.startswith(".")) if source.is_dir() else []
    return {"version": 1, "sourceFolder": SOURCE, "plcs": [{"name": n, "folder": n} for n in names]}


def write(root):
    """(content, written): the project file as it is, or a new one made from the folders."""
    found = read(root)
    if found is not None:
        return found, False
    found = detect(root)
    if not found["plcs"]:
        raise ValueError(f"no PLC folder in {Path(root) / SOURCE}: pull a TIA project first, or write {PROJECT}")
    _save(root, found)
    return found, True


def _holds_sources(folder):
    for _, folders, files in os.walk(folder):
        folders[:] = [f for f in folders if not f.startswith(".") and f not in SKIP]
        if any(f.lower().endswith((*SOURCES, ".xml")) for f in files):
            return True
    return False


def propose(root):
    """What the project file of a folder without one could say: {"sourceFolder", "plcs", "why"}."""
    root = Path(root)
    found = _named(root)
    if found["plcs"]:
        return {**found, "why": "as imported"}
    inner = [p for p in sorted(root.iterdir()) if p.is_dir() and not p.name.startswith(".") and p.name not in SKIP
             and _holds_sources(p)]
    direct = any(p.is_file() and p.suffix.lower() in SOURCES for p in root.iterdir())
    if inner and not direct and not any(p.name.lower() in PARTS for p in inner):
        return {"version": 1, "sourceFolder": ".", "plcs": [{"name": p.name, "folder": p.name} for p in inner],
                "why": "each subfolder is a PLC"}
    if inner or direct:
        return {"version": 1, "sourceFolder": ".", "plcs": [{"name": root.resolve().name, "folder": "."}],
                "why": "the folder is one PLC"}
    return {"version": 1, "sourceFolder": SOURCE, "plcs": [{"name": "PLC_1", "folder": "PLC_1"}], "why": "new"}


def _check_name(name):
    if not name or name != name.strip(" .") or any(c in '<>:"/\\|?*' or ord(c) < 32 for c in name):
        raise ValueError(f'"{name}" cannot be the name of a PLC and its folder')


def create(root, names=None):
    """Writes the project file of a folder that has none: as proposed, or with one new folder per name."""
    if read(root) is not None:
        raise ValueError(f"{PROJECT} is there already")
    data = propose(root)
    if names:
        new = data["why"] == "new"
        data = {"version": 1, "sourceFolder": SOURCE if new else data["sourceFolder"],
                "plcs": [{"name": n, "folder": n} for n in names]}
    data.pop("why", None)
    for plc in data["plcs"]:
        _check_name(plc["name"])
        (Path(root) / data["sourceFolder"] / plc["folder"]).mkdir(parents=True, exist_ok=True)
    return _write(root, data)


def _write(root, data):
    """Saves what was changed, unless it would not be read again."""
    path = Path(root) / PROJECT
    before = path.read_bytes() if path.is_file() else None
    _save(root, data)
    try:
        return read(root)
    except ValueError:
        path.unlink() if before is None else path.write_bytes(before)
        raise


def _editable(root):
    found = read(root)
    if found is None:
        raise ValueError(f"there is no {PROJECT} yet: set up the project file first")
    return found


def _entry(data, name):
    found = next((p for p in data["plcs"] if p["name"] == name), None)
    if found is None:
        raise ValueError(f"no PLC {name}; there are: {', '.join(p['name'] for p in data['plcs'])}")
    return found


def add_plc(root, name):
    _check_name(name)
    data = _editable(root)
    if any(not Path(p["folder"]).parts for p in data["plcs"]):
        raise ValueError(f"{data['plcs'][0]['name']} uses the whole folder: move its sources into a subfolder, and say "
                         f"which in {PROJECT}, before adding another PLC")
    data["plcs"].append({"name": name, "folder": name})
    found = _write(root, data)
    (Path(root) / data["sourceFolder"] / name).mkdir(parents=True, exist_ok=True)
    return found


def set_address(root, name, address):
    data = _editable(root)
    _entry(data, name).setdefault("bridge", {})["address"] = address
    return _write(root, data)


def set_port(root, name, port):
    """The OPC UA port of this PLC's simulation."""
    data = _editable(root)
    entry = _entry(data, name)
    if not 1024 <= port <= 65535:
        raise ValueError(f"port {port}: a number from 1024 to 65535")
    other = next((p["name"] for p in data["plcs"] if p["name"] != name and (p.get("softplc") or {}).get("port") == port), None)
    if other:
        raise ValueError(f"port {port} is the one of {other}")
    entry.setdefault("softplc", {})["port"] = port
    return _write(root, data)


def set_station(root, name, station):
    """Which PLC of the TIA project this one is, when it has another name there."""
    data = _editable(root)
    entry = _entry(data, name)
    if station and station != name:
        entry["tia"] = station
    else:
        entry.pop("tia", None)
    return _write(root, data)


def station_of(root, name):
    """The name of a PLC in the TIA project, as far as the project file says it."""
    listed = (read(root) or {"plcs": []})["plcs"]
    return next((p.get("tia") for p in listed if p["name"] == name), None) or name


def reference_to(root, folder):
    """How a library folder is written down: so that the project file works on another PC too, where it can."""
    folder, root = Path(folder).resolve(), Path(root).resolve()
    own = own_library()
    if own and own.resolve() in folder.parents:
        return OWN + folder.relative_to(own.resolve()).as_posix()
    try:
        common = Path(os.path.commonpath([folder, root]))
    except ValueError:  # another drive
        return folder.as_posix()
    return Path(os.path.relpath(folder, root)).as_posix() if len(common.parts) > 1 else folder.as_posix()


def add_library(root, folder, plc=None, known=False):
    """Lists a folder (or "library:<folder>") as a library of every PLC, or of one, with all its blocks.
    known: no PLC gets anything of it yet (set_library)."""
    data, root = _editable(root), Path(root)
    path = library_path(root, folder)
    if not path.is_dir():
        raise ValueError(f"{path} is not a folder")
    if not _holds_sources(path):
        raise ValueError(f"no source files in {path}")
    real = path.resolve()
    for p in data["plcs"]:
        own = (root / data["sourceFolder"] / p["folder"]).resolve()
        if real == own or own in real.parents or real in own.parents:
            raise ValueError(f"{path} and the folder of {p['name']} lie inside each other: its files are in the program already")
    where = _entry(data, plc) if plc else data
    for one in libraries(root, data):
        other = one["path"].resolve()
        if one["blocks"] == [] and real == other and not known:
            continue  # known so far, now used
        if (one["plc"] in (None, plc) or plc is None) and (real == other or real in other.parents or other in real.parents):
            raise ValueError(f"{one['reference']} is listed already" + (f" at {one['plc']}" if one["plc"] else ""))
    reference = reference_to(root, path)
    if not plc:
        _unlist(data, reference)
    where.setdefault("libraries", []).append({"path": reference, "blocks": []} if known else reference)
    return _write(root, data)


def _unlist(where, reference):
    """Takes a library off one list; whether it was there."""
    held = where.get("libraries", [])
    rest = [e for e in held if _reference(e) != reference]
    if rest:
        where["libraries"] = rest
    else:
        where.pop("libraries", None)
    return len(rest) < len(held)


def set_library(root, reference, picks):
    """Which blocks of a library each PLC gets. picks: {PLC: [names]}; no names: nothing of it. What these blocks need
    of the same library comes with them. A library that every PLC had whole is chosen per PLC from now on."""
    data, root = _editable(root), Path(root)
    path = library_path(root, reference)
    if not path.is_dir():
        raise ValueError(f"the library {reference} is not there ({path})")
    there = {name.lower(): name for file in _files_in(path) for name in _named_in(file)}
    for plc, names in picks.items():
        _entry(data, plc)
        wrong = [n for n in names if n.lower() not in there]
        if wrong:
            raise ValueError(f"{reference} has no {', '.join(wrong)}")
    top = next((e for e in data.get("libraries", []) if _reference(e) == reference), None)
    if top is not None and (isinstance(top, str) or top.get("blocks") != []):
        left = [p["name"] for p in data["plcs"] if p["name"] not in picks]
        if left:
            raise ValueError(f"every PLC has {reference}: say what {', '.join(left)} gets of it too")
        _unlist(data, reference)
        top = None
    for plc, names in picks.items():
        entry = _entry(data, plc)
        _unlist(entry, reference)
        if names:
            entry.setdefault("libraries", []).append({"path": reference, "blocks": sorted({there[n.lower()] for n in names}, key=str.lower)})
    if top is None and not reference.startswith(OWN) and not any(_reference(e) == reference for p in data["plcs"] for e in p.get("libraries", [])):
        data.setdefault("libraries", []).append({"path": reference, "blocks": []})  # not forgotten
    return _write(root, data)


def remove_library(root, reference, plc=None, everywhere=False):
    """Takes a library off the list: of one PLC, of all of them together, or everywhere. Its files are not touched."""
    data = _editable(root)
    places = [data, *data["plcs"]] if everywhere else [_entry(data, plc) if plc else data]
    if not any([_unlist(where, reference) for where in places]):
        raise ValueError(f"{reference} is not listed" + (f" at {plc}" if plc else ""))
    return _write(root, data)


_KINDS = {"ORGANIZATION_BLOCK": "OB", "FUNCTION_BLOCK": "FB", "FUNCTION": "FC", "DATA_BLOCK": "DB", "TYPE": "UDT"}
_DECLARES = re.compile(r'^[ \t\ufeff]*(ORGANIZATION_BLOCK|FUNCTION_BLOCK|FUNCTION|DATA_BLOCK|TYPE)[ \t]+(?:"([^"\n]+)"|([\w.]+))', re.I | re.M)
_ASIDE = re.compile(r"\(\*.*?\*\)|\(/\*.*?\*/\)|//[^\n]*|'(?:\$.|[^'\n$])*'", re.S)
_USES = re.compile(r'(?<![.#])"([^"\n]+)"|(?<![\w.#"])([A-Za-z_]\w*)')
_XML_USES = re.compile(r'"([^"<>&]+)"|&quot;([^&<>]+)&quot;|<InstanceOfName>([^<]+)<')
_read = {}  # library file -> (its time and size, {name it declares: kind}, names it may use in lower case, its first comment)


def _about(file):
    stat = file.stat()
    at, seen = (stat.st_mtime_ns, stat.st_size), _read.get(file)
    if seen and seen[0] == at:
        return seen
    text = file.read_text(encoding="utf-8-sig", errors="replace") if stat.st_size < 5_000_000 else ""
    if file.suffix.lower() == ".xml":
        kind = re.search(r"<SW\.Blocks\.(OB|FB|FC|\w*DB)[ >]", text)
        name = re.search(r"<Name>([^<]*)</Name>", text) if kind else None
        names, uses, says = {name[1]: "DB" if kind[1].endswith("DB") else kind[1]} if name else {file.stem: "tags"}, _XML_USES.findall(text), None
    else:
        says = re.search(r"//[ \t]*(\S[^\n]*)", text[:2000])
        text = _ASIDE.sub(" ", text)
        names, uses = {a or b: _KINDS[word.upper()] for word, a, b in _DECLARES.findall(text)} or {file.stem: ""}, _USES.findall(text)
    _read[file] = (at, names, {part.lower() for found in uses for part in found if part}, says[1].strip() if says else "")
    return _read[file]


def _named_in(file):
    """The blocks and data types of a library's file; for a tag table the file's name."""
    return _about(file)[1]


def _files_in(folder):
    found = []
    for base, folders, files in os.walk(folder):
        folders[:] = [f for f in folders if not f.startswith(".") and f not in ("node_modules", "backups", "__pycache__")]
        found += [Path(base) / f for f in files if f.lower().endswith((*SOURCES, ".xml"))]
    return sorted(found)


def files_of(library):
    """The files of a library (an entry of libraries_of) that belong to the program: all, or those of its blocks and
    of what they need, in turn."""
    files = _files_in(library["path"])
    if library["blocks"] is None:
        return files
    holder = {name.lower(): file for file in files for name in _named_in(file)}
    chosen, waiting = set(), [holder[n.lower()] for n in library["blocks"] if n.lower() in holder]
    while waiting:
        file = waiting.pop()
        if file not in chosen:
            chosen.add(file)
            waiting += [holder[name] for name in _about(file)[2] if name in holder]
    return [f for f in files if f in chosen]


def overview(root):
    """The project's libraries and what each PLC has of them, for the page where they are chosen:
    {"plcs": [names], "libraries": [{"reference", "name", "path", "there", "blocks": [{"name", "kind", "file", "says",
    "needs": [names of the same library]}], "picks": {PLC: [names], or None for all of it}}]}"""
    data = read(root) or {"plcs": []}
    found = {}
    for one in libraries(root, data):
        library = found.get(one["path"])
        if library is None:
            files = _files_in(one["path"])
            holder = {name.lower(): name for file in files for name in _named_in(file)}
            library = found[one["path"]] = {
                "reference": one["reference"], "name": one["name"], "path": str(one["path"]), "there": one["path"].is_dir(),
                "blocks": [{"name": name, "kind": kind, "file": str(file), "says": _about(file)[3],
                            "needs": sorted({holder[n] for n in _about(file)[2] if n in holder} - {name})}
                           for file in files for name, kind in _about(file)[1].items()],
                "picks": {p["name"]: [] for p in data["plcs"]}}
        for plc, before in library["picks"].items():
            if one["plc"] in (None, plc) and before is not None:
                library["picks"][plc] = None if one["blocks"] is None else [*before, *one["blocks"]]
    return {"plcs": [p["name"] for p in data["plcs"]], "libraries": list(found.values())}


def not_imported(folder):
    """({name in lower case: (name, library)} of what a PLC's libraries have and the PLC does not import,
    [(name, library)] it imports and no library has)."""
    found = project_of(folder)
    mine = libraries_of(folder)
    if found is None or mine is None:
        return {}, []
    have = {name.lower() for library in mine for file in files_of(library) for name in _named_in(file)}
    apart = {name.lower(): (name, library["name"]) for library in libraries(*found) for file in _files_in(library["path"]) for name in _named_in(file)}
    gone = [(n, library["name"]) for library in mine for n in library["blocks"] or []
            if n.lower() not in {name.lower() for file in _files_in(library["path"]) for name in _named_in(file)}]
    return {low: value for low, value in apart.items() if low not in have}, gone


def unused_files(folder):
    """The files of a project's libraries that none of its PLCs has, resolved; for a PLC's folder, that this one has not."""
    found = project_of(folder)
    if found is None:
        return set()
    root, data = found
    listed, mine = libraries(root, data), libraries_of(folder)
    used = {f.resolve() for one in ([mine] if mine is not None else [_merged(listed, p["name"]) for p in data["plcs"]]) for library in one for f in files_of(library)}
    return {f.resolve() for library in listed for f in _files_in(library["path"])} - used


def own_library():
    """plc-coding's library folder, or None (sclang on its own has none)."""
    here = Path(__file__).resolve().parents
    asked = os.environ.get("PLC_LIBRARY", "").strip()
    for folder in ([Path(asked)] if asked else []) + [here[2] / "library", here[min(3, len(here) - 1)] / "workbench" / "library"]:
        if folder.is_dir():
            return folder
    return None


def library_path(root, reference):
    reference = str(reference).replace("\\", "/") if os.name == "nt" or "/" not in str(reference) else str(reference)
    if reference.startswith(OWN):
        return (own_library() or Path(root) / "library") / reference[len(OWN):].strip("/")
    return Path(os.path.normpath(Path(root) / Path(reference).expanduser()))


def libraries(root, data=None):
    """[{"reference", "name", "path", "plc": None for every PLC, "blocks": None for all}]; the names are unique."""
    data = data or read(root) or {"plcs": []}
    found, names = [], set()
    for plc, listed in [(None, data.get("libraries", [])), *((p["name"], p.get("libraries", [])) for p in data["plcs"])]:
        for entry in listed:
            reference = _reference(entry)
            path = library_path(root, reference)
            seen = next((f["name"] for f in found if f["path"] == path), None)  # listed at two PLCs: one library
            name, number = seen or path.name, 1
            while not seen and name.lower() in names:
                number += 1
                name = f"{path.name}~{number}"
            names.add(name.lower())
            found.append({"reference": reference, "name": name, "path": path, "plc": plc,
                          "blocks": entry.get("blocks", []) if isinstance(entry, dict) else None})
    return found


def _merged(listed, plc):
    """What one PLC has of the libraries: one entry for each, without those that are only known."""
    found = {}
    for one in listed:
        if one["plc"] in (None, plc):
            before = found.get(one["path"])
            blocks = one["blocks"] if before is None else None if None in (one["blocks"], before["blocks"]) else [*before["blocks"], *one["blocks"]]
            found[one["path"]] = {**one, "blocks": blocks}
    return [f for f in found.values() if f["blocks"] != []]


def project_of(path):
    """(root, content) of the project a file or folder belongs to, or None."""
    for folder in (Path(path), *Path(path).parents):
        if (folder / PROJECT).is_file():
            try:
                return folder, read(folder)
            except ValueError:
                return None
    return None


def libraries_of(folder):
    """The libraries of the program in a folder: a PLC's own folder, or the root of a project with one PLC.
    None for any other folder, such as a copy of the sources kept inside the project."""
    folder = Path(folder).resolve()
    for root in (folder, *folder.parents):
        if not (root / PROJECT).is_file():
            continue
        data = read(root)
        plc = next((p for p in data["plcs"] if (root / data["sourceFolder"] / p["folder"]).resolve() == folder), None)
        if plc is None and root == folder and len(data["plcs"]) == 1:
            plc = data["plcs"][0]
        return _merged(libraries(root, data), plc["name"]) if plc else None
    return None


def name_of(folder):
    """The name of the PLC whose folder this is, or None."""
    folder = Path(folder).resolve()
    found = project_of(folder)
    return next((p["name"] for p in found[1]["plcs"] if (found[0] / found[1]["sourceFolder"] / p["folder"]).resolve() == folder),
                None) if found else None


def libraries_under(folder):
    """The library folders of the files in a folder, for looking names up: never fails."""
    try:
        mine = libraries_of(folder)
        found = project_of(folder)
        known = [f for f in libraries(*found) if f["blocks"] == []] if found and mine is not None else []
        return [f["path"] for f in [*(mine if mine is not None else libraries(*found) if found else []), *known]]
    except (OSError, ValueError):
        return []


def library_files_under(folder):
    """The same, as the files that the program in this folder has of them."""
    try:
        mine = libraries_of(folder)
        found = project_of(folder)
        return [p for f in (mine if mine is not None else libraries(*found) if found else []) for p in files_of(f)]
    except (OSError, ValueError):
        return []


def source_of(root):
    """The source folder of a project, relative with "/": plc-project.json's, else tia-project.json's."""
    try:
        data = read(root)
        if data is None:
            path = Path(root) / "tia-project.json"
            data = {"sourceFolder": json.loads(path.read_text(encoding="utf-8-sig")).get("sources")}
    except (OSError, ValueError, AttributeError):
        return SOURCE
    return str(data.get("sourceFolder") or SOURCE).replace("\\", "/").strip("/")


def _named(root):
    """A project file's content for a folder that has none: from tia-source's folders, else tia-project.json."""
    found = detect(root)
    if not found["plcs"]:
        try:
            config = json.loads((Path(root) / "tia-project.json").read_text(encoding="utf-8-sig"))
            names = [p["name"] for p in config.get("plcs") or [config["plc"]]]
        except (OSError, ValueError, KeyError, TypeError):
            names = []
        found["plcs"] = [{"name": n, "folder": n} for n in names]
        found["sourceFolder"] = source_of(root)
    return found


def _save(root, data):
    (Path(root) / PROJECT).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")


class Owners:
    """Which PLC folder holds a file. One per question: the project file is read again the next time."""

    def __init__(self):
        self._projects = {}  # folder -> [PLC folders] of its project file, or None
        self._real = {}  # folder -> where it leads: an editor may know one folder by two paths (a link)

    def real(self, folder):
        folder = Path(folder)
        if folder not in self._real:
            self._real[folder] = folder.resolve()
        return self._real[folder]

    def _folders(self, folder):
        if folder not in self._projects:
            try:
                data = read(folder)
            except (OSError, ValueError):
                data = None
            self._projects[folder] = data and [(folder / data["sourceFolder"] / p["folder"]).parts for p in data["plcs"]]
        return self._projects[folder]

    def of(self, path):
        """The parts of the PLC folder that holds the file, links followed, or None: it is shared."""
        parts = Path(path).parts
        for parent in Path(path).parents:
            folders = self._folders(parent)
            if folders is not None:
                lower = [p.lower() for p in parts]
                for found in folders:
                    if len(found) < len(parts) and lower[:len(found)] == [p.lower() for p in found]:
                        return self.real(Path(*parts[:len(found)])).parts
                break
        lower = [p.lower() for p in parts]
        if SOURCE in lower[:-2]:
            return self.real(Path(*parts[:lower.index(SOURCE) + 2])).parts
        return None


def _bounds(near, mine):
    """(the folders a PLC's program can come from: its project's and its libraries, or None when no project file says so;
    the libraries of the project that are listed at other PLCs only; {library of which it has some blocks: their files})."""
    found = project_of(near) if mine else None
    if not found:
        return None, [], {}
    try:
        # resolved: one is found from a path as it was given, the other from the folder it leads to
        listed = {f["path"].resolve() for f in libraries(*found)}
        used = libraries_of(Path(*mine)) or []
        its = {f["path"].resolve() for f in used}
        some = {f["path"].resolve(): {p.resolve() for p in files_of(f)} for f in used if f["blocks"] is not None}
    except (OSError, ValueError):
        return None, [], {}
    return [Path(found[0]).resolve(), *its], list(listed - its), some


def visible(paths, near):
    """Of these files, those that a file at "near" may use: its own PLC's and the shared ones."""
    owners = Owners()
    mine = owners.of(near)
    within, others, some = _bounds(near, mine)
    if within:  # not what else is open in the editor: another project, a folder of examples
        inside = lambda path, folders: any(f == at or f in at.parents for at in [owners.real(Path(path).parent)] for f in folders)  # noqa: E731
        paths = [p for p in paths if inside(p, within) and not inside(p, others)
                 and all(not inside(p, [f]) or owners.real(Path(p).parent) / Path(p).name in files for f, files in some.items())]
    held = [(path, owners.of(path)) for path in paths]
    if mine is None and len({o for _, o in held if o}) < 2:
        return [path for path, _ in held]  # one PLC: nothing to keep apart
    return [path for path, owner in held if owner is None or owner == mine]
