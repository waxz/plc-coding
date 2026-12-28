"""A PLC program from a project folder: the blocks, data types, tag tables and block numbers.

Layouts: the editor's (tia-project.json + tia-source/<PLC>/) and plcc's legacy one (software/<plc>/),
or any folder or list of files (.scl .db .udt; .xml for LAD/FBD blocks and tag tables).
LAD/FBD blocks are translated to SCL (sclang/lad2scl.py), so one interpreter runs everything.
"""
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from sclang import addresses, ladder, lad2scl
from sclang.parser import parse

from .values import Unsupported

SOURCES = (".scl", ".db", ".udt", ".awl")


@dataclass
class Tag:
    name: str
    type: str
    address: object  # sclang.addresses.Address


@dataclass
class Program:
    blocks: dict = field(default_factory=dict)  # UPPER name -> sclang Block (FB, FC, OB, DB)
    types: dict = field(default_factory=dict)  # UPPER name -> Block of kind UDT
    tags: dict = field(default_factory=dict)  # UPPER name -> Tag
    numbers: dict = field(default_factory=dict)  # block name -> number (from tia-project.json)
    files: list = field(default_factory=list)
    problems: list = field(default_factory=list)  # what was not loaded, and why

    def block(self, name, kind=None):
        found = self.blocks.get(name.upper())
        return found if found is not None and (kind is None or found.kind in kind) else None

    def number(self, block):
        return self.numbers.get(block.name, getattr(block, "number", None))


def _layout(folder):
    """(the folder that holds the sources, the block numbers, the folders softplc.json adds)."""
    folder = Path(folder)
    numbers = {}
    config = folder / "tia-project.json"
    if config.is_file():
        data = json.loads(config.read_text(encoding="utf-8-sig"))
        numbers = data.get("blocks", {})
        root = folder / data.get("sources", "tia-source") / data["plc"]["name"]
    elif (folder / "software").is_dir():
        plcs = [p for p in (folder / "software").iterdir() if p.is_dir()]
        if len(plcs) != 1:
            raise ValueError(f"{folder}: one PLC per folder, found {len(plcs)}")
        root = plcs[0]
    else:
        root = folder
    more = []
    settings = folder / "softplc.json"
    if settings.is_file():  # {"sources": ["../library/x"]}: blocks kept elsewhere, a library say
        more = [(folder / p).resolve() for p in json.loads(settings.read_text(encoding="utf-8")).get("sources", [])]
    return root, numbers, more


def folders_of(folder):
    """Every folder the program's files come from."""
    root, _, more = _layout(folder)
    return [root, *more]


def sources_of(folder):
    """The files to load for a folder, and the block numbers."""
    root, numbers, more = _layout(folder)
    extra = []
    for other in more:
        extra += sorted(p for p in other.rglob("*") if p.is_file() and p.suffix.lower() in SOURCES + (".xml",))
    files = extra + sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in SOURCES + (".xml",)
                   and ".tia-sync" not in p.parts and "watch" not in p.parts)
    return files, numbers


def load(*paths, numbers=None):
    """A Program from folders and files."""
    program = Program(numbers=dict(numbers or {}))
    files = []
    for path in map(Path, paths):
        if path.is_dir():
            found, more = sources_of(path)
            files += found
            program.numbers.update(more)
        else:
            files.append(path)
    texts = [f for f in files if f.suffix.lower() in SOURCES]
    xmls = [f for f in files if f.suffix.lower() == ".xml"]
    common = Path(os.path.commonpath([str(f.resolve().parent) for f in files])) if files else None

    def place(path):
        return Path(path).resolve().relative_to(common).as_posix()

    twice = []
    for path in texts:
        if path.suffix.lower() == ".awl":
            program.problems.append(f"{path.name}: STL is not run")
            continue
        for block in parse(path.read_text(encoding="utf-8-sig", errors="replace")):
            block.file = str(path)
            if block.partial:
                program.problems.append(f"{path.name}: {block.name} has statements the parser skipped")
            kept = program.types if block.kind == "UDT" else program.blocks
            first = kept.get(block.name.upper())
            if first is not None and Path(first.file) != path:
                twice.append(f"{block.name} ({place(first.file)} and {place(path)})")
            kept[block.name.upper()] = block
    if twice:  # running one of them without saying which would test another program than the one meant
        raise Unsupported(f"declared twice: {'; '.join(twice[:3])}{' and more' if len(twice) > 3 else ''}. "
                          "This looks like more than one project: run one project's folder")
    for path in xmls:
        data = path.read_bytes()
        rows = addresses.table(data)
        if rows:
            for name, type_, address, _ in rows:
                found, problem = addresses.read(address)
                if found is None:
                    program.problems.append(f"tag {name}: {problem or 'no address'}")
                    continue
                if (type_ or "").startswith('"'):
                    program.problems.append(f"tag {name}: a tag of a PLC data type is not run")
                    continue
                program.tags[name.upper()] = Tag(name, type_ or "", addresses.span(type_, found))
            continue
        try:
            blocks = ladder.read(data)
        except ValueError as error:
            program.problems.append(f"{path.name}: {error}")
            continue
        for block in blocks:
            if block.name.upper() in program.blocks:
                continue  # a text source wins over its XML (the legacy layout has both)
            block.file = str(path)
            if block.kind in ("FB", "FC", "OB"):
                try:
                    lad2scl.executable(block)
                except lad2scl.Untranslatable as error:
                    program.problems.append(f"{path.name}: {error}")
                    block.body, block.untranslatable = [], str(error)
            program.blocks[block.name.upper()] = block
    program.files = [str(f) for f in files]
    if not program.blocks:
        raise Unsupported(f"no blocks found in {', '.join(map(str, paths))}")
    return program
