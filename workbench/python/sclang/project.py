"""What a folder of exported sources declares: blocks, data types and tags."""
import os
import xml.etree.ElementTree as ET
from pathlib import Path

from . import ladder, plcs, writes
from .parser import parse
from .symbols import Symbols, declared_type

SOURCES = (".scl", ".udt", ".db", ".awl")
MAX_FILES, MAX_SIZE = 3000, 5_000_000


class Workspace:
    """Reads each file again only when it has changed."""

    def __init__(self, roots=()):
        self.roots = [Path(r) for r in roots]
        self._cache = {}  # path -> (mtime, blocks, tags or None)

    def _files(self):
        count, walked = 0, []
        waiting = [(root, True) for root in self.roots]
        for root in self.roots:
            waiting += [(path, False) for path in plcs.libraries_under(root)]
        for root, asked in waiting:  # grows: a project further down has its libraries too
            real = Path(root).resolve()
            if not asked and any(real == w or w in real.parents for w in walked):
                continue
            walked.append(real)
            for folder, folders, files in os.walk(root):
                if plcs.PROJECT in files:
                    waiting += [(path, False) for path in plcs.libraries_under(folder)]
                folders[:] = [f for f in folders if not f.startswith(".") and f not in ("node_modules", "backups", "__pycache__")]
                for name in files:
                    if name.lower().endswith(SOURCES + (".xml",)):
                        yield Path(folder) / name
                        count += 1
                        if count >= MAX_FILES:
                            return

    def files(self, near=None):
        """The source files; with "near", only those its PLC sees."""
        return list(self._files()) if near is None else plcs.visible(self._files(), near)

    def _read(self, path):
        stat = path.stat()
        seen = self._cache.get(path)
        if seen and seen[0] == stat.st_mtime_ns:
            return seen
        blocks, tags, addresses = [], None, {}
        if stat.st_size <= MAX_SIZE:
            if path.suffix.lower() == ".xml":
                data = path.read_bytes()
                if b"SW.Tags.PlcTagTable" in data:
                    tags = {}
                    for element in ET.parse(path).getroot().iter():
                        if element.tag in ("SW.Tags.PlcTag", "SW.Tags.PlcUserConstant"):
                            name = element.findtext("./AttributeList/Name") or ""
                            tags[name.upper()] = declared_type(element.findtext("./AttributeList/DataTypeName"))
                            if element.tag == "SW.Tags.PlcTag":
                                addresses[name.upper()] = element.findtext("./AttributeList/LogicalAddress") or ""
                elif b"SW.Blocks." in data:
                    try:
                        blocks = ladder.read(data)  # LAD, FBD and DBs as SimaticML; their interfaces count too
                    except ValueError:
                        blocks = []
            else:
                text = path.read_text(encoding="utf-8-sig", errors="replace")
                blocks = [] if "\0" in text else parse(text)
                writes.mark_optimized(blocks, text)
        entry = self._cache[path] = (stat.st_mtime_ns, blocks, tags, addresses)
        return entry

    def contents(self, near=None):
        """(path, blocks, tags or None) of every readable file, the closest to "near" first. With "near", only
        what its PLC sees (plcs.py)."""
        def shared(path):
            if near is None:
                return 0
            return next((n for n, (a, b) in enumerate(zip(path.parts, Path(near).parts)) if a.lower() != b.lower()),
                        min(len(path.parts), len(Path(near).parts)))

        for path in sorted(self.files(near), key=shared, reverse=True):
            try:
                _, blocks, tags, _ = self._read(path)
            except (OSError, ET.ParseError, RecursionError):
                continue
            yield path, blocks, tags

    def symbols(self, near=None):
        """Of two declarations of one name, the file closest to "near" wins."""
        found = Symbols()
        # add_blocks keeps the last one, so the closest goes in last
        for path, blocks, tags in reversed(list(self.contents(near))):
            found.add_blocks(blocks)
            found.addresses.update(self._cache[path][3])
            if tags is not None:
                found.tags.update(tags)
                found.complete = True  # without a tag table every tag would be reported as unknown
        return found
