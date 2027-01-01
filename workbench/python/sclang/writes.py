"""What blocks write, and checks that need the whole project: an input tag written by the program,
one output written in several places, absolute access into an optimized data block.
"""
import re

from . import addresses
from .check import COMMENT as BLOCK_COMMENT
from .ladder import writes as ladder_writes

OPTIMIZED = re.compile(r'(FUNCTION_BLOCK|DATA_BLOCK|FUNCTION|ORGANIZATION_BLOCK)\s+"([^"]+)"'
                       r'(?:(?!\b(?:BEGIN\b|END_|VAR|STRUCT\b|FUNCTION|ORGANIZATION_BLOCK|DATA_BLOCK))[^{])*?\{([^}]*)\}', re.S)  # not the next block's
ATTRIBUTE = re.compile(r"S7_Optimized_Access\s*:=\s*'(TRUE|FALSE)'", re.I)
ABSOLUTE = re.compile(r'%DB(\d+)\.DB[XBWDL]\d+(?:\.\d)?|"([^"]+)"\.DB[XBWDL]\d+(?:\.\d)?|"([^"]+)"\.%DB[XBWDL]\d+(?:\.\d)?', re.I)
COMMENT = re.compile(rf"//[^\n]*|{BLOCK_COMMENT}", re.S)


def mark_optimized(blocks, text):
    """Sets .optimized (True, False or None when not written) on blocks parsed from SCL source."""
    written = {}
    for found in OPTIMIZED.finditer(text):
        value = ATTRIBUTE.search(found.group(3))
        if value:
            written[found.group(2).upper()] = value.group(1).upper() == "TRUE"
    for block in blocks:
        if not hasattr(block, "optimized"):
            block.optimized = written.get(block.name.upper())


def optimized(block, symbols):
    """Whether a data block has optimized access; an instance DB follows its FB. None: not known."""
    value = getattr(block, "optimized", None)
    if value is None and isinstance(block.type, tuple) and block.type[0] == "named":
        owner = symbols.blocks.get(block.type[1].upper())
        value = getattr(owner, "optimized", None) if owner is not None else None
    return value


def absolute_access(text, symbols):
    """Findings for %DBn.DBX.. and "DB".DBX.. into a data block with optimized access,
    and for "DB".DBX.. without the % into one with standard access: V21 finds no such tag."""
    found = []
    clean = COMMENT.sub(lambda m: re.sub(r"[^\n]", " ", m.group()), text.replace("\r\n", "\n").lstrip("﻿"))
    numbers = {getattr(b, "number", None): b for b in symbols.blocks.values() if b.kind == "DB" and getattr(b, "number", None)}
    for match in ABSOLUTE.finditer(clean):
        number, name = match.group(1), match.group(2) or match.group(3)
        block = numbers.get(int(number)) if number else symbols.blocks.get(name.upper())
        if block is None or block.kind != "DB":
            continue
        symbolic = match.group(2) and optimized(block, symbols) is False
        if symbolic and block.type is None and match.group().split(".")[1].upper() in block.vars:
            continue  # a member of that name
        if not symbolic and optimized(block, symbols) is not True:
            continue
        line = clean.count("\n", 0, match.start()) + 1
        column = match.start() - (clean.rfind("\n", 0, match.start()) + 1) + 1
        found.append({"line": line, "column": column, "severity": "error",
                      "message": f'{match.group()}: TIA takes no address after a block\'s name; write the block\'s number, as '
                                 f'%DB1.{match.group().split(".", 1)[1]}, or use its symbols' if symbolic else
                                 f'{match.group()}: "{block.name}" has optimized block access, so it has no '
                                 "absolute addresses; use its symbols, or turn optimized access off"})
    return found


def _path(ref):
    """'"Tag".a.b' or '#x.y' of a reference, up to its first index; None for anything else."""
    if ref[0] != "ref":
        return None
    kind, name = ref[1]
    if kind not in ("quoted", "local") or any(step[0] == "deref" for step in ref[2]):
        return None  # (what a reference refers to is not known here)
    text = f'"{name}"' if kind == "quoted" else f"#{name}"
    for step in ref[2]:
        if step[0] != "member":
            break
        text += "." + step[1]
    return text


def scl_writes(block):
    """[(path, how, line)] of the variables an SCL block assigns, in all branches. how: ":=", or "S"/"R"
    for TRUE/FALSE written as a constant, which, like set and reset coils, is a handshake rather than
    a second owner."""
    found = []

    def walk(nodes):
        for node in nodes or []:
            kind = node[0]
            if kind == "assign":
                value = node[3] if len(node) > 3 else None
                constant = value is not None and value[0] == "lit" and str(value[2]).upper() in ("TRUE", "FALSE", "1", "0") \
                    and value[1] == "Bool"
                how = ("S" if str(value[2]).upper() in ("TRUE", "1") else "R") if constant else ":="
                for target in node[1]:
                    path = _path(target)
                    if path:
                        found.append((path, how, target[3][0]))
            elif kind == "if":
                for _, body in node[1]:
                    walk(body)
                walk(node[2])
            elif kind == "case":
                walk(node[2])
            elif kind == "for":
                walk(node[3])
            elif kind == "while":
                walk(node[2])
    walk(block.body)
    return found


def collect(entries):
    """entries: [(path of file, Block)] -> [(file, block name, target path, how, where, line)]."""
    found = []
    for file, block in entries:
        if getattr(block, "networks", None):
            for operand, how, network, line in ladder_writes(block):
                if operand.scope == "GlobalVariable" and operand.path:
                    found.append((file, block.name, operand.text, how, f"network {network}", line))
        elif block.kind in ("OB", "FB", "FC"):
            for path, how, line in scl_writes(block):
                if path.startswith('"'):
                    found.append((file, block.name, path, how, None, line))
    return found


def project_findings(entries, symbols):
    """Input tags that the program writes, and outputs written in more than one place."""
    out = []
    by_target = {}
    for file, block, target, how, where, line in collect(entries):
        root = target.split(".")[0].strip('"').upper()
        written = symbols.addresses.get(root)
        address = addresses.read(written)[0] if written else None
        if address is not None and address.area == "I":
            out.append({"file": str(file), "line": line, "column": 1, "severity": "warning",
                        "message": f'{target} is an input ({written}): the next input update overwrites what is written'})
        if how == ":=":
            by_target.setdefault(target.upper(), []).append((file, block, where, line, target))
    for writers in by_target.values():
        places = {(str(f), b, w) for f, b, w, _, _ in writers}
        if len(places) < 2:
            continue  # one SCL block may assign in several branches; that is one place
        shown = ", ".join(f"{b}{' ' + w if w else ''} (line {l})" for f, b, w, l, _ in writers)
        for file, block, where, line, target in writers:
            out.append({"file": str(file), "line": line, "column": 1, "severity": "warning",
                        "message": f"{target} is written in {len(writers)} places: {shown}; the last one in the "
                                   "scan wins"})
    return out
