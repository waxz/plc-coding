import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from sclang import completion
from sclang.check import check
from sclang.project import Workspace

MOTOR = '''FUNCTION_BLOCK "Motor"
   VAR_INPUT
      start : Bool;   // the start button
      setpoint : Int;
   END_VAR
   VAR_OUTPUT
      speed : Int;
   END_VAR
   VAR
      ramp : TON_TIME;
      data : "typeData";
      list : Array[0..3] of "typeData";
   END_VAR
BEGIN
END_FUNCTION_BLOCK
'''
UDT = 'TYPE "typeData"\n   STRUCT\n      value : Real;\n      "a b" : Bool;\n   END_STRUCT;\nEND_TYPE\n'
OTHERS = 'DATA_BLOCK "Motor_DB"\n"Motor"\nBEGIN\nEND_DATA_BLOCK\n\nFUNCTION "Scale" : Real\n   VAR_INPUT\n      raw : Int;\n   END_VAR\nBEGIN\nEND_FUNCTION\n'
TAGS = '''<?xml version="1.0"?><Document><SW.Tags.PlcTagTable ID="0"><AttributeList><Name>IO</Name></AttributeList><ObjectList>
<SW.Tags.PlcTag ID="1"><AttributeList><DataTypeName>Bool</DataTypeName><LogicalAddress>%I0.0</LogicalAddress>
<Name>StartButton</Name></AttributeList></SW.Tags.PlcTag></ObjectList></SW.Tags.PlcTagTable></Document>'''


class Completion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        root = Path(cls.folder.name)
        for name, text in (("Motor.scl", MOTOR), ("t.udt", UDT), ("others.scl", OTHERS), ("IO.xml", TAGS)):
            (root / name).write_text(text, encoding="utf-8")
        cls.root = root
        cls.workspace = Workspace([root])

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def at(self, code, ask=completion.complete, inside=True):
        """The answer with the cursor at "|": code is a line of Motor's body, or a whole document."""
        text = MOTOR.replace("BEGIN\n", f"BEGIN\n   {code}\n") if inside else code
        before = text[:text.index("|")]
        return ask(self.workspace, self.root / "Motor.scl", text.replace("|", "", 1),
                   before.count("\n") + 1, len(before) - before.rfind("\n"))

    def labels(self, code, **more):
        return [i["label"] for i in self.at(code, **more)]

    def test_members_after_a_dot(self):
        self.assertEqual(["value", "a b"], self.labels("#data.|"))
        self.assertEqual(["value", "a b"], self.labels("#list[#i + 1].va|"))
        self.assertEqual(["start", "setpoint", "speed", "ramp", "data", "list"], self.labels('"Motor_DB".|'))
        self.assertEqual(["value", "a b"], self.labels('"Motor_DB".data.|'))
        self.assertEqual(["IN", "PT", "Q", "ET"], self.labels("#ramp.|"))
        self.assertEqual('"a b"', self.at("#data.|")[1]["insertText"])
        self.assertIn("the start button", self.at('"Motor_DB".|')[0]["documentation"]["value"])

    def test_names_by_how_they_are_begun(self):
        self.assertEqual(["#start", "#setpoint", "#speed", "#ramp", "#data", "#list"], self.labels("#|"))
        found = {i["label"]: i for i in self.at('"Mo|"')}
        self.assertEqual('"Motor_DB"', found['"Motor_DB"']["insertText"])
        self.assertEqual((3, 1), found['"Motor_DB"']["replace"])  # the typed '"Mo' and the closing quote
        self.assertIn('"StartButton"', found)
        self.assertNotIn("IF", found)

    def test_a_statement_offers_calls_and_snippets_an_expression_does_not(self):
        start = self.labels("|")
        self.assertLessEqual({"IF", "CASE", "FOR", "WHILE", "REPEAT", "REGION", '"Motor_DB"(…)', "#ramp(…)", '"Scale"'}, set(start))
        value = self.labels("#speed := |")
        self.assertIn("#setpoint", value)
        self.assertIn("LIMIT", value)
        self.assertFalse({"IF", "FOR", '"Motor_DB"(…)'} & set(value))
        call = next(i for i in self.at("|") if i["label"] == '"Motor_DB"(…)')
        self.assertIn("start := ${1:Bool}", call["insertText"])
        self.assertIn("speed => ${3:Int}", call["insertText"])
        self.assertTrue(call["insertText"].endswith(");$0"))

    def test_parameters_inside_a_call(self):
        labels = self.labels('"Motor_DB"(start := TRUE, |')
        self.assertEqual(["setpoint :=", "speed =>"], labels[:2])
        self.assertNotIn("start :=", labels)
        helped = self.at('"Motor_DB"(start := TRUE, |', ask=completion.signature_help)
        self.assertEqual(1, helped["activeParameter"])
        self.assertIn("setpoint : Int", helped["signatures"][0]["label"])
        self.assertEqual(2, self.at('"Motor_DB"(speed => |', ask=completion.signature_help)["activeParameter"])
        self.assertEqual(1, self.at("#speed := LIMIT(0, ABS(#setpoint)|", ask=completion.signature_help)["activeParameter"] + 0)
        self.assertIsNone(self.at("#speed := (1 + |", ask=completion.signature_help))

    def test_types_in_a_declaration(self):
        text = 'FUNCTION "F" : Void\n   VAR_TEMP\n      x : |\n   END_VAR\nBEGIN\nEND_FUNCTION\n'
        found = self.labels(text, inside=False)
        self.assertLessEqual({"Int", "Real", "Array", "Struct", "TON_TIME", '"typeData"', '"Motor"'}, set(found))
        self.assertNotIn('"Motor_DB"', found)

    def test_nothing_in_comments_and_strings(self):
        for code in ("// |", "(* a |", "#x := 'abc|", "1|"):
            self.assertEqual([], self.at(code), code)

    def test_a_dot_still_waiting_for_its_member_keeps_the_block_whole(self):
        found = check('ORGANIZATION_BLOCK "C" { S7_Optimized_Access := \'TRUE\' }\nBEGIN\n   "Motor_DB".\nEND_ORGANIZATION_BLOCK\n')
        self.assertEqual([(3, 'a name is missing after "."')], [(f["line"], f["message"]) for f in found])

    def test_block_snippets_between_blocks(self):
        self.assertLessEqual({"FUNCTION_BLOCK", "FUNCTION", "TYPE", "DATA_BLOCK"}, set(self.labels("|", inside=False)))

    def test_over_the_protocol(self):
        uri = (self.root / "Motor.scl").resolve().as_uri()
        text = MOTOR.replace("BEGIN\n", "BEGIN\n   #data.\n")
        line = text[:text.index("#data.")].count("\n")

        def framed(message):
            body = json.dumps(dict(message, jsonrpc="2.0")).encode()
            return b"Content-Length: %d\r\n\r\n" % len(body) + body

        sent = framed({"id": 1, "method": "initialize", "params": {"rootUri": self.root.resolve().as_uri()}}) + \
            framed({"method": "textDocument/didOpen", "params": {"textDocument": {"uri": uri, "text": text}}}) + \
            framed({"id": 2, "method": "textDocument/completion", "params": {"textDocument": {"uri": uri}, "position": {"line": line, "character": 9}}}) + \
            framed({"id": 3, "method": "shutdown"}) + framed({"method": "exit"})
        done = subprocess.run([sys.executable, "-m", "sclang.lsp"], input=sent, capture_output=True, timeout=60,
                              cwd=Path(__file__).parent)
        answers = [json.loads(part[part.index(b"{"):]) for part in done.stdout.split(b"Content-Length: ")[1:]]
        items = next(a["result"]["items"] for a in answers if a.get("id") == 2)
        self.assertEqual("value", items[0]["textEdit"]["newText"])
        self.assertIn("completionProvider", next(a for a in answers if a.get("id") == 1)["result"]["capabilities"])


if __name__ == "__main__":
    unittest.main()
