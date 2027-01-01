"""The sanitizer and the profiler: each error is caught with its line, and correct programs stay silent."""
import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from softplc import __main__ as command
from softplc import profiler, program
from softplc.cpu import Cpu

DATA = """a : Array[0..9] of Int; n : Int := 3; i : Int; d : DInt; u : USInt; r : Real; z : Int; b : Bool; w : Word;
s : String[4]; long : String := 'abcdefgh'; m : Array[1..2, 0..3] of Int;"""


class Case(unittest.TestCase):
    def folder(self, main, blocks="", temps=""):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        (folder / "D.db").write_text(f'DATA_BLOCK "D"\nVAR\n{DATA}\nEND_VAR\nBEGIN\nEND_DATA_BLOCK\n', encoding="utf-8")
        (folder / "Main.scl").write_text(f'ORGANIZATION_BLOCK "Main" {{ S7_Optimized_Access := \'TRUE\' }}\nVAR_TEMP {temps} END_VAR BEGIN\n{main}\n'
                                         "END_ORGANIZATION_BLOCK\n", encoding="utf-8")
        if blocks:
            (folder / "Blocks.scl").write_text(blocks, encoding="utf-8")
        return folder

    def cpu(self, main, blocks="", temps="", cycles=1, **options):
        cpu = Cpu(program.load(self.folder(main, blocks, temps)), **options).start()
        for _ in range(cycles):
            cpu.cycle()
        return cpu


class Sanitizer(Case):
    def found(self, main, blocks="", temps="", cycles=1):
        self.last = self.cpu(main, blocks, temps, cycles, sanitize=True)
        return [(f["kind"], f["line"], f["message"]) for f in self.last.sanitizer.findings()]

    def one(self, kind, line, text, *arguments, **options):
        found = self.found(*arguments, **options)
        self.assertEqual([(kind, line)], [f[:2] for f in found], found)
        self.assertIn(text, found[0][2])

    def test_an_index_that_is_computed(self):
        self.one("index", 4, 'index 10 ("D".i) is outside "D".a [0..9]', '"D".i := 10;\n"D".a["D".i] := 1;')
        self.assertEqual("STOP", self.last.state)
        plain = self.cpu('"D".i := 10;\n\n"D".a["D".i] := 1;')  # said without the sanitizer too
        self.assertIn('index 10 ("D".i) is outside "D".a [0..9] (line 5)', plain.reason)
        self.one("index", 3, 'is outside "D".m', '"D".i := 3; "D".n := "D".m["D".i, 0];')

    def test_an_index_the_block_handles_itself_is_no_finding(self):
        self.assertEqual([], self.found('"D".i := 10;\n"D".n := "D".a["D".i];\n"D".w := GET_ERR_ID();'))
        self.assertEqual(("RUN", 0x2522), (self.last.state, self.last.dbs["D"].get("w")))

    def test_a_loop_one_too_far_says_the_callers(self):
        blocks = ('FUNCTION "Sum" : Int\nVAR_INPUT last : Int; END_VAR\nVAR_IN_OUT v : Array[0..9] of Int; END_VAR\n'
                  'VAR_TEMP i : Int; END_VAR\nBEGIN\n#Sum := 0;\nFOR #i := 0 TO #last DO\n#Sum := #Sum + #v[#i];\nEND_FOR;\n'
                  "END_FUNCTION\n")
        self.one("index", 8, 'index 10 (#i) is outside #v [0..9]', '"D".n := "Sum"(last := 10, v := "D".a);', blocks)
        self.assertEqual(['"Main" line 3'], self.last.sanitizer.findings()[0]["calls"])

    def test_any_fault_has_its_place_and_callers(self):
        # what no check of the sanitizer sees: a name that is nothing, two calls deep and inside an IF
        blocks = ('FUNCTION "In" : Void\nBEGIN\n"D".z := 1;\nIF "D".z = 1 THEN\n  "D".z := "Nowhere";\nEND_IF;\nEND_FUNCTION\n'
                  'FUNCTION "Out" : Void\nBEGIN\n;\n"In"();\nEND_FUNCTION\n')
        self.one("fault", 5, '"Nowhere" is not a DB', '\n"Out"();', blocks)
        found = self.last.sanitizer.findings()[0]
        self.assertEqual(("In", ['"Out" line 11', '"Main" line 4'], "error"), (found["block"], found["calls"], found["severity"]))
        self.assertTrue(found["file"].endswith("Blocks.scl"))
        plain = self.cpu('\n"Out"();', blocks)  # the same without the sanitizer
        self.assertEqual((5, "In", found["calls"]), (plain.fault["line"], plain.fault["block"], plain.fault["calls"]))
        plain.resume()
        self.assertEqual((None, "RUN"), (plain.fault, plain.state))
        self.one("fault", 3, "only that TIA project has it", '"D".w := "Tag__639343998384033017";')

    def test_what_stopped_it_is_listed_once(self):
        self.one("index", 3, "is outside", '"D".i := 10; "D".a["D".i] := 1;')  # the check's report, not the fault's too
        self.assertIs(self.last.fault, next(iter(self.last.sanitizer.found.values())))
        self.one("division", 3, '"D".z is 0', '"D".i := "D".n / "D".z;')  # the two say it in other words
        self.assertTrue(self.last.sanitizer.findings()[0]["stop"])

    def test_overflow_where_it_is_computed_and_where_it_is_stored(self):
        self.one("overflow", 4, "Int * Int gives 90000", '"D".i := 300;\n"D".d := "D".i * "D".i;')
        self.one("overflow", 4, "is a USInt (0..255): 300 does not fit", '"D".i := 300;\n"D".u := "D".i;')
        self.assertEqual([], self.found('"D".i := 300; "D".d := INT_TO_DINT("D".i) * "D".i; "D".i := "D".i + 1;'))
        self.assertEqual([], self.found('"D".w := 16#FFFF; "D".w := SHL(IN := "D".w, N := 4); "D".w := NOT "D".w;'))

    def test_a_counter_is_reported_once_with_how_often(self):
        found = self.found('"D".u := "D".u + 100;', cycles=20)
        self.assertEqual(1, len({f[1] for f in found}))
        self.assertRegex(found[0][2], r"\d times")

    def test_conversion_division_and_strings(self):
        self.one("conversion", 3, "DInt_TO_Int: 70000", '"D".d := 70000; "D".i := DINT_TO_INT("D".d);')
        self.one("division", 3, '"D".z is 0', '"D".i := "D".n / "D".z;')
        self.assertEqual("STOP", self.last.state)
        self.one("string", 3, "is a String[4]: 8 characters are cut to 4", '"D".s := "D".long;')
        self.assertEqual("abcd", self.last.read('"D".s'))

    def test_what_nothing_wrote(self):
        self.one("unset", 4, "#t is read before", 'IF "D".b THEN #t := 1; END_IF;\n"D".i := #t;', temps="t : Int;")
        self.assertEqual([], self.found('#t := 1; "D".i := #t; #t += 1;', temps="t : Int;"))
        blocks = ('FUNCTION "Out" : Int\nVAR_INPUT go : Bool; END_VAR\nVAR_OUTPUT o : Int; END_VAR\nBEGIN\n'
                  "IF #go THEN #o := 1; #Out := 2; RETURN; END_IF;\nEND_FUNCTION\n")
        call = '"D".i := "Out"(go := {}, o => "D".n);'
        self.assertEqual([], self.found(call.format("TRUE"), blocks))
        found = [f[2] for f in self.found(call.format("FALSE"), blocks)]
        self.assertEqual(2, len(found))
        self.assertIn('"Out" returned without writing its', found[0])

    def test_a_temporary_filled_by_a_call_is_written(self):
        blocks = 'FUNCTION "Give" : Void\nVAR_OUTPUT o : Int; END_VAR\nBEGIN\n#o := 1;\nEND_FUNCTION\n'
        self.assertEqual([], self.found('"Give"(o => #t); "D".i := #t;', blocks, "t : Int;"))

    def test_off_nothing_changes(self):
        cpu = self.cpu('"D".i := 300; "D".u := "D".i;')
        self.assertIsNone(cpu.sanitizer)
        self.assertEqual(("RUN", 44), (cpu.state, cpu.read('"D".u')))

    def test_the_command_fails_with_the_place(self):
        folder, said = self.folder('"D".i := 300;\n"D".u := "D".i;'), io.StringIO()
        with contextlib.redirect_stdout(said):
            self.assertEqual(0, command.main(["check", str(folder)]))
            self.assertEqual(1, command.main(["check", str(folder), "--sanitize"]))
        self.assertRegex(said.getvalue(), r"Main\.scl:4.*does not fit")


class Profiler(Case):
    MAIN = 'FOR #k := 0 TO 9 DO\n"D".a[#k] := "D".a[#k] + 1;\nEND_FOR;\n"D".n := "Slow"(x := "D".n);\n"D".i := 1;'
    SLOW = ('FUNCTION "Slow" : Int\nVAR_INPUT x : Int; END_VAR\nVAR_TEMP k : Int; END_VAR\nBEGIN\n#Slow := #x;\n'
            "FOR #k := 1 TO 200 DO\n#Slow := #Slow + 1;\n#Slow := #Slow - 1;\nEND_FOR;\nEND_FUNCTION\n")

    def test_counts_are_exact_and_the_slow_block_leads(self):
        found = self.cpu(self.MAIN, self.SLOW, "k : Int;", cycles=5, profile=True).profiler.result()
        self.assertEqual((5, "softplc"), (found["cycles"], found["source"]))
        self.assertEqual(["Slow", "Main"], [b["block"] for b in found["blocks"]])
        self.assertEqual([5, 5], [b["calls"] for b in found["blocks"]])
        self.assertAlmostEqual(1.0, sum(b["self"] for b in found["blocks"]), 6)
        main = found["blocks"][1]
        self.assertGreater(main["total"], 0.99)
        self.assertLess(main["self"], 0.5)
        self.assertEqual({7: 1000, 8: 1000}, {x["line"]: x["count"] for x in found["lines"] if x["line"] in (7, 8) and x["block"] == "Slow"})
        memory = {m["name"]: (m["reads"], m["writes"]) for m in found["memory"]}
        self.assertEqual((50, 50), memory['"D".a[…]'])
        self.assertEqual((0, 5), memory['"D".i'])
        self.assertIn('Slow:7', profiler.text(found))

    def test_the_command(self):
        folder, said = self.folder(self.MAIN, self.SLOW, "k : Int;"), io.StringIO()
        with contextlib.redirect_stdout(said):
            self.assertEqual(0, command.main(["profile", str(folder), "--cycles", "3", "--json"]))
        self.assertEqual(3, json.loads(said.getvalue().splitlines()[-1])["cycles"])


if __name__ == "__main__":
    unittest.main()
