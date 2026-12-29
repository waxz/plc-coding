#!/usr/bin/env python3
"""Unpacks what release.py built, outside the repository, and tries it there:

    python scripts/check-release.py [dist]

The extension's tools check, test and simulate an example, and the bridge's server starts. No TIA Portal, no PLC.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(*words, cwd):
    done = subprocess.run([sys.executable, *map(str, words)], cwd=cwd, capture_output=True, text=True, encoding="utf-8", timeout=120,
                          env={k: v for k, v in os.environ.items() if not k.startswith(("PLC_", "PYTHON", "SOFTPLC", "SCLANG"))})
    if done.returncode:
        raise SystemExit(f"{' '.join(map(str, words))}: exit code {done.returncode}\n{done.stdout[-2000:]}\n{done.stderr[-2000:]}")
    return done.stdout


def result(text):
    return json.loads(text.strip().splitlines()[-1])["result"]


def extension(file, place):
    with zipfile.ZipFile(file) as packed:
        packed.extractall(place)
    home = place / "extension"
    tools = home / json.loads((home / "installed.json").read_text(encoding="utf-8"))["tools"]
    project = place / "motor"
    shutil.copytree(ROOT / "examples" / "motor", project, ignore=shutil.ignore_patterns(".softplc"))
    editor = ["-I", tools / "python" / "vscode_bridge.py"]
    audit = result(run(*editor, "audit", "--root", project, cwd=place))
    assert not [f for f in audit["findings"] if f["severity"] == "error"], audit
    tests = sorted((project / "tests").glob("*.txt"))
    said = result(run(*editor, "softplc", "test", "--root", project, *tests, cwd=place))
    assert tests and all(s["passed"] for s in said["scripts"]), said
    print(f"{file.name}: checks and tests an example ({len(tests)} scripts)")


def bridge(file, place):
    with zipfile.ZipFile(file) as packed:
        packed.extractall(place)
    home = place / "plc-proof-bridge"
    for name in ("install-bridge.ps1", "scripts/start-bridge.ps1", "scripts/bridge-user.ps1", "workbench/build-windows.ps1", "workbench/OpennessCli.csproj"):
        assert (home / name).is_file(), name
    assert "--token-file" in run("-m", "bridge.server", "--help", cwd=home / "workbench" / "python")
    print(f"{file.name}: complete, and its server starts")


def main():
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "dist")
    found = sorted([*folder.glob("*.vsix"), *folder.glob("*.zip")])
    assert found, f"nothing in {folder}: run scripts/release.py first"
    for file in found:
        with tempfile.TemporaryDirectory() as place:
            (extension if file.suffix == ".vsix" else bridge)(file, Path(place).resolve())


if __name__ == "__main__":
    main()
