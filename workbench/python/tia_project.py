"""A TIA project described by one file, and made from it.

    <root>/tia-project.json    the PLC: type, address, modules, settings; where the sources are. A project
                               with several PLCs lists them under "plcs" instead, one entry each, and
                               plc-project.json (sclang/plcs.py) is written beside it
    <root>/tia-source/<PLC>/   blocks, data types and tag tables

    python -I tia_project.py capture <project.ap21> <root>   write tia-project.json from a project
    python -I tia_project.py build <root> <into>             create a project from the two
"""
from project_sync import DEFAULT_TABLES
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
    path = Path(root) / (config.get("hardware") or "")  # a folder of one PLC says None, as entries() fills it
    return json.loads(path.read_text(encoding="utf-8")) if config.get("hardware") and path.is_file() else None


def commissioning_of(root, config=None):
    config = config or load(root)
    path = Path(root) / (config.get("commissioning") or "")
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


def _io(tia, plc, *starts):
    """The start addresses of a station's modules, after setting these: {"0/2=Output": {"item", "start", "length"}},
    and what TIA refused. The key is the place in the rack: item names depend on the language of TIA."""
    found = tia.run("station", "io", plc, *starts)
    return ({f"{a['place']}={a['io']}": {"item": a["item"], "start": a["start"], "length": a["length"]} for a in found["addresses"]},
            {r["address"]: r["why"] for r in found["refused"]})


def _io_and_technology(tia, plc, say):
    """What the hardware file holds besides modules and settings; without the part an older tia.exe cannot tell."""
    from tia import TiaError
    found = {}
    for key, what, read in (("io", "module addresses", lambda: _io(tia, plc)[0]),
                            ("technology", "technology objects", lambda: tia.run("technology", "list", "--device", plc))):
        try:
            found[key] = read()
        except TiaError as error:
            say(f"{plc}: the {what} are not read (is tia.exe up to date?): {str(error).splitlines()[0][:160]}")
    return found


def _set_io(tia, plc, wanted, warnings_set):
    """Puts the modules at their addresses. Left alone, TIA gives each the next free one: a wrong output, with no error."""
    from tia import TiaError
    if wanted is None:
        warnings_set.append(f"{plc}: the files do not say the addresses of its modules, so TIA chose them: check every input and "
                            "output, or extract the project again with an up-to-date tia.exe")
        return
    try:
        now, refused = _io(tia, plc)
        starts = [f"{key}={a['start']}" for key, a in wanted.items() if key in now and str(now[key]["start"]) != str(a["start"])]
        if starts:
            now, refused = _io(tia, plc, *starts)
    except TiaError as error:
        warnings_set.append(f"{plc}: the addresses of its modules are not set, check every input and output: {str(error).splitlines()[0][:160]}")
        return
    span = lambda key, a: f"{a['item']} {key.rsplit('=')[-1].split('#')[0]} {a['start']}"  # noqa: E731
    for key, a in wanted.items():
        if key not in now:
            warnings_set.append(f"{plc}: {span(key, a)} is not in the new station")
        elif (str(now[key]["start"]), str(now[key]["length"])) != (str(a["start"]), str(a["length"])):
            warnings_set.append(f"{plc}: WRONG ADDRESS: {span(key, a)} is at {now[key]['start']}: {refused.get(key, 'TIA keeps it there')}"[:300])
    extra = [span(key, a) for key, a in now.items() if key not in wanted]
    if extra:
        warnings_set.append(f"{plc}: the new station also uses {', '.join(extra)}: a pulse output, say, whose mode TIA gives no program access to")


def _set_technology(tia, plc, wanted, say, warnings_set):
    """Makes the axes and controllers, which the program uses by name, and sets their parameters."""
    from tia import TiaError
    for one in wanted or []:
        say(f"Technology object {one['name']}…")
        words = [f"{p['name']}={p['value']}" for p in one["parameters"]]
        try:
            done = tia.run("technology", "set", one["name"], one["type"], one["version"], *words, "--device", plc,
                           *(["--folder", one["folder"]] if one.get("folder") else []),
                           *(["--number", str(one["number"])] if one.get("number") else []))
        except TiaError as error:
            warnings_set.append(f"{plc}: technology object {one['name']} not made: {str(error).splitlines()[0][:200]}")
            continue
        refused = done["refused"]
        if refused:
            warnings_set.append(f"{plc}: {one['name']}: {len(refused)} of {len(words)} parameters not set, check them: "
                                + "; ".join(f"{r['name']} = {r['value']} ({r['why'][:60]})" for r in refused[:5]))


def _describe(root, device, cpu, modules, mine, new, numbers, say, more=None):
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
             # the full settings, and the commissioning data, in files of their own (docs/design/project-as-code.md)
             "hardware": f"{HARDWARE}/{safe_name(station)}.json",
             "commissioning": f"{COMMISSIONING}/{safe_name(cpu['name'])}.json"}
    full = {}
    for (item, name), value in mine.items():
        full.setdefault(item, {})[name] = value
    hardware = {"station": station, "cpu": {"name": cpu["name"], "type": cpu["type_identifier"]},
                "modules": listed, **(more or {}), "settings": dict(sorted(full.items()))}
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


def _connect(tia, network, plcs, say, warnings_set, connected_already=(), types=None):
    """Connects the PLCs of the new project as they were: subnets, the controllers' IO systems, then the I-devices
    in them and what they exchange. A controller outside this build is named, not made up. TIA names every IO system
    alike, and an I-device may be a controller too: an IO system is told by its controller, by its name only if unique.
    Returns the PLCs whose I-device stays without its transfer areas."""
    from tia import TiaError
    types, skipped = types or {}, set()  # {PLC: its type identifier}
    mine = [i for i in network if i["plc"] in plcs and i["plc"] not in connected_already]
    if not mine:
        return skipped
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
        connected = len(found) == 1 and found[0]["plc"] in {*plcs, *connected_already}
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
        if to and not i.get("areas") and "6ES7 21" in types.get(i["plc"], ""):
            skipped.add(i["plc"])
            warnings_set.append(f"{i['plc']}: I-device skipped: TIA lets no program make an S7-1200's transfer areas. Its hardware does not "
                                "compile until you make them in TIA Portal; build with --copy-of <original project> to keep them")
        for area in i.get("areas") or []:
            places = [f"{side}:{a['io']}:{a['start']}" for side in ("local", "partner") if side == "local" or connected
                      for a in area.get(side) or [] if a.get("io") and a.get("start")]
            do(f"transfer area {area['name']}", "area", where(i), area["name"], area["type"], area["direction"],
               area.get("to_partner") or "0", area.get("to_local") or "0", *places)
    return skipped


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
            read.append((device, cpu, modules, _settings(tia, name), numbers, _io_and_technology(tia, name, say)))
    described, hardware = [], []
    for device, cpu, modules, mine, numbers, more in read:
        say(f"Comparing {cpu['name']} with a new CPU of the same type, to keep only what was changed…")
        entry, full = _describe(root, device, cpu, modules, mine, _scratch_settings(cpu, device, modules, say), numbers, say, more)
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
        raise ValueError(f"no {CONFIG} in {root}: it holds the hardware. Import the TIA project into this folder first")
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
    from project_sync import Folder
    found = Path(root) / Folder(root).of(entry["name"])
    if not found.is_dir():
        raise ValueError(f"no sources in {found}")
    return found


def _with_libraries(root, name, sources, into):
    """The PLC's sources, and with them the files of its libraries: a copy when there are any."""
    from project_sync import APART, LINK, Folder
    folder = Folder(root)
    own = folder.of(name)
    linked = {r[len(own):]: file for r, file in folder.linked.items() if r.startswith(own)}
    if not linked and own:
        return sources
    shutil.copytree(sources, into, ignore=lambda _, names: [n for n in names if n.startswith(".") or not own and n in APART])
    for relative, file in linked.items():
        # tag tables, LAD blocks and watch tables are looked for in the folders with these names
        kind = next((k for k in ("blocks", "tags", "watch") if file.suffix.lower() == ".xml" and f"/{k}/" in f"/{relative}"), None)
        to = into / kind / LINK / file.name if kind else into / relative
        to.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(file, to)
    return into


def _copy_project(project, folder, say):
    """An archive of the saved project in folder: (its file, the PLCs in it). The project is only read."""
    from tia import session
    say("Copying the original project…")
    with session(project) as tia:
        there = {p["name"] for p in tia.project_info()["plcs"]}
        return tia.archive_project(folder, "original"), there


def _changed(tia, name, sources, work, say):
    """A folder with only the files that differ from what the copied PLC holds. Importing the others again would be
    slow, and TIA then wants to change the protected blocks that use them, for which it needs their password."""
    from project_sync import Folder, alike, exported
    say("Comparing the files with the copy…")
    _, rows = exported(tia, Folder(Path(work) / "copy"), name, say)
    rows = [row for row in rows if row.get("file") and "text" in row]
    own = {row["file"].split("/", 2)[2]: row["text"] for row in rows}
    named = {row["name"].lower() + Path(row["file"]).suffix: row["text"] for row in rows}  # a library's files lie elsewhere
    out = Path(work) / "changed"
    out.mkdir()

    def plain(text):
        return text.lstrip("\ufeff").replace("\r\n", "\n").rstrip("\n")
    files = [f for f in sorted(Path(sources).rglob("*")) if f.is_file()]
    differ = [f for f in files if not alike(plain(f.read_text(encoding="utf-8-sig", errors="replace")),
                                            plain(own.get(f.relative_to(sources).as_posix(), named.get(f.name.lower(), "") if "@library" in f.parts else "")))]
    for file in differ:
        to = out / file.relative_to(sources)
        to.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(file, to)
    say(f"{len(differ)} of {len(files)} file(s) differ from the copy" + (f": {', '.join(f.name for f in differ[:8])}" if differ else ""))
    return out


def build(root, into, say=lambda text: None, only=(), copy_of=None):
    """A new project made from tia-project.json and the sources; nothing of an old project is used, unless
    copy_of names one: then the new project starts as a copy of it, and the files are put on top. That keeps what
    TIA Portal gives no program access to (an S7-1200's I-device transfer areas and their addresses, protected
    blocks) and what the files do not hold (drives, remote IO, HMIs).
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
    archive, copied = None, set()
    if copy_of:
        copies = f"plc-coding/{name}-original" if bridge_url() else f"{into}/{name}-original"  # the bridge deletes only there
        archive, copied = _copy_project(copy_of, copies, say)
    say("Starting TIA Portal…")
    with session(None) as tia, tempfile.TemporaryDirectory() as work:
        say(f"Creating project {name}…")
        # a copy keeps the original's name, in a folder of its own
        project = tia.run("project", "retrieve", archive, f"{into}/{name}") if archive else tia.create_project(into, name)
        tia.set_simulation(config.get("simulation", False))
        sources = [_with_libraries(root, entry["name"], folder, Path(work) / f"sources{n}")
                   for n, (entry, folder) in enumerate(zip(wanted, sources))]
        _add_languages(tia, _cultures(sources), say)
        filled = []
        for place, (entry, folder) in enumerate(zip(wanted, sources)):
            said = say if len(wanted) == 1 else (lambda text, name=entry["name"]: say(f"{name}: {text}"))
            scratch = Path(work) / f"plc{place}"
            scratch.mkdir()
            filled.append((entry, said, *_fill_plc(tia, root, entry, folder, scratch, said, for_import, warnings_set, entry["name"] in copied)))
        # connected before the program goes in: it may name an IO system ("Local~PROFINET_IO-System")
        skipped = _connect(tia, config.get("network", []), {e["name"] for e in wanted}, say, warnings_set, copied, {e["name"]: e["type"] for e in wanted})
        for *_, program in filled:
            program()
        for entry, said, plc, failed, _ in filled:  # when all are there and connected: an I-device needs its controller
            result = _compile_plc(plc, failed, said, skipped)
            errors += result["errors"]
            messages += result["messages"]
            found += [f if len(wanted) == 1 else {**f, "message": f"{entry['name']}: {f['message']}"}
                      for f in result["findings"]]
        tia.save_project()
        if not only and not errors:  # the next pull reads back what TIA made of the libraries' files
            from project_sync import Folder
            made = Folder(root)
            for relative in made.linked:
                made.base(relative).unlink(missing_ok=True)
                made.sent(relative)
        if archive:  # only needed on the way
            if bridge_url():
                tia.run("file", "delete", copies, check=False)
            else:
                shutil.rmtree(copies, ignore_errors=True)
    found += [{"file": None, "line": None, "severity": "warning", "message": w} for w in warnings_set]
    warnings = sum(f["severity"] == "warning" for f in found)
    return {"project": str(project), "errors": errors, "warnings": warnings, "findings": found, "messages": messages,
            "i_devices_skipped": sorted(skipped)}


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
    """Adds one PLC to the open project, or takes the one the copied project has, with its tags and settings:
    (the PLC, what TIA refused, what to call for the rest: the technology objects and the program)."""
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

    every = sources
    if copied:
        sources = _changed(tia, wanted["name"], sources, work, say)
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

    def program():
        # after the last import of tags, which an axis's outputs are: importing them again takes them from the axis
        _set_technology(tia, wanted["name"], (hardware or {}).get("technology"), say, warnings_set)
        if not copied or (hardware or {}).get("io"):  # a copy has its addresses; an axis takes those of its pulse outputs
            _set_io(tia, wanted["name"], (hardware or {}).get("io"), warnings_set)
        _fill_program(plc, wanted, sources, every if copied else None, work, say, for_import, import_all, failed, warnings_set)
    return plc, failed, program


def _fill_program(plc, wanted, sources, every, work, say, for_import, import_all, failed, warnings_set):
    """Data types, blocks and watch tables. every: for a PLC of a copied project all its files, of which sources are the changed ones."""
    numbers = wanted.get("blocks", {})
    if numbers and "Main" not in numbers:  # TIA puts one into a new station: it would run, and hold the number 1
        for block in plc.blocks.list():
            if block["name"] == "Main" and block.get("type") == "OB":
                plc.blocks.delete("Main")
    types, first, code, instances, last = _stages(sources)
    if every:
        ours = {f.stem.lower() for f in every.rglob("*") if f.is_file()} | _declared(every)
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


NO_AREAS = "There is no IO-controller/device address assignment"


def _without_skipped(messages, skipped):
    """TIA's messages with the error of an I-device without transfer areas as information, for the PLCs known to be so,
    and how many. Compiling one PLC reports those of others on its subnet too: the headings above tell whose it is."""
    out, above, count = [], {}, 0
    for message in messages:
        depth = message.get("depth", 0)
        above = {d: text for d, text in above.items() if d < depth}
        text = message.get("text", "")
        if NO_AREAS in text and str(message.get("state", "")).lower() == "error" and skipped & set(above.values()):
            message, count = {**message, "state": "Information"}, count + 1
        above[depth] = text.strip()
        out.append(message)
    return out, count


def _compile_plc(plc, failed, say, skipped=frozenset()):
    from vscode_bridge import findings
    messages, found, errors = [], failed, len(failed)
    for kind in (True, False):
        say(f"Compiling the {'hardware' if kind else 'software'}…")
        result = plc.compile(hardware=kind)
        told, known = _without_skipped(result["messages"], skipped)
        errors += max(0, result["errors"] - known)
        messages += result["messages"]
        # the station's compile says again what the software's says
        found += [f for f in findings(told, {})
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
        hardware.update(_io_and_technology(tia, plc, say))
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
    return _change_hardware(project, device, say, lambda tia, plc: _set_each(tia, plc, changes, say))


def _set_each(tia, plc, changes, say):
    from tia import TiaError
    done = []
    for name, value, *item in changes:
        say(f"Setting {name} = {value}…")
        try:
            done += tia.set_setting(name, str(value), *item or [None], device=plc)
        except TiaError as error:
            raise ValueError(f"{name} = {value} was refused: {str(error).splitlines()[0]}; nothing was saved") from None
    return done


def connections(tia):
    """The S7 connections of every PLC: [{"plc", "id", "name", "partner", "rack", "slot", …}]."""
    from tia import OldTool, TiaError
    try:
        return tia.run("network", "connections")
    except TiaError as error:
        if "network list|" in str(error) and "connections" not in str(error):  # its usage, from before it had them
            raise OldTool("the tia.exe in use cannot make connections: update it (scripts/update.ps1 on the TIA PC, "
                          "then start the bridge again)", 2) from None
        raise


def connection_id(text):
    """100, 16#100 and W#16#100 -> 0x100, as the ID of PUT and GET is written."""
    found = re.fullmatch(r"(?:(?:W#)?16#)?([0-9A-F]{1,3})", str(text).strip().upper())
    if not found or not int(found[1], 16):
        raise ValueError(f"{text} is no connection ID: hexadecimal, 1 to FFF, such as 100")
    return int(found[1], 16)


def add_connection(project, partner, id="100", device=None, say=lambda text: None):
    """An S7 connection from the PLC to an unspecified partner at that address, which the PLC's own PUT and GET need.
    Saved as apply_settings does. One that is there already stays as it is."""
    from tia import session
    partner, number = _partner(partner), connection_id(id)
    told = {"id": f"16#{number:X}", "partner": partner}
    with session(project) as tia:
        plc = _plc_name(tia, device)
        if not _new_connections(tia, plc, [(partner, number)]):
            return {"saved": False, "errors": 0, "warnings": 0, "findings": [], "set": [], "unchanged": True, "plc": plc, **told}
    return {**_change_hardware(project, plc, say, lambda tia, plc: _connect_s7(tia, plc, [(partner, number)], say)), "plc": plc, **told}


def _partner(text):
    import ipaddress
    try:
        return str(ipaddress.IPv4Address(str(text).strip()))
    except ValueError:
        raise ValueError(f"{text} is no IPv4 address") from None


def _new_connections(tia, plc, wanted):
    """Those of [(partner, id)] that the PLC has not yet; refused where the ID belongs to another partner."""
    there = {connection_id(one["id"]): one.get("partner") for one in connections(tia) if one["plc"] == plc and one.get("id")}
    for partner, number in wanted:
        if number in there and there[number] != partner:
            raise ValueError(f"{plc} has an S7 connection with the ID 16#{number:X} already, to {there[number] or 'another PLC'}: "
                             "choose another ID, or change that one in TIA Portal")
    return [(partner, number) for partner, number in wanted if number not in there]


def _subnet(tia, plc):
    """The subnet of the PLC's first interface, where its S7 connections begin: a name, None, or "?" when unknown."""
    from tia import TiaError
    try:
        found = tia.run("network", "list") or []
    except TiaError:
        return "?"
    return next((i.get("subnet") or None for i in found if i["plc"] == plc and i["interface"] == 1), "?")


def _connect_s7(tia, plc, wanted, say):
    """An interface that is in no subnet gets one of its own: without it the hardware does not compile with a connection
    ("Partly specified connection"). Its IP address stays, and no other device is touched."""
    from tia import TiaError
    done = []
    if wanted and _subnet(tia, plc) is None:
        name = f"PN/IE_{plc}"
        say(f"Connecting the PLC's interface to the subnet {name}…")
        try:
            tia.run("network", "subnet", f"{plc}/1", name)
        except TiaError as error:
            raise ValueError(f"the PLC's interface is in no subnet, and {name} was refused: {str(error).splitlines()[0]}; nothing was saved") from None
    for partner, number in wanted:
        say(f"Adding an S7 connection to {partner}, ID 16#{number:X}…")
        try:
            done.append(tia.run("network", "s7", plc, partner, f"{number:X}"))
        except TiaError as error:
            raise ValueError(f"the S7 connection was refused: {str(error).splitlines()[0]}; nothing was saved") from None
    return done


def _panel(tia, plc):
    """What the settings page shows of a PLC: its settings and S7 connections, or why these can't be read."""
    from tia import OldTool, TiaError
    settings = [s for s in tia.run("device", "attribute", "--device", plc) if s["writable"]]
    try:
        links, note = [c for c in connections(tia) if c["plc"] == plc], None
    except (OldTool, TiaError) as error:  # the settings are of use without them
        links, note = None, f"S7 connections: {str(error).splitlines()[0]}"
    return {"plc": plc, "settings": settings, "connections": links, "note": note, "subnet": _subnet(tia, plc)}


def read_panel(project, device=None, say=lambda text: None):
    from tia import session
    say("Reading the PLC's settings…")
    with session(project) as tia:
        return _panel(tia, _plc_name(tia, device))


def save_panel(project, changes, links, device=None, say=lambda text: None):
    """changes: [[item, name, value]], links: [[partner, id]]: all of them or none, as apply_settings does."""
    links = [(_partner(partner), connection_id(id)) for partner, id in links]
    if len({number for _, number in links}) != len(links):
        raise ValueError("two new S7 connections have the same ID")
    now = []

    def change(tia, plc):
        new = _new_connections(tia, plc, links) if links else []
        done = _set_each(tia, plc, [(name, value, item) for item, name, value in changes], say) + _connect_s7(tia, plc, new, say)
        now.append(_panel(tia, plc))  # as TIA took them
        return done
    result = _change_hardware(project, device, say, change)
    return {**result, "now": now[0]}


def _change_hardware(project, device, say, change):
    """change(tia, plc) between a backup and a hardware compile; the project is saved only when that has no errors."""
    from tia import session
    from vscode_bridge import findings
    import backups
    with session(project) as tia:
        plc = _plc_name(tia, device)
        # the backup first: TIA archives a saved project only, and it must hold what was there before
        backup = (lambda p, s: backups.on_the_pc(tia, p, s)) if hasattr(tia, "download") else backups.before
        with backup(project, say) as guard:
            try:
                done = change(tia, plc)
            except Exception:
                tia.run("project", "close", check=False)  # drops what was changed before
                raise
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
