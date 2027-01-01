#!/usr/bin/env python3
"""Builds softplc and the VS Code extension. The same on Windows and Ubuntu:

    python3 scripts/build.py          dist/plc-proof-<version>.vsix, with softplc and the Python tools inside
    python3 scripts/build.py --tests          softplc's own tests first (softplc/build.py)
    python3 scripts/build.py --no-login-server               an extension without activation

The package is then unpacked and tried: its softplc checks the motor example and, with a C++ compiler here, runs its
test on the C++ backend. What it does is logged to dist/build.log. To build and install in one step:
python3 scripts/install.py. The release files of each platform and the bridge: scripts/release.py.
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
import steps  # noqa: E402
from steps import say  # noqa: E402


def softplc(*words):
    code, said = steps.run([sys.executable, ROOT / "softplc" / "build.py", *words], "softplc's build", timeout=1800)
    for line in said.strip().splitlines()[-3:]:
        print(line, flush=True)
    return code


def tried(vsix):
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


def main():
    global compiled
    options = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    options.add_argument("--tests", action="store_true", help="run softplc's tests first")
    options.add_argument("--no-login-server", action="store_true", help="an extension without activation")
    given = options.parse_args()
    if sys.version_info < (3, 10):
        sys.exit("Python 3.10 or newer is needed")

    say(f"log: {steps.log_to('build.log')}")
    if given.tests:
        say("running softplc's tests...")
    if given.tests and softplc():
        sys.exit("softplc's build failed")
    say("checking the C++ backend...")
    code = softplc("--check-cpp")
    if code not in (0, 2):
        sys.exit("softplc's C++ backend does not work")
    compiled = code == 0

    # the server in the repository, whatever this machine used last
    say("packing the extension...")
    needs = None if given.no_login_server else package.activation(json.loads(package.SHIPPED.read_text(encoding="utf-8"))["server"])
    output = ROOT / "dist"
    output.mkdir(exist_ok=True)
    version = package.next_version()
    made = package.build(output, tools="tools/workbench", needs=needs, bundle=package.tools(), version=version)
    made = made.replace(output / made.name.replace("tia-scl-", "plc-proof-"))
    package.keep_version(version, made)
    tried(made)
    say(f"built {made}  ({made.stat().st_size // 1024} KB, softplc inside and tried)")


if __name__ == "__main__":
    main()
