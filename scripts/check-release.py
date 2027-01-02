#!/usr/bin/env python3
"""Unpacks what release.py built, outside the repository, and tries it there:

    python scripts/check-release.py [dist, or one file of it]

The extension's tools check, test and simulate an example, and the bridge passes its tests and starts. No TIA Portal, no PLC.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BRIDGE_TESTS = ("bridge", "checksum", "netdiag", "diagnose", "login", "kept")


def run(*words, cwd):
    done = subprocess.run([sys.executable, *map(str, words)], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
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
    for name in ("install-bridge.cmd", "start-bridge.cmd", "install-bridge.ps1", "scripts/start-bridge.ps1", "workbench/build-windows.ps1"):
        assert (home / name).is_file(), name
    built, source = (home / "workbench" / "bin" / "Release" / "net48" / "tia.core.dll").is_file(), (home / "workbench" / "OpennessCli.csproj").is_file()
    assert built != source, "tia.exe, or what it is compiled from"
    bridge_tests(home / "workbench" / "python", place / "tests")
    assert "--token-file" in run("-m", "bridge.server", "--help", cwd=home / "workbench" / "python")
    if os.name == "nt":
        window(home, place)
    if os.name == "nt":  # as on a PC that runs signed scripts only: refused by itself, started by the .cmd
        strict = {**os.environ, "PSExecutionPolicyPreference": "AllSigned"}
        start = lambda *command: subprocess.run(command, capture_output=True, text=True, errors="replace", env=strict, cwd=home, stdin=subprocess.DEVNULL, timeout=120)
        refused = start("powershell", "-NoProfile", "-File", "install-bridge.ps1")
        assert "digitally signed" in " ".join(refused.stderr.split()), refused
        started = start("cmd", "/c", str(home / "install-bridge.cmd"), "-TiaVersion", "20")  # an option reaches the script
        said = " ".join((started.stdout + started.stderr).split())
        assert started.returncode and "TIA Portal V20 is not installed" in said, started  # it ran, and this PC has no TIA Portal
    print(f"{file.name}: its tests pass, and its server starts")


def bridge_tests(tools, place):
    """The bridge's tests, with the package's files instead of the repository's: one that is missing fails here."""
    shutil.copytree(tools, place)
    for name in (*(f"test_{one}.py" for one in BRIDGE_TESTS), "test_multiplc.py", "test_editor_bridge.py", "fake_serve.py"):
        shutil.copy(ROOT / "workbench" / "python" / name, place / name)
    shutil.copytree(ROOT / "workbench" / "python" / "webmon", place / "webmon", dirs_exist_ok=True)  # a test helper loads more of it
    names = [".".join(file.relative_to(tools).with_suffix("").parts) for file in tools.rglob("*.py")]
    loads = [("-B", "-c", f"import {name.replace('.__init__', '')}") for name in names if not name.endswith(("__main__", "approve_window"))]
    with ThreadPoolExecutor(4) as several:  # what no test reaches loads at least
        tested = several.map(lambda one: run("-m", "unittest", f"test_{one}", cwd=place), BRIDGE_TESTS)
        loaded = several.map(lambda words: run(*words, cwd=tools), loads)
        list(tested), list(loaded)


def window(home, place):
    """install.exe: it opens, and its key, codes and QR code are what bridge/totp.py and a reader take."""
    sys.path.insert(0, str(home / "workbench" / "python"))
    from bridge import totp
    report = place / "setup.json"
    picture = ROOT / "dist" / "install-window.png"  # kept with the run, to look at; a second one, -bridge.png, of the other tab
    subprocess.run([home / "install.exe", "--check", report, picture], check=True, timeout=120)
    found = json.loads(report.read_text(encoding="utf-8"))
    assert found["python"] and found["sdk"] and (found["tia"] == [] or not os.environ.get("CI")), found
    assert len(found["token"]) == 43 and found["code"] == totp.code(found["key"], 59 * totp.STEP), found
    assert (place / "setup.json.secret").read_text().strip() == found["key"] and found["readers"] == 3, found["readers"]
    made = json.loads((home / "workbench" / "python" / "release.json").read_text(encoding="utf-8"))["version"]
    code = run("-c", "from build_info import code; print(code())", cwd=home / "workbench" / "python").strip()
    assert (found["version"], found["build"]) == (made, code), (found["version"], found["build"], made, code)
    assert found["start"] == ["-Downloads", "-RemoteApproval", "totp", "-Confirm", "all"], found["start"]
    assert found["freed"] == ["-RemoteApproval", "off", "-Confirm", "real", "-OpcUaWrites", "auto", "-S7Writes", "auto"], found["freed"]
    rows = found["qr"]
    assert all(rows[0][i] == "1" for i in range(7)) and len(rows) == len(rows[0]) and len(rows) % 4 == 1
    assert picture.stat().st_size > 5000
    running(home, place)
    print("install.exe: its window opens, and it starts and stops a bridge")


def running(home, place):
    """install.exe starts the bridge, shows what it says and stops it. Settings, token, port and folders are this test's own;
    no tia.exe is started: the bridge does that at the first job."""
    import socket
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    settings = place / "local" / "plc-coding"
    (place / "root").mkdir()
    settings.mkdir(parents=True)
    (settings / "bridge.token").write_text("t" * 43 + "\n", encoding="ascii")
    stand_in = place / "tia.exe"
    stand_in.write_bytes(b"")
    (settings / "bridge.json").write_text(json.dumps({"exe": str(stand_in), "root": str(place / "root"), "token_file": str(settings / "bridge.token"),
                                                      "port": port, "python": "python" if os.environ.get("CI") else "py"}), encoding="utf-8")
    report = place / "run.txt"
    done = subprocess.run([home / "install.exe", "--check-run", report], timeout=150, env={**os.environ, "LOCALAPPDATA": str(place / "local")})
    said = report.read_text(encoding="utf-8") if report.exists() else ""
    assert done.returncode == 0 and f"bridge on http://127.0.0.1:{port}" in said, said


def main():
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "dist")
    found = [folder] if folder.is_file() else sorted([*folder.glob("*.vsix"), *folder.glob("*.zip")])
    assert found, f"nothing in {folder}: run scripts/release.py first"
    for file in found:
        with tempfile.TemporaryDirectory() as place:
            (extension if file.suffix == ".vsix" else bridge)(file, Path(place).resolve())


if __name__ == "__main__":
    main()
