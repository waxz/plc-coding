"""Blocks are OBs, FBs or FCs: code outside one, an OB that TIA refuses, a program without OB1. Measured with TIA V21."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "softplc"))
from sclang import analyse, organization  # noqa: E402
from sclang.parser import parse  # noqa: E402
from sclang.writes import mark_optimized  # noqa: E402
from softplc import compile as compiler  # noqa: E402
from softplc import program  # noqa: E402
from softplc.cpu import Cpu  # noqa: E402

ATTRIBUTE = "{ S7_Optimized_Access := 'TRUE' }\n"


def ob(name="Main", attribute=ATTRIBUTE, variables="", body=";"):
    return f'ORGANIZATION_BLOCK "{name}"\n{attribute}{variables}BEGIN\n   {body}\nEND_ORGANIZATION_BLOCK\n'


def bytes_(count):
    return f"VAR_TEMP\n   a : Array[0..{count - 1}] of Byte;\nEND_VAR\n"


def said(text):
    return [(f["line"], f["message"]) for f in analyse(text) if f["severity"] == "error"]


class Blocks(unittest.TestCase):
    def test_code_outside_a_block(self):
        found = said('IF "a" THEN\n   "b" := 1;\nEND_IF;\n')
        self.assertEqual([line for line, _ in found], [1])
        self.assertIn("outside a block", found[0][1])
        between = said(ob() + '"b" := 1;\n"c" := 2;\n' + ob("Other"))
        self.assertEqual([line for line, m in between if "outside a block" in m], [6])
        self.assertEqual(said("// only a comment\n" + ob() + ";\n" + ob("Other")), [])

    def test_a_standard_ob_needs_20_bytes(self):
        for text, refused in ((ob(), False), (ob(attribute=""), True), (ob(attribute="", variables=bytes_(18)), True),
                              (ob(attribute="{ S7_Optimized_Access := 'FALSE' }\n"), True), (ob(attribute="", variables=bytes_(20)), False)):
            self.assertEqual(any("TIA refuses the OB" in m for _, m in said(text)), refused, text)

    def test_the_attribute_is_the_blocks_own(self):
        text = 'FUNCTION "A" : Void\nBEGIN\n;\nEND_FUNCTION\n' + ob()
        blocks = parse(text)
        mark_optimized(blocks, text)
        self.assertEqual([b.optimized for b in blocks], [None, True])

    def test_the_name_is_the_number(self):
        numbers = [organization.number(parse(ob(name))[0]) for name in ("Main", "Startup", "Cyclic interrupt", "OB100")]
        self.assertEqual(numbers, [1, 100, 30, None])

    def test_no_ob1(self):
        with tempfile.TemporaryDirectory() as folder:
            code = Path(folder, "A.scl")
            code.write_text(f'FUNCTION "A" : Void\n{ATTRIBUTE}BEGIN\n   ;\nEND_FUNCTION\n', encoding="utf-8")
            missing = lambda: [f for f in compiler.check(folder) if "no OB1" in f["message"]]  # noqa: E731
            self.assertEqual([(f["file"], f["severity"]) for f in missing()], [(str(code), "warning")])
            Path(folder, "Startup.scl").write_text(ob("Startup"), encoding="utf-8")
            self.assertEqual(len(missing()), 1)  # it runs once, then nothing
            Path(folder, "Main.scl").write_text(ob(body='"A"();'), encoding="utf-8")
            self.assertEqual(missing(), [])

    def test_the_simulation_runs_each_when_tia_would(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "Count.db").write_text(f'DATA_BLOCK "Count"\n{ATTRIBUTE}VAR\n   once, cycle, timed : Int;\nEND_VAR\nBEGIN\nEND_DATA_BLOCK\n', encoding="utf-8")
            for name, member in (("Main", "cycle"), ("Startup", "once"), ("Cyclic interrupt", "timed")):
                Path(folder, f"{name}.scl").write_text(ob(name, body=f'"Count".{member} := "Count".{member} + 1;'), encoding="utf-8")
            cpu = Cpu(program.load(folder)).start()
            cpu.advance(1.0)
            self.assertEqual(cpu.read('"Count".once'), 1)
            self.assertGreaterEqual(cpu.read('"Count".cycle'), 99)
            self.assertIn(cpu.read('"Count".timed'), (9, 10, 11))


if __name__ == "__main__":
    unittest.main()
