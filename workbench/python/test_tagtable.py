"""Tag tables: SimaticML in and out, CSV and Excel in, and the checks.

    python -m unittest test_tagtable
"""
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path

import tagtable

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "monitor" / "tags" / "IO.xml"


def xlsx(path, rows, sheet="PLC Tags"):
    """A real .xlsx with shared strings, as Excel and TIA write them."""
    strings, index = [], {}

    def ref(text):
        if text not in index:
            index[text] = len(strings)
            strings.append(text)
        return index[text]
    sheet_rows = []
    for r, row in enumerate(rows, 1):
        cells = "".join(f'<c r="{chr(65 + c)}{r}" t="s"><v>{ref(str(v))}</v></c>' for c, v in enumerate(row))
        sheet_rows.append(f'<row r="{r}">{cells}</row>')
    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    with zipfile.ZipFile(path, "w") as book:
        book.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        book.writestr("xl/workbook.xml", f'<workbook xmlns="{main}" xmlns:r="{rel}"><sheets>'
                                         f'<sheet name="Notes" sheetId="1" r:id="rId1"/><sheet name="{sheet}" sheetId="2" r:id="rId2"/>'
                                         "</sheets></workbook>")
        book.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                      '<Relationship Id="rId1" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Target="worksheets/sheet2.xml"/>'
                      "</Relationships>")
        book.writestr("xl/worksheets/sheet1.xml", f'<worksheet xmlns="{main}"><sheetData/></worksheet>')
        book.writestr("xl/worksheets/sheet2.xml", f'<worksheet xmlns="{main}"><sheetData>{"".join(sheet_rows)}</sheetData></worksheet>')
        book.writestr("xl/sharedStrings.xml", f'<sst xmlns="{main}">' + "".join(f"<si><t>{s}</t></si>" for s in strings) + "</sst>")


class SimaticML(unittest.TestCase):
    def test_a_table_round_trip_keeps_everything(self):
        name, rows = tagtable.read(EXAMPLE)
        self.assertEqual(("IO", 7), (name, len(rows)))
        self.assertEqual({"name": "Start", "type": "Bool", "address": "%M0.0"},
                         {k: rows[0][k] for k in ("name", "type", "address")})
        text = tagtable.write(name, rows)
        again_name, again = tagtable.read(text.encode())
        plain = lambda found: [{k: v for k, v in r.items() if k != "comments"} for r in found]  # noqa: E731
        self.assertEqual((name, plain(rows)), (again_name, plain(again)))
        self.assertEqual(text, tagtable.write(again_name, again))  # in TIA's shape, writing it again changes nothing

    def test_comments_in_two_languages_flags_and_constants(self):
        rows = [{"name": "Start", "type": "Bool", "address": "%I0.0", "comment": "Start button",
                 "comments": {"en-US": "old", "de-DE": "Starttaster"}, "accessible": True, "visible": True, "writable": False},
                {"name": "MaxSpeed", "type": "Int", "value": "1500", "constant": True, "comment": ""}]
        text = tagtable.write("Panel & IO", rows)
        self.assertIn("<Name>Panel &amp; IO</Name>", text)
        self.assertIn("<ExternalWritable>false</ExternalWritable>", text)
        self.assertIn('CompositionName="UserConstants"', text)
        name, back = tagtable.read(text.encode())
        self.assertEqual("Panel & IO", name)
        self.assertEqual({"en-US": "Start button", "de-DE": "Starttaster"}, back[0]["comments"])
        self.assertFalse(back[0]["writable"])
        self.assertEqual(("1500", True), (back[1]["value"], back[1]["constant"]))

    def test_an_empty_table(self):
        self.assertEqual(("Default tag table", []), tagtable.read(tagtable.write("Default tag table", []).encode()))


    def test_tias_own_export_is_written_back_byte_for_byte(self):
        """Panel.xml as TIA V21 exported it (2026-12-28, DocumentInfo removed as a pull does)."""
        exported = Path(__file__).with_name("testdata") / "Panel_tia_v21.xml"
        text = exported.read_text(encoding="utf-8")
        self.assertEqual(text, tagtable.write(*tagtable.read(text.encode())))


class Imports(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.folder)

    def test_tias_excel_export_with_two_tables(self):
        path = self.folder / "PLCTags.xlsx"
        xlsx(path, [tagtable.TIA_HEADER,
                    ["Start", "IO", "Bool", "%I0.0", "Start button", "True", "True", "False"],
                    ["Speed", "Drives", "Int", "%IW64", "", "True", "True", "True"],
                    ["Lamp", "IO", "Bool", "%Q0.0", "", "True", "True", "True"]])
        tables = tagtable.import_file(path)
        self.assertEqual(["IO", "Drives"], list(tables))
        self.assertEqual(["Start", "Lamp"], [r["name"] for r in tables["IO"]])
        self.assertFalse(tables["IO"][0]["writable"])
        self.assertEqual("Start button", tables["IO"][0]["comment"])

    def test_a_simple_csv_with_semicolons_and_no_percent(self):
        path = self.folder / "io.csv"
        path.write_text("Tag;Type;Address;Description\nStart;Bool;I0.0;Start button\nCount;DInt;MD10;\n", encoding="cp1252")
        tables = tagtable.import_file(path)
        self.assertEqual([("Start", "%I0.0"), ("Count", "%MD10")], [(r["name"], r["address"]) for r in tables[""]])

    def test_a_constant_has_a_value_and_no_address(self):
        path = self.folder / "c.csv"
        path.write_text("Name,Data Type,Value\nMaxSpeed,Int,1500\n", encoding="utf-8")
        row = tagtable.import_file(path)[""][0]
        self.assertTrue(row["constant"])
        self.assertEqual("1500", row["value"])

    def test_no_name_column_is_said_plainly(self):
        path = self.folder / "x.csv"
        path.write_text("a,b\n1,2\n", encoding="utf-8")
        with self.assertRaises(ValueError) as raised:
            tagtable.import_file(path)
        self.assertIn("no Name column", str(raised.exception))

    def test_export_and_import_again(self):
        name, rows = tagtable.read(EXAMPLE)
        path = self.folder / "io.csv"
        path.write_text(tagtable.export_csv(name, rows), encoding="utf-8-sig")
        back = tagtable.import_file(path)
        self.assertEqual([r["address"] for r in rows], [r["address"] for r in back[name]])

    def test_the_command_line_writes_one_file_per_table(self):
        source = self.folder / "tags.xlsx"
        xlsx(source, [["Name", "Path", "Data Type", "Logical Address"], ["A", "IO", "Bool", "%I0.0"], ["B", "Drives", "Int", "%MW2"]])
        code = tagtable.main(["import", str(source), "-o", str(self.folder / "tags")])
        self.assertEqual(0, code)
        self.assertEqual(["Drives.xml", "IO.xml"], sorted(p.name for p in (self.folder / "tags").iterdir()))
        self.assertEqual("IO", tagtable.read(self.folder / "tags" / "IO.xml")[0])


class Checks(unittest.TestCase):
    def messages(self, rows, others=()):
        return [(f["row"], f["field"], f["severity"], f["message"]) for f in tagtable.check(rows, others)]

    def test_the_usual_mistakes(self):
        rows = [{"name": "Start", "type": "Bool", "address": "%I0.0"},
                {"name": "start", "type": "Bool", "address": "%I0.1"},       # the same name, other case
                {"name": "Bad", "type": "Bool", "address": "%M0.8"},         # bit 8
                {"name": "Wide", "type": "DInt", "address": "%MW10"},        # 32 bits at a word
                {"name": "Over", "type": "Int", "address": "%MW10"},         # shares memory with Wide
                {"name": "TON", "type": "Bool", "address": "%M1.0"},         # works only in quotes
                {"name": "", "type": "Bool", "address": "%M2.0"},
                {"name": "InDb", "type": "Int", "address": "%DB1.DBW0"}]
        found = self.messages(rows)
        fields = {(r, field, severity) for r, field, severity, _ in found}
        self.assertIn((1, "name", "error"), fields)
        self.assertIn((2, "address", "error"), fields)
        self.assertIn((3, "address", "error"), fields)
        self.assertIn((4, "address", "warning"), fields)
        self.assertIn((5, "name", "warning"), fields)
        self.assertIn((6, "name", "error"), fields)
        self.assertIn((7, "address", "error"), fields)
        self.assertNotIn(0, {r for r, *_ in found})

    def test_clashes_with_the_plcs_other_tables(self):
        found = self.messages([{"name": "Lamp", "type": "Bool", "address": "%Q0.0"}],
                              [{"name": "Lamp", "type": "Bool", "address": "%Q0.0"}])
        self.assertTrue(any("another table" in m for *_, m in found), found)

    def test_the_example_table_gives_only_its_known_warning(self):
        found = self.messages(tagtable.read(EXAMPLE)[1])
        self.assertEqual([(6, "name", "warning")], [(r, f, s) for r, f, s, _ in found])  # "Counter": only in quotes


class Memory(unittest.TestCase):
    UDT = 'TYPE "User_data_type_1"\nVERSION : 0.1\n   STRUCT\n      a : Bool;\n      b : Real;\n      c : Array[0..1] of Bool;\n   END_STRUCT;\n\nEND_TYPE\n'

    def types(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "t.udt").write_text(self.UDT, encoding="utf-8")
            return tagtable.udts(folder)

    def test_a_udt_lies_as_tia_shows_it(self):
        udt = self.types()["USER_DATA_TYPE_1"]
        # TIA's tag table, for a tag at %I2.0: a %I2.0, b %ID4, c %I8.0
        self.assertEqual([("a", 0), ("b", 16), ("c", 48)], [(m["name"], m["offset"]) for m in udt["members"]])
        self.assertEqual(64, udt["bits"])

    def test_every_row_of_an_overlap_is_told(self):
        rows = [{"name": "U", "type": '"User_data_type_1"', "address": "%I2.0"},
                {"name": "Inside", "type": "Bool", "address": "%I9.0"},
                {"name": "Long", "type": "LReal", "address": "%M0.0"},
                {"name": "Reg", "type": "Int", "address": "%MW6"},
                {"name": "Free", "type": "Int", "address": "%MW8"}]
        found = tagtable.check(rows, types=self.types())
        self.assertEqual({(n, "address", "warning") for n in (0, 1, 2, 3)},
                         {(f["row"], f["field"], f["severity"]) for f in found})

    def test_types_that_do_not_belong_are_said(self):
        found = tagtable.check([{"name": "S", "type": "String", "address": "%MB0"},
                                {"name": "N", "type": '"Missing"', "address": "%M4.0"},
                                {"name": "H", "type": '"User_data_type_1"', "address": "%MW20"}], types=self.types())
        self.assertLessEqual({(0, "type"), (1, "type"), (2, "address")}, {(f["row"], f["field"]) for f in found})

    def test_a_type_without_its_quotes_is_named_and_written_in_quotes(self):
        rows = [{"name": "U", "type": "user_data_type_1", "address": "%M4.0"}, {"name": "B", "type": "Bool", "address": "%M0.0"}]
        found = tagtable.check(rows, types=self.types())
        self.assertEqual([(0, "type", "error")], [(f["row"], f["field"], f["severity"]) for f in found])
        self.assertIn('"User_data_type_1"', found[0]["message"])
        self.assertEqual(['"User_data_type_1"', "Bool"], [r["type"] for r in tagtable.quoted(rows, self.types())])

    def test_a_udt_tag_in_bit_memory_is_an_error(self):  # TIA stores it, and compiles no block that uses it
        rows = [{"name": a, "type": '"User_data_type_1"', "address": f"%{a}4.0"} for a in "MIQ"]
        self.assertEqual([(0, "address", "error")], [(f["row"], f["field"], f["severity"]) for f in tagtable.check(rows, types=self.types())])

    def test_a_udt_tag_becomes_a_data_block(self):
        rows = [{"name": "Motor", "type": '"User_data_type_1"', "address": "%M4.0"}]
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        table = Path(folder.name) / "tags" / "IO.xml"
        file = tagtable.to_block(table, rows, "Motor")
        self.assertIn('DATA_BLOCK "Motor"', file.read_text())
        with self.assertRaises(ValueError):
            tagtable.to_block(table, rows, "Motor")

    def test_the_unsaved_text_of_a_type_counts(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "t.udt"
            path.write_text(self.UDT, encoding="utf-8")
            self.assertEqual(32, tagtable.udts(folder, {str(path): self.UDT.replace("      b : Real;\n", "")})["USER_DATA_TYPE_1"]["bits"])


if __name__ == "__main__":
    unittest.main()
