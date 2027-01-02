"""HTTP bridge on the Windows PC with TIA Portal: plc-coding on any machine reaches tia.exe through it,
normally over HTTPS through a Cloudflare Tunnel guarded by Cloudflare Access (docs/design/siemens-adapter.md, docs/design/deploy.md).

    python -m bridge.server --exe C:\\Tools\\tia\\tia.exe --root "C:\\tia-remote;C:\\Projects" --token-file C:\\tia-remote\\bridge.token
    python -m bridge.server --new-token C:\\tia-remote\\bridge.token      # writes a random token, prints it once

It runs one 'tia.exe serve --remote --root ...' and passes requests to it one at a time, so
src/Remote.cs still refuses download and paths outside the roots. In front of that:
- it listens on 127.0.0.1 only; cloudflared is what reaches it;
- every request needs "Authorization: Bearer <token>": the bridge's own, or that of a login (bridge/users.py);
- each user has a role (bridge/roles.py), checked here for every request; the bridge's own token has --token-role;
- who asked for a change, what came of it, and who confirmed it is logged (bridge/activity.py); a change that
  cannot be logged is refused;
- a client says which program it is (X-Client, bridge/identity.py), so that others are told who holds the lease;
- one client at a time holds the lease, and commands need it (X-Lease), so two clients never
  interleave in one project; a lease idle for --idle seconds ends, and its project is closed;
- a command is a job: POST returns its id at once, GET waits up to 25 s for it, because a proxy
  (Cloudflare: about 100 s) ends a request that takes longer than starting TIA Portal or a compile.

API (JSON):
    POST   /v1/login      {"user", "password"}  {"token", "user"}          401 wrong, 429 too often, 404 no users
    POST   /v1/logout                           ends the login this token belongs to
    GET    /v1/activity?since=N&last=N          {"lines": [...], "head": {"n", "hash"}}    engineers and commissioners
    GET    /v1/health                           {"ok", "tia": "running"|"stopped", "lease": bool, "user", "role",
                                                 "holder": null | {"id", "program", "host", "user", ..., "text", "idle", "free_in"}}
    POST   /v1/lease                            {"lease", "idle"}          409 and "holder" when another holds it
    DELETE /v1/lease                            closes the project, frees the lease
    POST   /v1/commands   {"words": [...]}      202 {"id"}                 403 for download
    GET    /v1/commands/<id>?wait=<s>           {"state": "queued"|"running"|"done", "reply"?}
"""
import argparse
import gzip
import hmac
import json
import os
import queue
import secrets
import sys
import threading
import time
import uuid
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from build_info import about

from . import identity, roles
from .activity import Activity, describe_command
from .users import LoginRefused, Users, default_file

BUILD = about()  # of this process: what lies on the disk may be newer
MAX_BODY = 100 * 1024 * 1024  # a 64 MB file in base64, and some
LONGEST_WAIT = 25
REFUSED = {"download": "download is not available over the bridge: a person downloads at this machine"}


def file_allowed(words):
    """The file channel reaches the clients' own session folders only: <first root>/plc-coding/...

    tia.exe allows any path inside its roots; here it is narrower, so that a client can neither read
    nor replace other files there, such as projects, backups or anything an administrator put there.
    """
    path = words[2] if len(words) > 2 else ""
    parts = path.replace("\\", "/").split("/")
    if words[1:2] not in (["put"], ["get"], ["list"], ["delete"]):
        raise PermissionError("file: put, get, list or delete")
    if not path or ":" in path or path.startswith(("/", "\\")) or ".." in parts or parts[0] != SESSIONS or len(parts) < 2:
        raise PermissionError(f"file {words[1]}: only paths under {SESSIONS}/ are allowed over the bridge")


SESSIONS = "plc-coding"


#: What is asked of /v1/plc/ without the lease: it changes nothing, or goes to a PLC over OPC UA or S7 and has nothing
#: to do with TIA Portal. A write still needs the role, and the person who confirms.
NO_LEASE = ("instances", "adapters", "scan", "connect", "read", "write", "run", "disconnect", "opcua-auto", "s7-auto")


TITLES = {"run": "test script on", "write": "write to", "connect": "connect to", "scan": "look for devices", "netscan": "scan the network",
          "netcapture": "record the network", "diagnose": "diagnose the connection of", "plcsim": "simulator"}  # of the list of jobs


class Bridge:
    """The state behind the HTTP handler: one TIA session, one lease, a queue of jobs."""

    def __init__(self, start, token, idle=600, plc=None, downloads=False, roots=(), users=None, activity=None,
                 token_role="commissioner"):
        self._start = start  # () -> object with _request(words) -> reply dict, and close()
        self.plc = plc  # bridge.plc.PlcService, or None: no tag access
        self.downloads = downloads  # whether /v1/plc/download exists (tia.exe then runs with --allow-download)
        self.roots = [Path(r) for r in roots]  # where projects may be: listed for clients that pick one
        if plc is not None and self.roots:  # captures stay on the PC, outside the file channel (plc-coding/)
            plc.captures = self.roots[0] / "captures"
        self._token = token.encode()
        self.users = users  # bridge.users.Users, or None: only the token
        self.token_role = token_role
        self.activity = activity  # bridge.activity.Activity, or None: nothing is logged
        board = getattr(plc, "approver", None)
        if activity is not None and hasattr(board, "decided"):
            board.decided = lambda request, allowed, by: activity.record(
                "confirmed" if allowed else "not confirmed", {}, by=by,
                what={k: request[k] for k in ("action", "target", "address", "device", "project", "values") if k in request})
        self.idle = idle
        self._tia = None
        self._lock = threading.Lock()
        self.lease = None
        self._holder = {}  # who used the lease last: the programs of one user on one machine share it
        self._used = 0.0
        self._tia_used = False  # whether the lease was used for TIA Portal, where it may have a project open
        self.jobs = {}
        self._number = 0  # of the last job that is listed: its real id opens its result, so the list does not tell it
        self.free = set()  # jobs whose result is read without the lease
        self._swept = 0.0  # when old jobs were last looked for
        self._queue = queue.Queue()
        self._done = threading.Condition()
        # Tag access waits neither behind TIA Portal nor behind another PLC: a PLC that is off holds every
        # connect for seconds. So connects have a lane for each PLC address, and what is asked of a connection has one
        # for each connection, in order; None is for the rest.
        self._lanes = {}  # address or connection -> its waiting jobs; a lane and its thread exist only while it has work
        self._lanes_lock = threading.Lock()
        threading.Thread(target=self._work, daemon=True).start()
        threading.Thread(target=self._watch, daemon=True).start()

    # -- who may ask --
    def user_of(self, header):
        """The user behind an Authorization header: "" for the bridge's own token, None for nobody."""
        given = (header or "").removeprefix("Bearer ").strip()
        if not given:
            return None
        if hmac.compare_digest(given.encode(), self._token):
            return ""
        return self.users.user_of(given) if self.users else None

    def role_of(self, user):
        return self.users.role_of(user) if user else self.token_role

    def holder(self):
        """Who holds the lease, for people; None when it is free."""
        with self._lock:
            idle = time.monotonic() - self._used
            if self.lease is None or idle >= self.idle:
                return None
            return {**self._holder, "text": identity.describe(self._holder), "idle": int(idle),
                    "free_in": int(self.idle - idle) + 1}

    def take_lease(self, who=None):
        with self._lock:
            if self.lease and time.monotonic() - self._used < self.idle:
                return None
            if self.lease:
                self._end_lease()
            self.lease, self._used, self._holder = secrets.token_urlsafe(16), time.monotonic(), who or {}
            self._tia_used = False
            return self.lease

    def _is_lease(self, lease):
        return bool(lease) and self.lease is not None and hmac.compare_digest(lease.encode(), self.lease.encode())

    def holds(self, lease, who=None, tia=False):
        """tia: it is about to be used for TIA Portal."""
        with self._lock:
            ok = self._is_lease(lease)
            if ok:
                self._used, self._holder = time.monotonic(), who or {}
                self._tia_used = self._tia_used or tia
            return ok

    def release(self, lease, unused=False):
        """unused: only when nothing was done in TIA Portal with it. The programs of one user share a lease: one that
        only wrote a PLC value must not end it under a job that another has just begun."""
        with self._lock:
            if not self._is_lease(lease) or unused and self._tia_used:
                return False
            self._end_lease()
            return True

    def _end_lease(self):
        self.lease, self._holder = None, {}
        if self._tia_used:
            self.submit(["project", "close"], internal=True)  # the next client starts on no project
        if self.plc is not None:
            # and with no PLC connection, and no write permission, left over that was made with the lease (who only
            # watches a PLC has none, and goes on). In the PLC's lane and then the connection's, so that what the old
            # client still had waiting there (a connect, too) is over before it is closed
            with self._lanes_lock:
                busy = {address for address in self._lanes if address is not None}
            for address in busy | self.plc.addresses():
                self.call(self._close_leased, address, on=address)

    def _close_leased(self, address):
        for key in self.plc.connections_to(address, leased=True):
            self.call(self.plc.disconnect, key, on=key)

    def _watch(self):
        while True:
            time.sleep(min(30, max(1, self.idle / 4)))
            with self._lock:
                if self.lease and time.monotonic() - self._used >= self.idle:
                    self._end_lease()
            for key in self.plc.connections_to(unused=self.idle) if self.plc is not None else ():
                self.call(self.plc.close_unused, self.idle, key, on=key)

    # -- jobs --
    @staticmethod
    def allowed(words):
        """Raises PermissionError for what a client may not run."""
        # tia.exe takes options before the command too: the checks below need the command to come first
        if words and words[0].startswith("-"):
            raise PermissionError("the command comes first, then its options")
        if words and words[0] in REFUSED:
            raise PermissionError(REFUSED[words[0]])
        if words and words[0] == "file":
            file_allowed(words)

    def _listed(self, title, who, stop=None):
        """What makes a job one of the list (GET /v1/jobs). Without a title it is not in it: values read every second."""
        if not title:
            return {}
        with self._lock:
            self._number += 1
            return {"n": self._number, "title": title, "who": dict(who or {}), "stop": stop}

    def list_jobs(self, who, role):
        """Newest first; what waits and runs, and what ended in the last hour."""
        found = []
        for job in list(self.jobs.values()):
            if "n" not in job:
                continue
            reply = job.get("reply") or {}
            found.append({"n": job["n"], "what": job["title"], "who": identity.describe(job["who"]), "mine": self._owns(job, who),
                          "window": job["who"].get("id", ""), "state": "running" if job["state"] == "cancelling" else job["state"],
                          "created": job["created"], "started": job.get("started"), "finished": job.get("finished"),
                          "can": self._may_cancel(job, who, role) and (job["state"] == "queued" or job["state"] == "running" and bool(job["stop"])),
                          **({"code": reply.get("code", 0), "result": _outcome(reply)} if job["state"] == "done" else {})})
        return sorted(found, key=lambda j: (j["state"] == "done", -j["n"]))[:100]

    @staticmethod
    def _owns(job, who):
        return job["who"].get("user") == (who or {}).get("user")

    def _may_cancel(self, job, who, role):
        return self._owns(job, who) or role == "commissioner"

    def cancel(self, number, who, role):
        """A job that waits is taken out; a test script ends before its next step. What TIA Portal does is not broken off:
        it has no way to, and ending it could leave a project or a PLC half written. None: no such job."""
        with self._done:
            key, job = next(((k, j) for k, j in list(self.jobs.items()) if j.get("n") == number), (None, None))
            if job is None:
                return None
            if not self._may_cancel(job, who, role):
                raise roles.NotAllowed("another user's job: only its user, or a commissioner, cancels it")
            state, by = job["state"], identity.describe(who or {})
            if state == "queued":
                job["state"] = "cancelling"  # no worker begins it any more
        if state == "queued":
            self._finish(key, {"code": 4, "out": "", "err": f"cancelled before it began, by {by}", "data": None})
            return {"cancelled": True, "why": "it had not begun"}
        if state == "running" and job["stop"]:
            job["stop"]()
            return {"cancelled": True, "why": "it ends before its next step"}
        return {"cancelled": False, "why": "it has ended" if state == "done" else "it ends already" if state == "cancelling"
                else "TIA Portal is at it and cannot be interrupted: it ends by itself"}

    def _begin(self, job):
        """Whether it is still to be done."""
        with self._done:
            found = self.jobs.get(job)
            if found is None:
                return True
            if found["state"] != "queued":
                return False
            found.update(state="running", started=time.time())
            return True

    def submit_all(self, commands, record=None, title="", who=None):
        """One job for several commands, each checked as a single one is; nothing runs if one is not allowed."""
        for words in commands:
            self.allowed(words)
        return self.call(self.run_all, commands, tia=True, record=record, title=title, who=who)

    @staticmethod
    def run_all(request, commands):
        return {"code": 0, "out": "", "err": "", "data": [request(words) for words in commands]}

    def submit(self, words, internal=False, record=None, title="", who=None):
        """record: (number in the activity log, who), when the result is to be logged too."""
        if not internal:
            self.allowed(words)
        job = uuid.uuid4().hex
        self.jobs[job] = {"state": "queued", "words": words[:2], "created": time.time(), "record": record, **self._listed(title, who)}
        self._queue.put((job, words))
        return job

    def wait(self, job, seconds):
        deadline = time.monotonic() + min(max(seconds, 0), LONGEST_WAIT)
        with self._done:
            while self.jobs.get(job, {}).get("state") != "done" and time.monotonic() < deadline:
                self._done.wait(deadline - time.monotonic())
        found = self.jobs.get(job)
        if found and found["state"] == "done":
            return {"state": "done", "reply": found["reply"]}
        return found and {"state": found["state"]}

    def call(self, function, *args, tia=False, on=None, record=None, title="", who=None, stop=None, **kwargs):
        """A job that runs a function: on the TIA worker (tia=True, it gets the request function first)
        or in the lane of the PLC address it is about (on). Its reply has the shape of a tia reply."""
        job = uuid.uuid4().hex
        self.jobs[job] = {"state": "queued", "words": [getattr(function, "__name__", "call")], "created": time.time(),
                          "record": record, **self._listed(title, who, stop)}
        if tia:
            self._queue.put((job, (function, args, kwargs)))
            return job
        with self._lanes_lock:
            idle = on not in self._lanes
            self._lanes.setdefault(on, deque()).append((job, function, args, kwargs))
        if idle:
            threading.Thread(target=self._work_plc, args=(on,), daemon=True).start()
        return job

    def _finish(self, job, reply):
        record = self.jobs.get(job, {}).get("record")
        if record and self.activity is not None:
            number, who = record
            try:
                self.activity.record("result", who, of=number, result=_outcome(reply))
            except OSError as error:  # it has happened: only its result is missing in the log
                print(f"activity log: the result of entry {number} could not be written: {error}", file=sys.stderr)
        with self._done:
            if job in self.jobs:
                self.jobs[job].update(state="done", reply=reply, finished=time.time())
            self._done.notify_all()
        self._forget_old()

    def _work_plc(self, lane):
        from .plc import Denied
        while True:
            with self._lanes_lock:
                if not self._lanes[lane]:
                    del self._lanes[lane]
                    return
                job, function, args, kwargs = self._lanes[lane].popleft()
            if not self._begin(job):
                continue
            try:
                reply = {"code": 0, "out": "", "err": "", "data": function(*args, **kwargs)}
            except (Denied, roles.NotAllowed) as error:
                reply = {"code": 3, "out": "", "err": f"denied: {error}", "data": None}
            except (ValueError, KeyError, TypeError) as error:
                reply = {"code": 2, "out": "", "err": str(error), "data": None}
            except Exception as error:  # the PLC is unreachable, refused, or the library failed
                reply = {"code": 1, "out": "", "err": f"{type(error).__name__}: {error}", "data": None}
            self._finish(job, reply)

    def _request(self, words):
        if self._tia is None:
            self._tia = self._start()
        return self._tia._request(words)

    def _work(self):
        while True:
            job, words = self._queue.get()
            if not self._begin(job):
                continue
            try:
                if isinstance(words, tuple):  # a function job on the TIA worker (download)
                    function, args, kwargs = words
                    reply = function(self._request, *args, **kwargs)
                else:
                    reply = self._request(words)
            except Exception as error:  # the session ended or could not start: next job starts afresh
                denied = type(error).__name__ in ("Denied", "NotAllowed")
                reply = {"code": 3 if denied else 1, "out": "", "data": None,
                         "err": f"denied: {error}" if denied else f"the TIA session failed: {error}"}
                if denied:
                    self._finish(job, reply)
                    continue
                tia, self._tia = self._tia, None
                if tia is not None:
                    try:
                        tia.close()
                    except Exception:
                        pass
            self._finish(job, reply)

    def _forget_old(self):
        """Once a minute: looking through an hour's jobs after each one took longer the more there were."""
        if time.time() - self._swept < 60:
            return
        self._swept = time.time()
        old = self._swept - 3600
        for job in [j for j, v in list(self.jobs.items()) if v.get("finished", time.time()) < old]:
            self.jobs.pop(job, None)
            self.free.discard(job)

    def health(self):
        return {"ok": True, **BUILD, "tia": "running" if self._tia is not None else "stopped", "lease": self.lease is not None,
                "holder": self.holder()}

    # -- backups: a fallback to the last good state, kept on the PC, at most KEEP per project --
    KEEP_BACKUPS = 2

    def backup(self, request, project):
        """Before a write: a TIA archive of the saved project, unless it has not changed since the newest
        backup (a failed attempt saved nothing, so its backup still holds). Then at most KEEP_BACKUPS per
        project are kept; older ones are deleted here, on the PC: a remote client cannot delete backups."""
        from pathlib import PureWindowsPath
        path = Path(project)
        if not self.roots:
            return {"code": 2, "out": "", "err": "the bridge has no folder for backups (--root)", "data": None}
        folder = self.roots[0] / "backups"
        folder.mkdir(parents=True, exist_ok=True)
        index_file = folder / "index.json"
        try:
            index = json.loads(index_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            index = []
        key = str(path).lower()
        mine = [e for e in index if e["project"] == key and (folder / e["file"]).is_file()]
        now = _signature(path) if path.is_file() else None  # unreadable here: no reuse, always a new archive
        if mine and now and mine[-1]["signature"] == now:
            return {"code": 0, "out": "", "err": "", "data": {"backup": mine[-1]["file"], "made": False,
                                                              "note": "the project has not changed since this backup"}}
        stem = PureWindowsPath(project).stem
        name = base = f"{stem}-backup-{time.strftime('%Y%m%d-%H%M%S')}"
        taken = {e["file"].rsplit(".", 1)[0] for e in index} | {f.stem for f in folder.glob(base + "*")}
        number = 1
        while name in taken:  # two backups in one second keep two names
            number += 1
            name = f"{base}-{number}"
        reply = request(["project", "archive", str(folder), name])
        if reply.get("code"):
            return reply
        made = next((f.name for f in folder.glob(name + ".*")), name)
        mine.append({"project": key, "file": made, "time": time.time(), "signature": now})
        others = [e for e in index if e["project"] != key]
        keep, drop = mine[-self.KEEP_BACKUPS:], mine[:-self.KEEP_BACKUPS]
        # the archives of earlier versions of these tools (before-push-*) count as drop too
        old = [f for f in folder.glob(f"{stem}-before-push-*") if f.name not in {e["file"] for e in keep}]
        removed = []
        for entry in drop:
            (folder / entry["file"]).unlink(missing_ok=True)
            removed.append(entry["file"])
        for stale in old:
            stale.unlink(missing_ok=True)
            removed.append(stale.name)
        index_file.write_text(json.dumps(others + keep, indent=1), encoding="utf-8")
        return {"code": 0, "out": "", "err": "", "data": {"backup": made, "made": True, "removed": removed,
                                                          "kept": [e["file"] for e in keep]}}

    # -- checksums: two projects compared without their sources leaving the PC --
    def checksum(self, request, project, device=None):
        """checksum.of_project of a project; only read. TIA's exports go to a folder here that is removed again."""
        import tempfile
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        import checksum
        from tia import Tia, TiaError

        class Here(Tia):
            """The bridge's TIA Portal, with paths on this PC."""
            def __init__(self):
                self.dirty, self.output, self.notes = False, "", ""

            def _request(self, words):
                return request([str(word) for word in words])

            def close(self):
                pass

        if not self.roots:
            return {"code": 2, "out": "", "err": "the bridge has no folder to work in (--root)", "data": None}
        self.roots[0].mkdir(parents=True, exist_ok=True)
        try:
            with tempfile.TemporaryDirectory(prefix="checksum-", dir=self.roots[0]) as work:
                here = Here()
                here.run("project", "use", project)
                found = checksum.of_project(here, work, lambda text: print(f"checksum: {text}", file=sys.stderr), device)
        except (TiaError, ValueError) as error:
            return {"code": getattr(error, "code", 1) or 1, "out": "", "err": str(error), "data": None}
        return {"code": 0, "out": "", "err": "", "data": found}

    def projects(self):
        """The TIA projects under the roots (the .ap* files, four folders deep at most), newest first."""
        found = []
        for root in self.roots:
            for depth in range(1, 5):
                for path in root.glob("/".join(["*"] * depth)):
                    if path.suffix.lower()[:3] == ".ap" and path.suffix[3:].isdigit() and path.is_file():
                        found.append((path.stat().st_mtime, str(path)))
        return [p for _, p in sorted(set(found), reverse=True)][:200]

    def close(self):
        if self.plc is not None:
            self.plc.close_all()
        if self._tia is not None:
            self._tia.close()

    # -- download: PLCSIM goes ahead, a real PLC only after a person confirms at this PC --
    def download(self, request, device, interface, mode="PN/IE", changes=False, hardware=False,
                 allow_stop=False, start=True, target=None, trust_plc=False, answers=None, may=lambda kind: None, by=""):
        from .plc import Denied
        found = request(["devices"])
        if found.get("code"):
            return found
        address = next((a["address"] for d in found["data"] or [] for item in d.get("items", [])
                        if item.get("name") == device for a in item.get("addresses", []) if a.get("address")), None)
        if address is None:
            return {"code": 2, "out": "", "err": f"no PLC named {device} with an IP address in the project", "data": None}
        words = ["download", "--device", device, "--mode", mode, "--interface", interface, "--yes"]
        for flag, wanted in (("--changes", changes), ("--hardware", hardware), ("--allow-stop", allow_stop),
                             ("--no-start", not start), ("--trust-plc", trust_plc)):
            if wanted:
                words.append(flag)
        if target:
            words += ["--target", target]
        for question, choice in (answers or {}).items():
            words += ["--answer", f"{question}={choice}"]
        project = request(["project", "info"])
        project = (project.get("data") or {}).get("path", "?") if not project.get("code") else "?"
        details = {"address": address, "device": device, "interface": interface, "project": project,
                   "what": "hardware and software" if hardware else "software changes" if changes else "all software",
                   "may stop the CPU": bool(allow_stop), "answers": answers or {}, "trust unknown certificate": trust_plc}
        shown = " ".join(f'"{w}"' if " " in w else w for w in ["tia"] + words)
        details["command"] = "\n".join([
            *([f"asked by:   {by}"] if by else []),
            f"project:    {project}",
            f"PLC:        {device} at {address}",
            f"interface:  {interface}",
            f"download:   {details['what']}" + (", the CPU may be stopped" if allow_stop else ""),
            *([f"answers:    " + ", ".join(f"{q}={c}" for q, c in (answers or {}).items())] if answers else []),
            *(["certificate: an unknown PLC certificate will be trusted"] if trust_plc else []),
            "", "command:", f"  {shown}"])
        if self.plc is None:
            raise Denied("tag access and approvals are not set up on this bridge")
        verdict = self.plc.confirm_download(details, may, by)
        reply = request(words)
        reply.setdefault("data", None)
        reply["err"] = f"target: {address} ({verdict})\n" + (reply.get("err") or "")
        return reply


class Handler(BaseHTTPRequestHandler):
    bridge = None  # set by make_server
    who = None  # the program and the user behind the request, once the user is known
    server_version = "plc-coding-bridge/1"
    disable_nagle_algorithm = True

    def log_message(self, format, *args):  # to stderr, without query strings
        who = f"  {identity.describe(self.who)}" if self.who else ""
        sys.stderr.write(f"{self.address_string()} {self.command} {urlparse(self.path).path} {args[1] if len(args) > 1 else ''}{who}\n")

    def handle(self):
        try:
            super().handle()
        except ConnectionError as error:  # the client closed without waiting for its answer, as a reloaded editor does
            self.close_connection = True
            sys.stderr.write(f"{self.address_string()} gone before the answer to {getattr(self, 'command', None)} "
                             f"{urlparse(getattr(self, 'path', '')).path}: {type(error).__name__}\n")

    def reply(self, status, body=None):
        data = json.dumps(body if body is not None else {}).encode()
        small = gzip.compress(data, 1) if len(data) > 2000 and "gzip" in (self.headers.get("Accept-Encoding") or "") else None
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        if small:  # asked for by who is far away: exported blocks become a fraction of it
            data = small
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        # in one piece: a second small packet would wait until the client's system has confirmed the first one
        self._headers_buffer.append(b"\r\n" + data)
        self.flush_headers()

    def body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            raise ValueError("request too large")
        return json.loads(self.rfile.read(length) or b"{}")

    def route(self):
        self.who, self.role = None, ""  # one connection may carry several requests
        url = urlparse(self.path)
        if self.command == "POST" and url.path == "/v1/login":
            return self.login()
        user = self.bridge.user_of(self.headers.get("Authorization"))
        if user is None:
            return self.reply(401, {"error": "missing or wrong token"})
        self.role = self.bridge.role_of(user)
        self.who = {**identity.read(self.headers.get("X-Client")), **({"user": user} if user else {}), "role": self.role}
        parts = [p for p in url.path.split("/") if p]
        if parts[:1] != ["v1"]:
            return self.reply(404, {"error": "not found"})
        parts = parts[1:]
        if self.command == "GET" and parts == ["health"]:
            return self.reply(200, {**self.bridge.health(), "user": user, "role": self.role,
                                    **({f"{p}_auto": self.bridge.plc.auto(p, user) for p in ("opcua", "s7")} if hasattr(self.bridge.plc, "auto") else {})})
        if self.command == "GET" and parts == ["activity"]:
            return self.activity_route(url)
        if self.command == "POST" and parts == ["logout"]:
            if user:
                self.record("logout")
            given = self.headers.get("Authorization").removeprefix("Bearer ").strip()
            return self.reply(200, {"ended": bool(self.bridge.users and self.bridge.users.logout(given))})
        if self.command == "GET" and parts == ["projects"]:  # looks at folders only: takes nobody's turn
            return self.reply(200, {"projects": self.bridge.projects()})
        if parts == ["lease"] and self.command == "POST":
            lease = self.bridge.take_lease(self.who)
            if lease:
                self.record("turn taken")
                return self.reply(200, {"lease": lease, "idle": self.bridge.idle})
            holder = self.bridge.holder() or {"text": "it has just ended, try again", "idle": 0, "free_in": 0}
            return self.reply(409, {"holder": holder, "error": f"another client holds the lease: {holder['text']}; last used "
                                    f"{holder['idle']} s ago, free after {holder['free_in']} s without use"})
        if parts == ["lease", "return"] and self.command == "POST":  # after a PLC was written, for example
            return self.reply(200, {"ended": self.bridge.release(self.headers.get("X-Lease"), unused=True)})
        if parts == ["lease"] and self.command == "DELETE":
            return self.reply(200 if self.bridge.release(self.headers.get("X-Lease")) else 409, {})
        if parts[:1] == ["jobs"]:  # looking and cancelling take nobody's turn: whoever has it may be what one waits for
            if len(parts) == 1 and self.command == "GET":
                return self.reply(200, {"jobs": self.bridge.list_jobs(self.who, self.role), "now": time.time()})
            if len(parts) == 3 and parts[2] == "cancel" and parts[1].isdigit() and self.command == "POST":
                self.body()
                found = self.bridge.cancel(int(parts[1]), self.who, self.role)
                if found and found["cancelled"]:
                    self.record("cancelled", f"job {parts[1]}")
                return self.reply(200, found) if found else self.reply(404, {"error": "no such job"})
            return self.reply(404, {"error": "not found"})
        if parts[:1] == ["approvals"]:
            return self.approvals_route(parts[1:], url)
        if parts == ["plc", "state"] and self.command == "GET" and self.bridge.plc is not None:
            query = parse_qs(url.query)  # read only, and without the lease: a status display must not wait for a job
            address = query.get("address", [""])[0]
            if not address:
                return self.reply(400, {"error": "address"})
            return self.reply(200, self.bridge.plc.state(address, int(query.get("rack", ["0"])[0]),
                                                         int(query.get("slot", ["1"])[0])))
        # to see which simulators, adapters and devices there are, and to read and write a PLC, takes nobody's turn and
        # renews none, nor does the answer
        free = len(parts) == 2 and (parts[0] == "plc" and parts[1] in NO_LEASE or
                                    self.command == "GET" and parts[0] == "commands" and parts[1] in self.bridge.free)
        for_tia = self.command == "POST" and parts in (["commands"], ["backup"], ["checksum"], ["plc", "download"])
        if not free and not self.bridge.holds(self.headers.get("X-Lease"), self.who, for_tia):
            return self.reply(409, {"error": "take the lease first (POST /v1/lease)"})
        if parts == ["commands"] and self.command == "POST":
            body = self.body()
            is_words = lambda w: isinstance(w, list) and bool(w) and all(isinstance(x, str) for x in w)  # noqa: E731
            words, many = body.get("words"), body.get("commands")
            if not (is_words(words) if many is None else isinstance(many, list) and many and all(map(is_words, many))):
                return self.reply(400, {"error": "words: a list of strings (or commands: a list of those)"})
            for one in [words] if many is None else many:
                self.need(roles.for_command(one), describe_command(one[:3]))
            try:
                for one in [words] if many is None else many:
                    self.bridge.allowed(one)  # before it is logged as begun
                record = self.record_commands([words] if many is None else many)
                first = words if many is None else many[0]
                title = describe_command(first[:3] if first[0] == "file" else first) + (f" and {len(many) - 1} more" if many and len(many) > 1 else "")
                listed = {"title": title[:400], "who": self.who}
                job = (self.bridge.submit(words, record=record, **listed) if many is None else
                       self.bridge.submit_all(many, record=record, **listed))
                # a client that says "wait" gets a quick command's result here, without a second request
                found = self.bridge.wait(job, float(body.get("wait") or 0)) or {}
                return self.reply(202, {"id": job, **found})
            except PermissionError as error:
                self.record("refused", describe_command((words or many[0])[:3]), result=str(error))
                return self.reply(403, {"error": str(error)})
        if parts == ["backup"] and self.command == "POST":
            self.need("engineer", "a backup")
            project = self.body().get("project", "")
            return self.reply(202, {"id": self.bridge.call(self.bridge.backup, project, tia=True, title=f"backup {project}", who=self.who,
                                                           record=self.began("backup", project))})
        if parts == ["checksum"] and self.command == "POST":
            body = self.body()
            self.record("read", f"checksum {body.get('project', '')}")
            return self.reply(202, {"id": self.bridge.call(self.bridge.checksum, body.get("project", ""), body.get("device"), tia=True,
                                                           title=f"checksum {body.get('project', '')}", who=self.who)})
        if parts[:1] == ["plc"] and self.command in ("GET", "POST"):
            return self.plc_route(parts[1:])
        if len(parts) == 2 and parts[0] == "commands" and self.command == "GET":
            wait = float(parse_qs(url.query).get("wait", ["0"])[0])
            found = self.bridge.wait(parts[1], wait)
            return self.reply(200, found) if found else self.reply(404, {"error": "no such job"})
        return self.reply(404, {"error": "not found"})

    # -- what this user may do, and the log of it --
    def need(self, role, what):
        roles.check(self.role, role, self.who.get("user"), what)

    def record(self, event, what=None, **more):
        return self.bridge.activity.record(event, self.who, what=what, **more) if self.bridge.activity is not None else None

    def began(self, event, what):
        """Logs a change before it begins; its job then logs the result."""
        number = self.record(event, what)
        return number and (number, dict(self.who))

    def record_commands(self, commands):
        """Changes with their result; of what only looks: which project was opened, and what was exported."""
        changes = [words for words in commands if roles.for_command(words) != "viewer"]
        if changes:
            return self.began("change", [describe_command(words) for words in changes])
        reads = [words for words in commands if words[:2] == ["project", "use"] or words[1:2] == ["export"]]
        if reads:
            self.record("read", [describe_command(words) for words in reads])
        return None

    def activity_route(self, url):
        self.need("engineer", "the activity log")
        log = self.bridge.activity
        if log is None:
            return self.reply(404, {"error": "this bridge keeps no activity log"})
        query, head = parse_qs(url.query), log.head()
        since = int(query.get("since", ["0"])[0])
        if "last" in query:
            since = max(since, head["n"] - int(query["last"][0]))
        return self.reply(200, {"lines": log.lines(max(0, since), 500), "head": head})

    def login(self):
        self.who = identity.read(self.headers.get("X-Client"))
        if self.bridge.users is None:
            return self.reply(404, {"error": "this bridge has no logins"})
        length = self.headers.get("Content-Length") or ""
        if not length.isdecimal() or int(length) > 4096:  # nobody is known yet: nothing large is read
            self.close_connection = True  # what was sent stays unread
            return self.reply(400, {"error": "a login has a Content-Length of at most 4096"})
        body = self.body()
        if not isinstance(body, dict):
            return self.reply(400, {"error": "user and password"})
        name = str(body.get("user", "")).strip().lower()
        try:
            token = self.bridge.users.login(name, body.get("password", ""))
        except LoginRefused as error:
            if error.status == 401:  # not the many after it, while the name is paused; an unknown "name" may be a password
                known = name in self.bridge.users.names()
                self.record("login refused", f"wrong password for {name}" if known else "a name that is no user")
            return self.reply(error.status, {"error": str(error)})
        self.role = self.bridge.role_of(name)
        self.who.update(user=name, role=self.role)
        self.record("login")
        return self.reply(200, {"token": token, "user": name, "role": self.role})

    @staticmethod
    def role_to_answer(request):
        """Who may confirm a change is who may ask for it."""
        return roles.for_target("plcsim" if str(request.get("target", "")).startswith("PLCSIM") else "real")

    def asker(self):
        """For the person who confirms: the login first, which is proven, then what the program says about itself."""
        program = {k: v for k, v in self.who.items() if k not in ("user", "role", "account")}
        window = self.who.get("id") if identity.is_editor(self.who) else ""
        return identity.Asker(identity.person(self.who, self.role) + (f", with {identity.describe(program)}" if program else ""), self.who.get("user"), window,
                              roles.allows(self.role, roles.for_target("real")))

    def is_mine(self, request):
        """A confirmation is asked of the user whose change it is, in the editor's window it was made in: not in every
        window that is open somewhere, nor in an old one. A script has no window, so all of its user's show it."""
        asked = request.get("from")
        if not roles.allows(self.role, self.role_to_answer(request)):
            return False
        return asked is None or asked["user"] == (self.who.get("user") or "") and asked["window"] in ("", self.who.get("id"))

    def approvals_route(self, parts, url):
        """Requests waiting for a person, for the editor: without the lease (the job waiting holds it)."""
        board = getattr(self.bridge.plc, "approver", None)
        if not hasattr(board, "open_requests") or board.mode == "off":
            return self.reply(404, {"error": "approval from the editor is off on this bridge"})
        if not parts and self.command == "GET":
            wait = min(float(parse_qs(url.query).get("wait", ["0"])[0]), LONGEST_WAIT)
            pending = board.open_requests(wait)
            mine = [r for r in pending if self.is_mine(r["request"])]
            if pending and not mine and wait:  # the request is there at once, and not for this user: no busy asking
                time.sleep(min(wait, 3))
            decided = [{k: d[k] for k in ("id", "allowed", "by")} for d in getattr(board, "recent", [])
                       if self.is_mine(d["request"])]
            return self.reply(200, {"mode": board.mode, "pending": mine, "decided": decided})
        if len(parts) == 1 and self.command == "POST":
            body = self.body()
            found = next((r for r in board.open_requests() if r["id"] == parts[0]), None)
            if found:
                self.need(self.role_to_answer(found["request"]), "to answer this confirmation")
                asked = found["request"].get("from")
                if body.get("allow") and asked and asked["user"] != (self.who.get("user") or ""):
                    raise roles.NotAllowed(f"this is a change of {asked['user'] or 'the bridge token'}: only that user can allow it in the editor, or somebody at the TIA PC")
            try:
                return self.reply(200, board.answer(parts[0], bool(body.get("allow")), body.get("scope", "once"),
                                                    body.get("code"), by=f"the editor: {self.asker()}"))
            except KeyError as error:
                return self.reply(404, {"error": str(error.args[0])})
            except PermissionError as error:
                self.record("refused", "to confirm from the editor", result=str(error))
                return self.reply(403, {"error": str(error)})
        return self.reply(404, {"error": "approvals: GET, or POST /v1/approvals/<id>"})

    def plc_route(self, parts):
        bridge = self.bridge
        if bridge.plc is None:
            return self.reply(404, {"error": "tag access is not set up on this bridge"})
        body = self.body() if self.command == "POST" else {}
        action = parts[0] if parts else ""
        service = bridge.plc
        who, role = self.who.get("user"), self.role  # fixed now: the job runs later, and this handler may go on

        def may(kind):  # where only the job itself finds out which kind of PLC it is
            roles.check(role, roles.for_target(kind), who, "a change to a real PLC" if kind != "plcsim" else "a change to a simulator")
        calls = {
            "instances": lambda: (service.instances, (), {}),
            "adapters": lambda: (service.adapters, (), {}),
            "plcsim": lambda: (service.plcsim, (body["action"],), {"name": body.get("name")}),
            "scan": lambda: (service.scan, (), {"adapter": body.get("adapter")} if body.get("adapter") else {}),
            "connect": lambda: (service.connect, (body["protocol"], body["address"]),
                                {**{k: v for k, v in body.items() if k in ("rack", "slot", "port", "url", "user", "password")},
                                 "leased": not body.get("shared") and bridge._is_lease(self.headers.get("X-Lease"))}),
            "read": lambda: (service.read, (body["id"], list(body["tags"])), {"each": True} if body.get("each") is True else {}),
            "write": lambda: (service.write, (body["id"], dict(body["values"])), {"by": self.asker()}),
            "run": lambda: (service.run, (body["id"], str(body["script"])), {"by": self.asker()}),
            "opcua-auto": lambda: (service.set_auto, ("opcua", body["on"] is True), {"user": who, "by": self.asker()}),
            "s7-auto": lambda: (service.set_auto, ("s7", body["on"] is True), {"user": who, "by": self.asker()}),
            "disconnect": lambda: (service.disconnect, (body["id"],), {}),
            "netscan": lambda: (service.net_scan, (body["subnet"],),
                                {"ports": body.get("ports"), "rate": body.get("rate", 20), "may": may, "by": self.asker()}),
            "netcapture": lambda: (service.net_capture, (body["adapter"],),
                                   {"seconds": body.get("seconds", 30), "snap": body.get("snap", 128)}),
            "diagnose": lambda: (service.diagnose_tcp, (body["plc"],),
                                 {"server": body.get("server", ""), "port": int(body.get("port") or 0),
                                  "status": body.get("status"), "connected": body.get("connected"),
                                  "attempts": body.get("attempts")}),
        }
        if action == "download":
            if not bridge.downloads:
                return self.reply(403, {"error": "downloads are off on this bridge (start it with --downloads)"})
            keys = ("mode", "changes", "hardware", "allow_stop", "start", "target", "trust_plc", "answers")
            options = {k: body[k] for k in keys if k in body}
            self.need("engineer", "a download")  # at least; whether the PLC is a real one shows in the job
            record = self.began("download", describe_command(
                [body["device"], body["interface"], *[f"{k}={v}" for k, v in options.items()]]))
            return self.reply(202, {"id": bridge.call(bridge.download, body["device"], body["interface"], tia=True,
                                                      title=f"download to {body['device']}", who=self.who, record=record, may=may, by=self.asker(), **options)})
        if action not in calls:
            return self.reply(404, {"error": "plc: instances, plcsim, adapters, scan, connect, read, write, run, disconnect, opcua-auto, s7-auto, download"})
        try:
            function, args, kwargs = calls[action]()
        except KeyError as error:
            return self.reply(400, {"error": f"missing {error.args[0]}"})
        if action == "disconnect" and "id" in body:
            service.cancel(body["id"])  # now: the disconnect itself waits behind a script that runs
        where = service.address_of(body["id"]) if "id" in body else None
        # each connection has a lane: a write that waits for a person holds up nobody else's values
        on = body["id"] if where else body["address"] if action == "connect" else None
        record = None
        if action in ("write", "run"):
            self.need("engineer", "a write")
            # who may write to a real PLC may write to this one, whatever it is: nothing to look up
            kind = service.kind_of(body["id"], look=role == "engineer")
            if kind:  # else there is no such connection, and the job says so
                may(kind)
            what = {"address": where, "target": kind, **({"values": args[1]} if action == "write" else {"script": args[1]})}
            record = self.began("write" if action == "write" else "test script", what)
        elif action in ("opcua-auto", "s7-auto"):
            name = "S7" if action == "s7-auto" else "OPC UA"
            self.need("engineer", f"to have {name} writes done without asking")
            on = f"{action} {who or ''}"  # it may wait for a person: nobody else's lane
            record = self.began("confirmations", f"{name} writes without asking: {'on' if args[1] else 'off'}")
        elif action == "plcsim" and body["action"] != "list":
            self.need("engineer", "to start or stop a simulator")
            record = self.began("simulator", f"{body['action']} {body.get('name')}")
        elif action in ("netscan", "netcapture"):
            self.need("engineer", "to scan or record a network")
            record = self.began("network", f"{action} {args[0]}")
        elif action == "connect":
            self.record("read", f"{body['protocol']} connection to {body['address']}")
        listed = {} if action in ("read", "disconnect", "instances", "adapters") or body.get("action") == "list" else {
            "title": f"{TITLES.get(action, action)} {where or body.get('address') or body.get('subnet') or body.get('plc') or body.get('name') or ''}".strip(),
            "who": self.who, "stop": (lambda: service.stop_script(body["id"])) if action == "run" else None}
        job = bridge.call(function, *args, on=on and str(on).lower(), record=record, **listed, **kwargs)
        if action in NO_LEASE:
            bridge.free.add(job)
        # a client that says "wait" gets a quick answer here, without a second request
        return self.reply(202, {"id": job, **(bridge.wait(job, float(body.get("wait") or 0)) or {})})

    def handle_one(self):
        try:
            self.route()
        except roles.NotAllowed as error:
            try:
                self.record("refused", str(error))
            except OSError:
                pass  # nothing happened, so nothing is lost but this note
            self.reply(403, {"error": str(error)})
        except (ConnectionError, TimeoutError):
            raise  # the client has gone
        except OSError as error:
            print(f"activity log: {error}", file=sys.stderr)
            self.reply(503, {"error": f"not done: the bridge cannot write its activity log or read a file it needs ({error})"})
        except (ValueError, json.JSONDecodeError) as error:
            self.reply(400, {"error": str(error)})

    do_GET = do_POST = do_DELETE = handle_one


def _outcome(reply):
    """A job's reply in a few words, for the activity log."""
    data = reply.get("data")
    if reply.get("code"):
        return ("refused: " if reply["code"] == 3 else "failed: ") + (reply.get("err") or "").strip()[:500]
    if isinstance(data, list) and any(isinstance(d, dict) and d.get("code") for d in data):  # one of several commands
        return "failed: " + next(d.get("err") or "" for d in data if isinstance(d, dict) and d.get("code")).strip()[:500]
    if isinstance(data, dict):
        said = {k: data[k] for k in ("state", "errors", "passed", "backup") if k in data}
        if said:
            return "done, " + ", ".join(f"{k}: {v}" for k, v in said.items())
    return "done"


def _signature(project):
    """Size and time of the project file and its data store: saving changes them, opening does not."""
    files = [project] + [project.parent / "System" / name for name in ("PEData.plf", "PEData.idx")]
    return [[f.name, f.stat().st_size, f.stat().st_mtime_ns] for f in files if f.is_file()]


def make_server(bridge, port=8765, host="127.0.0.1"):
    handler = type("BoundHandler", (Handler,), {"bridge": bridge})
    return ThreadingHTTPServer((host, port), handler)


def tia_starter(exe, root, command=None, downloads=False):
    def start():
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from tia import Tia
        allow = ["--allow-download"] if downloads else []
        return Tia(no_save=True, command=[*(command or [exe]), "--remote", "--root", root, *allow])
    return start


def end_with(process, server):
    """Stops the server when that Windows process has ended: the setup window that shows the bridge (install.exe) is gone."""
    import ctypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    handle = kernel.OpenProcess(0x00100000, False, process)  # SYNCHRONIZE

    def wait():
        if handle:
            kernel.WaitForSingleObject(handle, 0xFFFFFFFF)
        server.shutdown()
    threading.Thread(target=wait, daemon=True).start()


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m bridge.server", description=__doc__.split("\n\n")[0])
    parser.add_argument("--exe", default=os.environ.get("TIA_CLI", r"C:\Tools\tia\tia.exe"))
    parser.add_argument("--root", default=r"C:\tia-remote", help="folders the remote side may use, ';'-separated")
    parser.add_argument("--token-file", help="file holding the token")
    parser.add_argument("--new-token", metavar="FILE", help="write a new random token to FILE and stop")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--idle", type=int, default=600, help="seconds before an unused lease ends")
    parser.add_argument("--downloads", action="store_true",
                        help="allow downloads: to PLCSIM directly, to a real PLC only after a person confirms here")
    parser.add_argument("--no-plc", action="store_true", help="no tag access (OPC UA, S7) through the bridge")
    parser.add_argument("--confirm", choices=("all", "real"), default="all",
                        help="who needs a person's confirmation for downloads and writes: all (every PLC, PLCSIM included: "
                             "the default) or real (PLCSIM goes ahead, for fast simulator runs)")
    parser.add_argument("--opcua-writes", choices=("ask", "auto"), default="ask",
                        help="ask: OPC UA writes are confirmed as --confirm says, until a user has that switched off in the editor, which "
                             "is confirmed once; auto: nobody's OPC UA writes are confirmed, at real PLCs either (the roles still count)")
    parser.add_argument("--s7-writes", choices=("ask", "auto"), default="ask", help="the same for S7 writes (PUT)")
    parser.add_argument("--remote-approval", choices=("off", "totp", "open"), default="off",
                        help="whether the editor may answer a confirmation for a real PLC: off (only this PC's window), "
                             "totp (with the code of an authenticator app on the person's phone: an AI agent on the "
                             "editor's machine cannot), open (anyone with the bridge's tokens, AI agents included)")
    parser.add_argument("--totp-file", default=str(Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "plc-coding" / "approval.totp"),
                        help="the authenticator secret for --remote-approval totp (python -m bridge.totp new <file>)")
    parser.add_argument("--users-file", default=str(default_file()),
                        help="who may log in with a password (python -m bridge.users add <name>); the activity log is "
                             "in the folder activity beside it")
    parser.add_argument("--token-role", choices=roles.ROLES, default="commissioner",
                        help="what the bridge's own token may do (it names no person: 'viewer' makes people log in)")
    arguments = parser.parse_args(argv)
    if arguments.new_token:
        token = secrets.token_urlsafe(32)
        Path(arguments.new_token).write_text(token + "\n", encoding="utf-8")
        print(token)
        return 0
    if not arguments.token_file:
        parser.error("--token-file is needed (create one with --new-token)")
    token = Path(arguments.token_file).read_text(encoding="utf-8").strip()
    if len(token) < 32:
        parser.error("the token is too short: create one with --new-token")
    plc = None
    if not arguments.no_plc:
        from .plc import ApprovalBoard, PlcService, default_approver
        secret = None
        if arguments.remote_approval == "totp":
            try:
                secret = Path(arguments.totp_file).read_text(encoding="utf-8").strip()
            except OSError:
                parser.error(f"--remote-approval totp: no secret in {arguments.totp_file}; "
                             f"create it with: python -m bridge.totp new {arguments.totp_file}")
        board = ApprovalBoard(default_approver(), arguments.remote_approval, secret,
                              log=lambda text: print(time.strftime("%H:%M:%S ") + text, file=sys.stderr, flush=True))
        plc = PlcService(approver=board, confirm=arguments.confirm)
        for protocol, name, chosen in (("opcua", "OPC UA", arguments.opcua_writes), ("s7", "S7", arguments.s7_writes)):
            if chosen == "auto":
                plc.free_for_all.add(protocol)
                print(f"WARNING: {name} writes are NOT confirmed by anybody, at real PLCs either (--{protocol}-writes auto)", file=sys.stderr)
        print(f"tag access on; confirmed by a person: {'every PLC, PLCSIM included' if arguments.confirm == 'all' else 'real PLCs (PLCSIM goes ahead)'}; "
              f"where: this PC's window"
              + {"off": "", "totp": ", or the editor with the code from the authenticator app",
                 "open": ", or the editor WITHOUT a code (anyone with the bridge's tokens, AI agents included)"}[arguments.remote_approval],
              file=sys.stderr)
    users = Users(arguments.users_file)
    activity = Activity(Path(arguments.users_file).parent / "activity")
    activity.record("bridge started", {}, what={"downloads": arguments.downloads, "confirm": arguments.confirm, "OPC UA writes": arguments.opcua_writes,
                                                "S7 writes": arguments.s7_writes, "version": BUILD["version"],
                                                "remote approval": arguments.remote_approval, "token role": arguments.token_role})
    print(f"version {BUILD['version'] or 'not known'}, code {BUILD['code']}", file=sys.stderr)
    print(f"activity log: {activity.folder}; the bridge's own token has the role {arguments.token_role}", file=sys.stderr)
    if users.names():
        print("logins: " + ", ".join(f"{name} ({users.role_of(name)})" for name in users.names()), file=sys.stderr)
    bridge = Bridge(tia_starter(arguments.exe, arguments.root, downloads=arguments.downloads), token,
                    arguments.idle, plc=plc, downloads=arguments.downloads, users=users, activity=activity, token_role=arguments.token_role,
                    roots=[r.strip() for r in arguments.root.split(";") if r.strip()])
    server = make_server(bridge, arguments.port)
    print(f"bridge on http://127.0.0.1:{arguments.port}, tia: {arguments.exe}, roots: {arguments.root}", file=sys.stderr)
    if os.name == "nt" and os.environ.get("PLC_BRIDGE_PARENT", "").isdigit():
        end_with(int(os.environ.pop("PLC_BRIDGE_PARENT")), server)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        bridge.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
