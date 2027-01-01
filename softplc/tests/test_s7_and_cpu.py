"""S7 communication with the soft CPU, and the CPU types' limits."""
import socket
import struct
import tempfile
import time
import unittest
from pathlib import Path

from softplc import program
from softplc.cpu import Cpu
from softplc.layout import write as layout_write
from softplc.s7 import S7Server, fields
from softplc.timing import CPUS, cpu_type
from softplc.values import Unsupported

try:
    from snap7.client import Client
    from snap7.type import Area
except ImportError:
    Client = None

DATA = """DATA_BLOCK "Data"
{ S7_Optimized_Access := 'FALSE' }
   VAR
      run : Bool;
      done : Bool;
      count : Int;
      speed : Real;
      name : String[6];
      list : Array[1..3] of DInt;
   END_VAR
BEGIN
END_DATA_BLOCK
"""
FAST = """DATA_BLOCK "Fast"
{ S7_Optimized_Access := 'TRUE' }
   VAR
      x : Int;
   END_VAR
BEGIN
END_DATA_BLOCK
"""
MAIN = """ORGANIZATION_BLOCK "Main"
BEGIN
    IF "Data".run THEN
        "Data".count := "Data".count + 1;
        "Data".done := TRUE;
    END_IF;
END_ORGANIZATION_BLOCK
"""
LOOP = """ORGANIZATION_BLOCK "Main"
VAR_TEMP
    i : DInt;
    x : Real;
END_VAR
BEGIN
    FOR #i := 1 TO 2000 DO
        #x := #x * 1.5;
    END_FOR;
END_ORGANIZATION_BLOCK
"""


def made(folder, numbers=None, **sources):
    for name, text in sources.items():
        Path(folder, f"{name}.{'db' if text.startswith('DATA_BLOCK') else 'scl'}").write_text(text)
    loaded = program.load(folder)
    loaded.numbers.update(numbers or {})
    return loaded


class CpuTypes(unittest.TestCase):
    def run_loop(self, **options):
        with tempfile.TemporaryDirectory() as folder:
            cpu = Cpu(made(folder, Main=LOOP), cycle_ms=1, **options).start()
            cpu.cycle()
            return cpu

    def test_a_slower_cpu_takes_longer_and_the_clock_follows(self):
        fast, slow = self.run_loop(cpu_type="1518"), self.run_loop(cpu_type="1511-AK")
        self.assertEqual(1, fast.now_ms)  # quicker than the minimum cycle time
        self.assertGreater(slow.longest_cycle_ms, 20 * fast.longest_cycle_ms)
        self.assertEqual(max(1, slow.longest_cycle_ms), slow.now_ms)
        self.assertIsNone(self.run_loop().meter)

    def test_the_cycle_monitoring_stops_the_cpu(self):
        cpu = self.run_loop(cpu_type="1511-AK", max_cycle_ms=0.5)
        self.assertEqual("STOP", cpu.state)
        self.assertIn("cycle time exceeded", cpu.reason)

    def test_data_that_does_not_fit_is_refused(self):
        small = {"bit_ns": 1, "word_ns": 1, "int_ns": 1, "real_ns": 1, "data_bytes": 8}
        with tempfile.TemporaryDirectory() as folder:
            self.assertRaises(Unsupported, Cpu(made(folder, Main=MAIN, Data=DATA), cpu_type=small).start)

    def test_names(self):
        self.assertIs(CPUS["1516"], cpu_type("cpu1516"))
        self.assertRaises(ValueError, cpu_type, "1200")


class S7Layout(unittest.TestCase):
    def test_offsets_are_those_of_serialize(self):
        with tempfile.TemporaryDirectory() as folder:
            cpu = Cpu(made(folder, Main=MAIN, Data=DATA)).start()
            db = cpu.dbs["DATA"]
            for name, value in (("run", True), ("count", -2), ("speed", 1.5), ("name", "abc")):
                db.set(name, value)
            db.get("list").set(3, 70000)
            out = [0] * 64
            end = layout_write(db, None, out, 0)
            found, size = fields(db)
            from softplc.s7 import _DataBlock
            self.assertEqual(end, size)
            self.assertEqual(bytes(out[:end]), bytes(_DataBlock(db).bytes[:end]))


@unittest.skipUnless(Client, "python-snap7 is not installed")
class S7Communication(unittest.TestCase):
    def test_a_client_reads_and_writes_between_cycles(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        with tempfile.TemporaryDirectory() as folder:
            cpu = Cpu(made(folder, {"Data": 5, "Fast": 6}, Main=MAIN, Data=DATA, Fast=FAST)).start()
            said = []
            server = S7Server(cpu, port=port, say=said.append).start()

            def cycle():
                server.before_cycle()
                cpu.cycle()
                server.after_cycle()

            client = Client()
            try:
                self.assertIn("DB5", said[0])
                self.assertNotIn("DB6", said[0])  # optimized: no addresses
                cycle()
                client.connect("127.0.0.1", 0, 1, port)
                client.write_area(Area.DB, 5, 0, bytearray([1]))  # run
                client.write_area(Area.MK, 0, 10, bytearray([0xAB]))
                cycle()
                self.assertEqual(0xAB, cpu.memory[10])
                self.assertEqual(1, cpu.dbs["DATA"].get("count"))
                data = client.read_area(Area.DB, 5, 0, 4)
                self.assertEqual((3, 1), (data[0], struct.unpack(">h", bytes(data[2:4]))[0]))
                cpu.write('"Data".speed', 2.5)  # as OPC UA would: it is not overwritten by older bytes
                cycle()
                self.assertEqual(2.5, struct.unpack(">f", bytes(client.read_area(Area.DB, 5, 4, 4)))[0])
                self.assertTrue(str(client.get_cpu_state()).endswith("Run"))
            finally:
                client.disconnect()
                server.stop()


if __name__ == "__main__":
    unittest.main()
