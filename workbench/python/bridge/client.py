"""A TIA Portal session through the HTTP bridge: the same API as tia.Tia, from any machine.

    from bridge.client import HttpTia
    with HttpTia("https://tia-pc.example.com", token=...) as tia:
        tia.run("project", "use", r"C:\\Projects\\Line1\\Line1.ap21")
        tia.plc().blocks.export("line1/blocks")       # written there, fetched here

The token comes from ``token=``, PLC_BRIDGE_TOKEN, or the credentials file that ``python -m bridge login``
fills (bridge/credentials.py). Behind Cloudflare Access, a service token is sent from
CF_ACCESS_CLIENT_ID and CF_ACCESS_CLIENT_SECRET, or from the same file. Files go in and out as in tia.remote.RemoteTia.
"""
import http.client
import json
import os
import time
import urllib.error
import urllib.request
import uuid
from pathlib import PurePosixPath

from tia import TiaError, next_step

from . import credentials, identity, kept
from tia.remote import RemoteTia


class HttpTia(RemoteTia):
    def __init__(self, url, *, token=None, timeout=1800, poll=20, keep_lease=False, lease=True):
        """keep_lease: share one lease with this user's other processes (the editor runs several), kept in a
        file beside the credentials. It is taken when the bridge asks for it, and again when it expired. close()
        gives it back when nothing was done in TIA Portal with it, close(turn=True) always: for who is sure that no
        other process of ours is using it (tia.BridgeTurn)."""
        # no process here: the bridge on the other machine runs tia.exe
        self.url = url.rstrip("/")
        try:
            stored = credentials.load(self.url)  # the environment, then ~/.config/plc-coding/credentials.json
        except credentials.CredentialsError as error:
            raise TiaError(str(error), 2) from None
        self.token = token or stored["bridge_token"]
        self._given = bool(token)
        self._kept = kept.Kept(self.url) if kept.possible(self.url) else None
        self.access = (stored["cf_access_client_id"], stored["cf_access_client_secret"])
        if not self.token:
            raise TiaError(f"the bridge needs a token: python -m bridge login {credentials.key(self.url)}, "
                           "or PLC_BRIDGE_TOKEN", 2)
        self.timeout, self.poll = timeout, poll
        self.root = None
        self.job = PurePosixPath("plc-coding") / uuid.uuid4().hex[:12]
        self._count, self._outgoing, self._lock = 0, [], None
        self.dirty, self.output, self.notes = False, "", ""
        self.lease = None
        self.keep_lease = keep_lease
        # lease=False: for what needs none (status, approvals, lists of projects, simulators and devices, a PLC's
        # values). The rest then refuses; with keep_lease it is taken when the bridge asks for it (an older one: for all)
        self.lease = self._take_lease() if lease else None

    # ---- the lease ----
    def _lease_file(self):
        import hashlib
        return credentials.path().parent / f"lease-{hashlib.sha1(credentials.key(self.url).encode()).hexdigest()[:12]}.json"

    @staticmethod
    def _forget_old(mine, age=86400):
        """The leases of bridges that were not used for a day: they ended long ago."""
        for file in mine.parent.glob("lease-*.json"):
            try:
                if file != mine and time.time() - file.stat().st_mtime > age:
                    file.unlink()
            except OSError:
                pass

    def _stored_lease(self):
        try:
            return json.loads(self._lease_file().read_text(encoding="utf-8")).get("lease")
        except (OSError, ValueError):
            return None

    def _valid(self, lease):
        """Whether the bridge still takes this lease: asking for a job that does not exist answers 404 then."""
        self.lease = lease
        try:
            self._call("GET", "/v1/commands/none", retry=False)
        except TiaError as error:
            return "404" in str(error)
        return True

    def _take_lease(self):
        if self.keep_lease:
            stored = self._stored_lease()
            if stored and self._valid(stored):
                return stored
        self.lease = None
        try:
            lease = self._call("POST", "/v1/lease", retry=False)["lease"]
        except TiaError:
            stored = self.keep_lease and self._stored_lease()  # another process of ours may just have taken it
            if stored and self._valid(stored):
                return stored
            raise
        if self.keep_lease:
            import os as _os
            file = self._lease_file()
            file.parent.mkdir(parents=True, exist_ok=True)
            descriptor = _os.open(file, _os.O_WRONLY | _os.O_CREAT | _os.O_TRUNC, 0o600)
            with _os.fdopen(descriptor, "w") as out:
                out.write(json.dumps({"lease": lease}))
            self._forget_old(file)
        return lease

    def _headers(self):
        # Cloudflare's browser integrity check refuses Python's default "Python-urllib" (error 1010)
        headers = {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json",
                   "User-Agent": "plc-coding-bridge-client/1",
                   "X-Client": identity.header()}  # so that the bridge can tell others who holds the lease
        if self.lease:
            headers["X-Lease"] = self.lease
        if self.access[0]:
            headers["CF-Access-Client-Id"] = self.access[0]
            headers["CF-Access-Client-Secret"] = self.access[1] or ""
        return headers

    def _call(self, method, path, body=None, retry=True):
        try:
            return self._exchange(method, path, body)
        except TiaError as error:
            # a shared lease ends after the bridge's idle time, or another of our processes renewed it
            if retry and self.keep_lease and "take the lease first" in str(error):
                self.lease = self._take_lease()
                return self._exchange(method, path, body)
            # somebody logged in again while this process ran on: that ended the login it has (also when it gives its turn back)
            if not self._given and "HTTP 401" in str(error):
                stored = credentials.load(self.url)["bridge_token"]
                if stored and stored != self.token:
                    self.token = stored
                    return self._exchange(method, path, body)
            raise

    def _exchange(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        if self._kept:
            try:
                status, said = self._kept.ask(method, path, data, {**self._headers(), "Accept-Encoding": "gzip"}, LONG_ENOUGH,
                                              again=method == "GET" or path == "/v1/plc/read")
            except (OSError, http.client.HTTPException) as error:
                raise TiaError(f"bridge not reachable at {self.url}: {error or type(error).__name__}") from None
            return self._answer(status, said)
        request = urllib.request.Request(credentials.direct(self.url) + path, data=data, method=method, headers=self._headers())
        try:
            with credentials.opened(request, LONG_ENOUGH) as response:
                return json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as error:
            try:
                said = json.loads(error.read()).get("error", "")
            except (ValueError, AttributeError):
                said = ""
            raise TiaError(f"bridge: HTTP {error.code} {said}".strip(), 2 if error.code in (400, 403, 409) else 1) from None
        except (urllib.error.URLError, OSError) as error:
            raise TiaError(f"bridge not reachable at {self.url}: {error}{credentials.not_running_hint(self.url)}") from None

    @staticmethod
    def _answer(status, body):
        try:
            said = json.loads(body or b"{}")
        except ValueError:
            said = None
        if 200 <= status < 300 and said is not None:
            return said
        why = said.get("error", "") if isinstance(said, dict) else ""
        if said is None and status < 400:  # a login page of Cloudflare Access, or an address that is no bridge
            why = "this is not the bridge's answer: is the address right (https), and does Cloudflare Access let this machine in?"
        raise TiaError(f"bridge: HTTP {status} {why}".strip(), 2 if status in (400, 403, 409) else 1)

    def _request(self, words):
        next_step(words)
        return self._finished({"words": [str(w) for w in words]}, " ".join(map(str, words[:2])))

    def _requests(self, commands):
        """Several commands in as few requests as fit: each request is a round trip to the PC."""
        found, waiting = [], [[str(w) for w in words] for words in commands]
        while waiting:
            next_step()
            size, count = 0, 0
            while count < min(len(waiting), 50) and (count == 0 or size + sum(map(len, waiting[count])) < 8_000_000):
                size += sum(map(len, waiting[count]))
                count += 1
            now, waiting = waiting[:count], waiting[count:]
            if count == 1:
                found.append(self._request(now[0]))
                continue
            try:
                reply = self._finished({"commands": now}, f"{count} commands")
            except TiaError as error:
                if "words: a list of strings" not in str(error):
                    raise
                found += [self._request(words) for words in now]  # a bridge from before this: one by one
                continue
            if reply.get("data") is None:
                raise TiaError(reply.get("err") or "failed", reply.get("code") or 1)
            found += reply["data"]
        return found

    def _finished(self, body, what):
        first = self._call("POST", "/v1/commands", {**body, "wait": self.poll})
        if first.get("state") == "done":
            return first["reply"]
        job = first["id"]
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            found = self._call("GET", f"/v1/commands/{job}?wait={self.poll}")
            if found.get("state") == "done":
                return found["reply"]
        raise TiaError(f"no answer from TIA within {self.timeout} s ({what})")

    # ---- PLC access (bridge/plc.py): tags, scripts, download ----
    def _job(self, path, body=None, method="POST"):
        next_step(["download"] if path == "/v1/plc/download" else ())
        # "wait": a quick answer comes with the first request; an older bridge gives only the job's number
        first = self._call(method, path, body if body is None else {**body, "wait": self.poll})
        job, found = first["id"], first
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            if found.get("state") != "done":
                found = self._call("GET", f"/v1/commands/{job}?wait={self.poll}")
            if found.get("state") == "done":
                reply = found["reply"]
                if reply.get("code"):
                    raise TiaError(reply.get("err") or "failed", reply["code"], reply.get("out", ""), reply.get("data"))
                self.notes = reply.get("err") or ""
                return reply.get("data")
        raise TiaError(f"no answer within {self.timeout} s ({path})")

    def plc_instances(self):
        """The PLCSIM Advanced instances on the PC: [{name, state, addresses}]."""
        return self._job("/v1/plc/instances", method="GET")

    def plc_adapters(self):
        """The PC's network adapters that are up."""
        return self._job("/v1/plc/adapters", method="GET")

    def plc_scan(self, adapter=None):
        """PROFINET devices by DCP (needs Npcap on the PC): on one adapter (an id from plc_adapters)
        {"interface", "devices"}, or on all [{"interface", "devices" | "error"}]."""
        if adapter:
            return self._job("/v1/plc/scan", {"adapter": adapter})
        return self._job("/v1/plc/scan", method="GET")

    def reach(self, address, device=None):
        """Which of the PC's interfaces reach the PLC at the address (tia reach: online, then offline)."""
        return self.run("reach", "--address", address, *(["--device", device] if device else []))

    def connect_plc(self, protocol, address, **options):
        """A tag connection: protocol "opcua" (symbols) or "s7" (absolute addresses)."""
        # a shared lease may end while this one goes on watching: its connection does not end with it
        shared = {"shared": True} if self.keep_lease else {}
        found = self._job("/v1/plc/connect", {"protocol": protocol, "address": address, **shared, **options})
        return PlcConnection(self, found)

    def download(self, device, interface, **options):
        """Download through the bridge (started with --downloads): PLCSIM goes ahead, a real PLC waits
        for a person to confirm at the PC. options: mode, changes, hardware, allow_stop, start, target,
        trust_plc, answers."""
        return self._job("/v1/plc/download", {"device": device, "interface": interface, **options})

    def net_scan(self, subnet, ports=None, rate=20):
        """The devices on a subnet of the PC's networks; on a real network a person confirms first."""
        return self._job("/v1/plc/netscan", {"subnet": subnet, "rate": rate, **({"ports": ports} if ports else {})})

    def net_capture(self, adapter, seconds=30, snap=128):
        """Listen on a PC adapter (name or id) and analyze: {findings, summary, tcp, s7, modbus, profinet, file}."""
        return self._job("/v1/plc/netcapture", {"adapter": adapter, "seconds": seconds, "snap": snap})

    def diagnose_tcp(self, plc, server="", port=0, status=None, connected=None, attempts=None):
        """Why the PLC's TCP client cannot reach a server on the bridge's PC: {findings, status, facts}."""
        more = {k: v for k, v in (("status", status), ("connected", connected), ("attempts", attempts)) if v is not None}
        return self._job("/v1/plc/diagnose", {"plc": plc, "server": server, "port": port, **more})

    def close(self, turn=False):
        try:
            self._close(turn)
        finally:
            if self._kept:
                self._kept.close()

    def _close(self, turn):
        if self.lease is None:
            return
        if self._count:
            try:
                self.run("file", "delete", str(self.job))  # what this session sent there
            except TiaError:
                pass
        if turn or not self.keep_lease:
            try:
                self._call("DELETE", "/v1/lease", retry=False)
            except TiaError:
                pass
        else:
            self._give_back()
        self.lease = None

    def _give_back(self):
        """Ends a shared lease that was not used for TIA Portal; the bridge knows, whichever process did."""
        lease = self.lease
        try:
            if lease and self._call("POST", "/v1/lease/return", retry=False).get("ended") and self.lease == lease:
                self.lease = None
        except TiaError:
            pass  # an older bridge: it ends when unused

    def backup(self, project):
        """A fallback before a write, decided on the PC: {backup, made, removed?, kept?, note?}."""
        return self._job("/v1/backup", {"project": project})

    def checksum(self, project, device=None):
        """checksum.of_project of a project on the PC, computed there."""
        from tia import OldTool
        try:
            return self._job("/v1/checksum", {"project": project, **({"device": device} if device else {})})
        except TiaError as error:
            if "HTTP 404" in str(error):
                raise OldTool("the bridge on the TIA PC is older than these tools and has no checksums: update it "
                              "(scripts/update.ps1) and restart it", 2) from None
            raise

    def plc_state(self, address, rack=0, slot=1):
        """{state: RUN | STOP | ?, kind, instance?, error?}: read only, needs no lease."""
        from urllib.parse import quote
        return self._call("GET", f"/v1/plc/state?address={quote(address)}&rack={rack}&slot={slot}", retry=False)

    def approvals(self, wait=0):
        """{mode, pending: [{id, request, needs_code}], decided: [{id, allowed, by}]} of requests waiting for a person (404 when off)."""
        return self._call("GET", f"/v1/approvals?wait={wait}", retry=False)

    def jobs(self):
        """What the bridge does, did in the last hour and will do: {jobs: [{n, what, who, mine, state, can, ...}]}."""
        return self._call("GET", "/v1/jobs", retry=False)

    def cancel_job(self, number):
        """{"cancelled": whether it will not run, or ends early, "why"}."""
        return self._call("POST", f"/v1/jobs/{int(number)}/cancel", {}, retry=False)

    def answer(self, key, allow, scope="once", code=None):
        """Answers a waiting request. Allowing needs the authenticator code when the bridge says needs_code."""
        return self._call("POST", f"/v1/approvals/{key}", {"allow": bool(allow), "scope": scope,
                                                           **({"code": code} if code else {})}, retry=False)

    def free_writes(self, protocol, on):
        """This user's writes over "opcua" or "s7" without a confirmation for each: switching it on waits for one."""
        return self._job(f"/v1/plc/{protocol}-auto", {"on": bool(on)})

    def plcsim(self, action, name=None):
        """PLCSIM Advanced instances on the PC after list | start | stop | restart."""
        return self._job("/v1/plc/plcsim", {"action": action, **({"name": name} if name else {})})

    def projects(self):
        """The TIA projects under the bridge's roots, newest first."""
        return self._call("GET", "/v1/projects")["projects"]

    def _unlock(self):
        pass


LONG_ENOUGH = 60  # one HTTP exchange; the server answers a wait after at most 25 s


class PlcConnection:
    """Tags of one PLC through the bridge. kind is "plcsim" or "real" (writes to a real PLC wait for a
    person to confirm at the PC)."""

    def __init__(self, tia, found):
        self.tia, self.id = tia, found["id"]
        self.kind, self.protocol, self.address = found["kind"], found["protocol"], found["address"]

    def read(self, *tags):
        return self.tia._job("/v1/plc/read", {"id": self.id, "tags": list(tags)})

    def read_each(self, *tags):
        """(values, errors), in one request. NotImplementedError from a bridge before 0.50, which has only read()."""
        found = self.tia._job("/v1/plc/read", {"id": self.id, "tags": list(tags), "each": True})
        if set(found) != {"values", "errors"}:
            raise NotImplementedError("this bridge reads all names or none")
        return found["values"], found["errors"]

    def write(self, values=None, **more):
        return self.tia._job("/v1/plc/write", {"id": self.id, "values": {**(values or {}), **more}})

    def run(self, script):
        """A test script (set / expect / wait), run on the PC: {"passed", "results"}."""
        return self.tia._job("/v1/plc/run", {"id": self.id, "script": script})

    def close(self):
        try:
            self.tia._job("/v1/plc/disconnect", {"id": self.id})
        except TiaError:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *exception):
        self.close()
