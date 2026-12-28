"""Extract, pull and build of a TIA project with two PLCs, against the stand-in for tia.exe through the bridge."""
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

import project_sync
import tia
import tia_project
import test_editor_bridge as editor  # the module: its own tests are not run again here

PROJECT = r"C:\Projects\Line1\Line1.ap21"
sys.path.append(str(Path(__file__).resolve().parents[2] / "softplc"))


class TwoPlcProject(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.dict(os.environ, {"FAKE_PLCS": "2"})  # before the bridge starts the stand-in
        patch.start()
        self.addCleanup(patch.stop)
        editor.EditorBridgeTests.setUp(self)
        self.addCleanup(editor.EditorBridgeTests.tearDown, self)
        self.root = self.here / "folder"
        self.root.mkdir()

    requests = editor.EditorBridgeTests.requests

    def read(self, name):
        return json.loads((self.root / name).read_text(encoding="utf-8"))

    def pull(self):
        with tia.session(PROJECT) as session:
            return project_sync.pull_all(session, self.root, lambda text: None)

    def test_extract_describes_every_plc(self):
        summary = tia_project.capture(PROJECT, self.root)
        self.assertEqual(["PLC_1", "PLC_2"], summary["plcs"])
        config = tia_project.load(self.root)
        self.assertNotIn("plc", config)
        self.assertEqual(["192.168.0.1", "192.168.0.2"], [p["address"] for p in config["plcs"]])
        self.assertEqual(["hardware/S1.json", "hardware/S2.json"], [p["hardware"] for p in config["plcs"]])
        model = self.read("plc-project.json")
        self.assertEqual([("PLC_1", "192.168.0.1"), ("PLC_2", "192.168.0.2")],
                         [(p["folder"], p["bridge"]["address"]) for p in model["plcs"]])

    def test_pull_fills_a_folder_per_plc(self):
        report = self.pull()
        self.assertEqual([], report["conflicts"])
        for plc in ("PLC_1", "PLC_2"):
            self.assertTrue((self.root / "tia-source" / plc / "blocks" / "Motor.scl").is_file())
        self.assertEqual(["PLC_1", "PLC_2"], project_sync.Folder(self.root).devices())
        with tia.session(PROJECT) as session, self.assertRaisesRegex(ValueError, "set tiaScl.device"):
            project_sync.compare(session, self.root, None, lambda text: None)

    def test_build_makes_both_plcs_in_one_project(self):
        tia_project.capture(PROJECT, self.root)
        self.pull()
        start = len(self.requests())
        built = tia_project.build(self.root, self.here / "built")
        self.assertEqual(0, built["errors"], built["findings"])
        steps = [r for r in self.requests()[start:] if r[0] != "file"]
        self.assertEqual(1, sum(r[:2] == ["project", "new"] for r in steps))
        self.assertEqual(2, sum(r[:2] == ["device", "add"] for r in steps))
        self.assertEqual(1, sum(r[:2] == ["project", "save"] for r in steps))

    def test_nothing_is_made_when_a_plc_has_no_sources(self):
        tia_project.capture(PROJECT, self.root)
        (self.root / "tia-source" / "PLC_1").mkdir(parents=True)
        start = len(self.requests())
        with self.assertRaisesRegex(ValueError, "no sources in .*PLC_2"):
            tia_project.build(self.root, self.here / "built")
        self.assertEqual([], [r for r in self.requests()[start:] if r[:2] == ["project", "new"]])

    def test_settings_are_per_plc(self):
        tia_project.capture(PROJECT, self.root)
        with self.assertRaisesRegex(ValueError, "choose one"):
            tia_project.pull_settings(PROJECT, self.root)
        self.assertEqual("PLC_2", tia_project.pull_settings(PROJECT, self.root, "PLC_2")["plc"])
        self.assertTrue(tia_project.push_settings(PROJECT, self.root, "PLC_2")["unchanged"])

    def test_numbers_are_kept_and_reach_softplc(self):
        from softplc import program
        tia_project.capture(PROJECT, self.root)
        self.pull()
        tia_project.keep_numbers(self.root, {"Motor": 7}, "PLC_2")
        self.assertEqual([1, 7], [p["blocks"]["Motor"] for p in tia_project.load(self.root)["plcs"]])
        self.assertEqual(7, program.settings_of(self.root / "tia-source" / "PLC_2")["numbers"]["Motor"])


class RoundTrip(unittest.TestCase):
    def test_two_plcs_pull_build_pull(self):
        with mock.patch.dict(os.environ, {"FAKE_PLCS": "2"}):
            editor.EditorBridgeTests.setUp(self)
            try:
                result = tia_project.round_trip(PROJECT, self.here / "rt")
                self.assertEqual([], result["differences"])
                self.assertTrue((self.here / "rt" / "b" / "tia-source" / "PLC_2").is_dir())
            finally:
                editor.EditorBridgeTests.tearDown(self)


if __name__ == "__main__":
    unittest.main()
