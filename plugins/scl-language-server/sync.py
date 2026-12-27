"""Copies sclang (workbench/python/sclang) into this plugin, so the plugin works on its own once Claude Code
has copied it into its cache (files outside a plugin's folder are not copied). Run after changing sclang;
workbench/python/test_plugin_copy.py fails while the copy differs.

    python plugins/scl-language-server/sync.py
"""
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parents[1] / "workbench" / "python" / "sclang"
COPY = HERE / "sclang"


def files(folder):
    return sorted(p.relative_to(folder) for p in folder.rglob("*")
                  if p.is_file() and "__pycache__" not in p.parts and p.suffix in (".py", ".json"))


def main():
    if COPY.exists():
        shutil.rmtree(COPY)
    for relative in files(SOURCE):
        (COPY / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(SOURCE / relative, COPY / relative)
    print(f"copied {len(files(COPY))} files from {SOURCE} to {COPY}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
