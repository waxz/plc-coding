"""Starts the SCL language server from this repository. Claude Code loads it from .claude/skills."""
import runpy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "python"))
runpy.run_module("sclang.lsp", run_name="__main__")
