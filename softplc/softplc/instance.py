"""softplc instances: one soft CPU per PLC of a project, each with its own program and OPC UA port.

As with a PLC, what runs is not the files being edited:

    deploy     compiles the PLC's folder and keeps a snapshot of it     <root>/.softplc/<PLC>/deployed/
    load       gives the instance that snapshot (TIA's "download")      <root>/.softplc/<PLC>/loaded/
    serve      runs the loaded snapshot:  python -m softplc serve <root>/.softplc/<PLC>/loaded --control

Extensions (Python modules) are still imported from the PLC's own folder.
"""
import hashlib
import json
import shutil
from pathlib import Path

from . import _frontend  # noqa: F401 - makes sclang importable
from . import program
from . import compile as compiler
from .values import Unsupported

STORE, SNAPSHOT, SETTINGS = ".softplc", "files", "softplc.json"


def plcs(root, port=4841):
    """[{name, folder, port}] of a project: plc-project.json, the folders of tia-source, else the folder itself."""
    from sclang import plcs as model
    root = Path(root).resolve()
    found = model.read(root) or model.detect(root)
    listed = []
    for number, plc in enumerate(found["plcs"]):
        folder = root / found["sourceFolder"] / plc["folder"]
        listed.append({"name": plc["name"], "folder": folder, "port": (plc.get("softplc") or {}).get("port") or port + number})
    if not listed:
        name, config = root.name, root / "tia-project.json"
        if config.is_file():
            name = json.loads(config.read_text(encoding="utf-8-sig")).get("plc", {}).get("name") or name
        listed = [{"name": name, "folder": root, "port": port}]
    return listed


def find(root, name=None, port=4841):
    listed = plcs(root, port)
    if name is None and len(listed) == 1:
        return listed[0]
    found = next((p for p in listed if p["name"] == name), None)
    if not found:
        raise Unsupported(f"say which PLC: {', '.join(p['name'] for p in listed)}")
    return found


def store(root, name):
    return Path(root).resolve() / STORE / "".join(c if c.isalnum() or c in "-_ ." else "_" for c in name).strip(". ")


def _contents(folder):
    """(what a snapshot holds: {relative path: file}, its settings, a hash of both)."""
    folder = Path(folder).resolve()
    files, numbers = program.sources_of(folder)
    if not files:
        raise Unsupported(f"no sources in {folder}")
    # its own files keep their place; those from elsewhere lie under @library/, and "origins" says where they are from
    elsewhere = {}
    for library in plcs_model().libraries_of(folder) or []:
        elsewhere[library["path"].resolve()] = library["name"]
    for number, other in enumerate(program.folders_of(folder)[1:]):
        elsewhere.setdefault(other.resolve(), f"{number}-{other.name}")
    held = {}
    for file in files:
        real = file.resolve()
        base = next((b for b in elsewhere if b in real.parents), None)
        held[f"@library/{elsewhere[base]}/{real.relative_to(base).as_posix()}" if base else _inside(real, folder)] = file
    settings = program.settings_of(folder)
    settings["origins"] = {f"@library/{name}": str(path) for path, name in elsewhere.items()}
    settings.pop("sources", None)  # their files are in the snapshot
    if numbers:
        settings["numbers"] = numbers
    settings["home"] = str(folder)
    # not where a library lies: the extension's own is in another folder after each update, with the same files
    digest = hashlib.sha256(json.dumps({k: v for k, v in settings.items() if k != "origins"}, sort_keys=True).encode())
    for relative in sorted(held):
        digest.update(relative.encode() + b"\0" + held[relative].read_bytes() + b"\0")
    return held, settings, digest.hexdigest()[:16]


def plcs_model():
    from sclang import plcs as model
    return model


def _inside(file, folder):
    try:
        return file.relative_to(folder).as_posix()
    except ValueError:  # through a link: a name of its own
        return f"@library/{hashlib.sha256(str(file.parent).encode()).hexdigest()[:8]}/{file.name}"


def _hash_of(snapshot):
    try:
        return json.loads((snapshot / SETTINGS).read_text(encoding="utf-8"))["hash"]
    except (OSError, ValueError, KeyError):
        return None


def _replace(source_maker, into):
    """Builds a folder beside "into" and puts it in its place, so a snapshot is never half written."""
    new = into.with_name(into.name + ".new")
    shutil.rmtree(new, ignore_errors=True)
    source_maker(new)
    shutil.rmtree(into, ignore_errors=True)
    new.rename(into)


def deploy(root, name=None):
    """Compiles the PLC's folder and keeps the snapshot. Nothing running changes."""
    plc = find(root, name)
    errors = compiler.errors_of(compiler.check(plc["folder"]))
    if errors:
        raise Unsupported(f"not compiled, {len(errors)} error(s): {compiler.line(errors[0], plc['folder'])}")
    held, settings, digest = _contents(plc["folder"])
    home = store(root, plc["name"])
    home.mkdir(parents=True, exist_ok=True)
    (home.parent / ".gitignore").write_text("*\n", encoding="utf-8")

    def make(into):
        for relative, file in held.items():
            target = into / SNAPSHOT / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, target)
        (into / SETTINGS).write_text(json.dumps({**settings, "hash": digest}, indent=1), encoding="utf-8")

    _replace(make, home / "deployed")
    return {"name": plc["name"], "files": len(held), "hash": digest}


def load(root, name=None):
    """Gives the instance the deployed snapshot. A running one has to be restarted to run it."""
    plc = find(root, name)
    home = store(root, plc["name"])
    if not _hash_of(home / "deployed"):
        raise Unsupported(f"nothing is deployed to {plc['name']}: deploy first")
    _replace(lambda into: shutil.copytree(home / "deployed", into), home / "loaded")
    return {"name": plc["name"], "hash": _hash_of(home / "loaded"), "path": str(home / "loaded")}


def _origins(snapshot):
    try:
        return json.loads((snapshot / SETTINGS).read_text(encoding="utf-8")).get("origins", {})
    except (OSError, ValueError):
        return {}


def status(root, port=4841):
    """Every instance: what is deployed and loaded, and whether the files have moved on since."""
    found = []
    for plc in plcs(root, port):
        home = store(root, plc["name"])
        deployed, loaded = _hash_of(home / "deployed"), _hash_of(home / "loaded")
        try:
            current = _contents(plc["folder"])[2]
        except (Unsupported, OSError, ValueError):
            current = None
        found.append({"name": plc["name"], "folder": str(plc["folder"]), "port": plc["port"], "origins": _origins(home / "loaded"),
                      "path": str(home / "loaded"), "deployed": bool(deployed), "loaded": bool(loaded),
                      "pending": bool(deployed) and deployed != loaded,
                      "changed": bool(loaded or deployed) and current != (deployed or loaded)})
    return {"plcs": found}
