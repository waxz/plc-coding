"""AT overlays, "DB".DBW0, PEEK and POKE: a variable's bytes in S7's standard layout, the same in both backends."""
import tempfile
import unittest
from pathlib import Path

from softplc import cpp, program
from softplc.cpu import Cpu
from softplc.values import Unsupported

try:
    cpp.compiler()
    HAVE = True
except Unsupported:
    HAVE = False

PROGRAM = """TYPE "Head"
VERSION : 0.1
STRUCT
    kind : Byte; on : Bool; off : Bool; length : Int; value : Real;
END_STRUCT;
END_TYPE
DATA_BLOCK "Raw"
{ S7_Optimized_Access := 'FALSE' }
VERSION : 0.1
VAR
    bytes : Array[0..15] of Byte; w : Word; head : "Head"; flags : Array[0..15] of Bool;
END_VAR
BEGIN
END_DATA_BLOCK
FUNCTION_BLOCK "Over"
{ S7_Optimized_Access := 'FALSE' }
VAR
    w : Word; wBytes AT w : Array[0..1] of Byte; wBits AT w : Array[0..15] of Bool;
    buffer : Array[0..7] of Byte; head AT buffer : "Head";
    pair : Array[0..1] of Word; long AT pair : DWord;
    out : Word; n : Int; real : Real; kind : Byte; byteA : Byte; dw : DWord;
END_VAR
BEGIN
    #n := #n + 1;
    #wBytes[0] := 16#12; #wBytes[1] := 16#34; #wBits[0] := TRUE;
    #out := #w;
    #buffer[0] := 7; #buffer[1] := 2; #buffer[2] := 0; #buffer[3] := 10; #buffer[4] := 16#3F; #buffer[5] := 16#C0;
    #real := #head.value; #kind := #head.kind;
    #head.length += #n;
    #byteA := #buffer[3];
    #pair[0] := 16#1122; #pair[1] := 16#3344;
    #dw := #long;
    #long := #dw + 1;
END_FUNCTION_BLOCK
DATA_BLOCK "Over_DB" "Over" BEGIN END_DATA_BLOCK
DATA_BLOCK "D"
VAR
    x : Bool; b : Byte; w : Word; d : DWord; pb : Byte; pw : Word; pd : DWord; bit : Bool; m : Word; shifted : Word;
END_VAR
BEGIN
END_DATA_BLOCK
ORGANIZATION_BLOCK "Main"
BEGIN
    "Over_DB"();
    "Raw".DBW0 := 16#ABCD;
    "Raw".DBX2.3 := TRUE;
    "Raw".%DBB3 := 16#55;
    "Raw".DBD4 := 16#01020304;
    "Raw".head.length := -2;
    "Raw".head.on := TRUE;
    "Raw".flags[9] := TRUE;
    "D".x := "Raw".DBX2.3;
    "D".b := "Raw".bytes[3];
    "D".w := "Raw".DBW0;
    "D".d := "Raw".DBD4;
    "D".pb := PEEK(area := 16#84, dbNumber := 5, byteOffset := 0);
    "D".pw := PEEK_WORD(area := 16#84, dbNumber := 5, byteOffset := 4);
    POKE(area := 16#84, dbNumber := 5, byteOffset := 8, value := W#16#BEEF);
    POKE_BOOL(area := 16#84, dbNumber := 5, byteOffset := 10, bitOffset := 1, value := TRUE);
    POKE_BLK(area_src := 16#84, dbNumber_src := 5, byteOffset_src := 0, area_dest := 16#83, dbNumber_dest := 0,
             byteOffset_dest := 20, count := 8);
    "D".pd := PEEK_DWORD(area := 16#83, dbNumber := 0, byteOffset := 20);
    "D".bit := PEEK_BOOL(area := 16#83, dbNumber := 0, byteOffset := 22, bitOffset := 3);
    POKE(area := 16#83, dbNumber := 0, byteOffset := 40, value := "D".w);
    "D".m := PEEK_WORD(area := 16#83, dbNumber := 0, byteOffset := 40);
    "D".shifted := SHL(IN := PEEK_WORD(area := 16#84, dbNumber := 5, byteOffset := 0), N := 4);
END_ORGANIZATION_BLOCK
"""

STANDARD = "{ S7_Optimized_Access := 'FALSE' }\n"
TEMPS = """FUNCTION "Split" : Word
""" + STANDARD + """VAR_INPUT
    in : DWord;
    words AT in : Array[0..1] of Word;
END_VAR
VAR_TEMP
    t : Int; tBytes AT t : Array[0..1] of Byte;
END_VAR
BEGIN
    #tBytes[0] := 0; #tBytes[1] := 5;
    #Split := #words[0] + INT_TO_WORD(#t);
END_FUNCTION
DATA_BLOCK "D" VAR r : Word; END_VAR BEGIN END_DATA_BLOCK
ORGANIZATION_BLOCK "Main"
BEGIN
    "D".r := "Split"(in := DW#16#00070009);
END_ORGANIZATION_BLOCK
"""


def made(kind, text, **options):
    with tempfile.TemporaryDirectory() as folder:
        Path(folder, "Main.scl").write_text(text, encoding="utf-8")
        loaded = program.load(folder)
        loaded.numbers["Raw"] = 5
        return kind(loaded, **options).start()


def kinds():
    if not HAVE:
        return [Cpu]
    from softplc.native import NativeCpu
    return [Cpu, NativeCpu]


def values(cpu):
    return {name: get() for name, get, _, _ in cpu.leaves()}


class Memory(unittest.TestCase):
    def test_overlays_absolute_addresses_peek_and_poke(self):
        said = []
        for kind in kinds():
            cpu = made(kind, PROGRAM)
            cpu.cycle()
            cpu.cycle()
            self.assertEqual("RUN", cpu.state, cpu.reason)
            said.append(values(cpu))
            read = lambda name: cpu.read(name)  # noqa: E731
            # an overlay: big-endian, Bool 0 is bit 0 of the first byte
            self.assertEqual((0x1334, 0x1334, 1.5, 7, 12, 0x11223344),
                             tuple(read(f'"Over_DB".{n}') for n in ("w", "out", "real", "kind", "byteA", "dw")))
            self.assertEqual((True, 0x55, 0xABCD, 0x01020304, 0xAB, 0x0102, 0xABCD0855, True, 0xABCD, 0xBCD0),
                             tuple(read(f'"D".{n}') for n in ("x", "b", "w", "d", "pb", "pw", "pd", "bit", "m", "shifted")))
        for other in said[1:]:
            self.assertEqual(said[0], other)

    def test_in_temporaries_and_parameters(self):
        for kind in kinds():
            cpu = made(kind, TEMPS)
            cpu.cycle()
            self.assertEqual(("RUN", 12), (cpu.state, cpu.read('"D".r')), cpu.reason)

    def test_the_sanitizer_sees_a_variable_written_through_its_overlay(self):
        cpu = made(Cpu, TEMPS, sanitize=True)
        cpu.cycle()
        self.assertEqual([], [f["message"] for f in cpu.sanitizer.findings() if f["kind"] == "unset"])

    def test_optimized_blocks_have_no_bytes_as_in_tia(self):
        for text in (PROGRAM.replace('FUNCTION_BLOCK "Over"\n' + STANDARD, 'FUNCTION_BLOCK "Over"\n'),
                     PROGRAM.replace('DATA_BLOCK "Raw"\n' + STANDARD, 'DATA_BLOCK "Raw"\n')):
            for kind in kinds():
                with self.subTest(kind.__name__):
                    with self.assertRaises(Unsupported) as refused:
                        cpu = made(kind, text)
                        cpu.cycle()
                        if cpu.state != "RUN":
                            raise Unsupported(cpu.reason)
                    self.assertIn("optimized", str(refused.exception))

    def test_the_start_values_of_arrays(self):
        text = """DATA_BLOCK "D"
VAR a : Array[0..3] of Byte := [16#DE, 2(16#AD)]; c : Array[0..1, 0..1] of Bool := [TRUE, FALSE, FALSE, TRUE];
    s : Array[1..2] of String := ['x', 'yz']; END_VAR
BEGIN
END_DATA_BLOCK
ORGANIZATION_BLOCK "Main"
BEGIN
END_ORGANIZATION_BLOCK
"""
        for kind in kinds():
            with self.subTest(kind.__name__):
                cpu = made(kind, text)
                cpu.cycle()
                self.assertEqual([0xDE, 0xAD, 0xAD, 0], [cpu.read(f'"D".a[{n}]') for n in range(4)])
                self.assertEqual((True, False, True), (cpu.read('"D".c[0,0]'), cpu.read('"D".c[1,0]'), cpu.read('"D".c[1,1]')))
                self.assertEqual("yz", cpu.read('"D".s[2]'))

    def test_a_byte_outside_stops_the_cpu(self):
        text = PROGRAM.replace('"Raw".DBW0 := 16#ABCD;', '"Raw".DBW200 := 1;')
        for kind in kinds():
            cpu = made(kind, text)
            cpu.cycle()
            self.assertEqual("STOP", cpu.state)


class Served(unittest.TestCase):
    def test_a_structure_that_is_assigned_whole_is_read_as_it_is_now(self):
        """What the OPC UA server holds are ways to the values (Cpu.leaves), made once at the start."""
        text = """TYPE "P" STRUCT x : Int; END_STRUCT; END_TYPE
DATA_BLOCK "D" VAR a : "P"; b : "P"; l : Array[1..2] of "P"; m : Array[1..2] of "P"; now : DTL; n : Int; END_VAR BEGIN END_DATA_BLOCK
ORGANIZATION_BLOCK "Main"
VAR_TEMP s : Int; END_VAR
BEGIN
    "D".n := "D".n + 1;
    "D".b.x := "D".n; "D".a := "D".b;
    "D".m[2].x := "D".n; "D".l := "D".m;
    #s := RD_LOC_T("D".now);
END_ORGANIZATION_BLOCK
"""
        for kind in kinds():
            with self.subTest(kind.__name__):
                cpu = made(kind, text)
                self.addCleanup(cpu.close)
                served = {name: (get, put) for name, get, put, _ in cpu.leaves()}
                cpu.cycle()
                cpu.cycle()
                self.assertEqual([2, 2], [served[n][0]() for n in ('"D"."a"."x"', '"D"."l"[1]."x"')])
                self.assertGreater(served['"D"."now"."YEAR"'][0](), 2020)
                served['"D"."a"."x"'][1](9)  # what a client writes goes where the program reads
                self.assertEqual(9, cpu.read('"D".a.x'))


if __name__ == "__main__":
    unittest.main()
