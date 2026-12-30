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
    for name in ("install-bridge.cmd", "start-bridge.cmd", "bridge-user.cmd", "install-bridge.ps1", "scripts/start-bridge.ps1", "scripts/bridge-user.ps1", "workbench/build-windows.ps1", "workbench/OpennessCli.csproj"):
        assert (home / name).is_file(), name
    assert "--token-file" in run("-m", "bridge.server", "--help", cwd=home / "workbench" / "python")
    if os.name == "nt":
        window(home, place)
    if os.name == "nt":  # as on a PC that runs signed scripts only: refused by itself, started by the .cmd
        strict = {**os.environ, "PSExecutionPolicyPreference": "AllSigned"}
        start = lambda *command: subprocess.run(command, capture_output=True, text=True, errors="replace", env=strict, cwd=home, stdin=subprocess.DEVNULL, timeout=120)
        refused = start("powershell", "-NoProfile", "-File", "install-bridge.ps1")
        assert "digitally signed" in " ".join(refused.stderr.split()), refused
        started = start("cmd", "/c", "install-bridge.cmd", "-TiaVersion", "20")  # an option reaches the script
        said = " ".join((started.stdout + started.stderr).split())
        assert started.returncode and "TIA Portal V20 is not installed" in said, started  # it ran, and this PC has no TIA Portal
        users = start("cmd", "/c", "bridge-user.cmd", "list")
        assert "digitally signed" not in " ".join((users.stdout + users.stderr).split()), users
    print(f"{file.name}: complete, and its server starts")


def window(home, place):
    """install.exe: it opens, and its key, codes and QR code are what bridge/totp.py and a reader take."""
    sys.path.insert(0, str(home / "workbench" / "python"))
    from bridge import totp
    report = place / "setup.json"
    picture = ROOT / "dist" / "install-window.png"  # kept with the run, to look at
    subprocess.run([home / "install.exe", "--check", report, picture], check=True, timeout=120)
    found = json.loads(report.read_text(encoding="utf-8"))
    assert found["python"] and found["sdk"] and found["tia"] == [], found
    assert len(found["token"]) == 43 and found["code"] == totp.code(found["key"], 59 * totp.STEP), found
    assert (place / "setup.json.secret").read_text().strip() == found["key"] and found["readers"] == 3, found["readers"]
    rows = found["qr"]
    assert all(rows[0][i] == "1" for i in range(7)) and len(rows) == len(rows[0]) and len(rows) % 4 == 1
    assert picture.stat().st_size > 5000
    print("install.exe: its window opens")


def main():
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "dist")
    found = sorted([*folder.glob("*.vsix"), *folder.glob("*.zip")])
    assert found, f"nothing in {folder}: run scripts/release.py first"
    for file in found:
        with tempfile.TemporaryDirectory() as place:
            (extension if file.suffix == ".vsix" else bridge)(file, Path(place).resolve())


if __name__ == "__main__":
    main()
