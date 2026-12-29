"""The TcpFrame library (library/tcpframe): its SCL run in softplc, fed by hand and against the Python
server in each of its modes, and the Python side (tcpframe.py) on its own.

    python -m unittest test_tcpframe
"""
import shutil
import struct
import tempfile
import time
import unittest
from pathlib import Path

import tcpframe
import vscode_bridge

HERE = Path(__file__).resolve().parent
LIBRARY = HERE.parent / "library" / "tcpframe"
DEMO = HERE.parents[1] / "examples" / "tcpframe"

try:
    vscode_bridge.softplc_package()
    from softplc import program
    from softplc.cpu import Cpu
    HAVE_SOFTPLC = True
except (ImportError, ValueError):
    HAVE_SOFTPLC = False


class PythonSide(unittest.TestCase):
    def test_crc_check_value(self):
        self.assertEqual(0x29B1, tcpframe.crc16(b"123456789"))

    def test_a_frame_and_back(self):
        frame = tcpframe.encode(b"abc")
        self.assertEqual(b"\xA5\x5A\x00\x03abc", frame[:7])
        self.assertEqual([b"abc"], tcpframe.Parser().feed(frame))

    def test_the_parser_takes_pieces_and_resynchronises(self):
        parser = tcpframe.Parser()
        stream = b"xx" + tcpframe.encode(b"one") + b"\xA5\x5A\x00\x02zz\x00\x00" + tcpframe.encode(b"two")
        found = []
        for byte in stream:
            found += parser.feed(bytes([byte]))
        self.assertEqual([b"one", b"two"], found)
        self.assertEqual(1, parser.stats["crc_errors"])

    def test_the_telegram_layout_is_32_bytes(self):
        telegram = {"cmd": 1, "seq": 7, "setpoint": 3.5, "enable": True, "reverse": False, "mode": 3,
                    "values": [10, -20, 300, 7], "text": "hello"}
        data = tcpframe.pack_telegram(telegram)
        self.assertEqual(32, len(data))
        self.assertEqual((1, 7), struct.unpack_from(">HI", data))
        self.assertEqual(0b01, data[10])
        self.assertEqual(telegram, tcpframe.unpack_telegram(data))


def cpu_with(files):
    """The library and some test blocks in softplc."""
    folder = Path(tempfile.mkdtemp())
    try:
        for name, text in files.items():
            (folder / name).write_text(text, encoding="utf-8")
        return Cpu(program.load(LIBRARY, folder)).start()
    finally:
        shutil.rmtree(folder)


FEED = {
    "Feed.db": """DATA_BLOCK "Feed"
NON_RETAIN
   VAR
      newData : Bool;
      rcvdLen : UDInt;
      chunk : "TcpFrame_typeBuffer";
      payload : "TcpFrame_typeBuffer";
      frameReady : Bool;
      payloadLen : UInt;
      pack : "TcpFrame_typeBuffer";
      packLen : UInt;
      frame : "TcpFrame_typeBuffer";
      frameLen : UInt;
   END_VAR
BEGIN
END_DATA_BLOCK
""",
    "Rx_DB.db": 'DATA_BLOCK "Rx_DB"\nNON_RETAIN\n"TcpFrame_Receiver"\nBEGIN\nEND_DATA_BLOCK\n',
    "Main.scl": """ORGANIZATION_BLOCK "Main" { S7_Optimized_Access := \'TRUE\' }
BEGIN
   "Rx_DB"(newData := "Feed".newData, rcvdLen := "Feed".rcvdLen, timeout := T#500MS,
           chunk := "Feed".chunk, payload := "Feed".payload);
   "Feed".frameReady := "Rx_DB".frameReady;
   "Feed".payloadLen := "Rx_DB".payloadLen;
   "Feed".newData := FALSE;
END_ORGANIZATION_BLOCK
"""}


@unittest.skipUnless(HAVE_SOFTPLC, "softplc not found")
class ReceiverInSoftPlc(unittest.TestCase):
    """TcpFrame_Receiver fed chunk by chunk, as TRCV would."""

    def setUp(self):
        self.cpu = cpu_with(FEED)
        self.feed = self.cpu.dbs["FEED"]

    def chunk(self, data):
        items = self.feed.get("chunk").get("data").items
        items[:len(data)] = list(data)
        self.feed.set("newData", True)
        self.feed.set("rcvdLen", len(data))
        return self.cycle()

    def cycle(self):
        self.cpu.cycle()
        self.assertEqual("RUN", self.cpu.state, self.cpu.reason)
        if self.feed.get("frameReady"):
            length = self.feed.get("payloadLen")
            return bytes(self.feed.get("payload").get("data").items[:length])
        return None

    def stats(self):
        rx = self.cpu.dbs["RX_DB"]
        return {k: rx.get(k) for k in ("framesOk", "crcErrors", "lengthErrors", "droppedBytes", "overflows",
                                        "timeouts", "pending")}

    def test_one_frame(self):
        self.assertEqual(b"hello", self.chunk(tcpframe.encode(b"hello")))

    def test_frames_that_came_together_come_out_one_per_cycle(self):
        stream = tcpframe.encode(b"a") + tcpframe.encode(b"bb") + tcpframe.encode(b"ccc")
        self.assertEqual(b"a", self.chunk(stream))
        self.assertEqual(b"bb", self.cycle())
        self.assertEqual(b"ccc", self.cycle())
        self.assertIsNone(self.cycle())
        self.assertEqual(0, self.stats()["pending"])

    def test_a_frame_in_pieces(self):
        frame = tcpframe.encode(bytes(range(100)))
        self.assertIsNone(self.chunk(frame[:1]))
        self.assertIsNone(self.chunk(frame[1:3]))
        self.assertIsNone(self.chunk(frame[3:50]))
        self.assertEqual(bytes(range(100)), self.chunk(frame[50:]))

    def test_rubbish_and_a_bad_crc_are_skipped(self):
        bad = bytearray(tcpframe.encode(b"bad"))
        bad[-1] ^= 0xFF
        found = self.chunk(b"\x00\xA5\x01" + bytes(bad) + tcpframe.encode(b"good"))
        self.assertEqual(b"good", found)
        stats = self.stats()
        self.assertEqual((1, 1), (stats["framesOk"], stats["crcErrors"]))
        self.assertEqual(3 + len(bad), stats["droppedBytes"])

    def test_a_length_over_the_limit(self):
        found = self.chunk(b"\xA5\x5A\xFF\xFF" + tcpframe.encode(b"after"))
        self.assertEqual(b"after", found)
        self.assertEqual(1, self.stats()["lengthErrors"])

    def test_an_unfinished_frame_times_out(self):
        self.assertIsNone(self.chunk(tcpframe.encode(b"lost")[:5]))
        self.cpu.advance(0.6)
        self.assertGreaterEqual(self.stats()["timeouts"], 1)
        self.assertEqual(b"next", self.chunk(tcpframe.encode(b"next")))

    def test_a_burst_of_small_frames_asks_for_backpressure(self):
        burst = b"".join(tcpframe.encode(b"abc") for _ in range(113))  # 1017 bytes, 113 frames
        self.assertEqual(b"abc", self.chunk(burst))
        self.assertTrue(self.cpu.dbs["RX_DB"].get("ready"))
        self.chunk(burst)
        self.assertFalse(self.cpu.dbs["RX_DB"].get("ready"))  # TRCV must wait now
        self.chunk(burst)  # a caller that does not wait loses what was kept
        self.assertEqual(1, self.stats()["overflows"])

    def test_with_backpressure_no_frame_is_lost(self):
        burst = b"".join(tcpframe.encode(b"abc") for _ in range(113))
        waiting, found = [burst] * 3, 0
        for _ in range(400):
            if waiting and self.cpu.dbs["RX_DB"].get("ready"):
                found += self.chunk(waiting.pop()) is not None
            else:
                found += self.cycle() is not None
        self.assertEqual((339, 0), (found, self.stats()["overflows"]))

    def test_build_and_crc_in_scl_agree_with_python(self):
        files = dict(FEED)
        files["Main.scl"] = """ORGANIZATION_BLOCK "Main" { S7_Optimized_Access := \'TRUE\' }
BEGIN
   "Feed".frameLen := "TcpFrame_Build"(payloadLen := "Feed".packLen, payload := "Feed".pack, frame := "Feed".frame);
END_ORGANIZATION_BLOCK
"""
        cpu = cpu_with(files)
        feed = cpu.dbs["FEED"]
        feed.get("pack").get("data").items[:9] = list(b"123456789")
        feed.set("packLen", 9)
        cpu.cycle()
        length = feed.get("frameLen")
        self.assertEqual(tcpframe.encode(b"123456789"), bytes(feed.get("frame").get("data").items[:length]))


@unittest.skipUnless(HAVE_SOFTPLC, "softplc not found")
class DemoAgainstTheServer(unittest.TestCase):
    """examples/tcpframe in softplc (real time, real sockets) and tcpframe.Server on 127.0.0.1."""

    def run_mode(self, mode, seconds=4.5):
        server, _ = tcpframe.serve("127.0.0.1", 0, mode)
        cpu = Cpu(program.load(DEMO)).start()
        try:
            cpu.write('"TcpDemo_DB".port', server.server_address[1])
            cpu.advance(seconds)
            self.assertEqual("RUN", cpu.state, cpu.reason)
            return cpu.read('"TcpDemo_DB"'), server.stats
        finally:
            cpu.close()
            server.shutdown()
            server.server_close()

    def check(self, mode, crc_errors):
        db, served = self.run_mode(mode)
        self.assertTrue(db["connected"])
        self.assertGreaterEqual(db["inOrder"], 5, db)
        self.assertEqual((0, 0), (db["outOfOrder"], db["unpackErrors"]), db)
        self.assertEqual(0, served["bad_requests"])  # the server read every PLC telegram
        self.assertEqual(served["requests"], db["sent"])
        rx = db["rx"]
        self.assertEqual((2, 3, "ok", 10), (rx["cmd"], rx["mode"], rx["text"], rx["values"][3]))
        self.assertEqual(rx["seq"], rx["values"][0])
        if crc_errors:
            self.assertGreater(db["client"]["crcErrors"], 0)
        return db

    def test_normal(self):
        self.check("normal", False)

    def test_fragmented(self):
        self.check("split", False)

    def test_coalesced(self):
        self.check("coalesce", False)

    def test_rubbish_between_frames(self):
        self.check("junk", True)


if __name__ == "__main__":
    unittest.main()
