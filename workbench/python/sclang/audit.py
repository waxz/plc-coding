"""Checks every source of a folder at once, and what only shows across files.

    python -m sclang.audit <folder> [<folder> ...]      (exit code 1 when there are errors)
"""
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from . import addresses, analyse, ladder, plcs, writes
from .project import Workspace
from .semantics import NOT_ALONE, REFUSED_TAG


def scope(path, owners=None):
    """Names must be unique within one PLC: its folder (plcs.py), otherwise one folder."""
    return (owners or plcs.Owners()).of(path) or path.parts[:-1]


def tag_names(path):
    """(name, line) of the tags and constants of a tag table."""
    lines = path.read_text(encoding="utf-8-sig", errors="replace").split("\n")
    used = 0
    for element in ET.parse(path).getroot().iter():
        if element.tag in ("SW.Tags.PlcTag", "SW.Tags.PlcUserConstant"):
            name = element.findtext("./AttributeList/Name")
            if name:
                escaped = name.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                used = next((n for n in range(used, len(lines)) if f"<Name>{escaped}</Name>" in lines[n]), used)
                yield name, used + 1


ADDRESS = re.compile(r"%([IQM])([XBWDL]?)(\d+)(?:\.([0-7]))?$")
WIDTH = {"B": 8, "W": 16, "D": 32, "L": 64}


def bits(address):
    """(area, first bit, after the last bit) of "%MW10", or None."""
    found = ADDRESS.match((address or "").upper())
    if not found:
        return None
    area, size, byte, bit = found.groups()
    if bit is not None:
        return (area, int(byte) * 8 + int(bit), int(byte) * 8 + int(bit) + 1) if size in ("", "X") else None
    return (area, int(byte) * 8, int(byte) * 8 + WIDTH[size]) if size in WIDTH else None


def table_tags(path):
    """{name: (data type, address)} of the tags of a tag table."""
    return {element.findtext("./AttributeList/Name"): (element.findtext("./AttributeList/DataTypeName"),
                                                        element.findtext("./AttributeList/LogicalAddress"))
            for element in ET.parse(path).getroot().iter("SW.Tags.PlcTag")}


def twice(entries):
    """A block or data type that a PLC has from two places: its own files and a library, or two libraries."""
    found = []
    for where in entries:
        folder = Path(*where)
        try:
            listed = plcs.libraries_of(folder)
        except ValueError:
            continue
        if not listed:
            continue
        sources = [("", entries[where])]
        for library in listed:
            inside = {f.resolve() for f in plcs.files_of(library)}
            sources.append((library["name"], [(path, b) for other, held in entries.items() for path, b in held
                                              if Path(path).resolve() in inside]))
        first = {}
        for name, held in sources:
            for path, block in held:
                other = first.setdefault(block.name.lower(), (name, path, block))
                if name != other[0]:  # said at the PLC's own file, which is the one to remove
                    at, its = other[1:] if other[0] == "" else (path, block)
                    found.append({"file": str(at), "line": its.pos[0], "column": its.pos[1], "severity": "error",
                                  "message": f'"{its.name}" is in the library {name} too: {folder.name} can have only one of them'})
    return found


_QUOTED = re.compile(r'"([^"\n]+)"|&quot;([^&\n]+)&quot;')


def left_out(entries, names):
    """A block that the PLC uses and has not imported from a library of its project."""
    found = []
    for where, held in entries.items():
        folder = Path(*where)
        try:
            missing, gone = plcs.not_imported(folder)
        except (OSError, ValueError):
            continue
        for name, library in gone:
            found.append({"file": str(plcs.project_of(folder)[0] / plcs.PROJECT), "line": 1, "column": 1, "severity": "error",
                          "message": f'{folder.name} imports "{name}", and the library {library} has no such block'})
        missing = {low: value for low, value in missing.items() if (where, low) not in names}
        for path in sorted({path for path, _ in held}) if missing else ():
            text, said = Path(path).read_text(encoding="utf-8-sig", errors="replace"), set()
            for number, line in enumerate(text.split("\n"), 1):
                for use in _QUOTED.finditer(line.split("//")[0]):
                    name, library = missing.get((use[1] or use[2]).lower(), ("", ""))
                    if name and name not in said:
                        said.add(name)
                        found.append({"file": str(path), "line": number, "column": use.start() + 1, "severity": "error",
                                      "message": f'"{name}" is not imported: it is in the library {library}. Choose it for {folder.name} under Shared libraries'})
    return found


def audit(roots):
    """{"files": count, "findings": [{file, line, column, severity, message}]}"""
    workspace = Workspace(roots)
    owners = plcs.Owners()
    findings, names, count, memory = [], {}, 0, {}
    entries = {}  # scope -> [(path, Block)], for the checks across files
    unused = set().union(*(plcs.unused_files(root) for root in roots if Path(root).is_dir()))  # of a library, and of no PLC
    for path, blocks, tags in sorted(workspace.contents(), key=lambda entry: str(entry[0])):
        if unused and Path(path).resolve() in unused:
            continue
        declared = []
        if tags is not None:
            count += 1
            declared = [("tag", name, line, 1) for name, line in tag_names(path)]
            lines = dict(tag_names(path))
            symbols = workspace.symbols(path)
            for name, (type_name, address) in table_tags(path).items():
                where, problem = addresses.read(address)
                line = lines.get(name, 1)
                unknown = addresses.type_problem(type_name, symbols)
                if unknown:
                    findings.append({"file": str(path), "line": line, "column": 1, "severity": unknown[0], "message": f'"{name}": {unknown[1]}'})
                if problem:
                    findings.append({"file": str(path), "line": line, "column": 1, "severity": "error",
                                     "message": f'"{name}": {problem}'})
                    continue
                if where is None:
                    continue
                wrong = addresses.fits(type_name, where) or addresses.misplaced(type_name, where)
                if wrong:
                    findings.append({"file": str(path), "line": line, "column": 1, "severity": "error",
                                     "message": f'"{name}" ({address}): {wrong}'})
                where = addresses.span(type_name, where)
                taken = memory.setdefault(scope(path, owners), [])
                other = next((t for t in taken if where.overlaps(t[0]) and t[1] != name), None)
                if other:
                    findings.append({"file": str(path), "line": line, "column": 1, "severity": "warning",
                                     "message": f'"{name}" ({address}) shares memory with "{other[1]}" ({other[2]}): '
                                                "writing one changes the other"})
                taken.append((where, name, address))
        elif path.suffix.lower() == ".xml":
            if not blocks:
                continue
            count += 1
            symbols = workspace.symbols(path)
            for found in ladder.check(path.read_bytes(), symbols):
                findings.append({"file": str(path), **found})
            declared = [("data type" if b.kind == "UDT" else "block", b.name, *b.pos) for b in blocks]
        else:
            count += 1
            text = path.read_text(encoding="utf-8-sig", errors="replace")
            symbols = workspace.symbols(path)
            for found in analyse(text, symbols):
                findings.append({"file": str(path), **found})
            declared = [("data type" if b.kind == "UDT" else "block", b.name, *b.pos) for b in blocks]
        entries.setdefault(scope(path, owners), []).extend((path, b) for b in blocks)
        for kind, name, line, column in declared:
            if kind == "tag" and name.upper() in REFUSED_TAG | NOT_ALONE:
                refused = name.upper() in REFUSED_TAG
                findings.append({"file": str(path), "line": line, "column": column,
                                 "severity": "error" if refused else "warning",
                                 "message": f'"{name}" is the name of a system data type: TIA refuses it for a tag'
                                 if refused else f'the tag "{name}" works only in quotes: alone, TIA reads {name} as something else'})
            key = (scope(path, owners), name.lower())
            first = names.setdefault(key, (kind, path, line))
            if first[1:] != (path, line):
                findings.append({"file": str(path), "line": line, "column": column, "severity": "error",
                                 "message": f'the {kind} "{name}" has the same name as the {first[0]} in '
                                            f"{first[1].name}, line {first[2]}: names are not case-sensitive"})
    for where, blocks in entries.items():
        if blocks:
            findings += writes.project_findings(blocks, workspace.symbols(blocks[0][0]))
    apart = left_out(entries, names)
    said = {(f["file"], f["line"]) for f in apart}
    findings = [f for f in findings if (f["file"], f["line"]) not in said or "is not a block of the project" not in f["message"]]
    findings += twice(entries) + apart
    return {"files": count, "findings": findings}


def main(argv):
    result = audit(argv or ["."])
    for f in result["findings"]:
        print(f"{f['file']}:{f['line']}:{f['column']}: {f['severity']}: {f['message']}")
    errors = sum(f["severity"] == "error" for f in result["findings"])
    print(f"{result['files']} files: {errors} errors, {len(result['findings']) - errors} warnings")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
