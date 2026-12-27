"""What every PLC vendor's adapter offers plc-coding, and the folder a project is pulled into.

The workflow is the same for every vendor:

    pull     project (hardware and software) -> a folder of files, with a manifest
    verify   the folder, offline, with the vendor's checker            (no PLC software needed)
    push     what changed in the folder -> the project, after a backup
    compile  in the vendor's tool -> its messages, as log entries

Folder layout (vendor-neutral names; the files inside are the vendor's own export formats):

    plc-project.json                 manifest: vendor, where the project is, PLCs, file hashes
    hardware/devices.json            stations, modules, slots, addresses
    hardware/<plc>.settings.json     settings of the PLC's station
    hardware/changes.json            hardware changes to push (written by a person or an AI, see push)
    software/<plc>/types|tags|blocks the vendor's export of each object
    software/<plc>/src               text sources: what people and the offline checker read and edit
    logs/<time>-<step>.json          what each step reported

An adapter never downloads to a PLC. That stays with a person, in the vendor's tool.
"""
import hashlib
import json
import time
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from pathlib import Path

MANIFEST = "plc-project.json"
FORMAT = 1


@dataclass
class Entry:
    """One message of any step, in one shape for every vendor."""
    step: str  # pull, verify, push, compile
    severity: str  # error, warning, info
    text: str
    file: str = ""  # in the folder, when known
    line: int = 0
    object: str = ""  # block, tag table, device, ... when known

    def __str__(self):
        where = f"{self.file}:{self.line}: " if self.file and self.line else f"{self.file}: " if self.file else ""
        return f"{where}{self.severity}: {self.text}"


@dataclass
class Report:
    step: str
    entries: list = field(default_factory=list)
    done: list = field(default_factory=list)  # what was pulled, pushed, ...

    @property
    def errors(self):
        return sum(e.severity == "error" for e in self.entries)

    def add(self, severity, text, **where):
        self.entries.append(Entry(self.step, severity, text, **where))

    def save(self, folder):
        logs = Path(folder) / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime('%Y%m%d-%H%M%S')
        path = logs / f"{stamp}-{self.step}.json"
        n = 1
        while path.exists():  # two steps in one second keep both logs
            n += 1
            path = logs / f"{stamp}-{self.step}-{n}.json"
        path.write_text(json.dumps({"step": self.step, "errors": self.errors, "done": self.done,
                                    "entries": [asdict(e) for e in self.entries]}, indent=1), encoding="utf-8")
        return path


class Adapter(ABC):
    """One vendor's engineering tool, reached locally or through a bridge."""

    vendor = ""

    @abstractmethod
    def pull(self, folder, project):
        """Writes the project into the folder; returns a Report."""

    @abstractmethod
    def push(self, folder, *, dry_run=False, backup=True, force=False):
        """Brings what changed in the folder since the pull into the project, compiles, and saves only
        without errors; refused when verify finds errors unless force. Returns a Report."""

    @abstractmethod
    def compile(self, folder):
        """Compiles in the vendor's tool; returns a Report of its messages."""

    @classmethod
    @abstractmethod
    def verify(cls, folder):
        """Checks the folder offline; returns a Report. Needs nothing but this machine."""

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exception):
        self.close()


# ---- the manifest ----

def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def hashes(folder, under=("hardware", "software")):
    folder = Path(folder)
    found = {}
    for top in under:
        for path in sorted((folder / top).rglob("*")):
            if path.is_file():
                found[path.relative_to(folder).as_posix()] = digest(path)
    return found


def read_manifest(folder):
    path = Path(folder) / MANIFEST
    if not path.is_file():
        raise FileNotFoundError(f"{path} not found: pull the project first")
    return json.loads(path.read_text(encoding="utf-8"))


def write_manifest(folder, manifest):
    manifest = dict(manifest, format=FORMAT, files=hashes(folder))
    (Path(folder) / MANIFEST).write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return manifest


def changed(folder):
    """{"changed": [...], "new": [...], "removed": [...]} relative paths since the last pull or push."""
    before = read_manifest(folder).get("files", {})
    now = hashes(folder)
    return {"changed": sorted(p for p in now if p in before and now[p] != before[p]),
            "new": sorted(p for p in now if p not in before),
            "removed": sorted(p for p in before if p not in now)}
