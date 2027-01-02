"""What the VS Code extension (../../vscode) runs.

    python -I vscode_bridge.py lsp
    python -I vscode_bridge.py interfaces                       (network adapters of this PC)
    python -I vscode_bridge.py bridge-status                    (token set? bridge answering? who has the turn?; with PLC_BRIDGE_URL)
    python -I vscode_bridge.py bridge-login --url URL           (the bridge's token and the Cloudflare Access keys, as one line of JSON on stdin)
    python -I vscode_bridge.py bridge-logout
    python -I vscode_bridge.py bridge-jobs [--cancel NUMBER]    (what the bridge does and has waiting, for everybody)
    python -I vscode_bridge.py bridge-activity                  (who did what, and whether that log is intact)
    python -I vscode_bridge.py projects                         (TIA projects on the bridge's PC; with PLC_BRIDGE_URL)
    python -I vscode_bridge.py monitor [--address IP]           (PLC state and confirmations, until stdin closes)
    python -I vscode_bridge.py settings-pull --project P --root DIR   (tia-settings.json: the PLC's writable settings)
    python -I vscode_bridge.py settings-push --project P --root DIR   (what changed in it -> project; hardware compile; save)
    python -I vscode_bridge.py enable putget|opcua --project P        (the same, for one switch)

With PLC_BRIDGE_URL set, TIA Portal, PLCSIM and the network scan are those of the bridge's Windows PC: the
project is a path there, files go back and forth through the bridge, and a download to a real PLC waits
for a person to confirm at that PC.
    python -I vscode_bridge.py scan --interface ID              (PROFINET devices on one adapter)
    python -I vscode_bridge.py plc list|start|stop|restart [--name INSTANCE]   (PLCSIM Advanced only)
    python -I vscode_bridge.py download --project P --interface I [--address IP] [--changes|--hardware|--first-load] [--trust-plc] [--reinitialize]
    python -I vscode_bridge.py upload --address IP --interface I --into DIR [--trust-plc]
    python -I vscode_bridge.py web [--project P]   (the web UI on a free port, until stdin closes; it also
                                                    runs the extension's TIA jobs, on one shared session)
    python -I vscode_bridge.py check   --project P [--device D] [--root DIR] FILE
    python -I vscode_bridge.py compile --project P [--device D] [--root DIR]
    python -I vscode_bridge.py pull    --project P [--device D] --root DIR
    python -I vscode_bridge.py project --root DIR [--write]     (the PLCs of the folder: plc-project.json)
    python -I vscode_bridge.py status  --root DIR                  (does not start TIA)
    python -I vscode_bridge.py push    --project P --root DIR [FILE...]
    python -I vscode_bridge.py resolve --root DIR --take mine|tia FILE   (does not start TIA)
    python -I vscode_bridge.py stage   --root DIR [--overwrite] FILE     (does not start TIA)

softplc (plc-coding/softplc), on this machine, no TIA, no PLC:
    python -I vscode_bridge.py softplc check --root DIR
    python -I vscode_bridge.py softplc test --root DIR SCRIPT...    (simulated time)
    python -I vscode_bridge.py softplc serve --root DIR --port N [--control]   (real time, OPC UA; text lines)
    python -I vscode_bridge.py softplc instances|deploy|load --root DIR [--plc NAME]   (softplc/instance.py)

All but lsp and softplc serve print one JSON object per line: {"log": text} while they work, then
{"result": {...}} or {"error": text}. Only push saves the project (see project_sync); nothing
downloads to a PLC.
"""
import argparse
import json
import os
import re
import site
import sys
import subprocess
import tempfile
import threading
import time
from pathlib import Path

# "-I" keeps the working directory and PYTHONPATH out of the imports; this folder is added.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# It drops the user's own packages too, where build-windows.ps1 puts asyncua and python-snap7 ("pip --user"):
# those are added back, after everything else.
if sys.flags.no_user_site:
    site.addsitedir(site.getusersitepackages())

BLOCK = re.compile(r'\s*(?:FUNCTION_BLOCK|ORGANIZATION_BLOCK|FUNCTION)\s+"([^"]+)"')
IN_MESSAGES = re.compile(r"(.+?) \((?:FB|OB|FC|DB)\d+\)")


def begin_lines(files):
    """block name -> (file, line number of its BEGIN); the first file that has a block wins."""
    found = {}
    for path in files:
        try:
            lines = Path(path).read_text(encoding="utf-8-sig", errors="replace").splitlines()
        except OSError:
            continue
        block = None
        for number, line in enumerate(lines, 1):
            if match := BLOCK.match(line):
                block = match[1]
            elif block and line.strip() == "BEGIN":
                found.setdefault(block, (str(path), number))
                block = None
    return found


def findings(messages, begins):
    """TIA's errors and warnings; its line numbers are counted from a block's BEGIN."""
    out, block = [], None
    for number, message in enumerate(messages):
        text, state = message.get("text", ""), str(message.get("state", "")).lower()
        if match := IN_MESSAGES.fullmatch(text):
            block = match[1]
            continue
        deeper = number + 1 < len(messages) and messages[number + 1].get("depth", 0) > message.get("depth", 0)
        if state not in ("error", "warning") or not text or deeper:  # "PLC_1", "Program blocks" are headings
            continue
        row = re.fullmatch(r"(\d+) (.+)", text, re.S)
        if row and block in begins:
            path, begin = begins[block]
            out.append({"file": path, "line": begin + int(row[1]), "severity": state, "message": row[2]})
        else:
            out.append({"file": None, "line": None, "severity": state,
                        "message": f"{block}: {text}" if block else text})
    # TIA closes a failed compile with "Compiling finished (...)": say that only if there is nothing else
    telling = [f for f in out if "Compiling finished (" not in f["message"]]
    return telling or out


def refused(text, path):
    """A source that TIA will not import: the row it names, if it names one."""
    row = re.search(r"\b(?:Row|Line)\s*:?\s*(\d+)", text, re.I)
    return {"file": str(path), "line": int(row[1]) if row else 1, "severity": "error", "message": text.strip()}


def for_import(path, folder):
    """A copy as TIA wants it. CRLF line ends: with LF alone, it reports every line one too low. A byte order
    mark: without one it reads UTF-8 in the PC's code page, and every name and comment that is not ASCII is lost."""
    copy = Path(folder) / path.name
    text = path.read_bytes().removeprefix(b"\xef\xbb\xbf")
    copy.write_bytes(b"\xef\xbb\xbf" + text.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    return copy


def sources_under(root):
    found = []
    for folder, directories, names in os.walk(root):
        directories[:] = sorted(d for d in directories if not d.startswith((".", "node_modules", "backups")))
        found += [Path(folder) / n for n in sorted(names) if n.lower().endswith(".scl")]
        if len(found) > 2000:
            break
    return found


def sources_of(root, device):
    """The .scl files a compile's messages may be about: the PLC's own first (two PLCs may both have a "Main")."""
    import project_sync
    try:
        folder = project_sync.Folder(root)
        own = folder.of(device) if device else folder.prefix
        first = sources_under(folder.root / own) + [f for r, f in folder.linked.items() if r.startswith(own) and f.suffix.lower() == ".scl"]
    except (OSError, ValueError):
        first = []
    return first + sources_under(root)


def run(arguments, say):
    """The result of one command."""
    import project_sync
    if arguments.command == "audit":
        from sclang.audit import audit
        return audit([arguments.root])
    if arguments.command == "project":  # plc-project.json: read, or made from the folders of tia-source
        from sclang import plcs
        if arguments.source:
            return project_sync.move_source(arguments.root, arguments.source)
        if arguments.forget:
            return project_sync.forget(arguments.root, arguments.forget)
        if arguments.propose:
            return plcs.propose(arguments.root)
        if arguments.libraries:
            return plcs.overview(arguments.root)
        change = (plcs.create(arguments.root, arguments.name) if arguments.create else
                  plcs.add_plc(arguments.root, arguments.add_plc) if arguments.add_plc else
                  plcs.add_library(arguments.root, arguments.add_library, arguments.plc, arguments.known) if arguments.add_library else
                  plcs.remove_library(arguments.root, arguments.remove_library, arguments.plc, arguments.everywhere) if arguments.remove_library else
                  plcs.set_library(arguments.root, arguments.library, json.loads(arguments.picks)) if arguments.library else
                  plcs.set_station(arguments.root, arguments.plc, arguments.tia) if arguments.tia else
                  plcs.set_port(arguments.root, arguments.plc, arguments.port) if arguments.port else
                  plcs.set_address(arguments.root, arguments.plc, arguments.address) if arguments.address else None)
        if change:
            project_sync.keep_default(arguments.root)
            return {**change, "written": True}
        if arguments.write:
            found, written = plcs.write(arguments.root)
        else:
            found, written = plcs.read(arguments.root) or plcs.detect(arguments.root), False
        return {**found, "written": written}
    if arguments.command == "preflight":
        found = project_sync.preflight(arguments.root, arguments.files, arguments.device)
        return {"errors": len(found), "findings": found}
    if arguments.command == "status":
        try:
            project_sync.keep_default(arguments.root)
        except OSError:  # a folder that cannot be written
            pass
        folder = project_sync.Folder(arguments.root)
        return {"synced": bool(folder.manifest["device"]), "fresh": folder.fresh(), "pulled": sorted({folder.plc_of(r) for r in folder.manifest["objects"]}), "changed": folder.changed(), "deleted": folder.deleted(), "conflicts": folder.conflicts()}
    if arguments.command == "settle":
        return {"settled": project_sync.settle_all(arguments.root, arguments.file, arguments.take, arguments.other, arguments.merged)}
    if arguments.command == "merge":
        return project_sync.merge_files(arguments.root, arguments.file, arguments.other)
    if arguments.command == "resolve":
        project_sync.Folder(arguments.root).resolve(arguments.file, arguments.take == "tia")
        return {"resolved": arguments.file}
    if arguments.command in ("interfaces", "scan"):
        url = os.environ.get("PLC_BRIDGE_URL", "").strip()
        if url:  # the network to scan is the TIA PC's: ask its bridge
            from bridge.client import HttpTia
            with HttpTia(url, keep_lease=True, lease=False) as tia:  # looking takes nobody's turn
                if arguments.command == "interfaces":
                    return {"interfaces": tia.plc_adapters()}
                return tia.plc_scan(arguments.interface)
        if os.name != "nt":
            raise ValueError("Scanning runs on the Windows PC with TIA Portal: set tiaScl.bridge to its bridge "
                             "(for example https://tia-pc.example.com) and log in once with python -m bridge login")
        from webmon import scan
        if arguments.command == "interfaces":
            return {"interfaces": scan.interfaces()}
        return scan.scan(arguments.interface)
    if arguments.command == "find-plcs":
        from bridge.client import HttpTia
        with HttpTia(os.environ["PLC_BRIDGE_URL"].strip(), keep_lease=True, lease=False) as tia:
            return find_plcs(tia)
    if arguments.command == "source-version":
        import source_version
        if arguments.source:
            softplc_package()
        if arguments.add:
            return {"added": source_version.add(arguments.root, arguments.device)}
        if arguments.refresh:
            return {"changed": source_version.refresh(arguments.root, arguments.device)}
        return source_version.check(arguments.root, arguments.device, arguments.source, arguments.wait)
    if arguments.command in ("opcua-auto", "s7-auto"):
        from bridge.client import HttpTia
        with HttpTia(os.environ["PLC_BRIDGE_URL"].strip(), keep_lease=True, lease=False) as tia:
            try:
                return tia.free_writes(arguments.command.partition("-")[0], arguments.switch == "on")
            except Exception as error:
                if "HTTP 404" in str(error):
                    raise ValueError("The bridge on the TIA PC is an older one that can't do this: update it there (scripts\\update.ps1) and start it again.") from error
                raise
    if arguments.command == "plc":
        if os.environ.get("PLC_BRIDGE_URL", "").strip():  # the simulators run on the TIA PC
            if arguments.action == "list":  # looking takes nobody's turn
                from bridge.client import HttpTia
                with HttpTia(os.environ["PLC_BRIDGE_URL"].strip(), keep_lease=True, lease=False) as tia:
                    return {"instances": tia.plc_instances()}
            from tia import bridge_session
            tia = bridge_session()
            try:
                return {"instances": tia.plcsim(arguments.action, arguments.name)}
            finally:
                tia.close()
        return {"instances": plcsim(arguments.action, arguments.name)}
    if arguments.command == "projects":
        from bridge.client import HttpTia
        from tia import bridge_url
        tia = HttpTia(bridge_url(), keep_lease=True, lease=False)
        try:
            return {"projects": tia.projects(), "bridge": os.environ.get("PLC_BRIDGE_URL", "")}
        finally:
            tia.close()
    if arguments.command == "stage":
        return project_sync.Folder(arguments.root).stage(arguments.file, arguments.overwrite, arguments.device)
    from tia import TiaError, session

    def there(tia=None):
        """The chosen PLC as the TIA project calls it."""
        root, device = getattr(arguments, "root", None), arguments.device
        if not root or not device:
            return device
        if tia is None:
            from sclang import plcs
            return plcs.station_of(root, device)
        return project_sync.station(tia, root, device, say)

    if arguments.command == "config":
        import tia_project
        return tia_project.capture(arguments.project, arguments.root, say)
    if arguments.command == "build":
        import tia_project
        return tia_project.build(arguments.root, arguments.into, say, arguments.device or (), arguments.copy_of)
    if arguments.command == "settings-pull":
        import tia_project
        return tia_project.pull_settings(arguments.project, arguments.root, there(), say)
    if arguments.command == "settings-push":
        import tia_project
        return tia_project.push_settings(arguments.project, arguments.root, there(), say)
    if arguments.command == "softplc":
        return softplc(arguments, say)
    if arguments.command == "tagtable":
        return tag_table(arguments)
    if arguments.command == "ladder":  # offline: the drawing of a LAD block, for the ladder view
        from sclang.ladder_draw import drawing
        return drawing(Path(arguments.file).read_bytes())
    if arguments.command == "roundtrip":
        import tia_project
        return tia_project.round_trip(arguments.project, arguments.work, say)
    if arguments.command == "enable":
        import tia_project
        return tia_project.apply_settings(arguments.project, list(tia_project.QUICK[arguments.what].items()),
                                          there(), say)
    if arguments.command == "settings-read":
        import tia_project
        return tia_project.read_panel(arguments.project, there(), say)
    if arguments.command == "settings-save":
        import tia_project
        wanted = json.loads(arguments.changes)
        return tia_project.save_panel(arguments.project, wanted["changes"], wanted["links"], there(), say)
    if arguments.command == "connection":
        import tia_project
        return tia_project.add_connection(arguments.project, arguments.partner, arguments.id, there(), say)
    if arguments.command == "checksum":
        import checksum
        found = []
        for project in filter(None, (arguments.project, arguments.against)):
            say(f"Reading {project}…")
            with session(project) as tia:
                found.append(tia.checksum(project, arguments.device) if hasattr(tia, "checksum")
                             else checksum.of_project(tia, say=say, only=arguments.device))
        return found[0] if len(found) == 1 else checksum.compare(*found)
    if arguments.command == "download":
        return download(arguments, say)
    if arguments.command == "upload":
        return upload(arguments, say)
    if arguments.command == "upload-into":
        return upload_into(arguments, say)
    if arguments.command == "plcdiff":
        from webmon import version
        say("Starting TIA Portal and opening the project…")
        with session(arguments.project) as tia:
            say(f"Comparing the project with the PLC at {arguments.address}…")
            differences, why = version.plc_differences(tia, arguments.address, device=there(tia))
        return {"address": arguments.address, "error": why, "differences": differences or []}
    if arguments.command in ("pull", "compare", "push"):
        project_sync.keep_default(arguments.root)
        found = []
        if arguments.command == "push" and not arguments.unchecked:
            say("Checking the files offline…")
            found = project_sync.preflight(arguments.root, arguments.files, arguments.device)
            if any("unknown" not in f for f in found):  # TIA was not opened
                return {"saved": False, "refused": True, "errors": len(found), "warnings": 0, "findings": found, "conflicts": [], "messages": []}
        say("Starting TIA Portal and opening the project…")
        with session(arguments.project) as tia:
            if arguments.command == "compare" and arguments.other:
                return project_sync.compare(tia, arguments.root, arguments.device, say, other=True)
            if arguments.command == "compare" and arguments.address:
                from webmon import version
                report = project_sync.compare(tia, arguments.root, arguments.device, say)
                say(f"Comparing the project with the PLC at {arguments.address}…")
                differences, why = version.plc_differences(tia, arguments.address, device=there(tia))
                report["rows"] = version.with_plc(report["rows"], differences)
                report["plc"] = {"address": arguments.address, "error": why,
                                 "differences": None if differences is None else len(differences)}
                return report
            if arguments.command != "push":
                if arguments.command == "pull" and not arguments.device:
                    return project_sync.pull_all(tia, arguments.root, say)
                return getattr(project_sync, arguments.command)(tia, arguments.root, arguments.device, say)
            import backups
            backup = backups.before
            if hasattr(tia, "download"):  # through the bridge: the project is on the TIA PC, so the backup is too
                backup = lambda project, say: backups.on_the_pc(tia, project, say)  # noqa: E731
            return project_sync.push(tia, arguments.root, arguments.files, arguments.project, say, backup,
                                     arguments.overwrite, arguments.device, found)
    files = [Path(arguments.file)] if arguments.command == "check" else []
    say("Starting TIA Portal and opening the project; nothing will be saved…")
    with tempfile.TemporaryDirectory() as work, session(arguments.project) as tia:
        plc = tia.plc(there(tia) or None)
        if files:
            say(f"Generating blocks from {files[0].name}…")
            try:
                plc.import_sources(for_import(files[0], work))
            except TiaError as error:
                found = [refused(str(error), files[0])]
                return {"errors": 1, "warnings": 0, "findings": found}
        hardware = getattr(arguments, "hardware", False)
        say("Compiling the hardware…" if hardware else "Compiling…")
        result = plc.compile(hardware=True) if hardware else plc.compile()
    others = sources_of(arguments.root, arguments.device) if arguments.root else []
    found = findings(result["messages"], begin_lines(files + others))
    return {"errors": result["errors"], "warnings": result["warnings"], "findings": found,
            "messages": result["messages"]}


def tag_table(arguments):
    """The editor's tag table page: read, check against the PLC's other tables, save as TIA's XML, import CSV
    or Excel, export CSV. Changes nothing but the file it is asked to save."""
    import project_sync
    import tagtable
    from sclang import addresses as sclang_addresses

    def others(path):
        """The rows of the other tag tables beside it (one PLC's tags folder)."""
        found = []
        for sibling in sorted(Path(path).parent.glob("*.xml")) if path else []:
            if Path(sibling).resolve() == Path(path).resolve():
                continue
            try:
                found += tagtable.read(sibling)[1]
            except (ValueError, OSError, Exception):  # noqa: BLE001 - not a tag table
                continue
        return found

    def rows_given():
        return json.loads(Path(arguments.rows).read_text(encoding="utf-8")) if arguments.rows else []

    if arguments.action == "import":
        tables = tagtable.import_file(arguments.source, arguments.sheet)
        return {"tables": [{"name": name or Path(arguments.source).stem, "rows": rows,
                            "findings": tagtable.check(rows)} for name, rows in tables.items()]}
    path = Path(arguments.file) if arguments.file else None
    unsaved = json.loads(Path(arguments.unsaved).read_text(encoding="utf-8")) if arguments.unsaved else None
    types = tagtable.udts(tagtable.udt_folder(path), unsaved) if path and arguments.action in ("read", "check", "save", "to-block") else {}

    def judged(rows):
        beside = others(path)
        return {"findings": tagtable.check(rows, beside, types), "spots": tagtable.spots(rows, beside, types)}

    if arguments.action == "read":
        name, rows = tagtable.read(path) if path and path.is_file() else (path.stem if path else "Tag table", [])
        return {"name": name, "rows": rows, **judged(rows), "types": tagtable.TAG_TYPES,
                "sizes": {t: sclang_addresses.TYPE_BITS[t.upper()] for t in tagtable.TAG_TYPES},
                "udts": [u for u in types.values()]}
    if arguments.action == "export":
        name, rows = tagtable.read(path)
        Path(arguments.to).write_text(tagtable.export_csv(name, rows), encoding="utf-8-sig")
        return {"written": arguments.to, "count": len(rows)}
    rows = tagtable.quoted(rows_given(), types) if arguments.action in ("save", "to-block") else rows_given()
    judgement = judged(rows)
    if arguments.action == "check":
        return judgement
    name = arguments.name or (tagtable.read(path)[0] if path.is_file() else path.stem)
    if project_sync.is_default(path.as_posix()):
        name = path.stem  # TIA does not let it be renamed
    made = tagtable.to_block(path, rows, arguments.tag) if arguments.action == "to-block" else None
    if made:
        rows = [r for r in rows if r.get("constant") or r["name"] != arguments.tag]
        judgement = judged(rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(tagtable.write(name, rows), encoding="utf-8", newline="\n")
    return {"saved": str(path), "name": name, "count": len(rows), "rows": rows, **({"block": str(made)} if made else {}), **judgement}


def softplc_package():
    """softplc lives beside the workbench (plc-coding/softplc), or where SOFTPLC_PATH says, or installed."""
    try:
        import softplc  # noqa: F401
        return
    except ImportError:
        pass
    for folder in (os.environ.get("SOFTPLC_PATH", ""), Path(__file__).resolve().parents[2] / "softplc"):
        if folder and (Path(folder) / "softplc" / "__init__.py").is_file():
            sys.path.append(str(folder))
            return
    raise ValueError("softplc not found: set SOFTPLC_PATH to the folder that holds the softplc package")


NOTHING_RUNS = ("no program cycle or cyclic OB in this folder: the blocks load, but nothing runs each cycle (was Main "
                "skipped by the pull? TIA exports no block that is not compiled)")


def softplc(arguments, say):
    """The project folder run on this machine: check (what loads, one cycle) or test scripts in simulated time."""
    softplc_package()
    if arguments.action in ("instances", "deploy", "load"):  # softplc/instance.py
        from softplc import instance
        if arguments.action == "instances":
            return instance.status(arguments.root, arguments.port)
        if arguments.action == "deploy":
            say("Compiling…")
            return instance.deploy(arguments.root, arguments.plc)
        return instance.load(arguments.root, arguments.plc)
    from softplc import compile as compiler, program, script
    from softplc.__main__ import _settings, profile
    from softplc.cpu import Cpu

    class Options:
        extension, cycle = None, None

    def fresh(**watch):
        loaded = program.load(arguments.root)
        extensions, cycle, obs = _settings(arguments.root, Options)
        if str(Path(arguments.root).resolve()) not in sys.path:
            sys.path.append(str(Path(arguments.root).resolve()))
        settings = program.settings_of(arguments.root)
        return loaded, Cpu(loaded, extensions=extensions, cycle_ms=cycle, obs=obs, cpu_type=settings.get("cpu"),
                           max_cycle_ms=settings.get("max_cycle_ms"), **watch)

    say("Compiling (offline)…")
    findings = compiler.check(arguments.root)
    errors = compiler.errors_of(findings)
    if errors:  # like a download after a failed compile: nothing runs
        if arguments.action != "check":
            raise ValueError(f"not compiled, {len(errors)} error(s): {compiler.line(errors[0], arguments.root)}")
        return {"blocks": [], "types": 0, "tags": 0, "problems": [], "cycle_ms": 0, "findings": findings,
                "obs": {"startup": [], "cycle": [], "cyclic": []}, "state": "not compiled",
                "reason": compiler.line(errors[0], arguments.root)}
    say("Loading the project folder…")
    loaded, cpu = fresh(sanitize=arguments.action != "profile", profile=arguments.action == "profile")
    schedule = cpu.obs()
    summary = {"blocks": sorted(b.name for b in loaded.blocks.values()), "types": len(loaded.types),
               "tags": len(loaded.tags), "problems": loaded.problems, "cycle_ms": cpu.cycle_ms, "findings": findings,
               "obs": {"startup": [b.name for b in schedule["startup"]], "cycle": [b.name for b in schedule["cycle"]],
                       "cyclic": [[b.name, ms] for b, ms in schedule["cyclic"]]}}
    if arguments.action == "check":
        cpu.start()
        cpu.cycle()
        if cpu.state == "RUN" and not schedule["cycle"] and not schedule["cyclic"]:
            loaded.problems.append(NOTHING_RUNS)
        return {**summary, "findings": findings + cpu.sanitizer.findings(), "state": cpu.state, "reason": cpu.reason}
    if arguments.action == "profile":  # softplc/profiler.py: over a test script, or a number of cycles
        if not arguments.scripts:
            say("Measuring…")
        script_text = Path(arguments.scripts[0]).read_text(encoding="utf-8") if arguments.scripts else None
        found = profile(cpu, arguments.cycles, script_text)
        return {"root": str(arguments.root), **found, "state": cpu.state, "reason": cpu.reason,
                "problems": [] if schedule["cycle"] or schedule["cyclic"] else [NOTHING_RUNS]}
    if arguments.backend == "cpp":
        try:
            return {**summary, "backend": "cpp", "scripts": _compiled_tests(fresh, arguments.scripts, say)}
        except CannotCompile as why:  # these run on Python, and the editor says so
            summary["fallback"] = f"C++ can't run this program ({str(why).splitlines()[0]})"
    results = []
    for path in arguments.scripts:
        say(f"Running {Path(path).name}…")
        loaded, cpu = fresh(sanitize=True)  # every script starts from a cold start
        cpu.start()
        try:
            found = script.run(cpu, Path(path).read_text(encoding="utf-8"))
        except ValueError as error:  # the script itself is wrong
            found = {"passed": False, "results": [], "error": str(error)}
        results.append({"script": str(Path(path).resolve()), **found, "state": cpu.state, "reason": cpu.reason,
                        "reports": cpu.sanitizer.findings()})
    return {**summary, "scripts": results}


class CannotCompile(Exception):
    pass


def _compiled_tests(fresh, paths, say):
    """The test scripts as one C++ program (softplc/cpp.py): fast, without the sanitizer."""
    from softplc import cpp
    from softplc.values import Fault, Unsupported
    say("Compiling to C++…")
    _, cpu = fresh()
    try:
        if cpu.meter:
            raise Unsupported("softplc.json names a CPU type, which needs Python")
        found = cpp.test(cpu, [(Path(path).name, Path(path).read_text(encoding="utf-8")) for path in paths])
    except (Unsupported, Fault, ValueError) as error:
        raise CannotCompile(str(error)) from None
    return [{"script": str(Path(path).resolve()), **result} for path, result in zip(paths, found)]


def plcsim(action, name):
    """The instances of PLCSIM Advanced after the action: [{name, state, addresses}]."""
    if action != "list" and not name:
        raise ValueError("name the PLCSIM instance")
    done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                           str(Path(__file__).with_name("plcsim.ps1")), action, *([name] if name else [])],
                          capture_output=True, text=True, timeout=60)
    if done.returncode and "IsEmpty" in done.stderr:
        raise ValueError(f"{name} is empty (IsEmpty): it holds no hardware and no program, so it cannot go to RUN. It needs a first load")
    if done.returncode:
        raise ValueError(done.stderr.strip() or "PLCSIM Advanced did not answer")
    found = json.loads(done.stdout or "[]")
    return found if isinstance(found, list) else [found]


# TIA asks this when a data block's structure changed: loading it sets its values back to their start values. Without an
# answer the whole download fails ("Download configuration '…DataBlockReinitialization' was unhandled")
REINITIALIZE = {"DataBlockReinitialization": "StopPlcAndReinitialize"}
FIRST_LOAD = {"ResetModule": "DeleteAll", "OverwriteSystemData": "Overwrite", **REINITIALIZE}  # nothing is left to keep


def download(arguments, say):
    """Compiles and downloads the saved project. Whoever calls this has asked the person."""
    from tia import session
    say("Starting TIA Portal…")
    with session(arguments.project) as tia:
        import project_sync
        root = getattr(arguments, "root", None)
        if root and arguments.device:
            arguments.device = project_sync.station(tia, root, arguments.device, say)

        def addresses(name):
            return project_sync.addresses(tia).get(name, [])
        if not arguments.device:  # never one of several PLCs unasked; the address that was chosen says which
            names = [p["name"] for p in tia.project_info()["plcs"]]
            there = [name for name in names if arguments.address and arguments.address in addresses(name)]
            if len(names) > 1 and len(there) == 1:
                arguments.device = there[0]
                say(f"{there[0]} has the address {arguments.address} in the TIA project")
            elif len(names) > 1:
                raise ValueError(f"Not downloaded: the project has several PLCs ({', '.join(names)}); choose one")
        plc = tia.plc(arguments.device)
        if arguments.address:  # TIA goes to the address in the project, whatever was chosen in the editor
            names = [p["name"] for p in tia.project_info()["plcs"]]
            name = arguments.device or names[0]
            if name not in names:
                raise ValueError(f"Not downloaded: the TIA project has no PLC {name}; it has: {', '.join(names)}")
            there = addresses(name)
            if arguments.address not in there:
                raise ValueError(f"Not downloaded: you chose the PLC at {arguments.address}, but {name} is at "
                                 f"{' and '.join(there) or 'no address'} in the TIA project, and that is where TIA would "
                                 f"send it. Choose the right PLC, or change its address in the project")
        # a PLC that never had a program, or another one's: TIA asks these before it clears it
        first = {"answers": FIRST_LOAD} if arguments.first_load else \
            {"answers": REINITIALIZE} if getattr(arguments, "reinitialize", False) else {}
        whole = arguments.hardware or arguments.first_load
        compiled, said = [], []
        for hardware in (True, False):
            say(f"Compiling the {'hardware' if hardware else 'software'}…")
            result = plc.compile(hardware=hardware)
            if result["errors"]:
                raise ValueError("Not downloaded, the project does not compile: "
                                 + "; ".join(m["text"] for m in result["messages"] if m["state"] == "Error")[:800])
            compiled += [f for f in findings(result["messages"], {})
                         if "Compiling finished (" not in f["message"] and f not in compiled]
            said += result["messages"]
        say("Downloading…")
        if hasattr(tia, "download"):  # through the bridge: PLCSIM goes ahead, a real PLC waits for a person at the PC
            device = arguments.device or tia.project_info()["plcs"][0]["name"]
            result = tia.download(device, arguments.interface, allow_stop=True, hardware=whole,
                                  changes=arguments.changes, trust_plc=arguments.trust_plc, **first,
                                  **({"target": arguments.target} if arguments.target else {}))
        else:
            result = plc.download("PN/IE", arguments.interface, confirm=True, target=arguments.target, allow_stop=True,
                                  hardware=whole, changes=arguments.changes, trust_plc=arguments.trust_plc, **first)
        return {"state": result["state"], "errors": result["errors"], "warnings": result["warnings"],
                "messages": result["messages"], "compiled": compiled, "said": said, "notes": str(getattr(tia, "notes", "") or "").splitlines()}


def upload(arguments, say):
    """A new project holding what the PLC at the address has. The PLC is only read."""
    from tia import session
    remote = bool(os.environ.get("PLC_BRIDGE_URL", "").strip())
    if remote:  # the project is made on the TIA PC, in the bridge's work folder
        into = "uploads"
    else:
        into = Path(arguments.into).resolve()
        into.mkdir(parents=True, exist_ok=True)
    name = "Upload_" + time.strftime("%Y%m%d_%H%M%S")
    say("Starting TIA Portal…")
    with session(None) as tia:
        project = tia.create_project(into, name)
        say(f"Uploading from {arguments.address}…")
        result = tia.upload(arguments.address, arguments.interface, trust_plc=arguments.trust_plc)
        if result and not result.get("errors"):
            if "PLCSIM" in arguments.interface.upper():  # without it this project cannot go back to the simulator
                tia.set_simulation(True)
            tia.save_project()
        return {"project": str(project), "state": result.get("state"), "errors": result.get("errors"),
                "messages": result.get("messages", [])}


def upload_into(arguments, say):
    """What the PLC holds, into a TIA project that exists. --look: an upload that was made (--uploaded) against the PLC
    of the project, nothing is written; without it, what was looked at is written (--only: these files of it): backup,
    compile, save.
    --station: the PLC as a new station of the project, hardware included. The PLC itself is only read."""
    import backups
    import project_sync
    from tia import session
    root = Path(arguments.root).resolve() / project_sync.STATE / project_sync.TRANSFER
    def backup(tia):
        return (lambda project, tell: backups.on_the_pc(tia, project, tell)) if hasattr(tia, "download") else backups.before
    if arguments.station:
        say("Starting TIA Portal and opening the project…")
        with session(arguments.project) as tia:
            before = [p["name"] for p in tia.project_info()["plcs"]]
            with backup(tia)(arguments.project, say) as guard:
                say(f"Uploading from {arguments.address}…")
                result = tia.upload(arguments.address, arguments.interface, trust_plc=arguments.trust_plc) or {}
                if not result.get("errors"):
                    guard.saving = True
                    tia.save_project()
                    guard.saved = True
            return {"project": arguments.project, "state": result.get("state"), "errors": result.get("errors"), "messages": result.get("messages", []),
                    "saved": guard.saved, "added": [p["name"] for p in tia.project_info()["plcs"] if p["name"] not in before]}
    if arguments.look:
        say("Reading the PLC of the TIA project…")
        with session(arguments.project) as tia:
            device = project_sync.transfer_look(tia, root, arguments.address, arguments.device, say)
        say("Reading the upload…")
        with session(arguments.uploaded) as tia:
            return {"device": device, "plan": project_sync.transfer_plan(tia, root, device, say)}
    say("Starting TIA Portal and opening the project…")
    taken = project_sync.transfer_take(root, arguments.only)
    with session(arguments.project) as tia:
        result = project_sync.push(tia, root, [], arguments.project, say, backup(tia), device=arguments.device)
    if result["saved"]:
        project_sync.transfer_done(root, taken)
    return {**result, "written": taken if result["saved"] else []}


def state_reader(client):
    """address -> {state, kind, instance?}: through the bridge without a lease, on the TIA PC by PLCSIM's list
    or an S7 state query. Read only."""
    def state_of(where):
        if client is not None:
            return client.plc_state(where)
        from bridge.plc import PlcService
        return PlcService().state(where)
    return state_of


def find_plcs(tia):
    """What the TIA PC sees, for a list to choose from: {"found": [{address, label}], "note"}. PLCSIM's instances, and what
    answers PROFINET's "who is there". Both only look. Without Npcap on that PC there is only the first."""
    from concurrent.futures import ThreadPoolExecutor
    found, notes = {}, []
    with ThreadPoolExecutor(2) as both:
        simulators, network = both.submit(tia.plc_instances), both.submit(tia.plc_scan)
    try:
        for one in simulators.result() or []:
            for address in one.get("addresses") or []:
                found[address] = f"PLCSIM {one.get('name', '')}, {one.get('state', '?')}"
    except Exception as error:
        notes.append(f"PLCSIM: {error}")
    try:
        for part in network.result() or []:
            if part.get("error"):
                notes.append(f"{part['interface'].get('name', 'an adapter')}: {part['error']}")
            for device in part.get("devices") or []:
                address = device.get("ip") or device.get("address")
                if address and address != "0.0.0.0" and address not in found:
                    found[address] = " ".join(str(v) for v in (device.get("name"), device.get("type") or device.get("vendor")) if v) or "a device"
    except Exception as error:
        notes.append(f"network: {error}")
    return {"found": [{"address": a, "label": label} for a, label in found.items()], "note": "; ".join(dict.fromkeys(notes))[:300]}


def monitor(address, every=3.0, stop=None, read=None, write=None):
    """For the editor's status panel and confirmations, until stdin closes. Prints one JSON line each:
    {"state": {...}} when the PLC's state changes (and every 15 s), {"approval": {...}} for a request that
    waits for a person, {"gone": {"id", "allowed"?, "by"?}} when it no longer waits (answered at the TIA PC, or timed
    out), {"answered": ...} or {"error": ...} for an answer. Reads lines: {"address": ip} to
    watch another PLC, {"answer": {"id", "allow", "scope", "code"}} to answer a request."""
    read = read or sys.stdin.readline
    write = write or (lambda message: print(json.dumps(message), flush=True))
    stop = stop or threading.Event()
    lock = threading.Lock()
    target = {"address": address}
    url = os.environ.get("PLC_BRIDGE_URL", "").strip()
    client = None
    if url:
        from bridge.client import HttpTia
        client = HttpTia(url, keep_lease=False, lease=False)  # status and approvals take no lease

    def say(message):
        with lock:
            write(message)

    state_of = state_reader(client)

    def states():
        last, sent = None, 0.0
        while not stop.is_set():
            where = target["address"]
            if where:
                try:
                    now = state_of(where)
                except Exception as error:
                    now = {"address": where, "state": "?", "error": str(error)[:200]}
                if now != last or time.monotonic() - sent > 15:
                    say({"state": now})
                    last, sent = now, time.monotonic()
            stop.wait(every)

    def approvals():
        seen = {}  # what waits, as last heard
        while client is not None and not stop.is_set():
            try:
                found = client.approvals(wait=0 if seen else 20)  # one that is open: its end must not wait for the next one
            except Exception as error:
                if "404" in str(error):
                    say({"approvals": "off"})
                    return
                for key in list(seen):  # the bridge is away: what it asked is no longer known to be open
                    if time.monotonic() - seen[key] > 60:
                        del seen[key]
                        say({"gone": {"id": key}})
                stop.wait(5)
                continue
            pending = {entry["id"]: entry for entry in found.get("pending", [])}
            decided = {entry["id"]: entry for entry in found.get("decided", [])}  # a bridge before 0.56 does not tell
            for key in [k for k in seen if k not in pending]:
                del seen[key]
                say({"gone": {"id": key, **{k: v for k, v in decided.get(key, {}).items() if k in ("allowed", "by")}}})
            for key, entry in pending.items():
                if key not in seen:
                    say({"approval": entry})
                seen[key] = time.monotonic()
            if pending:  # ask once a second whether it still waits
                stop.wait(1)

    threads = [threading.Thread(target=states, daemon=True), threading.Thread(target=approvals, daemon=True)]
    for thread in threads:
        thread.start()
    try:
        while not stop.is_set():
            line = read()
            if not line:
                break
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if "address" in message:
                target["address"] = message["address"] or None
            if "answer" in message and client is not None:
                answer = message["answer"]
                try:
                    said = client.answer(answer["id"], answer.get("allow"), answer.get("scope", "once"), answer.get("code"))
                    say({"answered": {"id": answer["id"], **said}})
                except Exception as error:
                    say({"error": str(error), "id": answer.get("id")})
    finally:
        stop.set()
    return 0


JOBS = ("settings-pull", "settings-push", "settings-read", "settings-save", "enable", "connection", "check", "compile", "compare", "pull", "push", "download", "upload", "upload-into", "plcdiff", "config", "build")


def web(project):
    """The web UI for as long as whoever started it is there."""
    from webmon import server
    import tia
    tia.shared = tia.shared_session(idle=float(os.environ.get("TIA_IDLE_SECONDS") or 180))
    server.JOB_TOKEN = os.environ.get("TIA_JOB_TOKEN", "")
    server.job_runner = lambda words, say: run(parser().parse_args(words), say) if words[0] in JOBS else None
    if not tia.bridge_url():  # a path on the bridge's PC stays as written
        project = project and str(Path(project).resolve())  # one spelling, so one entry in the recent list
    def leave():
        sys.stdin.buffer.read()
        try:
            tia.shared.release()
        finally:
            os._exit(0)

    threading.Thread(target=leave, daemon=True).start()
    sys.argv = ["webmon", "--port", "0", *(["--project", project] if project and os.path.exists(project) else [])]
    server.main()
    return 0


def parser():
    top = argparse.ArgumentParser(prog="vscode_bridge")
    commands = top.add_subparsers(dest="command", required=True)
    commands.add_parser("lsp")
    commands.add_parser("interfaces")
    commands.add_parser("projects")
    command = commands.add_parser("bridge-login")
    command.add_argument("--url", required=True)
    commands.add_parser("bridge-logout")
    commands.add_parser("bridge-activity")
    commands.add_parser("bridge-jobs").add_argument("--cancel", type=int)
    commands.add_parser("bridge-status")  # is the token set, does the bridge answer (PLC_BRIDGE_URL)
    commands.add_parser("scan").add_argument("--interface", required=True)
    commands.add_parser("find-plcs")  # what the bridge's PC sees: [{address, label}] (PLC_BRIDGE_URL)
    command = commands.add_parser("source-version", help="the checksum of a PLC's sources: of the files, as pushed, and as the PLC says")
    command.add_argument("--root", required=True)
    command.add_argument("--device")
    command.add_argument("--source", default="", help="where the PLC's values come from, as for watch")
    command.add_argument("--wait", type=float, default=0, help="seconds to go on asking a PLC that was just loaded")
    command.add_argument("--add", action="store_true", help="add the two blocks that hold it to the PLC's files")
    command.add_argument("--refresh", action="store_true", help="put the files' checksum into the block's file")
    for name in ("opcua-auto", "s7-auto"):  # this user's writes over it without a confirmation each
        commands.add_parser(name).add_argument("switch", choices=("on", "off"))
    command = commands.add_parser("plc")
    command.add_argument("action", choices=("list", "start", "stop", "restart"))
    command.add_argument("--name", default="")
    command = commands.add_parser("download")
    command.add_argument("--project", required=True)
    command.add_argument("--device")
    command.add_argument("--root")
    command.add_argument("--interface", required=True)
    command.add_argument("--target", default="1 X1")
    command.add_argument("--address", help="the PLC meant: refused when the project has it at another address")
    for name in ("changes", "hardware", "first-load", "trust-plc", "reinitialize"):  # first-load: hardware too, and the PLC is cleared
        command.add_argument("--" + name, action="store_true")
    command = commands.add_parser("plcdiff")
    command.add_argument("--project", required=True)
    command.add_argument("--root")
    command.add_argument("--device")
    command.add_argument("--address", required=True)
    command = commands.add_parser("config")
    command.add_argument("--project", required=True)
    command.add_argument("--root", required=True)
    for name in ("settings-pull", "settings-push"):
        command = commands.add_parser(name)
        command.add_argument("--project", required=True)
        command.add_argument("--root", required=True)
        command.add_argument("--device")
    command = commands.add_parser("preflight", help="what a push would be refused for, without TIA")
    command.add_argument("--root", required=True)
    command.add_argument("--device")
    command.add_argument("files", nargs="*")
    command = commands.add_parser("tagtable")
    command.add_argument("action", choices=("read", "check", "save", "import", "export", "to-block"))
    command.add_argument("--file", help="the tag table's .xml")
    command.add_argument("--rows", help="a JSON file with the rows (check, save)")
    command.add_argument("--name", help="the table's name (save; default: the one in the file, or the file's name)")
    command.add_argument("--source", help="a .csv or .xlsx (import)")
    command.add_argument("--tag", help="to-block: the tag of a PLC data type that becomes a data block")
    command.add_argument("--unsaved", help="a JSON file {path: text}: data types being edited, as they are in the editor")
    command.add_argument("--sheet")
    command.add_argument("--to", help="the .csv to write (export)")
    command = commands.add_parser("softplc")
    command.add_argument("action", choices=("check", "test", "serve", "instances", "deploy", "load", "profile"))
    command.add_argument("--cycles", type=int, default=200)
    command.add_argument("--sanitize", action="store_true")
    command.add_argument("--backend", choices=("python", "cpp"), default="python", help="what runs the program in test and serve")
    command.add_argument("--root", required=True)
    command.add_argument("--port", type=int, default=4841)
    command.add_argument("--plc")
    command.add_argument("--io", help="serve: softplc-io.json, transfer areas between simulated PLCs")
    command.add_argument("--control", action="store_true")
    command.add_argument("scripts", nargs="*")
    command = commands.add_parser("ladder")
    command.add_argument("--file", required=True)
    command = commands.add_parser("roundtrip")
    command.add_argument("--project", required=True)
    command.add_argument("--work", required=True)
    command = commands.add_parser("enable")
    command.add_argument("what", choices=("putget", "opcua"))
    command.add_argument("--root")
    command.add_argument("--project", required=True)
    command.add_argument("--device")
    for name in ("settings-read", "settings-save"):  # the settings page
        command = commands.add_parser(name)
        command.add_argument("--project", required=True)
        command.add_argument("--root")
        command.add_argument("--device")
    command.add_argument("--changes", required=True, help='JSON: {"changes": [[item, name, value]], "links": [[address, id]]}')
    command = commands.add_parser("connection", help="an S7 connection to an address, for the PLC's own PUT and GET")
    command.add_argument("partner")
    command.add_argument("--id", default="100", help="as the blocks have it, hexadecimal")
    command.add_argument("--root")
    command.add_argument("--project", required=True)
    command.add_argument("--device")
    command = commands.add_parser("checksum", help="one checksum per project and PLC; with --against, what differs")
    command.add_argument("--project", required=True)
    command.add_argument("--against", help="a second project")
    command.add_argument("--device", help="only this PLC")
    command = commands.add_parser("build")
    command.add_argument("--root", required=True)
    command.add_argument("--into", required=True)
    command.add_argument("--device", action="append", help="only this PLC (may be given again); default: all")
    command.add_argument("--copy-of", "--stations-from", metavar="PROJECT",
                         help="start from a copy of this project and put the files on top (it is only read)")
    command = commands.add_parser("upload")
    command.add_argument("--address", required=True)
    command.add_argument("--interface", required=True)
    command.add_argument("--into", required=True)
    command.add_argument("--trust-plc", action="store_true")
    command = commands.add_parser("upload-into", help="what a PLC holds, into a TIA project that exists")
    command.add_argument("--root", required=True)
    command.add_argument("--project", required=True)
    command.add_argument("--address", required=True)
    command.add_argument("--device", help="the PLC of that project; default: the one at the address")
    command.add_argument("--uploaded", help="with --look: the project that upload made")
    command.add_argument("--look", action="store_true", help="only say what would change")
    command.add_argument("--only", nargs="+", metavar="FILE", help="write only these objects of the look, by their file")
    command.add_argument("--station", action="store_true", help="as a new station, with its hardware")
    command.add_argument("--interface")
    command.add_argument("--trust-plc", action="store_true")
    commands.add_parser("web").add_argument("--project")
    commands.add_parser("monitor").add_argument("--address")
    command = commands.add_parser("watch")  # the monitor's values (plc_watch.py)
    command.add_argument("--write", action="store_true", help="a person may change a PLC's values here (the Monitor page)")
    command.add_argument("--source", required=True)
    command.add_argument("--root")
    for name in ("check", "compile"):
        command = commands.add_parser(name)
        command.add_argument("--project", required=True)
        command.add_argument("--device")
        command.add_argument("--root")
        if name == "check":
            command.add_argument("file")
        else:
            command.add_argument("--hardware", action="store_true", help="the device configuration instead of the program")
    commands.add_parser("status").add_argument("--root", required=True)
    command = commands.add_parser("project")  # the PLCs of the folder
    command.add_argument("--root", required=True)
    command.add_argument("--write", action="store_true")
    command.add_argument("--source", help="change the source folder, moving what is there")
    command.add_argument("--propose", action="store_true", help="what the project file of this folder could say")
    command.add_argument("--create", action="store_true", help="write it; with --name, for these new PLCs")
    command.add_argument("--name", action="append")
    command.add_argument("--add-plc", metavar="NAME")
    command.add_argument("--known", action="store_true", help="with --add-library: no PLC gets anything of it yet")
    command.add_argument("--everywhere", action="store_true", help="with --remove-library: off every list")
    command.add_argument("--libraries", action="store_true", help="the shared libraries, their blocks and which PLC imports what")
    command.add_argument("--library", metavar="LIBRARY", help="with --picks: which of its blocks each PLC gets")
    command.add_argument("--picks", metavar="JSON", help='{"<PLC>": ["<block>", ...]}')
    command.add_argument("--add-library", metavar="FOLDER", help="for every PLC, or with --plc for one")
    command.add_argument("--remove-library", metavar="REFERENCE", help="its files are not touched")
    command.add_argument("--address", help="the network address of --plc")
    command.add_argument("--port", type=int, help="the OPC UA port of --plc's simulation")
    command.add_argument("--forget", metavar="FOLDER", help="drop the sync record of a folder that is no PLC")
    command.add_argument("--tia", metavar="NAME", help="which PLC of the TIA project --plc is")
    command.add_argument("--plc")
    commands.add_parser("audit").add_argument("--root", required=True)
    command = commands.add_parser("resolve")
    command.add_argument("--root", required=True)
    command.add_argument("--take", choices=("mine", "tia"), required=True)
    command.add_argument("file")
    command = commands.add_parser("settle", help="one object of the last comparison: which side the file takes")
    command.add_argument("--root", required=True)
    command.add_argument("--take", choices=("mine", "tia", "merged", "delete"), required=True)
    command.add_argument("--merged", help="the file with the merged text")
    command.add_argument("--other", action="store_true", help="of the comparison with another project")
    command.add_argument("file", nargs="+", help="as the comparison names it")
    command = commands.add_parser("merge", help="the files of a three-way merge of one object")
    command.add_argument("--root", required=True)
    command.add_argument("--other", action="store_true")
    command.add_argument("file")
    command = commands.add_parser("stage")
    command.add_argument("--root", required=True)
    command.add_argument("--device")
    command.add_argument("--overwrite", action="store_true")
    command.add_argument("file")
    for name in ("pull", "compare", "push"):
        command = commands.add_parser(name)
        command.add_argument("--project", required=True)
        command.add_argument("--device")
        command.add_argument("--root", required=True)
        if name == "compare":
            command.add_argument("--other", action="store_true")  # not the project the folder is synced with
            command.add_argument("--address")  # of the PLC: adds how it stands against the project
        if name == "push":
            command.add_argument("--overwrite", action="store_true")
            command.add_argument("--unchecked", action="store_true", help="send although the offline check found errors")
            command.add_argument("files", nargs="*")
    return top


def main(argv):
    reader = parser()
    arguments, more = reader.parse_known_args(argv)
    # Python before 3.12.7 (Ubuntu 24.04's) leaves out the script names that come after an option
    if more and (not hasattr(arguments, "scripts") or any(word.startswith("-") for word in more)):
        reader.error(f"unrecognized arguments: {' '.join(more)}")
    if more:
        arguments.scripts = [*arguments.scripts, *more]
    if arguments.command == "lsp":
        from sclang.lsp import Server
        return Server(sys.stdin.buffer, sys.stdout.buffer).run()

    if arguments.command == "web":
        return web(arguments.project)
    if arguments.command == "monitor":
        return monitor(arguments.address)
    if arguments.command == "watch":
        import plc_watch
        try:
            softplc_package()
        except ValueError:
            pass  # only the names of the folder's variables need it
        return plc_watch.run(arguments.source, arguments.root, write=arguments.write)
    if arguments.command == "softplc" and arguments.action == "serve":
        softplc_package()
        from softplc.__main__ import main as softplc_main
        return softplc_main(["serve", arguments.root, "--port", str(arguments.port), *(["--control"] if arguments.control else []),
                             *(["--sanitize"] if arguments.sanitize else []),
                             *(["--backend", "cpp"] if arguments.backend == "cpp" else []),
                             *(["--io", arguments.io, "--plc", arguments.plc] if arguments.io and arguments.plc else [])])

    def emit(**message):
        print(json.dumps(message), flush=True)  # ASCII only, so no console code page can spoil it

    if arguments.command in ("bridge-login", "bridge-logout", "bridge-activity"):
        from bridge import __main__ as client
        url = os.environ.get("PLC_BRIDGE_URL", "")
        def signed_in():  # {"secret", "access_id", "access_secret"} as one line of standard input
            said = json.loads(sys.stdin.buffer.readline().decode("utf-8"))
            return client.connect(arguments.url, **{k: said.get(k) or "" for k in ("secret", "access_id", "access_secret")})
        try:
            emit(result={"ended": client.sign_out(url)} if arguments.command == "bridge-logout" else
                 client.activity(url) if arguments.command == "bridge-activity" else signed_in())
            return 0
        except (ValueError, OSError, client.credentials.CredentialsError) as error:
            emit(error=str(error))
            return 1

    if arguments.command == "bridge-jobs":
        from bridge.client import HttpTia
        from tia import TiaError
        try:
            client = HttpTia(os.environ.get("PLC_BRIDGE_URL", ""), keep_lease=False, lease=False)
            emit(result=client.jobs() if arguments.cancel is None else client.cancel_job(arguments.cancel))
            return 0
        except TiaError as error:
            if arguments.cancel is None and ("HTTP 404" in str(error) or "take the lease first" in str(error)):
                emit(result={"old": True, "jobs": []})  # a bridge from before the list
                return 0
            emit(error=str(error))
            return 1

    if arguments.command == "bridge-status":
        from bridge.__main__ import status
        from build_info import about
        emit(result={**status(os.environ.get("PLC_BRIDGE_URL", "")), "own": about()})
        return 0

    try:
        emit(result=run(arguments, lambda text: emit(log=text)))
    except Exception as error:
        text = str(error)
        if "already been opened" in text:
            text = ("The project is open somewhere else, probably in a TIA Portal window. Close it there "
                    "(after a crash TIA holds it for 2 minutes), then try again.\n" + text)
        emit(error=text)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
