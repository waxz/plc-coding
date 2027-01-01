"""ATH, HTA, ARRAY data blocks, GET_ERR_ID, GET_ERROR, INIT_RD, WAIT, SET_TIMEZONE, TUSEND and TURCV: the values of the
TIA help's tables, the same in both backends."""
import contextlib
import socket
import unittest

from softplc import program
from softplc.cpu import Cpu

from tests.test_compact_putget import backends
from tests.test_cpp import written

# ATH: (IN's type, its value, N, OUT's type, what OUT holds first, RET_VAL, OUT afterwards)
ATH = [("String", "'0a23'", 4, "Word", "0", 0, 0x0A23), ("String", "'123aFx1a23'", 10, "LWord", "0", 7, 0x123AF01A23000000),
       ("WString", "WSTRING#'a23'", 3, "Word", "0", 0, 0xA230), ("String", "'0a23'", 4, "Array[0..1] of Word", "", 0, [0x0A23, 0]),
       ("String", "'0a23'", 4, "Array[0..1] of Byte", "", 0, [0x0A, 0x23]), ("String", "'aFbE'", 1, "Char", "", 0, "A"),
       ("String", "'0a23'", 4, "Array[0..3] of Char", "", 0, list("0A23")), ("String", "'123aFC1a23'", 10, "String", "", 0, "123AFC1A23"),
       ("Array[0..3] of Char", "['a', 'B', 'E', '3']", 4, "Word", "0", 0, 0xABE3),
       ("Array[0..2] of Byte", "[16#39, 16#32, 16#35]", 3, "Word", "0", 0, 0x9250),
       ("Array[0..3] of Word", "[16#1234, 16#0032, 16#0031, 16#0000]", 3, "Word", "0", 7, 0x0210),
       ("Array[0..3] of Word", "[16#AB31, 16#32AF, 16#4333, 16#0034]", 4, "Word", "0", 7, 0x0004),
       ("String", "'12'", 2, "Word", "16#FFFF", 0, 0x12FF),  # only the number is written
       ("String", "'FF9C'", 4, "Int", "0", 0, -100),
       ("String", "'12'", 3, "Word", "5", 0x8182, 5), ("String", "'12345'", 5, "Word", "5", 0x8482, 5)]
HTA = [("Word", "16#0123", 2, "String", "", 0, "0123"), ("DWord", "16#123AF012", 4, "String", "", 0, "123AF012"),
       ("Word", "16#ABE3", 2, "Array[0..3] of Char", "", 0, list("ABE3")), ("Int", "-1", 2, "String", "", 0, "FFFF"),
       ("Word", "16#9250", 2, "Array[0..3] of Byte", "", 0, [0x39, 0x32, 0x35, 0x30]),
       ("Array[0..3] of Word", "[16#123A, 0, 16#ABCD, 0]", 2, "Array[0..4] of Word", "", 0, [0x31, 0x32, 0x33, 0x41, 0]),
       ("Array[0..1] of DWord", "[16#A8000037, 16#41]", 1, "String", "", 0, "A8"),
       ("Array[0..3] of Char", "['0', 'A', '2', '3']", 2, "String", "", 0, "3041"),
       ("String", "'123AFC1A23'", 5, "String", "", 0, "3132334146"), ("Char", "'A'", 1, "String", "", 0, "41"),
       ("Word", "16#1234", 3, "String", "'x'", 0x8182, "x"), ("Word", "16#1234", 2, "Array[0..2] of Char", "", 0x8482, list("123"))]


def hex_program():
    declared, body = [], []
    for name, table in (("ATH", ATH), ("HTA", HTA)):
        for n, (type_, value, count, out, start, *_) in enumerate(table):
            first = f" := {start}" if start else ""
            declared.append(f"{name}{n}i : {type_} := {value}; {name}{n}o : {out}{first}; {name}{n}s : Word;")
            body.append(f"#{name}{n}s := {name}(IN := #{name}{n}i, N := {count}, OUT => #{name}{n}o);")
    return block("H", " ".join(declared) + " lit : String; flag : Word;",
                 "\n".join(body) + "\n#flag := HTA(IN := W#16#BEEF, N := 2, OUT => #lit); %MW30 := 16#0102; #flag := ATH(IN := 'AB', N := 2, OUT => %MW30);")


def block(name, variables, body, more="", obs=None):
    calls = obs or f'ORGANIZATION_BLOCK "Main"\nBEGIN\n"{name}_DB"();\nEND_ORGANIZATION_BLOCK\n'
    return (f'{more}FUNCTION_BLOCK "{name}"\nVAR {variables} END_VAR\nBEGIN\n{body}\nEND_FUNCTION_BLOCK\n'
            f'DATA_BLOCK "{name}_DB" "{name}" BEGIN END_DATA_BLOCK\n{calls}')


@contextlib.contextmanager
def running(make, text, **settings):
    with written({"Main.scl": text}) as folder:
        loaded = program.load(folder)
        loaded.numbers.update({"Numbers": 7, "E": 21})
        if loaded.problems:
            raise AssertionError(loaded.problems)
        cpu = make(loaded, **settings).start()
        try:
            yield cpu
        finally:
            cpu.close()


ARRAYS = """TYPE "Point" VERSION : 0.1 STRUCT x : Int; y : Real; END_STRUCT; END_TYPE
DATA_BLOCK "Numbers" { S7_Optimized_Access := 'TRUE' } VERSION : 0.1 Array[0..3] of Int BEGIN THIS[2] := 42; END_DATA_BLOCK
DATA_BLOCK "Points" VERSION : 0.1 Array[1..2] of "Point" BEGIN END_DATA_BLOCK
DATA_BLOCK "Plain" VAR a : Int; END_VAR BEGIN END_DATA_BLOCK
"""
ERRORS = """FUNCTION "Inner" : Int
VAR_INPUT i : Int; END_VAR
VAR_TEMP a : Array[0..1] of Int; e : Word; END_VAR
BEGIN
    #Inner := #a[#i] + 1;
    #e := GET_ERR_ID();
    IF #e <> 0 THEN #Inner := -1; END_IF;
END_FUNCTION
"""


class Extended(unittest.TestCase):
    def each(self, text, cycles=3, **settings):
        for make in backends():
            with running(make, text, **settings) as cpu:
                for _ in range(cycles):
                    cpu.cycle()
                yield cpu

    def test_hexadecimal(self):
        for cpu in self.each(hex_program(), 1):
            self.assertEqual("RUN", cpu.state, cpu.reason)
            for name, table in (("ATH", ATH), ("HTA", HTA)):
                for n, (type_, value, count, out, _, status, expected) in enumerate(table):
                    with self.subTest(name, given=value, n=count, out=out):
                        self.assertEqual((status, expected), (cpu.read(f'"H_DB".{name}{n}s'), cpu.read(f'"H_DB".{name}{n}o')))
            self.assertEqual("BEEF", cpu.read('"H_DB".lit'))
            self.assertEqual(0xAB02, cpu.read("%MW30:Word"))

    def test_array_data_blocks(self):
        for cpu in self.each(block("A", 'v : Int; r : Int; out : Int; kind : Int; plain : Int; w : Int := 9; bad : Word; p : "Point"; q : "Point"; '
                                        'rd : ReadFromArrayDBL; wr : WriteToArrayDBL; got : Int; n : Int; done : Int; busy : Int; i : DInt := 9; direct : Int;', """
    #r := ReadFromArrayDB(DB := "Numbers", INDEX := 2, VALUE => #v);
    #out := ReadFromArrayDB(DB := "Numbers", INDEX := 4, VALUE => #v);
    #kind := ReadFromArrayDB(DB := "Numbers", INDEX := 2, VALUE => #bad);
    #plain := WriteToArrayDB(DB := "Plain", INDEX := 0, VALUE := #w);
    #r := #r + WriteToArrayDB(DB := "Numbers", INDEX := 0, VALUE := #w);
    #p.x := 5; #p.y := 2.5;
    #r := #r + WriteToArrayDB(DB := "Points", INDEX := 2, VALUE := #p);
    #r := #r + ReadFromArrayDB(DB := "Points", INDEX := 2, VALUE => #q);
    #n := #n + 1;
    #wr(REQ := #n >= 1, DB := "Numbers", INDEX := 3, VALUE := #w);
    #rd(REQ := #n >= 2, DB := "Numbers", INDEX := 3, VALUE := #got);
    IF #rd.DONE THEN #done := #done + 1; END_IF; IF #rd.BUSY THEN #busy := #busy + 1; END_IF;
    #direct := "Numbers".THIS[2] + "Numbers"[0];""", ARRAYS), 5):
            self.assertEqual("RUN", cpu.state, cpu.reason)
            read = lambda name: cpu.read(f'"A_DB".{name}')  # noqa: E731
            self.assertEqual((42, 0, 51), (read("v"), read("r"), read("direct")))
            self.assertEqual([0x8282 - 65536, 0x80B4 - 65536, 0x8135 - 65536], [read("out"), read("kind"), read("plain")])
            self.assertEqual((5, 2.5), (read("q.x"), read("q.y")))
            self.assertEqual((9, 1, 1, 0), (read("got"), read("done"), read("busy"), read("rd.ERROR")))

    def test_local_errors(self):
        text = block("E", "a : Array[0..3] of Int := [1, 2, 3, 4]; i : Int := 9; id : Word; read : Int := 5; wrote : Word; none : Word := 77; "
                          "nul : Word; ref : REF_TO Int; d : Int := 3; e : ErrorStruct; inner : Int; good : Int; cycles : Int;", """
    #read := #a[#i] + 10;  #id := GET_ERR_ID();
    #a[#i] := 7;           #wrote := GET_ERR_ID();
    #read := #read + #a[1]; #none := GET_ERR_ID();
    #d := #ref^;           #nul := GET_ERR_ID();
    #a[#i] := #a[#i + 1];  GET_ERROR(#e);
    #inner := "Inner"(i := 5); #good := "Inner"(i := 1);
    #cycles := #cycles + 1;""", ERRORS)
        for cpu in self.each(text):
            self.assertEqual(("RUN", 3), (cpu.state, cpu.read('"E_DB".cycles')), cpu.reason)
            read = lambda name: cpu.read(f'"E_DB".{name}')  # noqa: E731
            self.assertEqual((0x2522, 0x2523, 77, 0x2533), (read("id"), read("wrote"), read("none"), read("nul")))
            self.assertEqual((12, 0, [1, 2, 3, 4]), (read("read"), read("d"), read("a")))
            self.assertEqual((0x2522, 1, 3, 21), tuple(read("e." + n) for n in ("ERROR_ID", "REACTION", "CODE_ADDRESS.BLOCK_TYPE", "CODE_ADDRESS.CB_NUMBER")))
            self.assertEqual((-1, 1), (read("inner"), read("good")))

    def test_an_error_elsewhere_still_stops(self):
        text = block("S", "a : Array[0..3] of Int; i : Int := 9; id : Word;", '#id := GET_ERR_ID(); "Bad"(i := #i);',
                     'FUNCTION "Bad" : Void VAR_INPUT i : Int; END_VAR VAR_TEMP a : Array[0..3] of Int; END_VAR BEGIN #a[#i] := 1; END_FUNCTION\n')
        for cpu in self.each(text):
            self.assertEqual("STOP", cpu.state)
            self.assertEqual("Bad", cpu.fault["block"])

    def test_init_rd(self):
        obs = ('ORGANIZATION_BLOCK "Startup"\nBEGIN\n"C".starts := "C".starts + 1; "C".status := INIT_RD("C".again);\nEND_ORGANIZATION_BLOCK\n'
               'ORGANIZATION_BLOCK "Main"\nBEGIN\n"C".n := "C".n + 1; %MW40 := "C".n; "C".late := INIT_RD(REQ := TRUE); "R_DB"();\nEND_ORGANIZATION_BLOCK\n')
        text = block("R", "t : TON; x : Int;", "#x := #x + 1; #t(IN := TRUE, PT := T#1s);",
                     'DATA_BLOCK "C" VAR n : Int := 3; starts : Int; again : Bool; status : Int := 1; late : Int; END_VAR BEGIN n := 4; END_DATA_BLOCK\n', obs)
        for cpu in self.each(text):
            self.assertEqual((7, 1, 0, 0x80B5 - 65536), tuple(cpu.read(f'"C".{n}') for n in ("n", "starts", "status", "late")))
            cpu.stop("test")
            cpu.resume()
            self.assertEqual((7, 2, 7), (cpu.read('"C".n'), cpu.read('"C".starts'), cpu.read("%MW40")))  # kept
            cpu.write('"C".again', True)
            cpu.stop("test")
            cpu.resume()
            self.assertEqual((4, 0, False, 0), (cpu.read('"C".n'), cpu.read('"C".starts'), cpu.read('"C".again'), cpu.read("%MW40")))
            self.assertEqual((0, 0), (cpu.read('"R_DB".x'), cpu.read('"R_DB".t.ET')))
            cpu.cycle()
            self.assertEqual((5, 1), (cpu.read('"C".n'), cpu.read('"R_DB".x')))

    def test_wait(self):
        text = block("W", "n : Int;", "WAIT(WT := 20000); WAIT(-5); #n := #n + 1;")
        for cpu in self.each(text):
            self.assertEqual((3, 30), (cpu.read('"W_DB".n'), cpu.now_ms))
        with running(Cpu, text, cpu_type="1511") as cpu:
            cpu.cycle()
            self.assertAlmostEqual(20, cpu.last_cycle_ms, delta=0.5)

    def test_time_zone(self):
        # Bias, DaylightBias, then month, week, weekday, hour, minute of the two changes: the last Sunday of March, 2:00,
        # to the last of October, 3:00; and the first Sunday of October to the first of April
        berlin, sydney = (60, 60, 3, 5, 1, 2, 0, 10, 5, 1, 3, 0), (600, 60, 10, 1, 1, 2, 0, 4, 1, 1, 3, 0)
        # the rules, UTC, local time less UTC; and what WR_LOC_T with that local time then differs, in the hour there is twice
        cases = [(berlin, (2026, 3, 29, 0, 59), 60, 0), (berlin, (2026, 3, 29, 1, 0), 120, 0), (berlin, (2026, 10, 25, 0, 59), 120, 0),
                 (berlin, (2026, 10, 25, 1, 0), 60, -60), (berlin, (2026, 10, 25, 2, 0), 60, 0), (sydney, (2026, 1, 15, 12, 0), 660, 0),
                 (sydney, (2026, 7, 15, 12, 0), 600, 0), (sydney, (2026, 4, 4, 15, 59), 660, 0), (sydney, (2026, 4, 4, 16, 0), 600, -60),
                 ((-210, 0) + (0,) * 10, (2026, 7, 1, 0, 0), -210, 0)]
        parts = [f"{change}Start{part}" for change in ("Daylight", "Standard") for part in ("Month", "Week", "Weekday", "Hour", "Minute")]
        text = block("Z", "z : TimeTransformationRule; s : SET_TIMEZONE; go : Bool; stamp : DTL; now : DTL; here : DTL; r : Int; off : Time; done : Int; "
                          "wrong : Word; back : Time; utc : DTL;", """
    #s(REQ := #go, TimeZone := #z);
    IF #s.ERROR THEN #wrong := #s.STATUS; END_IF;
    IF #s.DONE THEN
        #done := #done + 1;
        #r := WR_SYS_T(#stamp); #r := RD_SYS_T(#now); #r := RD_LOC_T(#here); #off := T_DIFF(IN1 := #here, IN2 := #now);
        #r := WR_LOC_T(IN := #here); #r := RD_SYS_T(#utc); #back := T_DIFF(IN1 := #utc, IN2 := #now);
    END_IF;""")
        for cpu in self.each(text):
            for n, (rule, moment, minutes, twice) in enumerate(cases, 1):
                for name, value in zip(["Bias", "DaylightBias", *parts], rule):
                    cpu.write(f'"Z_DB".z.{name}', value)
                for name, value in zip(("YEAR", "MONTH", "DAY", "HOUR", "MINUTE"), moment):
                    cpu.write(f'"Z_DB".stamp.{name}', value)
                for go in (True, True, False):
                    cpu.write('"Z_DB".go', go)
                    cpu.cycle()
                self.assertEqual("RUN", cpu.state, cpu.reason)
                with self.subTest(type(cpu).__name__, rule=rule, utc=moment):
                    self.assertEqual((n, minutes * 60000, twice * 60000), tuple(cpu.read(f'"Z_DB".{x}') for x in ("done", "off", "back")))
            cpu.write('"Z_DB".z.DaylightBias', 60)  # and no months
            cpu.write('"Z_DB".go', True)
            cpu.advance(0.03)
            self.assertEqual((0x808F, len(cases)), (cpu.read('"Z_DB".wrong'), cpu.read('"Z_DB".done')))

    def test_datagrams(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as partner:
            partner.bind(("127.0.0.1", 0))
            partner.settimeout(5)
            for make in backends():
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                    probe.bind(("127.0.0.1", 0))
                    port = probe.getsockname()[1]
                text = block("U", "p : TCON_IP_v4; to : TADDR_Param; from : TADDR_Param; c : TCON; s : TUSEND; r : TURCV; t : TSEND; tx : Array[0..3] of Byte := [1, 2, 3, 4]; "
                                  "rx : Array[0..7] of Byte; up : Bool; got : UDInt; sent : Int; count : Int; long : Word; wrong : Word; len : Word; l : TUSEND;", f"""
    #p.ID := 3; #p.ConnectionType := 16#13; #p.LocalPort := {port};
    #to.REM_IP_ADDR[1] := 127; #to.REM_IP_ADDR[4] := 1; #to.REM_PORT_NR := {partner.getsockname()[1]};
    #c(REQ := TRUE, ID := 3, CONNECT := #p); IF #c.DONE THEN #up := TRUE; END_IF;
    #r(EN_R := #up, ID := 3, DATA := #rx, ADDR := #from);
    #s(REQ := #up, ID := 3, LEN := 4, DATA := #tx, ADDR := #to); IF #s.DONE THEN #sent := #sent + 1; END_IF;
    #l(REQ := #up, ID := 3, LEN := 5, DATA := #tx, ADDR := #to); IF #l.ERROR THEN #len := #l.STATUS; END_IF;
    #t(REQ := #up, ID := 3, DATA := #tx); IF #t.ERROR THEN #wrong := #t.STATUS; END_IF;
    IF #r.NDR THEN #got := #r.RCVD_LEN; #count := #count + 1; END_IF; IF #r.ERROR THEN #long := #r.STATUS; END_IF;""")
                with self.subTest(make.__name__), running(make, text) as cpu:
                    for _ in range(3):
                        cpu.cycle()
                    data, sender = partner.recvfrom(100)
                    self.assertEqual((b"\1\2\3\4", port), (data, sender[1]))
                    for content in (b"abcdefgh", b"too long for it", b"xyz"):
                        partner.sendto(content, ("127.0.0.1", port))
                    cpu.advance(0.3)
                    read = lambda name: cpu.read(f'"U_DB".{name}')  # noqa: E731
                    self.assertEqual("RUN", cpu.state, cpu.reason)
                    self.assertEqual((1, 2, 3, 0x80C9, 0x80B3, 0x8088), tuple(read(n) for n in ("sent", "count", "got", "long", "wrong", "len")))
                    self.assertEqual(list(b"xyzdefgh"), read("rx"))
                    self.assertEqual(([127, 0, 0, 1], partner.getsockname()[1]), (read("from.REM_IP_ADDR"), read("from.REM_PORT_NR")))


if __name__ == "__main__":
    unittest.main()
