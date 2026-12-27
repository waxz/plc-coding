"""A TIA project described by one file, and made from it.

    <root>/tia-project.json    the PLC: type, address, modules, settings; where the sources are
    <root>/tia-source/<PLC>/   blocks, data types and tag tables

    python -I tia_project.py capture <project.ap21> <root>   write tia-project.json from a project
    python -I tia_project.py build <root> <into>             create a project from the two
"""
import json
import sys
import tempfile
import time
from pathlib import Path

CONFIG = "tia-project.json"


def _cpu(device):
    """(the CPU, the modules) among the items of a station."""
    items = [i for i in device["items"] if "6ES7 590-" not in i["type_identifier"]]  # the rail comes with the CPU
    cpu = next((i for i in items if i["addresses"]), None)
    if not cpu:
        raise ValueError(f"{device['name']} has no CPU with a network address")
    return cpu, [i for i in items if i is not cpu]


def _settings(tia, plc):
    return {(s["item"], s["name"]): s["value"] for s in tia.run("device", "attribute", "--device", plc)
            if s["writable"]}


def project_name(project):
    """The name of a project from its path; a path on the bridge's PC is a Windows path wherever this runs."""
    from pathlib import PureWindowsPath
    from tia import bridge_url
    return PureWindowsPath(project).stem if bridge_url() or "\\" in str(project) else Path(project).stem


def _fresh_settings(tia, work, cpu, device, modules):
    tia.create_project(work, "Fresh")
    plc = tia.add_device(cpu["type_identifier"], cpu["name"], device["name"])
    for module in modules:
        plc.plug_module(module["type_identifier"], module["name"], module["slot"])
    new = _settings(tia, cpu["name"])
    tia.run("project", "close", check=False)
    return new


def capture(project, root, say=lambda text: None):
    """Writes tia-project.json from a project. Settings are those that differ from a new CPU."""
    from tia import Tia, session
    say("Reading the hardware of the project…")
    with session(project) as tia:
        plcs = [p["name"] for p in tia.project_info()["plcs"]]
        if len(plcs) != 1:
            raise ValueError("only a project with one PLC can be described; this one has: " + ", ".join(plcs))
        device = next(d for d in tia.devices() if any(i["name"] == plcs[0] for i in d["items"]))
        cpu, modules = _cpu(device)
        mine = _settings(tia, plcs[0])
        simulation = bool(tia.run("project", "simulation")["enabled"])
        numbers = {b["name"]: b["number"] for b in tia.plc(plcs[0]).blocks.list()}
    say("Comparing with a new CPU of the same type, to keep only what was changed…")
    from tia import bridge_url
    if bridge_url():  # TIA Portal is on the bridge's PC: the scratch project goes in its work folder
        import uuid
        work = f"plc-coding/fresh-{uuid.uuid4().hex[:8]}"
        with session(None) as tia:
            try:
                new = _fresh_settings(tia, work, cpu, device, modules)
            finally:
                tia.run("file", "delete", work, check=False)
    else:
        with tempfile.TemporaryDirectory() as work, Tia() as tia:
            new = _fresh_settings(tia, work, cpu, device, modules)
    changed = {}
    for (item, name), value in mine.items():
        if (item, name) in new and new[(item, name)] != value:
            changed.setdefault(item, {})[name] = value
    address = cpu["addresses"][0]
    config = {
        "project": project_name(project),
        "sources": "tia-source",
        "simulation": simulation,
        "plc": {"name": cpu["name"], "station": device["name"], "type": cpu["type_identifier"],
                "address": address["address"], "mask": address["mask"],
                "modules": [{"name": m["name"], "type": m["type_identifier"], "slot": m["slot"]} for m in modules],
                "settings": changed},
        "blocks": dict(sorted(numbers.items())),  # their numbers: a source does not say them
    }
    path = Path(root) / CONFIG
    path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8", newline="\n")
    say(f"Wrote {path}")
    return {"config": str(path), "settings": sum(map(len, changed.values())), "modules": len(modules)}


def load(root):
    path = Path(root) / CONFIG
    if not path.is_file():
        raise ValueError(f"no {CONFIG} in {root}: save it from a project first")
    config = json.loads(path.read_text(encoding="utf-8-sig"))
    missing = [k for k in ("project", "sources", "plc") if k not in config]
    missing += [f"plc.{k}" for k in ("name", "type", "address") if k not in config.get("plc", {})]
    if missing:
        raise ValueError(f"{CONFIG} lacks: {', '.join(missing)}")
    return config


def generate(plc, files, say, for_import, work):
    """Blocks and types from their sources. One may need another, so failures are tried again."""
    from tia import TiaError
    waiting = list(files)
    while waiting:
        failed = []
        for number, file in enumerate(waiting):
            say(f"Generating from {file.name}…")
            (Path(work) / str(number)).mkdir(exist_ok=True)
            try:
                plc.import_sources(for_import(file, Path(work) / str(number)))
            except TiaError as error:
                failed.append((file, str(error).strip()))
        if len(failed) == len(waiting):
            raise ValueError("TIA refuses:\n" + "\n".join(f"{f.name}: {why[:300]}" for f, why in failed))
        waiting = [f for f, _ in failed]


def number(plc, wanted, say):
    """Gives blocks the numbers they are listed with. Those that move are parked first, so that
    none is in another's way."""
    moving = [(b["name"], wanted[b["name"]]) for b in plc.blocks.list()
              if b["name"] in wanted and b["number"] != wanted[b["name"]] and b.get("type") != "OB"]
    if moving:
        say(f"Numbering {len(moving)} block(s)…")
        for place, (name, _) in enumerate(moving):
            plc.blocks.renumber(name, 30000 + place)
        for name, value in moving:
            plc.blocks.renumber(name, value)


def keep_numbers(root, numbers):
    """Records the numbers of the blocks the project has now, if the folder has a configuration."""
    path = Path(root) / CONFIG
    if not path.is_file():
        return
    config = json.loads(path.read_text(encoding="utf-8-sig"))
    if config.get("blocks") != dict(sorted(numbers.items())):
        config["blocks"] = dict(sorted(numbers.items()))
        path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8", newline="\n")


def build(root, into, say=lambda text: None):
    """A new project made from tia-project.json and the sources; nothing of an old project is used."""
    from tia import session
    from vscode_bridge import findings, for_import
    from tia import bridge_url
    config, root = load(root), Path(root).resolve()
    wanted = config["plc"]
    name = config["project"]
    if bridge_url():  # TIA Portal is on the bridge's PC: the project is made in its work folder there
        into = "builds"
        name += time.strftime("_%Y%m%d_%H%M%S")
    else:
        into = Path(into).resolve()
        if (into / name).exists():
            name += time.strftime("_%Y%m%d_%H%M%S")
    sources = root / config["sources"] / wanted["name"]
    if not sources.is_dir():
        raise ValueError(f"no sources in {sources}")
    if not bridge_url():
        into.mkdir(parents=True, exist_ok=True)
    say("Starting TIA Portal…")
    with session(None) as tia, tempfile.TemporaryDirectory() as work:
        say(f"Creating project {name}…")
        project = tia.create_project(into, name)
        tia.set_simulation(config.get("simulation", False))
        plc = tia.add_device(wanted["type"], wanted["name"], wanted.get("station"))
        plc.set_ip(wanted["address"], mask=wanted.get("mask") or None)
        for module in wanted.get("modules", []):
            say(f"Plugging {module['name']} into slot {module['slot']}…")
            plc.plug_module(module["type"], module["name"], module["slot"])
        for settings in wanted.get("settings", {}).values():
            for setting, value in settings.items():
                say(f"Setting {setting} = {value}…")
                tia.run("device", "attribute", setting, str(value), "--device", wanted["name"])
        tables = sorted((sources / "tags").rglob("*.xml"))
        if tables:
            say(f"Importing {len(tables)} tag table(s)…")
            plc.tags.import_files(*tables)
        for suffixes in ((".udt",), (".scl", ".awl"), (".db",)):
            generate(plc, sorted(f for f in sources.rglob("*") if f.suffix.lower() in suffixes), say, for_import, work)
        ladder = sorted((sources / "blocks").rglob("*.xml")) if (sources / "blocks").is_dir() else []
        if ladder:  # LAD/FBD blocks, as SimaticML, after the code they call
            say(f"Importing {len(ladder)} LAD/FBD block(s)…")
            plc.blocks.import_files(*ladder)
        number(plc, config.get("blocks", {}), say)
        messages, found, errors, warnings = [], [], 0, 0
        for hardware in (True, False):
            say(f"Compiling the {'hardware' if hardware else 'software'}…")
            result = plc.compile(hardware=hardware)
            errors += result["errors"]
            warnings += result["warnings"]
            messages += result["messages"]
            # the station's compile says again what the software's says
            found += [f for f in findings(result["messages"], {})
                      if "Compiling finished (" not in f["message"] and f not in found]
        tia.save_project()
    warnings = sum(f["severity"] == "warning" for f in found)
    return {"project": str(project), "errors": errors, "warnings": warnings, "findings": found, "messages": messages}


SETTINGS = "tia-settings.json"
QUICK = {  # what the extension's buttons set: name -> value; OPC UA needs a runtime licence choice too
    "putget": {"ProtectionEnablePutGetCommunication": "true"},
    "opcua": {"OpcUaServer": "true", "OpcUaPurchasedLicense": "1"},
}


def _plc_name(tia, device):
    names = [p["name"] for p in tia.project_info()["plcs"]]
    if device:
        return device
    if len(names) != 1:
        raise ValueError(f"the project has these PLCs: {', '.join(names) or 'none'}; choose one (tiaScl.device)")
    return names[0]


def _all_settings(tia, plc):
    """{item: {name: value}} of the PLC station's writable settings."""
    found = {}
    for setting in tia.run("device", "attribute", "--device", plc):
        if setting["writable"]:
            found.setdefault(setting["item"], {})[setting["name"]] = setting["value"]
    return found


def pull_settings(project, root, device=None, say=lambda text: None):
    """Writes <root>/tia-settings.json: every writable setting of the PLC's station, to edit and push."""
    from tia import session
    root = Path(root)
    say("Reading the PLC's settings…")
    with session(project) as tia:
        plc = _plc_name(tia, device)
        settings = _all_settings(tia, plc)
    data = {"project": str(project), "plc": plc, "settings": settings}
    text = json.dumps(data, indent=2, sort_keys=True) + "\n"
    (root / SETTINGS).write_text(text, encoding="utf-8", newline="\n")
    base = root / ".tia-sync" / "settings-base.json"
    base.parent.mkdir(parents=True, exist_ok=True)
    base.write_text(text, encoding="utf-8", newline="\n")
    return {"file": str(root / SETTINGS), "plc": plc, "items": len(settings),
            "settings": sum(len(v) for v in settings.values())}


def changed_settings(root):
    """[(item, name, old, new)] edited in tia-settings.json since the last pull or push."""
    root = Path(root)
    mine = json.loads((root / SETTINGS).read_text(encoding="utf-8"))
    base = json.loads((root / ".tia-sync" / "settings-base.json").read_text(encoding="utf-8"))
    changes = []
    for item, values in mine["settings"].items():
        for name, value in values.items():
            old = base["settings"].get(item, {}).get(name)
            if old is None:
                raise ValueError(f"{item}.{name} is not a setting TIA listed: only existing settings can be changed")
            if str(value) != str(old):
                changes.append((item, name, old, str(value)))
    return mine, changes


def apply_settings(project, changes, device=None, say=lambda text: None):
    """Sets the values in the project, compiles the hardware, and saves only without errors (after a backup).
    changes: [(name, value)]. Nothing is downloaded: the PLC uses them after a hardware download."""
    from tia import TiaError, session
    from vscode_bridge import findings
    import backups
    with session(project) as tia:
        plc = _plc_name(tia, device)
        # the backup first: TIA archives a saved project only, and it must hold what was there before
        backup = (lambda p, s: backups.on_the_pc(tia, p, s)) if hasattr(tia, "download") else backups.before
        with backup(project, say) as guard:
            done = []
            for name, value in changes:
                say(f"Setting {name} = {value}…")
                try:
                    done += tia.run("device", "attribute", name, str(value), "--device", plc)
                except TiaError as error:
                    tia.run("project", "close", check=False)  # drops what was set before
                    raise ValueError(f"{name} = {value} was refused: {str(error).splitlines()[0]}; nothing was saved") from None
            say("Compiling the hardware…")
            result = tia.plc(plc).compile(hardware=True)
            found = [f for f in findings(result["messages"], {}) if "Compiling finished (" not in f["message"]]
            if result["errors"]:
                tia.run("project", "close", check=False)  # drops the changes: the saved project stays as it was
                return {"saved": False, "errors": result["errors"], "warnings": result["warnings"], "findings": found,
                        "set": done}
            guard.saving = True
            tia.save_project()
            guard.saved = True
    return {"saved": True, "errors": 0, "warnings": result["warnings"], "findings": found, "set": done}


def push_settings(project, root, device=None, say=lambda text: None):
    mine, changes = changed_settings(root)
    if not changes:
        return {"saved": False, "errors": 0, "warnings": 0, "findings": [], "set": [], "unchanged": True}
    names = [name for _, name, _, _ in changes]
    duplicate = sorted({n for n in names if names.count(n) > 1})
    if duplicate:
        raise ValueError(f"{', '.join(duplicate)}: the same setting changed on several modules; tia-cli sets it by name, "
                         "so change it on one module at a time")
    result = apply_settings(project, [(name, new) for _, name, _, new in changes], device or mine.get("plc"), say)
    if result["saved"]:  # the edited file is now what the project holds
        base = Path(root) / ".tia-sync" / "settings-base.json"
        base.write_text((Path(root) / SETTINGS).read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
    result["changed"] = [f"{item}.{name}: {old} -> {new}" for item, name, old, new in changes]
    return result


def main(argv):
    if len(argv) == 3 and argv[0] in ("capture", "build"):
        result = (capture if argv[0] == "capture" else build)(argv[1], argv[2], print)
        print(json.dumps({k: v for k, v in result.items() if k != "messages"}, indent=1))
        return 1 if result.get("errors") else 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.exit(main(sys.argv[1:]))
