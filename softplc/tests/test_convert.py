"""STRG_VAL, VAL_STRG, S_CONV, MOVE_BLK_VARIANT, the clock and addresses written in SCL, the same in both backends."""
import unittest

from softplc import program
from softplc.cpu import Cpu

from tests.test_compact_putget import backends
from tests.test_cpp import written

# (text, FORMAT, data type, value)
PARSED = [("123", 0, "Int", 123), ("  -00456", 0, "DInt", -456), ("123.45", 0, "Int", 123), ("67.89", 0, "Int", 68),
          ("00123AB", 0, "Int", 123), ("A123", 0, "Int", 0), ("++1", 0, "Int", 0), ("12345", 0, "SInt", 0), ("", 0, "Int", 0),
          ("12,345.5", 0, "Real", 12345.5), ("123,45", 1, "Real", 123.45), ("1.5E-3", 0, "Real", 1.5),
          ("1.5E-3", 2, "Real", 0.0015), ("18446744073709551615", 0, "ULInt", 18446744073709551615)]
# (number, data type, SIZE, PREC, FORMAT, what a String then holds)
WRITTEN = [("123", "UInt", 10, 0, 0, "       123"), ("0", "UInt", 10, 2, 0, "      0.00"),
           ("12345678", "UDInt", 10, 3, 1, " 12345,678"), ("-123", "Int", 10, 0, 4, "      -123"),
           ("-0.00123", "LReal", 10, 4, 4, "   -0.0012"), ("-0.00123", "LReal", 0, 4, 6, "-1.2300E-3"),
           ("123456", "DInt", 3, 0, 0, "   "), ("5", "Int", 0, 0, 4, "+5"),
           ("18446744073709551615", "ULInt", 0, 0, 0, "18446744073709551615")]


def program_text():
    declared, body = [], []
    for n, (text, format_, type_, _) in enumerate(PARSED):
        declared.append(f"t{n} : String; v{n} : {type_};")
        body.append(f"#t{n} := '{text}'; STRG_VAL(IN := #t{n}, FORMAT := W#16#{format_:04X}, P := 1, OUT => #v{n});")
    for n, (number, type_, size, precision, format_, _) in enumerate(WRITTEN):
        declared.append(f"n{n} : {type_}; s{n} : String; p{n} : UInt;")
        body.append(f"#n{n} := {number}; #s{n} := ''; #p{n} := 1; VAL_STRG(IN := #n{n}, SIZE := {size}, PREC := {precision}, "
                    f"FORMAT := W#16#{format_:04X}, P := #p{n}, OUT => #s{n});")
    return f"""FUNCTION_BLOCK "C"
VAR {" ".join(declared)}
    kept : String := 'abcdefgh'; at : UInt := 3; number : Real; word : String; a : Array[0..2] of Int := [1, 2, 3];
    b : Array[0..2] of Int; over : Int; date : Date; tod : Time_Of_Day; start : DTL; later : DTL; span : Time;
    now : DTL; status : Int; year : UInt; month : USInt; weekday : USInt; hour : USInt; done : Bool;
    whole : Int; none : Int := 3; part : Real; word2 : String := '2.25';
END_VAR
BEGIN
    {chr(10).join(body)}
    IF NOT #done THEN
        #done := TRUE;
        VAL_STRG(IN := 42, SIZE := 3, PREC := 0, FORMAT := W#16#0000, P := #at, OUT => #kept);
    END_IF;
    S_CONV(IN := '2.5', OUT => #number);
    S_CONV(IN := 'text', OUT => #word);
    #whole := STRING_TO_INT(' -42'); #none := STRING_TO_INT('x'); #part := STRING_TO_REAL(#word2);
    #over := MOVE_BLK_VARIANT(SRC := #a, COUNT := 3, SRC_INDEX := 1, DEST_INDEX := 0, DEST => #b);
    #start := CONCAT_DATE_TOD(IN1 := #date, IN2 := #tod);
    #later := T_ADD(IN1 := #start, IN2 := T#25h);
    #span := T_DIFF(IN1 := #later, IN2 := #start);
    #status := WR_SYS_T(IN := #later);
    #status := RD_SYS_T(#now);
    #year := #now.YEAR; #month := #now.MONTH; #weekday := #now.WEEKDAY; #hour := #now.HOUR;
    %MW20 := 16#1234;
    %Q2.0 := %M21.2;
END_FUNCTION_BLOCK
DATA_BLOCK "C_DB" "C" BEGIN END_DATA_BLOCK
ORGANIZATION_BLOCK "Main"
BEGIN
    "C_DB"();
END_ORGANIZATION_BLOCK
"""


class Conversions(unittest.TestCase):
    def test_in_both_backends(self):
        for make in backends():
            with self.subTest(make.__name__), written({"Main.scl": program_text()}) as folder:
                cpu = make(program.load(folder)).start()
                try:
                    cpu.cycle()
                    cpu.cycle()
                    self.assertEqual("RUN", cpu.state, cpu.reason)
                    read = lambda name: cpu.read(f'"C_DB".{name}')  # noqa: E731
                    for n, (text, format_, type_, value) in enumerate(PARSED):
                        with self.subTest(text=text, format=format_, type=type_):
                            self.assertAlmostEqual(value, read(f"v{n}"), places=4)
                    for n, (number, *_, text) in enumerate(WRITTEN):
                        with self.subTest(number=number, wanted=text):
                            self.assertEqual(text, read(f"s{n}"))
                    self.assertEqual(("ab 42fgh", 3), (read("kept"), read("at")))
                    self.assertEqual((2.5, "text"), (read("number"), read("word")))
                    self.assertEqual((-42, 0, 2.25), (read("whole"), read("none"), read("part")))
                    self.assertEqual((-32588, 0), (read("over"), read("b[0]")))  # 3 from index 1 of 3: nothing moves
                    self.assertEqual(90_000_000, read("span"))
                    # 1990-01-01 (a Monday) plus 25 hours: Tuesday the 2nd, 1 o'clock
                    self.assertEqual((1990, 1, 3, 1), (read("year"), read("month"), read("weekday"), read("hour")))
                finally:
                    cpu.close()


if __name__ == "__main__":
    unittest.main()
