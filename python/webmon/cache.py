"""Keeps each project's last export, and the projects and PLCs used lately.

Exporting with TIA Portal takes half a minute or more; reading the export takes a moment. An export
is used again only while the files TIA saves a project into are unchanged.
"""
import hashlib
import json
import shutil
import threading
import time
from pathlib import Path

RECENT = 8
FORMAT = 3  # goes up when an export holds more than before: older ones are made again


def signature(project):
    """Size and time of the project file and its data store. Opening a project leaves them alone;
    saving changes them."""
    project = Path(project)
    files = [project] + [project.parent / "System" / name for name in ("PEData.plf", "PEData.idx")]
    return [[f.name, f.stat().st_size, f.stat().st_mtime_ns] for f in files if f.is_file()]


class ProjectCache:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.lock = threading.Lock()

    def _entry(self, project, device):
        key = f"{Path(project).resolve()}|{device or ''}".lower()
        return self.folder / hashlib.sha1(key.encode()).hexdigest()[:16]

    def lookup(self, project, device=None):
        """(export folder, when it was made), or None if there is none or the project was saved since."""
        entry = self._entry(project, device)
        try:
            meta = json.loads((entry / "meta.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        same = meta.get("format") == FORMAT and meta["signature"] == signature(project)
        return (entry, meta["exported"]) if same else None

    def store(self, project, device, export, before):
        """before: the signature from before the export, so a save during it is not missed."""
        entry = self._entry(project, device)
        shutil.rmtree(entry, ignore_errors=True)
        shutil.copytree(export, entry)
        (entry / "meta.json").write_text(json.dumps({"exported": time.time(), "signature": before, "format": FORMAT}), encoding="utf-8")

    def recent(self):
        try:
            found = json.loads((self.folder / "recent.json").read_text(encoding="utf-8"))
            return {"projects": list(found["projects"]), "plcs": list(found["plcs"])}
        except (OSError, ValueError, KeyError, TypeError):
            return {"projects": [], "plcs": []}

    def remember(self, kind, value):
        """kind: "projects" or "plcs"; the newest comes first."""
        with self.lock:
            found = self.recent()
            found[kind] = [value] + [v for v in found[kind] if v != value][:RECENT - 1]
            self.folder.mkdir(parents=True, exist_ok=True)
            (self.folder / "recent.json").write_text(json.dumps(found, indent=1), encoding="utf-8")
