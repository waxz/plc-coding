#!/usr/bin/env python3
"""Builds the VS Code extension, with softplc and the Python tools inside, and tries it. Windows and Ubuntu:

    python3 scripts/build-extension.py                       dist/plc-proof-<version>.vsix, for this machine and others
                                                             (Windows: py scripts\\build-extension.py)
    python3 scripts/build-extension.py --no-login-server     without activation
    python3 scripts/build-extension.py --platform linux-x64  a file of a release: dist/plc-proof-<version>-linux-x64.vsix.
                                                             linux-x64, win32-x64; can be given twice

A build counts its version on from the release's; a file of a release has the version of vscode/package.json. The package
is unpacked and tried: it checks and tests the motor example, with a C++ compiler here also on the C++ backend.
A file of a release holds only what git knows. Nothing is installed: that is scripts/install-extension.py. Logged to dist/build-extension.log.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "vscode"))
import package  # noqa: E402
import steps  # noqa: E402
from steps import say  # noqa: E402

PLATFORMS = ("linux-x64", "win32-x64")


def main():
    options = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    options.add_argument("--platform", choices=PLATFORMS, action="append", help="a file of a release, for this system")
    options.add_argument("--no-login-server", action="store_true", help="without activation")
    given = options.parse_args()
    if sys.version_info < (3, 10):
        sys.exit("Python 3.10 or newer is needed")
    say(f"log: {steps.log_to('build-extension.log')}")
    # the backend compiles the user's program on their machine, so nothing of it is in the package: it is checked here
    say("checking the C++ backend...")
    compiled, said = steps.run([sys.executable, ROOT / "softplc" / "build.py", "--check-cpp"], "checking the C++ backend")
    print("\n".join(said.strip().splitlines()[-3:]), flush=True)
    if compiled not in (0, 2):  # 2: no compiler here
        sys.exit("the extension is not built: softplc's C++ backend does not work")
    say("packing...")
    output = ROOT / "dist"
    # the server in the repository, whatever this machine used last
    needs = None if given.no_login_server else package.activation(json.loads(package.SHIPPED.read_text(encoding="utf-8"))["server"])
    inside = {"tools": "tools/workbench", "needs": needs, "bundle": package.tools(release=bool(given.platform))}
    made = []
    if given.platform:
        version = json.loads((ROOT / "vscode" / "package.json").read_text(encoding="utf-8"))["version"]
        for platform in dict.fromkeys(given.platform):
            made.append(package.build(output, platform=platform, **inside).replace(output / f"plc-proof-{version}-{platform}.vsix"))
    else:
        version = package.next_version()
        made.append(package.build(output, version=version, **inside).replace(output / f"plc-proof-{version}.vsix"))
        package.keep_version(version, made[0])
    say("trying it, unpacked...")
    code, said = steps.run([sys.executable, ROOT / "scripts" / "check-release.py", *(["--cpp"] if compiled == 0 else []), *made], "the packed extension")
    if code:
        sys.exit(f"the packed extension does not work:\n{said[-2000:]}")
    for file in made:
        say(f"built {file}  ({file.stat().st_size // 1024} KB, unpacked and tried)")


if __name__ == "__main__":
    main()
