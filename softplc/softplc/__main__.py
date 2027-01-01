"""softplc: run a PLC project folder on this machine, before it goes to TIA Portal.

    python -m softplc check  <folder>                     compile (offline), what loads, the OB schedule, one cycle
    python -m softplc test   <folder> <script.txt> ...    test scripts in simulated time (fast, repeatable)
    python -m softplc serve  <folder> [--port 4840]       real time, tags over OPC UA (as PLCSIM)
                             [--backend cpp]              the program compiled to C++ runs the cycles (native.py)
                             [--control]                  "stop" and "start" on stdin; ends when stdin closes
    python -m softplc profile <folder> [script.txt ...]   where the cycle goes: blocks, lines, variables, TCP (profiler.py)
                             [--cycles 200] [--json]
    python -m softplc native <folder> [script.txt ...]    compiled to C++ and run: much faster (cpp.py)
                             [--cycles N] [--keep-cpp FILE]
    python -m softplc scl    <block.xml>                  a LAD block as the SCL that runs

--sanitize also watches the run for what a CPU does not say: array indices, overflows, lost conversions, cut
strings, temporaries and outputs nothing wrote, buffers (sanitizer.py). Any report fails check and test.

Options: --cycle MS (the minimum cycle time, default 10), --extension module:Class (repeatable). --cpu TYPE runs as
on that CPU: cycle times, cycle monitoring (--max-cycle MS, default 150) and data work memory (timing.py). serve also
takes --s7-port 102 for S7 communication (PUT/GET, s7.py). softplc.json in the folder may give {"cycle_ms": 10,
"cpu": "1511", "max_cycle_ms": 150, "s7_port": 102, "extensions": [...], "obs": {"Name": {"kind": "cyclic", "every_ms": 50}}}.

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
    settings = program.settings_of(arguments.folder)
    if getattr(arguments, "backend", "python") == "cpp":
        from .native import NativeCpu
        return loaded, NativeCpu(loaded, extensions=extensions, cycle_ms=cycle, obs=obs, cpu_type=arguments.cpu or settings.get("cpu"))
    return loaded, Cpu(loaded, extensions=extensions, cycle_ms=cycle, obs=obs,
                       cpu_type=arguments.cpu or settings.get("cpu"), max_cycle_ms=arguments.max_cycle or settings.get("max_cycle_ms"),
                       sanitize=arguments.sanitize, profile=arguments.command == "profile")


def main(argv=None):
    from .timing import CPUS
    parser = argparse.ArgumentParser(prog="python -m softplc", description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "test", "serve", "profile"):
        command = commands.add_parser(name)
        command.add_argument("folder")
        command.add_argument("--cycle", type=float)
        command.add_argument("--extension", action="append")
        command.add_argument("--sanitize", action="store_true")
        command.add_argument("--cpu", help=f"run as on this CPU: {', '.join(CPUS)}")
        command.add_argument("--max-cycle", type=float, help="cycle monitoring time in ms, with --cpu")
        if name == "test":
            command.add_argument("scripts", nargs="+")
            command.add_argument("--json", action="store_true")
        if name == "profile":
            command.add_argument("scripts", nargs="*")
            command.add_argument("--cycles", type=int, default=200)
            command.add_argument("--json", action="store_true")
        if name == "serve":
            command.add_argument("--port", type=int, default=4840)
            command.add_argument("--host", default="127.0.0.1")
            command.add_argument("--control", action="store_true")
            command.add_argument("--backend", choices=("python", "cpp"), default="python",
                                 help="cpp: the program compiled to C++ runs the cycles (native.py); of the sanitizer, faults only")
            command.add_argument("--io", help="softplc-io.json: transfer areas to and from other simulated PLCs (exchange.py)")
            command.add_argument("--plc", help="this PLC's name in --io")
            command.add_argument("--s7-port", type=int, help="also serve S7 communication on this port (a CPU's is 102)")
    command = commands.add_parser("native")
    command.add_argument("folder")
    command.add_argument("scripts", nargs="*")
    command.add_argument("--cycle", type=float)
    command.add_argument("--cycles", type=int, default=0, help="also time this many cycles")
    command.add_argument("--keep-cpp", help="write the generated C++ here too")
    command.set_defaults(extension=None, sanitize=False, cpu=None, max_cycle=None)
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
    except ValueError as error:  # an unknown CPU type
        print(f"not run: {error}")
        return 1
    except Unsupported as error:  # a data type that is nowhere, two projects in one folder, ...
        print(f"not compiled: {error}")
        return 1


def profile(cpu, cycles, text=None):
    """Runs a test script, or this many cycles, on a CPU made with profile=True."""
    from . import script
    cpu.start()
    try:
        if text is None:
            for _ in range(cycles):
                cpu.cycle()
        else:
            script.run(cpu, text)
    finally:
        cpu.close()
    return cpu.profiler.result()


def _reports(cpu, folder, quiet=False):
    """What --sanitize found, said as the compiler's findings are."""
    from . import compile as compiler
    found = cpu.sanitizer.findings() if cpu.sanitizer else []
    for report in found if not quiet else ():
        print(compiler.line(report, folder))
    return found


def _timing(cpu):
    if cpu.meter:
        print(f"on a CPU {cpu.meter.type.name}: longest cycle at least {cpu.longest_cycle_ms:.3f} ms of {cpu.meter.max_cycle_ms:g} ms, "
              f"data blocks {cpu.data_bytes} of {cpu.meter.type.data_bytes} bytes")


def _run(arguments):
    from .values import Unsupported
    compiled = arguments.command == "serve" and arguments.backend == "cpp"
    if compiled:  # what C++ can't run (TCP, strings, a CPU type, no compiler) runs on Python, and that is said
        print("softplc: compiling to C++ (of the sanitizer's checks, only those that stop the CPU)", flush=True)
        try:
            loaded, cpu = _cpu(arguments)
            cpu.start()
        except Unsupported as error:
            print(f"BACKEND python: C++ can't run this program ({str(error).splitlines()[0]})", flush=True)
            arguments.backend, compiled = "python", False
    if not compiled:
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
        if not schedule["cycle"] and not schedule["cyclic"]:
            print("note: no program cycle or cyclic OB in this folder: the blocks load, but nothing runs each cycle")
        print(f"after one cycle: {cpu.state}{' - ' + cpu.reason if cpu.reason else ''}")
        _timing(cpu)
        return 0 if cpu.state == "RUN" and not loaded.problems and not _reports(cpu, arguments.folder) else 1
    if arguments.command == "native":
        from . import cpp
        if cpu.meter:
            raise Unsupported("a CPU type needs the interpreter: the C++ program runs at this PC's speed")
        scripts = [(path, Path(path).read_text(encoding="utf-8")) for path in arguments.scripts]
        code, said = cpp.run(cpu, scripts, arguments.cycles, arguments.keep_cpp)
        for number, path in enumerate(arguments.scripts):
            said = said.replace(f"script {number}:", f"{path}:", 1)
        print(said, end="")
        return code
    if arguments.command == "profile":
        from . import profiler, script
        for path in arguments.scripts or [None]:
            loaded, cpu = _cpu(arguments)
            found = profile(cpu, arguments.cycles, path and Path(path).read_text(encoding="utf-8"))
            print(json.dumps(found) if arguments.json else f"{path or ''}\n{profiler.text(found)}".strip())
            if cpu.state != "RUN":
                print(f"STOP: {cpu.reason}", file=sys.stderr)
                return 1
        return 0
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
            if not arguments.json:
                _timing(cpu)
            reports = _reports(cpu, arguments.folder, arguments.json)  # said for a failed script too: they are often why
            failed += not result["passed"] or bool(reports)
        return 1 if failed else 0
    from .opcua import Server
    if not compiled:
        cpu.start()
    if cpu.state != "RUN" and not arguments.control:
        print(f"STOP: {cpu.reason}", file=sys.stderr)
        return 1
    say = lambda text: print(text, flush=True)  # noqa: E731
    from . import program
    port = arguments.s7_port or program.settings_of(arguments.folder).get("s7_port")
    links = []
    try:
        if port:
            from .s7 import S7Server
            links.append(S7Server(cpu, arguments.host, int(port), say=say).start())
        if arguments.io:
            from .exchange import Exchange
            if not arguments.plc:
                raise RuntimeError("--io needs --plc, this PLC's name in it")
            links.append(Exchange(cpu, arguments.io, arguments.plc, say=say))
        server = Server(cpu, arguments.host, arguments.port, say=say, links=links).start()
    except (RuntimeError, OSError, ValueError) as error:
        for link in links:
            link.stop()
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
    said, reported, told = None, 0, 0.0
    try:
        while not closed.wait(0.1):
            if server.server and time.monotonic() - told > 2:
                told = time.monotonic()
                try:
                    print(f"STATUS {json.dumps(server.status())}", flush=True)
                except Exception as error:  # noqa: BLE001 - a status that can't be told must not end the CPU
                    print(f"softplc: no status: {error}", flush=True)
                    told = float("inf")
            if cpu.sanitizer and len(cpu.sanitizer.found) > reported:
                for report in list(cpu.sanitizer.found.values())[reported:]:
                    print(f"REPORT {json.dumps(report)}", flush=True)
                    reported += 1
            now = "RUN" if cpu.state == "RUN" else f"STOP {cpu.reason}"
            if now != said:
                said = now
                if cpu.state != "RUN" and cpu.fault:  # each time it stops, with the place
                    print(f"REPORT {json.dumps(cpu.fault)}", flush=True)
                print(f"STATE {now}", flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
