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
        self.before = {}  # path -> the entry that a newer one replaced, until someone asks what changed (lsp.py)
        self._open, self._names, self._real = {}, {}, {}

    def opened(self, path, text):
        """The text of a file in an editor counts instead of what is on the disk. None: closed."""
        real = Path(path).resolve()
        self._open.pop(real, None)
        if text is not None:
            self._open[real] = text
        self._names = {p.name.lower() for p in self._open}

    def _shown(self, path):
        """The editor's text of a file, or None."""
        if path.name.lower() not in self._names:
            return None
        folder = self._real.get(path.parent) or self._real.setdefault(path.parent, path.parent.resolve())
        return self._open.get(folder / path.name)

    def _around(self, near):
        """The folders to look in for a file. One that is open in the editor from another project, outside the folders
        here, has that project's: its names are not these, and the other files here do not see them."""
        if near is None:
            return self.roots
        real = Path(near).resolve()
        if any(folder in real.parents for folder in (root.resolve() for root in self.roots)):
            return self.roots
        found = plcs.project_of(real.parent)
        other = found[0] if found else next((p.parent for p in real.parents if p.name.lower() == plcs.SOURCE), None)
        if other is None or any(Path(path).resolve() in real.parents for root in self.roots for path in plcs.libraries_under(root)):
            return self.roots
        return [other]

    def _files(self, near=None):
        count, walked, roots = 0, [], self._around(near)
        waiting = [(root, True) for root in roots]
        for root in roots:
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
        return list(self._files()) if near is None else plcs.visible(self._files(near), near)

    def _read(self, path):
        seen, shown = self._cache.get(path), self._shown(path)
        stat = path.stat()
        stamp = stat.st_mtime_ns if shown is None else ("open", shown)
        if seen and seen[0] == stamp:
            return seen
        try:
            entry = (stamp, *self._parsed(path, shown, stat.st_size))
        except (ET.ParseError, RecursionError):
            if shown is None or not seen:
                raise
            return seen  # XML in the middle of an edit: what it said before
        if seen:
            self.before.setdefault(path, seen)
        self._cache[path] = entry
        return entry

    @staticmethod
    def _parsed(path, shown, size):
        blocks, tags, addresses = [], None, {}
        if (size if shown is None else len(shown)) <= MAX_SIZE:
            if path.suffix.lower() == ".xml":
                data = path.read_bytes() if shown is None else shown.lstrip("\ufeff").encode("utf-8")
                if b"SW.Tags.PlcTagTable" in data:
                    tags = {}
                    for element in ET.fromstring(data).iter():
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
                text = path.read_text(encoding="utf-8-sig", errors="replace") if shown is None else shown
                blocks = [] if "\0" in text else parse(text)
                writes.mark_optimized(blocks, text)
        return blocks, tags, addresses

    def contents(self, near=None):
        """(path, blocks, tags or None) of every readable file, the closest to "near" first. With "near", only
        what its PLC sees (plcs.py)."""
        owners = plcs.Owners()
        here = (*owners.real(Path(near).parent).parts, Path(near).name) if near is not None else ()

        def shared(path):
            parts = (*owners.real(path.parent).parts, path.name) if here else ()
            return next((n for n, (a, b) in enumerate(zip(parts, here)) if a.lower() != b.lower()), min(len(parts), len(here)))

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
            for block in blocks if near is not None else ():  # a PLC has one thing of a name: a tag further away is not this one
                if block.kind != "UDT":
                    found.tags.pop(block.name.upper(), None)
            found.add_blocks(blocks)
            found.addresses.update(self._cache[path][3])
            if tags is not None:
                for name in tags if near is not None else ():
                    found.blocks.pop(name, None)
                found.tags.update(tags)
                found.complete = True  # without a tag table every tag would be reported as unknown
        return found
