"""HTTP bridge on the Windows PC with TIA Portal: plc-coding on any machine reaches tia.exe through it,
normally over HTTPS through a Cloudflare Tunnel guarded by Cloudflare Access (docs/siemens-adapter.md, docs/deploy.md).

    python -m bridge.server --exe C:\\Tools\\tia\\tia.exe --root "C:\\tia-remote;C:\\Projects" --token-file C:\\tia-remote\\bridge.token
    python -m bridge.server --new-token C:\\tia-remote\\bridge.token      # writes a random token, prints it once

It runs one 'tia.exe serve --remote --root ...' and passes requests to it one at a time, so
src/Remote.cs still refuses download and paths outside the roots. In front of that:
- it listens on 127.0.0.1 only; cloudflared is what reaches it;
- every request needs "Authorization: Bearer <token>";
- one client at a time holds the lease, and commands need it (X-Lease), so two clients never
  interleave in one project; a lease idle for --idle seconds ends, and its project is closed;
- a command is a job: POST returns its id at once, GET waits up to 25 s for it, because a proxy
  (Cloudflare: about 100 s) ends a request that takes longer than starting TIA Portal or a compile.

API (JSON):
    GET    /v1/health                           {"ok", "tia": "running"|"stopped", "lease": bool}
    POST   /v1/lease                            {"lease", "idle"}          409 when another holds it
    DELETE /v1/lease                            closes the project, frees the lease
    POST   /v1/commands   {"words": [...]}      202 {"id"}                 403 for download
    GET    /v1/commands/<id>?wait=<s>           {"state": "queued"|"running"|"done", "reply"?}
"""
import argparse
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


class Bridge:
    """The state behind the HTTP handler: one TIA session, one lease, a queue of jobs."""

    def __init__(self, start, token, idle=600, plc=None, downloads=False, roots=()):
        self._start = start  # () -> object with _request(words) -> reply dict, and close()
        self.plc = plc  # bridge.plc.PlcService, or None: no tag access
        self.downloads = downloads  # whether /v1/plc/download exists (tia.exe then runs with --allow-download)
        self.roots = [Path(r) for r in roots]  # where projects may be: listed for clients that pick one
        if plc is not None and self.roots:  # captures stay on the PC, outside the file channel (plc-coding/)
            plc.captures = self.roots[0] / "captures"
        self._token = token.encode()
        self.idle = idle
        self._tia = None
        self._lock = threading.Lock()
        self.lease = None
        self._used = 0.0
        self.jobs = {}
        self._queue = queue.Queue()
        self._done = threading.Condition()
        # Tag access waits neither behind TIA Portal nor behind another PLC: a PLC that is off holds every
        # connect for seconds. So each PLC address has a lane of its own, in order; None is for the rest.
        self._lanes = {}  # address -> its waiting jobs; a lane and its thread exist only while it has work
        self._lanes_lock = threading.Lock()
        threading.Thread(target=self._work, daemon=True).start()
        threading.Thread(target=self._watch, daemon=True).start()

    # -- who may ask --
    def authorised(self, header):
        given = (header or "").removeprefix("Bearer ").strip().encode()
        return bool(given) and hmac.compare_digest(given, self._token)

    def take_lease(self):
        with self._lock:
            if self.lease and time.monotonic() - self._used < self.idle:
                return None
            if self.lease:
                self._end_lease()
            self.lease, self._used = secrets.token_urlsafe(16), time.monotonic()
            return self.lease

    def holds(self, lease):
        with self._lock:
            ok = bool(lease) and self.lease is not None and hmac.compare_digest(lease.encode(), self.lease.encode())
            if ok:
                self._used = time.monotonic()
            return ok

    def release(self, lease):
        with self._lock:
            if not (lease and self.lease and hmac.compare_digest(lease.encode(), self.lease.encode())):
                return False
            self._end_lease()
            return True

    def _end_lease(self):
        self.lease = None
        self.submit(["project", "close"], internal=True)  # the next client starts on no project
        if self.plc is not None:
            # and with no PLC connection, and no write permission, left over. In each PLC's own lane, so that
            # what the old client still had waiting there (a connect, too) is over before it is closed
            with self._lanes_lock:
                busy = {address for address in self._lanes if address is not None}
            for address in busy | self.plc.addresses():
                self.call(self.plc.close_all, address, on=address)

    def _watch(self):
        while True:
            time.sleep(min(30, max(1, self.idle / 4)))
            with self._lock:
                if self.lease and time.monotonic() - self._used >= self.idle:
                    self._end_lease()
            for address in self.plc.addresses(unused=self.idle) if self.plc is not None else ():
                self.call(self.plc.close_unused, self.idle, address, on=address)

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

    def submit_all(self, commands):
        """One job for several commands, each checked as a single one is; nothing runs if one is not allowed."""
        for words in commands:
            self.allowed(words)
        return self.call(self.run_all, commands, tia=True)

    @staticmethod
    def run_all(request, commands):
        return {"code": 0, "out": "", "err": "", "data": [request(words) for words in commands]}

    def submit(self, words, internal=False):
        if not internal:
            self.allowed(words)
        job = uuid.uuid4().hex
        self.jobs[job] = {"state": "queued", "words": words[:2], "created": time.time()}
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

    def call(self, function, *args, tia=False, on=None, **kwargs):
        """A job that runs a function: on the TIA worker (tia=True, it gets the request function first)
        or in the lane of the PLC address it is about (on). Its reply has the shape of a tia reply."""
        job = uuid.uuid4().hex
        self.jobs[job] = {"state": "queued", "words": [getattr(function, "__name__", "call")], "created": time.time()}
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
            if job in self.jobs:
                self.jobs[job]["state"] = "running"
            try:
                reply = {"code": 0, "out": "", "err": "", "data": function(*args, **kwargs)}
            except Denied as error:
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
            if job in self.jobs:
                self.jobs[job]["state"] = "running"
            try:
                if isinstance(words, tuple):  # a function job on the TIA worker (download)
                    function, args, kwargs = words
                    reply = function(self._request, *args, **kwargs)
                else:
                    reply = self._request(words)
            except Exception as error:  # the session ended or could not start: next job starts afresh
                denied = type(error).__name__ == "Denied"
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
        old = time.time() - 3600
        for job in [j for j, v in list(self.jobs.items()) if v.get("finished", time.time()) < old]:
            self.jobs.pop(job, None)

    def health(self):
        return {"ok": True, "tia": "running" if self._tia is not None else "stopped", "lease": self.lease is not None}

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
                 allow_stop=False, start=True, target=None, trust_plc=False, answers=None):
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
            f"project:    {project}",
            f"PLC:        {device} at {address}",
            f"interface:  {interface}",
            f"download:   {details['what']}" + (", the CPU may be stopped" if allow_stop else ""),
            *([f"answers:    " + ", ".join(f"{q}={c}" for q, c in (answers or {}).items())] if answers else []),
            *(["certificate: an unknown PLC certificate will be trusted"] if trust_plc else []),
            "", "command:", f"  {shown}"])
        if self.plc is None:
            raise Denied("tag access and approvals are not set up on this bridge")
        verdict = self.plc.confirm_download(details)
        reply = request(words)
        reply.setdefault("data", None)
        reply["err"] = f"target: {address} ({verdict})\n" + (reply.get("err") or "")
        return reply


class Handler(BaseHTTPRequestHandler):
    bridge = None  # set by make_server
    server_version = "plc-coding-bridge/1"

    def log_message(self, format, *args):  # to stderr, without query strings
        sys.stderr.write(f"{self.address_string()} {self.command} {urlparse(self.path).path} {args[1] if len(args) > 1 else ''}\n")

    def reply(self, status, body=None):
        data = json.dumps(body if body is not None else {}).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            raise ValueError("request too large")
        return json.loads(self.rfile.read(length) or b"{}")

    def route(self):
        if not self.bridge.authorised(self.headers.get("Authorization")):
            return self.reply(401, {"error": "missing or wrong token"})
        url = urlparse(self.path)
        parts = [p for p in url.path.split("/") if p]
        if parts[:1] != ["v1"]:
            return self.reply(404, {"error": "not found"})
        parts = parts[1:]
        if self.command == "GET" and parts == ["health"]:
            return self.reply(200, self.bridge.health())
        if parts == ["lease"] and self.command == "POST":
            lease = self.bridge.take_lease()
            return self.reply(200, {"lease": lease, "idle": self.bridge.idle}) if lease else \
                self.reply(409, {"error": "another client holds the lease"})
        if parts == ["lease"] and self.command == "DELETE":
            return self.reply(200 if self.bridge.release(self.headers.get("X-Lease")) else 409, {})
        if parts[:1] == ["approvals"]:
            return self.approvals_route(parts[1:], url)
        if parts == ["plc", "state"] and self.command == "GET" and self.bridge.plc is not None:
            query = parse_qs(url.query)  # read only, and without the lease: a status display must not wait for a job
            address = query.get("address", [""])[0]
            if not address:
                return self.reply(400, {"error": "address"})
            return self.reply(200, self.bridge.plc.state(address, int(query.get("rack", ["0"])[0]),
                                                         int(query.get("slot", ["1"])[0])))
        if not self.bridge.holds(self.headers.get("X-Lease")):
            return self.reply(409, {"error": "take the lease first (POST /v1/lease)"})
        if parts == ["commands"] and self.command == "POST":
            body = self.body()
            is_words = lambda w: isinstance(w, list) and bool(w) and all(isinstance(x, str) for x in w)  # noqa: E731
            words, many = body.get("words"), body.get("commands")
            if not (is_words(words) if many is None else isinstance(many, list) and many and all(map(is_words, many))):
                return self.reply(400, {"error": "words: a list of strings (or commands: a list of those)"})
            try:
                job = self.bridge.submit(words) if many is None else self.bridge.submit_all(many)
                # a client that says "wait" gets a quick command's result here, without a second request
                found = self.bridge.wait(job, float(body.get("wait") or 0)) or {}
                return self.reply(202, {"id": job, **found})
            except PermissionError as error:
                return self.reply(403, {"error": str(error)})
        if parts == ["backup"] and self.command == "POST":
            if not self.bridge.holds(self.headers.get("X-Lease")):
                return self.reply(409, {"error": "take the lease first (POST /v1/lease)"})
            project = self.body().get("project", "")
            return self.reply(202, {"id": self.bridge.call(self.bridge.backup, project, tia=True)})
        if parts == ["checksum"] and self.command == "POST":
            body = self.body()
            return self.reply(202, {"id": self.bridge.call(self.bridge.checksum, body.get("project", ""), body.get("device"), tia=True)})
        if parts == ["projects"] and self.command == "GET":
            return self.reply(200, {"projects": self.bridge.projects()})
        if parts[:1] == ["plc"] and self.command in ("GET", "POST"):
            return self.plc_route(parts[1:])
        if len(parts) == 2 and parts[0] == "commands" and self.command == "GET":
            wait = float(parse_qs(url.query).get("wait", ["0"])[0])
            found = self.bridge.wait(parts[1], wait)
            return self.reply(200, found) if found else self.reply(404, {"error": "no such job"})
        return self.reply(404, {"error": "not found"})

    def approvals_route(self, parts, url):
        """Requests waiting for a person, for the editor: without the lease (the job waiting holds it)."""
        board = getattr(self.bridge.plc, "approver", None)
        if not hasattr(board, "open_requests") or board.mode == "off":
            return self.reply(404, {"error": "approval from the editor is off on this bridge"})
        if not parts and self.command == "GET":
            wait = float(parse_qs(url.query).get("wait", ["0"])[0])
            return self.reply(200, {"mode": board.mode, "pending": board.open_requests(wait)})
        if len(parts) == 1 and self.command == "POST":
            body = self.body()
            try:
                return self.reply(200, board.answer(parts[0], bool(body.get("allow")), body.get("scope", "once"),
                                                    body.get("code")))
            except KeyError as error:
                return self.reply(404, {"error": str(error.args[0])})
            except PermissionError as error:
                return self.reply(403, {"error": str(error)})
        return self.reply(404, {"error": "approvals: GET, or POST /v1/approvals/<id>"})

    def plc_route(self, parts):
        bridge = self.bridge
        if bridge.plc is None:
            return self.reply(404, {"error": "tag access is not set up on this bridge"})
        body = self.body() if self.command == "POST" else {}
        action = parts[0] if parts else ""
        service = bridge.plc
        calls = {
            "instances": lambda: (service.instances, (), {}),
            "adapters": lambda: (service.adapters, (), {}),
            "plcsim": lambda: (service.plcsim, (body["action"],), {"name": body.get("name")}),
            "scan": lambda: (service.scan, (), {"adapter": body.get("adapter")} if body.get("adapter") else {}),
            "connect": lambda: (service.connect, (body["protocol"], body["address"]),
                                {k: v for k, v in body.items() if k in ("rack", "slot", "port", "url", "user", "password")}),
            "read": lambda: (service.read, (body["id"], list(body["tags"])), {}),
            "write": lambda: (service.write, (body["id"], dict(body["values"])), {}),
            "run": lambda: (service.run, (body["id"], str(body["script"])), {}),
            "disconnect": lambda: (service.disconnect, (body["id"],), {}),
            "netscan": lambda: (service.net_scan, (body["subnet"],),
                                {"ports": body.get("ports"), "rate": body.get("rate", 20)}),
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
            return self.reply(202, {"id": bridge.call(bridge.download, body["device"], body["interface"], tia=True,
                                                      **{k: body[k] for k in keys if k in body})})
        if action not in calls:
            return self.reply(404, {"error": "plc: instances, plcsim, adapters, scan, connect, read, write, run, disconnect, download"})
        try:
            function, args, kwargs = calls[action]()
        except KeyError as error:
            return self.reply(400, {"error": f"missing {error.args[0]}"})
        on = service.address_of(body["id"]) if "id" in body else body["address"] if action == "connect" else None
        return self.reply(202, {"id": bridge.call(function, *args, on=on and str(on).lower(), **kwargs)})

    def handle_one(self):
        try:
            self.route()
        except (ValueError, json.JSONDecodeError) as error:
            self.reply(400, {"error": str(error)})

    do_GET = do_POST = do_DELETE = handle_one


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
    parser.add_argument("--remote-approval", choices=("off", "totp", "open"), default="off",
                        help="whether the editor may answer a confirmation for a real PLC: off (only this PC's window), "
                             "totp (with the code of an authenticator app on the person's phone: an AI agent on the "
                             "editor's machine cannot), open (anyone with the bridge's tokens, AI agents included)")
    parser.add_argument("--totp-file", default=str(Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "plc-coding" / "approval.totp"),
                        help="the authenticator secret for --remote-approval totp (python -m bridge.totp new <file>)")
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
        print(f"tag access on; confirmed by a person: {'every PLC, PLCSIM included' if arguments.confirm == 'all' else 'real PLCs (PLCSIM goes ahead)'}; "
              f"where: this PC's window"
              + {"off": "", "totp": ", or the editor with the code from the authenticator app",
                 "open": ", or the editor WITHOUT a code (anyone with the bridge's tokens, AI agents included)"}[arguments.remote_approval],
              file=sys.stderr)
    bridge = Bridge(tia_starter(arguments.exe, arguments.root, downloads=arguments.downloads), token,
                    arguments.idle, plc=plc, downloads=arguments.downloads,
                    roots=[r.strip() for r in arguments.root.split(";") if r.strip()])
    server = make_server(bridge, arguments.port)
    print(f"bridge on http://127.0.0.1:{arguments.port}, tia: {arguments.exe}, roots: {arguments.root}", file=sys.stderr)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        bridge.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
