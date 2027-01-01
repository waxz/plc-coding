#!/usr/bin/env python3
"""Builds the extension, with softplc inside, and installs it into the editors on this machine. Windows and Ubuntu:

    python3 scripts/install.py            asks which editor when it finds more than one
    python3 scripts/install.py --all      every editor found
    python3 scripts/install.py --list     only show the editors found

Also installs the Python libraries the extension needs, where they are missing. Each step is logged to dist/install.log.
All options: vscode/install.py.
"""
import sys
from pathlib import Path

if sys.version_info < (3, 9):
    sys.exit("Python 3.9 or newer is needed")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "vscode"))
from install import main  # noqa: E402  (vscode/install.py: this folder's own name is "install" too)

if __name__ == "__main__":
    sys.exit(main())
