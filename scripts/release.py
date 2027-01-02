#!/usr/bin/env python3
"""Builds the files of a release into dist/:

    python scripts/release.py                 everything
    python scripts/release.py extension [--platform linux-x64 | win32-x64]
    python scripts/release.py bridge

plc-proof-<version>-linux-x64.vsix, plc-proof-<version>-win32-x64.vsix
    The VS Code extension with its Python tools inside: no repository needed beside it, only Python 3.9 or newer.
plc-proof-bridge-<version>-windows.zip
    The bridge for the TIA PC, with its setup window install.exe, and the same without a window: install-bridge.cmd.
    tia.exe is in it only when it was built on this machine
    (workbench\\build-windows.ps1, on a PC with TIA Portal): it is compiled against Siemens' Openness libraries, which
    nobody else may pass on. Without it, install-bridge.cmd compiles it on the TIA PC, which then needs the .NET SDK.
SHA256SUMS.txt

Only files that git knows go in. .github/workflows/release.yml runs this for every push, and publishes a release for a tag.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "vscode"))
import package  # noqa: E402
from package import LEFT_OUT  # noqa: E402

PLATFORMS = ("linux-x64", "win32-x64")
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


def check_cpp():
    """The extension's C++ test backend compiles the user's program on their machine, so nothing of it is built into
    the package: it is checked here instead. Without a compiler on this machine that is said, not an error."""
    done = subprocess.run([sys.executable, str(ROOT / "softplc" / "build.py"), "--check-cpp"])
    if done.returncode not in (0, 2):
        raise SystemExit("the extension is not built: its C++ test backend does not work")


def extension(platform, folder, needs):
    """The .vsix with the tools inside: tools/workbench and tools/softplc, beside each other as in the repository."""
    bundle = {f"tools/{name}": file for name, file in tracked("workbench/python", "workbench/library", "softplc/softplc").items()}
    made = package.build(folder, tools="tools/workbench", needs=needs, bundle=bundle, platform=platform)
    return made.replace(folder / f"plc-proof-{VERSION}-{platform}.vsix")


def setup():
    """install.exe, compiled. None where there is no .NET SDK, except in CI."""
    try:
        there = subprocess.run(["dotnet", "--list-sdks"], capture_output=True, text=True).stdout.strip()
    except OSError:
        there = ""
    if not there and not os.environ.get("CI"):
        return None
    output = ROOT / "workbench" / "setup" / "bin" / "release"
    subprocess.run(["dotnet", "build", str(ROOT / SETUP), "-c", "Release", "-o", str(output), "-nologo", "-v:minimal", f"-p:Version={VERSION}"], check=True)
    return output / "install.exe"


def bridge(folder):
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
    print(f"{target.name}: {'with tia.exe' if built else 'without tia.exe: install-bridge.cmd compiles it on the TIA PC'}, "
          f"{'with install.exe' if window else 'WITHOUT install.exe: no .NET SDK here'}")
    return target


def main():
    options = argparse.ArgumentParser(description="Builds the files of a release into dist/.")
    options.add_argument("what", nargs="?", choices=("extension", "bridge", "all"), default="all")
    options.add_argument("--platform", choices=PLATFORMS, action="append", help="of the extension; both when left out")
    options.add_argument("--no-login-server", action="store_true", help="an extension without activation")
    options.add_argument("--output", type=Path, default=ROOT / "dist")
    given = options.parse_args()
    given.output.mkdir(parents=True, exist_ok=True)
    made = []
    if given.what != "bridge":
        check_cpp()
        # the server that is in the repository, whatever this machine used last
        needs = None if given.no_login_server else package.activation(json.loads(package.SHIPPED.read_text(encoding="utf-8"))["server"])
        made += [extension(platform, given.output, needs) for platform in given.platform or PLATFORMS]
    if given.what != "extension":
        made.append(bridge(given.output))
    sums = "".join(f"{hashlib.sha256(file.read_bytes()).hexdigest()}  {file.name}\n" for file in made)
    (given.output / "SHA256SUMS.txt").write_text(sums, encoding="ascii", newline="\n")
    for file in made:
        print(f"{file}  {file.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
