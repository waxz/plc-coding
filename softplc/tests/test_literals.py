"""Date, time and text literals, and a data block by its number: the same in both backends."""
import unittest

from softplc import program
from softplc.cpu import Cpu
from softplc.values import Unsupported

from tests.test_compact_putget import backends
from tests.test_cpp import written

TEXT = """FUNCTION_BLOCK "L"
VAR
    s : DTL := DTL#1990-01-11-00:00:02.25; n : UInt; m : UDInt; w : USInt; t : Time; five : S5Time; ns : LInt; text : WString; got : Word;
END_VAR
BEGIN
    #n := DATE_TO_UINT(DTL_TO_DATE(#s)) + DATE_TO_UINT(D#1990-01-02);
    #m := TOD_TO_UDINT(DTL_TO_TOD(#s)) + TOD_TO_UDINT(TOD#00:00:01);
    #w := #s.WEEKDAY;
    #t := T#5s-T#2s;
    #five := S5T#1m30s;
    #ns := LTIME_TO_LINT(LT#1s2ms);
    #text := WSTRING#'a$0062';
    %DB7.DBW0 := 16#0102;
    #got := "Std".DBW0;
END_FUNCTION_BLOCK
DATA_BLOCK "L_DB" "L" BEGIN END_DATA_BLOCK
DATA_BLOCK "Std"
{ S7_Optimized_Access := 'FALSE' }
STRUCT a : Array[0..3] of Byte; END_STRUCT;
BEGIN END_DATA_BLOCK
ORGANIZATION_BLOCK "Main" BEGIN "L_DB"(); END_ORGANIZATION_BLOCK
"""


class Literals(unittest.TestCase):
    def test_values(self):
        with written({"Main.scl": TEXT}) as folder:
            for name, kind in ((k.__name__, k) for k in backends()):
                with self.subTest(name):
                    loaded = program.load(folder)
                    loaded.numbers["Std"] = 7
                    cpu = kind(loaded).start()
                    cpu.cycle()
                    self.assertEqual("RUN", cpu.state, cpu.reason)
                    found = {key.replace('"', "").partition(".")[2]: get() for key, get, _, _ in cpu.leaves() if "L_DB" in key}
                    for key, value in dict(n=11, m=3250, w=5, t=3000, five=0x1900, ns=1002000000, text="ab", got=0x0102).items():
                        self.assertEqual(value, found[key], key)

    def test_the_bytes_of_wide_texts_and_long_times(self):
        text = """FUNCTION_BLOCK "S"
VAR
    a : STRUCT w : WString[3]; c : WChar; t : LTime; END_STRUCT; b : STRUCT w : WString[3]; c : WChar; t : LTime; END_STRUCT;
    raw : Array[0..31] of Byte; p : DInt; r : Int;
END_VAR
BEGIN
    #a.w := WSTRING#'ab'; #a.c := WCHAR#'c'; #a.t := LT#2ms;
    #p := 0; #r := Serialize(SRC_VARIABLE := #a, DEST_ARRAY => #raw, POS := #p);
    #p := 0; #r := Deserialize(SRC_ARRAY := #raw, DEST_VARIABLE => #b, POS := #p);
END_FUNCTION_BLOCK
DATA_BLOCK "S_DB" "S" BEGIN END_DATA_BLOCK
ORGANIZATION_BLOCK "Main" BEGIN "S_DB"(); END_ORGANIZATION_BLOCK
"""
        with written({"Main.scl": text}) as folder:
            for kind in backends():
                with self.subTest(kind.__name__):
                    cpu = kind(program.load(folder)).start()
                    cpu.cycle()
                    self.assertEqual("RUN", cpu.state, cpu.reason)
                    found = {key.replace('"', "").partition(".")[2]: get() for key, get, _, _ in cpu.leaves()}
                    raw = bytes(found[f"raw[{n}]"] for n in range(20))
                    self.assertEqual(b"\0\3\0\2\0a\0b\0\0\0c" + (2_000_000).to_bytes(8, "big"), raw)
                    self.assertEqual(("ab", "c", 2), (found["b.w"], found["b.c"], found["b.t"]))

    def test_a_reserved_name_is_said(self):
        with written({"P.scl": 'FUNCTION_BLOCK "P"\nVAR\n    tod : Int;\nEND_VAR\nBEGIN\n    #tod := 1;\nEND_FUNCTION_BLOCK\n'}) as folder:
            self.assertIn("tod is a reserved word", program.load(folder).problems[0])

    def test_what_is_not_modelled_is_named(self):
        with written({"Main.scl": TEXT.replace("LT#1s2ms", "LT#5us")}) as folder:
            loaded = program.load(folder)
            loaded.numbers["Std"] = 7
            cpu = Cpu(loaded).start()
            try:
                cpu.cycle()
            except Unsupported as error:
                self.assertIn("LTime", str(error))
            else:
                self.assertIn("LTime", cpu.reason)


if __name__ == "__main__":
    unittest.main()
