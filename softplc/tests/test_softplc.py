"""softplc: SCL and LAD (through sclang/lad2scl) run on this machine, test scripts in simulated time,
extensions, and the OPC UA server as PLCSIM names its tags.

    python -m unittest discover -s tests       (from the softplc folder)
"""
import shutil
import socket
import tempfile
import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from softplc import program, script  # noqa: E402
from softplc.cpu import Cpu
from softplc.extensions import Extension
from softplc.instructions import Block
from softplc.values import Unsupported

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


def lad_block(parts, wires):
    """A one-network LAD FC in the shape of a TIA export. wires: [(source, sinks)] with "rail", "@uid"
    (an operand), "uid.pin" (a part's pin)."""
    def end(text):
        if text == "rail":
            return "<Powerrail />"
        if text.startswith("@"):
            return f'<IdentCon UId="{text[1:]}" />'
        uid, pin = text.split(".")
        return f'<NameCon UId="{uid}" Name="{pin}" />'
    body = "".join(f'<Wire UId="{500 + n}">{end(source)}{"".join(end(s) for s in sinks)}</Wire>'
                   for n, (source, sinks) in enumerate(wires))
    return f"""<?xml version="1.0" encoding="utf-8"?>
<Document><SW.Blocks.FC ID="0"><AttributeList><Name>T</Name><ProgrammingLanguage>LAD</ProgrammingLanguage></AttributeList>
<ObjectList><SW.Blocks.CompileUnit ID="1" CompositionName="CompileUnits"><AttributeList><NetworkSource>
<FlgNet><Parts>{parts}</Parts><Wires>{body}</Wires></FlgNet></NetworkSource>
<ProgrammingLanguage>LAD</ProgrammingLanguage></AttributeList></SW.Blocks.CompileUnit></ObjectList>
</SW.Blocks.FC></Document>"""


def member(uid, db, name):
    return (f'<Access Scope="GlobalVariable" UId="{uid}"><Symbol><Component Name="{db}" />'
            f'<Component Name="{name}" /></Symbol></Access>')

try:
    import asyncua  # noqa: F401
    HAVE_OPCUA = True
except ImportError:
    HAVE_OPCUA = False


def cpu_of(files, **options):
    """A started CPU for {name: text} files written to a temporary folder."""
    folder = Path(tempfile.mkdtemp())
    for name, text in files.items():
        (folder / name).write_text(text, encoding="utf-8")
    try:
        return Cpu(program.load(folder), **options).start()
    finally:
        shutil.rmtree(folder)


DATA = """DATA_BLOCK "D"
{ S7_Optimized_Access := 'TRUE' }
NON_RETAIN
   VAR
      a : Int;
      b : Int;
      r : Real;
      i : Int := 3;
      w : Word;
      x : Bool;
      y : Bool;
      arr : Array[1..5] of Int;
      t : Time;
      s : String;
   END_VAR
BEGIN
   b := 7;
END_DATA_BLOCK
"""


def main(body, extra=""):
    return {"D.db": DATA, "Main.scl": f'{extra}\nORGANIZATION_BLOCK "Main" {{ S7_Optimized_Access := \'TRUE\' }}\nBEGIN\n{body}\nEND_ORGANIZATION_BLOCK\n'}


class LanguageTests(unittest.TestCase):
    def run_body(self, body, extra="", cycles=1):
        cpu = cpu_of(main(body, extra))
        for _ in range(cycles):
            cpu.cycle()
        self.assertEqual("RUN", cpu.state, cpu.reason)
        return cpu

    def test_start_values_from_the_declaration_and_after_begin(self):
        cpu = cpu_of(main(""))
        self.assertEqual((3, 7), (cpu.read('"D".i'), cpu.read('"D".b')))

    def test_int_wraps_and_division_goes_toward_zero(self):
        cpu = self.run_body('"D".a := 32767 + 1; "D".b := -7 / 2; "D".i := -7 MOD 2; "D".r := 7 / 2.0;')
        self.assertEqual((-32768, -3, -1, 3.5), (cpu.read('"D".a'), cpu.read('"D".b'), cpu.read('"D".i'), cpu.read('"D".r')))

    def test_word_logic_and_not(self):
        cpu = self.run_body('"D".w := NOT WORD#16#00FF; "D".x := TRUE XOR FALSE;')
        self.assertEqual((0xFF00, True), (cpu.read('"D".w'), cpu.read('"D".x')))

    def test_a_bit_string_and_a_real_of_its_size_share_their_bits(self):
        types = """DATA_BLOCK "B"
NON_RETAIN
   VAR
      r : Real;
      d : DWord;
      l : LReal;
      q : LWord;
      back : Real;
      n : Real;
      i : DInt;
   END_VAR
BEGIN
END_DATA_BLOCK
"""
        body = """"B".r := DWORD_TO_REAL(DWORD#16#3FC0_0000); "B".d := REAL_TO_DWORD(-2.5);
"B".l := LWORD_TO_LREAL(LWORD#16#3FF8_0000_0000_0000); "B".q := LREAL_TO_LWORD(-2.5);
"B".back := DWORD_TO_REAL(REAL_TO_DWORD(0.1)); "B".n := DINT_TO_REAL(7); "B".i := REAL_TO_DINT(2.6);"""
        cpu = cpu_of({"B.db": types, **main(body)})
        cpu.cycle()
        self.assertEqual("RUN", cpu.state, cpu.reason)
        self.assertEqual((1.5, 0xC0200000, 1.5, 0xC004000000000000), tuple(cpu.read(f'"B".{k}') for k in "rdlq"))
        self.assertAlmostEqual(0.1, cpu.read('"B".back'), places=7)
        self.assertEqual((7.0, 3), (cpu.read('"B".n'), cpu.read('"B".i')))  # numbers: converted, as before

    def test_two_projects_in_one_folder_are_refused_by_name(self):
        fc = 'FUNCTION "Twice" : Void\nBEGIN\nEND_FUNCTION\n'
        with self.assertRaisesRegex(Unsupported, r"declared twice: Twice \(a\.scl and b\.scl\)"):
            cpu_of({"a.scl": fc, "b.scl": fc, **main('"Twice"();')})

    def test_case_for_exit_repeat_and_arrays(self):
        cpu = self.run_body("""
           FOR "D".i := 1 TO 5 DO
              "D".arr["D".i] := "D".i * 10;
              IF "D".i = 4 THEN EXIT; END_IF;
           END_FOR;
           CASE "D".arr[2] OF
              1..10: "D".a := 1;
              20, 30: "D".a := 2;
              ELSE "D".a := 3;
           END_CASE;
           REPEAT "D".b := "D".b + 1; UNTIL "D".b >= 10 END_REPEAT;""")
        self.assertEqual([10, 20, 30, 40, 0], cpu.read('"D".arr'))
        self.assertEqual((2, 10), (cpu.read('"D".a'), cpu.read('"D".b')))

    def test_an_fc_returns_and_an_fb_keeps_its_instance(self):
        extra = """FUNCTION "Twice" : Int
           VAR_INPUT v : Int; END_VAR
           BEGIN #Twice := #v * 2; END_FUNCTION
           FUNCTION_BLOCK "Count"
           VAR_INPUT up : Bool; END_VAR
           VAR_OUTPUT n : Int; END_VAR
           VAR last : Bool; END_VAR
           BEGIN
              IF #up AND NOT #last THEN #n := #n + 1; END_IF;
              #last := #up;
           END_FUNCTION_BLOCK
           DATA_BLOCK "Count_DB" "Count" BEGIN END_DATA_BLOCK"""
        cpu = cpu_of(main('"D".a := "Twice"(v := 21); "Count_DB"(up := "D".x, n => "D".b);', extra))
        for value in (True, False, True, True):
            cpu.write('"D".x', value)
            cpu.cycle()
        self.assertEqual((42, 2), (cpu.read('"D".a'), cpu.read('"D".b')))

    def test_ton_in_simulated_time(self):
        extra = """FUNCTION_BLOCK "Delay"
           VAR_INPUT go : Bool; END_VAR
           VAR_OUTPUT done : Bool; END_VAR
           VAR t : TON_TIME; END_VAR
           BEGIN #t(IN := #go, PT := T#500ms); #done := #t.Q; END_FUNCTION_BLOCK
           DATA_BLOCK "Delay_DB" "Delay" BEGIN END_DATA_BLOCK"""
        cpu = cpu_of(main('"Delay_DB"(go := "D".x, done => "D".y);', extra), cycle_ms=10)
        cpu.write('"D".x', True)
        cpu.advance(0.45)
        self.assertFalse(cpu.read('"D".y'))
        cpu.advance(0.1)
        self.assertTrue(cpu.read('"D".y'))
        cpu.write('"D".x', False)
        cpu.cycle()
        self.assertFalse(cpu.read('"D".y'))

    def test_a_fault_stops_the_cpu_with_the_reason(self):
        cpu = cpu_of(main('"D".a := "D".b / "D".a;'))
        cpu.cycle()
        self.assertEqual("STOP", cpu.state)
        self.assertIn("division by zero", cpu.reason)

    def test_an_instruction_nobody_modelled_is_named(self):
        cpu = cpu_of(main('"D".a := PEEK(area := 16#84, dbNumber := 1, byteOffset := 0);'))
        cpu.cycle()
        self.assertEqual("STOP", cpu.state)
        self.assertIn("PEEK", cpu.reason)

    def test_tags_live_in_the_process_image(self):
        tags = """<?xml version="1.0" encoding="utf-8"?><Document><SW.Tags.PlcTagTable ID="0"><AttributeList><Name>IO</Name></AttributeList>
           <ObjectList><SW.Tags.PlcTag ID="1" CompositionName="Tags"><AttributeList><DataTypeName>Bool</DataTypeName>
           <LogicalAddress>%I0.1</LogicalAddress><Name>Start</Name></AttributeList></SW.Tags.PlcTag>
           <SW.Tags.PlcTag ID="2" CompositionName="Tags"><AttributeList><DataTypeName>Int</DataTypeName>
           <LogicalAddress>%MW10</LogicalAddress><Name>Speed</Name></AttributeList></SW.Tags.PlcTag></ObjectList>
           </SW.Tags.PlcTagTable></Document>"""
        files = main('IF "Start" THEN "Speed" := 1500; END_IF;')
        files["IO.xml"] = tags
        cpu = cpu_of(files)
        cpu.write("%I0.1", True)
        cpu.cycle()
        self.assertEqual((1500, 1500), (cpu.read('"Speed"'), cpu.read("%MW10")))


class LadderTests(unittest.TestCase):
    def test_the_bridge_test_lamp_runs_as_scl(self):
        loaded = program.load(EXAMPLES / "motor")
        self.assertEqual('"Status".lamp := "Motor_DB".running;', loaded.blocks["LAMP"].scl.splitlines()[-1])

    def test_a_latch_a_fork_and_an_edge(self):
        text = lad_block(member(1, "L", "start") + member(2, "L", "stop") + member(3, "L", "run") +
                         member(4, "L", "pulse") + member(5, "L", "mem") + member(6, "L", "run") +
                      '<Part Name="Contact" UId="10" /><Part Name="Contact" UId="11" /><Part Name="O" UId="12">'
                      '<TemplateValue Name="Card">2</TemplateValue></Part><Part Name="Contact" UId="13"><Negated Name="operand" />'
                      '</Part><Part Name="Coil" UId="14" /><Part Name="PCoil" UId="15" />',
                      [("rail", ["10.in", "11.in"]), ("@1", ["10.operand"]), ("@6", ["11.operand"]),
                       ("10.out", ["12.in1"]), ("11.out", ["12.in2"]), ("12.out", ["13.in"]), ("@2", ["13.operand"]),
                       ("13.out", ["14.in", "15.in"]), ("@3", ["14.operand"]), ("@4", ["15.operand"]), ("@5", ["15.bit"])])
        files = {"L.db": 'DATA_BLOCK "L"\nNON_RETAIN\n VAR start : Bool; stop : Bool; run : Bool; pulse : Bool; mem : Bool; END_VAR\n'
                         'BEGIN\nEND_DATA_BLOCK\n',
                 "T.xml": text, "Main.scl": 'ORGANIZATION_BLOCK "Main" { S7_Optimized_Access := \'TRUE\' }\nBEGIN\n"T"();\nEND_ORGANIZATION_BLOCK\n'}
        cpu = cpu_of(files)
        cpu.write('"L".start', True)
        cpu.cycle()
        self.assertEqual((True, True), (cpu.read('"L".run'), cpu.read('"L".pulse')), cpu.reason)
        cpu.write('"L".start', False)
        cpu.cycle()
        self.assertEqual((True, False), (cpu.read('"L".run'), cpu.read('"L".pulse')))  # latched; one pulse only
        cpu.write('"L".stop', True)
        cpu.cycle()
        self.assertFalse(cpu.read('"L".run'))


class ScriptTests(unittest.TestCase):
    def test_the_bridge_test_passes_in_simulated_time(self):
        cpu = Cpu(program.load(EXAMPLES / "motor")).start()
        result = script.run(cpu, (EXAMPLES / "motor" / "tests" / "motor.txt").read_text())
        self.assertTrue(result["passed"], [r for r in result["results"] if not r.get("ok")])
        self.assertEqual(13, len(result["results"]))
        self.assertLess(result["wall_s"], 2)

    def test_a_failing_expectation_says_what_was_read(self):
        cpu = Cpu(program.load(EXAMPLES / "motor")).start()
        result = script.run(cpu, 'set "Cmd".start = true\nexpect "Motor_DB".speed > 1000 within 1')
        self.assertFalse(result["passed"])
        self.assertEqual(500, result["results"][1]["read"])  # 5 per 10 ms cycle: 100 cycles in 1 s


class ExtensionTests(unittest.TestCase):
    def test_a_plant_and_a_custom_instruction(self):
        class Tank(Extension):
            level = 0

            def before_cycle(self, cpu):
                cpu.write("%IW64:Int", self.level)

            def after_cycle(self, cpu):
                self.level += 2 if cpu.read("%Q0.0") else -1
                self.level = max(0, self.level)

        class Blink(Block):
            name, types = "BLINK", ("BLINK",)
            members = {"PERIOD": ("Time", 100), "Q": ("Bool", False)}

            def run(self, cpu, state):
                state.set("Q", (cpu.now_ms // state.get("PERIOD")) % 2 == 1)

        class Lamp(Extension):
            def install(self, cpu):
                cpu.registry.add(Blink)

        extra = """FUNCTION_BLOCK "Ctl"
           VAR b : BLINK; END_VAR
           VAR_OUTPUT q : Bool; END_VAR
           BEGIN #b(PERIOD := T#50ms); #q := #b.Q; END_FUNCTION_BLOCK
           DATA_BLOCK "Ctl_DB" "Ctl" BEGIN END_DATA_BLOCK"""
        body = '"D".a := "D".a; IF "D".x THEN "D".a := 1; END_IF; "Ctl_DB"(q => "D".y);'
        tank = Tank()
        cpu = cpu_of(main(body, extra), extensions=[tank, Lamp()], cycle_ms=10)
        cpu.write("%Q0.0", True)
        cpu.advance(0.1)
        self.assertEqual(20, tank.level)
        self.assertEqual(18, cpu.read("%IW64:Int"))  # the input as the program saw it in the last cycle
        seen = set()
        for _ in range(12):
            cpu.cycle()
            seen.add(cpu.read('"D".y'))
        self.assertEqual({True, False}, seen)

    def test_an_extension_by_name(self):
        from softplc.extensions import make
        self.assertIsInstance(make("softplc.extensions:Extension"), Extension)


class SerializeTests(unittest.TestCase):
    def test_the_standard_layout(self):
        udt = """TYPE "T"
           STRUCT a : Bool; b : Bool; c : Byte; d : Int; e : Bool; f : DInt; g : Array[0..1] of Byte; h : String[4]; END_STRUCT;
           END_TYPE"""
        files = main('"D".a := Serialize(SRC_VARIABLE := "S".t, DEST_ARRAY => "S".buf, POS := "S".pos);'
                     '"S".pos := 0; "D".b := Deserialize(SRC_ARRAY := "S".buf, DEST_VARIABLE => "S".u, POS := "S".pos);', udt)
        files["S.db"] = """DATA_BLOCK "S"
           NON_RETAIN
           VAR t : "T"; u : "T"; buf : Array[0..31] of Byte; pos : DInt; END_VAR
           BEGIN
           t.a := TRUE; t.c := 16#11; t.d := -2; t.e := TRUE; t.f := 16#01020304; t.g[1] := 16#AA; t.h := 'ab';
           END_DATA_BLOCK
           """
        cpu = cpu_of(files)
        cpu.cycle()
        self.assertEqual("RUN", cpu.state, cpu.reason)
        data = bytes(cpu.read('"S".buf'))
        # a,b in byte 0; c byte 1; d word 2; e 4.0; f on the next even byte 6; g at 10; h at 12: 4, 2, "ab", 2 more
        expected = bytes([0x01, 0x11, 0xFF, 0xFE, 0x01, 0x00, 1, 2, 3, 4, 0x00, 0xAA, 4, 2]) + b"ab\0\0"
        self.assertEqual(expected, data[:18])
        self.assertEqual(18, cpu.read('"S".pos'))  # Deserialize read the same 18 bytes back
        self.assertEqual(cpu.read('"S".t'), cpu.read('"S".u'))


class TcpTests(unittest.TestCase):
    def test_tcon_tsend_trcv_against_an_echo_server(self):
        import threading
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]

        def echo():
            connection, _ = listener.accept()
            with connection:
                while data := connection.recv(100):
                    connection.sendall(data.upper())
        threading.Thread(target=echo, daemon=True).start()
        extra = """FUNCTION_BLOCK "Echo"
           VAR p : TCON_IP_v4; c : TCON; s : TSEND; r : TRCV; up : Bool; go : Bool; tx : Array[0..4] of Char;
               rx : Array[0..9] of Char; got : UDInt; END_VAR
           BEGIN
           #p.ConnectionType := 16#0B; #p.ActiveEstablished := TRUE; #p.RemoteAddress.ADDR[1] := 127;
           #p.RemoteAddress.ADDR[4] := 1; #p.RemotePort := "D".w; #p.ID := 1;
           #c(REQ := TRUE, ID := 1, CONNECT := #p);
           IF #c.DONE THEN #up := TRUE; #go := TRUE; END_IF;
           #tx[0] := 'h'; #tx[1] := 'e'; #tx[2] := 'l'; #tx[3] := 'l'; #tx[4] := 'o';
           #s(REQ := #go, ID := 1, LEN := 5, DATA := #tx);
           #go := FALSE;
           #r(EN_R := #up, ID := 1, ADHOC := TRUE, DATA := #rx);
           IF #r.NDR THEN #got := #got + #r.RCVD_LEN; END_IF;
           END_FUNCTION_BLOCK
           DATA_BLOCK "Echo_DB" "Echo" BEGIN END_DATA_BLOCK"""
        cpu = cpu_of(main('"Echo_DB"();', extra))
        try:
            cpu.write('"D".w', port)
            cpu.advance(0.5)
            self.assertEqual("RUN", cpu.state, cpu.reason)
            self.assertTrue(cpu.realtime)
            self.assertEqual(5, cpu.read('"Echo_DB".got'))
            self.assertEqual("HELLO", "".join(cpu.read('"Echo_DB".rx')[:5]))
        finally:
            cpu.close()
            listener.close()


@unittest.skipUnless(HAVE_OPCUA, "asyncua is not installed")
class OpcUaTests(unittest.TestCase):
    def test_a_client_reads_and_writes_by_plcsim_names(self):
        from asyncua import ua
        from asyncua.sync import Client
        from softplc.opcua import SIEMENS_URI, Server
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        cpu = Cpu(program.load(EXAMPLES / "motor")).start()
        server = Server(cpu, port=port, say=lambda text: None).start()
        client = Client(f"opc.tcp://127.0.0.1:{port}")
        client.connect()
        try:
            index = client.get_namespace_index(SIEMENS_URI)
            node = lambda name: client.get_node(ua.NodeId(name, index))  # noqa: E731
            self.assertEqual(600, node('"Cmd"."setpoint"').read_value())
            node('"Cmd"."start"').write_data_value(ua.DataValue(ua.Variant(True, ua.VariantType.Boolean)))
            import time
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and not node('"Motor_DB"."running"').read_value():
                time.sleep(0.05)
            self.assertTrue(node('"Status"."lamp"').read_value())
        finally:
            client.disconnect()
            server.stop()


if __name__ == "__main__":
    unittest.main()
