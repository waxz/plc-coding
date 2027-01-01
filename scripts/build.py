#!/usr/bin/env python3
"""Builds softplc, the VS Code extension and the bridge. The same on Windows and Ubuntu:

    python3 scripts/build.py                     all three
    python3 scripts/build.py softplc             only these: softplc, extension, bridge; several can be named
    python3 scripts/build.py softplc --tests     softplc's own tests too (minutes)
    python3 scripts/build.py extension --no-login-server         an extension without activation

softplc     its Python environment in softplc/build/<system>/venv, and a check of its C++ backend
extension   dist/plc-proof-<version>.vsix, with softplc and the Python tools inside. It is unpacked and tried: its softplc
            checks the motor example and, with a C++ compiler here, runs its test on the C++ backend
bridge      dist/plc-proof-bridge-<version>-windows.zip for the TIA PC. Where TIA Portal and the .NET SDK are, tia.exe is
            compiled for it; elsewhere the TIA PC compiles it. Unpacked, its server is tried

Nothing is installed or started. That is scripts/install.py for the extension and, on the TIA PC, scripts/update.ps1 or
workbench/build-windows.ps1 for the bridge. Each step is logged to dist/build.log. A release: scripts/release.py.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "vscode"))
import package  # noqa: E402
import release  # noqa: E402
import steps  # noqa: E402
from steps import say  # noqa: E402


def softplc(*words):
    code, said = steps.run([sys.executable, ROOT / "softplc" / "build.py", *words], "softplc's build", timeout=1800)
    for line in said.strip().splitlines()[-3:]:
        print(line, flush=True)
    return code


def build_softplc(tests):
    say("softplc: its environment" + (" and tests..." if tests else "..."))
    if softplc(*([] if tests else ["--no-tests"])):
        sys.exit("softplc's build failed: see dist/build.log")


def openness():
    """Where TIA Portal V21's Openness libraries are on this PC, or None."""
    if os.name != "nt":
        return None
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Siemens\Automation\_InstalledSW\TIAP21\Global", 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
            folder = Path(winreg.QueryValueEx(key, "Path")[0]) / "PublicAPI" / "V21" / "net48"
    except OSError:
        return None
    return folder if (folder / "Siemens.Engineering.Base.dll").is_file() else None


def build_bridge(output):
    """tia.exe where it can be compiled, then the package. What is installed on this PC stays as it is."""
    try:
        sdk = subprocess.run(["dotnet", "--list-sdks"], capture_output=True, text=True).stdout.strip()
    except OSError:
        sdk = ""
    if openness() and sdk:
        say("bridge: compiling tia.exe...")
        code, said = steps.run(["dotnet", "build", ROOT / "workbench" / "OpennessCli.csproj", "-c", "Release", "-nologo", "-v:minimal"], "dotnet build")
        if code:
            sys.exit(f"tia.exe was not compiled:\n{said[-2000:]}")
    else:
        say(f"bridge: tia.exe is not compiled here ({'no .NET SDK' if openness() else 'no TIA Portal V21 with Openness'})")
    say("bridge: packing...")
    made = release.bridge(output)
    say("trying the packed bridge" + (": its window opens for a moment..." if os.name == "nt" else "..."))
    code, said = steps.run([sys.executable, ROOT / "scripts" / "check-release.py", made], "the packed bridge")
    if code:
        sys.exit(f"the packed bridge does not work:\n{said[-2000:]}")
    return made


def tried(vsix, compiled):
    """The packed softplc, run from the unpacked package: nothing of the repository's code is used."""
    motor = ROOT / "examples" / "motor"
    with tempfile.TemporaryDirectory(prefix="plc-proof-") as folder:
        with zipfile.ZipFile(vsix) as packed:
            packed.extractall(folder)
        bridge = Path(folder) / "extension" / "tools" / "workbench" / "python" / "vscode_bridge.py"
        environment = {k: v for k, v in os.environ.items() if k not in ("SOFTPLC_PATH", "SCLANG_PATH", "PYTHONPATH")}
        environment["PYTHONDONTWRITEBYTECODE"] = "1"

        def run(*words):
            say(f"trying the packed softplc: {words[0]}...")
            done = subprocess.run([sys.executable, str(bridge), "softplc", *words], cwd=folder, env=environment,
                                  capture_output=True, encoding="utf-8", errors="replace", timeout=600)
            last = json.loads(done.stdout.strip().splitlines()[-1]) if done.stdout.strip() else {}
            if done.returncode or "result" not in last:
                raise SystemExit(f"the packed softplc does not work:\n{done.stdout[-600:]}{done.stderr[-600:]}")
            return last["result"]

        if run("check", "--root", str(motor))["state"] != "RUN":
            raise SystemExit("the packed softplc does not run the motor example")
        if compiled:
            if not run("test", "--root", str(motor), "--backend", "cpp", str(motor / "tests" / "motor.txt"))["scripts"][0]["passed"]:
                raise SystemExit("the packed C++ backend fails the motor example's test")


def build_extension(output, no_login_server):
    say("extension: checking the C++ backend...")
    code = softplc("--check-cpp")
    if code not in (0, 2):
        sys.exit("softplc's C++ backend does not work")
    # the server in the repository, whatever this machine used last
    say("extension: packing...")
    needs = None if no_login_server else package.activation(json.loads(package.SHIPPED.read_text(encoding="utf-8"))["server"])
    version = package.next_version()
    made = package.build(output, tools="tools/workbench", needs=needs, bundle=package.tools(), version=version)
    made = made.replace(output / made.name.replace("tia-scl-", "plc-proof-"))
    package.keep_version(version, made)
    tried(made, code == 0)
    return made


PARTS = ("softplc", "extension", "bridge")


def main():
    options = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    options.add_argument("parts", nargs="*", metavar="part", help="softplc, extension, bridge; all when left out")
    options.add_argument("--tests", action="store_true", help="run softplc's tests too")
    options.add_argument("--no-login-server", action="store_true", help="an extension without activation")
    given = options.parse_args()
    if wrong := [p for p in given.parts if p not in PARTS]:
        options.error(f"{wrong[0]}: not one of {', '.join(PARTS)}")
    wanted = [p for p in PARTS if p in (given.parts or PARTS)]
    if given.tests and "softplc" not in wanted:
        wanted.insert(0, "softplc")
    if sys.version_info < (3, 10):
        sys.exit("Python 3.10 or newer is needed")

    say(f"log: {steps.log_to('build.log')}")
    output = ROOT / "dist"
    output.mkdir(exist_ok=True)
    made = []
    if "softplc" in wanted:
        build_softplc(given.tests)
    if "extension" in wanted:
        made.append(build_extension(output, given.no_login_server))
    if "bridge" in wanted:
        made.append(build_bridge(output))
    for file in made:
        say(f"built {file}  ({file.stat().st_size // 1024} KB, unpacked and tried)")
    if not made:
        say("softplc is ready")


if __name__ == "__main__":
    main()
