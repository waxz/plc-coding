#!/usr/bin/env python3
"""Builds softplc with the SCL language server and installs it for use without an editor. Windows and Ubuntu:

    python3 scripts/install-softplc.py                  into ~/.plc-proof/softplc  (Windows: py scripts\\install-softplc.py)
    python3 scripts/install-softplc.py --into FOLDER    into an environment in another folder

The folder is a Python environment of its own, with the commands softplc and scl-lsp. The libraries for OPC UA and S7
(asyncua, python-snap7) are downloaded from PyPI; --no-libraries leaves them out: only serve needs them, and PUT/GET.
The VS Code extension has softplc inside and does not need this. Run it again to update.
Logged to dist/install-softplc.log.
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "vscode"))
import steps  # noqa: E402
from steps import say  # noqa: E402


def main():
    options = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    options.add_argument("--into", type=Path, default=Path.home() / ".plc-proof" / "softplc", help="the environment's folder")
    options.add_argument("--no-libraries", action="store_true", help="without asyncua and python-snap7")
    given = options.parse_args()
    home = given.into.resolve()
    if home.exists() and any(home.iterdir()) and not (home / "pyvenv.cfg").is_file():
        sys.exit(f"{home} holds something else: choose another folder")
    if subprocess.run([sys.executable, str(ROOT / "scripts" / "build-softplc.py")]).returncode:
        sys.exit("softplc was not built, so nothing is installed")
    version = json.loads((ROOT / "vscode" / "package.json").read_text(encoding="utf-8"))["version"]
    wheel = ROOT / "dist" / f"softplc-{version}-py3-none-any.whl"
    say(f"log: {steps.log_to('install-softplc.log')}")
    programs, end = (home / "Scripts", ".exe") if os.name == "nt" else (home / "bin", "")
    python = programs / f"python{end}"
    if not python.is_file() or subprocess.run([str(python), "-m", "pip", "--version"], capture_output=True).returncode:
        say(f"making the environment {home}...")
        code, said = steps.run([sys.executable, "-m", "venv", home], "the environment")
        if code:
            sys.exit(f"no environment; on Ubuntu run \"sudo apt install python3-venv\" first\n{said[-600:]}")
    say(f"installing {wheel.name}" + ("..." if given.no_libraries else ", asyncua and python-snap7 (downloaded from PyPI)..."))
    pip = [python, "-m", "pip", "install", "--disable-pip-version-check"]
    # the same version may hold other files than the last time: the wheel always, its libraries only where they are missing
    for words in ([*pip, "--force-reinstall", "--no-deps", wheel], [] if given.no_libraries else [*pip, f"{wheel}[opcua,s7]"]):
        code, said = steps.run(words, "pip install") if words else (0, "")
        if code:
            sys.exit(f"not installed:\n{said[-1000:]}")
    code, said = steps.run([programs / f"softplc{end}", "--help"], "softplc")
    if code or not (programs / f"scl-lsp{end}").is_file():
        sys.exit(f"installed, but it does not start:\n{said[-1000:]}")
    say(f"installed softplc {version}:\n  {programs / f'softplc{end}'} check <project folder>\n  {programs / f'scl-lsp{end}'}      the language server, for an editor to start")


if __name__ == "__main__":
    main()
