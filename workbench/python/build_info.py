"""Which build of these tools this is: {"version": "0.67.5", "code": "1a2b3c4d"}.

The version counts up with every build of the extension (vscode/package.py). The code is a fingerprint of the files that
the bridge's two ends share, whatever the line ends: with the same code a bridge does what the editor expects, though it
was started from another build. A program that runs says what it was started with: ask once, at the start.
"""
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SHARED = ("bridge", "tia", "netdiag")
RELEASE = "release.json"  # beside this file in a release of the bridge (scripts/build-bridge.py)


def version():
    def read(path, *keys):
        try:
            said = json.loads(path.read_text(encoding="utf-8"))
            return next((str(said[k]) for k in keys if said.get(k)), "")
        except (OSError, ValueError, AttributeError):
            return ""
    own = read(HERE / RELEASE, "version") or read(HERE.parents[2] / "installed.json", "version")  # a release; inside the extension
    if own:
        return own
    repository = HERE.parents[1] / "vscode"
    base, built = read(repository / "package.json", "version"), read(repository / "build.json", "version")
    return built if built.split(".")[:2] == base.split(".")[:2] and base else base


def code(folder=HERE):
    found = hashlib.sha256()
    for file in sorted(f for name in SHARED for f in (folder / name).glob("*.py") if not f.name.startswith(("test_", "fake_"))):
        found.update(file.relative_to(folder).as_posix().encode() + b"\0" + file.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return found.hexdigest()[:8]


def about():
    return {"version": version(), "code": code()}
