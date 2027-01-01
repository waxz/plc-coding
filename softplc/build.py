#!/usr/bin/env python3
"""Sets up, tests and builds softplc. The same script on Windows and Ubuntu:

    python3 build.py                        environment (OPC UA, S7, Modbus), C++ compiler, all tests
    python3 build.py --no-tests             the environment only
    python3 build.py --native ../examples/motor [script.txt ...] [--no-tests]
                                            a project as a program of its own, in build/<system>/
    python3 build.py --check-cpp            only: does the C++ backend build and pass here? Nothing is installed.
                                            Exit 0 yes, 2 no compiler, 1 broken. The extension's build scripts ask this

Each system gets its own virtual environment in build/<system>/venv, so one checkout serves both (Windows and WSL).
The C++ compiler (for the native programs) is the CXX variable, else g++ or clang++, else Visual Studio's.
"""
import argparse
import os
import platform
import shutil
import subprocess
import sys
import venv
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "build" / platform.system().lower()
ADVICE = {"nt": "install the \"Desktop development with C++\" workload of Visual Studio (or its Build Tools)",
          "posix": "sudo apt install g++"}


def environment():
    """The virtual environment's Python, with softplc and what serve needs installed."""
    home = OUT / "venv"
    python = home / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file() or subprocess.run([str(python), "-m", "pip", "--version"], capture_output=True).returncode:
        try:
            venv.create(home, with_pip=True, clear=True)
        except (subprocess.CalledProcessError, OSError, SystemExit):
            shutil.rmtree(home, ignore_errors=True)
            sys.exit("no virtual environment: on Ubuntu run \"sudo apt install python3-venv\" first")
    subprocess.run([str(python), "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "-e", ".[opcua,s7,verify]"],
                   cwd=HERE, check=True)
    return python


def native(project, scripts):
    """Compiles a project (and its test scripts) into build/<system>/<name>."""
    sys.path.insert(0, str(HERE))
    from softplc import cpp, program
    from softplc.cpu import Cpu
    from softplc.values import Unsupported
    project = Path(project).resolve()
    try:
        cpu = Cpu(program.load(project), cycle_ms=program.settings_of(project).get("cycle_ms", 10),
                  obs=program.settings_of(project).get("obs", {}))
        source = cpp.translate(cpu, [(Path(path).name, Path(path).read_text(encoding="utf-8")) for path in scripts])
        work = OUT / "native" / project.name
        work.mkdir(parents=True, exist_ok=True)
        built = cpp.build(source, work)
    except (Unsupported, ValueError) as error:
        sys.exit(f"not built: {error}")
    target = OUT / (project.name + built.suffix)
    shutil.copy2(built, target)
    print(f"built {target}  (runs its test scripts; a number as argument also times that many cycles)")


def check_cpp():
    """Compiles the motor example and runs its test. 0 passed, 2 no compiler, 1 it doesn't work."""
    sys.path.insert(0, str(HERE))
    from softplc import cpp, program
    from softplc.cpu import Cpu
    from softplc.values import Unsupported
    try:
        compiler = cpp.compiler()[1]
    except Unsupported:
        print(f"C++ test backend: no compiler here ({ADVICE[os.name]})")
        return 2
    project = HERE.parent / "examples" / "motor"
    try:
        found = cpp.test(Cpu(program.load(project)), [("motor.txt", (project / "tests" / "motor.txt").read_text(encoding="utf-8"))])
        if not found[0]["passed"]:
            raise Unsupported("the motor example's test fails")
    except (Unsupported, OSError) as error:
        print(f"C++ test backend: BROKEN with {compiler}: {error}")
        return 1
    print(f"C++ test backend: ready ({compiler})")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--no-tests", action="store_true")
    parser.add_argument("--native", nargs="+", metavar=("PROJECT", "SCRIPT"), help="build this project as a program")
    parser.add_argument("--check-cpp", action="store_true", help="only check that the C++ backend works here")
    arguments = parser.parse_args()

    if sys.version_info < (3, 10):
        sys.exit("softplc needs Python 3.10 or newer")
    if arguments.check_cpp:
        sys.exit(check_cpp())
    python = environment()
    print(f"environment: {python}")

    sys.path.insert(0, str(HERE))
    from softplc import cpp
    from softplc.values import Unsupported
    try:
        print(f"C++ compiler: {cpp.compiler()[1]}")
    except Unsupported:
        if arguments.native:
            sys.exit(f"no C++ compiler: {ADVICE[os.name]}")
        print(f"C++ compiler: none; the native backend is not available ({ADVICE[os.name]})")

    if not arguments.no_tests:
        done = subprocess.run([str(python), "-m", "unittest", "discover", "-s", "tests"], cwd=HERE,
                              env=dict(os.environ, PYTHONUTF8="1"))
        if done.returncode:
            sys.exit("the tests failed")
    if arguments.native:
        native(arguments.native[0], arguments.native[1:])


if __name__ == "__main__":
    main()
