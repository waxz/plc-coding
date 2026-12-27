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
HARDWARE, COMMISSIONING = "hardware", "commissioning"


def safe_name(name):
    import re
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(". ") or "_"


def _write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=False) + "\n", encoding="utf-8", newline="\n")


def hardware_of(root, config=None):
    """The hardware file's content, or None for a folder from before it existed."""
    config = config or load(root)
    path = Path(root) / config.get("hardware", "")
    return json.loads(path.read_text(encoding="utf-8")) if config.get("hardware") and path.is_file() else None


def commissioning_of(root, config=None):
    config = config or load(root)
    path = Path(root) / config.get("commissioning", "")
    return json.loads(path.read_text(encoding="utf-8")) if config.get("commissioning") and path.is_file() else {}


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
    # the full settings, and the commissioning data, in files of their own (docs/project-as-code.md)
    full = {}
    for (item, name), value in mine.items():
        full.setdefault(item, {})[name] = value
    station = device["name"]
    config["hardware"] = f"{HARDWARE}/{safe_name(station)}.json"
    config["commissioning"] = f"{COMMISSIONING}/{safe_name(cpu['name'])}.json"
    hardware = {"station": station, "cpu": {"name": cpu["name"], "type": cpu["type_identifier"]},
                "modules": [{"name": m["name"], "type": m["type_identifier"], "slot": m["slot"]} for m in modules],
                "settings": dict(sorted(full.items()))}
    commissioning = {"plc": cpu["name"],
                     "interfaces": [{"port": a.get("port", ""), "address": a["address"], "mask": a["mask"]}
                                    for a in cpu["addresses"]]}
    _write_json(Path(root) / config["hardware"], hardware)
    _write_json(Path(root) / ".tia-sync" / "hardware-base.json", hardware)
    old = Path(root) / config["commissioning"]
    if old.is_file():  # what was set here for commissioning (target, PLCSIM instance) stays
        kept = json.loads(old.read_text(encoding="utf-8"))
        commissioning.update({k: v for k, v in kept.items() if k not in ("plc", "interfaces")})
    _write_json(old, commissioning)
    path = Path(root) / CONFIG
    _write_json(path, config)
    say(f"Wrote {path}, {config['hardware']} and {config['commissioning']}")
    return {"config": str(path), "settings": sum(map(len, changed.values())), "modules": len(modules),
            "hardware": config["hardware"], "commissioning": config["commissioning"]}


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
        hardware = hardware_of(root, config)
        commissioning = commissioning_of(root, config)
        plc = tia.add_device(wanted["type"], wanted["name"], wanted.get("station"))
        address = (commissioning.get("interfaces") or [{}])[0]
        plc.set_ip(address.get("address") or wanted["address"], mask=address.get("mask") or wanted.get("mask") or None)
        for module in (hardware or wanted).get("modules", []):
            say(f"Plugging {module['name']} into slot {module['slot']}…")
            plc.plug_module(module["type"], module["name"], module["slot"])
        warnings_set = []
        if hardware:  # every setting is in the file; set those a new CPU has otherwise
            fresh = {(i, n): v for i, values in _all_settings(tia, wanted["name"]).items() for n, v in values.items()}
            for item, values in hardware.get("settings", {}).items():
                for setting, value in values.items():
                    if (item, setting) in fresh and str(fresh[(item, setting)]) == str(value):
                        continue
                    say(f"Setting {setting} = {value}…")
                    try:
                        tia.run("device", "attribute", setting, str(value), "--device", wanted["name"])
                    except Exception as error:  # reported, not fatal: the round trip shows what did not take
                        warnings_set.append(f"{item}.{setting} = {value} not set: {str(error).splitlines()[0][:160]}")
        else:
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
        watch = sorted((sources / "watch").rglob("*.xml")) if (sources / "watch").is_dir() else []
        if watch:  # TIA's watch tables refer to tags and blocks: last
            say(f"Importing {len(watch)} watch table(s)…")
            plc.watch.import_files(*watch)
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
    found += [{"file": None, "line": None, "severity": "warning", "message": w} for w in warnings_set]
    warnings = sum(f["severity"] == "warning" for f in found)
    return {"project": str(project), "errors": errors, "warnings": warnings, "findings": found, "messages": messages}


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


def _hardware_path(root):
    config = load(root)
    if not config.get("hardware"):
        raise ValueError(f"{CONFIG} names no hardware file: import the project again (Import a TIA project)")
    return Path(root) / config["hardware"]


def pull_settings(project, root, device=None, say=lambda text: None):
    """Refreshes the settings in hardware/<station>.json from the project (the rest of the file stays)."""
    from tia import session
    root = Path(root)
    path = _hardware_path(root)
    hardware = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    say("Reading the PLC's settings…")
    with session(project) as tia:
        plc = _plc_name(tia, device)
        hardware["settings"] = dict(sorted(_all_settings(tia, plc).items()))
    _write_json(path, hardware)
    _write_json(root / ".tia-sync" / "hardware-base.json", hardware)
    return {"file": str(path), "plc": plc, "items": len(hardware["settings"]),
            "settings": sum(len(v) for v in hardware["settings"].values())}


def changed_settings(root):
    """[(item, name, old, new)] edited in the hardware file since the last pull or push."""
    root = Path(root)
    mine = json.loads(_hardware_path(root).read_text(encoding="utf-8"))
    base = json.loads((root / ".tia-sync" / "hardware-base.json").read_text(encoding="utf-8"))
    changes = []
    for item, values in mine.get("settings", {}).items():
        for name, value in values.items():
            old = base.get("settings", {}).get(item, {}).get(name)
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
    result = apply_settings(project, [(name, new) for _, name, _, new in changes],
                            device or mine.get("cpu", {}).get("name"), say)
    if result["saved"]:  # the edited file is now what the project holds
        _write_json(Path(root) / ".tia-sync" / "hardware-base.json", mine)
    result["changed"] = [f"{item}.{name}: {old} -> {new}" for item, name, old, new in changes]
    return result


def round_trip(project, work, say=lambda text: None):
    """pull -> build -> pull again -> differences: the proof that the folder is the source.
    Returns {"built": project path, "differences": [text], "a": folder, "b": folder}."""
    import project_sync
    from tia import session
    work = Path(work)
    first, second = work / "a", work / "b"
    for folder in (first, second):
        folder.mkdir(parents=True, exist_ok=True)

    def pull(source, folder):
        capture(source, folder, say)
        with session(source) as tia:
            return project_sync.pull(tia, folder, None, say)

    say("1/3 pulling the project…")
    pulled = pull(project, first)
    say("2/3 building a new project from the files…")
    built = build(first, work / "built", say)
    if built["errors"]:
        return {"built": built["project"], "differences": [f"the built project does not compile: {built['errors']} error(s)"],
                "a": str(first), "b": str(second)}
    say("3/3 pulling the built project…")
    pull(built["project"], second)
    differences = compare_folders(first, second)
    skipped = [s for s in pulled.get("skipped", [])]
    return {"built": built["project"], "differences": differences, "skipped": skipped,
            "a": str(first), "b": str(second)}


def compare_folders(first, second):
    """What differs between two pulled folders, ignoring what must differ (project name and paths)."""
    import project_sync
    first, second = Path(first), Path(second)
    differences = []
    files = {p.relative_to(first).as_posix() for p in first.rglob("*") if p.is_file() and ".tia-sync" not in p.parts}
    files |= {p.relative_to(second).as_posix() for p in second.rglob("*") if p.is_file() and ".tia-sync" not in p.parts}
    for relative in sorted(files):
        a, b = first / relative, second / relative
        if not a.is_file() or not b.is_file():
            differences.append(f"{relative}: only in {'the original' if a.is_file() else 'the rebuilt'} project")
            continue
        if relative == CONFIG:
            one, two = (json.loads(x.read_text(encoding="utf-8")) for x in (a, b))
            for drop in ("project",):
                one.pop(drop, None), two.pop(drop, None)
            if one != two:
                differences.append(f"{relative}: {_dict_difference(one, two)}")
        elif relative.endswith(".json"):
            one, two = (json.loads(x.read_text(encoding="utf-8")) for x in (a, b))
            if one != two:
                differences.append(f"{relative}: {_dict_difference(one, two)}")
        elif not project_sync.alike(a.read_text(encoding="utf-8", errors="replace"), b.read_text(encoding="utf-8", errors="replace")):
            differences.append(f"{relative}: the text differs")
    return differences


def _dict_difference(one, two, path=""):
    if isinstance(one, dict) and isinstance(two, dict):
        for key in sorted(set(one) | set(two)):
            if one.get(key) != two.get(key):
                return _dict_difference(one.get(key), two.get(key), f"{path}.{key}" if path else str(key))
        return "same"
    return f"{path or 'value'}: {json.dumps(one)[:80]} -> {json.dumps(two)[:80]}"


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
