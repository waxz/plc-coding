"""plc-coding's workflow (pull, verify, status, push, compile) with the Siemens adapter, against the
stand-in for tia.exe: directly, and through the HTTP bridge. No TIA, no network beyond 127.0.0.1.

    python -m unittest test_plcc
"""
import json
import os
import secrets
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from bridge.client import HttpTia
from bridge.server import Bridge, make_server, tia_starter
from plcc import changed, read_manifest
from plcc.__main__ import main
from plcc.siemens import SiemensAdapter
from tia.remote import RemoteTia

FAKE = str(Path(__file__).with_name("fake_serve.py"))
PROJECT = r"C:\Projects\Line1\Line1.ap21"


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.here = Path(tempfile.mkdtemp())
        self.there = self.here / "windows"
        self.folder = self.here / "line1"
        os.environ.pop("FAKE_COMPILE_ERRORS", None)

    def tearDown(self):
        os.environ.pop("FAKE_COMPILE_ERRORS", None)
        shutil.rmtree(self.here)

    def adapter(self):
        return SiemensAdapter(RemoteTia(root=str(self.there), command=[sys.executable, FAKE]), via="test")

    def requests(self):
        return [json.loads(line) for line in (self.there / "requests.log").read_text().splitlines()]

    def pulled(self):
        with self.adapter() as adapter:
            report = adapter.pull(self.folder, PROJECT)
        self.assertEqual(0, report.errors, [str(e) for e in report.entries])
        return report

    def test_pull_writes_hardware_software_and_a_manifest(self):
        self.pulled()
        manifest = read_manifest(self.folder)
        self.assertEqual(("siemens", PROJECT, "Line1"), (manifest["vendor"], manifest["project"], manifest["name"]))
        self.assertEqual(["PLC_1"], [p["name"] for p in manifest["plcs"]])
        devices = json.loads((self.folder / "hardware" / "devices.json").read_text())
        self.assertEqual("192.168.0.1", devices[0]["items"][0]["addresses"][0]["address"])
        self.assertTrue((self.folder / "hardware" / "PLC_1.settings.json").is_file())
        software = self.folder / "software" / "PLC_1"
        for path in ("types/MotorStatus.xml", "tags/IO.xml", "blocks/Conveyor.xml",
                     "src/Motor.scl", "src/Motor_DB.db", "src/MotorStatus.udt"):
            self.assertTrue((software / path).is_file(), path)
        self.assertFalse((software / "src" / "Conveyor.scl").exists())  # LAD: no text source
        self.assertIn("software/PLC_1/src/Motor.scl", manifest["files"])
        self.assertEqual({"changed": [], "new": [], "removed": []}, changed(self.folder))

    def test_verify_finds_a_mistake_offline(self):
        self.pulled()
        clean = SiemensAdapter.verify(self.folder)
        self.assertEqual(0, clean.errors, [str(e) for e in clean.entries])
        source = self.folder / "software" / "PLC_1" / "src" / "Motor.scl"
        source.write_text(source.read_text().replace("BEGIN\n", "BEGIN\n   #nothing := TRUE;\n"))
        found = SiemensAdapter.verify(self.folder)
        self.assertEqual(1, found.errors)
        error = next(e for e in found.entries if e.severity == "error")
        self.assertEqual(("software/PLC_1/src/Motor.scl", 7), (error.file, error.line))
        self.assertIn("#nothing is not declared", error.text)

    def test_push_sends_only_what_changed_after_a_backup(self):
        self.pulled()
        source = self.folder / "software" / "PLC_1" / "src" / "Motor.scl"
        source.write_text(source.read_text().replace("start : Bool;", "start : Bool;\n      stop : Bool;"))
        self.assertEqual(["software/PLC_1/src/Motor.scl"], changed(self.folder)["changed"])
        plan = SiemensAdapter(None).push(self.folder, dry_run=True)
        self.assertEqual(["would sources on PLC_1: software/PLC_1/src/Motor.scl"], plan.done)
        start = len(self.requests())
        with self.adapter() as adapter:
            report = adapter.push(self.folder)
        self.assertEqual(0, report.errors, [str(e) for e in report.entries])
        steps = [" ".join(r[:2]) for r in self.requests()[start:] if r[0] != "file"]
        self.assertEqual(["project use", "project archive", "source import", "compile --device", "project save"], steps)
        self.assertEqual({"changed": [], "new": [], "removed": []}, changed(self.folder))

    def test_a_lad_block_goes_back_as_xml_and_an_scl_block_as_source(self):
        self.pulled()
        software = self.folder / "software" / "PLC_1"
        (software / "blocks" / "Conveyor.xml").write_text("<Document><!-- changed --></Document>")
        (software / "blocks" / "Motor.xml").write_text("<Document><!-- changed, but src is the editable form --></Document>")
        steps, _ = SiemensAdapter(None).plan(self.folder)
        self.assertEqual([("blocks", "blocks", "PLC_1", ["software/PLC_1/blocks/Conveyor.xml"])], steps)

    def test_hardware_changes_are_checked_then_applied_once(self):
        self.pulled()
        changes = self.folder / "hardware" / "changes.json"
        changes.write_text(json.dumps([{"op": "ip", "device": "PLC_1"}]))
        self.assertIn("change 1 (ip): missing address", [e.text for e in SiemensAdapter.verify(self.folder).entries])
        with self.adapter() as adapter:
            refused = adapter.push(self.folder)
        self.assertEqual(1, refused.errors)
        changes.write_text(json.dumps([{"op": "ip", "device": "PLC_1", "address": "192.168.0.10"}]))
        with self.adapter() as adapter:
            report = adapter.push(self.folder, backup=False)
        self.assertEqual(0, report.errors, [str(e) for e in report.entries])
        self.assertIn(["device", "ip", "192.168.0.10"], self.requests())
        self.assertFalse(changes.exists())  # moved to logs/, so it is not applied again
        self.assertTrue(list((self.folder / "logs").glob("*-hardware-applied.json")))

    def test_a_failed_import_saves_nothing(self):
        self.pulled()
        (self.folder / "software" / "PLC_1" / "tags" / "IO.xml").write_text("<Document/>")
        with self.adapter() as adapter:
            adapter.tia.plc = lambda name=None: _FailingPlc()
            report = adapter.push(self.folder, backup=False)
        self.assertTrue(report.errors)
        self.assertNotIn(["project", "save"], self.requests())
        self.assertEqual(["software/PLC_1/tags/IO.xml"], changed(self.folder)["changed"])  # still to push

    def test_compile_messages_become_log_entries(self):
        self.pulled()
        os.environ["FAKE_COMPILE_ERRORS"] = "2"
        with self.adapter() as adapter:
            report = adapter.compile(self.folder)
        self.assertEqual(2, report.errors)  # the tree levels above the messages are not counted
        first = report.entries[0]
        self.assertEqual(("Tag #x not defined.", "PLC_1 > Program blocks > Motor (FB1)"), (first.text, first.object))
        # TIA counts SCL lines from BEGIN (line 1); src/Motor.scl has BEGIN on line 6, so TIA's 2 is line 7
        self.assertEqual(("software/PLC_1/src/Motor.scl", 7), (first.file, first.line))
        log = report.save(self.folder)
        self.assertEqual(2, json.loads(log.read_text())["errors"])

    def test_push_is_refused_when_verify_finds_errors(self):
        self.pulled()
        source = self.folder / "software" / "PLC_1" / "src" / "Motor.scl"
        source.write_text(source.read_text().replace("BEGIN\n", "BEGIN\n   #nothing := TRUE;\n"))
        start = len(self.requests())
        with self.adapter() as adapter:
            report = adapter.push(self.folder)
        self.assertIn("push refused: verify found 1 errors", report.entries[-1].text)
        self.assertEqual([], [r for r in self.requests()[start:] if r[0] != "file"])  # nothing sent to TIA

    def test_compile_errors_after_the_import_save_nothing(self):
        self.pulled()
        source = self.folder / "software" / "PLC_1" / "src" / "Motor.scl"
        source.write_text(source.read_text().replace("start : Bool;", "start : Bool;\n      stop : Bool;"))
        os.environ["FAKE_COMPILE_ERRORS"] = "1"  # what verify cannot see, TIA's compile does
        start = len(self.requests())
        with self.adapter() as adapter:
            report = adapter.push(self.folder, backup=False)
        self.assertEqual(2, report.errors)
        self.assertIn("push stopped, nothing saved: TIA reports 1 compile errors", report.entries[-1].text)
        steps = [" ".join(r[:2]) for r in self.requests()[start:] if r[0] != "file"]
        self.assertEqual(["project use", "source import", "compile --device", "project close"], steps)
        self.assertEqual(["software/PLC_1/src/Motor.scl"], changed(self.folder)["changed"])  # still to push

    def test_removed_files_are_not_deleted_in_the_project(self):
        self.pulled()
        (self.folder / "software" / "PLC_1" / "src" / "Motor_DB.db").unlink()
        report = SiemensAdapter(None).push(self.folder, dry_run=True)
        self.assertIn("nothing is deleted in the project", report.entries[0].text)


class _FailingPlc:
    class _Tags:
        @staticmethod
        def import_files(*paths, check=True, folder=None):
            return {"imported": [], "failed": [{"file": "IO.xml", "error": "the tag table is not valid"}]}

    tags = _Tags()


class OverTheBridgeTests(unittest.TestCase):
    """The same workflow through HTTP: plcc -> HttpTia -> bridge.server -> stand-in tia.exe."""

    def setUp(self):
        self.here = Path(tempfile.mkdtemp())
        self.token = secrets.token_urlsafe(32)
        self.bridge = Bridge(tia_starter(None, str(self.here / "windows"), command=[sys.executable, FAKE]), self.token, roots=[self.here / "windows"])
        self.server = make_server(self.bridge, port=0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        os.environ["PLC_BRIDGE_TOKEN"] = self.token
        os.environ["PLC_CODING_CREDENTIALS"] = str(self.here / "cfg" / "credentials.json")  # the lease file goes there

    def tearDown(self):
        os.environ.pop("PLC_BRIDGE_TOKEN", None)
        os.environ.pop("PLC_CODING_CREDENTIALS", None)
        self.server.shutdown()
        self.server.server_close()
        self.bridge.close()
        shutil.rmtree(self.here)

    def test_the_editors_layout_pull_verify_push_compile(self):
        from plcc import unified
        folder = self.here / "line1"
        self.assertEqual(0, main(["pull", str(folder), "--project", PROJECT, "--via", self.url]))
        for path in ("tia-project.json", "hardware/S1.json", "commissioning/PLC_1.json",
                     "tia-source/PLC_1/blocks/Motor.scl", "tia-source/PLC_1/types/MotorStatus.udt"):
            self.assertTrue((folder / path).is_file(), path)
        self.assertFalse((folder / "plc-project.json").exists())
        self.assertEqual((self.url, PROJECT), (unified.state(folder)["via"], unified.state(folder)["project"]))
        self.assertEqual(0, main(["verify", str(folder)]))
        source = folder / "tia-source" / "PLC_1" / "blocks" / "Motor.scl"
        source.write_text(source.read_text().replace("BEGIN\n", "BEGIN\n   #nothing := TRUE;\n"))
        self.assertEqual(1, main(["push", str(folder)]))  # refused offline: nothing sent
        source.write_text(source.read_text().replace("   #nothing := TRUE;\n", ""))
        udt = folder / "tia-source" / "PLC_1" / "types" / "MotorStatus.udt"
        udt.write_text(udt.read_text().replace("running : Bool;", "running : Bool;\n      speed : Int;"))
        self.assertEqual(["tia-source/PLC_1/types/MotorStatus.udt"], unified.status(folder)["changed"])
        self.assertEqual(0, main(["push", str(folder), "--dry-run"]))
        self.assertEqual(0, main(["push", str(folder)]))
        self.assertEqual([], unified.status(folder)["changed"])
        self.assertEqual(0, main(["compile", str(folder)]))
        self.assertEqual(6, len(list((folder / ".tia-sync" / "logs").glob("*.json"))))  # pull, verify, refused, plan, push, compile: out of git
        self.assertFalse((folder / "logs").exists())

    def test_legacy_layout_pull_verify_push_compile(self):
        folder = self.here / "line1"
        self.assertEqual(0, main(["pull", str(folder), "--project", PROJECT, "--via", self.url, "--layout", "legacy"]))
        self.assertEqual(self.url, read_manifest(folder)["via"])
        self.assertEqual(0, main(["verify", str(folder)]))
        source = folder / "software" / "PLC_1" / "src" / "MotorStatus.udt"
        source.write_text(source.read_text().replace("running : Bool;", "running : Bool;\n      speed : Int;"))
        self.assertEqual(0, main(["push", str(folder), "--dry-run"]))
        self.assertEqual(0, main(["push", str(folder)]))  # the via recorded at the pull
        self.assertEqual([], changed(folder)["changed"])
        self.assertEqual(0, main(["compile", str(folder)]))
        self.assertEqual(5, len(list((folder / "logs").glob("*.json"))))  # pull, verify, plan, push, compile


if __name__ == "__main__":
    unittest.main()
