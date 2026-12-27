"""Where the SCL and LAD front end (sclang) comes from: an installed package, the folder SCLANG_PATH
names, or, inside the plc-coding repository, ../workbench/python. sclang parses SCL, reads TIA's SimaticML
LAD and tag tables, and translates LAD to SCL; softplc runs what it gives."""
import os
import sys
from pathlib import Path


def ensure():
    try:
        import sclang  # noqa: F401
        return
    except ImportError:
        pass
    candidates = [os.environ.get("SCLANG_PATH", ""), Path(__file__).resolve().parents[2] / "workbench" / "python"]
    for folder in candidates:
        if folder and (Path(folder) / "sclang" / "__init__.py").is_file():
            sys.path.append(str(folder))
            return
    raise ImportError("softplc needs sclang (the SCL/LAD front end): install it, or set SCLANG_PATH to the "
                      "folder that holds the sclang package")


ensure()
