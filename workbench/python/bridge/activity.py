"""Who did what through the bridge: a log on the TIA PC in which a later change shows.

    python -m bridge.activity show [--last 50]
    python -m bridge.activity verify [--seen N:HASH]

One JSON line per event, in <folder>/activity-<year>-<month>.jsonl. Each line carries the SHA-256 of the line before it
("prev"), across the files too, so a line that is changed, removed or put in between breaks the chain there.

What the chain alone cannot show is that its end was cut off, or that all of it was written anew: whoever can write
this folder can do that. So the clients remember the last line they have seen, and compare it each time they look
(bridge/__main__.py, activity): the log on the PC must still contain it.

Passwords, tokens and codes are not logged. A file that is sent is logged as its size and SHA-256.
"""
import argparse
import base64
import contextlib
import hashlib
import json
import os
import re
import sys
import threading
import time
from pathlib import Path

OPEN = os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0)  # Windows would write \r\n for \n without it
LONGEST = 20000  # characters of one line
TAIL = 4 * LONGEST
SECRET = re.compile(r"pass(word|wd|phrase)|secret|token|pin\b", re.I)


def default_folder():
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".config") / "plc-coding" / "activity"


def digest(line):
    return hashlib.sha256(line.encode("utf-8")).hexdigest()


def describe_command(words):
    """A tia command as a line of the log: contents as their SHA-256, values of secrets left out."""
    words = [str(w) for w in words]
    if words[:2] == ["file", "put"] and len(words) > 3:
        try:
            content = base64.b64decode(words[3])
            words = [*words[:3], f"({len(content)} bytes, sha256 {hashlib.sha256(content).hexdigest()})"]
        except ValueError:
            words = [*words[:3], "(not base64)"]
    shown = []
    for word in words:
        name, sign, _ = word.partition("=")
        if sign and SECRET.search(name):
            word = f"{name}=(not logged)"
        elif shown and SECRET.search(shown[-1]) and not word.startswith("--"):
            word = "(not logged)"
        shown.append(word if len(word) <= 300 else word[:300] + "…")
    return " ".join(f'"{w}"' if " " in w else w for w in shown)


class Activity:
    def __init__(self, folder, clock=time.time):
        self.folder, self._clock, self._lock = Path(folder), clock, threading.Lock()

    def files(self):
        return sorted(self.folder.glob("activity-*.jsonl"))

    def record(self, event, who=None, **more):
        """Appends one event and returns its number. OSError when it cannot be written."""
        who = who or {}
        with self._lock, self._alone():
            number, before = self._last()
            now = self._clock()
            entry = {"n": number + 1, "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)), "event": event,
                     "user": who.get("user") or ("the bridge token" if who else "the bridge"),
                     **{k: who[k] for k in ("account", "role", "program", "id", "host", "folder") if who.get(k)},
                     **{k: v for k, v in more.items() if v not in (None, "")}, "prev": before}
            line = json.dumps(entry)
            if len(line) > LONGEST:
                what = json.dumps(more.get("what"))
                entry["what"] = f"{what[:2000]}… ({len(what)} characters, sha256 {digest(what)})"
                line = json.dumps(entry)
            file = self.folder / time.strftime("activity-%Y-%m.jsonl", time.gmtime(now))
            newest = self.files()[-1:]
            if newest and newest[0].name > file.name:  # the PC's clock was set back: the order of the files stays
                file = newest[0]
            with os.fdopen(os.open(file, OPEN, 0o600), "r+b") as out:
                if out.seek(0, os.SEEK_END):
                    out.seek(-1, os.SEEK_END)
                    if out.read(1) != b"\n":  # the PC went off in the middle of a line
                        out.write(b"\n")
                out.write(line.encode("ascii") + b"\n")
                out.flush()
                os.fsync(out.fileno())
            return entry["n"]

    @contextlib.contextmanager
    def _alone(self):
        """One process at a time: bridge.users writes here too, while the bridge runs."""
        self.folder.mkdir(parents=True, exist_ok=True)
        with os.fdopen(os.open(self.folder / "lock", OPEN, 0o600), "r+b") as lock:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)  # tries for ten seconds, then OSError
                try:
                    yield
                finally:
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX)
                yield

    @staticmethod
    def _tail(file):
        with open(file, "rb") as source:
            size = source.seek(0, os.SEEK_END)
            source.seek(max(0, size - TAIL))
            lines = [line.rstrip("\r") for line in source.read().decode("utf-8", "replace").split("\n")]
        return [line for line in (lines[1:] if size > TAIL else lines) if line]

    def _last(self):
        """(number, hash) of the last line; (0, "") for an empty log."""
        for file in reversed(self.files()):
            lines = self._tail(file)
            for line in reversed(lines):
                number = _number(line)
                if number:
                    return number, digest(lines[-1])  # a torn line after it is part of the chain, and shows
        return 0, ""

    def head(self):
        number, last = self._last()
        return {"n": number, "hash": last}

    def lines(self, since=0, limit=None):
        """The lines after number `since`, oldest first."""
        found = []
        for file in self.files():
            tail = self._tail(file)
            if since and tail and 0 < (_number(tail[-1]) or 0) <= since:
                continue
            with open(file, encoding="utf-8", errors="replace") as source:
                for line in source:
                    line = line.rstrip("\n")
                    if line and (_number(line) or since + 1) > since:
                        found.append(line)
                        if limit and len(found) >= limit:
                            return found
        return found


def _number(line):
    try:
        number = json.loads(line)["n"]
        return number if isinstance(number, int) else None
    except (ValueError, KeyError, TypeError):
        return None


def problems(lines, before=None, seen=None):
    """What is wrong with these lines, in order. before: the hash of the line ahead of the first, if known.
    seen: (number, hash) of a line that must be among them."""
    found, last, met = [], None, False
    for line in lines:
        number = _number(line)
        if number is None:
            found.append(f"after entry {last}: a line that cannot be read")
        else:
            if before is not None and json.loads(line).get("prev") != before:
                found.append(f"entry {number}: the entry before it was changed or removed")
            if last is not None and number != last + 1:
                found.append(f"entry {number} follows entry {last}")
            last = number
        before = digest(line)
        if seen and number == seen[0]:
            met = True
            if before != seen[1]:
                found.append(f"entry {number} is not the one seen here before: the log was changed since")
    if seen and not met:
        found.append(f"entry {seen[0]}, seen here before, is gone: the log was cut or started anew")
    return found


def text_of(entry):
    what = entry.get("what", "")
    if not isinstance(what, str):
        what = json.dumps(what, ensure_ascii=False)
    who = entry.get("user", "?") + (f" ({entry['role']})" if entry.get("role") else "")
    result = f" -> {entry['result']}" if entry.get("result") else ""
    of = f" #{entry['of']}" if entry.get("of") else ""
    return f"{entry.get('n')}  {entry.get('time')}  {who}  {entry.get('event')}{of}  {what}{result}"


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m bridge.activity", description=__doc__.split("\n\n")[0])
    parser.add_argument("action", choices=("show", "verify"))
    parser.add_argument("--last", type=int, default=50)
    parser.add_argument("--seen", metavar="N:HASH", help="an entry noted earlier, which must still be there")
    parser.add_argument("--dir", default=str(default_folder()))
    arguments = parser.parse_args(argv)
    log = Activity(arguments.dir)
    if arguments.action == "show":
        for line in log.lines(max(0, log.head()["n"] - arguments.last)):
            print(text_of(json.loads(line)) if _number(line) else f"(cannot be read) {line[:80]}")
        return 0
    seen = None
    if arguments.seen:
        number, _, known = arguments.seen.partition(":")
        if not number.isdecimal() or not known:
            parser.error("--seen: a number, a colon and the hash, as verify prints them")
        seen = (int(number), known)
    lines = log.lines()
    wrong = problems(lines, "" if lines and _number(lines[0]) == 1 else None, seen)
    if lines and _number(lines[0]) != 1:
        wrong.insert(0, f"the log begins with entry {_number(lines[0])}: earlier files are missing")
    for problem in wrong:
        print(problem)
    head = log.head()
    print(f"{len(lines)} entries, {'NOT intact' if wrong else 'intact'}; the last is {head['n']}:{head['hash']}")
    if not wrong:
        print("note that last one somewhere else: with --seen, a later check shows whether the log was cut or rewritten")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
