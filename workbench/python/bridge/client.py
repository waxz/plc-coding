"""A TIA Portal session through the HTTP bridge: the same API as tia.Tia, from any machine.

    from bridge.client import HttpTia
    with HttpTia("https://tia-pc.example.com", token=...) as tia:
        tia.run("project", "use", r"C:\\Projects\\Line1\\Line1.ap21")
        tia.plc().blocks.export("line1/blocks")       # written there, fetched here

The token comes from ``token=``, PLC_BRIDGE_TOKEN, or the credentials file that ``python -m bridge login``
fills (bridge/credentials.py). Behind Cloudflare Access, a service token is sent from
CF_ACCESS_CLIENT_ID and CF_ACCESS_CLIENT_SECRET, or from the same file. Files go in and out as in tia.remote.RemoteTia.
"""
import json
import os
import time
import urllib.error
import urllib.request
import uuid
from pathlib import PurePosixPath

from tia import TiaError

from . import credentials
from tia.remote import RemoteTia


class HttpTia(RemoteTia):
    def __init__(self, url, *, token=None, timeout=1800, poll=20):
        # no process here: the bridge on the other machine runs tia.exe
        self.url = url.rstrip("/")
        try:
            stored = credentials.load(self.url)  # the environment, then ~/.config/plc-coding/credentials.json
        except credentials.CredentialsError as error:
            raise TiaError(str(error), 2) from None
        self.token = token or stored["bridge_token"]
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
        self.lease = self._call("POST", "/v1/lease")["lease"]

    def _headers(self):
        # Cloudflare's browser integrity check refuses Python's default "Python-urllib" (error 1010)
        headers = {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json",
                   "User-Agent": "plc-coding-bridge-client/1"}
        if self.lease:
            headers["X-Lease"] = self.lease
        if self.access[0]:
            headers["CF-Access-Client-Id"] = self.access[0]
            headers["CF-Access-Client-Secret"] = self.access[1] or ""
        return headers

    def _call(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.url + path, data=data, method=method, headers=self._headers())
        try:
            with urllib.request.urlopen(request, timeout=LONG_ENOUGH) as response:
                return json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as error:
            try:
                said = json.loads(error.read()).get("error", "")
            except (ValueError, AttributeError):
                said = ""
            raise TiaError(f"bridge: HTTP {error.code} {said}".strip(), 2 if error.code in (400, 403, 409) else 1) from None
        except (urllib.error.URLError, OSError) as error:
            raise TiaError(f"bridge not reachable at {self.url}: {error}") from None

    def _request(self, words):
        job = self._call("POST", "/v1/commands", {"words": [str(w) for w in words]})["id"]
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            found = self._call("GET", f"/v1/commands/{job}?wait={self.poll}")
            if found.get("state") == "done":
                return found["reply"]
        raise TiaError(f"no answer from TIA within {self.timeout} s ({' '.join(map(str, words[:2]))})")

    # ---- PLC access (bridge/plc.py): tags, scripts, download ----
    def _job(self, path, body=None, method="POST"):
        job = self._call(method, path, body)["id"]
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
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
        found = self._job("/v1/plc/connect", {"protocol": protocol, "address": address, **options})
        return PlcConnection(self, found)

    def download(self, device, interface, **options):
        """Download through the bridge (started with --downloads): PLCSIM goes ahead, a real PLC waits
        for a person to confirm at the PC. options: mode, changes, hardware, allow_stop, start, target,
        trust_plc, answers."""
        return self._job("/v1/plc/download", {"device": device, "interface": interface, **options})

    def close(self):
        if self.lease is None:
            return
        try:
            self.run("file", "delete", str(self.job))
        except TiaError:
            pass
        try:
            self._call("DELETE", "/v1/lease")
        except TiaError:
            pass
        self.lease = None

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
