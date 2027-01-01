"""The C++ program does what the interpreter does: the same scripts, step by step, and the same numbers."""
import tempfile
import unittest
from pathlib import Path

from softplc import cpp, program, script
from softplc.cpu import Cpu
from softplc.values import Unsupported

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"
TRANSLATED = ["alarms", "conveyor", "find-the-bug", "motor", "parts-queue", "temperature", "traffic-light", "monitor", "tank", "tcpstd", "tcpframe", "game"]
try:
    cpp.compiler()
    HAVE = True
except Unsupported:
    HAVE = False

ARITHMETIC = """ORGANIZATION_BLOCK "Main"
VAR_TEMP
    i : Int;
END_VAR
BEGIN
    "D".s := "D".s + 100;
    "D".u := "D".u - 1;
    "D".q := ("D".s - 7) / 3;
    "D".m := ("D".s - 7) MOD 3;
    "D".r := "D".r + 0.1;
    "D".back := REAL_TO_INT("D".r * 25.0);
    "D".w := "D".w XOR 16#F0F0;
    FOR #i := 1 TO 10 DO
        IF #i = 3 THEN CONTINUE; END_IF;
        IF #i = 8 THEN EXIT; END_IF;
        CASE #i OF
            1..2: "D".sum := "D".sum + 1;
            5: "D".sum := "D".sum + 100;
        ELSE
            "D".sum := "D".sum + 10;
        END_CASE;
    END_FOR;
    "D".big := "D".big * 3 + 1;
END_ORGANIZATION_BLOCK
"""
DATA = """DATA_BLOCK "D"
   VAR
      s : Int := 32000;
      u : USInt;
      q : DInt;
      m : DInt;
      r : Real;
      back : Int;
      w : Word := 16#1234;
      sum : DInt;
      big : DInt := 1;
   END_VAR
BEGIN
END_DATA_BLOCK
"""


@unittest.skipUnless(HAVE, "no C++ compiler")
class SameAsTheInterpreter(unittest.TestCase):
    def interpreted(self, folder, scripts):
        """The lines the native program prints, as the interpreter's results give them."""
        lines = []
        for _, text in scripts:
            cpu = Cpu(program.load(folder)).start()
            for step in script.run(cpu, text)["results"]:
                lines.append((step["ok"], step["line"]))
        return lines

    def native(self, folder, scripts):
        _, said = cpp.run(Cpu(program.load(folder)), scripts)
        return [(line.startswith("ok"), int(line[5:8])) for line in said.splitlines() if line.startswith(("ok", "FAIL"))]

    def test_the_examples(self):
        for name in TRANSLATED:
            folder = EXAMPLES / name
            scripts = [(p.name, p.read_text(encoding="utf-8")) for p in sorted((folder / "tests").glob("*.txt"))]
            with self.subTest(name):
                self.assertEqual(self.interpreted(folder, scripts), self.native(folder, scripts))

    def test_wrapping_rounding_and_control_flow(self):
        names = ["s", "u", "q", "m", "r", "back", "w", "sum", "big"]
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "Main.scl").write_text(ARITHMETIC)
            Path(folder, "D.db").write_text(DATA)
            cpu = Cpu(program.load(folder)).start()
            for _ in range(50):
                cpu.cycle()
            # 50 cycles of 10 ms, then each value as the interpreter has it
            text = "wait 0.5\n" + "".join(f'expect "D".{n} == {cpu.read(chr(34) + "D" + chr(34) + "." + n)!r} within 0\n' for n in names)
            code, said = cpp.run(Cpu(program.load(folder)), [("same", text)])
            self.assertEqual(0, code, said)

    def test_what_it_cannot_translate_is_refused(self):
        jump = 'ORGANIZATION_BLOCK "Main"\nVAR_TEMP s : DT; END_VAR\nBEGIN\nEND_ORGANIZATION_BLOCK\n'
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "Main.scl").write_text(jump)
            self.assertRaisesRegex(Unsupported, "Date_And_Time", cpp.translate, Cpu(program.load(folder)))


@unittest.skipUnless(HAVE, "no C++ compiler")
class NativeCpuTests(unittest.TestCase):
    def test_as_a_running_cpu(self):
        """The compiled library behind the same CPU the servers and the scripts use: tags in, tags out, step by step."""
        from softplc import program, script
        from softplc.cpu import Cpu
        from softplc.native import NativeCpu
        for name in ("motor", "conveyor", "traffic-light", "parts-queue", "find-the-bug"):
            folder = EXAMPLES / name
            for path in sorted((folder / "tests").glob("*.txt")):
                with self.subTest(name, script=path.name):
                    said = []
                    for make in (Cpu, NativeCpu):
                        cpu = make(program.load(folder)).start()
                        result = script.run(cpu, path.read_text(encoding="utf-8"))
                        said.append(([(r["line"], r["ok"], r.get("read")) for r in result["results"]], cpu.state,
                                     [(n, get()) for n, get, _, _ in cpu.leaves()], bytes(cpu.outputs[:16])))
                    self.assertEqual(said[0][:2], said[1][:2])
                    if said[0][1] == "RUN":  # after a fault the two stop at different points within the cycle
                        self.assertEqual(said[0][2:], said[1][2:])

    def test_stop_and_start_keep_the_values(self):
        from softplc import program
        from softplc.native import NativeCpu
        cpu = NativeCpu(program.load(EXAMPLES / "motor")).start()
        cpu.write('"Cmd".start', True)
        cpu.advance(1)
        speed = cpu.read('"Motor_DB".speed')
        cpu.stop("by the test")
        cpu.advance(1)
        self.assertEqual(speed, cpu.read('"Motor_DB".speed'))
        cpu.resume()
        cpu.advance(0.1)
        self.assertEqual(("RUN", True), (cpu.state, cpu.read('"Motor_DB".speed') >= speed))


INSTRUCTIONS = """FUNCTION_BLOCK "Try"
VAR
    w : Word; d : DWord; i : Int; by : Byte; si : SInt; r : Real; lr : LReal; back : Real; bits : DWord;
    shl : Word; shr : Word; rol : Byte; ror : DWord; neg : Int; swapped : Word; swapped4 : DWord;
    x3 : Bool; b1 : Byte; w1 : Word; out : DWord; mux : DInt; k : Int;
    asin : Real; acos : Real; atan : Real; frac : LReal;
    a : Array[1..8] of Int; b : Array[0..7] of Int; filled : Array[0..3] of Real; over : Array[0..5] of Int;
    onr : TONR; upDown : CTUD; edge : F_TRIG; n : DInt;
    ties : DInt; deco : DWord; enco : Int; demux : Array[0..3] of DInt; bounds : DInt; held : TON; heldEt : Time; loops : Int;
    etOnr : Time; qOnr : Bool; cv : Int; qu : Bool; qd : Bool; fell : DInt;
END_VAR
BEGIN
    #n := #n + 1;
    #w := 16#1234; #d := 16#89ABCDEF; #by := 16#81; #si := -2;
    #shl := SHL(IN := #w, N := 4);
    #shr := SHR(IN := #w XOR 16#FFFF, N := 3);
    #rol := ROL(IN := #by, N := 3);
    #ror := ROR(IN := #d, N := 12);
    #neg := SHL(IN := INT_TO_WORD(-1), N := 2);
    #swapped := SWAP(#w);
    #swapped4 := SWAP(IN := #d);
    #x3 := #w.%X2;
    #b1 := #d.%B1;
    #w1 := #d.%W1;
    #out.%X0 := TRUE;
    #out.%B2 := #by;
    #out.%X13 := #n MOD 2 = 1;
    #k := DINT_TO_INT(#n MOD 5);
    #mux := MUX(K := #k, IN0 := 10, IN1 := 20, IN2 := 30, INELSE := -1);
    #r := 0.5;
    #asin := ASIN(#r); #acos := ACOS(#r); #atan := ATAN(IN := #r); #frac := FRAC(-3.75);
    #bits := REAL_TO_DWORD(#r);
    #back := DWORD_TO_REAL(#bits);
    #a[DINT_TO_INT(#n MOD 8) + 1] := DINT_TO_INT(#n);
    MOVE_BLK(IN := #a[2], COUNT := 5, OUT => #b[1]);
    MOVE_BLK(IN := #b[0], COUNT := 4, OUT => #over[1]);
    UMOVE_BLK(IN := #over[0], COUNT := 4, OUT => #over[1]);
    FILL_BLK(IN := 1.5, COUNT := 3, OUT => #filled[1]);
    #onr(IN := (#n MOD 20) < 12, R := #n = 75, PT := T#300ms);
    #etOnr := #onr.ET; #qOnr := #onr.Q;
    #upDown(CU := (#n MOD 2) = 0, CD := (#n MOD 7) = 0, R := #n = 60, LD := #n = 70, PV := 5);
    #cv := #upDown.CV; #qu := #upDown.QU; #qd := #upDown.QD;
    REGION more of the instructions list
        // ROUND and X_TO_Y take a half to the even number
        #ties := ROUND(10.5) * 1000000 + ROUND(11.5) * 10000 + REAL_TO_INT(2.5) * 100 + REAL_TO_INT(-3.5);
        #deco := DECO(IN := 35);
        #enco := ENCO(IN := #d & 16#FF00);
        DEMUX(K := #k, IN := #n, OUT0 => #demux[0], OUT1 => #demux[1], OUT2 => #demux[2], OUTELSE => #demux[3]);
        (* an array's bounds *)
        #bounds := LOWER_BOUND(ARR := #a, DIM := 1) * 100 + UPPER_BOUND(ARR := #a, DIM := 1) * 10 + CountOfElements(#filled);
        #held(IN := TRUE, PT := T#1s);
        IF #n = 40 THEN RESET_TIMER(#held); END_IF;
        IF #n = 60 THEN PRESET_TIMER(PT := T#2s, TIMER := #held); END_IF;
        #heldEt := #held.ET;
        #i := 0;
    again:
        #i += 1;
        IF #i < 5 THEN GOTO again; END_IF;
        #loops := #i;
    END_REGION
    #edge(CLK := (#n MOD 3) <> 0);
    IF #edge.Q THEN #fell := #fell + 1; END_IF;
END_FUNCTION_BLOCK
DATA_BLOCK "Try_DB" "Try" BEGIN END_DATA_BLOCK
ORGANIZATION_BLOCK "Main"
BEGIN
    "Try_DB"();
END_ORGANIZATION_BLOCK
"""


def written(files):
    folder = tempfile.TemporaryDirectory()
    for name, text in files.items():
        Path(folder.name, name).write_text(text, encoding="utf-8")
    return folder


@unittest.skipUnless(HAVE, "no C++ compiler")
class Instructions(unittest.TestCase):
    """The same instructions in both backends: every value after each cycle."""

    def test_shifts_slices_blocks_math_timers_and_counters(self):
        from softplc.native import NativeCpu
        with written({"Main.scl": INSTRUCTIONS}) as folder:
            cpus = [make(program.load(folder)).start() for make in (Cpu, NativeCpu)]
            for cycle in range(100):
                for cpu in cpus:
                    cpu.cycle()
                said = [{n: get() for n, get, _, _ in cpu.leaves() if get() is not None} for cpu in cpus]
                self.assertEqual(("RUN", "RUN"), (cpus[0].state, cpus[1].state), (cpus[0].reason, cpus[1].reason))
                different = {n: (v, said[1].get(n)) for n, v in said[0].items() if said[1].get(n) != v}
                self.assertEqual({}, different, f"cycle {cycle}")
            read = lambda name: cpus[0].read('"Try_DB".' + name)
            # 16#1234 and 16#89ABCDEF
            self.assertEqual([0x2340, 0x0C, 0x3412, 0xEFCDAB89, 0xCD, 0x89AB, True],
                             [read(n) for n in ("shl", "rol", "swapped", "swapped4", "b1", "w1", "x3")])
            self.assertEqual([10120196, 8, 8, 100 + 80 + 4, 5],
                             [read(n) for n in ("ties", "deco", "enco", "bounds", "loops")])

    def test_serialize_with_variant_and_open_arrays(self):
        from softplc.native import NativeCpu
        with written({"Main.scl": LAYOUT}) as folder:
            cpus = [make(program.load(folder)).start() for make in (Cpu, NativeCpu)]
            for cpu in cpus:
                cpu.cycle()
                self.assertEqual("RUN", cpu.state, cpu.reason)
            said = [{n: get() for n, get, _, _ in cpu.leaves()} for cpu in cpus]
            self.assertEqual({}, {n: (v, said[1].get(n)) for n, v in said[0].items() if said[1].get(n) != v})
            self.assertEqual((0, 0, 100, 200, "pump"), tuple(cpus[1].read(f'"D".{n}') for n in
                                                          ("packed", "unpacked", "size", "rx.last", "rx.name")) )
            self.assertEqual(-32588, cpus[1].read('"D".tooSmall'))

    def test_stp_stops_the_cpu_in_both(self):
        from softplc.native import NativeCpu
        with written({"Main.scl": 'ORGANIZATION_BLOCK "Main"\nBEGIN\n    STP();\nEND_ORGANIZATION_BLOCK\n'}) as folder:
            for make in (Cpu, NativeCpu):
                cpu = make(program.load(folder)).start()
                cpu.cycle()
                self.assertEqual("STOP", cpu.state)
                self.assertIn("STP", cpu.reason)

    def test_strings_and_characters(self):
        from softplc.native import NativeCpu
        with written({"Main.scl": TEXTS}) as folder:
            said = []
            for make in (Cpu, NativeCpu):
                cpu = make(program.load(folder)).start()
                cpu.cycle()
                cpu.write('"T".s', "abc def ghij")  # a client's write reaches the compiled program
                cpu.cycle()
                self.assertEqual("RUN", cpu.state, cpu.reason)
                said.append({n: get() for n, get, _, _ in cpu.leaves()})
            self.assertEqual(said[0], said[1])
            result = [cpu.read(f'"T".out[{n}]') for n in (1, 4, 5, 6, 7)]
            self.assertEqual(["abc d", "abc d-x", "abc dj", "abc d,ef ghij", "abc detherej"], result)
        with written({"Main.scl": TEXTS}) as folder:
            code, out = cpp.run(Cpu(program.load(folder)), [("t", "wait 0.1\nexpect \"T\".out[1] == 'hello' within 0\n")])
            self.assertEqual(0, code, out)


TEXTS = """DATA_BLOCK "T"
VAR
    s : String := 'hello world'; short : String[5]; c : Char := 'x'; chars : Array[0..15] of Char; bytes : Array[0..15] of Byte;
    out : Array[1..9] of String[20]; back : String; n : Int; used : UInt; code : Int; letter : Char; same : Bool; less : Bool;
END_VAR
BEGIN
END_DATA_BLOCK
ORGANIZATION_BLOCK "Main"
BEGIN
    "T".out[1] := LEFT(IN := "T".s, L := 5);
    "T".out[2] := RIGHT(IN := "T".s, L := 99);
    "T".out[3] := MID(IN := "T".s, L := 3, P := 7);
    "T".out[4] := CONCAT(IN1 := "T".out[1], IN2 := '-', IN3 := "T".c);
    "T".out[5] := DELETE(IN := "T".s, L := 6, P := 6);
    "T".out[6] := INSERT(IN1 := "T".s, IN2 := ',', P := 5);
    "T".out[7] := REPLACE(IN1 := "T".s, IN2 := 'there', L := 5, P := 7);
    "T".short := "T".s;
    "T".n := LEN("T".s) * 100 + FIND(IN1 := "T".s, IN2 := 'world');
    Strg_TO_Chars(Strg := "T".out[7], pChars := 2, Cnt => "T".used, Chars := "T".chars);
    Chars_TO_Strg(Chars := "T".chars, pChars := 2, Cnt := 5, Strg => "T".back);
    Strg_TO_Chars(Strg := "T".short, pChars := 0, Cnt => "T".used, Chars := "T".bytes);
    "T".code := CHAR_TO_INT("T".c);
    "T".letter := INT_TO_CHAR("T".code + 1);
    "T".same := "T".out[1] = 'hello';
    "T".less := "T".out[1] < "T".out[3];
END_ORGANIZATION_BLOCK
"""


LAYOUT = """TYPE "Inner"
VERSION : 0.1
STRUCT
    on : Bool; code : Byte; letter : Char;
END_STRUCT;
END_TYPE
TYPE "Telegram"
VERSION : 0.1
STRUCT
    a : Bool; b : Bool; n : Int; small : SInt; big : DInt; r : Real; lr : LReal; t : Time; w : Word;
    name : String[6]; flags : Array[0..9] of Bool; values : Array[1..3] of Int; parts : Array[0..1] of "Inner";
    last : USInt;
END_STRUCT;
END_TYPE
FUNCTION "Pack" : Int
VAR_INPUT data : Variant; END_VAR
VAR_IN_OUT bytes : Array[*] of Byte; END_VAR
VAR_TEMP pos : DInt; END_VAR
BEGIN
    #pos := 1;
    #Pack := Serialize(SRC_VARIABLE := #data, DEST_ARRAY => #bytes, POS := #pos);
    "D".end := #pos;
END_FUNCTION
FUNCTION "Unpack" : Int
VAR_IN_OUT bytes : Array[*] of Byte; data : Variant; END_VAR
VAR_TEMP pos : DInt; END_VAR
BEGIN
    #pos := 1;
    #Unpack := Deserialize(SRC_ARRAY := #bytes, DEST_VARIABLE => #data, POS := #pos);
    "D".size := UPPER_BOUND(ARR := #bytes, DIM := 1) - LOWER_BOUND(ARR := #bytes, DIM := 1) + 1;
END_FUNCTION
DATA_BLOCK "D"
VAR
    tx : "Telegram"; rx : "Telegram"; bytes : Array[0..99] of Byte; short : Array[0..9] of Byte;
    end : DInt; size : DInt; packed : Int; unpacked : Int; tooSmall : Int; endsEarly : Int; one : Int;
END_VAR
BEGIN
END_DATA_BLOCK
ORGANIZATION_BLOCK "Main"
BEGIN
    "D".tx.a := TRUE; "D".tx.n := -2; "D".tx.small := -3; "D".tx.big := 70000; "D".tx.r := 1.5; "D".tx.lr := -2.25;
    "D".tx.t := T#3s; "D".tx.w := 16#BEEF; "D".tx.name := 'pump'; "D".tx.flags[9] := TRUE; "D".tx.values[3] := 7;
    "D".tx.parts[1].on := TRUE; "D".tx.parts[1].code := 9; "D".tx.parts[1].letter := 'z'; "D".tx.last := 200;
    "D".packed := "Pack"(data := "D".tx, bytes := "D".bytes);
    "D".unpacked := "Unpack"(bytes := "D".bytes, data := "D".rx);
    "D".tooSmall := "Pack"(data := "D".tx, bytes := "D".short);
    "D".endsEarly := "Unpack"(bytes := "D".short, data := "D".rx);
    "D".packed := "Pack"(data := "D".tx, bytes := "D".bytes);
    "D".unpacked := "Unpack"(bytes := "D".bytes, data := "D".rx);
    "D".one := "Pack"(data := "D".tx.big, bytes := "D".short);
END_ORGANIZATION_BLOCK
"""


class Echo:
    """A partner on this machine that answers in capitals; it may come up late."""

    def __init__(self, after=0.0):
        import socket
        import threading
        import time
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        self.listener = socket.socket()

        def serve():
            time.sleep(after)
            self.listener.bind(("127.0.0.1", self.port))
            self.listener.listen(1)
            try:
                connection, _ = self.listener.accept()
            except OSError:
                return
            with connection:
                while data := connection.recv(100):
                    connection.sendall(data.upper())
        threading.Thread(target=serve, daemon=True).start()

    def close(self):
        self.listener.close()


CLIENT = """FUNCTION_BLOCK "Client"
VAR_INPUT port : UInt; END_VAR
VAR p : TCON_IP_v4; c : TCON; s : TSEND; r : TRCV; d : TDISCON; up : Bool; go : Bool; stop : Bool; again : Bool;
    tx : Array[0..4] of Byte; rx : Array[0..9] of Byte; got : UDInt; closed : Bool; END_VAR
BEGIN
#p.ConnectionType := 16#0B; #p.ActiveEstablished := TRUE; #p.RemoteAddress.ADDR[1] := 127;
#p.RemoteAddress.ADDR[4] := 1; #p.RemotePort := #port; #p.ID := 1;
#c(REQ := NOT #stop AND NOT #again, ID := 1, CONNECT := #p);
#again := #c.ERROR;  // refused: a new edge
IF #c.DONE THEN #up := TRUE; #go := TRUE; END_IF;
#tx[0] := 104; #tx[1] := 101; #tx[2] := 108; #tx[3] := 108; #tx[4] := 111;
#s(REQ := #go, ID := 1, LEN := 5, DATA := #tx);
#go := FALSE;
#r(EN_R := #up, ID := 1, ADHOC := TRUE, DATA := #rx);
IF #r.NDR THEN #got := #got + #r.RCVD_LEN; END_IF;
#stop := #got = 5;
#d(REQ := #stop, ID := 1);
IF #d.DONE THEN #closed := TRUE; #up := FALSE; END_IF;
END_FUNCTION_BLOCK
DATA_BLOCK "Client_DB" "Client" BEGIN END_DATA_BLOCK
DATA_BLOCK "D" VAR port : UInt; END_VAR BEGIN END_DATA_BLOCK
ORGANIZATION_BLOCK "Main"
BEGIN
    "Client_DB"(port := "D".port);
END_ORGANIZATION_BLOCK
"""


class Tcp(unittest.TestCase):
    def exchange(self, make, after):
        with written({"Main.scl": CLIENT}) as folder:
            echo = Echo(after)
            cpu = make(program.load(folder)).start()
            try:
                cpu.write('"D".port', echo.port)
                cpu.advance(after + 8 if after else 0.5)  # refused until the partner is there: the program tries again
                self.assertEqual("RUN", cpu.state, cpu.reason)
                self.assertTrue(cpu.realtime)
                self.assertEqual((5, True), (cpu.read('"Client_DB".got'), cpu.read('"Client_DB".closed')))
                self.assertEqual(list(b"HELLO"), [cpu.read(f'"Client_DB".rx[{n}]') for n in range(5)])
            finally:
                cpu.close()
                echo.close()

    def test_a_partner_that_is_there_and_one_that_comes_up_late(self):
        for after in (0.0, 3.0):
            with self.subTest("interpreter", after=after):
                self.exchange(Cpu, after)

    @unittest.skipUnless(HAVE, "no C++ compiler")
    def test_the_compiled_program_does_the_same(self):
        from softplc.native import NativeCpu
        for after in (0.0, 3.0):
            with self.subTest("C++", after=after):
                self.exchange(NativeCpu, after)

    @unittest.skipUnless(HAVE, "no C++ compiler")
    def test_south_of_the_two_plcs_example_runs_compiled(self):
        from softplc.native import NativeCpu
        cpu = NativeCpu(program.load(EXAMPLES / "two-plcs" / "south")).start()
        try:
            cpu.advance(0.2)
            self.assertEqual("RUN", cpu.state, cpu.reason)
        finally:
            cpu.close()


if __name__ == "__main__":
    unittest.main()
