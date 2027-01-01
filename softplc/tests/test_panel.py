"""What the editor's panel is made of: transfer areas between PLCs, status, and where a fault happened."""
import json
import tempfile
import unittest
from pathlib import Path

from softplc import cpp, program, script, status
from softplc.cpu import Cpu
from softplc.exchange import Exchange, read_config
from softplc.native import NativeCpu
from softplc.values import Unsupported

SENDER = '''ORGANIZATION_BLOCK "Main"
BEGIN
    "Out" := "Out" + 1;
END_ORGANIZATION_BLOCK
'''
FAULTY = '''DATA_BLOCK "Data"
VAR
    a : Array[0..3] of Int;
    i : Int;
END_VAR
BEGIN
END_DATA_BLOCK

ORGANIZATION_BLOCK "Main"
BEGIN
    "Data".i := "Data".i + 1;
    "Data".a["Data".i] := 1;
END_ORGANIZATION_BLOCK
'''

try:
    cpp.compiler()
    HAVE = True
except Unsupported:
    HAVE = False


def project(folder, name, source, tags=()):
    made = Path(folder) / name
    (made / "tags").mkdir(parents=True)
    (made / "Main.scl").write_text(source, encoding="utf-8")
    if tags:
        rows = "".join(f'<SW.Tags.PlcTag ID="{n}" CompositionName="Tags"><AttributeList><DataTypeName>{kind}</DataTypeName>'
                       f"<LogicalAddress>{address}</LogicalAddress><Name>{tag}</Name></AttributeList></SW.Tags.PlcTag>"
                       for n, (tag, kind, address) in enumerate(tags, 1))
        (made / "tags" / "Default.xml").write_text(
            '<?xml version="1.0" encoding="utf-8"?><Document><SW.Tags.PlcTagTable ID="0"><AttributeList><Name>Default</Name>'
            f"</AttributeList><ObjectList>{rows}</ObjectList></SW.Tags.PlcTagTable></Document>", encoding="utf-8")
    return made


class Transfers(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.config = Path(self.folder.name) / "softplc-io.json"
        self.config.write_text(json.dumps({"transfers": [{"from": "Line 1 %Q100", "to": "two %I20", "bytes": 2}]}), encoding="utf-8")

    def test_outputs_of_one_are_inputs_of_the_other(self):
        tags = [("Out", "Int", "%QW100")]
        one = project(self.folder.name, "one", SENDER, tags)
        two = project(self.folder.name, "two", 'ORGANIZATION_BLOCK "Main"\nBEGIN\n    ;\nEND_ORGANIZATION_BLOCK\n')
        sender, taker, said = Cpu(program.load(one)).start(), Cpu(program.load(two)).start(), []
        out = Exchange(sender, self.config, "line 1", say=said.append)
        into = Exchange(taker, self.config, "two", say=said.append)
        try:
            into.before_cycle()
            self.assertEqual(b"\0\0", bytes(taker.inputs[20:22]))
            self.assertIn("IO missing", said[-1])
            for _ in range(3):
                sender.cycle()
                out.after_cycle()
            into.before_cycle()
            self.assertEqual(3, int.from_bytes(taker.inputs[20:22], "big"))
            self.assertIn("IO ok", said[-1])
            sender.stop("by the test")  # as an IO device whose CPU is in STOP: zeros
            out.after_cycle()
            into.before_cycle()
            self.assertEqual(b"\0\0", bytes(taker.inputs[20:22]))
            self.assertEqual([{"plc": "Line 1", "there": True}], into.status()["partners"])
        finally:
            out.stop()
            into.stop()

    def test_a_wrong_file_is_said(self):
        for wrong in ('{"transfers": [{"from": "a %I0", "to": "b %I0", "bytes": 1}]}', '{"transfers": [{"from": "a %Q0"}]}', "not json"):
            self.config.write_text(wrong, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "softplc-io.json"):
                read_config(self.config)


class Faults(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.project = project(self.folder.name, "faulty", FAULTY)

    def test_sizes(self):
        found = status.sizes(Cpu(program.load(self.project)).start())
        self.assertEqual((10, 0, None), (found["data_bytes"], found["data_unknown"], found["data_limit"]))
        self.assertGreater(status.process_bytes(), 1024 * 1024)

    @unittest.skipUnless(HAVE, "no C++ compiler")
    def test_the_compiled_program_says_where(self):
        cpu = NativeCpu(program.load(self.project)).start()
        cpu.advance(0.1)
        self.assertEqual("STOP", cpu.state)
        report = cpu.sanitizer.findings()
        found = next(iter(cpu.sanitizer.found.values()))
        self.assertEqual(("index", "Main", 12), (found["kind"], found["block"], found["line"]), report)
        self.assertTrue(found["file"].endswith("Main.scl"))

    @unittest.skipUnless(HAVE, "no C++ compiler")
    def test_a_compiled_test_says_where(self):
        cpu = Cpu(program.load(self.project))
        found = cpp.test(cpu, [("t.txt", 'wait 0.1\nexpect "Data".i == 0\n')])[0]
        self.assertFalse(found["passed"])
        self.assertEqual([("index", 12)], [(r["kind"], r["line"]) for r in found["reports"]], found)
        python = Cpu(program.load(self.project), sanitize=True).start()
        script.run(python, "wait 0.1\n")
        self.assertIn(("index", 12), [(r["kind"], r["line"]) for r in python.sanitizer.found.values()])


if __name__ == "__main__":
    unittest.main()
