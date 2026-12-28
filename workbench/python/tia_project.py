"""A TIA project described by one file, and made from it.

    <root>/tia-project.json    the PLC: type, address, modules, settings; where the sources are. A project
                               with several PLCs lists them under "plcs" instead, one entry each, and
                               plc-project.json (sclang/plcs.py) is written beside it
    <root>/tia-source/<PLC>/   blocks, data types and tag tables

    python -I tia_project.py capture <project.ap21> <root>   write tia-project.json from a project
    python -I tia_project.py build <root> <into>             create a project from the two
"""
import json
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

CONFIG = "tia-project.json"
HARDWARE, COMMISSIONING = "hardware", "commissioning"


def safe_name(name):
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


def _cpu(device, name=None):
    """(the CPU, the modules) among the items of a station. The CPU is the item of that name."""
    items = [i for i in device["items"] if "6ES7 590-" not in (i["type_identifier"] or "")  # the rail comes with the CPU
             and not str(i["type_identifier"]).startswith("System:Rack")]  # and so does the rack
    cpu = next((i for i in items if i["name"] == name and i["addresses"]), None) \
        or next((i for i in items if i["addresses"]), None)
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


def _plug(plc, modules, say):
    """Plugs what TIA takes; returns the failures. Some listed items (a bus adapter, say) come by themselves."""
    from tia import TiaError
    failed = []
    for module in modules:
        type_identifier = module.get("type_identifier") or module.get("type")
        if not type_identifier or type_identifier.startswith("System:Rack"):
            continue
        say(f"Plugging {module['name']} into slot {module['slot']}…")
        try:
            plc.plug_module(type_identifier, module["name"], module["slot"])
        except TiaError as error:
            failed.append(f"{module['name']} not plugged into slot {module['slot']}: {str(error).splitlines()[0][:160]}")
    return failed


def _addresses(tia, plc, modules, interfaces, warnings_set):
    """The addresses besides the CPU's first: of its other interfaces, and of communication modules."""
    from tia import TiaError
    wanted = [(plc, number, a) for number, a in enumerate(interfaces, 1) if number > 1]
    wanted += [(m["name"], number, a) for m in modules for number, a in enumerate(m.get("addresses", []), 1)]
    for name, number, a in wanted:
        try:
            tia.run("device", "address", name, a["address"], str(number), *(["--mask", a["mask"]] if a.get("mask") else []),
                    "--device", plc)
        except TiaError as error:
            why = "the tia.exe in use is too old: update it" if "|address|" not in str(error) and "device add|plug" in str(error) \
                else str(error).splitlines()[0][:160]
            warnings_set.append(f"{plc}: address {a['address']} of {name} not set: {why}")


def _fresh_settings(tia, work, cpu, device, modules, say):
    tia.create_project(work, "Fresh")
    try:
        plc = tia.add_device(cpu["type_identifier"], cpu["name"], device["name"])
        for failure in _plug(plc, modules, lambda text: None):
            say(f"{cpu['name']}: {failure}")
        return _settings(tia, cpu["name"])
    finally:
        tia.run("project", "close", check=False)


def _scratch_settings(cpu, device, modules, say=lambda text: None):
    """The settings of a new CPU of this type, from a scratch project."""
    from tia import Tia, TiaError, bridge_url, session
    if bridge_url():  # TIA Portal is on the bridge's PC: the scratch project goes in its work folder
        import uuid
        work = f"plc-coding/fresh-{uuid.uuid4().hex[:8]}"
        with session(None) as tia:
            try:
                return _fresh_settings(tia, work, cpu, device, modules, say)
            finally:
                try:  # a leftover folder must not hide what went wrong, or fail what went well
                    tia.run("file", "delete", work, check=False)
                except TiaError as error:
                    say(f"{work} stays on the TIA PC: {str(error).splitlines()[0]}")
    with tempfile.TemporaryDirectory() as work, Tia() as tia:
        return _fresh_settings(tia, work, cpu, device, modules, say)


def _describe(root, device, cpu, modules, mine, new, numbers, say):
    """One PLC's entry of tia-project.json; writes its hardware and commissioning files."""
    changed = {}
    for (item, name), value in mine.items():
        if (item, name) in new and new[(item, name)] != value:
            changed.setdefault(item, {})[name] = value
    address = cpu["addresses"][0]
    station = device["name"]
    listed = [{"name": m["name"], "type": m["type_identifier"], "slot": m["slot"],
               **({"addresses": [{"address": a["address"], "mask": a["mask"]} for a in m["addresses"]]} if m.get("addresses") else {})}
              for m in modules]
    entry = {"name": cpu["name"], "station": station, "type": cpu["type_identifier"],
             "address": address["address"], "mask": address["mask"], "modules": listed, "settings": changed,
             "blocks": dict(sorted(numbers.items())),  # their numbers: a source does not say them
             # the full settings, and the commissioning data, in files of their own (docs/project-as-code.md)
             "hardware": f"{HARDWARE}/{safe_name(station)}.json",
             "commissioning": f"{COMMISSIONING}/{safe_name(cpu['name'])}.json"}
    full = {}
    for (item, name), value in mine.items():
        full.setdefault(item, {})[name] = value
    hardware = {"station": station, "cpu": {"name": cpu["name"], "type": cpu["type_identifier"]},
                "modules": listed, "settings": dict(sorted(full.items()))}
    commissioning = {"plc": cpu["name"],
                     "interfaces": [{"port": a.get("port", ""), "address": a["address"], "mask": a["mask"]}
                                    for a in cpu["addresses"]]}
    _write_json(Path(root) / entry["hardware"], hardware)
    old = Path(root) / entry["commissioning"]
    if old.is_file():  # what was set here for commissioning (target, PLCSIM instance) stays
        kept = json.loads(old.read_text(encoding="utf-8"))
        commissioning.update({k: v for k, v in kept.items() if k not in ("plc", "interfaces")})
    _write_json(old, commissioning)
    say(f"{cpu['name']}: {entry['hardware']}, {entry['commissioning']}")
    return entry, hardware


def _write_model(root, described):
    """plc-project.json for several PLCs: what is there stays, new PLCs and unknown addresses are added."""
    from project_sync import safe
    from sclang import plcs
    model = plcs.read(root) or {"version": 1, "sourceFolder": plcs.SOURCE, "plcs": []}
    known = {p["name"].lower(): p for p in model["plcs"]}
    for entry in described:
        plc = known.get(entry["name"].lower())
        if not plc:
            plc = {"name": entry["name"], "folder": safe(entry["name"])}
            model["plcs"].append(plc)
        plc.setdefault("bridge", {}).setdefault("address", entry["address"])
    _write_json(Path(root) / plcs.PROJECT, model)


def _network(tia, say):
    """How the PLCs' interfaces are connected, for the build; [] with a tia.exe that cannot tell."""
    from tia import TiaError
    try:
        found = tia.run("network", "list")
    except TiaError as error:
        say(f"The connections between the PLCs are not read: {str(error).splitlines()[0][:160]}")
        return []
    return [i for i in found or [] if i.get("subnet") or i.get("areas")]


def _connect(tia, network, plcs, say, warnings_set):
    """Connects the PLCs of the new project as they were: subnets, the controllers' IO systems, then the I-devices
    in them and what they exchange. A controller outside this build is named, not made up. TIA names every IO system
    alike, and an I-device may be a controller too: an IO system is told by its controller, by its name only if unique."""
    from tia import TiaError
    mine = [i for i in network if i["plc"] in plcs]
    if not mine:
        return
    say("Connecting the PLCs…")
    controllers = [i for i in network if i.get("io_system")]

    def do(what, *words):
        try:
            tia.run("network", *words)
        except TiaError as error:
            warnings_set.append(f"{words[1]}: {what} not made: {str(error).splitlines()[0][:200]}")

    where = lambda i: f"{i['plc']}/{i['interface']}"  # noqa: E731

    def controller_of(i):
        to = i["connected_to"]
        if "controller" in to:
            return [c for c in controllers if where(c) == to["controller"]]
        return [c for c in controllers if c is not i and c["io_system"]["name"] == to.get("name")]

    for i in mine:
        if i.get("subnet"):
            do(f"connection to {i['subnet']}", "subnet", where(i), i["subnet"])
    for i in mine:
        if i.get("io_system"):
            system = i["io_system"]
            do(f"IO system {system['name']}", "iosystem", where(i), system["name"], *([system["number"]] if system.get("number") else []))
    for i in mine:
        to = i.get("connected_to")
        found = controller_of(i) if to else []
        connected = len(found) == 1 and found[0]["plc"] in plcs
        if connected:
            exact = [where(found[0])] if "controller" in to else []  # an older tia.exe knows the name only
            number = [i["device_number"]] if i.get("device_number") else ["-"] if exact else []
            do(f"connection to {to['name']}", "connect", where(i), to["name"], *number, *exact)
        elif len(found) > 1:
            warnings_set.append(f"{i['plc']}: not connected, {len(found)} controllers have an IO system named {to['name']}: "
                                "update tia.exe and extract the project again")
        elif to:
            name = found[0]["plc"] if found else to.get("controller") or to["name"]
            warnings_set.append(f"{i['plc']}: its controller {name} is not in this build, so TIA reports the I-device as an error")
        for area in i.get("areas") or []:
            places = [f"{side}:{a['io']}:{a['start']}" for side in ("local", "partner") if side == "local" or connected
                      for a in area.get(side) or [] if a.get("io") and a.get("start")]
            do(f"transfer area {area['name']}", "area", where(i), area["name"], area["type"], area["direction"],
               area.get("to_partner") or "0", area.get("to_local") or "0", *places)


def capture(project, root, say=lambda text: None):
    """Writes tia-project.json from a project. Settings are those that differ from a new CPU."""
    from tia import session
    say("Reading the hardware of the project…")
    read = []
    with session(project) as tia:
        names = [p["name"] for p in tia.project_info()["plcs"]]
        if not names:
            raise ValueError("the project has no PLC")
        simulation = bool(tia.run("project", "simulation")["enabled"])
        devices = tia.devices()  # once: a big project takes seconds for it
        network = _network(tia, say)
        for name in names:
            device = next(d for d in devices if any(i["name"] == name for i in d["items"]))
            cpu, modules = _cpu(device, name)
            numbers = {b["name"]: b["number"] for b in tia.plc(name).blocks.list()}
            read.append((device, cpu, modules, _settings(tia, name), numbers))
    described, hardware = [], []
    for device, cpu, modules, mine, numbers in read:
        say(f"Comparing {cpu['name']} with a new CPU of the same type, to keep only what was changed…")
        entry, full = _describe(root, device, cpu, modules, mine, _scratch_settings(cpu, device, modules, say), numbers, say)
        described.append(entry)
        hardware.append(full)
    from sclang import plcs
    config = {"project": project_name(project), "sources": plcs.source_of(root), "simulation": simulation}
    if len(described) == 1:  # the format of a one-PLC folder, as it always was
        entry = described[0]
        config["plc"] = {k: v for k, v in entry.items() if k not in ("blocks", "hardware", "commissioning")}
        config.update({k: entry[k] for k in ("blocks", "hardware", "commissioning")})
    else:
        config["plcs"] = described
    if network:
        config["network"] = network
    if len(described) > 1:
        _write_model(root, described)
    for entry, full in zip(described, hardware):
        _write_json(_base_path(root, config, entry), full)
    path = Path(root) / CONFIG
    _write_json(path, config)
    say(f"Wrote {path}")
    first = described[0]
    return {"config": str(path), "plcs": [e["name"] for e in described],
            "settings": sum(len(v) for e in described for v in e["settings"].values()),
            "modules": sum(len(e["modules"]) for e in described),
            "hardware": first["hardware"], "commissioning": first["commissioning"]}


def entries(config):
    """Every PLC of a configuration, each with its blocks, hardware and commissioning."""
    if "plcs" in config:
        return config["plcs"]
    return [{**config["plc"], "blocks": config.get("blocks", {}), "hardware": config.get("hardware"),
             "commissioning": config.get("commissioning")}]


def entry_of(config, device=None):
    """The entry of one PLC: the one named, or the only one."""
    found = entries(config)
    if not device and len(found) == 1:
        return found[0]
    wanted = next((e for e in found if e["name"] == device), None)
    if not wanted:
        names = ", ".join(e["name"] for e in found)
        raise ValueError(f"{CONFIG} has these PLCs: {names}; choose one (tiaScl.device)")
    return wanted


def _base_path(root, config, entry):
    """What the hardware file held at the last pull or push."""
    if "plcs" in config:
        return Path(root) / ".tia-sync" / "hardware-base" / f"{safe_name(entry['name'])}.json"
    return Path(root) / ".tia-sync" / "hardware-base.json"


def load(root):
    path = Path(root) / CONFIG
    if not path.is_file():
        raise ValueError(f"no {CONFIG} in {root}: save it from a project first")
    config = json.loads(path.read_text(encoding="utf-8-sig"))
    several = "plcs" in config
    missing = [k for k in ("project", "sources", "plcs" if several else "plc") if not config.get(k)]
    listed = config.get("plcs") if several else [config.get("plc") or {}]
    for number, plc in enumerate(listed or []):
        where = f"plcs[{number}]" if several else "plc"
        missing += [f"{where}.{k}" for k in ("name", "type", "address") if k not in plc]
    if missing:
        raise ValueError(f"{CONFIG} lacks: {', '.join(missing)}")
    return config


def in_order(files):
    """The files with each after those of them it uses: TIA reads a source from top to bottom."""
    from project_sync import split
    texts = {file: file.read_text(encoding="utf-8-sig", errors="replace") for file in files}
    owner = {name.lower(): file for file, text in texts.items() for _, name, _ in split(text)}
    uses = {file: {owner[n.lower()] for n in re.findall(r'"([^"\n]+)"', text) if n.lower() in owner} - {file}
            for file, text in texts.items()}
    done, open_ = [], set()

    def visit(file):
        if file in done or file in open_:  # open: they use each other, any order is as good
            return
        open_.add(file)
        for other in sorted(uses[file]):
            visit(other)
        done.append(file)

    for file in files:
        visit(file)
    return done


def generate(plc, files, say, for_import, work):
    """Blocks and types from their sources; returns those TIA refuses as [(file, why)]. All in one source:
    every command costs time. If TIA refuses that, it says which blocks were in order: those go again without
    the others, and only the others one by one."""
    from project_sync import split
    from tia import TiaError
    waiting, failed = in_order(files), []
    names = {file: [n.lower() for _, n, _ in split(file.read_text(encoding="utf-8-sig", errors="replace"))] for file in waiting}
    (Path(work) / "whole").mkdir(exist_ok=True)

    def together(some):
        """None when TIA took them, else what it said."""
        whole = Path(work) / f"all{some[0].suffix.lower()}"
        whole.write_text("\n".join(f.read_text(encoding="utf-8-sig").rstrip("\n") + "\n" for f in some), encoding="utf-8")
        say(f"Generating {len(some)} {whole.suffix} source(s)…")
        try:
            plc.import_sources(for_import(whole, Path(work) / "whole"))
        except TiaError as error:
            return " ".join(str(error).split())

    while len(waiting) > 1:
        said = together(waiting)
        if said is None:
            waiting = []
            break
        fine = {n.lower() for n in re.findall(r'"([^"]+)"\.\.\. [\w ]*successfully', said)}
        good = [f for f in waiting if names[f] and fine.issuperset(names[f])]
        failed += [f for f in waiting if f not in good]
        waiting = good
    alone, refused = [*waiting, *failed], []
    while alone:  # one may need another: again as long as some succeed
        refused = [(file, said) for file, said in ((file, together([file])) for file in alone) if said is not None]
        if len(refused) == len(alone):
            return refused
        alone = [file for file, _ in refused]
    return []


def _stages(sources):
    """The sources in the order TIA needs them: types, the data blocks that need no FB, code, the data blocks of
    those FBs, the data blocks of FBs that are not there as text (LAD: imported before them). Code comes after its
    data blocks: of a block it does not know, TIA reads the member in "db".x2 as bit 2."""
    texts = {f: f.read_text(encoding="utf-8-sig", errors="replace") for f in sorted(Path(sources).rglob("*"))
             if f.suffix.lower() in (".udt", ".scl", ".awl", ".db")}
    of = lambda *suffixes: [f for f in texts if f.suffix.lower() in suffixes]  # noqa: E731
    declared = lambda word, files: {n.lower() for f in files  # noqa: E731
                                    for n in re.findall(rf'^\s*{word}\s+"([^"]+)"', texts[f], re.M | re.I)}
    types, code = of(".udt"), of(".scl", ".awl")
    udts, fbs = declared("TYPE", types + code), declared("FUNCTION_BLOCK", code)
    first, instances, last = [], [], []
    for file in of(".db"):
        made_of = {n.lower() for n in re.findall(r'^\s*"([^"]+)"\s*$', texts[file].split("BEGIN")[0], re.M)} - udts
        (first if not made_of else instances if made_of <= fbs else last).append(file)
    return types, first, code, instances, last


def _declared(sources):
    """The names of the blocks and types in the text sources, in small letters."""
    from project_sync import split
    return {name.lower() for f in Path(sources).rglob("*") if f.suffix.lower() in (".udt", ".scl", ".awl", ".db")
            for _, name, _ in split(f.read_text(encoding="utf-8-sig", errors="replace"))}


def _nearest_version(plc, file, for_import, work):
    """A timer's or other instruction's data block whose library version TIA no longer makes, made with the next
    version of the same major one: (old, new), or None."""
    from tia import TiaError
    text = file.read_text(encoding="utf-8-sig")
    found = re.search(r"InstructionName\s*:=\s*'[^']+';\s*LibVersion\s*:=\s*'(\d+)\.(\d+)'", text)
    if not found:
        return None
    major, minor = int(found[1]), int(found[2])
    (Path(work) / "other").mkdir(exist_ok=True)
    for later in range(minor + 1, minor + 6):
        copy = Path(work) / file.name
        copy.write_text(text.replace(f"LibVersion := '{major}.{minor}'", f"LibVersion := '{major}.{later}'", 1), encoding="utf-8")
        try:
            plc.import_sources(for_import(copy, Path(work) / "other"))
            return f"{major}.{minor}", f"{major}.{later}"
        except TiaError:
            continue
    return None


def number(plc, wanted, say):
    """Gives blocks the numbers they are listed with. Those that move are parked first, so that
    none is in another's way."""
    from tia import TiaError
    moving = [(b["name"], wanted[b["name"]]) for b in plc.blocks.list()
              if not b.get("system") and b["name"] in wanted and b["number"] != wanted[b["name"]] and b.get("type") != "OB"]
    if not moving:
        return
    say(f"Numbering {len(moving)} block(s)…")
    try:
        plc.blocks.renumber_all(moving)
    except TiaError as error:
        if error.code != 2:
            raise
        for place, (name, _) in enumerate(moving):  # a tia.exe from before "renumber"
            plc.blocks.renumber(name, 30000 + place)
        for name, value in moving:
            plc.blocks.renumber(name, value)


def keep_numbers(root, numbers, device=None):
    """Records the numbers of the blocks the project has now, if the folder has a configuration."""
    path = Path(root) / CONFIG
    if not path.is_file():
        return
    config = json.loads(path.read_text(encoding="utf-8-sig"))
    if "plcs" in config:
        holder = next((e for e in config["plcs"] if e.get("name") == device), None)
    else:
        described = (config.get("plc") or {}).get("name")
        holder = None if device and described and described != device else config
    if holder is None:
        return  # another PLC's numbers are not those of the one described
    if holder.get("blocks") != dict(sorted(numbers.items())):
        holder["blocks"] = dict(sorted(numbers.items()))
        path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8", newline="\n")


def _sources(root, config, entry):
    from project_sync import safe
    found = Path(root) / config["sources"] / safe(entry["name"])
    if not found.is_dir():
        raise ValueError(f"no sources in {found}")
    return found


def _save_stations(project, folder, names, say):
    """Copies the stations of those PLCs, and of the drives and remote IO they control, into a library in folder:
    (its file, the PLCs in it, the project's languages, those devices as 'network devices' tells them).
    The project is only read. A PLC it does not have is left to be made new."""
    from tia import OldTool, TiaError, session
    say("Copying the stations of the original project…")
    with session(project) as tia:
        there = [p["name"] for p in tia.project_info()["plcs"]]
        names = [n for n in names if n in there]
        languages = tia.run("project", "languages")
        if not names:
            return None, set(), languages, []
        try:
            devices = [d for d in tia.run("network", "devices") or []
                       if str((d.get("connected_to") or {}).get("controller")).rsplit("/", 1)[0] in names]
        except TiaError as error:
            if "network list|" not in str(error):
                raise
            raise OldTool("the tia.exe in use cannot copy drives and remote IO: update it", 2) from None
        say(f"Copying {len(names)} PLC station(s) and {len(devices)} device(s)…")
        try:
            done = tia.run("station", "save", str(folder), "stations", *names, *dict.fromkeys(d["name"] for d in devices))
        except TiaError as error:
            if str(error).lower().startswith(("usage", "unknown command")):
                raise OldTool("the tia.exe in use cannot copy stations: update it", 2) from None
            raise
    if done["failed"]:
        raise ValueError("TIA Portal does not copy " + ", ".join(f"{f['device']} ({f['error'][:160]})" for f in done["failed"]))
    return f"{folder}/stations/stations.al{_major(project)}", set(names), languages, devices


def _connect_devices(tia, devices, say, warnings_set):
    """Connects the copied drives and remote IO as they were. TIA may give a device new addresses when it changes
    its controller: those get their old ones back."""
    from tia import TiaError
    if not devices:
        return
    say(f"Connecting {len(devices)} device(s) to their controllers…")
    where = lambda d: f"{d['name']}/{d['interface']}"  # noqa: E731

    def do(what, commands):
        for words, said in zip(commands, tia.run_many(commands, check=False)):
            if isinstance(said, TiaError):
                warnings_set.append(f"{words[2]}: {what} not made: {str(said).splitlines()[0][:200]}")

    do("connection to its subnet", [("network", "subnet", where(d), d["subnet"]) for d in devices if d.get("subnet")])
    do("connection to its controller", [("network", "connect", where(d), d["connected_to"]["name"], d.get("device_number") or "-",
                                         d["connected_to"]["controller"]) for d in devices])

    def moved():
        now = {where(d): d["addresses"] for d in tia.run("network", "devices") or []}
        return [("network", "start", where(d), str(n), old["start"]) for d in devices
                for n, (old, new) in enumerate(zip(d["addresses"], now.get(where(d), [])), 1) if old["start"] != new["start"]]

    left = moved()
    for _ in range(4):  # one may be in the place of another: again as long as some move
        if not left:
            return
        tia.run_many(left, check=False)
        before, left = left, moved()
        if len(left) >= len(before):
            break
    warnings_set += [f"{device}: its address {number} is not {start} as in the original project" for _, _, device, number, start in left]


def _major(project):
    """21 of Line.ap21: a library's file ends in the same number."""
    return (re.search(r"\.ap(\d+)", str(project)) or ["", "21"])[1]


def build(root, into, say=lambda text: None, only=(), stations_from=None):
    """A new project made from tia-project.json and the sources; nothing of an old project is used, unless
    stations_from names one: then its PLC stations are copied, with what TIA Portal gives no program access to
    (an S7-1200's I-device transfer areas, protected blocks), and the files are put on top.
    only: the names of the PLCs to build, to try one without waiting for the others (default: all)."""
    from tia import session
    from vscode_bridge import for_import
    from tia import bridge_url
    config, root = load(root), Path(root).resolve()
    wanted, name = entries(config), config["project"]
    if only:
        missing = set(only) - {e["name"] for e in wanted}
        if missing:
            raise ValueError(f"{CONFIG} has no PLC {', '.join(sorted(missing))}; it has {', '.join(e['name'] for e in wanted)}")
        wanted = [e for e in wanted if e["name"] in only]
        name += "_" + re.sub(r"[^\w-]", "_", wanted[0]["name"] if len(wanted) == 1 else f"{len(wanted)}_PLCs")
    if bridge_url():  # TIA Portal is on the bridge's PC: the project is made in its work folder there
        into = "builds"
        name += time.strftime("_%Y%m%d_%H%M%S")
    else:
        into = Path(into).resolve()
        if (into / name).exists():
            name += time.strftime("_%Y%m%d_%H%M%S")
    sources = [_sources(root, config, entry) for entry in wanted]  # all there, before anything is made
    if not bridge_url():
        into.mkdir(parents=True, exist_ok=True)
    messages, found, errors, warnings_set = [], [], 0, []
    library, copied, languages, devices = None, set(), [], []
    if stations_from:
        copies = f"plc-coding/{name}-stations" if bridge_url() else f"{into}/{name}-stations"  # the bridge deletes only there
        library, copied, languages, devices = _save_stations(stations_from, copies, [e["name"] for e in wanted], say)
    say("Starting TIA Portal…")
    with session(None) as tia, tempfile.TemporaryDirectory() as work:
        say(f"Creating project {name}…")
        project = tia.create_project(into, name)
        tia.set_simulation(config.get("simulation", False))
        _add_languages(tia, sorted({*_cultures(sources), *languages}), say)  # before the stations: their texts need them
        if library:
            done = tia.run("station", "load", library)
            if done["failed"]:
                raise ValueError("TIA Portal does not add " + ", ".join(f"{f['device']} ({f['error'][:160]})" for f in done["failed"]))
        filled = []
        for place, (entry, folder) in enumerate(zip(wanted, sources)):
            said = say if len(wanted) == 1 else (lambda text, name=entry["name"]: say(f"{name}: {text}"))
            scratch = Path(work) / f"plc{place}"
            scratch.mkdir()
            filled.append((entry, said, *_fill_plc(tia, root, entry, folder, scratch, said, for_import, warnings_set, entry["name"] in copied)))
        _connect(tia, config.get("network", []), {e["name"] for e in wanted}, say, warnings_set)
        _connect_devices(tia, devices, say, warnings_set)
        for entry, said, plc, failed in filled:  # when all are there and connected: an I-device needs its controller
            result = _compile_plc(plc, failed, said)
            errors += result["errors"]
            messages += result["messages"]
            found += [f if len(wanted) == 1 else {**f, "message": f"{entry['name']}: {f['message']}"}
                      for f in result["findings"]]
        tia.save_project()
        if library:  # only needed on the way
            if bridge_url():
                tia.run("file", "delete", copies, check=False)
            else:
                shutil.rmtree(copies, ignore_errors=True)
    found += [{"file": None, "line": None, "severity": "warning", "message": w} for w in warnings_set]
    warnings = sum(f["severity"] == "warning" for f in found)
    return {"project": str(project), "errors": errors, "warnings": warnings, "findings": found, "messages": messages}


def _cultures(folders):
    """The languages of the texts in the exported files."""
    return sorted({culture for folder in folders for file in Path(folder).rglob("*.xml")
                   for culture in re.findall(r"<Culture>([\w-]+)</Culture>", file.read_text(encoding="utf-8-sig", errors="replace"))})


def _add_languages(tia, cultures, say):
    from tia import OldTool, TiaError
    if not cultures:
        return
    say(f"Project languages: {', '.join(cultures)}…")
    try:
        tia.run("project", "languages", *cultures)
    except TiaError as error:
        if "project use|" in str(error) or "project new|" in str(error) or str(error).startswith("usage: project"):
            raise OldTool("the tia.exe in use cannot add project languages: update it (scripts/update.ps1 on the TIA PC, "
                          "then restart the bridge)", 2) from None
        raise


# the tag table every PLC has, as TIA names it in its languages
DEFAULT_TABLES = ("Default tag table", "默认变量表", "Standard-Variablentabelle", "Table de variables standard",
                  "Tabla de variables estándar", "Tabella delle variabili standard")


def _tag_tables(plc, files, work):
    """The files to import; the default table's under the name the new station's has, or there would be two."""
    there = [t["name"] for t in plc.tags.list()]
    if len(there) != 1:
        return files
    out = []
    for file in files:
        if file.stem in DEFAULT_TABLES and file.stem != there[0]:
            text = file.read_text(encoding="utf-8-sig").replace(f"<Name>{file.stem}</Name>", f"<Name>{there[0]}</Name>", 1)
            file = Path(work) / f"{there[0]}.xml"
            file.write_text(text, encoding="utf-8")
        out.append(file)
    return out


def _same_items(settings, fresh):
    """{item in the file: item of the new station}. TIA names a CPU's interfaces and ports in its own language
    ("PROFINET 接口_1", "PROFINET interface_1"): an item without its name there is the one that has the same
    settings and, when several have, the same number at the end. None is guessed."""
    found = {item: item for item in settings if item in fresh}
    end = lambda name: (re.search(r"\d+$", name) or [""])[0]  # noqa: E731
    left, free = [i for i in settings if i not in found], [i for i in fresh if i not in found]

    def near(one, other):  # some settings are only there when another is on (the time servers with NTP)
        return len(one.keys() & other.keys()) >= 0.6 * len(one.keys() | other.keys())
    for item in left:
        alike = [i for i in free if near(fresh[i], settings[item])]
        rivals = [i for i in left if near(settings[i], settings[item])]
        if len(alike) > 1 or len(rivals) > 1:
            alike = [i for i in alike if end(i) == end(item)]
            rivals = [i for i in rivals if end(i) == end(item)]
        if len(alike) == 1 and len(rivals) == 1:
            found[item] = alike[0]
    return found


def _fill_plc(tia, root, wanted, sources, work, say, for_import, warnings_set, copied=False):
    """Adds one PLC to the open project, or takes the station copied into it, and fills it: (the PLC, what TIA refused)."""
    from tia import OldTool, TiaError
    hardware = hardware_of(root, wanted)
    commissioning = commissioning_of(root, wanted)
    plc = tia.plc(wanted["name"]) if copied else tia.add_device(wanted["type"], wanted["name"], wanted.get("station"))
    address = (commissioning.get("interfaces") or [{}])[0]
    plc.set_ip(address.get("address") or wanted["address"], mask=address.get("mask") or wanted.get("mask") or None)
    if not copied:  # a copy has its modules
        warnings_set += [f"{wanted['name']}: {f}" for f in _plug(plc, (hardware or wanted).get("modules", []), say)]
    _addresses(tia, wanted["name"], (hardware or wanted).get("modules", []), commissioning.get("interfaces") or [], warnings_set)
    failed = []

    def import_all(what, into, files):
        """One file that TIA refuses is reported as an error; the rest of the project is still built."""
        if not files:
            return
        say(f"Importing {len(files)} {what}…")
        try:
            into.import_files(*files)
        except TiaError as error:
            text = " ".join(line.strip() for line in str(error).splitlines() if line.strip())
            failed.append({"file": None, "line": None, "severity": "error", "message": f"{what} not imported: {text[:400]}"})

    # before the settings: with the clock memory on, TIA makes the clock tags itself and then refuses the table's
    tables = _tag_tables(plc, sorted((sources / "tags").rglob("*.xml")), work)
    import_all("tag table(s)", plc.tags, tables)
    if hardware:  # every setting is in the file; set those a new CPU has otherwise
        settings = hardware.get("settings", {})
        fresh = _all_settings(tia, wanted["name"])
    else:
        settings, fresh = wanted.get("settings", {}), None
    sets, same = [], _same_items(settings, fresh) if fresh is not None else {item: item for item in settings}
    for item, values in settings.items():
        if item not in same:  # never on another item that has settings of that name
            warnings_set.append(f"{wanted['name']}: the new station has no {item}: its {len(values)} settings are not set")
            continue
        there = same[item]
        sets += sorted(((there, setting, str(value)) for setting, value in values.items()
                        if fresh is None or str(fresh[there].get(setting)) != str(value)),
                       key=lambda one: one[1] == "Name")  # last: it is found by the name it has now
    if sets:
        say(f"Setting {len(sets)} setting(s)…")
        commands = [("device", "setting", *one, "--device", wanted["name"]) for one in sets]
        for (item, setting, value), result in zip(sets, tia.run_many(commands, check=False)):
            if isinstance(result, TiaError):  # reported, not fatal: the comparison shows what did not take
                if "device add|plug|ip|attribute" in str(result) and "|setting" not in str(result):
                    raise OldTool("the tia.exe in use cannot set one item's setting: update it", 2)
                warnings_set.append(f"{wanted['name']}: {item}.{setting} = {value} not set: {str(result).splitlines()[0][:160]}")
    if any(setting.endswith("MemoryByte") for _, setting, _ in sets):  # TIA then adds a second System_Byte(1)
        import_all("tag table(s) again", plc.tags, [f for f in tables if f.stem in DEFAULT_TABLES])
    numbers = wanted.get("blocks", {})
    if numbers and "Main" not in numbers:  # TIA puts one into a new station: it would run, and hold the number 1
        for block in plc.blocks.list():
            if block["name"] == "Main" and block.get("type") == "OB":
                plc.blocks.delete("Main")
    types, first, code, instances, last = _stages(sources)
    if copied:
        ours = {f.stem.lower() for f in sources.rglob("*") if f.is_file()} | _declared(sources)
        kept = [b["name"] for b in plc.blocks.list() if b["name"].lower() not in ours]
        if kept:
            warnings_set.append(f"{wanted['name']}: {len(kept)} block(s) have no file here and stay as in the original project: "
                                + ", ".join(kept[:12]) + ("…" if len(kept) > 12 else ""))

    def generate_all(files):
        for file, why in generate(plc, files, say, for_import, work):
            other = _nearest_version(plc, file, for_import, work)
            if other:
                warnings_set.append(f"{wanted['name']}: {file.name}: TIA no longer makes library version {other[0]}; "
                                    "it takes a newer one, often its newest: check what changed in that instruction")
                continue
            failed.append({"file": None, "line": None, "severity": "error",
                           "message": f"{file.name} not generated: {' '.join(why.split())[:300]}"})

    for files in (types, first, code, instances):
        generate_all(files)
    ladder = sorted((sources / "blocks").rglob("*.xml")) if (sources / "blocks").is_dir() else []
    import_all("LAD/FBD block(s)", plc.blocks, ladder)  # as SimaticML, after the code they call
    generate_all(last)
    # TIA's watch tables refer to tags and blocks: last
    import_all("watch table(s)", plc.watch, sorted((sources / "watch").rglob("*.xml")) if (sources / "watch").is_dir() else [])
    number(plc, wanted.get("blocks", {}), say)
    return plc, failed


def _compile_plc(plc, failed, say):
    from vscode_bridge import findings
    messages, found, errors = [], failed, len(failed)
    for kind in (True, False):
        say(f"Compiling the {'hardware' if kind else 'software'}…")
        result = plc.compile(hardware=kind)
        errors += result["errors"]
        messages += result["messages"]
        # the station's compile says again what the software's says
        found += [f for f in findings(result["messages"], {})
                  if "Compiling finished (" not in f["message"] and f not in found]
    return {"errors": errors, "messages": messages, "findings": found}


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


def _hardware_path(entry, root):
    if not entry.get("hardware"):
        raise ValueError(f"{CONFIG} names no hardware file: import the project again (Import a TIA project)")
    return Path(root) / entry["hardware"]


def pull_settings(project, root, device=None, say=lambda text: None):
    """Refreshes the settings in hardware/<station>.json from the project (the rest of the file stays)."""
    from tia import session
    root = Path(root)
    config = load(root)
    entry = entry_of(config, device if "plcs" in config else None)
    path = _hardware_path(entry, root)
    hardware = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    say("Reading the PLC's settings…")
    with session(project) as tia:
        plc = _plc_name(tia, device or (entry["name"] if "plcs" in config else None))
        hardware["settings"] = dict(sorted(_all_settings(tia, plc).items()))
    _write_json(path, hardware)
    _write_json(_base_path(root, config, entry), hardware)
    return {"file": str(path), "plc": plc, "items": len(hardware["settings"]),
            "settings": sum(len(v) for v in hardware["settings"].values())}


def changed_settings(root, device=None):
    """[(item, name, old, new)] edited in the hardware file since the last pull or push."""
    root = Path(root)
    config = load(root)
    entry = entry_of(config, device if "plcs" in config else None)
    mine = json.loads(_hardware_path(entry, root).read_text(encoding="utf-8"))
    base = json.loads(_base_path(root, config, entry).read_text(encoding="utf-8"))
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
    changes: [(name, value)] or [(name, value, item)]. Nothing is downloaded: the PLC uses them after a hardware download."""
    from tia import TiaError, session
    from vscode_bridge import findings
    import backups
    with session(project) as tia:
        plc = _plc_name(tia, device)
        # the backup first: TIA archives a saved project only, and it must hold what was there before
        backup = (lambda p, s: backups.on_the_pc(tia, p, s)) if hasattr(tia, "download") else backups.before
        with backup(project, say) as guard:
            done = []
            for name, value, *item in changes:
                say(f"Setting {name} = {value}…")
                try:
                    done += tia.set_setting(name, str(value), *item or [None], device=plc)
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
    mine, changes = changed_settings(root, device)
    if not changes:
        return {"saved": False, "errors": 0, "warnings": 0, "findings": [], "set": [], "unchanged": True}
    result = apply_settings(project, [(name, new, item) for item, name, _, new in changes],
                            device or mine.get("cpu", {}).get("name"), say)
    if result["saved"]:  # the edited file is now what the project holds
        config = load(root)
        _write_json(_base_path(root, config, entry_of(config, device if "plcs" in config else None)), mine)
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
            return project_sync.pull_all(tia, folder, say)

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
