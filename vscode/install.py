"""Builds the PLC Proof extension and installs it into the VS Code-family editors on this machine.

    python vscode/install.py              build tia-scl-<version>.vsix and install it; asks which editor
                                          when it finds more than one
    python vscode/install.py --all        install into every editor found, without asking
    python vscode/install.py --list       only show the editors found
    python vscode/install.py --only antigravity-ide-server

./vscode/install.sh (Linux) and .\\vscode\\install.ps1 (Windows) find Python and run this.

Looked for, in this order:
- editor servers that a remote (SSH) window started on this machine, which run the extension here:
  ~/.antigravity-ide-server, ~/.antigravity-server, ~/.vscode-server, ~/.vscode-server-insiders,
  ~/.cursor-server, ~/.windsurf-server (the newest build of each, its bin/<name>-server);
- editor commands on the PATH: code, code-insiders, antigravity, antigravity-ide, cursor, windsurf,
  axcode; on Windows also the usual install folders under %LOCALAPPDATA%\\Programs.

The package remembers where the Python tools are (this repository), so the installed extension needs
no setting. Run it again after changing the extension or moving the repository, then reload the
editor window ("Developer: Reload Window").
"""
import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from package import build, needed  # noqa: E402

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


def missing_libraries():
    """The hint to print when the Python the extension will run has no asyncua (the monitor, softplc's OPC UA)."""
    tools = HERE.parent / "workbench"
    venv = tools / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    python = str(venv) if venv.is_file() else "python" if os.name == "nt" else "python3"  # as extension.js chooses
    try:
        # not "-I": the helpers see the user's packages too. From this folder, which holds no asyncua.
        found = subprocess.run([python, "-c", "import asyncua"], cwd=HERE, capture_output=True, timeout=60).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return "" if found else ("note: the monitor and softplc's OPC UA server need asyncua, which the extension's Python "
                             f"lacks:  {python} -m pip install asyncua")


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


def install(command, vsix):
    done = subprocess.run([*command, "--install-extension", str(vsix), "--force"],
                          capture_output=True, text=True, timeout=300)
    said = (done.stdout + done.stderr).splitlines()
    # some servers (Antigravity) exit non-zero after a successful install, over an analytics service they lack
    ok = any("successfully installed" in line for line in said)
    return ok, next((line for line in said if "successfully installed" in line or "rror" in line), said[-1] if said else "")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python vscode/install.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("--list", action="store_true", help="only show the editors found")
    parser.add_argument("--only", action="append", default=[], help="install into this editor only (a name from --list)")
    parser.add_argument("--all", action="store_true", help="install into every editor found, without asking")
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
    needs = needed()  # activation, with the login server of PLC_LOGIN_SERVER or of the last time
    vsix = build(needs=needs)
    print(f"built {vsix}, " + (f"users log in at {needs['server']}" if needs else "without activation"))
    failures = 0
    for name, command in found:
        ok, line = install(command, vsix)
        failures += not ok
        print(f"{'installed' if ok else 'FAILED   '}  {name:26} {line.strip()[:120]}")
    print("then reload the editor window (Developer: Reload Window)")
    hint = missing_libraries()
    if hint:
        print(hint)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
