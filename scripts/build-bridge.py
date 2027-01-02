#!/usr/bin/env python3
"""Builds the bridge's package for the TIA PC, and tries it: dist/plc-proof-bridge-<version>-windows.zip.

    py scripts\\build-bridge.py                  (Ubuntu: python3 scripts/build-bridge.py, without install.exe)

It holds the bridge, its setup window install.exe (made with the .NET SDK), and the same without a window: install-bridge.cmd.
tia.exe is compiled for it where TIA Portal V21 and the .NET SDK are: against Siemens' Openness libraries, which nobody
else may pass on. Elsewhere its source is packed, and the TIA PC compiles it, which then needs the .NET SDK.

Only files that git knows go in. Nothing is installed or started, and a running bridge stays as it is: installing is
scripts\\install-bridge.ps1. Logged to dist/build-bridge.log.
"""
import argparse
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "vscode"))
import steps  # noqa: E402
from package import LEFT_OUT  # noqa: E402
from steps import say  # noqa: E402

SETUP = "workbench/setup/Setup.csproj"  # install.exe, the bridge's setup window: it needs the .NET SDK, and nothing of TIA
BUILT = ("tia.exe", "tia.core.dll")
# What the bridge loads on the TIA PC, and nothing else of the tools. These three folders are whole: the editor compares
# their fingerprint (build_info.py) with its own. check-release.py runs the bridge's tests with what is packed.
BRIDGE = ["workbench/python/bridge", "workbench/python/tia", "workbench/python/netdiag",
          *(f"workbench/python/{name}" for name in (
              "build_info.py", "human_only.py", "backups.py", "vscode_bridge.py", "plcsim.ps1", "diagnose_tcp.ps1",
              "webmon/__init__.py", "webmon/cache.py", "webmon/scan.py",  # a project's signature, and the PROFINET scan
              "checksum.py", "project_sync.py", "tia_project.py", "s7_names.py", "tagtable.py")),  # checksums of projects
          *(f"workbench/python/sclang/{name}" for name in (
              "__init__.py", "addresses.py", "check.py", "flow.py", "ladder.py", "order.py", "organization.py", "parser.py",
              "plcs.py", "semantics.py", "symbols.py", "tia_rules.json", "writes.py", "xmltree.py")),
          "workbench/remote", "workbench/build-windows.ps1", "workbench/install.ps1", "scripts/start-bridge.ps1"]
TIA_SOURCE = ("workbench/src", "workbench/launcher", "workbench/OpennessCli.csproj")  # only where tia.exe is still to be compiled
# Windows refuses unsigned .ps1 files from the internet; these start them all the same, for this one run only
STARTERS = {"install-bridge.cmd": "install-bridge.ps1", "start-bridge.cmd": "scripts\\start-bridge.ps1"}
STARTER = r"""@echo off
rem Runs {script}. Its options can follow, as in PowerShell.
setlocal
if not exist "%~dp0{script}" (
  echo {script} is not beside this file: unpack the whole zip into a folder first.
  pause
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0{script}" %*
set code=%ERRORLEVEL%
rem opened with a double click: the window stays until it is read
echo "%CMDCMDLINE:"=%" | find /i "%~nx0" >nul && pause
exit /b %code%
"""
VERSION = json.loads((ROOT / "vscode" / "package.json").read_text(encoding="utf-8"))["version"]


def tracked(*folders):
    """{path from the repository: file} of what git knows there, without tests."""
    said = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z", "--", *folders], capture_output=True, check=True).stdout.decode("utf-8")
    found = {name: ROOT / name for name in said.split("\0") if name and not LEFT_OUT.search(name) and (ROOT / name).is_file()}
    if not found:
        raise SystemExit(f"git knows no files in {', '.join(folders)}")
    return found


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


def sdk():
    """Whether the .NET SDK is here."""
    try:
        return bool(subprocess.run(["dotnet", "--list-sdks"], capture_output=True, text=True).stdout.strip())
    except OSError:
        return False


def compile_tia():
    """tia.exe, in workbench/bin, where it can be compiled. The one that is installed on this PC stays as it is."""
    if not (openness() and sdk()):
        say(f"tia.exe is not compiled here ({'no .NET SDK' if openness() else 'no TIA Portal V21 with Openness'})")
        return
    say("compiling tia.exe...")
    code, said = steps.run(["dotnet", "build", ROOT / "workbench" / "OpennessCli.csproj", "-c", "Release", "-nologo", "-v:minimal"], "dotnet build")
    if code:
        sys.exit(f"tia.exe was not compiled:\n{said[-2000:]}")


def setup():
    """install.exe, compiled. None where there is no .NET SDK, except in CI."""
    if not sdk() and not os.environ.get("CI"):
        return None
    output = ROOT / "workbench" / "setup" / "bin" / "release"
    code, said = steps.run(["dotnet", "build", ROOT / SETUP, "-c", "Release", "-o", output, "-nologo", "-v:minimal", f"-p:Version={VERSION}"], "dotnet build")
    if code:
        sys.exit(f"install.exe was not compiled:\n{said[-2000:]}")
    return output / "install.exe"


def pack(folder):
    files, source = tracked(*BRIDGE), tracked(*TIA_SOURCE)
    gone = [name for name in BRIDGE if not any(f == name or f.startswith(name + "/") for f in files)]
    if gone:
        raise SystemExit(f"git does not know {', '.join(gone)}, which the bridge needs")
    files["install-bridge.ps1"] = ROOT / "scripts" / "install-bridge.ps1"
    output = ROOT / "workbench" / "bin" / "Release" / "net48"
    built = all((output / name).is_file() for name in BUILT)
    if built:
        newest = max(f.stat().st_mtime for name, f in source.items() if name.startswith("workbench/src/"))
        if (output / "tia.core.dll").stat().st_mtime < newest:
            raise SystemExit("tia.core.dll is older than its source: run workbench\\build-windows.ps1 first")
        files.update({f"workbench/bin/Release/net48/{name}": output / name for name in BUILT})
    else:
        files.update(source)
    window = setup()
    if window:
        files["install.exe"] = window
    target = folder / f"plc-proof-bridge-{VERSION}-windows.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as out:
        for name, file in sorted(files.items()):
            out.write(file, f"plc-proof-bridge/{name}")
        out.writestr("plc-proof-bridge/workbench/python/release.json", json.dumps({"version": VERSION}))
        for name, script in STARTERS.items():
            out.writestr(f"plc-proof-bridge/{name}", STARTER.replace("{script}", script).replace("\n", "\r\n"))
    say(f"{target.name}: {'with tia.exe' if built else 'without tia.exe: install-bridge.cmd compiles it on the TIA PC'}, "
        f"{'with install.exe' if window else 'WITHOUT install.exe: no .NET SDK here'}")
    return target


def main():
    argparse.ArgumentParser(description=__doc__.split("\n\n")[0]).parse_args()
    say(f"log: {steps.log_to('build-bridge.log')}")
    compile_tia()
    say("packing...")
    made = pack(ROOT / "dist")
    say("trying it, unpacked" + (": its window opens for a moment..." if os.name == "nt" else "..."))
    code, said = steps.run([sys.executable, ROOT / "scripts" / "check-release.py", made], "the packed bridge")
    if code:
        sys.exit(f"the packed bridge does not work:\n{said[-2000:]}")
    say(f"built {made}  ({made.stat().st_size // 1024} KB, unpacked and tried)")


if __name__ == "__main__":
    main()
