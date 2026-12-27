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
