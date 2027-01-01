"""A PLC program from a project folder: the blocks, data types, tag tables and block numbers.

Layouts: the editor's (tia-project.json + tia-source/<PLC>/) and plcc's legacy one (software/<plc>/),
or any folder or list of files (.scl .db .udt; .xml for LAD/FBD blocks and tag tables).
LAD/FBD blocks are translated to SCL (sclang/lad2scl.py), so one interpreter runs everything.
"""
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from sclang import addresses, ladder, lad2scl, organization, plcs
from sclang.parser import parse
from sclang.semantics import REFUSED_DECLARATION
from sclang.writes import mark_optimized

from .values import Unsupported

SOURCES = (".scl", ".db", ".udt", ".awl")


@dataclass
class Tag:
    name: str
    type: str
    address: object  # sclang.addresses.Address


class Tags(dict):
    """UPPER name -> Tag. An absolute address written in SCL, %MW10, answers as a tag too, without being one of the
    table's: it is not listed, so a server does not show it."""
    TYPES = {1: "Bool", 8: "Byte", 16: "Word", 32: "DWord", 64: "LWord"}

    def get(self, key, default=None):
        found = super().get(key)
        if found is None and key.startswith("%"):
            address, _ = addresses.read(key)
            if address is not None and address.area in "IQM":
                return Tag(key, self.TYPES[address.bits], address)
        return default if found is None else found

    def __contains__(self, key):
        return self.get(key) is not None

    def __getitem__(self, key):
        found = self.get(key)
        if found is None:
            raise KeyError(key)
        return found


@dataclass
class Program:
    blocks: dict = field(default_factory=dict)  # UPPER name -> sclang Block (FB, FC, OB, DB)
    types: dict = field(default_factory=dict)  # UPPER name -> Block of kind UDT
    tags: dict = field(default_factory=Tags)  # UPPER name -> Tag
    numbers: dict = field(default_factory=dict)  # block name -> number (from tia-project.json)
    files: list = field(default_factory=list)
    problems: list = field(default_factory=list)  # what was not loaded, and why
    s7_connections: dict = field(default_factory=dict)  # softplc.json: where the ID of a PUT or GET leads

    def block(self, name, kind=None):
        found = self.blocks.get(name.upper())
        return found if found is not None and (kind is None or found.kind in kind) else None

    def number(self, block):
        return self.numbers.get(block.name, getattr(block, "number", None)
                                or (organization.number(block) if block.kind == "OB" else None))


def settings_of(folder):
    """softplc.json of a folder. A PLC's folder inside a project (tia-source/<PLC>) also gets what the project
    says about it: the settings in the project's softplc.json, and tia-project.json's block numbers."""
    folder = Path(folder).resolve()
    found, numbers = {}, {}
    above, called = [], (plcs.name_of(folder) or folder.name).lower()
    for root in folder.parents:
        if (root / "tia-project.json").is_file() or (root / plcs.PROJECT).is_file():
            above = [root]
            break
    for root in [*above, folder]:
        path = root / "softplc.json"
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            data["sources"] = [str((root / p).resolve()) for p in data.get("sources", [])]
            numbers.update(data.pop("numbers", {}))
            found.update(data)
    for root in above:
        path = root / "tia-project.json"
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            listed = data.get("plcs") or [{**data.get("plc", {}), "blocks": data.get("blocks", {})}]
            for plc in listed:
                if str(plc.get("name", "")).lower() == called:
                    numbers = {**plc.get("blocks", {}), **numbers}
    if numbers:
        found["numbers"] = numbers
    return found


def _layout(folder):
    """(the folder that holds the sources, the block numbers, the folders softplc.json adds)."""
    folder = Path(folder)
    numbers = {}
    config = folder / "tia-project.json"
    listed = plcs.read(folder)
    data = json.loads(config.read_text(encoding="utf-8-sig")) if config.is_file() else {}
    if listed is None and len(data.get("plcs") or []) > 1:
        listed = {"sourceFolder": data.get("sources", "tia-source"),
                  "plcs": [{"name": p["name"], "folder": p["name"]} for p in data["plcs"]]}
    if listed and len(listed["plcs"]) > 1:
        names = ", ".join(f"{listed['sourceFolder']}/{p['folder']}" for p in listed["plcs"])
        raise Unsupported(f"{folder}: softplc runs one PLC: choose one of {names}")
    if listed and listed["plcs"]:
        numbers = data.get("blocks", {})
        root = folder / listed["sourceFolder"] / listed["plcs"][0]["folder"]
    elif config.is_file():
        numbers = data.get("blocks", {})
        root = folder / data.get("sources", "tia-source") / data["plc"]["name"]
    elif (folder / "software").is_dir():
        folders = [p for p in (folder / "software").iterdir() if p.is_dir()]
        if len(folders) != 1:
            raise ValueError(f"{folder}: one PLC per folder, found {len(folders)}")
        root = folders[0]
    else:
        root = folder
    own = settings_of(folder)
    if root != folder:
        own = {**settings_of(root), **own}
    numbers = {**numbers, **own.get("numbers", {})}  # a snapshot keeps them in softplc.json (instance.py)
    more = [Path(p) for p in own.get("sources", [])]
    for library in plcs.libraries_of(folder) or []:
        if not library["path"].is_dir():
            raise Unsupported(f"the library {library['reference']} is not there ({library['path']}): see {plcs.PROJECT}")
        more.append(library["path"])
    return root, numbers, more


def folders_of(folder):
    """Every folder the program's files come from."""
    root, _, more = _layout(folder)
    return [root, *more]


def sources_of(folder):
    """The files to load for a folder, and the block numbers."""
    root, numbers, more = _layout(folder)
    extra = []
    chosen = {library["path"]: plcs.files_of(library) for library in plcs.libraries_of(folder) or [] if library["blocks"] is not None}
    for other in more:
        extra += chosen[other] if other in chosen else sorted(p for p in other.rglob("*") if p.is_file() and p.suffix.lower() in SOURCES + (".xml",))
    files = extra + sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in SOURCES + (".xml",)
                   and ".tia-sync" not in p.parts and "watch" not in p.parts
                   and ".softplc" not in p.relative_to(root).parts)  # instances' snapshots are not sources
    return files, numbers


def load(*paths, numbers=None):
    """A Program from folders and files."""
    program = Program(numbers=dict(numbers or {}))
    files = []
    for path in map(Path, paths):
        if path.is_dir():
            program.s7_connections.update(settings_of(path).get("s7_connections", {}))
            found, more = sources_of(path)
            files += found
            program.numbers.update(more)
        else:
            files.append(path)
    texts = [f for f in files if f.suffix.lower() in SOURCES]
    xmls = [f for f in files if f.suffix.lower() == ".xml"]

    def place(path):  # short, where the files have a folder in common: a library may be on another drive
        try:
            return Path(path).resolve().relative_to(os.path.commonpath([str(f.resolve().parent) for f in files])).as_posix()
        except ValueError:
            return str(path)

    twice = []
    for path in texts:
        if path.suffix.lower() == ".awl":
            program.problems.append(f"{path.name}: STL is not run")
            continue
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        parsed = parse(text)
        mark_optimized(parsed, text)  # "S7_Optimized_Access", for AT, absolute addresses, PEEK/POKE and S7
        for block in parsed:
            block.file = str(path)
            if block.partial:
                program.problems.append(f"{path.name}: {block.name} has statements the parser skipped")
            for name, pos in block.unquoted if block.kind in ("OB", "FB", "FC") else ():
                if name.upper() in REFUSED_DECLARATION:
                    program.problems.append(f"{path.name}:{pos[0]}: {name} is a reserved word: TIA refuses a variable of this name")
            kept = program.types if block.kind == "UDT" else program.blocks
            first = kept.get(block.name.upper())
            if first is not None and Path(first.file) != path:
                twice.append(f"{block.name} ({place(first.file)} and {place(path)})")
            kept[block.name.upper()] = block
    if twice:  # running one of them without saying which would test another program than the one meant
        raise Unsupported(f"declared twice: {'; '.join(twice[:3])}{' and more' if len(twice) > 3 else ''}. "
                          "This looks like more than one project, or a block that a library has too: keep one of them")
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
                    program.tags[name.upper()] = Tag(name, ("named", type_.strip('"'), True), found)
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
