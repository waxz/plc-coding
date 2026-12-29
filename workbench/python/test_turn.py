"""Who has the turn at the bridge's TIA Portal, and when others get it: no TIA Portal, no PLC.

    python -m unittest test_turn
"""
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import socket
import unittest
import unittest.mock as mock
from pathlib import Path

import tia
from bridge import credentials
from bridge.client import HttpTia
from bridge.plc import ApprovalBoard, PlcService, Targets
from bridge.server import Bridge, make_server, tia_starter
from tia import BridgeTurn, TiaError
from webmon.hybrid import HybridLink

HERE = Path(__file__).resolve().parent
FAKE = str(HERE / "fake_serve.py")
PROJECT, OTHER = r"C:\Projects\Line1\Line1.ap21", r"C:\Projects\Line2\Line2.ap21"
SIM = [{"name": "sim", "state": "Run", "addresses": ["192.168.0.1"]}]


class Link:
    def __init__(self):
        self.writes, self.open = [], True

    def read(self, tags):
        return {t: 1 for t in tags}

    def write(self, values):
        self.writes.append(values)

    def close(self):
        self.open = False


class TurnTests(unittest.TestCase):
    def setUp(self):
        self.here, self.links = Path(tempfile.mkdtemp()), []

        def opener(protocol, address, options):
            self.links.append(Link())
            return self.links[-1]
        self.board = ApprovalBoard(None, "off", log=lambda text: None)
        service = self.service = PlcService(Targets(lambda: SIM, loopback_isolated=lambda a: True, route=lambda a: "Loopback"),
                                            self.board, opener=opener, confirm="real")
        self.token = secrets.token_urlsafe(24)
        self.bridge = Bridge(tia_starter(None, str(self.here / "windows"), command=[sys.executable, FAKE]), self.token, plc=service,
                             roots=[self.here / "windows"])
        self.server = make_server(self.bridge, port=0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        names = ("PLC_CODING_CREDENTIALS", "PLC_BRIDGE_TOKEN", "PLC_BRIDGE_URL")
        self.saved = {k: os.environ.pop(k, None) for k in names}
        os.environ.update(PLC_CODING_CREDENTIALS=str(self.here / "mine" / "credentials.json"), PLC_BRIDGE_TOKEN=self.token,
                          PLC_BRIDGE_URL=self.url)

    def tearDown(self):
        for k, v in self.saved.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v
        self.server.shutdown()
        self.server.server_close()
        self.bridge.close()
        shutil.rmtree(self.here)

    def another_pc(self):
        """Somebody else, who shares no files with us; fails with 409 while we have the turn."""
        return HttpTia(self.url, token=self.token, poll=1)

    def requests(self):
        return [json.loads(line) for line in (self.here / "windows" / "requests.log").read_text().splitlines()]

    def test_a_job_gives_the_turn_back(self):
        with tia.session(PROJECT) as job:
            job.run("project", "info")
            with self.assertRaises(TiaError):
                self.another_pc()
        self.assertIsNone(self.bridge.holder())
        self.another_pc().close()

    def test_a_job_that_failed_gives_it_back_too(self):
        with self.assertRaises(ZeroDivisionError), tia.session(PROJECT):
            1 / 0
        self.assertIsNone(self.bridge.holder())
        shared = tia.shared_session()
        with self.assertRaises(ZeroDivisionError), shared.open(PROJECT):
            1 / 0
        self.assertIsNone(self.bridge.holder())

    def test_release_and_the_idle_time_of_the_editor_give_it_back(self):
        shared = tia.shared_session(idle=60)
        with shared.open(PROJECT):
            pass
        self.assertIsNotNone(self.bridge.holder())  # the project stays open for the next job
        shared.release()
        self.assertIsNone(self.bridge.holder())
        shared.idle = 0.1
        with shared.open(PROJECT):
            pass
        for _ in range(50):
            if self.bridge.holder() is None:
                break
            time.sleep(0.1)
        self.assertIsNone(self.bridge.holder())
        with shared.open(PROJECT) as job:  # and it goes on afterwards
            job.run("project", "info")
        shared.release()

    def test_one_window_does_not_end_the_turn_of_a_job_in_another(self):
        ours, theirs = tia.shared_session(), tia.shared_session()
        with ours.open(PROJECT):
            pass
        inside, go = threading.Event(), threading.Event()
        failed = []

        def job():
            try:
                with theirs.open(OTHER) as running:
                    inside.set()
                    go.wait(10)
                    running.run("project", "info")
            except Exception as error:
                failed.append(error)
        thread = threading.Thread(target=job)
        thread.start()
        inside.wait(10)
        lease = self.bridge.lease
        started = time.monotonic()
        ours.release()  # must neither wait for that job nor end its turn
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual(lease, self.bridge.lease)
        go.set()
        thread.join(10)
        self.assertEqual([], failed)
        ours.release()
        with ours.open(PROJECT):  # its project is opened again, not the other window's used
            pass
        self.assertEqual(PROJECT, [r for r in self.requests() if r[:2] == ["project", "use"]][-1][2])
        ours.release()
        theirs.release()

    def test_an_idle_window_leaves_the_turn_to_the_last_one_that_worked(self):
        ours, theirs = tia.shared_session(), tia.shared_session()
        for one in (ours, theirs):
            with one.open(PROJECT):
                pass
        ours.release()
        self.assertIsNotNone(self.bridge.holder())
        before = len([r for r in self.requests() if r[:2] == ["project", "use"]])
        with theirs.open(PROJECT):  # still open there
            pass
        self.assertEqual(before, len([r for r in self.requests() if r[:2] == ["project", "use"]]))
        theirs.release()
        self.assertIsNone(self.bridge.holder())

    def test_who_watches_a_plc_blocks_nobody_and_is_not_interrupted(self):
        link = HybridLink("192.168.0.1")
        self.assertIsNone(self.bridge.holder())
        with self.another_pc() as other:
            other.run("project", "use", PROJECT)
            self.assertEqual({"x": 1}, link.opcua.read(["x"]))
        self.assertEqual({"x": 1}, link.opcua.read(["x"]))  # the other's end closed only what was theirs
        self.assertTrue(all(one.open for one in self.links))
        link.close()
        self.assertFalse(any(one.open for one in self.links))

    def watch(self, *names):
        """The program behind the watch table, the trends, and the values in the SCL and the ladder editor."""
        run = subprocess.Popen([sys.executable, str(HERE / "vscode_bridge.py"), "watch", "--source", "bridge:192.168.0.1"],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.addCleanup(run.stdout.close)
        self.addCleanup(run.wait, 10)
        self.addCleanup(run.stdin.close)
        run.stdin.write(json.dumps({"watch": list(names)}) + "\n")
        run.stdin.flush()
        return run

    def values(self, run, count):
        """The next samples; anything but values, such as an error, fails."""
        found = []
        while len(found) < count:
            said = json.loads(run.stdout.readline())
            self.assertNotIn("error", said)
            if said.get("values"):
                found.append(said)
        return found

    def test_the_monitors_need_nothing_of_tia_portal(self):
        run = self.watch("a", "b")
        self.values(run, 2)
        self.assertIsNone(self.bridge.holder())
        self.assertIsNone(self.bridge._tia)  # TIA Portal was not even started
        self.assertFalse((self.here / "windows" / "requests.log").exists())

    def test_the_monitors_go_on_and_start_while_another_pc_keeps_tia_busy(self):
        before = self.watch("a")
        self.values(before, 1)
        busy, go, real = threading.Event(), threading.Event(), self.bridge._request

        def stuck(words):
            if words[:1] == ["compile"]:
                busy.set()
                go.wait(30)
            return real(words)
        self.bridge._request = stuck
        with self.another_pc() as other:
            other.run("project", "use", PROJECT)
            job = threading.Thread(target=lambda: other.run("compile", check=False))
            job.start()
            self.assertTrue(busy.wait(10))
            lease = self.bridge.lease
            during = self.watch("b")  # one opened now
            for run in (before, during):
                times = [said["at"] / 1000 for said in self.values(run, 4)]
                self.assertLess(max(b - a for a, b in zip(times, times[1:])), 2.5)  # a sample each second, as always
            self.assertTrue(job.is_alive())
            self.assertEqual(lease, self.bridge.lease)
            go.set()
            job.join(10)
        time.sleep(0.5)  # the other's turn ended, and what was theirs is closed
        for run in (before, during):
            self.values(run, 3)
        self.assertEqual(2, len(self.links))  # neither had to connect again

    def test_a_read_is_one_request_and_localhost_is_not_looked_for_at_ipv6(self):
        """Windows takes two seconds for each connection to "localhost", when only 127.0.0.1 listens."""
        asked, real = [], socket.create_connection

        def connect(address, *more, **options):
            asked.append(address[0])
            return real(address, *more, **options)
        with mock.patch("socket.create_connection", connect), mock.patch.dict(os.environ, {"http_proxy": "http://192.0.2.1:9"}):
            client = HttpTia(self.url.replace("127.0.0.1", "LocalHost"), token=self.token, lease=False)
            with client.connect_plc("opcua", "192.168.0.1") as plc:
                asked.clear()
                self.assertEqual({"x": 1}, plc.read("x"))
                self.assertEqual(["127.0.0.1"], asked)
        self.assertEqual("https://localhost.example/x", credentials.direct("https://localhost.example/x"))

    def test_an_older_bridge_gives_only_the_number(self):
        client = HttpTia(self.url, token=self.token, lease=False)
        call = client._call
        client._call = lambda method, path, body=None, **more: {k: v for k, v in call(method, path, body, **more).items() if method == "GET" or k == "id"}
        with client.connect_plc("opcua", "192.168.0.1") as plc:
            self.assertEqual({"x": 1}, plc.read("x"))

    def test_reading_does_not_renew_the_turn(self):
        with tia.session(PROJECT) as job:
            with job.connect_plc("opcua", "192.168.0.1") as plc:
                self.bridge._used -= 100
                plc.read("x")
                self.assertGreaterEqual(self.bridge.holder()["idle"], 100)

    def test_writing_a_plc_needs_nothing_of_tia_portal(self):
        link = HybridLink("192.168.0.1")
        with self.another_pc() as other:
            other.run("project", "use", PROJECT)
            lease = self.bridge.lease
            link.opcua.write({"x": 2})
            self.assertTrue(link.opcua.plc.run("set x = 3")["passed"])
            self.assertEqual({"x": 1}, link.opcua.read(["x"]))
            self.assertEqual(lease, self.bridge.lease)
        link.opcua.write({"x": 4})
        self.assertIsNone(self.bridge.holder())
        link.close()
        self.assertEqual([{"x": 2}, {"x": 3}, {"x": 4}], [w for one in self.links for w in one.writes])

    def test_a_write_waiting_for_a_person_holds_up_nobody_else(self):
        self.board.mode, self.service.confirm = "open", "all"
        writer, watcher = HybridLink("192.168.0.1"), HybridLink("192.168.0.1")
        done = []
        thread = threading.Thread(target=lambda: done.append(writer.opcua.write({"x": 5})))
        thread.start()
        while not self.board.pending:
            time.sleep(0.02)
        started = time.monotonic()
        for _ in range(5):
            watcher.opcua.read(["x"])
        self.assertLess(time.monotonic() - started, 2)
        self.assertEqual([], done)
        self.board.answer(next(iter(self.board.pending)), True)
        thread.join(10)
        self.assertEqual([None], done)
        for link in (writer, watcher):
            link.close()

    def test_two_writers_of_one_plc_do_not_mix(self):
        one, two = HybridLink("192.168.0.1").opcua.plc, HybridLink("192.168.0.1").opcua.plc
        order = []
        for link in self.links:
            link.write = order.append
        script = threading.Thread(target=lambda: one.run("set a = 1\nwait 1\nset a = 2"))
        script.start()
        for _ in range(500):
            if order:
                break
            time.sleep(0.01)
        two.write({"b": 9})
        script.join(10)
        self.assertEqual([{"a": 1}, {"a": 2}, {"b": 9}], order)

    def test_what_tia_portal_and_the_simulators_do_still_needs_the_turn(self):
        looking = HttpTia(self.url, token=self.token, lease=False)
        plc = looking.connect_plc("opcua", "192.168.0.1")
        plc.read("x")
        for refused in (lambda: looking.run("project", "info"), lambda: looking.checksum(PROJECT), lambda: looking.download("PLC_1", "x"),
                        lambda: looking.plcsim("stop", "sim"), lambda: looking.backup(PROJECT)):
            with self.assertRaises(TiaError) as raised:
                refused()
            self.assertIn("take the lease first", str(raised.exception))

    def test_the_turn_file_of_a_look(self):
        first = BridgeTurn("a")
        first.release()
        looked = BridgeTurn("b", seconds=0, look=True)  # somebody else was last: that stays so
        self.assertTrue(looked.moved)
        looked.release()
        again = BridgeTurn("a")
        self.assertFalse(again.moved)
        again.release()


if __name__ == "__main__":
    unittest.main()
