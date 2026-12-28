"""Instances: what is deployed and loaded, and STOP and back without losing values."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from softplc import instance, program
from softplc.cpu import Cpu
from softplc.values import Unsupported

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "bridge-test"


class Instances(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        for name in ("PLC_1", "PLC_2"):
            shutil.copytree(EXAMPLE, self.root / "tia-source" / name)

    def state(self, name="PLC_1"):
        return next(p for p in instance.status(self.root)["plcs"] if p["name"] == name)

    def test_one_instance_per_plc_with_its_own_port(self):
        self.assertEqual([("PLC_1", 4841), ("PLC_2", 4842)], [(p["name"], p["port"]) for p in instance.plcs(self.root)])
        self.assertEqual(["bridge-test"], [p["name"] for p in instance.plcs(EXAMPLE)])
        with self.assertRaisesRegex(Unsupported, "say which PLC"):
            instance.deploy(self.root)

    def test_deploy_then_load(self):
        with self.assertRaisesRegex(Unsupported, "deploy first"):
            instance.load(self.root, "PLC_1")
        instance.deploy(self.root, "PLC_1")
        self.assertTrue(self.state()["pending"])
        loaded = Path(instance.load(self.root, "PLC_1")["path"])
        self.assertEqual((False, False), (self.state()["pending"], self.state()["changed"]))
        self.assertFalse(self.state("PLC_2")["loaded"])

        source = self.root / "tia-source" / "PLC_1" / "src" / "Cycle.scl"
        source.write_text(source.read_text(encoding="utf-8") + "\n// edited\n", encoding="utf-8")
        self.assertTrue(self.state()["changed"])
        self.assertNotIn("// edited", (next(loaded.rglob("Cycle.scl"))).read_text(encoding="utf-8"))
        instance.deploy(self.root, "PLC_1")
        self.assertEqual((True, False), (self.state()["pending"], self.state()["changed"]))

        cpu = Cpu(program.load(loaded))  # the snapshot runs, and is no second copy of the project's sources
        cpu.start()
        cpu.cycle()
        self.assertEqual("RUN", cpu.state, cpu.reason)
        self.assertEqual([], program.load(self.root / "tia-source" / "PLC_1").problems)

    def test_what_does_not_compile_is_not_deployed(self):
        (self.root / "tia-source" / "PLC_1" / "src" / "Cycle.scl").write_text("nonsense (", encoding="utf-8")
        with self.assertRaisesRegex(Unsupported, "not compiled"):
            instance.deploy(self.root, "PLC_1")
        self.assertFalse(self.state()["deployed"])

    def test_a_plc_folder_keeps_the_projects_numbers_and_settings(self):
        (self.root / "tia-project.json").write_text(json.dumps({"project": "p", "sources": "tia-source",
                                                             "plc": {"name": "PLC_1"}, "blocks": {"Cycle": 30}}))
        (self.root / "softplc.json").write_text('{"cycle_ms": 25}')
        for folder in (self.root / "tia-source" / "PLC_1", instance.store(self.root, "PLC_1") / "loaded"):
            if "loaded" in folder.parts:
                instance.deploy(self.root, "PLC_1")
                instance.load(self.root, "PLC_1")
            settings = program.settings_of(folder)
            self.assertEqual((25, 30), (settings["cycle_ms"], settings["numbers"]["Cycle"]), folder)

    def test_stop_keeps_values(self):
        cpu = Cpu(program.load(self.root / "tia-source" / "PLC_1"))
        cpu.start()
        db = cpu.dbs["CMD"]
        cpu.stop("by the user")
        cpu.cycle()
        cpu.resume()
        self.assertEqual("RUN", cpu.state)
        self.assertIs(db, cpu.dbs["CMD"])


if __name__ == "__main__":
    unittest.main()
