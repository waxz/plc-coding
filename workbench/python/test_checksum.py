"""Checksums of projects, and settings that go to one item only; no TIA Portal needed."""
import argparse
import copy
import unittest

import checksum
import tia
import tia_project
import vscode_bridge
import test_multiplc as multi

PROJECT = multi.PROJECT


class ThroughTheBridge(unittest.TestCase):
    setUp = multi.TwoPlcProject.setUp
    requests = multi.TwoPlcProject.requests

    def run_it(self, against=None):
        return vscode_bridge.run(argparse.Namespace(command="checksum", project=PROJECT, against=against), lambda text: None)

    def test_the_pc_computes_it_and_sends_no_source(self):
        found = self.run_it()
        self.assertEqual({"PLC_1", "PLC_2"}, set(found["plcs"]))
        self.assertEqual(64, len(found["checksum"]))
        self.assertIn("block Motor", found["plcs"]["PLC_1"]["objects"])
        self.assertNotIn("FUNCTION_BLOCK", str(found))
        self.assertEqual([], [r for r in self.requests() if r[:2] == ["file", "get"]])
        self.assertEqual([], list((self.here / "windows").glob("checksum-*")))  # nothing is left there
        self.assertEqual([], [r for r in self.requests() if r[:2] == ["project", "save"]])

    def test_the_same_project_has_the_same_checksum(self):
        result = self.run_it(PROJECT)
        self.assertTrue(result["identical"], result)
        self.assertEqual(1, len(set(result["checksums"])))

    def test_a_setting_goes_to_one_item(self):
        with tia.session(PROJECT) as session:
            rows = [{"item": "DI_1", "name": "Comment", "writable": True}, {"item": "DI_2", "name": "Comment", "writable": True}]
            run, sent = session.run, []
            session.run = lambda *words, **k: (sent.append(words), rows)[1] if words[:2] == ("device", "attribute") else sent.append(words)
            with self.assertRaisesRegex(tia.TiaError, "2 items have it"):
                session.set_setting("Comment", "x", device="PLC_1")
            session.set_setting("Comment", "x", "DI_2", "PLC_1")
            self.assertEqual(("device", "setting", "DI_2", "Comment", "x", "--device", "PLC_1"), sent[-1])
            session.run = run

    def test_an_old_tia_exe_is_named(self):
        with tia.session(PROJECT) as session:
            def old(*words, **options):
                raise tia.TiaError("device add|plug|ip|attribute", 2)
            run, session.run = session.run, old
            with self.assertRaisesRegex(tia.OldTool, "update it"):
                session.set_setting("Comment", "x", "DI_2", "PLC_1")
            session.run = run


class Compare(unittest.TestCase):
    def setUp(self):
        plc = {"checksum": "1", "unread": {}, "objects": {"block A": "a", "block B": "b", "settings CPU": "s"}}
        self.a = {"checksum": "x", "plcs": {"P": plc}}
        self.b = copy.deepcopy(self.a)

    def test_it_names_what_differs(self):
        self.b["plcs"]["P"]["objects"].update({"block B": "other", "block C": "c"})
        result = checksum.compare(self.a, self.b)
        self.assertFalse(result["identical"])
        self.assertEqual((["block B"], ["block C"]), (result["plcs"]["P"]["different"], result["plcs"]["P"]["only_in_second"]))

    def test_what_could_not_be_read_is_never_called_identical(self):
        del self.a["plcs"]["P"]["objects"]["block A"]
        self.a["plcs"]["P"]["unread"]["A"] = "not compiled"
        result = checksum.compare(self.a, self.b)
        self.assertFalse(result["identical"])
        self.assertTrue(result["same_as_far_as_read"])
        self.assertEqual(1, result["unread"])

    def test_a_missing_plc_differs(self):
        self.b["plcs"] = {}
        self.assertFalse(checksum.compare(self.a, self.b)["same_as_far_as_read"])


class Build(unittest.TestCase):
    setUp = multi.TwoPlcProject.setUp
    requests = multi.TwoPlcProject.requests
    pull = multi.TwoPlcProject.pull

    def test_settings_reach_their_own_item_or_are_reported(self):
        import json
        tia_project.capture(PROJECT, self.root)
        self.pull()
        file = self.root / "hardware" / "S1.json"
        hardware = json.loads(file.read_text())
        hardware["settings"]["OPC UA_1"]["OpcUaServer"] = "True"
        hardware["settings"]["Gone_1"] = {"Name": "Gone_1"}
        file.write_text(json.dumps(hardware))
        start = len(self.requests())
        built = tia_project.build(self.root, self.here / "built")
        sent = [r for r in self.requests()[start:] if r[:2] == ["device", "setting"]]
        self.assertEqual({"OPC UA_1"}, {r[2] for r in sent})
        self.assertTrue(any("no Gone_1" in f["message"] for f in built["findings"]), built["findings"])


if __name__ == "__main__":
    unittest.main()
