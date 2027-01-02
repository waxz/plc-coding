"""Language server over stdio for SCL, UDT and DB files: the offline check's findings, completion,
signature help, go to definition, hover and the outline.

    python -m sclang.lsp        (set SCLANG_LOG to a file to see what it is asked)
"""
import json
import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import url2pathname

from . import addresses, analyse, completion, lad2scl, ladder, navigate, online, references
from .symbols import Symbols
from .project import Workspace

SEVERITY = {"error": 1, "warning": 2}
WORD = re.compile(r'#"[^"]*"|"[^"]*"|#?\w+|\S')


def log(text):
    if os.environ.get("SCLANG_LOG"):
        with open(os.environ["SCLANG_LOG"], "a", encoding="utf-8") as out:
            out.write(f"{time.strftime('%H:%M:%S')} {text}\n")


def path_of(uri):
    path = url2pathname(urlparse(uri).path)
    if re.match(r"[\\/][A-Za-z]:", path):  # "file:///c%3A/x", as VS Code writes it
        path = path[1:]
    return Path(path)


def findings(text, symbols=None, path=None):
    """SCL sources, LAD/FBD blocks and tag tables as SimaticML; other XML gives nothing."""
    if path is not None and str(path).lower().endswith(".xml"):
        if "SW.Blocks." in text:
            return ladder.check(text.encode("utf-8"), symbols or Symbols())
        if "SW.Tags.PlcTagTable" in text:
            try:
                return addresses.table_findings(text.encode("utf-8"), symbols)
            except ValueError as error:
                return [{"line": 1, "column": 1, "severity": "error", "message": f"the XML cannot be read: {error}"}]
        return []
    return analyse(text, symbols)


def diagnostics(text, symbols=None, path=None):
    """The findings of the check, as LSP diagnostics."""
    lines = text.replace("\r\n", "\n").lstrip("\ufeff").split("\n")

    def units(part):  # LSP counts characters in UTF-16 units
        return len(part.encode("utf-16-le")) // 2

    out = []
    for found in findings(text, symbols, path):
        line = min(found["line"], len(lines)) - 1
        start = found["column"] - 1
        word = WORD.match(lines[line], start)
        begin = units(lines[line][:start])
        end = begin + max(1, units(word.group()) if word else 1)
        out.append({"range": {"start": {"line": line, "character": begin}, "end": {"line": line, "character": end}},
                    "severity": SEVERITY[found["severity"]], "source": "sclang", "message": found["message"]})
    return out


def units(line, column):
    """A column counted in characters (from 1) as LSP's UTF-16 offset."""
    return len(line[:column - 1].encode("utf-16-le")) // 2


def character(line, offset):
    """The other way round."""
    return len(line.encode("utf-16-le")[:offset * 2].decode("utf-16-le", "ignore")) + 1


def split(text):
    return text.replace("\r\n", "\n").lstrip("\ufeff").split("\n")


MAX_DEPENDENTS = 300  # files re-checked after one change of an interface
MAX_CHANGED = 50  # files changed on the disk at once that are checked for themselves too


def interface(text, path=None):
    """What a file declares for other files: block names and kinds, their parameters, members and types,
    and tags. Two texts with the same interface cannot change another file's findings."""
    try:
        if path is not None and str(path).lower().endswith(".xml"):
            data = text.encode("utf-8")
            if "SW.Tags.PlcTagTable" in text:
                return ("tags", tuple(sorted((n.upper(), str(t), str(a)) for n, t, a, _ in addresses.table(data))))
            blocks = ladder.read(data) if "SW.Blocks." in text else []
        else:
            from .parser import parse
            blocks = parse(text)
    except Exception:  # noqa: BLE001 - an unreadable file declares nothing yet
        return ()
    return declares(blocks)


def declares(blocks):
    return tuple(sorted((b.kind, b.name.upper(), repr(b.result), repr(b.type),
                         tuple(sorted((v.name.upper(), v.section, repr(v.type)) for v in b.vars.values())))
                        for b in blocks))


def entry_interface(entry):
    """The same of what the workspace has read (project.py)."""
    if entry is None:
        return ()
    _, blocks, tags, places = entry
    if tags is not None:
        return ("tags", tuple(sorted((n, repr(t), places.get(n, "")) for n, t in tags.items())))
    return declares(blocks)


def declared_names(found):
    """The names an interface declares (upper case): blocks and data types, or tags."""
    if found and found[0] == "tags":
        return {name for name, _, _ in found[1]}
    return {entry[1] for entry in found}


def held_types(kind):
    """The names (upper case) of the UDTs and FBs a declared type is made of: inside structs and arrays too."""
    if not isinstance(kind, tuple) or not kind:
        return set()
    if kind[0] == "named":
        return {str(kind[1]).upper()}
    if kind[0] in ("array", "ref_to"):
        return held_types(kind[1])
    if kind[0] == "struct":
        return set().union(*(held_types(v.type) for v in kind[1].values()))
    return set()


def holders(contents, names):
    """names, and everything whose declaration holds one of them, however deep: a UDT with a member of that type, an
    FB with an instance or a parameter of it, its instance DBs, a DB or a tag of the type. A file that uses such a
    holder reaches the changed members without writing the changed name. Temps and constants stay in their block."""
    holds = {}  # NAME -> the types its declaration is made of
    for _, blocks, tags in contents:
        for block in blocks:
            kinds = [block.type, block.result] + [v.type for v in block.vars.values() if v.section not in ("VAR_TEMP", "CONSTANT")]
            holds.setdefault(block.name.upper(), set()).update(*(held_types(k) for k in kinds))
        for name, kind in (tags or {}).items():
            holds.setdefault(name, set()).update(held_types(kind))
    users = {}
    for name, kinds in holds.items():
        for kind in kinds:
            users.setdefault(kind, set()).add(name)
    found, todo = set(names), list(names)
    while todo:
        for name in users.get(todo.pop(), ()):
            if name not in found:
                found.add(name)
                todo.append(name)
    return found


SYMBOL_KINDS = {"FB": 5, "FC": 12, "OB": 24, "DB": 2, "UDT": 23}  # class, function, event, module, struct


class Server:
    def __init__(self, read, write):
        self.read, self.write = read, write
        self.workspace = Workspace()
        self.shut = False
        self.documents = {}  # uri -> text of an open document
        self.interfaces = {}  # uri -> what that file declared when it was last checked
        self.shown = set()  # uris whose last published diagnostics were not empty
        # an editor that says when the typing pauses ("sclang/settled") and which files changed on the disk: what it
        # has open counts for every other file at once, not only after a save
        self.settles = False
        self.unsettled = set()  # uris typed in since then

    def send(self, message):
        data = json.dumps(dict(message, jsonrpc="2.0")).encode("utf-8")
        self.write.write(b"Content-Length: %d\r\n\r\n" % len(data) + data)
        self.write.flush()

    def receive(self):
        """The next message, or None when the client has gone."""
        length = 0
        while True:
            line = self.read.readline()
            if not line:
                return None
            if line in (b"\r\n", b"\n"):
                break
            key, _, value = line.partition(b":")
            if key.strip().lower() == b"content-length":
                length = int(value)
        return json.loads(self.read.read(length))

    def publish(self, uri, text, opened=False):
        """The findings of a changed document, and of the files that use what it declares: when it is
        opened (Claude Code starts the server after its first edit, so there is no "before" to compare),
        and afterwards whenever its interface changes. A body change re-checks the document only."""
        self.documents[uri] = text
        if self.settles:
            self.workspace.opened(path_of(uri), text)
            if not opened:
                self._publish_one(uri, text)
                self.unsettled.add(uri)
                return
        self._publish_one(uri, text)
        now = interface(text, path_of(uri))
        before = self.interfaces.get(uri)
        if not (opened or before != now):
            return
        # the other files read the declarations from disk: wait until the file there says the same (Claude
        # Code writes before it tells the server; an editor at the save)
        try:
            saved = path_of(uri).read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            return
        if saved.replace("\r\n", "\n").lstrip("\ufeff") != text.replace("\r\n", "\n").lstrip("\ufeff"):
            return
        self.interfaces[uri] = now
        names = declared_names(now) | (declared_names(before) if before else set())
        if names:
            self.dependents([uri], names)

    def settled(self):
        """The typing pauses: the files that use what the changed documents declare are checked again."""
        names, changed = set(), [u for u in self.unsettled if u in self.documents]
        self.unsettled.clear()
        for uri in changed:
            now, before = interface(self.documents[uri], path_of(uri)), self.interfaces.get(uri)
            if now != before:
                self.interfaces[uri] = now
                names |= declared_names(now) | declared_names(before or ())
        if names:
            self.dependents(changed, names)

    def closed(self, uri):
        """The file counts as it is on the disk again: what was typed and not saved is gone."""
        self.documents.pop(uri, None)
        self.shown.discard(uri)
        self.unsettled.discard(uri)
        if not self.settles:
            return
        path, before = path_of(uri), self.interfaces.pop(uri, None)
        self.workspace.opened(path, None)
        try:
            now = interface(path.read_text(encoding="utf-8-sig", errors="replace"), path)
        except OSError:
            now = ()
        if before is not None and now != before:
            self.dependents([uri], declared_names(now) | declared_names(before))

    def files_changed(self, changes):
        """Files written, made or deleted by anyone: a pull, a new block, another program."""
        names, uris, changes = set(), [], list(changes)
        for change in [c for c in changes if c.get("type") == 3]:  # a folder: all that was in it
            folder = path_of(change["uri"])
            if not folder.suffix:
                changes.remove(change)
                changes += [{"uri": p.resolve().as_uri(), "type": 3} for p in list(self.workspace._cache)
                            if folder.resolve() in p.resolve().parents and not p.exists()]
        for change in changes:
            uri = change["uri"]
            path = path_of(uri)
            if path.name in ("plc-project.json", "tia-project.json"):  # which files a PLC sees
                for shown, text in list(self.documents.items()):
                    self._publish_one(shown, text)
                continue
            cached = next((p for p in {*self.workspace._cache, *self.workspace.before}
                           if p.name.lower() == path.name.lower() and (p == path or p.resolve() == path.resolve())), path)
            old = self.workspace.before.pop(cached, None) or self.workspace._cache.get(cached)
            try:
                new = self.workspace._read(cached)
                self.workspace.before.pop(cached, None)
            except OSError:
                self.workspace._cache.pop(cached, None)
                new = None
                if uri in self.shown:
                    self.shown.discard(uri)
                    self.send({"method": "textDocument/publishDiagnostics", "params": {"uri": uri, "diagnostics": []}})
            except Exception:  # noqa: BLE001 - not readable: it declares nothing
                new = None
            uris.append(uri)
            was, now = entry_interface(old), entry_interface(new)
            # a new one counts even if it is known: checking another file of the same batch reads all of them
            if old is None or was != now or change.get("type") == 1:
                names |= declared_names(was) | declared_names(now)
            if new is not None and uri not in self.documents and len(uris) <= MAX_CHANGED:
                self._publish_one(uri, cached.read_text(encoding="utf-8-sig", errors="replace"), always=False)
        if names:
            self.dependents(uris if len(uris) <= MAX_CHANGED else [], names)

    def _publish_one(self, uri, text, always=True):
        """always=False (a dependent file): published only when it has findings, or had some before."""
        try:
            found = diagnostics(text, self.workspace.symbols(path_of(uri)), path_of(uri))
        except Exception as error:  # a fault of ours must not take the server down
            log(f"check failed for {uri}: {error!r}")
            return None
        if always or found or uri in self.shown:
            log(f"{len(found)} diagnostics for {uri}")
            self.send({"method": "textDocument/publishDiagnostics", "params": {"uri": uri, "diagnostics": found}})
        (self.shown.add if found else self.shown.discard)(uri)
        return found

    def dependents(self, changed, names):
        """Re-checks the workspace files that mention one of the names or something that holds it (holders), and
        publishes their findings (an empty list too, for a file whose findings went away)."""
        for uri, text in self.users({path_of(uri).resolve() for uri in changed}, names):
            self._publish_one(uri, text, always=False)

    def users(self, skip, names):
        """(uri, text) of the files that mention one of the names or something that holds it, without those to skip."""
        opened = {path_of(u).resolve(): (u, t) for u, t in self.documents.items()}
        wanted = holders(self.workspace.contents(), {n.upper() for n in names if n})
        mention = re.compile(r"(?<!\w)(?:" + "|".join(re.escape(n) for n in sorted(wanted, key=len, reverse=True)) + r")(?!\w)")
        count = 0
        # what is open comes first: that is what the person looks at
        for path in sorted(self.workspace._files(), key=lambda p: p.resolve() not in opened):
            if count >= MAX_DEPENDENTS:
                log(f"more than {MAX_DEPENDENTS} files use {', '.join(sorted(wanted))}: the rest are checked when opened")
                break
            try:
                real = path.resolve()
                if real in skip:
                    continue
                uri, text = opened.get(real) or (real.as_uri(), None)
                if text is None:
                    text = path.read_text(encoding="utf-8-sig", errors="replace")
            except OSError:
                continue
            upper = text.upper()
            if not mention.search(upper):
                continue
            count += 1
            yield uri, text

    def text_of(self, uri):
        if uri in self.documents:
            return self.documents[uri]
        return path_of(uri).read_text(encoding="utf-8-sig", errors="replace")

    def span(self, path, line, column, length):
        """An LSP range in any file of the workspace."""
        uri = Path(path).resolve().as_uri()
        opened = next((t for u, t in self.documents.items() if path_of(u).resolve() == Path(path).resolve()), None)
        lines = split(opened if opened is not None else Path(path).read_text(encoding="utf-8-sig", errors="replace"))
        text = lines[line - 1] if line <= len(lines) else ""
        return uri, {"start": {"line": line - 1, "character": units(text, column)},
                     "end": {"line": line - 1, "character": units(text, column + length)}}

    def target(self, params):
        uri, position = params["textDocument"]["uri"], params["position"]
        text = self.text_of(uri)
        lines = split(text)
        if position["line"] >= len(lines):
            return None
        index = navigate.Index(self.workspace, path_of(uri), text)
        return index.definition(position["line"] + 1, character(lines[position["line"]], position["character"]))

    def definition(self, params):
        found = self.target(params)
        if not found:
            return None
        uri, where = self.span(found.path, found.line, found.column, found.length)
        return {"uri": uri, "range": where}

    def hover(self, params):
        found = self.target(params)
        return found and {"contents": {"kind": "markdown", "value": f"```scl\n{found.label}\n```"}}

    def _cursor(self, params):
        """(path, text, line, column, the line's text) of a request's position; None for other than SCL sources."""
        uri, position = params["textDocument"]["uri"], params["position"]
        path = path_of(uri)
        if path.suffix.lower() not in (".scl", ".udt", ".db"):
            return None
        text = self.text_of(uri)
        lines = split(text)
        if position["line"] >= len(lines):
            return None
        line = lines[position["line"]]
        return path, text, position["line"] + 1, character(line, position["character"]), line

    def completion(self, params):
        found = self._cursor(params)
        if not found:
            return []
        path, text, line, column, current = found
        items = completion.complete(self.workspace, path, text, line, column)
        for made in items:
            back, ahead = made.pop("replace")
            made["textEdit"] = {"range": {"start": {"line": line - 1, "character": units(current, column - back)},
                                          "end": {"line": line - 1, "character": units(current, column + ahead)}},
                                "newText": made.pop("insertText")}
        return {"isIncomplete": False, "items": items}

    def signature_help(self, params):
        found = self._cursor(params)
        return found and completion.signature_help(self.workspace, *found[:4])

    def monitor(self, params):
        """What to watch for live values in the editor (sclang/online.py): SCL sources and LAD blocks."""
        uri = params["textDocument"]["uri"]
        path, text = path_of(uri), self.text_of(uri)
        if path.suffix.lower() == ".xml":
            return online.monitor_ladder(self.workspace, path, text.encode("utf-8"), params.get("instance"))
        return online.monitor_source(self.workspace, path, text, params.get("instance"))

    def document_symbols(self, params):
        text = self.text_of(params["textDocument"]["uri"])
        lines = split(text)

        def whole(line, column, end):
            return {"start": {"line": line - 1, "character": units(lines[line - 1], column)},
                    "end": {"line": end - 1, "character": units(lines[end - 1], len(lines[end - 1]) + 1)}}

        def one(line, column):
            return {"start": {"line": line - 1, "character": units(lines[line - 1], column)},
                    "end": {"line": line - 1, "character": units(lines[line - 1], len(lines[line - 1]) + 1)}}

        return [{"name": block["name"], "kind": SYMBOL_KINDS[block["kind"]], "detail": block["kind"],
                 "range": whole(block["line"], block["column"], block["end"]),
                 "selectionRange": one(block["line"], block["column"]),
                 "children": [{"name": v["name"], "kind": 13, "detail": f"{v['kind']}  {v['section']}",
                               "range": one(v["line"], v["column"]), "selectionRange": one(v["line"], v["column"])}
                              for v in block["children"]]}
                for block in navigate.outline(text)]

    def project_outline(self, params):
        found = navigate.project(self.workspace)
        for entry in found["blocks"] + found["tags"]:
            entry["uri"] = Path(entry.pop("path")).resolve().as_uri()
            entry["line"] -= 1
            entry.pop("column")
        return found

    # ---- references, workspace symbols, call hierarchy (sclang/references.py) ----
    def _location(self, place):
        uri, found = self.span(place.path, place.line, place.column, place.length)
        return {"uri": uri, "range": found}

    def opened_texts(self):
        return {path_of(u): t for u, t in self.documents.items()}

    def references(self, params):
        uri, position = params["textDocument"]["uri"], params["position"]
        text = self.text_of(uri)
        lines = split(text)
        if position["line"] >= len(lines):
            return []
        found = references.references(self.workspace, path_of(uri), text, position["line"] + 1,
                                      character(lines[position["line"]], position["character"]),
                                      (params.get("context") or {}).get("includeDeclaration", True), self.opened_texts())
        return [self._location(p) for p in found]

    def workspace_symbols(self, params):
        kinds = {"FB": 5, "FC": 12, "OB": 24, "DB": 13, "UDT": 23, "TAG": 14}  # class function event variable struct constant
        out = []
        for found in references.symbols(self.workspace, params.get("query", "")):
            uri, where = self.span(found["path"], found["line"], found["column"], len(found["name"]))
            out.append({"name": found["name"], "kind": kinds.get(found["kind"], 13), "containerName": found["detail"],
                        "location": {"uri": uri, "range": where}})
        return out

    def _item(self, path, block):
        uri, where = self.span(path, block.pos[0], block.pos[1], len(block.name) + 2)
        kind = {"FB": 5, "FC": 12, "OB": 24}.get(block.kind, 12)
        return {"name": block.name, "kind": kind, "detail": block.kind, "uri": uri, "range": where,
                "selectionRange": where, "data": {"path": str(path), "name": block.name}}

    def prepare_call_hierarchy(self, params):
        uri, position = params["textDocument"]["uri"], params["position"]
        text = self.text_of(uri)
        lines = split(text)
        if position["line"] >= len(lines):
            return None
        found = references.callable_at(self.workspace, path_of(uri), text, position["line"] + 1,
                                       character(lines[position["line"]], position["character"]))
        return [self._item(*found)] if found else None

    def incoming_calls(self, params):
        name = (params["item"].get("data") or {}).get("name") or params["item"]["name"]
        return [{"from": self._item(path, caller), "fromRanges": [self._location(p)["range"] for p in places]}
                for path, caller, places in references.incoming(self.workspace, name, self.opened_texts(),
                    (params["item"].get("data") or {}).get("path") or path_of(params["item"]["uri"]))]

    def outgoing_calls(self, params):
        data = params["item"].get("data") or {}
        path = Path(data.get("path") or path_of(params["item"]["uri"]))
        return [{"to": self._item(callee_path, callee), "fromRanges": [self._location(p)["range"] for p in places]}
                for callee_path, callee, places in references.outgoing(self.workspace, path, data.get("name") or
                                                                       params["item"]["name"], self.opened_texts())]

    # ---- the same for a program that asks by name, not by position: the editor's tools for an AI (vscode/codetools.js) ----
    def look(self, params):
        """The findings of one file as it is, and those of the files that use what it declares."""
        uri = params["textDocument"]["uri"]
        path, text = path_of(uri), self.text_of(uri)
        found = diagnostics(text, self.workspace.symbols(path), path)
        names, others, count = declared_names(interface(text, path)), [], 0
        known = {}  # folder -> its symbols: the files of a folder see the same names, and the table is what takes the time
        for other, content in self.users({path.resolve()}, names) if names else ():
            count += 1
            where = path_of(other)
            if where.parent not in known:
                known[where.parent] = self.workspace.symbols(where)
            wrong = diagnostics(content, known[where.parent], where)
            if wrong:
                others.append({"uri": other, "findings": wrong})
        return {"findings": found, "users": count, "others": others}

    def find(self, params):
        """A name ("Block", "DB".member, "Tag"; with a uri and a line also a local one): where it is declared and used,
        and for a block who calls it and what it calls. {"none": like it}, {"several": where} when that isn't clear."""
        parts = [a or b for a, b in re.findall(r'"([^"]+)"|([^\W\d]\w*)', re.sub(r"\[[^\]]*\]", "", params["name"]))]
        if not parts:
            return {"none": []}
        near = params.get("textDocument") and path_of(params["textDocument"]["uri"])
        if near and params.get("line"):
            text = self.text_of(params["textDocument"]["uri"])
            lines = split(text)
            row = lines[params["line"] - 1] if params["line"] <= len(lines) else ""
            hit = re.search(rf"(?<!\w){re.escape(parts[-1])}(?!\w)", row, re.I)
            if not hit:
                return {"none": []}
            path, line, column = near, params["line"], hit.start() + 1
        else:
            like = references.symbols(self.workspace, parts[0])
            same = [s for s in like if s["name"].upper() == parts[0].upper()]
            seen = {p.resolve() for p in self.workspace.files(near)} if near else None
            same = [s for s in same if seen is None or Path(s["path"]).resolve() in seen]
            if not same:
                return {"none": sorted({s["name"] for s in like})[:10]}
            if len({str(s["path"]) for s in same}) > 1:
                return {"several": sorted(Path(s["path"]).resolve().as_uri() for s in same)}
            path, line, column = Path(same[0]["path"]), same[0]["line"], same[0]["column"]
            if path.suffix.lower() == ".xml" or len(parts) > 1:  # as SCL next to it would name it
                chain = f'"{parts[0]}"' + "".join(f".{p}" for p in parts[1:])
                text = f'FUNCTION "__probe" : Void\nBEGIN\n   {chain};\nEND_FUNCTION\n'
                path, line, column = path.parent / "__probe.scl", 3, 4 + chain.rindex(parts[-1])
            else:
                text = path.read_text(encoding="utf-8-sig", errors="replace")
        index = navigate.Index(self.workspace, path, text)
        target = index.definition(line, column) or references.declaration_at(index, line, column)
        if target is None:
            return {"none": []}
        uses = [p for p in references.references(self.workspace, path, text, line, column, False, self.opened_texts())
                if not (Path(p.path).resolve() == Path(target.path).resolve() and p.line == target.line)]
        found = {"label": target.label, "at": self._line(target), "uses": [self._line(p) for p in uses if p.path != path or path == near or path.exists()]}
        if len(parts) == 1:
            block = next((b for b in self.workspace._read(Path(target.path))[1] if b.name.upper() == parts[0].upper()), None)
            if block and block.kind in ("OB", "FB", "FC"):
                found["calls"] = [b.name for _, b, _ in references.outgoing(self.workspace, Path(target.path), block.name, self.opened_texts())]
                found["callers"] = [b.name for _, b, _ in references.incoming(self.workspace, block.name, self.opened_texts(), Path(target.path))]
        return found

    def _line(self, place):
        return {"uri": Path(place.path).resolve().as_uri(), "line": place.line}

    def as_scl(self, params):
        """The LAD/FBD blocks of a SimaticML file as SCL: their interface, then each network."""
        out = []
        for block in ladder.read(self.text_of(params["textDocument"]["uri"]).encode("utf-8")):
            out.append(f'// {block.kind} "{block.name}", {block.language or ""}')
            section = None
            for var in block.vars.values():
                if var.section != section:
                    section = var.section
                    out.append(section or "VAR")
                out.append(f"   {var.name} : {navigate.shown(var.type)};")
            networks = block.networks
            for network in networks:
                block.networks = [network]
                try:
                    text = lad2scl.translate(block)[0]
                except lad2scl.Untranslatable as error:
                    text = f"// network {network.number}: not shown as SCL: {error}"
                out.append(text or f"// network {network.number}: empty")
            block.networks = networks
        return "\n".join(out)

    REQUESTS = {"textDocument/completion": completion, "sclang/look": look, "sclang/find": find, "sclang/scl": as_scl, "textDocument/signatureHelp": signature_help,
                "sclang/monitor": monitor,
                "textDocument/definition": definition, "textDocument/hover": hover,
                "textDocument/documentSymbol": document_symbols, "sclang/outline": project_outline,
                "textDocument/references": references, "workspace/symbol": workspace_symbols,
                "textDocument/prepareCallHierarchy": prepare_call_hierarchy,
                "callHierarchy/incomingCalls": incoming_calls, "callHierarchy/outgoingCalls": outgoing_calls}

    def initialize(self, params):
        folders = [f["uri"] for f in params.get("workspaceFolders") or []] or [params.get("rootUri")]
        self.workspace = Workspace(path_of(f) for f in folders if f)
        self.settles = bool((params.get("initializationOptions") or {}).get("settles"))
        return {"capabilities": {"textDocumentSync": {"openClose": True, "change": 1, "save": {"includeText": True}},
                                 "definitionProvider": True, "hoverProvider": True, "documentSymbolProvider": True,
                                 "referencesProvider": True, "workspaceSymbolProvider": True,
                                 "callHierarchyProvider": True,
                                 "completionProvider": {"triggerCharacters": [".", "#", '"', "(", ","]},
                                 "signatureHelpProvider": {"triggerCharacters": ["(", ","]}},
                "serverInfo": {"name": "sclang", "version": "0.8.0"}}

    def handle(self, message):
        """False when the server should stop."""
        method, params = message.get("method"), message.get("params") or {}
        log(method or "reply")
        if method == "exit":
            return False
        if "id" in message and method:
            if method == "initialize":
                self.send({"id": message["id"], "result": self.initialize(params)})
            elif method == "shutdown":
                self.shut = True
                self.send({"id": message["id"], "result": None})
            elif method in self.REQUESTS:
                try:
                    self.send({"id": message["id"], "result": self.REQUESTS[method](self, params)})
                except Exception as error:  # a fault of ours must not take the server down
                    log(f"{method} failed: {error!r}")
                    self.send({"id": message["id"], "error": {"code": -32603, "message": str(error)}})
            else:
                self.send({"id": message["id"], "error": {"code": -32601, "message": f"not supported: {method}"}})
        elif method == "textDocument/didOpen":
            self.publish(params["textDocument"]["uri"], params["textDocument"]["text"], opened=True)
        elif method == "textDocument/didChange":
            self.publish(params["textDocument"]["uri"], params["contentChanges"][-1]["text"])
        elif method == "textDocument/didSave" and "text" in params:
            self.publish(params["textDocument"]["uri"], params["text"])
        elif method == "textDocument/didClose":
            self.closed(params["textDocument"]["uri"])
            self.send({"method": "textDocument/publishDiagnostics",
                       "params": {"uri": params["textDocument"]["uri"], "diagnostics": []}})
        elif method == "sclang/settled":
            self.settled()
        elif method == "workspace/didChangeWatchedFiles":
            self.files_changed(params.get("changes") or [])
        return True

    def run(self):
        while (message := self.receive()) is not None:
            if not self.handle(message):
                break
        return 0 if self.shut else 1


def main():
    return Server(sys.stdin.buffer, sys.stdout.buffer).run()


if __name__ == "__main__":
    sys.exit(main())
