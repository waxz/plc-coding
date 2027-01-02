#!/usr/bin/env python3
"""Builds the PLC Proof extension and installs it into the VS Code-family editors on this machine. Windows and Ubuntu:

    python3 scripts/install-extension.py            build tia-scl-<version>.vsix, with the tools and softplc inside, and install it; asks which editor
                                          when it finds more than one (Windows: py scripts\\install-extension.py)
    python3 scripts/install-extension.py --all      install into every editor found, without asking
    python3 scripts/install-extension.py --list     only show the editors found
    python3 scripts/install-extension.py --only antigravity-ide-server

Each step is logged to dist/install-extension.log.

Looked for, in this order:
- editor servers that a remote (SSH) window started on this machine, which run the extension here:
  ~/.antigravity-ide-server, ~/.antigravity-server, ~/.vscode-server, ~/.vscode-server-insiders,
  ~/.cursor-server, ~/.windsurf-server (the newest build of each, its bin/<name>-server);
- editor commands on the PATH: code, code-insiders, antigravity, antigravity-ide, cursor, windsurf,
  axcode; on Windows also the usual install folders under %LOCALAPPDATA%\\Programs.

The package has the Python tools and softplc inside, so the installed extension needs neither this
repository nor a setting. Run it again after changing the extension or the tools, then reload the editor
window ("Developer: Reload Window"). With --linked the extension uses this repository's tools instead.

The tools need asyncua (OPC UA) and python-snap7 (S7). Where the Python the extension runs lacks them,
they are installed into an environment of their own, ~/.plc-proof/venv (--no-libraries: only say so).
"""
import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

if sys.version_info < (3, 9):
    sys.exit("Python 3.9 or newer is needed")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "vscode"))
import steps  # noqa: E402
from steps import say  # noqa: E402
from package import build, keep_version, needed, next_version, tools  # noqa: E402

SERVERS = (".antigravity-ide-server", ".antigravity-server", ".vscode-server", ".vscode-server-insiders",
           ".cursor-server", ".windsurf-server")
COMMANDS = ("code", "code-insiders", "antigravity", "antigravity-ide", "cursor", "windsurf", "axcode")
WINDOWS_FOLDERS = (r"Programs\Microsoft VS Code\bin\code.cmd", r"Programs\Antigravity IDE\bin\antigravity-ide.cmd",
                   r"Programs\Antigravity\bin\antigravity.cmd", r"Programs\AX Code\bin\axcode.cmd",
                   r"Programs\cursor\resources\app\bin\cursor.cmd")


def server_binary(root):
    """The newest build's server binary of an editor server folder, or None."""
    builds = sorted((p for p in (root / "bin").glob("*") if p.is_dir()), key=lambda p: p.stat().st_mtime, reverse=True)
    for folder in builds:
        found = sorted((folder / "bin").glob("*-server")) + sorted((folder / "bin").glob("code-server*"))
        if found:
            return found[0]
    return None


def editors():
    """[(name, command)] of the editors found, servers first."""
    found, seen = [], set()
    home = Path.home()
    for name in SERVERS:
        binary = server_binary(home / name) if (home / name / "bin").is_dir() else None
        if binary:
            found.append((name.lstrip("."), [str(binary)]))
            seen.add(os.path.normcase(str(binary)))
    servers = [str(home / name) for name in SERVERS]
    for name in COMMANDS:
        command = shutil.which(name)
        # in a remote window's terminal, the PATH command is that same server's remote CLI: installed already
        if command and os.path.normcase(command) not in seen and not any(command.startswith(root + os.sep) for root in servers):
            found.append((name, [command]))
            seen.add(os.path.normcase(command))
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", ""))
        for relative in WINDOWS_FOLDERS:
            command = base / relative
            if command.is_file() and os.path.normcase(str(command)) not in seen:
                found.append((command.stem, [str(command)]))
                seen.add(os.path.normcase(str(command)))
    return found


ENVIRONMENT = Path.home() / ".plc-proof" / "venv"  # extension.js looks for it here


def has_libraries(python):
    try:
        # not "-I": the helpers see the user's packages too. From this folder, which holds none of the two.
        return subprocess.run([str(python), "-c", "import asyncua, snap7"], cwd=ROOT / "vscode", capture_output=True, timeout=60).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def libraries(install=True, linked=False, environment=ENVIRONMENT):
    """Makes sure the Python the extension will run has asyncua and python-snap7; says what it found or did."""
    inside = "Scripts/python.exe" if os.name == "nt" else "bin/python"
    mine, repository = environment / inside, ROOT / "workbench" / ".venv" / inside
    system = shutil.which("python" if os.name == "nt" else "python3") or sys.executable
    # as extension.js chooses: the tools' own environment (only with --linked), then this one, then the system's
    python = repository if linked and repository.is_file() else mine if mine.is_file() else system
    if has_libraries(python):
        return f"Python for the extension: {python}"
    by_hand = f"{python} -m pip install asyncua python-snap7"
    if not install:
        return f"note: the Python the extension runs lacks asyncua or python-snap7:  {by_hand}"
    if python != repository:
        python = mine
        try:
            if not mine.is_file() or subprocess.run([str(mine), "-m", "pip", "--version"], capture_output=True).returncode:
                # it sees the system's packages too, so nothing that worked before is lost
                subprocess.run([system, "-m", "venv", "--clear", "--system-site-packages", str(environment)], check=True, capture_output=True)
        except (OSError, subprocess.CalledProcessError):
            shutil.rmtree(environment, ignore_errors=True)
            return "note: no environment for asyncua and python-snap7: on Ubuntu run \"sudo apt install python3-venv\", then this again"
    say("installing asyncua and python-snap7 (downloaded from PyPI)...")
    code, said = steps.run([python, "-m", "pip", "install", "--disable-pip-version-check", "asyncua", "python-snap7"], "pip install")
    if code != 0 or not has_libraries(python):
        return f"note: asyncua and python-snap7 were not installed:  {by_hand}\n{said.strip()[-400:]}"
    return f"Python for the extension: {python} (asyncua and python-snap7 installed)"


def cpp_backend():
    """What softplc/build.py says of the C++ test backend on this machine. A hint: the extension installs without it."""
    code, said = steps.run([sys.executable, ROOT / "softplc" / "build.py", "--check-cpp"], "checking the C++ backend")
    lines = said.strip().splitlines()
    return lines[-1] if code in (0, 1, 2) and lines else "note: the C++ test backend was not checked (it needs Python 3.10 or newer)"


def show(found):
    for number, (name, command) in enumerate(found, 1):
        print(f"{number:3}  {name:26} {command[0]}")


def choose(found):
    """The editors the person picks by number or name; [] when they give up."""
    show(found)
    while True:
        try:
            answer = input("install into which? a number or name (several: 1,3), a = all, Enter = none: ")
        except (EOFError, KeyboardInterrupt):
            print()
            return []
        words = answer.replace(",", " ").split()
        if words == ["a"]:
            return found
        picked = []
        for word in words:
            matches = [e for i, e in enumerate(found, 1) if word in (str(i), e[0])]
            if not matches:
                print(f"no editor {word!r}")
                break
            picked += [e for e in matches if e not in picked]
        else:
            return picked


def holding(version):
    """The processes that run from the installed extension of this version. On Windows they keep its folder locked,
    and an editor that is to replace it waits for them."""
    if os.name != "nt":
        return []
    wanted = f"*\\extensions\\*tia-scl-{version}\\*"
    query = ("Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '" + wanted + "' -and $_.Name -notlike 'powershell*' -and "
             "$_.Name -notlike 'pwsh*' } | ForEach-Object { $_.ProcessId }")
    try:
        found = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", query], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [word for word in found.stdout.split() if word.isdigit()]


def install(command, vsix):
    version = Path(vsix).stem.rpartition("-")[2]
    busy = holding(version)
    if busy:
        say(f"  {len(busy)} processes run from the installed {version} (ids {', '.join(busy)}). If this waits, close the editor's "
            "windows (they end with them), then run this again")
    code, output = steps.run([*command, "--install-extension", vsix, "--force"], "installing", timeout=180, done_when="successfully installed")
    said = output.splitlines()
    # some servers (Antigravity) exit non-zero after a successful install, over an analytics service they lack
    ok = any("successfully installed" in line for line in said)
    if code is None and not ok:
        return ok, "the editor did not finish: close all its windows, then run this again"
    return ok, next((line for line in said if "successfully installed" in line or "rror" in line), said[-1] if said else "")


def there(command, version, name="local.tia-scl"):
    """What the editor itself says is installed: (whether it is this version, in words)."""
    code, output = steps.run([*command, "--list-extensions", "--show-versions"], "asking the editor", timeout=60)
    found = [line.strip().partition("@")[2] for line in output.splitlines() if line.strip().startswith(name + "@")]
    if not found:
        return None, "the editor does not say which version it has"
    return version in found, f"the editor has {', '.join(found)}"


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python3 scripts/install-extension.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("--list", action="store_true", help="only show the editors found")
    parser.add_argument("--only", action="append", default=[], help="install into this editor only (a name from --list)")
    parser.add_argument("--all", action="store_true", help="install into every editor found, without asking")
    parser.add_argument("--linked", action="store_true", help="the extension uses this repository's tools, nothing is packed")
    parser.add_argument("--no-libraries", action="store_true", help="install no Python libraries")
    arguments = parser.parse_args(argv)
    found = [(n, c) for n, c in editors() if not arguments.only or n in arguments.only]
    if not found:
        print("no editor found: install VS Code (or open a remote window once), or pass the editor's command on PATH")
        return 1
    if arguments.list:
        show(found)
        return 0
    if len(found) > 1 and not (arguments.only or arguments.all):
        if not sys.stdin.isatty():
            show(found)
            print("more than one editor: pass --only <name> or --all")
            return 1
        found = choose(found)
        if not found:
            print("nothing installed")
            return 1
    log = steps.log_to("install-extension.log")
    say(f"log: {log}")
    say("building the extension...")
    needs = needed()  # activation, with the login server of PLC_LOGIN_SERVER or of the last time
    version = next_version()
    vsix = build(needs=needs, version=version, **({} if arguments.linked else {"tools": "tools/workbench", "bundle": tools()}))
    keep_version(version, vsix)
    say(f"built {version}: {vsix}, " + (f"users log in at {needs['server']}" if needs else "without activation"))
    failures = 0
    for name, command in found:
        say(f"installing into {name}...")
        ok, line = install(command, vsix)
        failures += not ok
        say(f"{'installed' if ok else 'FAILED   '}  {name:26} {line.strip()[:120]}")
        if ok:
            right, said = there(command, version)
            failures += right is False
            say(f"{'verified ' if right else 'FAILED   ' if right is False else 'note     '}  {name:26} {said}")
    say("checking the Python libraries...")
    say(libraries(not arguments.no_libraries, arguments.linked))
    say("checking the C++ backend...")
    say(cpp_backend())
    say(f"then reload the editor window (Developer: Reload Window); TIA PC in the side bar then shows version {version}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
