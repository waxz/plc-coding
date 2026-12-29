"""Thirty single mistakes in a small project, each checked with the audit. Records what is caught and,
for what is not, why: a change in either direction shows up here.

    python -m unittest test_faults
"""
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from sclang.audit import audit

SRC = Path(__file__).resolve().parents[2] / "examples"
SAMPLES = Path(__file__).resolve().parents[1] / "samples" / "motor-source"
base = {
 "Motor.scl": (SAMPLES / "Motor.scl").read_text(encoding="utf-8"),
 "Types.udt": (SAMPLES / "Types.udt").read_text(encoding="utf-8"),
 "Motor_DB.db": (SAMPLES / "Motor_DB.db").read_text(encoding="utf-8"),
 "IO.xml": (SRC / "monitor/tags/IO.xml").read_text(encoding="utf-8"),
 "Scale.scl": '''FUNCTION "Scale" : Real
{ S7_Optimized_Access := 'TRUE' }
VERSION : 0.1
   VAR_INPUT
      raw : Int;
      gain : Real;
   END_VAR
BEGIN
   #Scale := INT_TO_REAL(#raw) * #gain;
END_FUNCTION
''',
 "Main.scl": '''FUNCTION_BLOCK "Main"
{ S7_Optimized_Access := 'TRUE' }
VERSION : 0.1
   VAR
      m : "Motor";
      t : TON;
      speed : Real;
      n : Int;
      flag : Bool;
   END_VAR
   VAR_TEMP
      i : Int;
   END_VAR
BEGIN
   #m(start := "Start", stop := FALSE);
   #t(IN := #m.status.running, PT := T#2s);
   "Lamp" := #t.Q;
   #speed := "Scale"(raw := "SpeedSetpoint", gain := 0.5);
   FOR #i := 1 TO 3 DO
      #n := #n + #i;
   END_FOR;
   #flag := #n > 10;
END_FUNCTION_BLOCK
''',
}
TAG = ('      <SW.Tags.PlcTag ID="{id}" CompositionName="Tags">\n        <AttributeList><DataTypeName>{t}</DataTypeName>'
       '<LogicalAddress>{a}</LogicalAddress><Name>{n}</Name></AttributeList>\n      </SW.Tags.PlcTag>\n')


def addtag(xml, t, a, n): return xml.replace("    </ObjectList>", TAG.format(id=99, t=t, a=a, n=n) + "    </ObjectList>")
M = lambda old, new: ("Main.scl", lambda s: s.replace(old, new, 1))
cases = [
 ("syntax: missing ;", "syntax", M("#n := #n + #i;", "#n := #n + #i")),
 ("syntax: END_IF missing", "syntax", ("Motor.scl", lambda s: s.replace("   END_IF;\n", "", 1))),
 ("syntax: END_REGION missing", "syntax", M("BEGIN\n", "BEGIN\n   REGION start\n")),
 ("name: undeclared #local", "name", M("#flag := #n > 10;", "#flagg := #n > 10;")),
 ("name: unknown global tag", "name", M('"Lamp" := #t.Q;', '"Lampe" := #t.Q;')),
 ("name: local without #", "name", M("#flag := #n > 10;", "flag := #n > 10;")),
 ("name: duplicate declaration", "definition", M("      flag : Bool;\n", "      flag : Bool;\n      flag : Int;\n")),
 ("name: unknown UDT member", "name", ("Motor.scl", lambda s: s.replace("#status.starts := #status.starts + 1", "#status.start := #status.starts + 1", 1))),
 ("name: unknown data type", "definition", M("speed : Real;", "speed : \"NoSuchType\";")),
 ("call: unknown function", "call", M('"Scale"(raw', '"Scal"(raw')),
 ("call: wrong own FC parameter", "call", M("gain := 0.5", "gian := 0.5")),
 ("call: missing own FC parameter", "call", M(', gain := 0.5', '')),
 ("call: wrong TON parameter", "call", M("PT := T#2s", "PTT := T#2s")),
 ("call: wrong FB parameter", "call", M("stop := FALSE", "halt := FALSE")),
 ("type: Bool := Int", "type", M("#flag := #n > 10;", "#flag := #n;")),
 ("type: Int := Real", "type", M("#n := #n + #i;", "#n := #speed;")),
 ("type: Time to Int param", "type", M("PT := T#2s", "PT := 5")),
 ("type: wrong param type own FC", "type", M('raw := "SpeedSetpoint"', 'raw := T#1s')),
 ("rule: write to VAR_INPUT", "rule", ("Motor.scl", lambda s: s.replace("#lastStart := #start;", "#start := FALSE;\n   #lastStart := #start;", 1))),
 ("rule: EXIT outside loop", "rule", M("#flag := #n > 10;", "#flag := #n > 10;\n   EXIT;")),
 ("rule: write to an input tag %I", "rule", M('"Lamp" := #t.Q;', '"Lamp" := #t.Q;\n   "Sensor" := TRUE;')),
 ("rule: output written in two places", "rule", M('#flag := #n > 10;', '#flag := #n > 10;\n   "Lamp" := FALSE;')),
 ("tag: address overlap MW10/MD8", "address", ("IO.xml", lambda s: addtag(s, "Int", "%MW10", "Extra"))),
 ("tag: bit inside a word M3.1 / MW2", "address", ("IO.xml", lambda s: addtag(s, "Bool", "%M3.1", "Extra"))),
 ("tag: type wider than address", "address", ("IO.xml", lambda s: addtag(s, "DInt", "%MW20", "Extra"))),
 ("tag: invalid bit %M0.8", "address", ("IO.xml", lambda s: addtag(s, "Bool", "%M0.8", "Extra"))),
 ("tag: duplicate name", "definition", ("IO.xml", lambda s: addtag(s, "Bool", "%M30.0", "Lamp"))),
 ("tag: same name as a block", "definition", ("IO.xml", lambda s: addtag(s, "Bool", "%M30.0", "Motor"))),
 ("db: absolute access into optimized DB", "address", M('"Lamp" := #t.Q;', '"Lamp" := %DB1.DBX0.0;')),
 ("db: instance DB of missing FB", "definition", ("Motor_DB.db", lambda s: s.replace('"Motor"\nBEGIN', '"Motorr"\nBEGIN'))),
]

# Not caught, on purpose or until TIA has answered:
NOT_CAUGHT = {
    "syntax: missing ;": "only before END_FOR; whether TIA accepts that was not measured",
    "type: Time to Int param": "PT := 5: whether TIA accepts an integer for a Time was not measured",
    "rule: output written in two places": "the second write is a constant FALSE in the same block: a reset",
    "db: absolute access into optimized DB": "%DB1: the number of a DB is not in its .db source",
}


class FaultTests(unittest.TestCase):
    def findings(self, change=None):
        root = Path(tempfile.mkdtemp())
        try:
            for name, text in base.items():
                (root / name).write_text(text, encoding="utf-8")
            if change:
                name, edit = change
                new = edit(base[name])
                self.assertNotEqual(new, base[name])
                (root / name).write_text(new, encoding="utf-8")
            return {f"{Path(f['file']).name}:{f['line']}: {f['message']}" for f in audit([root])["findings"]}
        finally:
            shutil.rmtree(root)

    def test_int_from_real_is_a_warning_not_an_error(self):
        # TIA converts implicitly with the IEC check off, as these sources are (measured): so a warning only
        change = dict((n, c) for n, _, c in cases)["type: Int := Real"]
        found = self.findings(change) - self.findings()
        self.assertTrue(found and all("fraction is lost" in f for f in found), found)

    def test_each_fault(self):
        clean = self.findings()
        self.assertEqual(1, len(clean), clean)  # the tag "Counter" works only in quotes
        for name, group, change in cases:
            with self.subTest(name):
                caught = bool(self.findings(change) - clean)
                self.assertEqual(name not in NOT_CAUGHT, caught, NOT_CAUGHT.get(name, "expected to be caught"))


if __name__ == "__main__":
    unittest.main()
