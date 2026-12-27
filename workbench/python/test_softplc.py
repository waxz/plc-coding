"""softplc: SCL and LAD (through sclang/lad2scl) run on this machine, test scripts in simulated time,
extensions, and the OPC UA server as PLCSIM names its tags.

    python -m unittest test_softplc
"""
import shutil
import socket
import tempfile
import unittest
from pathlib import Path

from softplc import program, script
from softplc.cpu import Cpu
from softplc.extensions import Extension
from softplc.instructions import Block

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"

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
    return {"D.db": DATA, "Main.scl": f'{extra}\nORGANIZATION_BLOCK "Main"\nBEGIN\n{body}\nEND_ORGANIZATION_BLOCK\n'}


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
        loaded = program.load(EXAMPLES / "bridge-test")
        self.assertEqual('"Status".lamp := "Motor_DB".running;', loaded.blocks["LAMP"].scl.splitlines()[-1])

    def test_a_latch_a_fork_and_an_edge(self):
        import test_ladder_draw as t
        xml = t.block(t.tag(1, "start") + t.tag(2, "stop") + t.tag(3, "run") + t.tag(4, "pulse") + t.tag(5, "mem") +
                      t.tag(6, "run") +
                      '<Part Name="Contact" UId="10" /><Part Name="Contact" UId="11" /><Part Name="O" UId="12">'
                      '<TemplateValue Name="Card">2</TemplateValue></Part><Part Name="Contact" UId="13"><Negated Name="operand" />'
                      '</Part><Part Name="Coil" UId="14" /><Part Name="PCoil" UId="15" />',
                      [("rail", ["10.in", "11.in"]), ("@1", ["10.operand"]), ("@6", ["11.operand"]),
                       ("10.out", ["12.in1"]), ("11.out", ["12.in2"]), ("12.out", ["13.in"]), ("@2", ["13.operand"]),
                       ("13.out", ["14.in", "15.in"]), ("@3", ["14.operand"]), ("@4", ["15.operand"]), ("@5", ["15.bit"])])
        text = xml.decode().replace('Scope="GlobalVariable"', 'Scope="GlobalVariable"')
        # the tags are members of DB "L": the LAD block names them "L".x
        text = text.replace('<Component Name="', '<Component Name="L" /><Component Name="')
        files = {"L.db": 'DATA_BLOCK "L"\nNON_RETAIN\n VAR start : Bool; stop : Bool; run : Bool; pulse : Bool; mem : Bool; END_VAR\n'
                         'BEGIN\nEND_DATA_BLOCK\n',
                 "T.xml": text, "Main.scl": 'ORGANIZATION_BLOCK "Main"\nBEGIN\n"T"();\nEND_ORGANIZATION_BLOCK\n'}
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
        cpu = Cpu(program.load(EXAMPLES / "bridge-test")).start()
        result = script.run(cpu, (EXAMPLES / "bridge-test" / "motor_test.txt").read_text())
        self.assertTrue(result["passed"], [r for r in result["results"] if not r.get("ok")])
        self.assertEqual(13, len(result["results"]))
        self.assertLess(result["wall_s"], 2)

    def test_a_failing_expectation_says_what_was_read(self):
        cpu = Cpu(program.load(EXAMPLES / "bridge-test")).start()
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


@unittest.skipUnless(HAVE_OPCUA, "asyncua is not installed")
class OpcUaTests(unittest.TestCase):
    def test_the_bridges_client_reads_and_writes_as_on_plcsim(self):
        from bridge.plc import OpcUaLink
        from softplc.opcua import Server
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        cpu = Cpu(program.load(EXAMPLES / "bridge-test")).start()
        server = Server(cpu, port=port, say=lambda text: None).start()
        link = OpcUaLink("127.0.0.1", port=port)
        try:
            self.assertEqual(600, link.read(['"Cmd".setpoint'])['"Cmd".setpoint'])
            link.write({'"Cmd".start': True})
            import time
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and not link.read(['"Motor_DB".running'])['"Motor_DB".running']:
                time.sleep(0.05)
            self.assertTrue(link.read(['"Status".lamp'])['"Status".lamp'])
        finally:
            link.close()
            server.stop()


if __name__ == "__main__":
    unittest.main()
