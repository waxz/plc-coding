"""Starts the SCL language server (sclang, copied into this plugin by sync.py). Claude Code runs it over
stdio for .scl, .udt, .db and SimaticML .xml files."""
import runpy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
runpy.run_module("sclang.lsp", run_name="__main__")
