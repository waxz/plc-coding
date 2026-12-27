"""Named page layouts (watched signals, chart panels, test settings) kept as JSON files."""
import json
import re
from pathlib import Path

NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_ .-]{0,59}")
MAX_SIZE = 200_000


class Layouts:
    def __init__(self, directory):
        self.directory = Path(directory)

    def _path(self, name):
        if not isinstance(name, str) or not NAME.fullmatch(name):
            raise ValueError("a layout name has letters, digits, spaces, dots, - and _ (at most 60)")
        return self.directory / f"{name}.json"

    def names(self):
        return sorted(p.stem for p in self.directory.glob("*.json"))

    def load(self, name):
        path = self._path(name)
        if not path.is_file():
            raise ValueError(f"no layout named {name}")
        return json.loads(path.read_text(encoding="utf-8"))

    def save(self, name, layout):
        if not isinstance(layout, dict):
            raise ValueError("a layout is an object")
        text = json.dumps(layout, indent=2)
        if len(text) > MAX_SIZE:
            raise ValueError("the layout is too large")
        path = self._path(name)
        self.directory.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def delete(self, name):
        self._path(name).unlink(missing_ok=True)
