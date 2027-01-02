#!/usr/bin/env python3
"""Builds softplc with the SCL language server, as one Python package for Windows and Ubuntu, and tries it:

    python3 scripts/build-softplc.py             dist/softplc-<version>-py3-none-any.whl  (Windows: py scripts\\build-softplc.py)

It gives two commands: softplc (check, test, serve, profile a program) and scl-lsp (the language server, over stdio).
Neither TIA Portal nor an editor is needed. The version is the release's, from vscode/package.json; the rest of what it says
of itself is in softplc/pyproject.toml. Only files that git knows go in, and nothing is downloaded.

Nothing is installed: that is scripts/install-softplc.py. To work on softplc itself, with its tests: softplc/build.py.
Logged to dist/build-softplc.log.
"""
import argparse
import base64
import hashlib
import json
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "vscode"))
import steps  # noqa: E402
from package import LEFT_OUT  # noqa: E402
from steps import say  # noqa: E402

PACKAGES = {"softplc": "softplc/softplc", "sclang": "workbench/python/sclang"}  # sclang: the SCL and LAD front end, and the server
COMMANDS = {"softplc": "softplc.__main__:main", "scl-lsp": "sclang.lsp:main"}


def files():
    found = {}
    for name, folder in PACKAGES.items():
        said = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z", "--", folder], capture_output=True, check=True).stdout.decode("utf-8")
        mine = [path for path in said.split("\0") if path and not LEFT_OUT.search(path) and (ROOT / path).is_file()]
        if not mine:
            sys.exit(f"git knows no files in {folder}")
        found.update({name + path[len(folder):]: (ROOT / path).read_bytes() for path in mine})
    return found


def build(folder):
    """A wheel is a zip with three files about itself, so this needs no build tool."""
    import tomllib
    about = tomllib.loads((ROOT / "softplc" / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    version = json.loads((ROOT / "vscode" / "package.json").read_text(encoding="utf-8"))["version"]
    lines = ["Metadata-Version: 2.1", f"Name: {about['name']}", f"Version: {version}", f"Summary: {about['description']}",
             f"Requires-Python: {about['requires-python']}"]
    for extra, needs in about["optional-dependencies"].items():
        lines += [f"Provides-Extra: {extra}", *(f'Requires-Dist: {need}; extra == "{extra}"' for need in needs)]
    inside, info = files(), f"{about['name']}-{version}.dist-info"
    inside[f"{info}/METADATA"] = ("\n".join(lines) + "\n").encode()
    inside[f"{info}/WHEEL"] = b"Wheel-Version: 1.0\nGenerator: plc-proof\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
    inside[f"{info}/entry_points.txt"] = ("[console_scripts]\n" + "".join(f"{name} = {what}\n" for name, what in COMMANDS.items())).encode()
    sums = [f"{name},sha256={base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b'=').decode()},{len(data)}\n" for name, data in inside.items()]
    inside[f"{info}/RECORD"] = ("".join(sums) + f"{info}/RECORD,,\n").encode()
    target = folder / f"{about['name']}-{version}-py3-none-any.whl"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as out:
        for name, data in inside.items():
            out.writestr(name, data)
    return target


def main():
    argparse.ArgumentParser(description=__doc__.split("\n\n")[0]).parse_args()
    if sys.version_info < (3, 11):
        sys.exit("Python 3.11 or newer is needed to build it (3.10 to use it)")
    say(f"log: {steps.log_to('build-softplc.log')}")
    say("checking the C++ backend...")
    compiled, said = steps.run([sys.executable, ROOT / "softplc" / "build.py", "--check-cpp"], "checking the C++ backend")
    print("\n".join(said.strip().splitlines()[-3:]), flush=True)
    if compiled not in (0, 2):  # 2: no compiler here
        sys.exit("softplc is not built: its C++ backend does not work")
    say("packing...")
    made = build(ROOT / "dist")
    say("trying it, installed into a folder of its own...")
    code, said = steps.run([sys.executable, ROOT / "scripts" / "check-release.py", *(["--cpp"] if compiled == 0 else []), made], "the packed softplc")
    if code:
        sys.exit(f"the packed softplc does not work:\n{said[-2000:]}")
    say(f"built {made}  ({made.stat().st_size // 1024} KB, tried)")


if __name__ == "__main__":
    main()
