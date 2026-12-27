"""The HTTP bridge, end to end on this machine: client -> server -> stand-in for tia.exe serve --remote.

    python -m unittest test_bridge
"""
import json
import secrets
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from bridge.client import HttpTia
from bridge.server import Bridge, make_server, tia_starter
from tia import TiaError

FAKE = str(Path(__file__).with_name("fake_serve.py"))


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.here = Path(tempfile.mkdtemp())
        self.there = self.here / "windows"
        self.token = secrets.token_urlsafe(32)
        self.bridge = Bridge(tia_starter(None, str(self.there), command=[sys.executable, FAKE]), self.token, idle=600)
        self.server = make_server(self.bridge, port=0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.bridge.close()
        shutil.rmtree(self.here)

    def raw(self, method, path, token=None, body=None, lease=None):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        if lease:
            headers["X-Lease"] = lease
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.url + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())

    def test_without_the_token_nothing_is_answered(self):
        self.assertEqual(401, self.raw("GET", "/v1/health")[0])
        self.assertEqual(401, self.raw("GET", "/v1/health", token="wrong")[0])
        self.assertEqual(200, self.raw("GET", "/v1/health", token=self.token)[0])

    def test_commands_need_the_lease(self):
        status, _ = self.raw("POST", "/v1/commands", token=self.token, body={"words": ["info"]})
        self.assertEqual(409, status)

    def test_a_session_runs_commands_and_moves_files(self):
        with HttpTia(self.url, token=self.token, poll=1) as tia:
            self.assertEqual({"api": "V21", "fake": True}, tia.info())
            tia.run("project", "use", r"C:\Projects\Line1\Line1.ap21")
            written = tia.plc().blocks.export(self.here / "out")
            self.assertEqual(3, len(written))
            self.assertTrue(all(Path(p).is_file() for p in written))
            source = self.here / "Motor.scl"
            source.write_text("FUNCTION_BLOCK \"Motor\"\nEND_FUNCTION_BLOCK\n")
            tia.plc().import_sources(source)

    def test_a_second_client_waits_for_the_first(self):
        first = HttpTia(self.url, token=self.token)
        try:
            with self.assertRaises(TiaError) as raised:
                HttpTia(self.url, token=self.token)
            self.assertIn("409", str(raised.exception))
        finally:
            first.close()
        HttpTia(self.url, token=self.token).close()  # free again

    def test_download_is_refused_by_the_bridge(self):
        with HttpTia(self.url, token=self.token) as tia:
            with self.assertRaises(TiaError) as raised:
                tia.run("download", "--mode", "PN/IE", "--interface", "PLCSIM", "--yes")
            self.assertIn("403", str(raised.exception))

    def test_the_file_channel_reaches_session_folders_only(self):
        with HttpTia(self.url, token=self.token) as tia:
            for path in ("bridge.token", "backups/x.zap21", r"C:\tia-remote\bridge.json", "plc-coding",
                         "plc-coding/../bridge.json", r"plc-coding\..\x", "/etc/passwd"):
                for action in ("get", "put", "delete", "list"):
                    with self.subTest(action=action, path=path):
                        words = ["file", action, path] + (["eA=="] if action == "put" else [])
                        with self.assertRaises(TiaError) as raised:
                            tia.run(*words)
                        self.assertIn("403", str(raised.exception))
            tia.run("file", "put", "plc-coding/mine/a.txt", "eA==")  # its own: allowed
            self.assertEqual({"path": str(self.there / "plc-coding" / "mine" / "a.txt"), "base64": "eA=="},
                             tia.run("file", "get", "plc-coding/mine/a.txt"))

    def test_an_idle_lease_ends_and_closes_the_project(self):
        self.bridge.idle = 0
        first = HttpTia(self.url, token=self.token)
        second = HttpTia(self.url, token=self.token)  # the first's lease had ended
        second.close()
        log = (self.there / "requests.log").read_text()
        self.assertIn('["project", "close"]', log)

    def test_a_long_command_is_waited_for(self):
        with HttpTia(self.url, token=self.token, poll=0) as tia:  # many short waits instead of one long one
            self.assertEqual("Success", tia.plc().compile()["state"])


if __name__ == "__main__":
    unittest.main()
