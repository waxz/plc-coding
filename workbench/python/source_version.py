"""The checksum of a PLC's sources inside its own program, so that a PLC says which sources it runs.

Two blocks, added once to the PLC's files (add()): the data block "SourceVersion" with the member checksum, and the
organization block "WriteSourceVersion", one more program cycle OB, that writes it. An OB and not a start value: a download
in RUN leaves the values of a data block as they are. Nothing of the person's program is changed.

Each push puts the checksum of what TIA then holds into the OB (project_sync._send). check() compares three: the
checksum of the files as they are, the one that was pushed last, and the one the PLC says it runs.

The checksum is over every block, data type and tag table, libraries included, comments too; not over watch tables, which a
PLC does not hold, nor over these two blocks. Where a file lies and its line ends make no difference.
"""
import hashlib
import re
import time
from pathlib import Path

DB, OB, MEMBER = "SourceVersion", "WriteSourceVersion", "checksum"
NAME = f'"{DB}".{MEMBER}'
FILES = {f"{DB}.db": f"""DATA_BLOCK "{DB}"
{{ S7_Optimized_Access := 'FALSE' }}
VERSION : 0.1
NON_RETAIN
   STRUCT
      {MEMBER} : String[16];   // of the sources this program was made from: {OB} writes it
   END_STRUCT;
BEGIN
END_DATA_BLOCK
""", f"{OB}.scl": f"""ORGANIZATION_BLOCK "{OB}"
TITLE = "Main Program Sweep (Cycle)"
{{ S7_Optimized_Access := 'TRUE' }}
VERSION : 0.1
BEGIN
   // PLC Proof writes the checksum of the sources here with each push: do not change it
   {NAME} := '';
END_ORGANIZATION_BLOCK
"""}
WRITTEN = re.compile(rf"""("{DB}"\s*\.\s*"?{MEMBER}"?\s*:=\s*)'([^'\n]*)'""", re.I)


def checksum(texts):
    """texts: {file: text} of one PLC, as Folder.sources() gives them."""
    from project_sync import blank, canonical, declares, is_default
    parts = []
    for relative, text in texts.items():
        if text is None or "/watch/" in f"/{relative}" or is_default(relative) and blank(text):
            continue
        text = text.lstrip("\ufeff").replace("\r\n", "\n")
        names = sorted(f"{kind} {name}" for kind, name in declares(relative, text))
        if names and all(n.split(" ", 1)[1] in (DB.lower(), OB.lower()) for n in names):
            continue
        plain = canonical(text) or "\n".join(line.rstrip() for line in text.strip().split("\n"))
        parts.append(f"{', '.join(names) or Path(relative).name} {hashlib.sha256(plain.encode('utf-8')).hexdigest()}")
    return hashlib.sha256("\n".join(sorted(parts)).encode("utf-8")).hexdigest()[:12]


def find(texts):
    """(the file with the OB, the checksum in it), or (None, "")"""
    from project_sync import declares
    for relative, text in texts.items():
        if relative.lower().endswith(".scl") and ("block", OB.lower()) in declares(relative, text):
            said = WRITTEN.search(text)
            return relative, said[2] if said else ""
    return None, ""


def written(text, value):
    """The OB's text with this checksum."""
    made, times = WRITTEN.subn(lambda m: f"{m[1]}'{value}'", text, count=1)
    if not times:
        raise ValueError(f'"{OB}" does not write {NAME} any more: delete its file and add the source version again')
    return made


def pushed(folder, device, sent):
    """The checksum of what TIA holds after a push. sent: {file: its text in TIA now}. A changed file that was not sent
    counts as TIA has it."""
    from project_sync import read
    changed, texts = set(folder.changed()), {}
    for relative, text in folder.sources(device).items():
        if relative in folder.linked:  # it stays as it is in the library's folder
            texts[relative] = text if relative in sent or relative not in changed else read(folder.state / "sent" / relative)
        else:
            texts[relative] = sent[relative] if relative in sent else read(folder.base(relative)) if relative in changed else text
    return checksum(texts)


def _place(root, device):
    from project_sync import Folder
    folder = Folder(root)
    device = device or folder.manifest["device"] or next(iter(folder.folders), "")
    return folder, device, folder.sources(device)


def add(root, device=None):
    """Writes the two files beside the PLC's other blocks. The next push brings them into TIA."""
    from project_sync import declares, write
    folder, device, texts = _place(root, device)
    there = {name: r for r, text in texts.items() for kind, name in declares(r, text) if kind == "block"}
    taken = [f'"{n}" ({there[n.lower()]})' for n in (DB, OB) if n.lower() in there]
    if taken:
        raise ValueError(f"the program has {' and '.join(taken)} already")
    main = next((r for r, text in texts.items() if re.search(r'^\s*ORGANIZATION_BLOCK\s+"', text, re.M)), None)
    into = (folder.root / main).parent if main and main not in folder.linked else folder.root / folder.of(device) / "blocks"
    made = []
    for name, text in FILES.items():
        write(into / name, text)
        made.append((into / name).relative_to(folder.root).as_posix())
    refresh(root, device)
    return made


def refresh(root, device=None):
    """Puts the files' checksum into the OB's file when another one is there. Whether it did."""
    from project_sync import write
    folder, device, texts = _place(root, device)
    relative, held = find(texts)
    now = checksum(texts)
    if not relative or held == now:
        return False
    write(folder.inside(relative), written(texts[relative], now))
    return True


def check(root, device=None, url="", wait=0, opener=None):
    """{"there": is it in the program, "files", "pushed", "plc": what the PLC says, None: not read, "why", "same"}
    wait: seconds to go on asking, as a PLC answers a moment after a download."""
    folder, device, texts = _place(root, device)
    relative, held = find(texts)
    found = {"device": device, "there": bool(relative), "file": relative, "files": checksum(texts), "pushed": held, "plc": None, "why": "", "same": None}
    if not relative or not url:
        return found
    import plc_watch
    if opener is None:
        names = plc_watch.Names(folder.root / folder.of(device)) if plc_watch.over_s7(url) else None
        opener = lambda: plc_watch.open_source(url, names=names)  # noqa: E731
    end = time.monotonic() + wait
    while True:
        source = None
        try:
            source = opener()
            values, errors = plc_watch.read_each(source, [NAME])
            found.update(plc=values.get(NAME), why=errors.get(NAME, ""))
        except Exception as error:
            found.update(plc=None, why=plc_watch.explain(error, url))
        finally:
            if source is not None:
                source.close()
        found["same"] = None if found["plc"] is None else found["plc"] == found["files"]
        if found["same"] or time.monotonic() >= end:
            return found
        time.sleep(1)
