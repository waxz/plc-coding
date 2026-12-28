"""The compile step before a run: sclang's offline check of every file the program is loaded from (types, members,
tags, addresses). The interpreter only meets a mistake when it runs that line, and some it never notices (an Int
written to a Bool); the check finds them first. It is not TIA's compile."""
from pathlib import Path

from . import _frontend  # noqa: F401  (finds sclang)
from sclang.audit import audit

from .program import folders_of


def check(folder):
    """[{file, line, column, severity, message}], errors first."""
    found = audit([Path(p) for p in folders_of(folder)])["findings"]
    return sorted(found, key=lambda f: (f["severity"] != "error", str(f["file"]), f["line"]))


def errors_of(findings):
    return [f for f in findings if f["severity"] == "error"]


def line(finding, folder):
    try:
        shown = Path(finding["file"]).resolve().relative_to(Path(folder).resolve()).as_posix()
    except ValueError:
        shown = str(finding["file"])
    return f"{shown}:{finding['line']}:{finding['column']}: {finding['severity']}: {finding['message']}"
