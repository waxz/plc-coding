"""What an editor watches in a source (sclang/online.py), on the soft PLC's example folder."""
import unittest
from pathlib import Path

from sclang import online
from sclang.project import Workspace

ROOT = Path(__file__).resolve().parents[2] / "examples" / "motor"


class Online(unittest.TestCase):
    def setUp(self):
        self.workspace = Workspace([ROOT])

    def source(self, name, text=None, instance=None):
        path = ROOT / "src" / name
        text = path.read_text(encoding="utf-8-sig") if text is None else text
        return online.monitor_source(self.workspace, path, text, instance)

    def test_a_function_block_is_read_through_its_instance(self):
        plan = self.source("Motor.scl")
        self.assertEqual(plan["instances"], ['"Motor_DB"'])
        self.assertIn('"Motor_DB"."running"', [i["name"] for i in plan["items"]])
        self.assertIn(["VAR", '"Motor_DB"."stop"'], [c["tree"] for c in plan["conditions"]])

    def test_data_blocks_and_tags(self):
        names = [i["name"] for i in self.source("Cycle.scl")["items"]]
        for name in ('"Cmd"."start"', '"StartButton"', '"Status"."lamp"'):
            self.assertIn(name, names)

    def test_a_condition_of_several_parts(self):
        text = 'ORGANIZATION_BLOCK "T" { S7_Optimized_Access := \'TRUE\' }\nBEGIN\n IF NOT "Cmd".stop AND ("Cmd".setpoint > 10) THEN\n END_IF;\nEND_ORGANIZATION_BLOCK\n'
        tree = self.source("T.scl", text)["conditions"][0]["tree"]
        self.assertEqual(tree, ["AND", ["NOT", ["VAR", '"Cmd"."stop"']], [">", ["VAR", '"Cmd"."setpoint"'], ["LIT", 10.0]]])

    def test_temporaries_and_calls_are_left_out(self):
        text = 'FUNCTION "F" : Void\nVAR_TEMP\n t : Int;\nEND_VAR\nBEGIN\n #t := ABS(#t);\n IF #t > 1 THEN END_IF;\nEND_FUNCTION\n'
        plan = self.source("F.scl", text)
        self.assertEqual((plan["items"], plan["conditions"]), ([], []))

    def test_the_ladder_block(self):
        path = ROOT / "blocks" / "Lamp.xml"
        plan = online.monitor_ladder(self.workspace, path, path.read_bytes())
        self.assertEqual(plan["operands"]['"Status".lamp'], {"name": '"Status"."lamp"', "type": "Bool"})


if __name__ == "__main__":
    unittest.main()
