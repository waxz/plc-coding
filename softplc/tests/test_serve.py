"""Serving over OPC UA: a variable without a value is left out, and a server that cannot start ends."""
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from softplc.opcua import Server

try:
    import asyncua  # noqa: F401
except ImportError:
    asyncua = None
MAIN = 'ORGANIZATION_BLOCK "Main" { S7_Optimized_Access := \'TRUE\' }\nVAR_TEMP\n    n : Int;\nEND_VAR\nBEGIN\n    #n := 1;\nEND_ORGANIZATION_BLOCK\n'


class Cpu:
    cycle_ms, state, outputs, cycles = 10, "RUN", bytearray(1), 0

    def leaves(self):
        return [("Good", lambda: 5, lambda v: None, "Int"), ("Odd", lambda: None, lambda v: None, "Hw_Submodule")]

    def cycle(self):
        pass


@unittest.skipUnless(asyncua, "asyncua is not installed")
class Serve(unittest.TestCase):
    def port(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            return s.getsockname()[1]

    def test_a_variable_without_a_value_is_left_out(self):
        said = []
        server = Server(Cpu(), port=self.port(), say=said.append).start()
        server.stop()
        self.assertIn("1 tags", said[0])
        self.assertIn("not served: Odd", said[1])

    def test_a_port_in_use_ends_the_process(self):
        with tempfile.TemporaryDirectory() as folder, socket.socket() as taken:
            Path(folder, "Main.scl").write_text(MAIN)
            taken.bind(("127.0.0.1", 0))
            taken.listen()
            done = subprocess.run([sys.executable, "-m", "softplc", "serve", folder, "--control", "--port", str(taken.getsockname()[1])],
                                  cwd=Path(__file__).resolve().parents[1], stdin=subprocess.PIPE, capture_output=True, text=True, timeout=20)
            self.assertEqual(1, done.returncode)
            self.assertIn("STOP: ", done.stdout)


if __name__ == "__main__":
    unittest.main()
