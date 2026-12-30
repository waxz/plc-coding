"""Logging in to the bridge with a user name and password, and who holds the turn: client -> server, no TIA Portal.

    python -m unittest test_login
"""
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from bridge import __main__ as command
from bridge import credentials, identity
from bridge.client import HttpTia
from bridge.server import Bridge, make_server, tia_starter
from bridge.users import DAYS, LoginRefused, Users
from tia import TiaError

HERE = Path(__file__).resolve().parent
FAKE = str(HERE / "fake_serve.py")
GOOD = "a long pässword"


class UsersTests(unittest.TestCase):
    def setUp(self):
        self.here = Path(tempfile.mkdtemp())
        self.now = 1000.0
        self.users = self.again()

    def again(self):
        return Users(self.here / "bridge.users.json", clock=lambda: self.now)

    def tearDown(self):
        shutil.rmtree(self.here)

    def refused(self, name, password):
        with self.assertRaises(LoginRefused) as raised:
            self.users.login(name, password)
        return raised.exception

    def test_a_login_and_what_is_kept_of_it(self):
        self.assertEqual(404, self.refused("anna", GOOD).status)  # no users yet
        self.users.set_password("Anna", GOOD)
        token = self.users.login(" anna ", GOOD)
        self.assertEqual("anna", self.users.user_of(token))
        self.assertIsNone(self.users.user_of("something else"))
        kept = "".join(f.read_text(encoding="utf-8") for f in self.here.iterdir())
        self.assertNotIn(token, kept)
        self.assertNotIn("long", kept)
        if os.name != "nt":
            self.assertEqual({0o600}, {f.stat().st_mode & 0o777 for f in self.here.iterdir()})
        self.assertEqual("anna", self.again().user_of(token))  # the bridge was restarted

    def test_what_ends_a_login(self):
        self.users.set_password("anna", GOOD)
        for end in (lambda t: self.users.logout(t), lambda t: self.again().set_password("anna", GOOD),  # another process
                    lambda t: setattr(self, "now", self.now + DAYS * 86400 + 1), lambda t: self.again().remove("anna")):
            token = self.users.login("anna", GOOD)
            self.assertEqual("anna", self.users.user_of(token))
            end(token)
            self.assertIsNone(self.users.user_of(token))

    def test_a_guesser_is_slowed_down(self):
        self.users.set_password("anna", GOOD)
        for _ in range(5):
            self.assertEqual(401, self.refused("anna", "wrong").status)
        self.assertEqual(429, self.refused("anna", GOOD).status)  # not even the right one, for now
        self.assertEqual(str(LoginRefused("wrong user name or password")), str(self.refused("nobody", "wrong")))
        self.now += 31
        self.assertTrue(self.users.login("anna", GOOD))

    def test_bad_names_and_short_passwords(self):
        for name, password in (("", GOOD), ("a b", GOOD), ("../x", GOOD), ("anna", "short")):
            with self.assertRaises(ValueError):
                self.users.set_password(name, password)
        self.assertEqual([], self.users.names())


class IdentityTests(unittest.TestCase):
    def test_what_a_program_says_is_only_text(self):
        self.assertEqual({}, identity.read(None))
        self.assertEqual({}, identity.read("not json"))
        self.assertEqual({}, identity.read("[1]"))
        said = identity.read(json.dumps({"program": "x\r\ny" + "z" * 500, "user": "admin", "pid": 7}))
        self.assertEqual({"program", "pid"}, set(said))  # "user" comes from the login only
        self.assertTrue(said["program"].startswith("xyz") and len(said["program"]) == 80)

    def test_the_editor_names_its_programs(self):
        os.environ["PLC_CLIENT"] = json.dumps({"id": "abc123", "program": "PLC Proof 1.2", "folder": "line-ü"})
        try:
            self.assertEqual("PLC Proof 1.2 #abc123", identity.describe({**identity.read(identity.header()), "host": "", "folder": ""}))
            self.assertEqual("line-ü", identity.read(identity.header())["folder"])
        finally:
            del os.environ["PLC_CLIENT"]
        self.assertTrue(identity.mine()["program"].startswith("python "))


class LoginTests(unittest.TestCase):
    def setUp(self):
        self.here = Path(tempfile.mkdtemp())
        self.token = secrets.token_urlsafe(32)
        self.users = Users(self.here / "users" / "bridge.users.json")
        self.users.set_password("anna", GOOD)
        self.users.set_password("ben", GOOD)
        self.bridge = Bridge(tia_starter(None, str(self.here / "windows"), command=[sys.executable, FAKE]), self.token, users=self.users)
        self.server = make_server(self.bridge, port=0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        names = ("PLC_CODING_CREDENTIALS", "PLC_BRIDGE_TOKEN", "PLC_BRIDGE_URL", "PLC_CLIENT", "CF_ACCESS_CLIENT_ID", "CF_ACCESS_CLIENT_SECRET")
        self.saved = {k: os.environ.pop(k, None) for k in names}
        os.environ["PLC_CODING_CREDENTIALS"] = str(self.here / "cfg" / "credentials.json")

    def tearDown(self):
        for k, v in self.saved.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v
        self.server.shutdown()
        self.server.server_close()
        self.bridge.close()
        shutil.rmtree(self.here)

    def test_a_login_works_like_the_token(self):
        self.assertEqual("missing", command.status(self.url)["token"])
        with self.assertRaises(ValueError):
            command.sign_in(self.url, "anna", "wrong")
        self.assertEqual("anna", command.sign_in(self.url, "Anna", GOOD))
        self.assertNotIn("long", credentials.path().read_text())
        found = command.status(self.url)
        self.assertEqual(("ok", True, "anna", None), (found["token"], found["connected"], found["user"], found["holder"]))
        with HttpTia(self.url) as tia:
            self.assertEqual({"api": "V21", "fake": True}, tia.info())
            self.assertEqual("anna", command.status(self.url)["holder"]["user"])
        credentials.save(self.url, {"cf_access_client_id": "i.access"})
        stored = credentials.load(self.url)["bridge_token"]
        self.assertTrue(command.sign_out(self.url))
        self.assertIsNone(self.users.user_of(stored))
        self.assertEqual((None, "i.access"), (credentials.load(self.url)["bridge_token"], credentials.load(self.url)["cf_access_client_id"]))
        self.assertFalse(command.sign_out(self.url))

    def test_the_token_replaces_a_login(self):
        command.sign_in(self.url, "anna", GOOD)
        credentials.save(self.url, {"bridge_token": self.token})
        self.assertEqual("", credentials.user(self.url))
        self.assertEqual("", command.status(self.url)["user"])

    def test_a_running_program_takes_the_new_login(self):
        command.sign_in(self.url, "anna", GOOD)
        old = HttpTia(self.url, lease=False)
        self.users.set_password("anna", GOOD + "2")
        with self.assertRaises(TiaError):
            old.projects()
        command.sign_in(self.url, "anna", GOOD + "2")
        self.assertEqual([], old.projects())

    def test_what_the_form_says(self):
        """The editor's form: a user or the token, and the Access keys, which are kept only when the bridge answers."""
        self.assertEqual({"user": "anna"}, command.connect(self.url, "anna", GOOD, "id.access", "s1"))
        first = credentials.load(self.url)
        self.assertEqual(("id.access", "s1"), (first["cf_access_client_id"], first["cf_access_client_secret"]))
        self.assertTrue(command.status(self.url)["access"])
        self.assertEqual({"user": "anna"}, command.connect(self.url, access_secret="s2"))  # only a key: the login stays
        self.assertEqual({"user": "anna"}, command.connect(self.url, "Anna "))  # the form names the login of now
        second = credentials.load(self.url)
        self.assertEqual((first["bridge_token"], "s2"), (second["bridge_token"], second["cf_access_client_secret"]))
        for given, said in ((("anna", "wrong", "x", "y"), "wrong user name or password"), (("", "wrong", "x", "y"), "refuses this token"),
                            (("", "a\nX-Lease: b"), "copy it again"), (("", "", "x\n\ty"), "copy it again")):
            with self.assertRaisesRegex(ValueError, said):
                command.connect(self.url, *given)
            self.assertEqual(second, credentials.load(self.url))
        self.assertEqual({"user": ""}, command.connect(self.url, secret=self.token))
        self.assertIsNone(self.bridge.users.user_of(first["bridge_token"]))  # the token took its place
        with self.assertRaisesRegex(ValueError, "type the password of anna"):
            command.connect(self.url, "anna")  # not logged in as anna any more
        command.connect(self.url, "anna", GOOD)
        self.assertEqual({"user": ""}, command.connect(self.url, "anna", self.token + " "))  # a name beside the token: the token counts
        with self.assertRaisesRegex(ValueError, "wrong user name or password"):
            command.connect(self.url, "anna", "x" * 43)
        self.assertEqual({"user": "anna"}, command.connect(self.url, "anna", GOOD))
        self.bridge.users.logout(credentials.load(self.url)["bridge_token"])
        with self.assertRaisesRegex(ValueError, "login of anna has ended: type the password"):
            command.connect(self.url, "anna")
        credentials.forget(self.url)
        with self.assertRaisesRegex(ValueError, "type a user"):
            command.connect(self.url)

    def test_what_is_no_bridge(self):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        answers = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                status, body = answers[-1]
                self.send_response(status)
                self.send_header("Location", "/login")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass
        server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        for answer, said in (((302, b"<html>"), "Cloudflare Access refuses"), ((403, b"<html>"), "Cloudflare Access refuses"), ((200, b"<html>"), "does not answer as a bridge")):
            answers.append(answer)
            with self.assertRaisesRegex(ValueError, said):
                command.connect(f"http://127.0.0.1:{server.server_address[1]}", "anna", GOOD, "id", "s")

    def test_who_is_in_the_way(self):
        os.environ["PLC_CLIENT"] = json.dumps({"id": "abc123", "program": "PLC Proof 1.2", "folder": "bridge-test"})
        command.sign_in(self.url, "anna", GOOD)
        first = HttpTia(self.url)
        del os.environ["PLC_CLIENT"]
        command.sign_in(self.url, "ben", GOOD)
        with self.assertRaises(TiaError) as raised:
            HttpTia(self.url)
        for part in ("another client holds the lease", "PLC Proof 1.2 #abc123", "(bridge-test), user anna", "free after"):
            self.assertIn(part, str(raised.exception))
        looking = HttpTia(self.url, lease=False)  # what only looks goes on, and does not become the holder
        self.assertEqual([], looking.projects())
        with self.assertRaises(TiaError) as raised:
            looking.info()
        self.assertIn("take the lease first", str(raised.exception))
        self.assertEqual("anna", self.bridge.holder()["user"])
        first.close()
        self.assertIsNone(self.bridge.holder())
        HttpTia(self.url).close()

    def test_odd_logins_are_refused(self):
        import http.client
        for length, body in (("-1", b"{}"), ("5000", b""), ("x", b""), ("2", b"[]")):
            asked = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=5)
            asked.putrequest("POST", "/v1/login")
            asked.putheader("Content-Length", length)
            asked.endheaders(body)
            self.assertEqual(400, asked.getresponse().status, length)
            asked.close()

    def test_the_editors_commands(self):
        def run(*words, say=""):
            done = subprocess.run([sys.executable, "-I", str(HERE / "vscode_bridge.py"), *words], input=say.encode(),
                                  capture_output=True, env={**os.environ, "PLC_BRIDGE_URL": self.url}, timeout=60)
            return json.loads(done.stdout.splitlines()[-1])
        self.assertEqual({"error": "wrong user name or password"}, run("bridge-login", "--url", self.url, say=json.dumps({"user": "anna", "secret": "no"}) + "\n"))
        self.assertEqual({"result": {"user": "anna"}}, run("bridge-login", "--url", self.url, say=json.dumps({"user": "anna", "secret": GOOD}) + "\n"))
        self.assertEqual("anna", run("bridge-status")["result"]["user"])
        self.assertEqual({"result": {"ended": True}}, run("bridge-logout"))

    def test_the_simulators_are_listed_during_anothers_turn(self):
        from bridge.plc import PlcService
        service = PlcService(confirm="real")
        service.instances = lambda: [{"name": "sim", "state": "Run", "addresses": ["192.168.0.1"]}]
        self.bridge.plc = service
        first = HttpTia(self.url, token=self.token)
        self.assertEqual("sim", HttpTia(self.url, token=self.token, lease=False).plc_instances()[0]["name"])
        with self.assertRaises(TiaError):  # to start or stop one is a job like any other
            HttpTia(self.url, token=self.token, lease=False).plcsim("start", "sim")
        first.close()


if __name__ == "__main__":
    unittest.main()
