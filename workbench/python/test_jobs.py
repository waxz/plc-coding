"""Jobs that a person stops: in the editor's server before their next request to TIA Portal, on the bridge while they wait.

    python -m unittest test_jobs
"""
import threading
import time
import unittest
from types import SimpleNamespace

import tia
from bridge.client import HttpTia
from bridge.server import Bridge, make_server
from tia import TiaError
from webmon import server


def until(test, seconds=10):
    end = time.monotonic() + seconds
    while not test():
        if time.monotonic() > end:
            raise AssertionError("timed out")
        time.sleep(0.01)


class StopTests(unittest.TestCase):
    """webmon's Jobs with a stand-in session: each request is noted."""

    def setUp(self):
        self.asked, self.go, self.at = [], threading.Event(), threading.Event()
        was = server.job_runner
        self.addCleanup(lambda: setattr(server, "job_runner", was))

    def start(self, *requests):
        def work(words, say):
            try:
                for request in requests:
                    tia.next_step(request)
                    self.asked.append(" ".join(request))
                    if len(self.asked) == 1:
                        self.at.set()
                        self.go.wait(10)
                return {"saved": True}
            finally:
                tia.next_step(("project", "close"))
                self.asked.append("project close")
        server.job_runner = work
        jobs = server.Jobs()
        number = jobs.start(["push"])["id"]
        self.assertTrue(self.at.wait(10))
        return jobs, number

    def test_it_ends_before_the_next_request_and_still_closes_the_project(self):
        jobs, number = self.start(("block", "import"), ("project", "save"))
        self.assertEqual({"stopping": True}, jobs.stop(number))
        self.go.set()
        until(lambda: jobs.jobs[number]["done"])
        self.assertEqual(["block import", "project close"], self.asked)
        self.assertTrue(jobs.jobs[number]["stopped"])
        self.assertIn("stopped at your request", jobs.jobs[number]["error"])
        self.assertEqual({"stopping": False}, jobs.stop(number))  # it has ended

    def test_one_that_saves_or_loads_goes_on_to_its_end(self):
        for first in (("project", "save"), ("download", "--device", "PLC_1")):
            self.asked.clear(), self.go.clear(), self.at.clear()
            jobs, number = self.start(first, ("source", "export"))
            self.assertEqual({"stopping": False}, jobs.stop(number))
            self.go.set()
            until(lambda: jobs.jobs[number]["done"])
            self.assertEqual({"saved": True}, jobs.jobs[number]["result"])

    def test_one_that_waits_for_another_job_here(self):
        shared = tia.SharedSession(idle=999, factory=lambda: SimpleNamespace(run=lambda *a, **k: None, dirty=False, close=lambda: None),
                                   lock=lambda project: SimpleNamespace(release=lambda: None))
        self.addCleanup(shared.release)
        stop, ended = tia.Stop(), []

        def second():
            try:
                with tia.stoppable(stop), shared.open("b"):
                    ended.append("ran")
            except tia.Stopped:
                ended.append("stopped")
        with shared.open("a"):
            thread = threading.Thread(target=second)
            thread.start()
            stop.ask()
            thread.join(10)
        self.assertEqual(["stopped"], ended)
        with shared.open("c"):  # nothing is left locked
            pass


class BridgeJobs(unittest.TestCase):
    def setUp(self):
        self.go, self.done = threading.Event(), []

        def request(words):
            self.done.append(" ".join(words))
            if words[0] == "compile":
                self.go.wait(20)
            return {"code": 0, "out": "", "err": "", "data": {}}
        self.token = "t" * 40
        self.bridge = Bridge(lambda: SimpleNamespace(_request=request, close=lambda: None), self.token)
        self.server = make_server(self.bridge, port=0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.go.set()
        self.server.shutdown()
        self.server.server_close()
        self.bridge.close()

    def test_the_list_and_cancelling_what_waits(self):
        errors = []
        with HttpTia(self.url, token=self.token) as client:
            def second():
                try:
                    client._requests([["project", "info"], ["project", "save"]]) and None
                    client.run("project", "save")
                except TiaError as error:
                    errors.append(str(error))
            first = threading.Thread(target=lambda: client._request(["compile", "--device", "PLC_1"]))
            first.start()
            until(lambda: self.done)
            other = HttpTia(self.url, token=self.token, lease=False)  # the panel: has no turn
            until(lambda: len(other.jobs()["jobs"]) == 1)
            thread = threading.Thread(target=second)
            thread.start()
            until(lambda: len(other.jobs()["jobs"]) == 2)
            waits, runs = other.jobs()["jobs"]
            self.assertEqual(("project info and 1 more", "queued", True, True), (waits["what"], waits["state"], waits["can"], waits["mine"]))
            self.assertEqual(("compile --device PLC_1", "running", False), (runs["what"], runs["state"], runs["can"]))
            self.assertNotIn("id", runs)  # it would open the result
            self.assertFalse(other.cancel_job(runs["n"])["cancelled"])
            self.assertTrue(other.cancel_job(waits["n"])["cancelled"])
            self.assertFalse(other.cancel_job(waits["n"])["cancelled"])
            with self.assertRaisesRegex(TiaError, "no such job"):
                other.cancel_job(99)
            thread.join(10)
            self.go.set()
            first.join(10)
            self.assertEqual(["compile --device PLC_1"], self.done)
            self.assertIn("cancelled before it began", errors[0])
            self.assertEqual([(4, "done"), (0, "done")], [(j["code"], j["state"]) for j in other.jobs()["jobs"]])

    def test_only_its_user_or_a_commissioner_cancels(self):
        self.bridge.call(lambda request: self.go.wait(20) and {"code": 0}, tia=True, title="runs", who={"user": "anna"})
        self.bridge.call(lambda request: {"code": 0}, tia=True, title="waits", who={"user": "anna"})
        bert = {"user": "bert"}
        waits = next(j for j in self.bridge.list_jobs(bert, "engineer") if j["what"] == "waits")
        self.assertEqual((False, False), (waits["mine"], waits["can"]))
        from bridge.roles import NotAllowed
        with self.assertRaises(NotAllowed):
            self.bridge.cancel(waits["n"], bert, "engineer")
        self.assertTrue(self.bridge.cancel(waits["n"], bert, "commissioner")["cancelled"])


class ScriptTests(unittest.TestCase):
    def test_a_stopped_script_leaves_the_connection_usable(self):
        from bridge.plc import Connection, PlcService
        wrote = []
        link = SimpleNamespace(write=wrote.append, read=lambda tags: {t: 0 for t in tags}, close=lambda: None)
        service = PlcService()
        service.connections["k"] = Connection("s7", "192.0.2.1", "plcsim", link)
        found = []
        thread = threading.Thread(target=lambda: found.append(service._run_steps(service.connections["k"], [
            {"kind": "wait", "seconds": 20, "line": 1, "text": "wait 20 s"}, {"kind": "set", "name": "x", "value": 1, "line": 2, "text": "x = 1"}])))
        thread.start()
        service.stop_script("k")
        thread.join(5)
        self.assertEqual((False, []), (found[0]["passed"], wrote))
        service.run("k", "wait 0")  # its end clears the stop
        self.assertTrue(service.run("k", "wait 0")["passed"])


if __name__ == "__main__":
    unittest.main()
