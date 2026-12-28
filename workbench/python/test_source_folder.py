"""The project's source folder and runner: changing them keeps the sync record whole."""
import json
import tempfile
import unittest
from pathlib import Path

import project_sync
from sclang import plcs

BLOCK = 'FUNCTION "F" : Void\nBEGIN\nEND_FUNCTION\n'


class SourceFolder(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()

    def pulled(self):
        relative = "tia-source/PLC_1/blocks/F.scl"
        for path in (self.root / relative, self.root / ".tia-sync" / "base" / relative):
            project_sync.write(path, BLOCK)
        folder = project_sync.Folder(self.root)
        folder.manifest = {"device": "PLC_1", "objects": {relative: {"name": "F", "kind": "block"}}}
        folder.save()
        (self.root / "tia-project.json").write_text(json.dumps({"sources": "tia-source", "plc": {"name": "PLC_1"}}))

    def test_moving_keeps_the_record_so_nothing_looks_changed_or_deleted(self):
        self.pulled()
        report = project_sync.move_source(self.root, "plc/src")
        self.assertTrue(report["moved"])
        folder = project_sync.Folder(self.root)
        self.assertEqual("plc/src", folder.source)
        self.assertEqual(["plc/src/PLC_1/blocks/F.scl"], list(folder.manifest["objects"]))
        self.assertEqual(([], []), (folder.changed(), folder.deleted()))
        self.assertEqual("plc/src", json.loads((self.root / "tia-project.json").read_text())["sources"])
        (self.root / "plc/src/PLC_1/blocks/F.scl").write_text(BLOCK + "// more\n")
        self.assertEqual(["plc/src/PLC_1/blocks/F.scl"], folder.changed())
        self.assertEqual("PLC_1", folder.plc_of("plc/src/PLC_1/blocks/F.scl"))

    def test_an_existing_folder_is_used_and_nothing_is_moved(self):
        self.pulled()
        (self.root / "other").mkdir()
        self.assertFalse(project_sync.move_source(self.root, "other")["moved"])
        self.assertTrue((self.root / "tia-source/PLC_1/blocks/F.scl").is_file())
        self.assertEqual([], project_sync.Folder(self.root).deleted())  # the old entries are not deletions

    def test_folders_outside_or_inside_the_old_one_are_refused(self):
        self.pulled()
        for wrong in ("..", "../x", "/", "c:/x", ".tia-sync", "tia-source/inner"):
            with self.assertRaises(ValueError, msg=wrong):
                project_sync.move_source(self.root, wrong)
        self.assertTrue((self.root / "tia-source").is_dir())

    def test_the_runner_is_kept_in_the_project_file(self):
        self.assertFalse(plcs.set_runner(self.root, "bridge"))  # no PLC known yet: no file
        (self.root / "tia-source/PLC_1").mkdir(parents=True)
        self.assertTrue(plcs.set_runner(self.root, "bridge"))
        self.assertEqual("bridge", plcs.read(self.root)["runner"])
        with self.assertRaises(ValueError):
            plcs.set_runner(self.root, "cloud")


if __name__ == "__main__":
    unittest.main()
