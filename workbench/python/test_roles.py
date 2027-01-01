"""What each role may do over the bridge, and the log of who did it: client -> server, no TIA Portal, no PLC.

    python -m unittest test_roles
"""
import base64
import json
import os
import secrets
import shutil
import sys
import tempfile
import time
import queue
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from bridge import __main__ as command
from bridge import roles
from bridge.activity import Activity, describe_command, digest, problems
from bridge.client import HttpTia
from bridge.plc import ApprovalBoard, Denied, PlcService, Targets
from bridge.server import Bridge, make_server, tia_starter
from bridge.users import Users
from plcc.siemens import SiemensAdapter
from tia import TiaError

HERE = Path(__file__).resolve().parent
FAKE = str(HERE / "fake_serve.py")
GOOD = "a long password"
PROJECT = r"C:\Projects\Line1\Line1.ap21"
SIM = [{"name": "sim", "state": "Run", "addresses": ["192.168.0.1"]}]


class RoleTests(unittest.TestCase):
    def test_each_role_includes_the_one_before(self):
        self.assertTrue(roles.allows("commissioner", "viewer") and roles.allows("engineer", "engineer"))
        for role, needed in (("viewer", "engineer"), ("engineer", "commissioner"), ("", "viewer"), ("admin", "viewer")):
            self.assertFalse(roles.allows(role, needed), role)

    def test_what_looks_and_what_changes(self):
        looks = ["info", "devices", "project use C:\\a.ap21", "project close", "project info", "project languages", "project simulation",
                 "blocks list", "blocks list --device PLC_1", "blocks export plc-coding/x/1 --name Motor --device P", "units list",
                 "source export plc-coding/x/a.scl Motor", "device attribute", "device attribute Put --device PLC_1", "technology list",
                 "station inspect PLC_1", "network devices", "network connections", "file get plc-coding/x/a.scl", "file delete plc-coding/x"]
        changes = ["project save", "project new a b", "project archive a b", "project languages de-DE", "project simulation on",
                   "blocks import plc-coding/x/a.xml", "blocks delete Motor", "blocks export backups/x", "blocks export plc-coding/../x",
                   "blocks export", "blocks", "source import plc-coding/x/a.scl", "source export builds/a.scl Motor", "compile", "upload",
                   "device attribute Put True", "device attribute --device PLC_1 Put True", "device attribute Put --device PLC_1 True",
                   "device attribute Put --device --other True", "device setting a b c", "device ip 1.2.3.4", "technology set a b c",
                   "network s7 PLC_1 1.2.3.4 100", "station load x", "station cax-export builds/x.aml", "station io P a=Input=1", "file put plc-coding/x/a AA==",
                   "reach", "something-new", "--device info", "--name=x blocks list", "blocks --name list import x"]
        for text in looks:
            self.assertEqual("viewer", roles.for_command(text.split()), text)
        for text in changes:
            self.assertEqual("engineer", roles.for_command(text.split()), text)


class LogTests(unittest.TestCase):
    def setUp(self):
        self.here = Path(tempfile.mkdtemp())
        self.now = 1_790_000_000.0
        self.log = Activity(self.here / "activity", clock=lambda: self.now)

    def tearDown(self):
        shutil.rmtree(self.here)

    def fill(self, count=6):
        for n in range(count):
            self.log.record("change", {"user": "anna", "role": "engineer"}, what=f"step {n}")

    def test_the_chain_goes_on_across_restarts_and_months(self):
        self.fill(2)
        self.now += 40 * 86400
        self.log = Activity(self.log.folder, clock=lambda: self.now)
        self.assertEqual(3, self.log.record("login", {"user": "ben"}))
        self.now -= 40 * 86400  # the clock was set back
        self.assertEqual(4, self.log.record("logout", {"user": "ben"}))
        self.assertEqual(2, len(self.log.files()))
        self.assertEqual([], problems(self.log.lines(), ""))
        self.assertEqual(2, len(self.log.lines(since=2)))
        self.assertEqual({"n": 4, "hash": digest(self.log.lines()[-1])}, self.log.head())

    def test_every_change_to_the_log_shows(self):
        self.fill()
        file, head = self.log.files()[0], self.log.head()
        whole = file.read_text().splitlines()
        seen = (head["n"], head["hash"])
        self.assertEqual([], problems(whole, "", seen))
        for name, lines in {"changed": [*whole[:2], whole[2].replace("anna", "ben"), *whole[3:]], "removed": whole[:2] + whole[3:],
                            "swapped": [whole[1], whole[0], *whole[2:]], "put in": [*whole[:3], whole[2], *whole[3:]],
                            "first ones gone": whole[2:], "end cut": whole[:-1], "end changed": [*whole[:-1], whole[-1].replace("anna", "ben")],
                            "emptied": []}.items():
            self.assertTrue(problems(lines, "", seen), name)
        file.unlink()
        self.fill()  # written anew, a whole chain of its own
        self.now += 5
        self.log.record("x")
        file.write_text(file.read_text().replace("step 0", "step X"))
        self.assertTrue(problems(self.log.lines(), "", seen))

    def test_a_torn_line_does_not_stop_the_log_and_shows(self):
        self.fill(2)
        with open(self.log.files()[0], "a") as out:
            out.write('{"n": 3, "ti')
        self.assertEqual(3, self.log.record("change", {"user": "anna"}))
        self.assertEqual(["after entry 2: a line that cannot be read"], problems(self.log.lines(), ""))

    def test_windows_line_ends_are_no_change(self):
        self.fill(2)
        file = self.log.files()[0]
        file.write_bytes(file.read_bytes().replace(b"\n", b"\r\n"))
        self.log.record("change", {"user": "anna"})
        self.assertEqual([], problems(self.log.lines(), ""))

    def test_two_writers_at_once(self):
        others = [Activity(self.log.folder) for _ in range(4)]
        threads = [threading.Thread(target=lambda log=log: [log.record("change", {"user": "a"}) for _ in range(15)]) for log in others]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(60, self.log.head()["n"])
        self.assertEqual([], problems(self.log.lines(), ""))

    def test_no_contents_and_no_secrets(self):
        said = describe_command(["file", "put", "plc-coding/a.scl", base64.b64encode(b"x := 1;").decode()])
        self.assertIn("7 bytes, sha256 ", said)
        self.assertNotIn("eCA6", said)
        for words in (["download", "--answer", "PlcPassword=hunter2"], ["device", "setting", "PLC", "WebPassword", "hunter2"]):
            self.assertNotIn("hunter2", describe_command(words))
        self.log.record("change", {"user": "anna"}, what=["y" * 300] * 200)
        self.assertLess(len(self.log.lines()[0]), 5000)


class Link:
    def __init__(self):
        self.writes = []

    def read(self, tags):
        return {t: 1 for t in tags}

    def write(self, values):
        self.writes.append(values)

    def close(self):
        pass


class OverTheBridge(unittest.TestCase):
    def setUp(self):
        self.here = Path(tempfile.mkdtemp())
        self.link = Link()
        self.board = ApprovalBoard(None, "open", log=lambda text: None)
        self.service = PlcService(Targets(lambda: SIM, loopback_isolated=lambda a: True, route=lambda a: "Loopback"), self.board,
                                  opener=lambda p, a, o: self.link, confirm="real")
        self.users = Users(self.here / "users" / "bridge.users.json")
        self.log = Activity(self.here / "users" / "activity")
        for name, role in (("vera", "viewer"), ("anna", "engineer"), ("carl", "commissioner")):
            self.users.set_password(name, GOOD, role)
        self.token = secrets.token_urlsafe(32)
        self.bridge = Bridge(tia_starter(None, str(self.here / "windows"), command=[sys.executable, FAKE], downloads=True), self.token,
                             plc=self.service, downloads=True, roots=[self.here / "windows"], users=self.users, activity=self.log)
        self.server = make_server(self.bridge, port=0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.saved = {k: os.environ.pop(k, None) for k in ("PLC_CODING_CREDENTIALS", "PLC_BRIDGE_TOKEN")}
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

    def as_(self, name, **options):
        return HttpTia(self.url, token=self.users.login(name, GOOD), poll=1, **options)

    def entries(self, event=None):
        found = [json.loads(line) for line in self.log.lines()]
        return [e for e in found if event in (None, e["event"])]

    def refused(self, needed, function, *args, **kwargs):
        with self.assertRaises(TiaError) as raised:
            function(*args, **kwargs)
        self.assertIn(f"needs the role {needed}", str(raised.exception))

    def test_a_viewer_pulls_a_whole_project_and_changes_nothing(self):
        with SiemensAdapter(self.as_("vera"), via="test") as adapter:
            report = adapter.pull(self.here / "line1", PROJECT)
        self.assertEqual(0, report.errors, [str(e) for e in report.entries])
        self.assertTrue((self.here / "line1" / "software" / "PLC_1" / "src" / "Motor.scl").is_file())
        self.assertEqual([], self.entries("change") + self.entries("refused"))
        self.assertTrue(any("export" in str(e["what"]) and e["user"] == "vera" for e in self.entries("read")))
        with self.as_("vera") as tia:
            self.refused("engineer", tia.run, "project", "save")
            self.refused("engineer", tia._requests, [["project", "info"], ["compile"]])  # hidden among others
            self.refused("engineer", tia._job, "/v1/plc/plcsim", {"action": "stop", "name": "sim"})
            self.refused("engineer", tia.backup, PROJECT)
            self.refused("engineer", tia.net_scan, "192.168.0.0/24")
            self.refused("engineer", tia.download, "PLC_1", "PLCSIM")
            with tia.connect_plc("opcua", "192.168.0.1") as plc:
                plc.read("x")
                self.refused("engineer", plc.write, {"x": 2})
        self.assertEqual([], self.link.writes)
        self.assertGreaterEqual(len(self.entries("refused")), 7)

    def test_an_engineer_reaches_simulators_and_no_real_plc(self):
        with self.as_("anna") as tia:
            tia.run("project", "use", PROJECT)
            tia.run("project", "save")
            self.assertTrue(tia.download("PLC_1", "PLCSIM")["downloaded"])
            with tia.connect_plc("opcua", "192.168.0.1") as plc:
                plc.write({"x": 2})
            with tia.connect_plc("opcua", "10.0.0.9") as plc:
                self.refused("commissioner", plc.write, {"x": 3})
                self.refused("commissioner", plc.run, "set x = 3")
            self.service.targets._route = lambda address: "Intel(R) Ethernet Connection"  # the same address is a real PLC now
            self.refused("commissioner", tia.download, "PLC_1", "Intel(R) Ethernet Connection")
        self.assertEqual([{"x": 2}], self.link.writes)
        self.assertEqual({}, self.board.pending)
        begun = self.entries("change")[0]
        self.assertEqual((["project save"], "anna", "engineer"), (begun["what"], begun["user"], begun["role"]))
        self.assertEqual("done", next(e for e in self.entries("result") if e["of"] == begun["n"])["result"])
        self.assertTrue(self.entries("result")[-1]["result"].startswith("refused: denied: anna"))

    def test_who_asked_and_who_confirmed(self):
        done = {}

        def ask():
            with self.as_("carl") as tia, tia.connect_plc("opcua", "10.0.0.9") as plc:
                done["write"] = plc.write({"x": 5})
        thread = threading.Thread(target=ask)
        thread.start()
        try:
            for name in ("vera", "anna"):  # not shown to who may not answer it, and not answered by them
                while not self.board.pending:
                    thread.join(0.02)
                self.assertEqual([], self.as_(name, lease=False).approvals()["pending"])
                self.refused("commissioner", self.as_(name, lease=False).answer, next(iter(self.board.pending)), True)
            carl = self.as_("carl", lease=False)
            request = carl.approvals()["pending"][0]
            self.assertIn("asked by:  carl (commissioner), with python ", request["request"]["command"])
            carl.answer(request["id"], True)
        finally:
            thread.join(10)
        self.assertEqual([{"x": 5}], self.link.writes)
        confirmed = self.entries("confirmed")[0]
        self.assertTrue(confirmed["by"].startswith("the editor: carl (commissioner)"))
        self.assertEqual(("10.0.0.9", {"x": 5}), (confirmed["what"]["address"], confirmed["what"]["values"]))
        self.assertEqual({"address": "10.0.0.9", "target": "not checked", "values": {"x": 5}}, self.entries("write")[0]["what"])

    def window(self, name, window, program="PLC Proof 9.9.9", account=None):
        """Another window of the editor, with its own id."""
        made = self.as_(name, lease=False)
        call = made._call
        header = json.dumps({"id": window, "program": program, "host": "pc", "pid": 1, "account": account})

        def as_window(*args, **kwargs):
            with self.one_header, mock.patch("bridge.client.identity.header", lambda: header):
                return call(*args, **kwargs)
        made._call = as_window
        return made
    one_header = threading.RLock()

    def writing(self, client, address="10.0.0.9", value=5, protocol="opcua"):
        """A write that may wait for a person -> its job."""
        key = client._job("/v1/plc/connect", {"protocol": protocol, "address": address, "shared": True})["id"]
        return client._call("POST", "/v1/plc/write", {"id": key, "values": {"x": value}})["id"]

    def ended(self, job):
        """The code a job ended with: 0 done, 3 not confirmed."""
        deadline = time.monotonic() + 8
        while self.bridge.jobs[job]["state"] != "done":
            self.assertLess(time.monotonic(), deadline, "the job still waits")
            time.sleep(0.01)
        return self.bridge.jobs[job]["reply"]["code"]

    def at_the_pc(self):
        """Stands in for the window on the TIA PC's screen: says yes or no when told to."""
        says = queue.Queue()

        class Window:
            @staticmethod
            def ask(request, timeout, answered):
                if not says.get(timeout=8):
                    raise Denied("denied at the PC")
                return {"allow": True, "scope": "once", "minutes": 0}
        self.board.desktop = Window
        return says.put

    def waits(self):
        deadline = time.monotonic() + 5
        while not self.board.pending and time.monotonic() < deadline:
            time.sleep(0.01)
        return next(iter(self.board.pending.values()))

    def test_only_the_window_that_asked_shows_its_confirmation(self):
        self.users.set_password("cora", GOOD, "commissioner")
        one, person = self.window("carl", "aaaaaa"), self.at_the_pc()
        others = {"another window": self.window("carl", "bbbbbb"), "another user": self.window("cora", "aaaaaa"),
                  "an old program": self.window("carl", "", "PLC Proof 0.45.2"), "the token": HttpTia(self.url, token=self.token, lease=False)}
        job = self.writing(one)
        key = self.waits()["id"]
        for who, client in others.items():
            self.assertEqual([], client.approvals()["pending"], who)
        self.assertEqual([key], [r["id"] for r in one.approvals()["pending"]])
        person(True)
        self.assertEqual(0, self.ended(job))
        self.assertEqual([key], [d["id"] for d in one.approvals()["decided"]])
        self.assertEqual([], others["another window"].approvals()["decided"])
        # a script has no window: all of its user's show it, nobody else's
        job = self.writing(self.window("carl", "cccccc", "python x.py"))
        self.waits()
        self.assertEqual([1, 1, 0], [len(c.approvals()["pending"]) for c in (one, others["another window"], others["another user"])])
        person(False)
        self.assertEqual(3, self.ended(job))

    def switching(self, client, protocol="opcua"):
        """opcua-auto on in a thread of its own, as it waits for the person."""
        def work():
            try:
                client.free_writes(protocol, True)
            except Exception:  # denied: the test looks at what holds afterwards
                pass
        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        return thread

    def test_opcua_writes_without_asking(self):
        carl, person = self.window("carl", "aaaaaa"), self.at_the_pc()
        self.assertFalse(carl._call("GET", "/v1/health")["opcua_auto"])
        for allowed in (False, True):  # switching it on waits for a person
            said = self.switching(carl)
            request = self.waits()["request"]
            self.assertEqual(("opcua-auto", "real PLCs and PLCSIM"), (request["action"], request["target"]))
            self.assertFalse(carl._call("GET", "/v1/health")["opcua_auto"])
            person(allowed)
            said.join(10)
            self.assertEqual(allowed, carl._call("GET", "/v1/health")["opcua_auto"])
        self.assertTrue(carl._call("GET", "/v1/health")["opcua_auto"])
        self.assertEqual(0, self.ended(self.writing(carl)))  # a real PLC, and nobody is asked
        self.assertEqual([{"x": 5}], self.link.writes)
        self.assertEqual({"x": 5}, self.entries("write")[-1]["what"]["values"])  # logged as before
        # S7, and another login, are asked as before
        for client, protocol in ((carl, "s7"), (HttpTia(self.url, token=self.token, lease=False, poll=1), "opcua")):
            job = self.writing(client, value=6, protocol=protocol)
            self.waits()
            person(False)
            self.assertEqual(3, self.ended(job))
        self.refused("engineer", self.window("vera", "dddddd").free_writes, "opcua", True)
        self.assertEqual({"opcua_auto": False, "for_all": False}, carl.free_writes("opcua", False))  # needs nobody
        job = self.writing(carl, value=7)
        self.waits()
        person(False)
        self.assertEqual((3, [{"x": 5}]), (self.ended(job), self.link.writes))

    def test_s7_writes_are_freed_by_themselves(self):
        carl, person = self.window("carl", "aaaaaa"), self.at_the_pc()
        said = self.switching(carl, "s7")
        request = self.waits()["request"]
        self.assertEqual("s7-auto", request["action"])
        self.assertTrue(request["command"].startswith("S7 writes to real PLCs and PLCSIM: stop asking"))
        person(True)
        said.join(10)
        health = carl._call("GET", "/v1/health")
        self.assertEqual((False, True, 8), (health["opcua_auto"], health["s7_auto"], len(health["code"])))
        self.assertEqual(0, self.ended(self.writing(carl, protocol="s7")))  # nobody is asked
        job = self.writing(carl, value=6)  # OPC UA is, as before
        self.waits()
        person(False)
        self.assertEqual(3, self.ended(job))
        self.assertEqual({"s7_auto": False, "for_all": False}, carl.free_writes("s7", False))
        job = self.writing(carl, value=7, protocol="s7")
        self.waits()
        person(False)
        self.assertEqual((3, [{"x": 5}]), (self.ended(job), self.link.writes))

    def test_the_editors_account_is_named_beside_the_login(self):
        one, person = self.window("carl", "aaaaaa", account="Anna B"), self.at_the_pc()
        job = self.writing(one)
        self.assertIn("asked by:  Anna B (bridge login carl, commissioner), with PLC Proof 9.9.9 #aaaaaa on pc", self.waits()["request"]["command"])
        self.assertEqual(1, len(one.approvals()["pending"]))  # it is still routed by the login, which is proven
        person(False)
        self.assertEqual(3, self.ended(job))
        self.writing(self.window("carl", "bbbbbb", account="carl"))
        self.assertIn("asked by:  carl (commissioner), with", self.waits()["request"]["command"])
        person(False)

    def test_an_engineers_switch_covers_simulators_only(self):
        anna, person = self.window("anna", "bbbbbb"), self.at_the_pc()
        self.service.confirm = "all"
        said = self.switching(anna)
        self.assertEqual("PLCSIM simulators", self.waits()["request"]["target"])
        person(True)
        said.join(10)
        self.assertEqual((0, [{"x": 8}]), (self.ended(self.writing(anna, "192.168.0.1", 8)), self.link.writes))
        self.users.set_role("anna", "commissioner")  # it was switched as an engineer
        job = self.writing(anna, "10.0.0.9", 9)
        self.waits()
        person(False)
        self.assertEqual((3, [{"x": 8}]), (self.ended(job), self.link.writes))

    def test_the_bridge_can_be_started_without_opcua_confirmations(self):
        self.service.free_for_all.add("opcua")
        self.assertEqual((0, [{"x": 3}]), (self.ended(self.writing(self.window("carl", "aaaaaa"), value=3)), self.link.writes))
        self.refused("commissioner", self.writing, self.window("anna", "bbbbbb"))  # a role is no confirmation: it still counts

    def test_a_changed_role_counts_at_once(self):
        with self.as_("anna") as tia:
            tia.run("project", "save")
            self.users.set_role("anna", "viewer")
            self.refused("engineer", tia.run, "project", "save")
        self.users.set_password("anna", GOOD + "2")  # a new password is no new role
        self.assertEqual("viewer", self.users.role_of("anna"))

    def test_the_token_can_be_kept_from_changing_anything(self):
        HttpTia(self.url, token=self.token).run("project", "save")
        self.assertEqual("the bridge token", self.entries("change")[0]["user"])
        self.bridge.token_role = "viewer"
        self.bridge.release(self.bridge.lease)
        with HttpTia(self.url, token=self.token) as tia:
            self.assertTrue(tia.info()["fake"])
            self.refused("engineer", tia.run, "project", "save")

    def test_what_cannot_be_logged_is_not_done(self):
        with self.as_("anna") as tia:
            tia.run("project", "use", PROJECT)
            self.bridge.activity.record = lambda *a, **k: (_ for _ in ()).throw(OSError("disk full"))
            with self.assertRaises(TiaError) as raised:
                tia.run("project", "save")
            self.assertIn("not done", str(raised.exception))
            requests = (self.here / "windows" / "requests.log").read_text()
            self.assertNotIn('"save"', requests)
            tia.run("project", "info")  # looking goes on
            del self.bridge.activity.record

    def test_the_client_notices_a_log_that_was_changed(self):
        command.sign_in(self.url, "vera", GOOD)
        with self.assertRaises(ValueError) as raised:
            command.activity(self.url)
        self.assertIn("needs the role engineer", str(raised.exception))
        command.sign_in(self.url, "anna", GOOD)
        found = command.activity(self.url)
        # the new login ends the one before it
        self.assertEqual(([], ["login", "logout"]), (found["problems"], [e["event"] for e in found["entries"][-2:]]))
        for _ in range(12):
            self.log.record("change", {"user": "anna"})
        self.assertEqual(3, len(command.activity(self.url, last=3)["entries"]))  # more came in between than are shown
        file = self.log.files()[0]
        whole = file.read_text()
        file.write_text("".join(whole.splitlines(True)[:-2]))  # its end is cut off: a chain that is whole in itself
        self.assertEqual([], problems(self.log.lines(), ""))
        for _ in range(2):  # and it stays so, however often one looks
            self.assertIn("is gone", command.activity(self.url)["problems"][0])
        for _ in range(5):
            self.log.record("change", {"user": "ben"})
        self.assertIn("the log was changed", " ".join(command.activity(self.url)["problems"]))
        self.assertEqual([], command.activity(self.url, anew=True)["problems"])

    def test_failed_logins_are_logged_without_what_was_typed(self):
        for name in ("anna", "my secret password"):
            with self.assertRaises(ValueError):
                command.sign_in(self.url, name, "wrong")
        self.assertEqual(["wrong password for anna", "a name that is no user"], [e["what"] for e in self.entries("login refused")])


if __name__ == "__main__":
    unittest.main()
