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

    def __init__(self, start, token, idle=600):
        self._start = start  # () -> object with _request(words) -> reply dict, and close()
        self._token = token.encode()
        self.idle = idle
        self._tia = None
        self._lock = threading.Lock()
        self.lease = None
        self._used = 0.0
        self.jobs = {}
        self._queue = queue.Queue()
        self._done = threading.Condition()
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

    def _watch(self):
        while True:
            time.sleep(min(30, max(1, self.idle / 4)))
            with self._lock:
                if self.lease and time.monotonic() - self._used >= self.idle:
                    self._end_lease()

    # -- jobs --
    def submit(self, words, internal=False):
        if not internal and words and words[0] in REFUSED:
            raise PermissionError(REFUSED[words[0]])
        if not internal and words and words[0] == "file":
            file_allowed(words)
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

    def _work(self):
        while True:
            job, words = self._queue.get()
            if job in self.jobs:
                self.jobs[job]["state"] = "running"
            try:
                if self._tia is None:
                    self._tia = self._start()
                reply = self._tia._request(words)
            except Exception as error:  # the session ended or could not start: next job starts afresh
                reply = {"code": 1, "out": "", "err": f"the TIA session failed: {error}", "data": None}
                tia, self._tia = self._tia, None
                if tia is not None:
                    try:
                        tia.close()
                    except Exception:
                        pass
            with self._done:
                if job in self.jobs:
                    self.jobs[job].update(state="done", reply=reply, finished=time.time())
                self._done.notify_all()
            self._forget_old()

    def _forget_old(self):
        old = time.time() - 3600
        for job in [j for j, v in self.jobs.items() if v.get("finished", time.time()) < old]:
            self.jobs.pop(job, None)

    def health(self):
        return {"ok": True, "tia": "running" if self._tia is not None else "stopped", "lease": self.lease is not None}

    def close(self):
        if self._tia is not None:
            self._tia.close()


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
        if not self.bridge.holds(self.headers.get("X-Lease")):
            return self.reply(409, {"error": "take the lease first (POST /v1/lease)"})
        if parts == ["commands"] and self.command == "POST":
            words = self.body().get("words")
            if not isinstance(words, list) or not words or not all(isinstance(w, str) for w in words):
                return self.reply(400, {"error": "words: a list of strings"})
            try:
                return self.reply(202, {"id": self.bridge.submit(words)})
            except PermissionError as error:
                return self.reply(403, {"error": str(error)})
        if len(parts) == 2 and parts[0] == "commands" and self.command == "GET":
            wait = float(parse_qs(url.query).get("wait", ["0"])[0])
            found = self.bridge.wait(parts[1], wait)
            return self.reply(200, found) if found else self.reply(404, {"error": "no such job"})
        return self.reply(404, {"error": "not found"})

    def handle_one(self):
        try:
            self.route()
        except (ValueError, json.JSONDecodeError) as error:
            self.reply(400, {"error": str(error)})

    do_GET = do_POST = do_DELETE = handle_one


def make_server(bridge, port=8765, host="127.0.0.1"):
    handler = type("BoundHandler", (Handler,), {"bridge": bridge})
    return ThreadingHTTPServer((host, port), handler)


def tia_starter(exe, root, command=None):
    def start():
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from tia import Tia
        return Tia(no_save=True, command=[*(command or [exe]), "--remote", "--root", root])
    return start


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m bridge.server", description=__doc__.split("\n\n")[0])
    parser.add_argument("--exe", default=os.environ.get("TIA_CLI", r"C:\Tools\tia\tia.exe"))
    parser.add_argument("--root", default=r"C:\tia-remote", help="folders the remote side may use, ';'-separated")
    parser.add_argument("--token-file", help="file holding the token")
    parser.add_argument("--new-token", metavar="FILE", help="write a new random token to FILE and stop")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--idle", type=int, default=600, help="seconds before an unused lease ends")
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
    bridge = Bridge(tia_starter(arguments.exe, arguments.root), token, arguments.idle)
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
