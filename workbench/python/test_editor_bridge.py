"""The editor's helper (vscode_bridge.py) and the web monitor through the bridge: what the VS Code extension
does when it does not run on the TIA PC. Against the stand-in for tia.exe; no TIA, no network beyond 127.0.0.1.

    python -m unittest test_editor_bridge
"""
import argparse
import os
import secrets
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

import tia
import vscode_bridge
from bridge.client import HttpTia
from bridge.plc import PlcService, Targets
from bridge.server import Bridge, make_server, tia_starter
from webmon.bridge_link import BridgeS7Link, tag
from webmon.model import Variable

FAKE = str(Path(__file__).with_name("fake_serve.py"))
SIM = [{"name": "sim1", "state": "Run", "addresses": ["192.168.0.1"]}]


class FakeLink:
    def __init__(self):
        self.values, self.writes = {}, []

    def read(self, tags):
        return {t: self.values.get(t, 0) for t in tags}

    def write(self, values):
        self.writes.append(dict(values))
        self.values.update(values)

    def close(self):
        pass


class EditorBridgeTests(unittest.TestCase):
    def setUp(self):
        self.here = Path(tempfile.mkdtemp())
        (self.here / "projects" / "Line1").mkdir(parents=True)
        (self.here / "projects" / "Line1" / "Line1.ap21").write_text("x")
        self.token = secrets.token_urlsafe(32)
        self.link = FakeLink()
        self.service = PlcService(Targets(lambda: SIM, loopback_isolated=lambda a: True, route=lambda a: "Loopback"),
                                  opener=lambda p, a, o: self.link, confirm="real")
        self.service._plcsim = staticmethod(lambda action, name: [dict(SIM[0], state="Stop" if action == "stop" else "Run")])
        self.bridge = Bridge(tia_starter(None, f"{self.here / 'windows'};{self.here / 'projects'}",
                                         command=[sys.executable, FAKE], downloads=True),
                             self.token, plc=self.service, downloads=True,
                             roots=[self.here / "windows", self.here / "projects"])  # as on the PC: tia.exe's roots too
        self.server = make_server(self.bridge, port=0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.saved = {k: os.environ.get(k) for k in ("PLC_BRIDGE_URL", "PLC_BRIDGE_TOKEN", "PLC_CODING_CREDENTIALS")}
        os.environ.update(PLC_BRIDGE_URL=self.url, PLC_BRIDGE_TOKEN=self.token,
                          PLC_CODING_CREDENTIALS=str(self.here / "cfg" / "credentials.json"))

    def tearDown(self):
        for k, v in self.saved.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v
        self.server.shutdown()
        self.server.server_close()
        self.bridge.close()
        shutil.rmtree(self.here)

    def requests(self):
        import json
        log = self.here / "windows" / "requests.log"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def test_the_editors_processes_share_one_lease(self):
        first = HttpTia(self.url, keep_lease=True)
        second = HttpTia(self.url, keep_lease=True)  # another process: the same lease, not a 409
        self.assertEqual(first.lease, second.lease)
        second.close()
        self.assertEqual({"api": "V21", "fake": True}, first.info())  # closing one kept it for the others
        self.bridge.lease = None  # the bridge's idle time ended it
        self.assertEqual({"api": "V21", "fake": True}, first.info())  # taken again by itself
        first.close()

    def test_a_session_runs_on_the_bridges_pc(self):
        with tia.session(r"C:\Projects\Line1\Line1.ap21") as session:
            self.assertIsInstance(session, HttpTia)
            self.assertEqual("Line1", session.project_info()["name"])
        self.assertIn(["project", "use", r"C:\Projects\Line1\Line1.ap21"], self.requests())

    def test_the_shared_session_keeps_a_windows_path_as_written(self):
        shared = tia.shared_session(idle=60)
        try:
            with shared.open(r"C:\Projects\Line1\Line1.ap21") as session:
                session.info()
        finally:
            shared.release()
        self.assertIn(["project", "use", r"C:\Projects\Line1\Line1.ap21"], self.requests())

    def projects_used(self):
        """(command, the project it ran on) of every project command the bridge's TIA Portal got."""
        now, found = None, []
        for words in self.requests():
            if words[:2] == ["project", "use"]:
                now = words[2]
            elif words[:2] == ["project", "close"]:
                now = None
            elif words[:2] == ["project", "save"]:
                found.append(now)
        return found

    def test_a_second_process_waits_instead_of_switching_the_project(self):
        import subprocess
        code = ("import sys, tia\nwith tia.session(sys.argv[1]) as s:\n s.save_project()")
        with tia.session(r"C:\A.ap21") as session:
            other = subprocess.Popen([sys.executable, "-c", code, r"C:\B.ap21"], cwd=Path(__file__).parent,
                                     stderr=subprocess.PIPE, text=True)
            self.assertIn("Waiting for another job", other.stderr.readline())
            session.save_project()
        other.stderr.read()
        self.assertEqual(0, other.wait(30))
        other.stderr.close()
        self.assertEqual([r"C:\A.ap21", r"C:\B.ap21"], self.projects_used())

    def test_the_editor_opens_its_project_again_after_another_process(self):
        shared = tia.shared_session(idle=60)
        try:
            for _ in range(2):  # alone, the project stays open: opened once
                with shared.open(r"C:\A.ap21"):
                    pass
            self.assertEqual(1, self.requests().count(["project", "use", r"C:\A.ap21"]))
            with tia.session(r"C:\B.ap21"):
                pass
            with shared.open(r"C:\A.ap21") as session:
                session.save_project()
        finally:
            shared.release()
        self.assertEqual([r"C:\A.ap21"], self.projects_used())

    def test_a_job_inside_another_is_refused_and_the_turn_is_given_back(self):
        with self.assertRaisesRegex(tia.TiaError, "inside another"):
            with tia.session(r"C:\A.ap21"), tia.session(r"C:\B.ap21"):
                pass
        with tia.session(r"C:\B.ap21") as session:  # and the next job can start
            session.info()

    def test_projects_and_plcsim_come_from_the_pc(self):
        found = vscode_bridge.run(argparse.Namespace(command="projects"), print)
        self.assertEqual([str(self.here / "projects" / "Line1" / "Line1.ap21")], found["projects"])
        stopped = vscode_bridge.run(argparse.Namespace(command="plc", action="stop", name="sim1"), print)
        self.assertEqual("Stop", stopped["instances"][0]["state"])

    def send(self, **options):
        given = dict(project=r"C:\Projects\Line1\Line1.ap21", device=None, interface="PLCSIM", target=None, address=None,
                     hardware=False, changes=False, first_load=False, trust_plc=False)
        return vscode_bridge.download(argparse.Namespace(**{**given, **options}), lambda text: None)

    def sent(self):
        return [r for r in self.requests() if r[0] == "download"]

    def test_download_goes_through_the_bridge(self):
        result = self.send(changes=True)
        self.assertEqual([["download", "--device", "PLC_1"]], [r[:3] for r in self.sent()])
        self.assertNotIn("--answer", self.sent()[0])
        self.assertIn("192.168.0.1 (plcsim)", "\n".join(result["notes"]))

    def test_a_first_load_brings_the_hardware_and_clears_the_plc(self):
        self.send(first_load=True, address="192.168.0.1")
        words = self.sent()[0]
        self.assertIn("--hardware", words)
        self.assertEqual({"ResetModule=DeleteAll", "OverwriteSystemData=Overwrite", "DataBlockReinitialization=StopPlcAndReinitialize"},
                         {words[n + 1] for n, w in enumerate(words) if w == "--answer"})
        self.assertNotIn("--trust-plc", words)  # the certificate stays a question of its own

    def test_data_blocks_are_reset_only_when_a_person_said_so(self):
        self.send(address="192.168.0.1")
        self.send(address="192.168.0.1", reinitialize=True)
        without, allowed = self.sent()
        self.assertNotIn("--answer", without)
        self.assertEqual("DataBlockReinitialization=StopPlcAndReinitialize", allowed[allowed.index("--answer") + 1])

    def test_the_address_says_which_of_several_plcs(self):
        two = {"plcs": [{"name": "PLC_1"}, {"name": "PLC_2"}]}
        import tia
        old = tia.Tia.project_info
        self.addCleanup(setattr, tia.Tia, "project_info", old)
        tia.Tia.project_info = lambda _: two
        self.send(first_load=True, address="192.168.0.1", device=None)
        self.assertEqual(["download", "--device", "PLC_1"], self.sent()[0][:3])
        with self.assertRaises(ValueError) as raised:
            self.send(first_load=True, address="192.168.0.9", device=None)
        self.assertIn("several PLCs (PLC_1, PLC_2); choose one", str(raised.exception))
        self.assertEqual(1, len(self.sent()))

    def test_an_empty_simulator_says_what_it_needs(self):
        from unittest import mock
        said = 'Exception calling "Run" with "0" argument(s): "Error Code: -52, IsEmpty"\nAt C:\\x\\plcsim.ps1:22 char:13'
        with mock.patch("vscode_bridge.subprocess.run", return_value=argparse.Namespace(returncode=1, stdout="", stderr=said)):
            with self.assertRaises(ValueError) as raised:
                vscode_bridge.plcsim("start", "sim")
        self.assertEqual("sim is empty (IsEmpty): it holds no hardware and no program, so it cannot go to RUN. It needs a first load", str(raised.exception))

    def test_nothing_goes_to_another_plc_than_the_one_chosen(self):
        with self.assertRaises(ValueError) as raised:
            self.send(address="192.168.0.2", device="PLC_1", hardware=True)
        self.assertIn("you chose the PLC at 192.168.0.2, but PLC_1 is at 192.168.0.1", str(raised.exception))
        self.assertEqual([], self.sent())

    def test_a_plc_the_project_does_not_have(self):
        with self.assertRaises(ValueError) as raised:
            self.send(address="192.168.0.1", device="north")
        self.assertEqual("Not downloaded: the TIA project has no PLC north; it has: PLC_1", str(raised.exception))
        self.assertEqual([], self.sent())

    def test_upload_makes_the_project_on_the_pc(self):
        result = vscode_bridge.upload(argparse.Namespace(address="192.168.0.1", interface="PLCSIM",
                                                         into="/home/me/somewhere", trust_plc=False), print)
        self.assertIn(["project", "new", "uploads"], [r[:3] for r in self.requests()])
        self.assertFalse(Path("/home/me/somewhere").exists())

    def test_backups_keep_two_and_reuse_while_the_project_is_unchanged(self):
        project = self.here / "projects" / "Line1" / "Line1.ap21"
        with HttpTia(self.url, token=self.token) as session:
            first = session.backup(str(project))
            again = session.backup(str(project))  # nothing saved in between (a failed attempt): the same one
            self.assertTrue(first["made"])
            self.assertEqual((False, first["backup"]), (again["made"], again["backup"]))
            made = [first["backup"]]
            for n in range(3):  # each save changes the project file: a new backup each time, two kept
                time.sleep(0.01)
                project.write_text(f"saved {n}")
                os.utime(project, ns=(time.time_ns(), time.time_ns() + n * 1_000_000))
                found = session.backup(str(project))
                self.assertTrue(found["made"])
                made.append(found["backup"])
            self.assertEqual(made[-2:], found["kept"])
            import json
            index = json.loads((self.here / "windows" / "backups" / "index.json").read_text())
            self.assertEqual(made[-2:], [e["file"] for e in index])

    def test_import_captures_the_hardware_with_a_scratch_project_on_the_pc(self):
        import json
        import tia_project
        root = self.here / "folder"
        root.mkdir()
        summary = tia_project.capture(r"C:\Projects\Line1\Line1.ap21", root)
        written = json.loads(Path(summary["config"]).read_text())
        self.assertEqual("PLC_1", written["plc"]["name"])
        made = [r for r in self.requests() if r[:2] == ["project", "new"]]
        self.assertTrue(made and made[0][2].startswith("plc-coding/fresh-"))  # on the PC, in the work folder
        self.assertTrue(any(r[:2] == ["file", "delete"] and r[2].startswith("plc-coding/fresh-") for r in self.requests()))

    def test_compare_plc_uses_the_pcs_adapters(self):
        from types import SimpleNamespace
        from webmon import version
        adapter = {"id": "{g}", "name": "lo", "description": "Microsoft KM-TEST Loopback Adapter", "mac": "m",
                   "addresses": ["192.168.0.11"]}
        original = PlcService._dcp
        PlcService._dcp = staticmethod(lambda: SimpleNamespace(interfaces=lambda: [adapter], scan=None))
        try:
            with tia.session(r"C:\Projects\Line1\Line1.ap21") as session:
                differences, why = version.plc_differences(session, "192.168.0.1")
        finally:
            PlcService._dcp = original
        self.assertEqual(([], None), (differences, why))
        self.assertIn(["compare-online", "--interface", "Microsoft KM-TEST Loopback Adapter"],
                      [r[:3] for r in self.requests()])

    def test_project_settings_pull_edit_push(self):
        import json
        import tia_project
        root = self.here / "folder"
        root.mkdir()
        project = r"C:\Projects\Line1\Line1.ap21"
        captured = tia_project.capture(project, root)  # Import: tia-project.json, hardware/, commissioning/
        hardware = root / captured["hardware"]
        self.assertEqual("hardware/S1.json", captured["hardware"])
        commissioning = json.loads((root / captured["commissioning"]).read_text())
        self.assertEqual("192.168.0.1", commissioning["interfaces"][0]["address"])
        pulled = tia_project.pull_settings(project, root)
        self.assertEqual(("PLC_1", 3), (pulled["plc"], pulled["settings"]))  # the writable ones only
        settings = json.loads(hardware.read_text())
        self.assertEqual("False", settings["settings"]["OPC UA_1"]["OpcUaServer"])
        self.assertTrue(tia_project.push_settings(project, root)["unchanged"])
        settings["settings"]["OPC UA_1"]["OpcUaServer"] = "True"
        hardware.write_text(json.dumps(settings))
        start = len(self.requests())
        result = tia_project.push_settings(project, root)
        self.assertTrue(result["saved"])
        self.assertEqual(["OPC UA_1.OpcUaServer: False -> True"], result["changed"])
        steps = [" ".join(r[:3]) for r in self.requests()[start:] if r[0] != "file"]
        self.assertIn("device setting OPC UA_1", steps)
        compiled = next(i for i, step in enumerate(steps) if step.startswith("compile --hardware"))
        archived = next(i for i, step in enumerate(steps) if step.startswith("project archive"))
        self.assertLess(archived, compiled)  # back up the saved project first, then change
        self.assertIn("project save", " ".join(steps))
        self.assertTrue(tia_project.push_settings(project, root)["unchanged"])  # the base follows the push

    def test_round_trip_pull_build_pull_gives_the_same_files(self):
        import tia_project
        result = tia_project.round_trip(r"C:\Projects\Line1\Line1.ap21", self.here / "rt")
        self.assertEqual([], result["differences"])
        self.assertTrue(any((self.here / "rt" / "a").rglob("*.scl")))

    def test_compare_folders_names_what_differs(self):
        import json
        import tia_project
        a, b = self.here / "a", self.here / "b"
        for folder, ip in ((a, "192.168.0.1"), (b, "192.168.0.2")):
            (folder / "commissioning").mkdir(parents=True)
            (folder / "commissioning" / "PLC_1.json").write_text(json.dumps({"interfaces": [{"address": ip}]}))
            (folder / "tia-project.json").write_text(json.dumps({"project": str(folder)}))  # the name may differ
        (a / "only.scl").write_text("x")
        differences = tia_project.compare_folders(a, b)
        self.assertEqual(2, len(differences), differences)
        self.assertIn("commissioning/PLC_1.json: interfaces", differences[0])
        self.assertIn("only.scl: only in the original", differences[1])

    def test_a_setting_that_breaks_the_hardware_compile_is_not_saved(self):
        import tia_project
        os.environ["FAKE_COMPILE_ERRORS"] = "1"
        try:
            start = len(self.requests())
            result = tia_project.apply_settings(r"C:\Projects\Line1\Line1.ap21", list(tia_project.QUICK["opcua"].items()))
        finally:
            os.environ.pop("FAKE_COMPILE_ERRORS", None)
        self.assertFalse(result["saved"])
        steps = [" ".join(r[:2]) for r in self.requests()[start:] if r[0] != "file"]
        self.assertNotIn("project save", steps)
        self.assertEqual("project close", steps[-1])

    def test_enable_opc_ua_sets_the_server_and_the_licence(self):
        import tia_project
        start = len(self.requests())
        result = tia_project.apply_settings(r"C:\Projects\Line1\Line1.ap21", list(tia_project.QUICK["opcua"].items()))
        self.assertTrue(result["saved"])
        names = [r[2] for r in self.requests()[start:] if r[:2] == ["device", "setting"]]
        self.assertEqual(["OPC UA_1", "PLC_1"], names)  # each on the item that has it

    def test_an_s7_connection_that_breaks_the_hardware_compile_is_not_saved(self):
        import tia_project
        project = r"C:\Projects\Line1\Line1.ap21"
        start = len(self.requests())
        os.environ["FAKE_COMPILE_ERRORS"] = "1"
        try:
            result = tia_project.add_connection(project, "192.168.0.9", "W#16#1A0")
        finally:
            os.environ.pop("FAKE_COMPILE_ERRORS", None)
        steps = [" ".join(r) for r in self.requests()[start:] if r[0] != "file"]
        made = next(i for i, s in enumerate(steps) if s.startswith("network s7"))
        self.assertFalse(result["saved"])
        self.assertEqual(("192.168.0.9", "1A0"), (result["set"][0]["partner"], result["set"][0]["id"]))
        self.assertLess(next(i for i, s in enumerate(steps) if s.startswith("project archive")), made)
        self.assertNotIn("project save", " ".join(steps))
        self.assertTrue(steps[-1].startswith("project close"))

    def test_the_settings_page_reads_and_saves_all_or_nothing(self):
        import tia_project
        project = r"C:\Projects\Line1\Line1.ap21"
        read = tia_project.read_panel(project)
        self.assertEqual("PLC_1", read["plc"])
        self.assertTrue(all(s["writable"] for s in read["settings"]))
        start = len(self.requests())
        with self.assertRaisesRegex(ValueError, "nothing was saved"):
            tia_project.save_panel(project, [["OPC UA_1", "OpcUaServer", "True"], ["PLC_1", "Nothing", "1"]], [])
        steps = [" ".join(r) for r in self.requests()[start:]]
        self.assertNotIn("project save", " ".join(steps))
        self.assertTrue(any(s.startswith("project close") for s in steps))
        result = tia_project.save_panel(project, [["PLC_1", "ProtectionEnablePutGetCommunication", "True"]], [["192.168.0.7", "1B0"]])
        self.assertTrue(result["saved"])
        self.assertEqual("True", next(s["value"] for s in result["now"]["settings"] if s["name"].startswith("ProtectionEnable")))
        self.assertIn(("192.168.0.7", "1B0"), [(c["partner"], c["id"]) for c in result["now"]["connections"]])
        self.assertIsNone(read["subnet"])  # a connection needs one: made with the first, kept with the next
        self.assertEqual("PN/IE_PLC_1", result["now"]["subnet"])
        start = len(self.requests())
        self.assertTrue(tia_project.save_panel(project, [], [["192.168.0.7", "1B1"]])["saved"])
        steps = [" ".join(r[:2]) for r in self.requests()[start:]]
        self.assertIn("network s7", steps)
        self.assertNotIn("network subnet", steps)
        for links in ([["1.2.3.4", "1C0"], ["1.2.3.5", "1C0"]], [["1.2.3", "1C0"]]):
            with self.assertRaises(ValueError):
                tia_project.save_panel(project, [], links)

    def test_an_s7_connection_for_put_and_get(self):
        import tia_project
        project = r"C:\Projects\Line1\Line1.ap21"
        self.assertTrue(tia_project.add_connection(project, "192.168.0.9", "1A1")["saved"])
        self.assertTrue(tia_project.add_connection(project, "192.168.0.9", "16#1A1")["unchanged"])
        with self.assertRaisesRegex(ValueError, "already, to 192.168.0.9"):
            tia_project.add_connection(project, "192.168.0.8", "1A1")
        for partner, number in (("300.1.1.1", "100"), ("192.168.0.9", "0"), ("192.168.0.9", "1000"), ("192.168.0.9", "x")):
            with self.assertRaises(ValueError):
                tia_project.add_connection(project, partner, number)

    def test_the_watch_table_uses_s7_and_opc_ua_through_the_bridge(self):
        from webmon.hybrid import HybridLink
        speed = Variable("Data.speed", "Data", "Int", "DB", 1, 2, 0, "%DB1.DBW2", '"Data".speed')
        fast = Variable("Fast.x", "Fast", "Real", "DB", 2, -1, 0, "", '"Fast".x')
        self.link.values.update({"%DB1.DBW2:Int": 600, '"Fast".x': 1.5})
        link = HybridLink("192.168.0.1")
        try:
            self.assertEqual(({"Data.speed": 600, "Fast.x": 1.5}, {}), link.read([speed, fast]))
            link.write(fast, bytes(4))
            self.assertIn({'"Fast".x': 0.0}, self.link.writes)
        finally:
            link.close()

    def watch(self, write=True, url="bridge:192.168.0.1", root=None):
        """The Monitor page's helper at a PLC: (say, heard), where heard(test) waits for a message."""
        import io
        import json
        import queue
        import time
        import plc_watch
        lines, out = queue.Queue(), io.StringIO()
        thread = threading.Thread(target=plc_watch.run, args=(url, root, iter(lines.get, None), out), kwargs={"write": write}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 10)
        self.addCleanup(lines.put, None)

        def heard(test, seconds=15):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                found = [m for m in map(json.loads, out.getvalue().splitlines()) if test(m)]
                if found:
                    return found
                time.sleep(0.05)
            self.fail(out.getvalue())
        return lambda message: lines.put(json.dumps(message)), heard

    def test_the_monitor_page_writes_after_one_confirmation_while_the_values_go_on(self):
        asked, go = [], threading.Event()

        class Person:
            def ask(self, request):
                asked.append(request)
                go.wait(10)
                return {"allow": True, "scope": "once"}
        self.service.confirm, self.service.approver = "all", Person()
        self.link.values.update({'"D".a': 1, '"D".b': 2})
        say, heard = self.watch()
        source = heard(lambda m: "source" in m)[0]["source"]
        self.assertEqual((True, False), (source["writable"], source["simulation"]))
        say({"watch": ['"D".a']})
        say({"write": [{"name": '"D".a', "value": 5}, {"name": '"D".b', "value": 6}]})
        heard(lambda m: asked)
        before = len(heard(lambda m: "values" in m))
        heard(lambda m: "values" in m and len(heard(lambda n: "values" in n)) > before + 1)  # they go on while it waits
        self.assertEqual([], self.link.writes)
        go.set()
        self.assertEqual({'"D".a', '"D".b'}, {m["written"]["name"] for m in heard(lambda m: m.get("written", {}).get("error") == "")} | {'"D".b'})
        self.assertEqual([{'"D".a': 5, '"D".b': 6}], self.link.writes)
        self.assertEqual(1, len(asked))
        self.assertRegex(asked[0]["command"], r"asked by: .*#\w+ on ")

    def test_the_monitor_page_over_s7(self):
        """Names go out as addresses, and a write is confirmed by a person."""
        asked, source = [], self.here / "plc"

        class Person:
            def ask(self, request):
                asked.append(request)
                return {"allow": True, "scope": "once"}
        self.service.confirm, self.service.approver = "all", Person()
        source.mkdir()
        (source / "D.db").write_text("DATA_BLOCK \"D\"\n{ S7_Optimized_Access := 'FALSE' }\nVERSION : 0.1\n   STRUCT\n      a : Int;\n"
                                     "      b : Bool;\n   END_STRUCT;\nBEGIN\nEND_DATA_BLOCK\n")
        (source / ".tia-sync").mkdir()
        (source / ".tia-sync" / "numbers.json").write_text('{"plc": {"D": 5}}')
        self.link.values.update({"%DB5.DBW0:Int": 3, "%DB5.DBX2.0:Bool": True, "%MB0:Byte": 0})
        import vscode_bridge
        vscode_bridge.softplc_package()
        say, heard = self.watch(url="bridge+s7:192.168.0.1", root=str(source))
        self.assertTrue(heard(lambda m: "source" in m)[0]["source"]["writable"])
        say({"watch": ['"D".a', '"D"."b"', '"D".c']})
        found = heard(lambda m: m.get("values"))[0]
        self.assertEqual({'"D".a': 3, '"D"."b"': True}, found["values"])
        self.assertIn("no such variable", found["errors"]['"D".c'])
        say({"write": {"name": '"D".a', "value": 5}})
        heard(lambda m: m.get("written") == {"name": '"D".a', "error": ""})
        self.assertEqual([{"%DB5.DBW0:Int": 5}], self.link.writes)
        self.assertEqual(1, len(asked))

    def test_a_denied_write_and_a_page_that_may_not(self):
        from bridge.plc import Denied

        class Person:
            def ask(self, request):
                raise Denied("not confirmed (denied)")
        self.service.confirm, self.service.approver = "all", Person()
        say, heard = self.watch()
        say({"write": {"name": '"D".a', "value": 5}})
        self.assertIn("not confirmed", heard(lambda m: "written" in m)[0]["written"]["error"])
        say, heard = self.watch(write=False)  # the editors and the AI's tools
        self.assertFalse(heard(lambda m: "source" in m)[0]["source"]["writable"])
        say({"write": {"name": '"D".a', "value": 5}})
        self.assertEqual("read only here", heard(lambda m: "written" in m)[0]["written"]["error"])
        self.bridge.token_role = "viewer"
        say, heard = self.watch()
        self.assertIn("role viewer", heard(lambda m: "source" in m)[0]["source"]["why"])
        self.assertEqual([], self.link.writes)

    def test_the_hardware_compiles_by_itself(self):
        found = vscode_bridge.run(vscode_bridge.parser().parse_args(["compile", "--project", r"C:\Projects\Line1\Line1.ap21", "--hardware"]), lambda text: None)
        self.assertEqual(0, found["errors"])
        self.assertTrue(any(r[0] == "compile" and "--hardware" in r for r in self.requests()), self.requests())

    def test_the_web_monitor_reads_and_writes_through_the_bridge(self):
        speed = Variable("Data.speed", "Data", "Int", "DB", 1, 2, 0, "%DB1.DBW2")
        run = Variable("Data.run", "Data", "Bool", "DB", 1, 0, 3, "%DB1.DBX0.3")
        lamp = Variable("Lamp", "IO", "Bool", "Q", 0, 0, 1, "%Q0.1")
        name = Variable("Data.name", "Data", "String[10]", "DB", 1, 4, 0, "%DB1.DBB4")
        self.assertEqual(("%DB1.DBW2:Int", "%DB1.DBX0.3", "%Q0.1", None), tuple(map(tag, (speed, run, lamp, name))))
        link = BridgeS7Link("192.168.0.1")
        try:
            self.link.values.update({"%DB1.DBW2:Int": 600, "%DB1.DBX0.3": True})
            values, errors = link.read([speed, run, name])
            self.assertEqual({"Data.speed": 600, "Data.run": True}, values)
            self.assertIn("String[10]", errors["Data.name"])
            link.write(run, b"\x00")  # what the monitor's encode gives for false
            link.write(speed, (601).to_bytes(2, "big"))
            self.assertEqual([{"%DB1.DBX0.3": False}, {"%DB1.DBW2:Int": 601}], self.link.writes)
            self.assertIn("PLC at 192.168.0.1", link.cpu()["type"])
        finally:
            link.close()


if __name__ == "__main__":
    unittest.main()


class LadderSyncTests(unittest.TestCase):
    """LAD/FBD blocks as SimaticML files: pulled, pushed after the code they call."""

    def test_what_is_pushed_and_in_which_order(self):
        import project_sync
        files = ["tia-source/PLC1/blocks/Lamp.xml", "tia-source/PLC1/blocks/Motor.scl", "tia-source/PLC1/blocks/Motor_DB.db",
                 "tia-source/PLC1/types/Status.udt", "tia-source/PLC1/tags/IO.xml"]
        self.assertTrue(all(project_sync.pushable(f) for f in files))
        self.assertFalse(project_sync.pushable("tia-project/settings.xml"))
        ordered = sorted(files, key=lambda r: (project_sync.order(r), r))
        self.assertEqual(["tia-source/PLC1/types/Status.udt", "tia-source/PLC1/tags/IO.xml",
                          "tia-source/PLC1/blocks/Motor.scl", "tia-source/PLC1/blocks/Motor_DB.db",
                          "tia-source/PLC1/blocks/Lamp.xml"], ordered)
        self.assertEqual(".xml", project_sync.LANGUAGES["LAD"])
        self.assertEqual(".xml", project_sync.LANGUAGES["FBD"])


class HybridLinkTests(unittest.TestCase):
    """The watch table's link: S7 where there is an absolute address, OPC UA for the rest."""

    def setUp(self):
        from webmon.hybrid import HybridLink
        self.HybridLink = HybridLink
        self.speed = Variable("Data.speed", "Data", "Int", "DB", 1, 2, 0, "%DB1.DBW2", '"Data".speed')
        self.lamp = Variable("Lamp", "IO", "Bool", "Q", 0, 0, 1, "%Q0.1", '"Lamp"')
        self.fast = Variable("Fast.x", "Fast", "Real", "DB", 2, -1, 0, "", '"Fast".x')  # optimized DB

    class S7:
        def __init__(self, refuse=False):
            self.refuse, self.asked, self.written = refuse, [], []

        def read(self, variables):
            self.asked += [v.name for v in variables]
            if self.refuse:
                return {}, {v.name: "CLI : function refused by CPU" for v in variables}
            return {v.name: {"Data.speed": 600, "Lamp": True}[v.name] for v in variables}, {}

        def write(self, variable, data):
            self.written.append(variable.name)

        def cpu(self):
            return {"state": "RUN"}

        def close(self):
            pass

    class OpcUa:
        def __init__(self):
            self.values, self.asked, self.written = {'"Fast".x': 1.5, '"Data".speed': 601, '"Lamp"': False}, [], []

        def read(self, symbols):
            self.asked += list(symbols)
            unknown = [s for s in symbols if s not in self.values]
            if unknown:
                raise ValueError(f"BadNodeIdUnknown {unknown[0]}")
            return {s: self.values[s] for s in symbols}

        def write(self, values):
            self.written.append(dict(values))

        def close(self):
            pass

    def test_each_variable_goes_the_way_it_can(self):
        s7, opcua = self.S7(), self.OpcUa()
        link = self.HybridLink("192.168.0.1", s7=s7, opcua=opcua)
        values, errors = link.read([self.speed, self.lamp, self.fast])
        self.assertEqual(({"Data.speed": 600, "Lamp": True, "Fast.x": 1.5}, {}), (values, errors))
        self.assertEqual(["Data.speed", "Lamp"], s7.asked)
        self.assertEqual(['"Fast".x'], opcua.asked)
        link.write(self.speed, (601).to_bytes(2, "big"))
        link.write(self.fast, bytes(4))  # 0.0 as a Real
        self.assertEqual(["Data.speed"], s7.written)
        self.assertEqual([{'"Fast".x': 0.0}], opcua.written)
        self.assertEqual("OPC UA + S7", link.cpu()["via"])

    def test_opc_ua_takes_over_when_s7_is_refused(self):
        s7, opcua = self.S7(refuse=True), self.OpcUa()
        link = self.HybridLink("192.168.0.1", s7=s7, opcua=opcua)
        values, errors = link.read([self.speed, self.lamp, self.fast])
        self.assertEqual(({"Data.speed": 601, "Lamp": False, "Fast.x": 1.5}, {}), (values, errors))
        self.assertTrue(link.s7_refused)
        s7.asked.clear()
        link.read([self.speed])
        self.assertEqual([], s7.asked)  # S7 is not tried again
        link.write(self.lamp, b"\x01")
        self.assertEqual([{'"Lamp"': True}], opcua.written)
        self.assertEqual("OPC UA", link.cpu()["via"])

    def test_one_unknown_symbol_does_not_hide_the_others(self):
        ghost = Variable("Fast.gone", "Fast", "Int", "DB", 2, -1, 0, "", '"Fast".gone')
        link = self.HybridLink("192.168.0.1", s7=None, opcua=self.OpcUa())
        values, errors = link.read([self.fast, ghost])
        self.assertEqual({"Fast.x": 1.5}, values)
        self.assertIn("BadNodeIdUnknown", errors["Fast.gone"])

    def test_without_opc_ua_a_symbol_only_variable_says_why(self):
        link = self.HybridLink("192.168.0.1", s7=self.S7(), opcua=None)
        link.problems["opcua"] = "connection refused"
        _, errors = link.read([self.fast])
        self.assertIn("OPC UA is not available: connection refused", errors["Fast.x"])
