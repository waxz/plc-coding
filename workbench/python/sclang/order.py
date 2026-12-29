"""In which order TIA can take the sources of a PLC: from what each declares and what it uses, offline.

    python -m sclang.order <PLC folder>      the order, and what waits for what

A use is firm where TIA refuses the source without it: a PLC data type, the FB of an instance data block, what an
interface is declared with. What the code or a ladder network names is loose: it comes first where that is possible, and
gives way in a circle (a block that uses the instance data block of its own FB, two blocks that call each other).
"""
import re
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

SOURCES = (".udt", ".scl", ".awl", ".db")
DECLARED = re.compile(r'^[ \t]*(FUNCTION_BLOCK|FUNCTION|ORGANIZATION_BLOCK|DATA_BLOCK|TYPE)\s+"([^"\n]+)"', re.M | re.I)
NOISE = re.compile(r"""//[^\n]*|\(\*.*?\*\)|/\*.*?\*/|'(?:\$.|[^'$\n])*'|("[^"\n]*")""", re.S)
QUOTED = re.compile(r'"([^"\n]+)"')
BODY = re.compile(r"^[ \t]*BEGIN\b", re.M | re.I)


@dataclass
class Source:
    rank: int                                   # of those that are ready: types, tags, code, data, ladder, watch tables
    declares: set = field(default_factory=set)  # names in small letters
    firm: set = field(default_factory=set)
    loose: set = field(default_factory=set)


def _small(names):
    return {n.lower() for n in names if n}


def _text(suffix, text):
    text = NOISE.sub(lambda m: m[1] or " ", text)
    heads = list(DECLARED.finditer(text))
    source = Source({".udt": 0, ".db": 3}.get(suffix, 2), _small(h[2] for h in heads))
    for head, after in zip(heads, [*heads[1:], None]):
        part = text[head.end():after.start() if after else len(text)]
        begin = BODY.search(part)
        source.firm |= _small(QUOTED.findall(part[:begin.start()] if begin else part))
        source.loose |= _small(QUOTED.findall(part[begin.end():])) if begin else set()
    return source


def _xml(relative, text):
    where = f"/{relative}"
    source = Source(5 if "/watch/" in where else 4 if "/blocks/" in where else 1)
    try:
        root = ET.fromstring(text.encode("utf-8"))
    except ET.ParseError:
        source.declares.add(Path(relative).stem.lower())
        return source
    if source.rank == 1:
        for tag in root.iter():
            if tag.tag in ("SW.Tags.PlcTag", "SW.Tags.PlcUserConstant"):
                source.declares |= _small([tag.findtext("./AttributeList/Name")])
                source.firm |= _small(QUOTED.findall(tag.findtext("./AttributeList/DataTypeName") or ""))
        return source
    if source.rank == 5:
        return source  # after everything else already
    block = next((e for e in root if e.tag.startswith("SW.Blocks.")), None)
    source.declares |= _small([block.findtext("./AttributeList/Name") if block is not None else Path(relative).stem])
    for element in root.iter():
        kind = element.tag.rsplit("}", 1)[-1]
        if kind == "Member":
            source.firm |= _small(QUOTED.findall(element.get("Datatype") or ""))
        elif kind == "CallInfo":
            source.loose |= _small([element.get("Name")])
        elif kind in ("Access", "Instance") and element.get("Scope") in ("GlobalVariable", "GlobalConstant"):
            named = next((e for e in element.iter() if e.tag.rsplit("}", 1)[-1] in ("Component", "Constant") and e.get("Name")), None)
            source.loose |= _small([named.get("Name")] if named is not None else [])
    return source


def read(relative, text):
    """What one source file declares and uses. relative: its path, which says what an .xml is (blocks/, tags/, watch/)."""
    relative = str(relative).replace("\\", "/")
    suffix = Path(relative).suffix.lower()
    return _text(suffix, text) if suffix in SOURCES else _xml(relative, text)


def needs(sources):
    """{file: ({files it needs firmly}, {files it needs loosely})}. sources: {file: Source}."""
    owner = {name: file for file, source in sources.items() for name in source.declares}
    found = {}
    for file, source in sources.items():
        firm = {owner[n] for n in source.firm if n in owner} - {file}
        found[file] = firm, {owner[n] for n in source.loose if n in owner} - {file} - firm
    return found


def order(sources):
    """(the files with each after what it needs, [files whose loose uses could not all come first])."""
    waits = {file: (set(firm), set(loose)) for file, (firm, loose) in needs(sources).items()}
    done, circles = [], []
    while waits:
        key = lambda f: (sources[f].rank, str(f))  # noqa: E731
        ready = [f for f, (firm, loose) in waits.items() if not firm and not loose]
        if ready:
            file = min(ready, key=key)
        else:  # a circle: only files that lie on it, not those that merely wait for it
            def reach(start):
                seen, open_ = set(), [start]
                while open_:
                    for other in set().union(*waits[open_.pop()]) - seen:
                        seen.add(other)
                        open_.append(other)
                return seen
            on = [f for f in waits if f in reach(f)]
            possible = [f for f in on if not waits[f][0]] or on
            file = min(possible, key=lambda f: (len(waits[f][0]), len(waits[f][1]), key(f)))
            circles.append(file)
        done.append(file)
        del waits[file]
        for firm, loose in waits.values():
            firm.discard(file)
            loose.discard(file)
    return done, circles


def main(argv=None):
    folder = Path((argv or sys.argv[1:])[0])
    files = {p.relative_to(folder).as_posix(): p for p in sorted(folder.rglob("*"))
             if p.suffix.lower() in (*SOURCES, ".xml") and not any(part.startswith(".") for part in p.relative_to(folder).parts)}
    sources = {name: read(name, p.read_text(encoding="utf-8-sig", errors="replace")) for name, p in files.items()}
    links, (listed, circles) = needs(sources), order(sources)
    for number, name in enumerate(listed, 1):
        after = sorted(set().union(*links[name]))
        print(f"{number:3} {name}{'   after ' + ', '.join(after) if after else ''}{'   (in a circle)' if name in circles else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
