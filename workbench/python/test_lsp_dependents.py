"""The language server re-checks the files an edit breaks: a renamed UDT member, FB parameter or tag shows
up as findings in the files that use it, and goes away when it is fixed.

    python -m unittest test_lsp_dependents
"""
import io
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from sclang.lsp import Server

UDT = 'TYPE "Telegram"\n   STRUCT\n      cmd : Int;\n      speed : Real;\n   END_STRUCT;\nEND_TYPE\n'
USER = """FUNCTION_BLOCK "User"
   VAR
      t : "Telegram";
      n : Int;
   END_VAR
BEGIN
   #n := #t.cmd;
END_FUNCTION_BLOCK
"""
OTHER = """FUNCTION "Other" : Void
   VAR_TEMP
      x : Int;
   END_VAR
BEGIN
   #x := 1;
END_FUNCTION
"""
TAGS = ('<?xml version="1.0" encoding="utf-8"?><Document><SW.Tags.PlcTagTable ID="0"><AttributeList><Name>IO</Name>'
        '</AttributeList><ObjectList><SW.Tags.PlcTag ID="1" CompositionName="Tags"><AttributeList><DataTypeName>Bool'
        '</DataTypeName><LogicalAddress>%I0.0</LogicalAddress><Name>Start</Name></AttributeList></SW.Tags.PlcTag>'
        '</ObjectList></SW.Tags.PlcTagTable></Document>')


class Dependents(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        for name, text in (("Telegram.udt", UDT), ("User.scl", USER), ("Other.scl", OTHER), ("IO.xml", TAGS)):
            (self.root / name).write_text(text, encoding="utf-8")
        self.out = io.BytesIO()
        self.server = Server(io.BytesIO(), self.out)
        self.server.handle({"id": 1, "method": "initialize", "params": {"rootUri": self.root.as_uri()}})

    def tearDown(self):
        shutil.rmtree(self.root)

    def uri(self, name):
        return (self.root / name).resolve().as_uri()

    def sent(self):
        """{uri: diagnostics} published since the last call."""
        messages = [json.loads(b) for b in re.split(rb"Content-Length: \d+\r\n\r\n", self.out.getvalue()) if b]
        self.out.seek(0)
        self.out.truncate()
        return {m["params"]["uri"]: [d["message"] for d in m["params"]["diagnostics"]]
                for m in messages if m.get("method") == "textDocument/publishDiagnostics"}

    def edit(self, name, text, how="didOpen"):
        """As Claude Code does: the file is written, then the server is told."""
        (self.root / name).write_text(text, encoding="utf-8")
        if how == "didOpen":
            self.server.handle({"method": "textDocument/didOpen",
                                "params": {"textDocument": {"uri": self.uri(name), "languageId": "scl", "text": text}}})
        else:
            self.server.handle({"method": "textDocument/didChange",
                                "params": {"textDocument": {"uri": self.uri(name)}, "contentChanges": [{"text": text}]}})
        return self.sent()

    def test_a_renamed_udt_member_breaks_the_file_that_uses_it_and_the_fix_clears_it(self):
        published = self.edit("Telegram.udt", UDT.replace("cmd : Int", "command : Int"))
        self.assertEqual([], published[self.uri("Telegram.udt")])
        self.assertTrue(any("no member cmd" in m for m in published[self.uri("User.scl")]), published)
        self.assertNotIn(self.uri("Other.scl"), published)  # does not use the type: not re-checked
        published = self.edit("Telegram.udt", UDT, how="didChange")
        self.assertEqual([], published[self.uri("User.scl")])  # fixed: the old findings are taken back

    def test_a_body_change_rechecks_only_that_file(self):
        self.edit("Telegram.udt", UDT)  # opened: the users are checked once
        published = self.edit("Telegram.udt", UDT.replace("END_TYPE", "// a comment\nEND_TYPE"), how="didChange")
        self.assertEqual([self.uri("Telegram.udt")], list(published))

    def test_an_fb_parameter_renamed(self):
        fb = 'FUNCTION_BLOCK "Motor"\n   VAR_INPUT\n      start : Bool;\n   END_VAR\nBEGIN\nEND_FUNCTION_BLOCK\n'
        caller = ('FUNCTION_BLOCK "Line"\n   VAR\n      m : "Motor";\n   END_VAR\nBEGIN\n'
                  '   #m(start := "Start");\nEND_FUNCTION_BLOCK\n')
        (self.root / "Line.scl").write_text(caller, encoding="utf-8")
        self.edit("Motor.scl", fb)
        published = self.edit("Motor.scl", fb.replace("start : Bool", "run : Bool"), how="didChange")
        self.assertTrue(any("no parameter start" in m for m in published[self.uri("Line.scl")]), published)

    FB = 'FUNCTION_BLOCK "Motor"\n   VAR_INPUT\n      start : Bool;\n   END_VAR\nBEGIN\nEND_FUNCTION_BLOCK\n'

    def write(self, **files):
        for name, text in files.items():
            (self.root / name.replace("_xml", ".xml").replace("_scl", ".scl").replace("_db", ".db").replace("_udt", ".udt")).write_text(text, encoding="utf-8")

    def test_a_call_through_an_instance_db_that_does_not_name_the_fb(self):
        self.write(M1_db='DATA_BLOCK "M1"\nNON_RETAIN\n"Motor"\nBEGIN\nEND_DATA_BLOCK\n',
                   Main_scl='ORGANIZATION_BLOCK "Main"\nBEGIN\n   "M1"(start := "Start");\nEND_ORGANIZATION_BLOCK\n',
                   Else_scl='FUNCTION "M1x" : Void\nBEGIN\nEND_FUNCTION\n')
        self.edit("Motor.scl", self.FB)
        published = self.edit("Motor.scl", self.FB.replace("start : Bool", "run : Bool"), how="didChange")
        self.assertTrue(any("no parameter start" in m for m in published.get(self.uri("Main.scl"), [])), published)
        self.assertEqual([], self.edit("Motor.scl", self.FB, how="didChange")[self.uri("Main.scl")])

    def test_an_instance_db_exported_as_xml(self):
        self.write(M1_xml='<?xml version="1.0" encoding="utf-8"?><Document><SW.Blocks.InstanceDB ID="0"><AttributeList>'
                          '<InstanceOfName>Motor</InstanceOfName><Name>M1</Name></AttributeList></SW.Blocks.InstanceDB></Document>',
                   Main_scl='ORGANIZATION_BLOCK "Main"\nBEGIN\n   "M1"(start := "Start");\nEND_ORGANIZATION_BLOCK\n')
        self.edit("Motor.scl", self.FB)
        published = self.edit("Motor.scl", self.FB.replace("start : Bool", "run : Bool"), how="didChange")
        self.assertTrue(any("no parameter start" in m for m in published.get(self.uri("Main.scl"), [])), published)

    def test_a_type_inside_a_type_inside_a_db(self):
        self.write(Outer_udt='TYPE "Outer"\n   STRUCT\n      a : Array[0..1] of "Telegram";\n   END_STRUCT;\nEND_TYPE\n',
                   Data_db='DATA_BLOCK "Data"\nNON_RETAIN\n   VAR\n      s : Struct\n         o : "Outer";\n      END_STRUCT;\n   END_VAR\nBEGIN\nEND_DATA_BLOCK\n',
                   Deep_scl='FUNCTION "Deep" : Void\n   VAR_TEMP\n      x : Int;\n   END_VAR\nBEGIN\n   #x := "Data".s.o.a[0].cmd;\nEND_FUNCTION\n')
        self.edit("Telegram.udt", UDT)
        published = self.edit("Telegram.udt", UDT.replace("cmd : Int", "command : Int"), how="didChange")
        self.assertTrue(any("no member cmd" in m for m in published.get(self.uri("Deep.scl"), [])), published)
        self.assertNotIn(self.uri("Other.scl"), published)
        self.assertEqual([], self.edit("Telegram.udt", UDT, how="didChange")[self.uri("Deep.scl")])

    def test_types_that_hold_each_other_end(self):
        self.write(A_udt='TYPE "A"\n   STRUCT\n      b : "B";\n   END_STRUCT;\nEND_TYPE\n')
        text = 'TYPE "B"\n   STRUCT\n      a : "A";\n   END_STRUCT;\nEND_TYPE\n'
        self.assertIn(self.uri("B.udt"), self.edit("B.udt", text))

    def test_a_local_use_of_a_type_does_not_spread_to_the_callers(self):
        self.write(Local_scl='FUNCTION "Local" : Void\n   VAR_TEMP\n      t : "Telegram";\n   END_VAR\nBEGIN\n   #t.cmd := 1;\nEND_FUNCTION\n',
                   Caller_scl='FUNCTION "Caller" : Void\nBEGIN\n   "Local"();\n   "Nowhere"();\nEND_FUNCTION\n')   # (a finding of its own: seen if checked)
        published = self.edit("Telegram.udt", UDT.replace("cmd : Int", "command : Int"))
        self.assertIn(self.uri("Local.scl"), published)
        self.assertNotIn(self.uri("Caller.scl"), published)

    def test_an_unsaved_change_waits_for_the_save(self):
        self.edit("Telegram.udt", UDT)
        self.sent()
        changed = UDT.replace("cmd : Int", "command : Int")
        self.server.handle({"method": "textDocument/didChange",  # typed in an editor, not saved yet
                            "params": {"textDocument": {"uri": self.uri("Telegram.udt")}, "contentChanges": [{"text": changed}]}})
        self.assertEqual([self.uri("Telegram.udt")], list(self.sent()))
        (self.root / "Telegram.udt").write_text(changed, encoding="utf-8")
        self.server.handle({"method": "textDocument/didSave",
                            "params": {"textDocument": {"uri": self.uri("Telegram.udt")}, "text": changed}})
        published = self.sent()
        self.assertTrue(any("no member cmd" in m for m in published[self.uri("User.scl")]), published)


if __name__ == "__main__":
    unittest.main()
