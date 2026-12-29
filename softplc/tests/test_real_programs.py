"""What programs pulled from real TIA projects use: struct copies, GOTO, nested comments, DTL and the clock, tags of a
PLC data type, arrays sized by constants, instruction instance DBs, and types that are declared but not run."""
import shutil
import tempfile
import unittest
from pathlib import Path

from softplc import program
from softplc.compile import check, errors_of
from softplc.cpu import Cpu

TAGS = """<?xml version="1.0" encoding="utf-8"?><Document><SW.Tags.PlcTagTable ID="0"><AttributeList><Name>T</Name>
</AttributeList><ObjectList><SW.Tags.PlcTag ID="1" CompositionName="Tags"><AttributeList>
<DataTypeName>"Axis_type"</DataTypeName><LogicalAddress>%Q10.0</LogicalAddress><Name>axis</Name></AttributeList>
</SW.Tags.PlcTag></ObjectList></SW.Tags.PlcTagTable></Document>"""
AXIS = """TYPE "Axis_type"
VERSION : 0.1
   STRUCT
      on : Bool;
      home : Bool;
      mode : Byte;
      speed : Int;
      place : DInt;
   END_STRUCT;
END_TYPE
"""


class RealPrograms(unittest.TestCase):
    def cpu(self, main, data="x : Int;", blocks="", tags=False):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        (folder / "D.db").write_text(f'DATA_BLOCK "D"\nVAR\n{data}\nEND_VAR\nBEGIN\nEND_DATA_BLOCK\n', encoding="utf-8")
        (folder / "Main.scl").write_text(f'{blocks}\nORGANIZATION_BLOCK "Main" {{ S7_Optimized_Access := \'TRUE\' }}\n{main}\nEND_ORGANIZATION_BLOCK\n',
                                         encoding="utf-8")
        if tags:
            (folder / "T.xml").write_text(TAGS, encoding="utf-8")
            (folder / "Axis.udt").write_text(AXIS, encoding="utf-8")
        self.errors = [f["message"] for f in errors_of(check(folder))]
        self.assertEqual([], self.errors)
        cpu = Cpu(program.load(folder)).start()
        cpu.cycle()
        self.assertEqual("RUN", cpu.state, cpu.reason)
        return cpu

    def test_an_assignment_copies_a_struct_and_an_array(self):
        cpu = self.cpu('BEGIN\n"D".a := "D".b;\n"D".b.x := 5;\n"D".b.l[1] := 6;\n"D".m := "D".l;\n"D".l[0] := 7;',
                       "a : Struct\nx : Int;\nl : Array[0..1] of Int;\nEND_STRUCT;\n"
                       "b : Struct\nx : Int;\nl : Array[0..1] of Int;\nEND_STRUCT;\n"
                       "l : Array[0..1] of Int;\nm : Array[0..1] of Int;")
        self.assertEqual([0, 0, 5, 0, 7], [cpu.read(f'"D".{p}') for p in ("a.x", "a.l[1]", "b.x", "m[0]", "l[0]")])

    def test_an_input_is_a_copy_and_an_in_out_is_not(self):
        cpu = self.cpu('BEGIN\n"F"(i := "D".l, io := "D".m);', "l : Array[0..1] of Int;\nm : Array[0..1] of Int;",
                       'FUNCTION "F" : Void\nVAR_INPUT\ni : Array[0..1] of Int;\nEND_VAR\nVAR_IN_OUT\n'
                       "io : Array[*] of Int;\nEND_VAR\nBEGIN\n#i[0] := 3;\n#io[UPPER_BOUND(ARR := #io, DIM := 1)] := 4;\n"
                       "END_FUNCTION")
        self.assertEqual(([0, 0], [0, 4]), (cpu.read('"D".l'), cpu.read('"D".m')))

    def test_goto_forward_out_of_an_if_and_back(self):
        cpu = self.cpu('BEGIN\n"D".x := 0;\nEND_AGAIN: "D".x := "D".x + 1;\nIF "D".x < 5 THEN\nGOTO END_AGAIN;\nEND_IF;\n'
                       'GOTO DONE;\n"D".x := 100;\nDONE:\n"D".x := "D".x + 10;')
        self.assertEqual(15, cpu.read('"D".x'))

    def test_comments_nest(self):
        cpu = self.cpu('BEGIN\n(* IF #gone THEN (* once *) "D".x := 1;\nEND_IF; *)\n"D".x := 2;')
        self.assertEqual(2, cpu.read('"D".x'))

    def test_a_member_written_with_a_hash(self):
        self.assertEqual(3, self.cpu('BEGIN\n"D".#x := 3;').read('"D".x'))

    def test_the_clock_and_dtl(self):
        cpu = self.cpu('VAR_TEMP\nr : Int;\nEND_VAR\nBEGIN\n#r := RD_SYS_T("D".now);\n'
                       'IF "D".first.YEAR = 1970 THEN\n"D".first := "D".now;\nEND_IF;\n'
                       '"D".passed := T_DIFF(IN1 := "D".now, IN2 := "D".first);\n'
                       '"D".later := T_ADD(IN1 := "D".first, IN2 := T#1D);\n'
                       '"D".day := T_DIFF(IN1 := "D".later, IN2 := "D".first);',
                       "now : DTL;\nfirst : DTL;\nlater : DTL;\npassed : Time;\nday : Time;")
        cpu.advance(2)
        self.assertEqual((2000, 86400000), (cpu.read('"D".passed'), cpu.read('"D".day')))

    def test_a_tag_of_a_plc_data_type_is_its_bytes(self):
        cpu = self.cpu('BEGIN\n"axis".home := TRUE;\n"axis".mode := 16#7;\n"axis".speed := -2;\n"axis".place := 258;\n'
                       '"D".speed := "axis".speed;\n"D".all := "axis";', 'speed : Int;\nall : "Axis_type";', tags=True)
        self.assertEqual("0207fffe00000102", cpu.outputs[10:18].hex())
        cpu.outputs[12:14] = b"\0\x09"
        self.assertEqual((-2, -2, 9), (cpu.read('"D".speed'), cpu.read('"D".all.speed'), cpu.read('"axis".speed')))

    def test_an_array_sized_by_a_constant(self):
        cpu = self.cpu('BEGIN\n"F_DB"();\n"D".x := "F_DB".l[4];',
                       blocks='FUNCTION_BLOCK "F"\nVAR\nl : Array[1..#SIZE] of Int;\n'
                              "END_VAR\nVAR CONSTANT\nHALF : Int := 4;\nSIZE : Int := #HALF;\nEND_VAR\nBEGIN\n#l[4] := 8;\n"
                              'END_FUNCTION_BLOCK\nDATA_BLOCK "F_DB"\n"F"\nBEGIN\nEND_DATA_BLOCK')
        self.assertEqual(8, cpu.read('"D".x'))

    def test_the_instance_db_of_an_instruction(self):
        cpu = self.cpu('BEGIN\n"Wait".TON(IN := TRUE, PT := T#50MS);\nIF "Wait".Q THEN\n"D".x := 1;\nEND_IF;\n'
                       '"Edge"(CLK := TRUE);\nIF "Edge".Q THEN\n"D".edges := "D".edges + 1;\nEND_IF;',
                       "x : Int;\nedges : Int;",
                       'DATA_BLOCK "Wait"\n{InstructionName := \'IEC_TIMER\'}\nAUTHOR : Simatic\nNAME : IEC_TMR\nVERSION : 1.0\n'
                       "NON_RETAIN\nIEC_TIMER\n\nBEGIN\n\nEND_DATA_BLOCK\n"
                       'DATA_BLOCK "Edge"\nNON_RETAIN\nR_TRIG\nBEGIN\nEND_DATA_BLOCK')
        self.assertEqual(0, cpu.read('"D".x'))
        cpu.advance(0.1)
        self.assertEqual((1, 1), (cpu.read('"D".x'), cpu.read('"D".edges')))

    def test_one_parameter_without_its_name(self):
        cpu = self.cpu('BEGIN\n"D".x := "Twice"(21);', blocks='FUNCTION "Twice" : Int\nVAR_INPUT\nn : Int;\nEND_VAR\n'
                       "BEGIN\n#Twice := 2 * #n;\nEND_FUNCTION")
        self.assertEqual(42, cpu.read('"D".x'))

    def test_a_type_that_is_not_run_stops_only_where_it_is_used(self):
        blocks = ('FUNCTION_BLOCK "F"\nVAR_INPUT\ngo : Bool;\nEND_VAR\nVAR\npower : MC_Power;\nEND_VAR\nBEGIN\n'
                  'IF #go THEN\n#power(Enable := TRUE);\nEND_IF;\nEND_FUNCTION_BLOCK\nDATA_BLOCK "F_DB"\n"F"\nBEGIN\nEND_DATA_BLOCK')
        cpu = self.cpu('BEGIN\n"F_DB"(go := "D".go);', "go : Bool;", blocks)
        cpu.write('"D".go', True)
        cpu.cycle()
        self.assertEqual("STOP", cpu.state)
        self.assertIn("MC_Power", cpu.reason)


if __name__ == "__main__":
    unittest.main()
