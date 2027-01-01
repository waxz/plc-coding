import io
import json
import os
import re
import tempfile
import time
from types import SimpleNamespace
import unittest
from sclang.audit import audit
from pathlib import Path

import project_sync
import vscode_bridge
from sclang import navigate
from sclang import Symbols, analyse
from sclang.check import tokens
from sclang.parser import parse, typed_value
from sclang.lsp import path_of, Server, diagnostics
from sclang.project import Workspace

BAD = 'FUNCTION_BLOCK "A"\nBEGIN\n   "Nothing" := #x;\nEND_FUNCTION_BLOCK\n'
TAGS = ('<Document><SW.Tags.PlcTagTable ID="0"><ObjectList><SW.Tags.PlcTag ID="1"><AttributeList><Name>Lamp</Name>'
        '</AttributeList></SW.Tags.PlcTag></ObjectList></SW.Tags.PlcTagTable></Document>')


def frame(**message):
    data = json.dumps(dict(message, jsonrpc="2.0")).encode()
    return b"Content-Length: %d\r\n\r\n" % len(data) + data


def session(*messages):
    out = io.BytesIO()
    code = Server(io.BytesIO(b"".join(messages)), out).run()
    replies, stream = [], io.BytesIO(out.getvalue())
    reader = Server(stream, io.BytesIO())
    while (reply := reader.receive()) is not None:
        replies.append(reply)
    return code, replies


import contextlib


def no_backup(project, say):
    return contextlib.nullcontext(type("Guard", (), {})())


class ServerTests(unittest.TestCase):
    def test_a_session_publishes_what_the_check_finds(self):
        uri = "file:///c%3A/x/A.scl"
        code, replies = session(
            frame(id=1, method="initialize", params={}),
            frame(method="textDocument/didOpen", params={"textDocument": {"uri": uri, "text": BAD}}),
            frame(method="textDocument/didChange", params={"textDocument": {"uri": uri}, "contentChanges": [{"text": ""}]}),
            frame(id=2, method="textDocument/formatting", params={}),
            frame(id=3, method="shutdown"),
            frame(method="exit"))
        self.assertEqual(0, code)
        self.assertEqual(1, replies[0]["result"]["capabilities"]["textDocumentSync"]["change"])
        self.assertEqual(["#x is not declared"], [d["message"] for d in replies[1]["params"]["diagnostics"]])
        self.assertEqual({"line": 2, "character": 16}, replies[1]["params"]["diagnostics"][0]["range"]["start"])
        self.assertEqual([], replies[2]["params"]["diagnostics"])
        self.assertEqual(-32601, replies[3]["error"]["code"])

    def test_unknown_names_need_a_tag_table_in_the_folder(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "A.scl").write_text(BAD, encoding="utf-8")
            workspace = Workspace([root])
            self.assertFalse(workspace.symbols().complete)
            (root / "IO.xml").write_text(TAGS, encoding="utf-8")
            self.assertEqual({"a", "lamp"}, workspace.symbols().names())
            self.assertIn('"Nothing" is not in the project', [d["message"] for d in diagnostics(BAD, workspace.symbols())])

    def test_a_binary_database_is_left_alone(self):
        self.assertEqual([], diagnostics("SQLite format 3\0\x10("))


LIBRARY = """TYPE "Limits"
STRUCT
   low : Real;
END_STRUCT;
END_TYPE
FUNCTION "Scale" : Real
VAR_INPUT
   raw : Int;
   factor : Real;
END_VAR
BEGIN
END_FUNCTION
"""


def body(*lines):
    return """FUNCTION_BLOCK "B"
VAR
   flag : Bool;
   value : Real;
   count : Int;
   limits : "Limits";
   clock : TON;
END_VAR
BEGIN
""" + "".join(f"   {line}\n" for line in lines) + "END_FUNCTION_BLOCK\n"


class TypeTests(unittest.TestCase):
    def messages(self, *lines):
        symbols = Symbols()
        symbols.add_source(LIBRARY)
        return [d["message"] for d in analyse(body(*lines), symbols) if d["severity"] == "error"]

    def test_correct_code_stays_quiet(self):
        self.assertEqual([], self.messages(
            "#value := #count; #count := #value;", "#value := 3; #count := 16#FF;", "#flag := #count > 5 AND NOT #flag;",
            '#value := "Scale"(raw := #count, factor := 2.0);', "#value := SIN(#value) * #limits.low;",
            "#clock(IN := #flag, PT := T#1s);", "#flag := #clock.Q AND #clock.ET > T#1s;", "#value := NOT_LISTED(#flag);",
            "#flag := #count.%X3;", "#clock.TON(IN := #flag, PT := T#1s);"))

    def test_operators_as_the_tia_help_ranks_them(self):
        power = parse('FUNCTION "f" : Void\nBEGIN\n#a := -#b ** 2 ** 3;\nEND_FUNCTION\n')[0].body[0][3]
        self.assertEqual(("**", "**", "un"), (power[1], power[2][1], power[2][2][0]))  # ((-b) ** 2) ** 3
        self.assertEqual([], self.messages("#value += #count;", "#value := #count ** 2;"))
        self.assertTrue(self.messages("#value += #flag;"))

    def test_zero_and_one_are_bool_values(self):
        """As TIA V21 answered for each of these lines."""
        self.assertEqual([], self.messages("#flag := #flag = 0;", "#flag := 1 = #flag;", "#flag := #flag <> 1;",
                                           "#flag := #flag AND 1;", "#flag := #count.%X0 = 1;", "#flag := 1;"))
        for line in ("#flag := #flag = 2;", "#flag := #flag > 0;", "#flag := 2;", "#flag := #count = TRUE;",
                     "#flag := #value = FALSE;", "#count := #flag + 1;"):
            with self.subTest(line=line):
                self.assertTrue(self.messages(line))

    def test_name_at_the_start_of_a_line_is_not_always_a_header(self):
        code = body('#clock(IN := #flag,', 'NAME := 1,', 'PT := T#1s);')
        self.assertEqual(1, len(parse(code)[0].body))

    def test_type_mistakes(self):
        for line, part in (("#value := #flag;", "Bool cannot be converted"), ("#flag := 1.5;", "does not fit Bool"),
                           ("IF #value THEN ; END_IF;", "a condition is a Bool"), ("#flag := #flag + 1;", "cannot combine"),
                           ("#value := #value MOD 2.0;", "MOD needs integers"), ("EXIT;", "only inside a loop"),
                           ("#value := #limits.high;", "has no member high"), ("#value := #count.x;", "has no member x"),
                           ('#value := "Scale"(raw := #count);', "needs factor"), ('#value := "Scale"(raw := #flag, factor := 1.0);', "cannot be converted"),
                           ('#value := "Scale"(raw := 1, factor := 1.0, more := 1);', "no parameter more"),
                           ("#clock(IN := #flag);", "needs PT"), ("#flag := #clock.X;", "has no member X"),
                           ("#value := SIN(#value, #value);", "takes 1 parameter")):
            with self.subTest(line=line):
                found = self.messages(line)
                self.assertTrue(any(part in message for message in found), found)


CALLER = """FUNCTION_BLOCK "Main"
VAR
   box : "Box";
   list : Array[0..3] of "Box";
END_VAR
BEGIN
   #box.size := 1.0;
   #list[2].size := #box.size;
   "Twice"(value := #box.size);
   #box.size := "Lamp";
END_FUNCTION_BLOCK
"""
OTHER = """TYPE "Box"
STRUCT
   size : Real;
END_STRUCT;
END_TYPE
FUNCTION "Twice" : Void
VAR_INPUT
   value : Real;
END_VAR
BEGIN
END_FUNCTION
"""


class NavigationTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "other.scl").write_text(OTHER, encoding="utf-8")
        (self.root / "tags.xml").write_text(TAGS, encoding="utf-8")
        self.main = self.root / "main.scl"
        self.main.write_text(CALLER, encoding="utf-8")
        self.index = navigate.Index(Workspace([self.root]), self.main, CALLER)

    def goes_to(self, line, word, occurrence=0):
        column = [m.start() for m in re.finditer(word, CALLER.split("\n")[line - 1])][occurrence] + 1
        found = self.index.definition(line, column)
        return found and (found.path.name, found.line)

    def test_names_lead_to_their_declarations(self):
        self.assertEqual(("main.scl", 3), self.goes_to(7, "#box"))
        self.assertEqual(("other.scl", 3), self.goes_to(7, "size"))  # a member of a data type
        self.assertEqual(("other.scl", 3), self.goes_to(8, "size"))  # of an array element
        self.assertEqual(("other.scl", 6), self.goes_to(9, "Twice"))
        self.assertEqual(("other.scl", 8), self.goes_to(9, "value"))  # a parameter of the call
        self.assertEqual(("other.scl", 1), self.goes_to(3, "Box"))
        self.assertIsNone(self.goes_to(7, "1"))

    def test_a_tag_leads_into_its_table(self):
        name = next(iter(navigate.tags(Workspace([self.root]))))["name"]
        code = CALLER.replace('"Lamp"', f'"{name}"')
        found = navigate.Index(Workspace([self.root]), self.main, code).definition(10, code.split("\n")[9].index(name) + 1)
        self.assertEqual("tags.xml", found.path.name)

    def test_the_server_answers_definition_hover_and_outline(self):
        server = Server(None, None)
        sent = []
        server.send = sent.append
        uri = self.main.as_uri()
        server.initialize({"rootUri": self.root.as_uri()})
        at = {"textDocument": {"uri": uri}, "position": {"line": 6, "character": 9}}
        self.assertTrue(server.definition(at)["uri"].endswith("other.scl"))
        self.assertIn("size : Real", server.hover(at)["contents"]["value"])
        self.assertEqual(["box", "list"], [c["name"] for c in server.document_symbols(at)[0]["children"]])
        self.assertEqual(["Box", "Main", "Twice"], [b["name"] for b in server.project_outline({})["blocks"]])


class UriTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "drive letters")
    def test_a_drive_letter_as_vs_code_writes_it(self):
        for uri in ("file:///c%3A/x/a%20b.scl", "file:///c:/x/a%20b.scl"):
            self.assertEqual(Path("c:/x/a b.scl"), path_of(uri))


class BridgeTests(unittest.TestCase):
    """What the VS Code extension runs."""

    def test_tia_messages_become_places_in_the_files(self):
        messages = [{"state": "Error", "text": "PLC_1", "depth": 0}, {"state": "Error", "text": "B (FB2)", "depth": 1},
                    {"state": "Error", "text": "2 Tag #x not defined.", "depth": 2},
                    {"state": "Error", "text": "Compiling finished (errors: 1; warnings: 0)", "depth": 0}]
        self.assertEqual([{"file": "b.scl", "line": 11, "severity": "error", "message": "Tag #x not defined."}],
                         vscode_bridge.findings(messages, {"B": ("b.scl", 9)}))

    def test_tia_gets_crlf_and_one_byte_order_mark(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "a.scl"
            (Path(folder) / "out").mkdir()
            for mark in (b"", b"\xef\xbb\xbf"):
                source.write_bytes(mark + b"one\r\ntwo\n")
                copy = vscode_bridge.for_import(source, Path(folder) / "out")
                self.assertEqual(b"\xef\xbb\xbfone\r\ntwo\r\n", copy.read_bytes())


class FakePlc:
    """Blocks as a dictionary of name -> source; records what a push does."""

    def __init__(self, sources):
        self.sources, self.errors = dict(sources), 0
        self.exports, self.stuck = [], set()  # the export commands asked for; blocks TIA will not export
        self.blocks = SimpleNamespace(list=lambda: [{"name": n, "folder": "", "language": "SCL"} for n in self.sources])
        self.types = SimpleNamespace(list=lambda: [])
        self.gone = []
        self.tags = SimpleNamespace(list=lambda name=None: [], export=lambda folder, name=None: [])
        self.watch = SimpleNamespace(list=lambda name=None: [], export=lambda folder, name=None: [])
        self.blocks.delete = lambda name: (self.gone.append(name), self.sources.pop(name))

    def export_source(self, target, *names):
        self.exports.append(names)
        for name in names:
            if name in self.stuck:  # not compiled, say: TIA writes no file for any of them
                from tia import TiaError
                raise TiaError(f"cannot export {name}")
        Path(target).write_text("".join(self.sources[name] for name in names), encoding="utf-8")

    def import_sources(self, path):
        text = Path(path).read_text(encoding="utf-8-sig")
        self.sources[re.search(r'"([^"]+)"', text)[1]] = text

    def compile(self):
        return {"errors": self.errors, "warnings": 0, "messages": []}


class LockTests(unittest.TestCase):
    def test_a_second_session_on_a_project_waits_for_the_first(self):
        from tia import ProjectLock, TiaError
        first = ProjectLock("C:/x/Demo.ap21")
        with self.assertRaises(TiaError):
            # the same file, spelled differently where paths ignore case (Windows)
            ProjectLock("c:/X/demo.ap21" if os.name == "nt" else "C:/x/Demo.ap21", seconds=0)
        ProjectLock("C:/x/Other.ap21", seconds=0).release()
        first.release()
        ProjectLock("C:/x/Demo.ap21", seconds=0).release()


class FakeTia:
    def __init__(self, calls):
        self.calls, self.dirty = calls, False
        calls.append("start")

    def run(self, *words):
        self.calls.append(" ".join(words[:2]))
        if words[1] in ("close", "use"):
            self.dirty = False

    def close(self):
        self.calls.append("quit")


class BareTypeNameTests(unittest.TestCase):
    def found(self, body):
        import sclang
        text = f'ORGANIZATION_BLOCK "Main" {{ S7_Optimized_Access := \'TRUE\' }}\nVAR_TEMP\n  clock : Int;\nEND_VAR\nBEGIN\n{body}\nEND_ORGANIZATION_BLOCK\n'
        return [d["message"] for d in sclang.analyse(text) if "data type, not a variable" in d["message"]]

    def test_a_tag_named_like_a_type_needs_quotes(self):
        self.assertEqual(2, len(self.found("Counter := Counter + 1;")))

    def test_quoted_tags_local_variables_and_conversions_are_fine(self):
        self.assertEqual([], self.found('"Counter" := "Counter" + INT_TO_DINT(#clock);\n#clock := clock;'))


class NameConflictTests(unittest.TestCase):
    def messages(self, text, tags=()):
        import sclang
        symbols = sclang.Symbols()
        symbols.tags = {name.upper(): "Int" for name in tags}
        return [(d["severity"], d["message"]) for d in sclang.analyse(text, symbols)]

    def block(self, declare, body):
        return f'FUNCTION_BLOCK "B"\nVAR\n  {declare}\nEND_VAR\nBEGIN\n  {body}\nEND_FUNCTION_BLOCK\n'

    def test_reserved_words_are_refused_as_declarations_without_quotes(self):
        found = self.messages(self.block("Name : Int;\n  EN : Bool;", ";"))
        self.assertEqual(["error", "error"], [severity for severity, _ in found])
        self.assertEqual([], self.messages(self.block('"Name" : Int;\n  value : Int;', "#value := 1;")))

    def test_a_tag_or_local_named_like_an_instruction_needs_its_mark(self):
        self.assertIn("means something else", self.messages(self.block("v : Int;", "Max := 1;"), ["Max"])[0][1])
        self.assertEqual("error", self.messages(self.block("Max : Int;", "Max := 1;"))[0][0])
        self.assertEqual("warning", self.messages(self.block("v : Int;", "v := 1;"))[0][0])

    def test_the_audit_finds_names_declared_twice_and_tags_that_need_quotes(self):
        from sclang.audit import audit
        with tempfile.TemporaryDirectory() as root:
            for name, block_name in (("a.scl", "Motor"), ("b.scl", "MOTOR")):
                (Path(root) / name).write_text(f'FUNCTION_BLOCK "{block_name}"\nBEGIN\nEND_FUNCTION_BLOCK\n', "utf-8")
            tag = "<SW.Tags.PlcTag><AttributeList><Name>Counter</Name></AttributeList></SW.Tags.PlcTag>"
            (Path(root) / "t.xml").write_text(f"<Document><SW.Tags.PlcTagTable>{tag}</SW.Tags.PlcTagTable></Document>", "utf-8")
            found = audit([root])
        self.assertEqual(3, found["files"])
        self.assertEqual(["error", "warning"], sorted(f["severity"] for f in found["findings"]))


class FlowTests(unittest.TestCase):
    def found(self, declare, body, temps=""):
        import sclang
        text = (f'FUNCTION_BLOCK "B"\nVAR\n{declare}\nEND_VAR\nVAR_TEMP\n{temps}\nEND_VAR\nBEGIN\n{body}\n'
                "END_FUNCTION_BLOCK\n")
        return [d["message"] for d in sclang.analyse(text)]

    ARRAY = "a : Array[0..9] of Int;\n n : Int;"

    def test_constant_indices_and_loops_outside_an_array(self):
        self.assertIn("index 10 is outside #a [0..9]", self.found(self.ARRAY, "#a[10] := 1;\n#n := 1;"))
        found = self.found(self.ARRAY, "FOR #i := 0 TO 10 DO\n  #a[#i] := #n;\nEND_FOR;", "i : Int;")
        self.assertEqual(["the loop takes i from 0 to 10, outside #a [0..9]"], found)

    def test_guarded_and_fitting_loops_are_quiet(self):
        for body in ("FOR #i := 0 TO 9 DO #a[#i] := #n; END_FOR;",
                     "FOR #i := 0 TO 10 BY 3 DO #a[#i] := #n; END_FOR;",
                     "FOR #i := 0 TO 10 DO IF #i < 10 THEN #a[#i] := #n; END_IF; END_FOR;",
                     "FOR #i := 0 TO 10 DO IF #i > 9 THEN EXIT; END_IF; #a[#i] := #n; END_FOR;"):
            self.assertEqual([], self.found(self.ARRAY, body, "i : Int;"), body)

    def test_an_index_that_can_leave_the_array_is_said_before_it_runs(self):
        for body, said in (
                ("FOR #i := 0 TO 9 DO #n := #a[#i + 1]; END_FOR;", "the loop takes the index from 1 to 10"),
                ("FOR #i := 0 TO 9 DO #n := #a[#i - 1]; END_FOR;", "the loop takes the index from -1 to 8"),
                ("FOR #i := 0 TO #TEN DO #a[#i] := #n; END_FOR;", "the loop takes i from 0 to 10"),
                ("IF #n >= 0 AND #n <= 10 THEN #a[#n] := 1; END_IF;", "the condition lets n be 10"),
                ("IF #n <= 10 THEN #a[#n] := 1; END_IF;", "the condition lets n be 10"),
                ("WHILE #n <= 10 DO #a[#n] := 1; #n := #n + 1; END_WHILE;", "the condition lets n be 10"),
                ("#n := 10; #a[#n] := 1;", "n is 10 here"), ("#a[#TEN] := #n;", "TEN is 10 here")):
            text = (f"FUNCTION_BLOCK \"B\"\nVAR\n{self.ARRAY}\nEND_VAR\nVAR_TEMP\ni : Int;\nEND_VAR\nVAR CONSTANT\nTEN : Int := 10;\n"
                    f"END_VAR\nBEGIN\n{body}\n#i := #TEN;\n#n := #i;\nEND_FUNCTION_BLOCK\n")
            import sclang
            found = [d for d in sclang.analyse(text) if "outside" in d["message"]]
            self.assertEqual([f"{said}, outside #a [0..9]"], [d["message"] for d in found], body)
            self.assertEqual(["warning"], [d["severity"] for d in found])

    def test_an_index_kept_inside_some_other_way_is_quiet(self):
        for body in ("IF #n >= 0 AND #n < 10 THEN #a[#n] := 1; END_IF;", "IF #n <= 10 AND #n <> 10 THEN #a[#n] := 1; END_IF;",
                     "IF #n = 10 THEN #n := 0; ELSIF #n <= 10 THEN #a[#n] := 1; END_IF;",
                     "IF #n > 9 THEN RETURN; END_IF; IF #n <= 10 THEN #a[#n] := 1; END_IF;",
                     "IF #n <= 10 OR #n = 12 THEN #a[#n] := 1; END_IF;", "IF #n <= 10 THEN #n := #n - 1; #a[#n] := 1; END_IF;",
                     '#n := 10; "Fix"(x := #n); #a[#n] := 1;', "#n := 10; REPEAT #n := #n - 1; #a[#n] := 1; UNTIL #n = 0 END_REPEAT;",
                     "#n := 10; WHILE #n > 0 DO #n := #n - 1; #a[#n] := 1; END_WHILE;",
                     "#n := 10; IF #a[1] = 2 THEN #n := 3; END_IF; #a[#n] := 1;",
                     "#n := 10; FOR #i := 0 TO 3 DO #n := #n - 1; #a[#n] := 1; END_FOR;",
                     "#n := 10; GOTO next; back: #a[#n] := 1; RETURN; next: #n := 1; GOTO back;",
                     "FOR #i := 0 TO 9 DO IF #i < 9 THEN #a[#i + 1] := #n; END_IF; END_FOR;"):
            found = [m for m in self.found(self.ARRAY, body, "i : Int;") if "outside" in m]
            self.assertEqual([], found, body)

    def test_unused_variables_and_temporaries_read_first(self):
        self.assertEqual(["#spare is never used"], self.found("n : Int;", "#n := 1;", "spare : Int;"))
        found = self.found("n : Int;", "#n := #t;\n#t := 1;", "t : Int;")
        self.assertIn("#t is read before anything writes it", found[0])

    def test_temporaries_written_on_some_path_are_quiet(self):
        for body in ("IF #n > 0 THEN #t := 1; END_IF; #n := #t;", "FOR #n := 0 TO 3 DO IF #n > 0 THEN #n := #t; END_IF; #t := 1; END_FOR;",
                     '"Fill"(out => #t); #n := #t;', '"Fill"(buffer := #t); #n := #t;', "#t.%X0 := TRUE; #n := #t;"):
            self.assertEqual([], self.found("n : Int;", body, "t : Int;"), body)

    def test_the_audit_finds_tags_that_share_memory(self):
        from sclang.audit import audit
        tag = lambda name, at: (f"<SW.Tags.PlcTag><AttributeList><LogicalAddress>{at}</LogicalAddress>"
                                f"<Name>{name}</Name></AttributeList></SW.Tags.PlcTag>")
        tags = tag("Total", "%MW10") + tag("Flag", "%M11.0") + tag("Next", "%MW12") + tag("Input", "%IW10")
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / "t.xml").write_text(f"<Document><SW.Tags.PlcTagTable>{tags}</SW.Tags.PlcTagTable></Document>", "utf-8")
            found = audit([root])["findings"]
        self.assertEqual(1, len(found), found)
        self.assertIn('"Flag" (%M11.0) shares memory with "Total" (%MW10)', found[0]["message"])


class RealProgramTests(unittest.TestCase):
    """What TIA accepts in programs pulled from real projects: no false errors, and the real ones beside them stay."""

    def errors(self, text):
        import sclang
        return [d["message"] for d in sclang.analyse(text) if d["severity"] == "error"]

    def block(self, body, declare="n : Int;", more=""):
        return self.errors(f'FUNCTION_BLOCK "B"\nVAR\n{declare}\nEND_VAR\n{more}\nBEGIN\n{body}\nEND_FUNCTION_BLOCK\n')

    def test_nested_comments_hide_everything_in_them(self):
        self.assertEqual([], self.block("(* old (* inner ] END_IF; *) #gone[20] := ; *)\n#n := 1;"))
        self.assertNotEqual([], self.block("(* old (* inner *) *)\n#gone := 1;"))

    def test_a_label_may_start_with_end(self):
        self.assertEqual([], self.block("IF #n = 1 THEN GOTO END_STEP; END_IF;\n#n := 2;\nEND_STEP: ;"))
        self.assertNotEqual([], self.block("IF #n = 1 THEN #n := 2;"))

    def test_a_hash_before_a_member(self):
        self.assertEqual([], self.block("#s.#x := 1;", "s : Struct x : Int; END_STRUCT;"))

    def test_the_data_block_of_an_instruction(self):
        for kind in ("IEC_TIMER", "TSEND", "R_TRIG"):
            self.assertEqual([], self.errors(f'DATA_BLOCK "T"\n{{ S7_Optimized_Access := \'TRUE\' }}\nVERSION : 1.0\n{kind}\nBEGIN\nEND_DATA_BLOCK\n'))

    def test_an_in_out_may_be_left_out_only_when_it_is_elementary(self):
        inner = lambda type_: f'FUNCTION_BLOCK "I"\nVAR_IN_OUT\nio : {type_};\nEND_VAR\nBEGIN\nEND_FUNCTION_BLOCK\n'
        call = 'FUNCTION_BLOCK "B"\nVAR\ni : "I";\nEND_VAR\nBEGIN\n#i();\nEND_FUNCTION_BLOCK\n'
        self.assertEqual([], self.errors(inner("Int") + call))
        self.assertEqual(1, len(self.errors(inner("Array[0..3] of Int") + call)))

    def test_an_array_sized_by_a_constant(self):
        size = "VAR CONSTANT\nSIZE : Int := 4;\nEND_VAR"
        self.assertEqual([], self.block("#a[4] := 1;", "a : Array[1..#SIZE] of Int;", size))
        self.assertIn("index 5 is outside #a [1..4]", self.block("#a[5] := 1;", "a : Array[1..#SIZE] of Int;", size))


class VersionAndConflictTests(unittest.TestCase):
    def test_names_and_addresses_that_collide(self):
        from webmon.editing import replaced, tag_conflicts
        rows = [{"name": "Counter2", "address": "%MD12"}, {"name": "counter2", "address": "%MD14"},
                {"name": "Level", "address": "%MD20"}, {"name": "Main", "address": "%M40.0"}]
        found = tag_conflicts(rows, "IO", [("Other", "Speed", "%MW22")], ["Main"])
        said = {(f["row"], f["severity"], f["overwrite"]) for f in found}
        self.assertIn((1, "error", True), said)     # the name twice: the later row may replace the earlier
        self.assertIn((1, "warning", True), said)   # %MD14 reaches into %MD12
        self.assertIn((2, "warning", True), said)   # %MD20 and another table's %MW22
        self.assertIn((3, "error", False), said)    # a block has the name: nothing to overwrite
        self.assertEqual(["counter2", "Level", "Main"], [r["name"] for r in replaced(rows)])

    def test_overwrite_saves_the_later_row_of_a_name(self):
        from webmon.server import App
        app, saved = App(), []
        app.loaded, app.project = (Path("p.ap21"), None, None), {"state": "ready"}
        app.saver = lambda source, device, change, *rest: saved.append([r["name"] for r in change["rows"]])
        rows = [{"name": "A", "type": "Int", "address": "%MW0"}, {"name": "a", "type": "Int", "address": "%MW2"}]
        change = {"kind": "tags", "table": "IO", "rows": rows, "dry": True}
        with self.assertRaises(ValueError):
            app.save(change)
        app.save({**change, "force": True})
        deadline = time.monotonic() + 3
        while not saved and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual([["a"]], saved)

    def test_going_online_needs_the_same_version(self):
        from webmon.server import App
        connected = []
        app = App(monitor=type("Monitor", (), {"connect": lambda _, *a: connected.append(a[0]), "disconnect": lambda _: None})())
        app.loaded, app.project = (Path("p.ap21"), None, None), {"state": "ready"}
        for state, expected in (("mismatch", []), ("error", []), ("match", ["10.0.0.1"])):
            app.verify = lambda project, address, state=state: {"state": state, "address": address}
            app.post("/api/connect", {"address": "10.0.0.1"})
            deadline = time.monotonic() + 3
            while app.version["state"] == "checking" and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertEqual((state, expected), (app.version["state"], connected))
        app.job_finished(["push"], {"saved": True})
        self.assertEqual("unknown", app.version["state"])

    def test_the_plc_column_of_a_comparison(self):
        from webmon.version import with_plc
        rows = [{"name": "Main", "kind": "block", "status": "same"}, {"name": "IO", "kind": "tag", "status": "here"}]
        differences = [{"name": "Main [OB1]", "path": "PLC_1/Program blocks/"}, {"name": "Old [FB9]", "path": "PLC_1/Program blocks/"}]
        found = with_plc([dict(r) for r in rows], differences)
        self.assertEqual([("Main", "differs"), ("IO", "same"), ("Old [FB9]", "differs")], [(r["name"], r["plc"]) for r in found])
        self.assertEqual({"unknown"}, {r["plc"] for r in with_plc([dict(r) for r in rows], None)})

    def test_only_the_configured_and_answering_plc_can_be_verified(self):
        from webmon.version import plc_differences
        ran = []

        def run(*words):
            ran.append(words[0])
            return {"project": {"plcs": [{"name": "PLC_1"}]}, "devices": [{"items": [
                {"name": "PLC_1", "addresses": [{"address": "10.0.0.1"}]}]}], "compare-online": {"differences": []}}[words[0]]

        tia = type("Tia", (), {"run": staticmethod(run)})()
        adapters = [{"description": "A", "addresses": ["10.0.0.9"]}]
        self.assertIn("configured for 10.0.0.1", plc_differences(tia, "10.0.0.2", adapters, lambda ip: True)[1])
        self.assertIn("no PLC answers", plc_differences(tia, "10.0.0.1", adapters, lambda ip: False)[1])
        self.assertNotIn("compare-online", ran)
        self.assertEqual(([], None), plc_differences(tia, "10.0.0.1", adapters, lambda ip: True))

    def test_a_tag_table_in_another_order_is_the_same_table(self):
        from project_sync import alike

        def table(*tags):
            rows = "".join(f'<Tag ID="{n}"><Name>{name}</Name><Address>{at}</Address></Tag>'
                           for n, (name, at) in enumerate(tags))
            return f'<?xml version="1.0"?><Table><ObjectList>{rows}</ObjectList></Table>'

        self.assertTrue(alike(table(("a", "%M0.0"), ("b", "%M0.1")), table(("b", "%M0.1"), ("a", "%M0.0"))))
        self.assertFalse(alike(table(("a", "%M0.0")), table(("a", "%M0.1"))))
        self.assertFalse(alike("x := 1;", "x := 2;"))

    def test_a_value_the_program_takes_back_is_reported(self):
        import threading
        from webmon.monitor import Monitor
        from webmon.model import Variable
        counter = Variable("Counter2", "IO", "DInt", "M", 0, 12, 0, "%MD12")
        other = Variable("Counter3", "IO", "DInt", "M", 0, 14, 0, "%MD14")
        clear = Variable("Far", "IO", "DInt", "M", 0, 16, 0, "%MD16")
        for stays in (True, False):
            link = type("Link", (), {"write": lambda self, v, d: None,
                                     "read": lambda self, vs, stays=stays: ({"Counter2": 7 if stays else 4649046}, {})})()
            monitor = type("M", (), {"lock": threading.RLock(), "link": link, "_sharing": Monitor._sharing,
                                     "variables": {v.name: v for v in (counter, other, clear)},
                                     "_variable": Monitor._variable})()
            done = Monitor.write(monitor, "Counter2", "7")
            self.assertEqual((stays, [] if stays else ["Counter3 (%MD14)"]), (done["kept"], done["shares"]))

    def test_backups_are_reused_dropped_and_pruned(self):
        import os
        import tempfile
        from pathlib import Path
        import backups
        with tempfile.TemporaryDirectory() as work:
            project = Path(work) / "p" / "P.ap21"
            project.parent.mkdir()
            project.write_text("1")
            kept = Path(work) / "backups"
            copies = lambda: sorted(d.name for d in kept.iterdir() if d.is_dir())

            def change(saves=True, text=None):
                with backups.before(project, lambda text: None, kept) as guard:
                    if saves:
                        guard.saving = guard.saved = True
                        project.write_text(text or project.read_text() + "x")

            change(saves=False)
            self.assertEqual([], copies())
            change()
            change()
            self.assertEqual(1, len(copies()))
            for number in range(8):  # saved by someone else each time: a new copy, the oldest dropped
                project.write_text("elsewhere" + "y" * (3 * number))  # sizes differ: the clock is coarse
                change()
            self.assertEqual(backups.KEEP, len(copies()))

    def test_the_check_tries_the_adapters_of_the_address(self):
        from webmon.version import adapters
        found = [{"description": "WiFi", "addresses": ["192.168.0.103"]},
                 {"description": "Loopback Adapter", "addresses": ["192.168.10.2"]},
                 {"description": "Siemens PLCSIM Virtual Ethernet Adapter", "addresses": ["192.168.10.11"]}]
        self.assertEqual(["Siemens PLCSIM Virtual Ethernet Adapter", "Loopback Adapter"], adapters("192.168.10.20", found))


class SharedSessionTests(unittest.TestCase):
    def setUp(self):
        from tia import SharedSession
        self.calls = []
        lock = lambda project: type("Lock", (), {"release": lambda _: self.calls.append("unlock")})()
        self.shared = SharedSession(idle=999, factory=lambda: FakeTia(self.calls), lock=lock)
        self.addCleanup(self.shared.release)

    def job(self, project, dirty=False):
        with self.shared.open(project) as tia:
            tia.dirty = dirty

    def test_one_portal_serves_job_after_job_and_keeps_the_project_open(self):
        self.job("a.ap21")
        self.job("a.ap21")
        self.assertEqual(["start", "project use"], self.calls)

    def test_unsaved_changes_are_dropped_and_another_project_takes_its_place(self):
        self.job("a.ap21", dirty=True)
        self.job("b.ap21")
        self.assertEqual(["start", "project use", "project close", "project close", "unlock", "project use"], self.calls)

    def test_a_failed_job_and_release_end_the_portal(self):
        with self.assertRaises(RuntimeError):
            with self.shared.open("a.ap21"):
                raise RuntimeError("boom")
        self.assertEqual(["quit", "unlock"], self.calls[-2:])
        self.assertIsNone(self.shared.held)
        self.job("a.ap21")
        self.assertEqual("project use", self.calls[-1])


class SyncTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.plc = FakePlc({"A": block("A", 1), "../B": block("../B", 1)})
        self.saved = 0
        self.tia = SimpleNamespace(project_info=lambda: {"plcs": [{"name": "PLC_1"}]}, plc=lambda name: self.plc,
                                   save_project=lambda: setattr(self, "saved", self.saved + 1))
        self.file = self.root / "tia-source" / "PLC_1" / "blocks" / "A.scl"

    def pull(self):
        return project_sync.pull(self.tia, self.root, None, lambda text: None)

    def push(self):
        return project_sync.push(self.tia, self.root, [], "p.ap21", lambda text: None, no_backup)

    def test_blocks_are_exported_together_and_read_back_one_file_each(self):
        ended = {name: text.rstrip("\n") + "\n\n" for name, text in self.plc.sources.items()}  # as TIA writes them
        self.plc.sources = dict(ended)
        self.pull()
        self.assertEqual([("A", "../B")], self.plc.exports)  # one command for both
        self.assertEqual(ended["A"], self.file.read_text())
        self.assertEqual(ended["../B"], (self.file.parent / "_B.scl").read_text())

    def test_one_that_does_not_export_does_not_take_the_others_with_it(self):
        self.plc.stuck = {"../B"}
        report = self.pull()
        self.assertEqual([("A", "../B"), ("A",), ("../B",)], self.plc.exports)
        self.assertEqual(1, len(report["added"]))
        self.assertEqual(1, len(report["skipped"]))

    def test_the_data_blocks_of_timers_and_edges_are_pulled_but_not_tias_own_blocks(self):
        rows = [{"name": "A", "folder": "", "language": "SCL"},
                {"name": "R_TRIG_x", "folder": "System blocks/Program resources", "language": "DB", "protected": True, "system": True},
                {"name": "R_TRIG", "folder": "System blocks/Program resources", "language": "SCL", "protected": True, "system": True}]
        self.plc.blocks.list = lambda: rows
        self.assertEqual([("A", ".scl"), ("R_TRIG_x", ".db")], [(n, s) for _, n, _, s in project_sync.objects(self.plc)])

    def test_one_bad_watch_table_does_not_hide_the_others(self):
        from tia import TiaError

        def export(folder, name=None):
            if name in (None, "bad"):
                raise TiaError("The table is inconsistent")
            folder.mkdir(parents=True)
            (folder / f"{name}.xml").write_text("<a/>")
            return [folder / f"{name}.xml"]
        self.plc.watch = SimpleNamespace(list=lambda: [{"name": "bad"}, {"name": "good"}], export=export)
        rows = [r for r in project_sync.exported(self.tia, project_sync.Folder(self.root), None, lambda t: None)[1] if r["name"] in ("bad", "good")]
        self.assertEqual([("bad", True), ("good", False)], [(r["name"], "skipped" in r) for r in rows])

    def test_an_edit_made_while_a_push_compiles_is_kept(self):
        self.pull()
        self.file.write_text(block("A", 2))
        compiled = self.plc.compile
        self.plc.compile = lambda: (self.file.write_text(block("A", 3)), compiled())[1]
        outcome = self.push()
        relative = "tia-source/PLC_1/blocks/A.scl"
        self.assertEqual((True, [relative]), (outcome["saved"], outcome["edited"]))
        self.assertEqual(block("A", 3), self.file.read_text())  # the edit
        self.assertEqual(block("A", 2), self.plc.sources["A"])  # what was sent
        self.assertEqual([relative], project_sync.Folder(self.root).changed())  # so the next push sends it
        self.plc.compile = compiled
        self.assertNotIn("edited", self.push())
        self.assertEqual(block("A", 3), self.plc.sources["A"])

    def test_pull_keeps_what_was_changed_here_and_reports_a_conflict(self):
        self.assertEqual(2, len(self.pull()["added"]))
        self.assertTrue((self.file.parent / "_B.scl").is_file())  # a name cannot leave the folder
        self.assertEqual([], project_sync.Folder(self.root).changed())
        self.plc.sources["A"] = block("A", 2)
        self.assertEqual(["tia-source/PLC_1/blocks/A.scl"], self.pull()["updated"])
        self.file.write_text(block("A", 3), encoding="utf-8")
        self.assertEqual(["tia-source/PLC_1/blocks/A.scl"], self.pull()["kept"])
        self.plc.sources["A"] = block("A", 4)
        self.assertEqual(["tia-source/PLC_1/blocks/A.scl"], self.pull()["conflicts"])
        self.assertEqual(block("A", 3), self.file.read_text(encoding="utf-8"))
        self.file.write_text(block("A", 34), encoding="utf-8")  # merged by hand
        project_sync.Folder(self.root).resolve(self.file, take_theirs=False)
        self.assertEqual([], project_sync.Folder(self.root).conflicts())
        self.assertEqual(["tia-source/PLC_1/blocks/A.scl"], self.pull()["kept"])  # no longer a conflict
        self.assertTrue(self.push()["saved"])

    def test_push_saves_only_what_compiles_and_refuses_a_conflict(self):
        self.pull()
        self.file.write_text(block("A", 5), encoding="utf-8")
        self.plc.errors = 1
        self.assertFalse(self.push()["saved"])
        self.assertEqual(0, self.saved)
        self.plc.sources["A"], self.plc.errors = block("A", 1), 0  # TIA as it was: nothing was saved
        self.assertTrue(self.push()["saved"])
        self.assertEqual((1, []), (self.saved, project_sync.Folder(self.root).changed()))
        self.file.write_text(block("A", 6), encoding="utf-8")
        self.plc.sources["A"] = block("A", 7)  # someone else changed it in TIA
        self.assertEqual(["tia-source/PLC_1/blocks/A.scl"], self.push()["conflicts"])
        self.assertEqual(1, self.saved)

    def test_code_from_elsewhere_is_staged_one_block_per_file(self):
        self.pull()
        outside = self.root / "lib.scl"
        outside.write_text("// new\n" + block("C", 1) + '\nDATA_BLOCK "C_DB"\n"C"\nBEGIN\nEND_DATA_BLOCK\n', encoding="utf-8")
        self.assertEqual([], project_sync.Folder(self.root).changed())  # outside tia-source: never pushed
        staged = project_sync.Folder(self.root).stage(outside)["staged"]
        self.assertEqual(["tia-source/PLC_1/blocks/C.scl", "tia-source/PLC_1/blocks/C_DB.db"], staged)
        self.assertTrue((self.root / staged[0]).read_text(encoding="utf-8").startswith("// new"))
        self.assertTrue(self.push()["saved"])

    def test_a_deleted_file_is_deleted_in_tia_and_not_brought_back(self):
        self.pull()
        self.file.unlink()
        folder = project_sync.Folder(self.root)
        self.assertEqual(["tia-source/PLC_1/blocks/A.scl"], folder.deleted())
        self.assertEqual(["tia-source/PLC_1/blocks/A.scl"], self.pull()["kept"])
        self.assertFalse(self.file.exists())
        self.assertTrue(self.push()["saved"])
        self.assertEqual((["A"], []), (self.plc.gone, project_sync.Folder(self.root).deleted()))

    def test_staging_asks_before_it_replaces_a_different_block(self):
        self.pull()
        outside = self.root / "a.scl"
        outside.write_text(block("A", 8), encoding="utf-8")
        answer = project_sync.Folder(self.root).stage(outside)
        self.assertEqual((["tia-source/PLC_1/blocks/A.scl"], block("A", 1)),
                         (answer["differing"], self.file.read_text(encoding="utf-8")))
        project_sync.Folder(self.root).stage(outside, overwrite=True)
        self.assertEqual(block("A", 8), self.file.read_text(encoding="utf-8"))

    def test_push_can_overwrite_a_conflict_on_request(self):
        self.pull()
        self.file.write_text(block("A", 6), encoding="utf-8")
        self.plc.sources["A"] = block("A", 7)
        self.assertTrue(project_sync.push(self.tia, self.root, [], "p.ap21", lambda text: None,
                                          no_backup, overwrite=True)["saved"])
        self.assertEqual(block("A", 6), self.plc.sources["A"])

    def test_compare_says_which_side_changed_and_changes_nothing(self):
        self.pull()
        status = lambda: {r["name"]: r["status"] for r in
                          project_sync.compare(self.tia, self.root, None, lambda text: None)["rows"]}
        self.assertEqual("same", status()["A"])
        self.file.write_text(block("A", 6), encoding="utf-8")
        self.assertEqual("here", status()["A"])
        self.plc.sources["A"] = block("A", 7)
        self.assertEqual("both", status()["A"])
        self.file.write_text(block("A", 1), encoding="utf-8")
        self.assertEqual("tia", status()["A"])
        self.assertEqual(block("A", 1), self.file.read_text(encoding="utf-8"))
        theirs = self.root / ".tia-sync" / "compare" / "tia-source/PLC_1/blocks/A.scl"
        self.assertEqual(block("A", 7), theirs.read_text(encoding="utf-8"))
        (self.file.parent / "New.scl").write_text(block("New", 1), encoding="utf-8")
        self.assertEqual("only-here", status()["New"])

    def test_compare_ends_a_conflict_that_is_over(self):
        self.pull()
        self.file.write_text(block("A", 6), encoding="utf-8")
        self.plc.sources["A"] = block("A", 7)
        compare = lambda: project_sync.compare(self.tia, self.root, None, lambda text: None)
        compare()
        folder = project_sync.Folder(self.root)
        self.assertEqual(1, len(folder.conflicts()))
        self.plc.sources["A"] = block("A", 6)  # both sides now say the same
        compare()
        self.assertEqual([], folder.conflicts())
        self.assertEqual([], folder.changed())

    def test_an_export_time_is_no_change(self):
        xml = "<Document>\n  <DocumentInfo>\n    <Created>{}</Created>\n  </DocumentInfo>\n  <Tags/>\n</Document>\n"
        self.assertEqual(project_sync.stable(xml.format(1)), project_sync.stable(xml.format(2)))

    def test_a_new_file_does_not_replace_a_block_it_was_not_pulled_from(self):
        self.pull()
        (self.file.parent / "copy.scl").write_text(block("A", 9), encoding="utf-8")
        self.assertEqual(["tia-source/PLC_1/blocks/copy.scl"], self.push()["conflicts"])


def block(name, value):
    return f'FUNCTION "{name}" : Void\nBEGIN\n   #x := {value};\nEND_FUNCTION\n'


class QuotedParameters(unittest.TestCase):
    def test_a_parameter_named_like_a_keyword(self):
        from sclang.check import check
        text = 'FUNCTION "A" : Void\nBEGIN\n   "B"(ip := 1, "port" := 2000);\n   "B"("port" => "nowhere");\nEND_FUNCTION\n'
        self.assertEqual(['"nowhere" is not in the project'], [f["message"] if isinstance(f, dict) else f[2] for f in check(text, {"a", "b"})])


class ReservedNames(unittest.TestCase):
    def test_a_variable_of_a_reserved_name(self):
        def said(name):
            with tempfile.TemporaryDirectory() as folder:
                Path(folder, "P.scl").write_text(f'FUNCTION_BLOCK "P"\nVAR\n    {name} : Int;\nEND_VAR\nBEGIN\n'
                                                 f"    #{name} := 1;\nEND_FUNCTION_BLOCK\n", encoding="utf-8")
                return [f["severity"] for f in audit([Path(folder)])["findings"]]
        self.assertEqual(["error"], said("tod"))     # refused by TIA V21
        self.assertEqual(["error"], said("dt"))
        self.assertEqual([], said("ok"))             # reserved by Siemens' manual, and TIA takes it
        self.assertEqual([], said("ltod"))
        for word in ("CONSTANT", "END_VAR"):     # words of the declaration itself
            self.assertIn("error", said(word), word)


class Literals(unittest.TestCase):
    def test_a_typed_literal_ends_where_its_value_does(self):
        for text, parts in (("T#5s-#x", ["T#5s", "-", "#x"]), ("INT#1..INT#3", ["INT#1", "..", "INT#3"]), ("INT#5:", ["INT#5", ":"]),
                            ("REAL#1.5e-3+1", ["REAL#1.5e-3", "+", "1"]), ("D#2024-01-02-1", ["D#2024-01-02", "-", "1"]),
                            ("DTL#2024-01-02-12:00:00.5;", ["DTL#2024-01-02-12:00:00.5", ";"]), ("P#DB1.DBX0.0 BYTE 8", ["P#DB1.DBX0.0", "BYTE", "8"]),
                            ("WSTRING#'a b'", ["WSTRING#'a b'"]), ("W#16#F_F", ["W#16#F_F"])):
            self.assertEqual(parts, [value for _, value, _, _ in tokens(text, self.fail)], text)

    def test_values(self):
        for declared, text, value in (("Date", "1990-01-11", 10), ("Date", "2024-02-30", None), ("Date", "1989-12-31", None),
                                      ("Time_Of_Day", "00:00:01.5", 1500), ("Time_Of_Day", "24:00:00", None), ("LTime_Of_Day", "0:0:0.000_000_001", 1),
                                      ("LDT", "1970-01-02-00:00:00", 86400 * 10 ** 9), ("DTL", "1990-01-11-00:00:02", (1990, 1, 11, 5, 0, 0, 2, 0)),
                                      ("Time", "1h2m", 3720000), ("Time", "5", None), ("Time", "25d", None), ("S5Time", "1m30s", 0x1900),
                                      ("S5Time", "3h", None)):
            self.assertEqual(value, typed_value(declared, text), f"{declared} {text}")

    def test_what_the_check_says(self):
        def said(body, variables="d : Date; w : WString; n : Word; t : Time; s : DTL;"):
            with tempfile.TemporaryDirectory() as folder:
                Path(folder, "P.scl").write_text(f'FUNCTION_BLOCK "P"\n{{ S7_Optimized_Access := \'TRUE\' }}\nVAR\n    {variables}\nEND_VAR\nBEGIN\n'
                                                 f"    {body}\nEND_FUNCTION_BLOCK\n", encoding="utf-8")
                return [f["message"] for f in audit([Path(folder)])["findings"] if f["severity"] == "error"]
        for right in ("#d := D#2024-02-29;", "#w := WSTRING#'a';", "#t := T#5s-T#1s;", "#s := DTL#2024-01-02-12:00:00;", "#n := %DB1.DBW0;"):
            self.assertEqual([], said(right), right)
        self.assertIn("not a Date that exists", said("#d := D#2024-02-30;")[0])
        self.assertIn("not a Time that exists", said("#t := T#25d;")[0])
        self.assertIn("an address in the block is expected", said("#n := %DB1.speed;")[0])


class MemberNames(unittest.TestCase):
    def test_a_reserved_word_as_a_member(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "R.udt").write_text('TYPE "R"\nSTRUCT\n    name : Int; "name2" : Int; "type" : Int; array : Int; speed : Int;\nEND_STRUCT;\nEND_TYPE\n', encoding="utf-8")
            found = [(f["severity"], f["message"].split()[0]) for f in audit([Path(folder)])["findings"]]
        self.assertEqual([("error", "name"), ("warning", "array")], sorted(found))


class RefusedByTia(unittest.TestCase):
    """What V21 answered when the instruction program was pushed."""
    HEAD = ("DATA_BLOCK \"Std\"\n{ S7_Optimized_Access := 'FALSE' }\nVAR\n    w : Word; DBW4 : Word;\nEND_VAR\nBEGIN\nEND_DATA_BLOCK\n"
            'FUNCTION "P" : Void\nVAR_INPUT\n    open : Array[*] of Int; what : Variant;\nEND_VAR\nVAR_TEMP\n'
            "    a : Array[2..5] of Int; n : DInt; u : UDInt; r : Real; i : Int; w : Word; s : String; d : Date; t : Time_Of_Day; l : DTL;\nEND_VAR\nBEGIN\n    ")

    def errors(self, body):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "P.scl").write_text(self.HEAD + body + "\nEND_FUNCTION\n", encoding="utf-8")
            return [f["message"] for f in audit([Path(folder)])["findings"] if f["severity"] == "error"]

    def test_refused(self):
        for body, said in (("#l := T_COMBINE(IN1 := #d, IN2 := #t);", "CONCAT_DATE_TOD"), ("S_CONV(IN := #s, OUT => #i);", "STRING_TO_INT"),
                           ("#n := LOWER_BOUND(ARR := #a, DIM := 1);", "Array[*]"), ("#n := UPPER_BOUND(ARR := #a, DIM := 1);", "Array[*]"),
                           ("#u := CountOfElements(#a);", "Variant"), ("#r := NORM_X(MIN := 0, VALUE := 5, MAX := 10);", "untyped"),
                           ('#w := "Std".DBW0;', "number")):
            with self.subTest(body):
                found = self.errors(body)
                self.assertEqual(1, len(found), found)
                self.assertIn(said, found[0])

    def test_taken(self):
        for body in ("#l := CONCAT_DATE_TOD(IN1 := #d, IN2 := #t);", "#i := STRING_TO_INT(#s);", "#n := UPPER_BOUND(ARR := #open, DIM := 1);",
                     "#u := CountOfElements(#what);", "#r := NORM_X(MIN := 0, VALUE := #i, MAX := 10);", '#w := "Std".DBW4;', "#w := %DB1.DBW0;"):
            with self.subTest(body):
                self.assertEqual([], self.errors(body))


class References(unittest.TestCase):
    TYPES = 'TYPE "M"\nSTRUCT\n    speed : Int; next : REF_TO "M"; a : Array[1..3] of Int;\nEND_STRUCT;\nEND_TYPE\n'

    def text(self, body):
        return self.TYPES + ('FUNCTION "P" : Void\nVAR_TEMP\n    p : REF_TO Int; q : REF_TO Int; r : REF_TO Real; m : REF_TO "M"; n : Int; x : Real; s : "M"; b : Bool;\n'
                             f"END_VAR\nBEGIN\n    {body}\nEND_FUNCTION\n")

    def said(self, body):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "P.scl").write_text(self.text(body), encoding="utf-8")
            return [f["message"] for f in audit([Path(folder)])["findings"] if "never used" not in f["message"]]

    def test_it_is_read(self):
        from sclang.parser import parse
        block = parse(self.text("#p := REF(#n); #m^.next^.a[2] := #p^ + 1; #b := #m <> NULL;"))[1]
        self.assertFalse(block.partial)
        self.assertEqual(("ref_to", "Int", False), block.vars["P"].type)
        self.assertEqual(["deref", "member", "deref", "member", "index"], [step[0] for step in block.body[1][1][0][2]])

    def test_correct_code(self):
        for body in ("#n := 1; #p := REF(#n); #p^ := 5; #n := #p^; #p^ += 1; #b := #p = NULL OR #p <> NULL;",
                     "#m := REF(#s); #m^.speed := 1; #m^.a[2] := #m^.next^.speed; #s := #m^; #p := REF(#s.a[1]); #p^ := 2;"):
            self.assertEqual([], self.said(body), body)

    def test_mistakes(self):
        for body, message in (("#n := 1; #n^ := 1;", "#n is not a reference"), ("#p := REF(#n); #p := 5;", "write ^ after"),
                              ("#p := REF(#n); #n := #p;", "write ^ after"), ("#n := 1; #p := #n;", "REF(...)"),
                              ("#m := REF(#s); #m.speed := 1;", "write #m^"), ("#m := REF(#s); #m^.spead := 1;", "#m^ has no member spead"),
                              ("#r := REF(#n);", "a reference to Real and one to Int"), ("#n := NULL;", "NULL is for references"),
                              ("#p := REF(#n); #b := #p > #p;", "= and <> only"), ("#p := REF(#n); #p^ := TRUE;", "does not fit Int"),
                              ("#m := REF(#s); #m^.a[4] := 1;", "outside"), ("#p := REF(5);", "REF takes one variable"),
                              ("#p := NULL;", "does not let NULL be assigned"), ("#p := REF(#n); #b := #p = #p;", "does not compare two references"),
                              ("#m := REF(#s); #p := REF(#m^.a[1]);", "another reference leads to"),
                              ("#p^ := 1;", "#p is read before")):
            self.assertTrue(any(message in one for one in self.said(body)), f"{body}: {self.said(body)}")

    def test_a_value_changed_through_a_reference_is_not_known(self):
        self.assertEqual([], [m for m in self.said("#n := 9; #p := REF(#n); #p^ := 1; #s.a[#n] := 1;") if "outside" in m])

    def test_navigation_and_completion(self):
        from sclang import completion, navigate
        from sclang.project import Workspace
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "P.scl")
            text = self.text("#m^.next^.speed := 1;\n    #m^.")
            path.write_text(text, encoding="utf-8")
            lines = text.split("\n")
            row = next(n for n, line in enumerate(lines, 1) if "next^.speed" in line)
            workspace = Workspace([Path(folder)])
            found = navigate.Index(workspace, path, text).definition(row, lines[row - 1].index("speed") + 1)
            self.assertEqual("speed : Int", found.label.split("  ")[0])
            labels = [i["label"] for i in completion.complete(workspace, path, text, row + 1, len(lines[row]) + 1)]
            self.assertEqual(["speed", "next", "a"], labels)


if __name__ == "__main__":
    unittest.main()
