"""Who uses a name, where names are, and who calls whom: references, workspace symbols and the call
hierarchy of the language server, for SCL sources and LAD/FBD blocks as SimaticML.

A use counts when it resolves (navigate.Index) to the same declaration as the name asked about: a local
#count of one block is not another block's #count, and "DB".speed is not "Other".speed.

Places are (path, line, column, length), lines and columns from 1.
"""
import re
from dataclasses import dataclass
from pathlib import Path

from . import ladder, xmltree
from .navigate import Index, bare, project

SOURCES = (".scl", ".udt", ".db")


@dataclass(frozen=True)
class Place:
    path: Path
    line: int
    column: int
    length: int


def _same(a, b):
    return a is not None and b is not None and Path(a.path).resolve() == Path(b.path).resolve() \
        and (a.line, a.column) == (b.line, b.column)


def _text(path, documents):
    for uri_path, text in (documents or {}).items():
        if Path(uri_path).resolve() == Path(path).resolve():
            return text
    return Path(path).read_text(encoding="utf-8-sig", errors="replace")


def _files(workspace, near=None):
    return workspace.files(near)


# ---- references ----
def declaration_at(index, line, column):
    """The Target of a declaration written at the place: a variable, or a member of a UDT, DB or struct."""
    from .navigate import Target, shown

    def walk(variables, owner):
        for variable in variables.values():
            if variable.pos[0] == line and variable.pos[1] <= column < variable.pos[1] + len(variable.name) + 2:
                return Target(index.path, variable.pos[0], variable.pos[1], len(variable.name),
                              f"{variable.name} : {shown(variable.type)}")
            if isinstance(variable.type, tuple) and variable.type[0] == "struct":
                found = walk(variable.type[1], owner)
                if found:
                    return found
        return None

    for block in index.local:
        found = walk(block.vars, block)
        if found is None and isinstance(block.type, tuple) and block.type[0] == "struct":
            found = walk(block.type[1], block)
        if found:
            return found
    return None


def references(workspace, path, text, line, column, include_declaration=True, documents=None):
    """[Place] of every use of the name at (line, column) of path, its declaration first when asked."""
    index = Index(workspace, path, text)
    target = index.definition(line, column) or declaration_at(index, line, column)
    if target is None:
        return []
    at = index.token_at(line, column)
    name = bare(index.stream[at][1]).upper() if at is not None else ""
    if not name:
        return []
    found = []
    if include_declaration:
        found.append(Place(Path(target.path), target.line, target.column, target.length))
    documents = documents or {}
    for other in _files(workspace, path):
        try:
            content = text if Path(other).resolve() == Path(path).resolve() else _text(other, documents)
        except OSError:
            continue
        if name not in content.upper():
            continue
        if other.suffix.lower() in SOURCES:
            found += _scl_uses(workspace, other, content, name, target)
        elif other.suffix.lower() == ".xml" and "SW.Blocks." in content:
            found += _lad_uses(workspace, other, content, name, target)
    unique, seen = [], set()
    for place in found:
        key = (str(Path(place.path).resolve()), place.line, place.column)
        if key not in seen:
            seen.add(key)
            unique.append(place)
    return unique


def _scl_uses(workspace, path, text, name, target):
    index = Index(workspace, path, text)
    uses = []
    for position, (kind, value, line, column) in enumerate(index.stream):
        if kind in ("word", "local", "quoted") and bare(value).upper() == name:
            if _same(index.definition(line, column), target):
                uses.append(Place(Path(path), line, column + (1 if kind == "quoted" else 0), len(bare(value))))
    return uses


def _lad_uses(workspace, path, text, name, target):
    """Global operands of LAD/FBD networks ("DB".member, "Tag"), resolved as the same text in SCL would be."""
    try:
        root = xmltree.parse(text.encode("utf-8"))
    except ValueError:
        return []
    lines = text.splitlines()
    uses = []
    for access in root.iter("Access"):
        if access.attrs.get("Scope") != "GlobalVariable":
            continue
        symbol = access.find("Symbol")
        components = symbol.all("Component") if symbol is not None else []
        names = [c.attrs.get("Name", "") for c in components]
        for n, component in enumerate(components):
            if names[n].upper() != name:
                continue
            # the same chain written in SCL, resolved in a scratch text next to this file
            chain = f'"{names[0]}"' + "".join(f".{m}" for m in names[1:n + 1])
            scratch = f'FUNCTION "__probe" : Void\nBEGIN\n   {chain};\nEND_FUNCTION\n'
            column = len(chain) - len(names[n]) + 4
            if _same(Index(workspace, path, scratch).definition(3, column), target):
                row = lines[component.line - 1] if component.line - 1 < len(lines) else ""
                hit = row.find(f'Name="{names[n]}"', max(0, component.column - 1))
                uses.append(Place(Path(path), component.line, (hit + 7) if hit >= 0 else component.column, len(names[n])))
    return uses


# ---- workspace symbols ----
KINDS = {"FB": 5, "FC": 12, "OB": 24, "DB": 13, "UDT": 23}  # class, function, event, variable, struct


def symbols(workspace, query, limit=200):
    """[{name, kind, path, line, column, detail}] of blocks, data types and tags whose name contains query."""
    wanted = (query or "").lower()
    listed = project(workspace)
    found = []
    for block in listed["blocks"]:
        if wanted in block["name"].lower():
            found.append({"name": block["name"], "kind": block["kind"], "path": block["path"],
                          "line": block["line"], "column": block["column"], "detail": block["kind"]})
    for tag in listed["tags"]:
        if wanted in tag["name"].lower():
            found.append({"name": tag["name"], "kind": "TAG", "path": tag["path"], "line": tag["line"],
                          "column": tag["column"], "detail": f"tag {tag['type']} {tag['address']}".strip()})
    found.sort(key=lambda s: (not s["name"].lower().startswith(wanted), s["name"].lower()))
    return found[:limit]


# ---- call hierarchy ----
def callable_at(workspace, path, text, line, column):
    """(path, Block) of the FB, FC or OB named at the place (a block's name, an instance, an instance DB)."""
    index = Index(workspace, path, text)
    at = index.token_at(line, column)
    if at is None:
        return None
    name = bare(index.stream[at][1]).upper()
    if name in index.blocks:
        found_path, block = index.blocks[name]
        if block.kind in ("FB", "FC", "OB"):
            return found_path, block
        if block.kind == "DB":
            return index.block_of_type(block.type)
    found = index.called_block(at)
    if found and found[1].kind in ("FB", "FC"):
        return found
    return None


def calls_in(workspace, path, text):
    """{caller name: (caller Block, [(callee path, callee Block, Place of the call)])} for the blocks of one file."""
    out = {}
    if Path(path).suffix.lower() == ".xml":
        try:
            blocks = ladder.read(text.encode("utf-8"))
        except ValueError:
            return out
        index = Index(workspace, path, "")
        for block in blocks:
            calls = []
            for network in getattr(block, "networks", []):
                for part in network.parts.values():
                    if part.call:
                        callee = index.blocks.get(part.call["name"].upper())
                        if callee and callee[1].kind in ("FB", "FC"):
                            calls.append((callee[0], callee[1], Place(Path(path), part.line, part.column, len(part.name))))
            out[block.name] = (block, calls)
        return out
    index = Index(workspace, path, text)
    starts = sorted((b.pos[0], b) for b in index.local)
    for n, (line, block) in enumerate(starts):
        end = starts[n + 1][0] if n + 1 < len(starts) else 10 ** 9
        calls = []
        for at, (kind, value, token_line, token_column) in enumerate(index.stream):
            if not (line <= token_line < end) or kind not in ("word", "local", "quoted"):
                continue
            if at + 1 < len(index.stream) and index.stream[at + 1][1] == "(":
                callee = index.called_block(at)  # a block, an instance DB, or the end of "#a.b" chain
                if callee and callee[1].kind in ("FB", "FC"):
                    calls.append((callee[0], callee[1], Place(Path(path), token_line, token_column, len(bare(value)))))
        out[block.name] = (block, calls)
    return out


def outgoing(workspace, path, block_name, documents=None):
    """[(callee path, callee Block, [Place])] that the block calls."""
    text = _text(path, documents)
    found = calls_in(workspace, path, text).get(block_name) or (None, [])
    grouped = {}
    for callee_path, callee, place in found[1]:
        grouped.setdefault(callee.name.upper(), (callee_path, callee, []))[2].append(place)
    return list(grouped.values())


def incoming(workspace, block_name, documents=None, near=None):
    """[(caller path, caller Block, [Place])] of the blocks that call the block."""
    wanted = block_name.upper()
    out = []
    for path in _files(workspace, near):
        if path.suffix.lower() not in SOURCES + (".xml",):
            continue
        try:
            text = _text(path, documents)
        except OSError:
            continue
        if path.suffix.lower() == ".xml" and "SW.Blocks." not in text:
            continue
        for caller_name, (caller, calls) in calls_in(workspace, path, text).items():
            places = [place for _, callee, place in calls if callee.name.upper() == wanted]
            if places:
                out.append((path, caller, places))
    return out
