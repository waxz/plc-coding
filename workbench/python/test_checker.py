"""Offline checks of addresses, LAD/FBD networks and writes across blocks. Runs anywhere, without TIA.

    python -m unittest test_checker
"""
import io
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from sclang import addresses, ladder
from sclang.audit import audit
from sclang.lsp import Server
from sclang.project import Workspace

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"
CONVEYOR = (EXAMPLES / "conveyor" / "blocks" / "Conveyor.xml").read_text(encoding="utf-8")
TAGS = (EXAMPLES / "monitor" / "tags" / "IO.xml").read_text(encoding="utf-8")
SCALE = '''FUNCTION "Scale" : Real
{ S7_Optimized_Access := 'TRUE' }
VERSION : 0.1
   VAR_INPUT
      raw : Int;
      gain : Real;
   END_VAR
BEGIN
   #Scale := INT_TO_REAL(#raw) * #gain;
END_FUNCTION
'''
TAG = ('      <SW.Tags.PlcTag ID="99" CompositionName="Tags">\n        <AttributeList><DataTypeName>{t}</DataTypeName>'
       '<LogicalAddress>{a}</LogicalAddress><Name>{n}</Name></AttributeList>\n      </SW.Tags.PlcTag>\n')


def with_tag(xml, type_name, address, name):
    return xml.replace("    </ObjectList>", TAG.format(t=type_name, a=address, n=name) + "    </ObjectList>")


def messages(found):
    return [f["message"] for f in found]


class AddressTests(unittest.TestCase):
    def test_widths_and_bits(self):
        self.assertEqual(addresses.Address("M", 0, 80, 16), addresses.read("%MW10")[0])
        self.assertEqual(addresses.Address("I", 0, 3, 1), addresses.read("%I0.3")[0])
        self.assertEqual(addresses.Address("DB", 5, 17, 1), addresses.read("%DB5.DBX2.1")[0])
        self.assertTrue(addresses.read("%IW256:P")[0].peripheral)
        self.assertEqual((None, None), addresses.read('"Symbol"'))

    def test_malformed(self):
        for text in ("%M0.8", "%M0", "%MW10.1", "%Z1"):
            self.assertIsNotNone(addresses.read(text)[1], text)

    def test_overlap(self):
        word, double = addresses.read("%MW10")[0], addresses.read("%MD8")[0]
        self.assertTrue(word.overlaps(double))
        self.assertFalse(word.overlaps(addresses.read("%MW12")[0]))
        self.assertFalse(addresses.read("%IW0")[0].overlaps(addresses.read("%IW0:P")[0]))

    def test_data_type_must_fit(self):
        self.assertIsNone(addresses.fits("Int", addresses.read("%MW2")[0]))
        self.assertIn("32 bits", addresses.fits("DInt", addresses.read("%MW20")[0]))
        self.assertIn("a bit", addresses.fits("Bool", addresses.read("%MB1")[0]))
        self.assertIsNone(addresses.fits('"MyType"', addresses.read("%MW2")[0]))  # not judged

    def test_tag_table(self):
        self.assertEqual([], addresses.table_findings(TAGS.encode()))
        bad = with_tag(TAGS, "DInt", "%MW20", "Wide")
        found = addresses.table_findings(bad.encode())
        self.assertEqual(1, len(found))
        self.assertIn('"Wide" (%MW20): DInt is 32 bits wide', found[0]["message"])
        self.assertGreater(found[0]["line"], 20)


class LadderReadTests(unittest.TestCase):
    def setUp(self):
        self.block = ladder.read(CONVEYOR.encode())[0]

    def test_interface_and_networks(self):
        self.assertEqual(("FB", "Conveyor", "LAD", 2, True), (self.block.kind, self.block.name, self.block.language,
                                                              self.block.number, self.block.optimized))
        self.assertEqual("VAR_INPUT", self.block.vars["START"].section)
        self.assertEqual(3, len(self.block.networks))
        self.assertEqual("Start and hold", self.block.networks[0].title)

    def test_text_view(self):
        shown = ladder.show(CONVEYOR.encode())
        self.assertIn("#run := (#start OR #run) AND NOT #stop;", shown)
        self.assertIn("#delay(IN := #run, PT := T#2s);", shown)
        self.assertIn('"Lamp" := #delay.Q;', shown)
        self.assertIn('#speed := "Scale"(gain := 0.5, raw := "SpeedSetpoint");', shown)
        self.assertIn("not for import", shown)

    def test_other_xml_has_no_blocks(self):
        self.assertEqual([], ladder.read(TAGS.encode()))


class LadderCheckTests(unittest.TestCase):
    """One change at a time to the example block, checked with the example tags and an FC "Scale"."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / "IO.xml").write_text(TAGS, encoding="utf-8")
        (self.root / "Scale.scl").write_text(SCALE, encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.root)

    def check(self, xml):
        (self.root / "Conveyor.xml").write_text(xml, encoding="utf-8")
        symbols = Workspace([self.root]).symbols(self.root / "Conveyor.xml")
        return ladder.check(xml.encode(), symbols)

    def test_example_is_clean(self):
        self.assertEqual([], self.check(CONVEYOR))

    def changed(self, old, new, count=1):
        self.assertIn(old, CONVEYOR)
        return self.check(CONVEYOR.replace(old, new, count))

    def test_unknown_local(self):
        found = self.changed('<Component Name="start" />', '<Component Name="strat" />')
        self.assertEqual(["network 1 (Start and hold): #strat is not in the block's interface"], messages(found))
        self.assertEqual("error", found[0]["severity"])

    def test_unknown_tag(self):
        found = self.changed('<Component Name="Lamp" />', '<Component Name="Lampe" />')
        self.assertEqual(['network 2: "Lampe" is not in the project'], messages(found))

    def test_contact_needs_a_bool(self):
        found = self.changed('<Access Scope="LocalVariable" UId="21"><Symbol><Component Name="start" />',
                             '<Access Scope="LocalVariable" UId="21"><Symbol><Component Name="count" />')
        self.assertEqual(["network 1 (Start and hold): #count is Int: a contact needs a Bool"], messages(found))

    def test_coil_without_operand(self):
        found = self.changed('<Wire UId="38"><IdentCon UId="24" /><NameCon UId="29" Name="operand" /></Wire>', "")
        self.assertIn("network 1 (Start and hold): the coil has no operand", messages(found))

    def test_open_branch(self):
        found = self.changed('<Wire UId="34"><NameCon UId="26" Name="out" /><NameCon UId="27" Name="in2" /></Wire>', "")
        self.assertIn("network 1 (Start and hold): input in2 of OR is not connected", messages(found))

    def test_timer_needs_its_time(self):
        found = self.changed('<Wire UId="31"><IdentCon UId="22" /><NameCon UId="25" Name="PT" /></Wire>', "")
        self.assertEqual(["network 2: TON needs PT"], messages(found))

    def test_timer_instance_must_exist(self):
        found = self.changed('<Component Name="delay" />', '<Component Name="dealy" />')
        self.assertEqual(["network 2: the instance #dealy of TON is not declared"], messages(found))

    def test_call_needs_every_input_of_a_function(self):
        found = self.changed('<Wire UId="27"><IdentCon UId="22" /><NameCon UId="24" Name="gain" /></Wire>', "")
        self.assertEqual(['network 3: the call of "Scale" needs gain'], messages(found))

    def test_call_of_a_parameter_that_does_not_exist(self):
        found = self.changed('<Parameter Name="gain" Section="Input" Type="Real" />',
                             '<Parameter Name="gian" Section="Input" Type="Real" />')
        self.assertIn('network 3: "Scale" has no parameter gian', messages(found))

    def test_coil_on_an_input_of_the_block(self):
        found = self.changed('<Access Scope="LocalVariable" UId="24"><Symbol><Component Name="run" />',
                             '<Access Scope="LocalVariable" UId="24"><Symbol><Component Name="start" />')
        self.assertIn("network 1 (Start and hold): #start is an input: writing it has no effect outside the block",
                      messages(found))

    def test_unreadable_xml(self):
        found = self.check(CONVEYOR.replace("</Document>", ""))
        self.assertIn("cannot be read", found[0]["message"])


class ProjectTests(unittest.TestCase):
    """Checks across files, through the audit."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / "Scale.scl").write_text(SCALE, encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.root)

    def run_audit(self, tags=TAGS, ladder_xml=CONVEYOR, **sources):
        (self.root / "IO.xml").write_text(tags, encoding="utf-8")
        (self.root / "Conveyor.xml").write_text(ladder_xml, encoding="utf-8")
        for name, text in sources.items():
            (self.root / name.replace("_", ".")).write_text(text, encoding="utf-8")
        return [f for f in audit([self.root])["findings"] if "works only in quotes" not in f["message"]]

    def test_clean(self):
        self.assertEqual([], self.run_audit())

    def test_coil_on_an_input_tag(self):
        found = self.run_audit(ladder_xml=CONVEYOR.replace('<Component Name="Lamp" />', '<Component Name="Sensor" />'))
        self.assertEqual(['"Sensor" is an input (%I0.0): the next input update overwrites what is written'], messages(found))

    def test_double_coil(self):
        main = ('FUNCTION_BLOCK "Main"\n{ S7_Optimized_Access := \'TRUE\' }\nVERSION : 0.1\n   VAR\n      x : Bool;\n   END_VAR\n'
                'BEGIN\n   "Lamp" := #x;\nEND_FUNCTION_BLOCK\n')
        found = self.run_audit(Main_scl=main)
        self.assertEqual(2, len(found))
        self.assertTrue(all('"Lamp" is written in 2 places' in m for m in messages(found)))

    def test_set_and_reset_are_not_a_double_coil(self):
        main = ('FUNCTION_BLOCK "Main"\nVERSION : 0.1\nBEGIN\n   IF "Start" THEN\n      "Lamp" := FALSE;\n   END_IF;\n'
                'END_FUNCTION_BLOCK\n')
        self.assertEqual([], self.run_audit(Main_scl=main))

    def test_absolute_access_into_an_optimized_db(self):
        db = ('DATA_BLOCK "Data"\n{ S7_Optimized_Access := \'TRUE\' }\nVERSION : 0.1\n   VAR\n      a : Bool;\n   END_VAR\n'
              'BEGIN\nEND_DATA_BLOCK\n')
        main = ('FUNCTION_BLOCK "Main"\nVERSION : 0.1\n   VAR\n      x : Bool;\n   END_VAR\nBEGIN\n'
                '   #x := "Data".DBX0.0;\nEND_FUNCTION_BLOCK\n')
        found = self.run_audit(Data_db=db, Main_scl=main)
        self.assertEqual(1, len(found))
        self.assertIn('"Data" has optimized block access', found[0]["message"])
        standard = self.run_audit(Data_db=db.replace("'TRUE'", "'FALSE'"), Main_scl=main)
        self.assertEqual(['"Data".DBX0.0: TIA takes no address after a block\'s name; write the block\'s number, as '
                          '%DB1.DBX0.0, or use its symbols'], [f["message"] for f in standard])  # measured, V21

    def test_absolute_access_by_number(self):
        db = ('<Document><SW.Blocks.GlobalDB ID="0"><AttributeList><Interface><Sections><Section Name="Static">'
              '<Member Name="a" Datatype="Bool" /></Section></Sections></Interface><MemoryLayout>Optimized</MemoryLayout>'
              '<Name>Data</Name><Number>7</Number><ProgrammingLanguage>DB</ProgrammingLanguage></AttributeList>'
              '</SW.Blocks.GlobalDB></Document>')
        (self.root / "Data.xml").write_text(db, encoding="utf-8")
        main = ('FUNCTION_BLOCK "Main"\nVERSION : 0.1\n   VAR\n      x : Bool;\n   END_VAR\nBEGIN\n'
                '   #x := %DB7.DBX0.0;\nEND_FUNCTION_BLOCK\n')
        found = self.run_audit(Main_scl=main)
        self.assertEqual(['%DB7.DBX0.0: "Data" has optimized block access, so it has no absolute addresses; '
                          "use its symbols, or turn optimized access off"], messages(found))

    def test_tag_table_problems(self):
        tags = with_tag(with_tag(TAGS, "Bool", "%M0.8", "BadBit"), "DInt", "%MW20", "Wide")
        found = messages(self.run_audit(tags=tags))
        self.assertIn('"BadBit": %M0.8: a byte has bits 0 to 7', found)
        self.assertIn('"Wide" (%MW20): DInt is 32 bits wide, but the address is 16 bits', found)


class ServerTests(unittest.TestCase):
    def test_xml_files_get_their_findings(self):
        root = Path(tempfile.mkdtemp())
        try:
            (root / "IO.xml").write_text(TAGS, encoding="utf-8")
            path = root / "Conveyor.xml"
            text = CONVEYOR.replace('<Component Name="start" />', '<Component Name="strat" />')
            path.write_text(text, encoding="utf-8")
            out = io.BytesIO()
            server = Server(io.BytesIO(), out)
            server.handle({"id": 1, "method": "initialize", "params": {"rootUri": root.as_uri()}})
            server.handle({"method": "textDocument/didOpen",
                           "params": {"textDocument": {"uri": path.as_uri(), "text": text}}})
            sent = [json.loads(body) for body in re.split(rb"Content-Length: \d+\r\n\r\n", out.getvalue()) if body]
            published = [m for m in sent if m.get("method") == "textDocument/publishDiagnostics"][-1]
            shown = [d["message"] for d in published["params"]["diagnostics"]]
            self.assertIn("network 1 (Start and hold): #strat is not in the block's interface", shown)
            other = root / "settings.xml"
            server.handle({"method": "textDocument/didOpen",
                           "params": {"textDocument": {"uri": other.as_uri(), "text": "<settings/>"}}})
            sent = [json.loads(body) for body in re.split(rb"Content-Length: \d+\r\n\r\n", out.getvalue()) if body]
            self.assertEqual([], [m for m in sent if m.get("method") == "textDocument/publishDiagnostics"][-1]["params"]["diagnostics"])
        finally:
            shutil.rmtree(root)


if __name__ == "__main__":
    unittest.main()
