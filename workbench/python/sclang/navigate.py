"""Where a name is declared: what "go to definition", hover and the outlines are made of.

Lines and columns count from 1, columns in characters.
"""
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from . import plcs
from .parser import Parser

SECTION_NAMES = {"VAR": "static", "VAR_INPUT": "input", "VAR_OUTPUT": "output", "VAR_IN_OUT": "in/out",
                 "VAR_TEMP": "temporary", "CONSTANT": "constant", "MEMBER": "member"}
KIND_NAMES = {"FB": "function block", "FC": "function", "OB": "organization block", "DB": "data block",
              "UDT": "data type"}


@dataclass
class Target:
    path: Path
    line: int
    column: int
    length: int
    label: str  # shown on hover


def bare(value):
    return value.lstrip("#").strip('"')


class Index:
    """The declarations of one open document and of the workspace around it."""

    def __init__(self, workspace, path, text):
        self.workspace, self.path = workspace, Path(path)
        parser = Parser(text)
        self.stream = parser.stream
        self.local = parser.blocks()
        self.blocks = {}  # upper-case name -> (path, Block); the open document first
        for block in self.local:
            self.blocks.setdefault(block.name.upper(), (self.path, block))
        for other, blocks, _ in workspace.contents(near=self.path):
            if other != self.path:
                for block in blocks:
                    self.blocks.setdefault(block.name.upper(), (other, block))

    # ---- finding what is under the cursor ----
    def token_at(self, line, column):
        for index, (kind, value, at_line, at_column) in enumerate(self.stream):
            if at_line == line and at_column <= column < at_column + len(value) \
                    and kind in ("word", "local", "quoted"):
                return index
        return None

    def current_block(self, line):
        inside = [b for b in self.local if b.pos[0] <= line]
        return inside[-1] if inside else None

    def definition(self, line, column):
        """The Target for the name at this place, or None."""
        index = self.token_at(line, column)
        if index is None:
            return None
        return self.parameter(index) or self.named(index)

    def chain_start(self, index):
        """The index of the first name of the "a.b[i].c" that ends at index."""
        while index >= 2 and self.stream[index - 1][1] == ".":
            index -= 2
            while self.stream[index][1] in ("]", "^"):
                if self.stream[index][1] == "^":
                    index -= 1
                    continue
                depth = 0
                while index > 0:
                    depth += {"]": 1, "[": -1}.get(self.stream[index][1], 0)
                    if not depth:
                        break
                    index -= 1
                index -= 1
        return index

    def parameter(self, index):
        """"name" in a call "block(name := x)": the parameter of the block that is called."""
        if index + 1 >= len(self.stream) or self.stream[index + 1][1] not in (":=", "=>") \
                or index == 0 or self.stream[index - 1][1] not in ("(", ","):
            return None
        depth, at = 0, index - 1
        while at >= 0:
            value = self.stream[at][1]
            if value == ";":
                return None
            if value in (")", "]"):
                depth += 1
            elif value in ("(", "["):
                if not depth:
                    break
                depth -= 1
            at -= 1
        if at <= 0 or self.stream[at][1] != "(":
            return None
        callee = self.called_block(at - 1)
        if not callee:
            return None
        path, block = callee
        variable = block.vars.get(bare(self.stream[index][1]).upper())
        return self.variable(path, variable, block) if variable else None

    def called_block(self, index):
        """(path, Block) that the chain ending at index calls: a block, or an instance of one."""
        start = self.chain_start(index)
        if start == index:
            found = self.blocks.get(bare(self.stream[index][1]).upper())
            if found and self.stream[index][0] != "local":
                path, block = found
                return self.block_of_type(block.type) if block.kind == "DB" else found
        target = self.named(index)
        if not target:
            return None
        variable = self.found_variable
        return self.block_of_type(variable.type) if variable else None

    def block_of_type(self, declared):
        if isinstance(declared, tuple) and declared[0] == "named":
            return self.blocks.get(declared[1].upper())
        return None

    def named(self, index):
        self.found_variable = None
        start = self.chain_start(index)
        kind, value, line, _ = self.stream[start]
        name = bare(value)
        block = self.current_block(line)
        variable = block.vars.get(name.upper()) if block else None
        # "x" in quotes is a variable only where it is declared; in the code it is a global
        if variable and kind == "quoted" and variable.pos != tuple(self.stream[start][2:]):
            variable = None
        if variable:
            found = (self.path, variable, block)
        elif kind == "local":
            if block and block.result and name.upper() == block.name.upper():
                return self.block(self.path, block)  # a function's return value
            return None
        elif name.upper() in self.blocks:
            path, other = self.blocks[name.upper()]
            if start == index:
                return self.block(path, other)
            found = (path, None, other)
        else:
            return self.tag(name) if start == index else None
        path, variable, owner = found
        declared = variable.type if variable else (owner.type if owner.kind == "DB" else None)
        members = owner.vars if not variable and owner.kind == "DB" and owner.type is None else None
        at = start
        while at < index:
            at += 1
            value = self.stream[at][1]
            if value == "[":
                depth = 0
                while at < index:
                    depth += {"[": 1, "]": -1}.get(self.stream[at][1], 0)
                    if not depth:
                        break
                    at += 1
                while isinstance(declared, tuple) and declared[0] == "array":
                    declared, members = declared[1], None
                    break
                continue
            if value == "^":  # what the reference refers to
                if not isinstance(declared, tuple) or declared[0] != "ref_to":
                    return None
                declared, members = declared[1], None
                continue
            if value != ".":
                return None
            at += 1
            if members is None:
                resolved = self.members(declared, path, owner)
                if not resolved:
                    return None
                members, path, owner = resolved
            variable = members.get(bare(self.stream[at][1]).upper())
            if not variable:
                return None
            declared, members = variable.type, None
        if not variable:
            return None
        self.found_variable = variable
        return self.variable(path, variable, owner)

    def members(self, declared, path, owner):
        """(members, the file and block that declare them) of a structured type."""
        for _ in range(8):  # a type that names itself must not loop
            if not isinstance(declared, tuple):
                return None
            if declared[0] == "struct":
                return declared[1], path, owner
            if declared[0] != "named" or declared[1].upper() not in self.blocks:
                return None
            path, owner = self.blocks[declared[1].upper()]
            if owner.kind == "FB" or (owner.kind == "DB" and owner.type is None):
                return owner.vars, path, owner
            declared = owner.type
        return None

    # ---- targets ----
    def variable(self, path, variable, owner):
        line, column = variable.pos
        label = f"{variable.name} : {shown(variable.type)}  ({SECTION_NAMES.get(variable.section, '')} of \"{owner.name}\")"
        return Target(path, line, column, len(variable.name), label)

    def block(self, path, block):
        line, column = block.pos
        return Target(path, line, column, len(block.name) + 2, f"{KIND_NAMES[block.kind]} \"{block.name}\"")

    def tag(self, name):
        for tag in tags(self.workspace, near=self.path):
            if tag["name"].upper() == name.upper():
                return Target(tag["path"], tag["line"], tag["column"], len(tag["name"]),
                              f"\"{tag['name']}\" : {tag['type']}  (tag {tag['address']})".replace("tag )", "constant)"))
        return None


def shown(declared):
    if isinstance(declared, str):
        return declared
    if not declared:
        return "?"
    if declared[0] == "array":
        return f"Array of {shown(declared[1])}"
    if declared[0] == "ref_to":
        return f"REF_TO {shown(declared[1])}"
    return "Struct" if declared[0] == "struct" else f'"{declared[1]}"'


def tags(workspace, near=None):
    """Every tag and user constant of the tag table files, with its place in the XML."""
    found = []
    for path, _, table in workspace.contents(near=near):
        if table is None:
            continue
        try:
            raw = path.read_text(encoding="utf-8-sig", errors="replace")
            root = ET.fromstring(raw.encode("utf-8"))
        except (OSError, ET.ParseError):
            continue
        lines = raw.splitlines()
        places = {}
        for number, line in enumerate(lines, 1):
            if match := re.search(r"<Name>(.*?)</Name>", line):
                places.setdefault(match[1], (number, match.start(1) + 1))
        for element in root.iter():
            if element.tag in ("SW.Tags.PlcTag", "SW.Tags.PlcUserConstant"):
                name = element.findtext("./AttributeList/Name") or ""
                escaped = name.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
                line, column = places.get(escaped) or places.get(name) or (1, 1)
                found.append({"name": name, "type": element.findtext("./AttributeList/DataTypeName") or "",
                              "address": element.findtext("./AttributeList/LogicalAddress") or "",
                              "path": path, "line": line, "column": column})
    return found


def outline(text):
    """The blocks of one document with their declarations, for the editor's outline."""
    parser = Parser(text)
    blocks = parser.blocks()
    last = max((t[2] for t in parser.stream), default=1)
    ends = [t[2] for t in parser.stream if t[1].upper().startswith("END_") and t[1].upper()[4:] in
            ("FUNCTION", "FUNCTION_BLOCK", "ORGANIZATION_BLOCK", "DATA_BLOCK", "TYPE")]
    out = []
    for block in blocks:
        members = block.vars.values() if block.kind != "UDT" or not isinstance(block.type, tuple) \
            or block.type[0] != "struct" else block.type[1].values()
        out.append({"name": block.name, "kind": block.kind, "line": block.pos[0], "column": block.pos[1],
                    "end": next((e for e in ends if e >= block.pos[0]), last),
                    "children": [{"name": v.name, "kind": shown(v.type), "section": SECTION_NAMES.get(v.section, ""),
                                  "line": v.pos[0], "column": v.pos[1]} for v in members]})
    return out


def project(workspace):
    """Every block, data type and tag of the workspace, one entry per name, for the side bar."""
    blocks = {}
    owners = plcs.Owners()  # two PLCs may both have a "Main": each is listed
    for path, found, _ in workspace.contents():
        for block in found:
            blocks.setdefault((owners.of(path), block.name.upper()), {"name": block.name, "kind": block.kind, "path": path,
                                                   "line": block.pos[0], "column": block.pos[1]})
    listed = {}
    for tag in tags(workspace):
        listed.setdefault((owners.of(tag["path"]), tag["name"].upper()), tag)
    return {"blocks": sorted(blocks.values(), key=lambda b: b["name"].lower()),
            "tags": sorted(listed.values(), key=lambda t: t["name"].lower())}
