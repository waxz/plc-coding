"""SCL analysis shared by the language server (Claude Code, editors) and the web UI."""
from .check import check, known_names
from .semantics import check_types
from .symbols import Symbols, declared_type

__all__ = ["Symbols", "analyse", "check", "declared_type", "known_names"]


def analyse(text, symbols=None):
    """Structure, names and types: [{line, column, severity, message}] in the order of the text."""
    if "\0" in text or text.startswith("SQLite format"):  # a database that happens to be called .db
        return []
    symbols = symbols or Symbols()
    found = check(text, symbols.names() if symbols.complete else None)
    try:
        found += check_types(text, symbols)
    except Exception:  # a fault in the deeper check must not lose the simple findings
        pass
    from .writes import absolute_access
    found += absolute_access(text, symbols)
    return sorted(found, key=lambda d: (d["line"], d["column"]))
