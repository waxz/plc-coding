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
