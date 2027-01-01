"""The HTTP bridge, end to end on this machine: client -> server -> stand-in for tia.exe serve --remote.

    python -m unittest test_bridge
"""
import json
import secrets
import shutil
import socket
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

    def test_a_request_on_this_machine_does_not_wait_for_a_clock_tick(self):
        from unittest import mock

        from bridge import credentials
        made, connect = [], socket.create_connection

        def watched(address, *more, **options):
            made.append((more, options))
            return connect(address, *more, **options)
        request = urllib.request.Request(self.url + "/v1/health", headers={"Authorization": f"Bearer {self.token}"})
        with mock.patch("socket.create_connection", watched), credentials.opened(request, 7) as response:
            self.assertEqual(200, response.status)
        self.assertEqual([((), {})], made)  # connected without a timeout; only the answer has one
        with socket.create_server(("127.0.0.1", 0)) as silent:
            request = urllib.request.Request(f"http://127.0.0.1:{silent.getsockname()[1]}/")
            with self.assertRaises(TimeoutError):
                credentials.opened(request, 0.2)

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
        first.run("project", "info")
        second = HttpTia(self.url, token=self.token)  # the first's lease had ended
        second.close()
        log = (self.there / "requests.log").read_text()
        self.assertIn('["project", "close"]', log)

    def test_a_long_command_is_waited_for(self):
        with HttpTia(self.url, token=self.token, poll=0) as tia:  # many short waits instead of one long one
            self.assertEqual("Success", tia.plc().compile()["state"])


if __name__ == "__main__":
    unittest.main()


class CredentialsTests(unittest.TestCase):
    """The client's secrets file, isolated in a temporary folder."""

    def setUp(self):
        import os
        self.here = Path(tempfile.mkdtemp())
        self.saved = {k: os.environ.pop(k, None) for k in
                      ("PLC_CODING_CREDENTIALS", "PLC_BRIDGE_TOKEN", "CF_ACCESS_CLIENT_ID", "CF_ACCESS_CLIENT_SECRET")}
        os.environ["PLC_CODING_CREDENTIALS"] = str(self.here / "cfg" / "credentials.json")

    def tearDown(self):
        import os
        for k, v in self.saved.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v
        shutil.rmtree(self.here)

    def test_saved_for_one_bridge_and_readable_by_the_owner_only(self):
        import os
        import stat
        from bridge import credentials
        file = credentials.save("https://Tia-PC.example.com/some/path", {"bridge_token": "t", "cf_access_client_id": "i.access"})
        self.assertEqual(0o600, stat.S_IMODE(file.stat().st_mode)) if os.name != "nt" else None
        self.assertEqual({"bridge_token": "t", "cf_access_client_id": "i.access", "cf_access_client_secret": None},
                         credentials.load("https://tia-pc.example.com"))
        self.assertEqual(None, credentials.load("https://other.example.com")["bridge_token"])
        credentials.save("https://tia-pc.example.com", {"bridge_token": "", "cf_access_client_secret": "s"})  # empty keeps
        self.assertEqual(("t", "s"), tuple(credentials.load("https://tia-pc.example.com")[k]
                                           for k in ("bridge_token", "cf_access_client_secret")))

    def test_the_environment_wins(self):
        import os
        from bridge import credentials
        credentials.save("https://tia-pc.example.com", {"bridge_token": "from-file"})
        os.environ["PLC_BRIDGE_TOKEN"] = "from-environment"
        self.assertEqual("from-environment", credentials.load("https://tia-pc.example.com")["bridge_token"])

    @unittest.skipIf(sys.platform.startswith("win"), "POSIX file modes")
    def test_a_file_others_can_read_is_refused(self):
        import os
        from bridge import credentials
        file = credentials.save("https://tia-pc.example.com", {"bridge_token": "t"})
        os.chmod(file, 0o644)
        with self.assertRaises(credentials.CredentialsError) as raised:
            credentials.load("https://tia-pc.example.com")
        self.assertIn("chmod 600", str(raised.exception))

    def test_the_client_and_check_use_the_file(self):
        from bridge import credentials
        from bridge.__main__ import check
        token = secrets.token_urlsafe(32)
        bridge = Bridge(tia_starter(None, str(self.here / "windows"), command=[sys.executable, FAKE]), token)
        server = make_server(bridge, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            self.assertEqual(2, check(url))  # nothing stored yet
            credentials.save(url, {"bridge_token": "wrong"})
            self.assertEqual(1, check(url))
            credentials.save(url, {"bridge_token": token})
            self.assertEqual(0, check(url))
            with HttpTia(url) as tia:  # no token argument, no environment: the file
                self.assertEqual({"api": "V21", "fake": True}, tia.info())
        finally:
            server.shutdown()
            server.server_close()
            bridge.close()
