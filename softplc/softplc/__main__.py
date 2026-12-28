"""softplc: run a PLC project folder on this machine, before it goes to TIA Portal.

    python -m softplc check  <folder>                     compile (offline), what loads, the OB schedule, one cycle
    python -m softplc test   <folder> <script.txt> ...    test scripts in simulated time (fast, repeatable)
    python -m softplc serve  <folder> [--port 4840]       real time, tags over OPC UA (as PLCSIM)
                             [--control]                  "stop" and "start" on stdin; ends when stdin closes
    python -m softplc scl    <block.xml>                  a LAD block as the SCL that runs

Options: --cycle MS (default 10), --extension module:Class (repeatable). softplc.json in the folder may
give {"cycle_ms": 10, "extensions": [...], "obs": {"Name": {"kind": "cyclic", "every_ms": 50}}}.

What a run here shows is a first check only: the program as this runner understands it. PLCSIM (and the
TIA compile) remain the check before a real PLC.
"""
import argparse
import json
import sys
import time
from pathlib import Path


def _settings(folder, arguments):
    from .program import settings_of
    settings = settings_of(folder) if Path(folder).is_dir() else {}
    extensions = list(settings.get("extensions", [])) + list(arguments.extension or [])
    cycle = arguments.cycle or settings.get("cycle_ms", 10)
    return extensions, cycle, settings.get("obs", {})


def _home(folder):
    path = Path(folder) / "softplc.json"
    return json.loads(path.read_text(encoding="utf-8")).get("home") if path.is_file() else None


def _cpu(arguments):
    from . import program
    from .cpu import Cpu
    if str(Path(arguments.folder).resolve()) not in sys.path:
        sys.path.append(str(Path(arguments.folder).resolve()))  # extensions kept in the project folder
    home = _home(arguments.folder)
    if home and home not in sys.path:
        sys.path.append(home)  # a snapshot (instance.py): its extensions stay in the PLC's folder
    loaded = program.load(arguments.folder)
    extensions, cycle, obs = _settings(arguments.folder, arguments)
    return loaded, Cpu(loaded, extensions=extensions, cycle_ms=cycle, obs=obs)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m softplc", description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "test", "serve"):
        command = commands.add_parser(name)
        command.add_argument("folder")
        command.add_argument("--cycle", type=float)
        command.add_argument("--extension", action="append")
        if name == "test":
            command.add_argument("scripts", nargs="+")
            command.add_argument("--json", action="store_true")
        if name == "serve":
            command.add_argument("--port", type=int, default=4840)
            command.add_argument("--host", default="127.0.0.1")
            command.add_argument("--control", action="store_true")
    command = commands.add_parser("scl")
    command.add_argument("files", nargs="+")
    arguments = parser.parse_args(argv)

    if arguments.command == "scl":
        from sclang.lad2scl import main as show
        return show(arguments.files)
    from . import compile as compiler
    from .values import Unsupported
    try:
        findings = compiler.check(arguments.folder)
        errors = compiler.errors_of(findings)
        for found in findings:
            print(compiler.line(found, arguments.folder))
        if errors:
            print(f"not compiled: {len(errors)} error{'s' if len(errors) > 1 else ''}; nothing was run")
            return 1
        return _run(arguments)
    except Unsupported as error:  # a data type that is nowhere, two projects in one folder, ...
        print(f"not compiled: {error}")
        return 1


def _run(arguments):
    loaded, cpu = _cpu(arguments)
    if arguments.command == "check":
        schedule = cpu.obs()
        print(f"blocks: {', '.join(sorted(b.name for b in loaded.blocks.values()))}")
        print(f"types: {len(loaded.types)}, tags: {len(loaded.tags)}, extensions: {len(cpu.extensions)}")
        print(f"startup: {[b.name for b in schedule['startup']]}, cycle: {[b.name for b in schedule['cycle']]}, "
              f"cyclic: {[(b.name, ms) for b, ms in schedule['cyclic']]}")
        for problem in loaded.problems:
            print(f"refused: {problem}")
        cpu.start()
        cpu.cycle()
        print(f"after one cycle: {cpu.state}{' - ' + cpu.reason if cpu.reason else ''}")
        return 0 if cpu.state == "RUN" and not loaded.problems else 1
    if arguments.command == "test":
        from . import script
        failed = 0
        for path in arguments.scripts:
            loaded, cpu = _cpu(arguments)  # each script starts from a fresh CPU
            cpu.start()
            result = script.run(cpu, Path(path).read_text(encoding="utf-8"))
            if arguments.json:
                print(json.dumps({"script": path, **result}))
            else:
                for step in result["results"]:
                    mark = "ok  " if step.get("ok") else "FAIL"
                    extra = f"  (read {step['read']!r})" if "read" in step and not step.get("ok") else ""
                    extra += f"  {step['error']}" if step.get("error") else ""
                    print(f"{mark} {step['line']:>3}  {step['text']}{extra}")
                print(f"{path}: {'passed' if result['passed'] else 'FAILED'}, "
                      f"{result['simulated_s']:.2f} s simulated in {result['wall_s']:.3f} s, {result['cycles']} cycles")
            failed += not result["passed"]
        return 1 if failed else 0
    from .opcua import Server
    cpu.start()
    if cpu.state != "RUN" and not arguments.control:
        print(f"STOP: {cpu.reason}", file=sys.stderr)
        return 1
    try:
        server = Server(cpu, arguments.host, arguments.port, say=lambda text: print(text, flush=True)).start()
    except (RuntimeError, OSError) as error:
        print(f"STOP: {error}", flush=True)
        return 1
    if arguments.control:
        return _controlled(cpu, server)
    try:
        while True:
            time.sleep(1)
            if cpu.state != "RUN":
                print(f"STOP: {cpu.reason}", flush=True)
                break
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
    return 0


def _controlled(cpu, server):
    """Runs until stdin closes. A CPU in STOP stays reachable; "start" and "stop" change it. Each change is
    said as "STATE RUN" or "STATE STOP <why>"."""
    import threading
    closed = threading.Event()

    def listen():
        for line in sys.stdin:
            if line.strip() in ("start", "stop"):
                server.asked = line.strip()
        closed.set()

    threading.Thread(target=listen, daemon=True).start()
    said = None
    try:
        while not closed.wait(0.1):
            now = "RUN" if cpu.state == "RUN" else f"STOP {cpu.reason}"
            if now != said:
                said = now
                print(f"STATE {now}", flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
