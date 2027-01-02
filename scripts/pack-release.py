#!/usr/bin/env python3
"""Makes all files of a release in dist/, with the version of vscode/package.json:

    python3 scripts/pack-release.py              (Windows: py scripts\\pack-release.py)

softplc-<version>-py3-none-any.whl                                         scripts/build-softplc.py
plc-proof-<version>-linux-x64.vsix, plc-proof-<version>-win32-x64.vsix     scripts/build-extension.py
plc-proof-bridge-<version>-windows.zip                                     scripts/build-bridge.py
SHA256SUMS.txt

Each is unpacked and tried. Nothing is published: a tag v<version> does that, and GitHub builds the files itself with the
same three scripts (.github/workflows/release.yml).
"""
import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"


def main():
    argparse.ArgumentParser(description=__doc__.split("\n\n")[0]).parse_args()
    for script, *options in (("build-softplc.py",), ("build-extension.py", "--platform", "linux-x64", "--platform", "win32-x64"), ("build-bridge.py",)):
        print(f"\n== {script}", flush=True)
        if subprocess.run([sys.executable, str(ROOT / "scripts" / script), *options]).returncode:
            sys.exit(f"{script} failed: no release")
    version = json.loads((ROOT / "vscode" / "package.json").read_text(encoding="utf-8"))["version"]
    made = [DIST / name for name in (f"softplc-{version}-py3-none-any.whl", f"plc-proof-{version}-linux-x64.vsix", f"plc-proof-{version}-win32-x64.vsix",
                                     f"plc-proof-bridge-{version}-windows.zip")]
    sums = "".join(f"{hashlib.sha256(file.read_bytes()).hexdigest()}  {file.name}\n" for file in made)
    (DIST / "SHA256SUMS.txt").write_text(sums, encoding="ascii", newline="\n")
    print(f"\nrelease {version} in {DIST}:\n{sums}", end="")


if __name__ == "__main__":
    main()
