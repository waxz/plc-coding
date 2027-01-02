"""References, workspace symbols and the call hierarchy over the protocol, as Claude Code's LSP tool asks
for them: across SCL files and LAD/FBD SimaticML, with locals kept to their block.

    python -m unittest test_lsp_navigation
"""
import io
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from sclang.lsp import Server

FILES = {
    "Telegram.udt": 'TYPE "Telegram"\n   STRUCT\n      cmd : Int;\n      speed : Real;\n   END_STRUCT;\nEND_TYPE\n',
    "Motor.scl": """FUNCTION_BLOCK "Motor"
   VAR_INPUT
      start : Bool;
   END_VAR
   VAR_OUTPUT
      running : Bool;
   END_VAR
   VAR
      n : Int;
      t : "Telegram";
   END_VAR
BEGIN
   #running := #start;
   #n := #t.cmd;
END_FUNCTION_BLOCK
""",
    "Line.scl": """FUNCTION_BLOCK "Line"
   VAR
      m : "Motor";
      n : Int;
   END_VAR
BEGIN
   #m(start := TRUE);
   #n := 1;
   "Helper"();
END_FUNCTION_BLOCK
""",
    "Helper.scl": 'FUNCTION "Helper" : Void\nBEGIN\nEND_FUNCTION\n',
    "Motor_DB.db": 'DATA_BLOCK "Motor_DB"\n"Motor"\nBEGIN\nEND_DATA_BLOCK\n',
    "Main.scl": 'ORGANIZATION_BLOCK "Main" { S7_Optimized_Access := \'TRUE\' }\nBEGIN\n   "Motor_DB"(start := "Start");\nEND_ORGANIZATION_BLOCK\n',
    "IO.xml": ('<?xml version="1.0" encoding="utf-8"?><Document><SW.Tags.PlcTagTable ID="0"><AttributeList><Name>IO'
               '</Name></AttributeList><ObjectList><SW.Tags.PlcTag ID="1" CompositionName="Tags"><AttributeList>'
               '<DataTypeName>Bool</DataTypeName><LogicalAddress>%I0.0</LogicalAddress><Name>Start</Name>'
               '</AttributeList></SW.Tags.PlcTag></ObjectList></SW.Tags.PlcTagTable></Document>'),
}
LAMP = (Path(__file__).resolve().parents[2] / "examples" / "motor" / "blocks" / "Lamp.xml").read_text()


class Navigation(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        for name, text in FILES.items():
            (self.root / name).write_text(text, encoding="utf-8")
        (self.root / "Lamp.xml").write_text(LAMP, encoding="utf-8")  # TIA's export: reads "Motor_DB".running
        self.out = io.BytesIO()
        self.server = Server(io.BytesIO(), self.out)
        reply = self.ask("initialize", {"rootUri": self.root.as_uri()})
        caps = reply["capabilities"]
        self.assertTrue(caps["referencesProvider"] and caps["workspaceSymbolProvider"] and caps["callHierarchyProvider"])

    def tearDown(self):
        shutil.rmtree(self.root)

    def ask(self, method, params):
        self.out.seek(0)
        self.out.truncate()
        self.server.handle({"id": 7, "method": method, "params": params})
        messages = [json.loads(b) for b in re.split(rb"Content-Length: \d+\r\n\r\n", self.out.getvalue()) if b]
        reply = next(m for m in messages if m.get("id") == 7)
        self.assertNotIn("error", reply, reply)
        return reply["result"]

    def where(self, name, needle, offset=0):
        lines = (self.root / name).read_text().splitlines()
        line = next(i for i, l in enumerate(lines) if needle in l)
        return {"textDocument": {"uri": (self.root / name).resolve().as_uri()},
                "position": {"line": line, "character": lines[line].index(needle) + offset}}

    def places(self, locations):
        found = sorted((Path(l['uri']).name, l['range']['start']['line'] + 1) for l in locations)
        return [f"{name}:{line}" for name, line in found]

    def test_references_of_an_output_reach_the_lad_block(self):
        found = self.ask("textDocument/references", {**self.where("Motor.scl", "running : Bool"),
                                                     "context": {"includeDeclaration": True}})
        self.assertEqual(["Lamp.xml:29", "Motor.scl:6", "Motor.scl:13"], self.places(found))

    def test_a_local_name_stays_in_its_block(self):
        found = self.ask("textDocument/references", {**self.where("Line.scl", "#n := 1", 1),
                                                     "context": {"includeDeclaration": True}})
        self.assertEqual(["Line.scl:4", "Line.scl:8"], self.places(found))  # not Motor's #n

    def test_references_of_a_udt_member_and_of_a_tag(self):
        member = self.ask("textDocument/references", {**self.where("Telegram.udt", "cmd : Int"),
                                                      "context": {"includeDeclaration": False}})
        self.assertEqual(["Motor.scl:14"], self.places(member))
        tag = self.ask("textDocument/references", {**self.where("Main.scl", '"Start"', 1),
                                                   "context": {"includeDeclaration": True}})
        self.assertIn("IO.xml:1", self.places(tag))
        self.assertIn("Main.scl:3", self.places(tag))

    def test_workspace_symbols(self):
        found = self.ask("workspace/symbol", {"query": "mot"})
        self.assertEqual(["Motor", "Motor_DB"], [s["name"] for s in found])
        self.assertEqual("Motor.scl", Path(found[0]["location"]["uri"]).name)
        tags = self.ask("workspace/symbol", {"query": "start"})
        self.assertEqual([("Start", 14)], [(s["name"], s["kind"]) for s in tags])

    def test_call_hierarchy(self):
        items = self.ask("textDocument/prepareCallHierarchy", self.where("Motor.scl", '"Motor"', 1))
        self.assertEqual(["Motor"], [i["name"] for i in items])
        callers = self.ask("callHierarchy/incomingCalls", {"item": items[0]})
        self.assertEqual(["Line", "Main"], sorted(c["from"]["name"] for c in callers))  # an instance, an instance DB
        line = self.ask("textDocument/prepareCallHierarchy", self.where("Line.scl", '"Line"', 1))
        callees = self.ask("callHierarchy/outgoingCalls", {"item": line[0]})
        self.assertEqual(["Helper", "Motor"], sorted(c["to"]["name"] for c in callees))
        lamp = self.ask("callHierarchy/incomingCalls", {"item": {**items[0], "name": "Lamp", "data": {"name": "Lamp"}}})
        self.assertEqual([], lamp)  # nothing here calls the LAD block

    def test_a_call_through_an_instance_prepares_the_fb(self):
        items = self.ask("textDocument/prepareCallHierarchy", self.where("Line.scl", "#m(start", 1))
        self.assertEqual(["Motor"], [i["name"] for i in items])

    def test_a_file_of_another_project_has_that_project_around_it(self):
        """Open in a tab, outside the editor's folder: it finds its own blocks, and the files here do not see them."""
        with tempfile.TemporaryDirectory() as folder:
            other = Path(folder).resolve() / "other"
            (other / "src").mkdir(parents=True)
            for name in ("Motor.scl", "Telegram.udt", "Motor_DB.db", "Main.scl"):
                (other / "src" / name).write_text(FILES[name], encoding="utf-8")
            (other / "src" / "Extra.db").write_text('DATA_BLOCK "Extra"\n   VAR\n      on : Bool;\n   END_VAR\nBEGIN\nEND_DATA_BLOCK\n', encoding="utf-8")
            main = other / "src" / "Main.scl"
            main.write_text('ORGANIZATION_BLOCK "Main"\nBEGIN\n   "Motor_DB"(start := "Extra".on);\nEND_ORGANIZATION_BLOCK\n', encoding="utf-8")
            at = {"textDocument": {"uri": main.as_uri()}, "position": {"line": 2, "character": 6}}
            self.assertIsNone(self.server.workspace.symbols(main).blocks.get("EXTRA"))  # nothing says whose the folder is
            (other / "plc-project.json").write_text('{"sourceFolder": ".", "plcs": [{"name": "PLC_1", "folder": "src"}]}', encoding="utf-8")
            self.assertEqual((other / "src" / "Motor_DB.db").as_uri(), self.ask("textDocument/definition", at)["uri"])
            watched = self.ask("sclang/monitor", {"textDocument": at["textDocument"]})
            self.assertEqual(['"Extra"."on"'], [i["name"] for i in watched["items"]])
            self.assertNotIn("EXTRA", self.server.workspace.symbols(self.root / "Main.scl").blocks)
            self.assertEqual([], self.ask("workspace/symbol", {"query": "extra"}))


if __name__ == "__main__":
    unittest.main()
