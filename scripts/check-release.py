#!/usr/bin/env python3
"""Unpacks what build-softplc.py, build-extension.py and build-bridge.py made, outside the repository, and tries it there. They run it themselves:

    python scripts/check-release.py [--cpp] [files; all in dist/ when left out]

softplc and its language server run as installed, the extension's tools check, test and simulate an example, and the bridge passes its tests and starts. No TIA Portal, no PLC.
--cpp: softplc, alone and in the extension, also runs a test on its C++ backend, which needs a compiler here.
"""
import argparse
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


def softplc(file, place, cpp):
    """Installed by pip, without its libraries, so that nothing is downloaded: a program's check and test, and the server."""
    home = place / "installed"
    run("-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--no-index", "--no-deps", "--target", home, file, cwd=place)
    project = place / "motor"
    shutil.copytree(ROOT / "examples" / "motor", project, ignore=shutil.ignore_patterns(".softplc"))
    run("-m", "softplc", "check", project, cwd=home)
    run("-m", "softplc", "test", project, *sorted((project / "tests").glob("*.txt")), cwd=home)
    if cpp:
        run("-m", "softplc", "native", project, project / "tests" / "motor.txt", cwd=home)
    asked = b""
    for number, method in enumerate(("initialize", "shutdown", "exit"), 1):
        text = json.dumps({"jsonrpc": "2.0", "method": method, "params": {"rootUri": project.as_uri()} if number == 1 else {},
                           **({} if method == "exit" else {"id": number})}).encode()
        asked += b"Content-Length: %d\r\n\r\n%s" % (len(text), text)
    server = subprocess.run([sys.executable, "-c", "import sys; from sclang.lsp import main; sys.exit(main())"], input=asked, cwd=home, capture_output=True, timeout=60)
    assert server.returncode == 0 and b"definitionProvider" in server.stdout, (server.stdout[-500:], server.stderr[-1000:])
    print(f"{file.name}: checks and tests an example{', also as C++' if cpp else ''}, and its language server answers")


def extension(file, place, cpp):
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
    if cpp:
        said = result(run(*editor, "softplc", "test", "--root", project, "--backend", "cpp", project / "tests" / "motor.txt", cwd=place))
        assert said["scripts"] and all(s["passed"] for s in said["scripts"]), said
    print(f"{file.name}: checks and tests an example ({len(tests)} scripts{', one on the C++ backend' if cpp else ''})")


def bridge(file, place, cpp):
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
    options = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    options.add_argument("files", nargs="*", type=Path)
    options.add_argument("--cpp", action="store_true", help="a test on the C++ backend too")
    given = options.parse_args()
    dist = ROOT / "dist"
    found = given.files or sorted([*dist.glob("*.whl"), *dist.glob("*.vsix"), *dist.glob("*.zip")])
    assert found, f"nothing in {dist}: run scripts/pack-release.py first"
    for file in found:
        with tempfile.TemporaryDirectory() as place:
            {".whl": softplc, ".vsix": extension, ".zip": bridge}[file.suffix](file.resolve(), Path(place).resolve(), given.cpp)


if __name__ == "__main__":
    main()
