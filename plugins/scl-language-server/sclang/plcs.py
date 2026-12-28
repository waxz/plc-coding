"""One project, several PLCs: the project file, and which PLC a file belongs to.

    <root>/plc-project.json   {"version": 1, "sourceFolder": "tia-source", "plcs": [{"name", "folder"}]}
    <root>/<sourceFolder>/<folder>/...   one PLC's blocks, data types and tag tables

The file is optional: tia-source/<PLC>/ is read as one PLC without it. Keys this version does not know are
kept. A file outside every PLC folder is shared by all of them.
"""
import json
from pathlib import Path

PROJECT, SOURCE = "plc-project.json", "tia-source"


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
        if not parts or ".." in parts or Path(folder).is_absolute():
            raise ValueError(f"{path}: the folder of {plc['name']} must lie inside the source folder")
    if len({p["name"].lower() for p in listed}) != len(listed) \
            or len({str(p["folder"]).lower().strip("/") for p in listed}) != len(listed):
        raise ValueError(f"{path}: two PLCs share a name or a folder")
    return data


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


RUNNERS = ("softplc", "bridge")  # "runner" of the project file: what runs the program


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


def set_runner(root, runner):
    """Records the runner in the project file, which is made if the folder's PLCs are known. False if not."""
    if runner not in RUNNERS:
        raise ValueError(f"the runner is one of {', '.join(RUNNERS)}")
    data = read(root) or _named(root)
    if not data["plcs"]:
        return False
    data["runner"] = runner
    _save(root, data)
    return True


def _save(root, data):
    (Path(root) / PROJECT).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")


class Owners:
    """Which PLC folder holds a file. One per question: the project file is read again the next time."""

    def __init__(self):
        self._projects = {}  # folder -> [PLC folders] of its project file, or None

    def _folders(self, folder):
        if folder not in self._projects:
            try:
                data = read(folder)
            except (OSError, ValueError):
                data = None
            self._projects[folder] = data and [(folder / data["sourceFolder"] / p["folder"]).parts for p in data["plcs"]]
        return self._projects[folder]

    def of(self, path):
        """The parts of the PLC folder that holds the file, or None: it is shared."""
        parts = Path(path).parts
        for parent in Path(path).parents:
            folders = self._folders(parent)
            if folders is not None:
                lower = [p.lower() for p in parts]
                for found in folders:
                    if len(found) < len(parts) and lower[:len(found)] == [p.lower() for p in found]:
                        return parts[:len(found)]
                break
        lower = [p.lower() for p in parts]
        if SOURCE in lower[:-2]:
            return parts[:lower.index(SOURCE) + 2]
        return None


def visible(paths, near):
    """Of these files, those that a file at "near" may use: its own PLC's and the shared ones."""
    owners = Owners()
    mine = owners.of(near)
    held = [(path, owners.of(path)) for path in paths]
    if mine is None and len({o for _, o in held if o}) < 2:
        return [path for path, _ in held]  # one PLC: nothing to keep apart
    return [path for path, owner in held if owner is None or owner == mine]
