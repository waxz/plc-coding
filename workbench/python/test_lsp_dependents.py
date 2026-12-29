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
                   Main_scl='ORGANIZATION_BLOCK "Main" { S7_Optimized_Access := \'TRUE\' }\nBEGIN\n   "M1"(start := "Start");\nEND_ORGANIZATION_BLOCK\n',
                   Else_scl='FUNCTION "M1x" : Void\nBEGIN\nEND_FUNCTION\n')
        self.edit("Motor.scl", self.FB)
        published = self.edit("Motor.scl", self.FB.replace("start : Bool", "run : Bool"), how="didChange")
        self.assertTrue(any("no parameter start" in m for m in published.get(self.uri("Main.scl"), [])), published)
        self.assertEqual([], self.edit("Motor.scl", self.FB, how="didChange")[self.uri("Main.scl")])

    def test_an_instance_db_exported_as_xml(self):
        self.write(M1_xml='<?xml version="1.0" encoding="utf-8"?><Document><SW.Blocks.InstanceDB ID="0"><AttributeList>'
                          '<InstanceOfName>Motor</InstanceOfName><Name>M1</Name></AttributeList></SW.Blocks.InstanceDB></Document>',
                   Main_scl='ORGANIZATION_BLOCK "Main" { S7_Optimized_Access := \'TRUE\' }\nBEGIN\n   "M1"(start := "Start");\nEND_ORGANIZATION_BLOCK\n')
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


class Editor(Dependents):
    """An editor that says when the typing pauses and which files changed: all it has open counts at once. What
    Dependents asks stays true for it once the pause is said."""

    def setUp(self):
        super().setUp()
        self.server.handle({"id": 2, "method": "initialize", "params": {
            "rootUri": self.root.as_uri(), "initializationOptions": {"settles": True}}})

    def edit(self, name, text, how="didOpen"):
        published = super().edit(name, text, how)
        self.server.handle({"method": "sclang/settled", "params": {}})
        return {**published, **self.sent()}

    def type(self, name, text, opened=True):
        if not (self.root / name).exists():
            (self.root / name).write_text(text, encoding="utf-8")
        self.server.handle({"method": "textDocument/didChange" if opened else "textDocument/didOpen", "params": {
            "textDocument": {"uri": self.uri(name), "text": text}, "contentChanges": [{"text": text}]}})

    def pause(self):
        self.server.handle({"method": "sclang/settled", "params": {}})
        return self.sent()

    def disk(self, name, text):
        path = self.root / name
        kind = 2 if path.exists() else 1
        if text is None:
            path.unlink()
        else:
            path.write_text(text, encoding="utf-8")
        self.server.handle({"method": "workspace/didChangeWatchedFiles", "params": {"changes": [
            {"uri": path.resolve().as_uri(), "type": 3 if text is None else kind}]}})
        return self.sent()

    def test_several_new_files_at_once(self):  # as after a pull: checking the first one reads the others already
        self.edit("Many.scl", 'FUNCTION "Many" : Void\nVAR_TEMP\n   a : "New_A";\nEND_VAR\nBEGIN\n   "New_C"();\nEND_FUNCTION\n')
        (self.root / "New_A.udt").write_text('TYPE "New_A"\nSTRUCT\n   x : Int;\nEND_STRUCT;\nEND_TYPE\n', encoding="utf-8")
        (self.root / "New_B.scl").write_text('FUNCTION "New_B" : Void\nBEGIN\n   "Nowhere"();\nEND_FUNCTION\n', encoding="utf-8")
        (self.root / "New_C.scl").write_text('FUNCTION "New_C" : Void\nBEGIN\nEND_FUNCTION\n', encoding="utf-8")
        self.server.handle({"method": "workspace/didChangeWatchedFiles", "params": {"changes": [
            {"uri": self.uri(name), "type": 1} for name in ("New_B.scl", "New_A.udt", "New_C.scl")]}})
        self.assertEqual([], [m for m in self.sent()[self.uri("Many.scl")] if "project" in m])

    def test_an_unsaved_change_waits_for_the_save(self):  # not here: it shows when the typing pauses
        self.type("Telegram.udt", UDT, opened=False)
        self.sent()
        self.type("Telegram.udt", UDT.replace("cmd : Int", "command : Int"))
        self.assertEqual([self.uri("Telegram.udt")], list(self.sent()))
        self.assertTrue(any("no member cmd" in m for m in self.pause()[self.uri("User.scl")]))
        self.assertEqual({}, self.pause())  # nothing new
        # closed without saving: the disk's text counts again
        self.server.handle({"method": "textDocument/didClose", "params": {"textDocument": {"uri": self.uri("Telegram.udt")}}})
        self.assertEqual([], self.sent()[self.uri("User.scl")])

    def test_a_type_made_and_deleted_on_the_disk(self):
        user = USER.replace('"Telegram"', '"Fresh"')
        self.type("User.scl", user, opened=False)
        self.assertTrue(any("Fresh" in m for m in self.sent()[self.uri("User.scl")]))
        self.assertEqual([], self.disk("Fresh.udt", UDT.replace("Telegram", "Fresh"))[self.uri("User.scl")])
        self.assertTrue(any("Fresh" in m for m in self.disk("Fresh.udt", None)[self.uri("User.scl")]))

    def test_a_folder_deleted_with_its_files(self):
        (self.root / "types").mkdir()
        self.type("User.scl", USER.replace('"Telegram"', '"Fresh"'), opened=False)
        self.disk("types/Fresh.udt", UDT.replace("Telegram", "Fresh"))
        shutil.rmtree(self.root / "types")
        self.server.handle({"method": "workspace/didChangeWatchedFiles", "params": {"changes": [{"uri": self.uri("types"), "type": 3}]}})
        self.assertTrue(any("Fresh" in m for m in self.sent()[self.uri("User.scl")]))

    def test_a_block_and_a_tag_written_by_another_program(self):
        caller = 'FUNCTION "Caller" : Void\nBEGIN\n   "Made"(on := "Lamp");\nEND_FUNCTION\n'
        self.type("Caller.scl", caller, opened=False)
        self.assertEqual(2, len(self.sent()[self.uri("Caller.scl")]))
        block = 'FUNCTION "Made" : Void\nVAR_INPUT\n   on : Bool;\nEND_VAR\nBEGIN\nEND_FUNCTION\n'
        self.assertEqual(1, len(self.disk("Made.scl", block)[self.uri("Caller.scl")]))
        self.assertEqual([], self.disk("IO.xml", TAGS.replace("Start", "Lamp"))[self.uri("Caller.scl")])

    def test_a_tag_of_a_plc_data_type_and_its_missing_quotes(self):
        plain = TAGS.replace("<DataTypeName>Bool", "<DataTypeName>Telegram")
        self.disk("IO.xml", plain)
        self.type("IO.xml", plain, opened=False)
        self.assertTrue(any("in quotes" in m for m in self.sent()[self.uri("IO.xml")]))
        reader = 'FUNCTION "Reader" : Int\nBEGIN\n   #Reader := "Start".cmd;\nEND_FUNCTION\n'
        self.type("Reader.scl", reader, opened=False)
        self.assertEqual([], self.sent()[self.uri("Reader.scl")])
        self.type("Reader.scl", reader.replace("cmd", "cnd"))
        self.assertTrue(any("no member cnd" in m for m in self.sent()[self.uri("Reader.scl")]))

    def test_a_number_added_to_a_whole_structure(self):
        self.disk("IO.xml", TAGS.replace("<DataTypeName>Bool", '<DataTypeName>"Telegram"'))
        def said(line):
            self.type("Sum.scl", f'FUNCTION "Sum" : Void\nBEGIN\n   {line}\nEND_FUNCTION\n')
            return self.sent()[self.uri("Sum.scl")]
        for line in ("Start := Start +0.1;", '"Start" := 1;', '"Start".speed := "Start";'):
            self.assertEqual(1, len(said(line)), line)
            self.assertIn(".cmd, .speed", said(line)[0])
        for line in ('"Start".speed := "Start".speed + 0.1;', '"Start" := "Start";'):
            self.assertEqual([], said(line), line)

    def test_a_tag_table_in_the_middle_of_an_edit_keeps_its_tags(self):
        self.type("Reader.scl", 'FUNCTION "Reader" : Bool\nBEGIN\n   #Reader := "Start";\nEND_FUNCTION\n', opened=False)
        self.type("IO.xml", TAGS, opened=False)
        self.sent()
        self.type("IO.xml", TAGS[:-20])
        self.assertFalse(self.pause().get(self.uri("Reader.scl")))


if __name__ == "__main__":
    unittest.main()
