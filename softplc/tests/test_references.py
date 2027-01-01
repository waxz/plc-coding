"""REF_TO, REF(), ^ and NULL: the same in both backends."""
import unittest

from softplc import program
from softplc.values import Unsupported

from tests.test_compact_putget import backends
from tests.test_cpp import written

TYPES = """TYPE "Motor"
STRUCT
    speed : Int; name : String[8]; axis : Array[1..3] of Int; inner : STRUCT on : Bool; END_STRUCT;
END_STRUCT;
END_TYPE
DATA_BLOCK "D"
{ S7_Optimized_Access := 'TRUE' }
VAR
    m : Array[0..2] of "Motor"; total : DInt; w : Word;
END_VAR
BEGIN END_DATA_BLOCK
"""


def block(body, static="", temp="", more=""):
    return TYPES + more + f"""FUNCTION_BLOCK "R"
VAR
    {static} n : Int;
END_VAR
VAR_TEMP
    {temp} i : Int;
END_VAR
BEGIN
{body}
END_FUNCTION_BLOCK
DATA_BLOCK "R_DB" "R" BEGIN END_DATA_BLOCK
ORGANIZATION_BLOCK "Main" BEGIN "R_DB"(); END_ORGANIZATION_BLOCK
"""


class References(unittest.TestCase):
    def after(self, text, expected, state="RUN", cycles=1):
        """Both backends, run over this; the values they must have then. Returns why each stopped."""
        why = []
        with written({"Main.scl": text}) as folder:
            for kind in backends():
                with self.subTest(kind.__name__):
                    loaded = program.load(folder)
                    self.assertEqual([], loaded.problems)
                    cpu = kind(loaded).start()
                    for _ in range(cycles):
                        cpu.cycle()
                    self.assertEqual(state, cpu.state, cpu.reason)
                    found = {key.replace('"', "").replace("R_DB.", ""): get() for key, get, _, _ in cpu.leaves()}
                    for key, value in expected.items():
                        self.assertEqual(value, found[key], key)
                    why.append(str(cpu.reason))
        return why

    def test_elementary_members_elements_and_bits(self):
        self.after(block("""
    #p := REF(#n); #p^ := 5; #n := #n + 1; #got := #p^ * 2; #p^ += 1;
    #m := REF("D".m[#i + 1]);
    #m^.speed := 70000; #m^.name := 'pump'; #m^.axis[2] := 9; #m^.inner.on := TRUE;
    #e := REF(#m^.axis[3]); #e^ := #m^.axis[2] + 1;
    #all := REF("D".m[2].axis); #all^[1] := 4;
    #w := REF("D".w); #w^.%X3 := TRUE;
    #copy := #m^;""", 'got : Int; copy : "Motor";', 'p : REF_TO Int; m : REF_TO "Motor"; e : REF_TO Int; w : REF_TO Word; all : REF_TO Array[1..3] of Int;'),
                   {"n": 7, "got": 12, "D.m[1].speed": 4464, "D.m[1].name": "pump", "D.m[1].axis[1]": 9, "D.m[1].inner.on": True,
                    "D.m[1].axis[2]": 10, "D.m[2].axis[0]": 4, "D.w": 8, "copy.axis[2]": 10, "copy.speed": 4464, "D.m[0].speed": 0})

    def test_it_follows_the_variable_when_the_whole_structure_is_assigned(self):
        self.after(block('#p := REF("D".m[0].speed); #one.speed := 3; "D".m[0] := #one; #n := #p^; #p^ := 8;', temp='p : REF_TO Int;',
                         static='one : "Motor";'), {"n": 3, "D.m[0].speed": 8, "one.speed": 3})

    def test_null_and_equality(self):
        self.after(block("""
    #a := #p = NULL; #p := REF(#n); #q := REF(#n); #b := #p <> NULL; #c := #p = #q; #q := REF(#k); #d := #p = #q;
    #q := NULL; IF #q = NULL THEN #k := 1; END_IF;""", "a : Bool; b : Bool; c : Bool; d : Bool; k : Int;", "p : REF_TO Int; q : REF_TO Int;"),
                   {"a": True, "b": True, "c": True, "d": False, "k": 1})

    def test_null_stops_the_cpu(self):
        for body in ("#p^ := 1;", "#n := #p^;"):
            for why in self.after(block(body, temp="p : REF_TO Int;"), {"n": 0}, "STOP"):
                self.assertIn("NULL", why)

    def test_through_blocks(self):
        more = """FUNCTION "Add" : Void
VAR_INPUT
    to : REF_TO DInt; motor : REF_TO "Motor";
END_VAR
BEGIN
    #to^ := #to^ + #motor^.speed;
END_FUNCTION
FUNCTION "Pick" : REF_TO "Motor"
VAR_INPUT
    i : Int;
END_VAR
BEGIN
    IF #i > 2 THEN #Pick := NULL; ELSE #Pick := REF("D".m[#i]); END_IF;
END_FUNCTION
"""
        self.after(block("""
    #m := "Pick"(2); #m^.speed := 6; #none := "Pick"(3) = NULL;
    "Add"(to := REF("D".total), motor := #m);""", "m : REF_TO \"Motor\"; none : Bool;", more=more),
                   {"D.total": 18, "D.m[2].speed": 6, "none": True}, cycles=3)

    def test_kept_from_cycle_to_cycle(self):
        self.after(block("IF #p = NULL THEN #p := REF(#n); END_IF; #p^ := #p^ + 1;", "p : REF_TO Int;"), {"n": 4}, cycles=4)

    def test_what_has_no_reference_is_named(self):
        for body in ("#p := REF(%MW10);", '#p := REF("D".m[5].speed);'):
            with written({"Main.scl": block(body, temp="p : REF_TO Int;")}) as folder:
                for kind in backends():
                    with self.subTest(f"{kind.__name__}: {body}"):
                        try:
                            cpu = kind(program.load(folder)).start()
                            cpu.cycle()
                        except Unsupported as error:
                            self.assertIn("REF", str(error))
                        else:
                            self.assertEqual("STOP", cpu.state)


if __name__ == "__main__":
    unittest.main()
