"""The standard TCP library (library/tcpstd): its SCL run in softplc against the Python side (tcpstd.py), the generated
serializers in every layout and both byte orders, and the example against a stand-in for the fieldbus gateway.

    python -m unittest test_tcpstd
"""
import shutil
import socket
import struct
import tempfile
import threading
import time
import unittest
from pathlib import Path

import tcpstd
import vscode_bridge
from sclang.audit import audit

HERE = Path(__file__).resolve().parent
LIBRARY = HERE.parent / "library" / "tcpstd"
EXAMPLE = HERE.parents[1] / "examples" / "tcpstd"

try:
    vscode_bridge.softplc_package()
    from softplc import program
    from softplc.cpu import Cpu
    HAVE_SOFTPLC = True
except (ImportError, ValueError):
    HAVE_SOFTPLC = False

EVERYTHING = """TYPE "Part"
STRUCT
  on : Bool;
  level : Int;
END_STRUCT;
END_TYPE
TYPE "Everything"
STRUCT
  a : Bool;
  b : Bool;
  byte1 : Byte;
  small : SInt;
  letter : Char;
  word1 : Word;
  int1 : Int;
  udint1 : UDInt;
  dint1 : DInt;
  real1 : Real;
  time1 : Time;
  ulint1 : ULInt;
  lreal1 : LReal;
  text : String[5];
  flags : Array[0..9] of Bool;
  list : Array[1..6] of Int;
  pair : Array[-1..0] of Real;
  grid : Array[0..1, 0..5] of Byte;
  parts : Array[1..2] of "Part";
  last : USInt;
END_STRUCT;
END_TYPE
"""
VALUES = {"a": False, "b": True, "byte1": 200, "small": -5, "letter": "x", "word1": 0xBEEF, "int1": -1234,
          "udint1": 4000000000, "dint1": -70000, "real1": 1.5, "time1": 2500, "ulint1": 2 ** 63 + 5, "lreal1": -0.1,
          "text": "abc", "flags": [True, False, True, True, False, False, False, False, True, True],
          "list": [1, -2, 3, -4, 5, -6], "pair": [0.25, -8.0], "grid": [[1, 2, 3, 4, 5, 6], [7, 8, 9, 10, 11, 12]],
          "parts": [{"on": True, "level": 7}, {"on": False, "level": -7}], "last": 255}
IMAGE = """TYPE "Image"
STRUCT
  belt : Struct
    run : Bool;
    speed : Real;
    lanes : Array[0..9] of Bool;
  END_STRUCT;
  clock : Struct
    t_ns : ULInt;
    late : Bool;
  END_STRUCT;
  eye : Struct
    blocked : Bool;
    count : UDInt;
    raw : Int;
    angle : Array[0..5] of Real;
  END_STRUCT;
END_STRUCT;
END_TYPE
"""


class PythonSide(unittest.TestCase):
    def folder(self, **files):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        for name, text in files.items():
            (folder / f"{name}.udt").write_text(text, encoding="utf-8")
        return folder

    def test_a_fieldbus_frame_is_the_documents_example(self):
        # robot_studio, docs/fieldbus.md: "IO from the client" of channel unloader, and its LAYOUT_CHECK
        form = tcpstd.format_of("fieldbus", little=True)
        self.assertEqual("12345678 02 01 01000000 01 12345678".replace(" ", ""), tcpstd.encode(form, b"\1", 1, 2).hex())
        self.assertEqual("123456780207" + "10000000", tcpstd.encode(form, bytes(16), 7, 2)[:10].hex())
        self.assertEqual("00000010", tcpstd.encode(tcpstd.format_of("fieldbus"), bytes(16), 7, 2)[6:10].hex())

    def test_the_fingerprint_is_the_documents_example(self):
        # the same document, section 2: CHUTE/full, CHUTE/parcels, clock/t_ns -> 13 bytes, 6F4D4242
        text = ('TYPE "In"\nSTRUCT\nCHUTE : Struct\nfull : Bool;\nparcels : UDInt;\nEND_STRUCT;\n'
                "clock : Struct\nt_ns : ULInt;\nEND_STRUCT;\nEND_STRUCT;\nEND_TYPE\n")
        layout = tcpstd.Layout.of(self.folder(In=text) / "In.udt", "fieldbus")
        self.assertEqual((13, 0x6F4D4242), (layout.size, layout.fingerprint))
        data = layout.pack({"CHUTE": {"full": True, "parcels": 7}, "clock": {"t_ns": 1_500_000_000}}, little=True)
        self.assertEqual("0107000000002f685900000000", data.hex())

    def test_the_fieldbus_order(self):
        layout = tcpstd.Layout.of(self.folder(Image=IMAGE) / "Image.udt", "fieldbus")
        places = {tcpstd.scl_path(x.path)[1:]: (x.byte, x.bit) for x in layout.leaves}
        self.assertEqual([(0, 0), (0, 1), (1, 0), (2, 1), (3, -1), (5, -1), (9, -1), (13, -1), (37, 0), (38, -1)],
                         [places[p] for p in ("belt.run", "eye.blocked", "belt.lanes[0]", "belt.lanes[9]", "eye.raw",
                                              "eye.count", "belt.speed", "eye.angle[0]", "clock.late", "clock.t_ns")])
        self.assertEqual(46, layout.size)

    def test_s7_is_the_layout_of_serialize(self):
        text = (HERE.parents[1] / "examples" / "tcpframe" / "src" / "TcpDemo_typeTelegram.udt").read_text(encoding="utf-8")
        layout = tcpstd.Layout.of(self.folder(T=text) / "T.udt", "s7")
        import tcpframe
        telegram = {"cmd": 1, "seq": 7, "setpoint": 3.5, "enable": True, "reverse": False, "mode": 3,
                    "values": [10, -20, 300, 7], "text": "hello"}
        self.assertEqual(tcpframe.pack_telegram(telegram), layout.pack(telegram))

    def test_the_parser_takes_pieces_and_resynchronises(self):
        for name in ("fieldbus", "tcpframe"):
            form = tcpstd.format_of(name)
            stream = b"xx" + tcpstd.encode(form, b"one") + form.head + b"\xff" * 9 + tcpstd.encode(form, b"two")
            parser, found = tcpstd.Parser(form), []
            for byte in stream:
                found += [payload for _, _, payload in parser.feed(bytes([byte]))]
            self.assertEqual([b"one", b"two"], found, name)

    def test_what_cannot_be_generated_is_said(self):
        folder = self.folder(T='TYPE "T"\nSTRUCT\nx : DTL;\nEND_STRUCT;\nEND_TYPE\n')
        with self.assertRaisesRegex(ValueError, "x: DTL is not serialized"):
            tcpstd.Layout.of(folder / "T.udt")

    def test_the_example_is_up_to_date(self):
        client = (EXAMPLE / "src" / "Line_Client.scl").read_text(encoding="utf-8")
        for name in ("Inputs", "Outputs"):
            udt = EXAMPLE / "src" / f"Line_{name}.udt"
            layout = tcpstd.Layout.of(udt, "fieldbus")
            self.assertEqual(layout.scl(udt.name), (EXAMPLE / "src" / f"Line_{name}_Codec.scl").read_text(encoding="utf-8"))
            self.assertIn(f"{name.upper()}_SIZE : DInt := {layout.size};", client)
            self.assertIn(f"{name.upper()}_FINGERPRINT : DWord := 16#{layout.fingerprint:08X};", client)

    def test_the_offline_check_finds_nothing(self):
        self.assertEqual([], audit([LIBRARY, EXAMPLE / "src"])["findings"])


@unittest.skipUnless(HAVE_SOFTPLC, "softplc not found")
class InSoftPlc(unittest.TestCase):
    def cpu(self, **files):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        for name, text in files.items():
            (folder / name.replace("__", ".")).write_text(text, encoding="utf-8")
        self.assertEqual([], [f for f in audit([LIBRARY, folder])["findings"] if f["severity"] == "error"])
        return Cpu(program.load(LIBRARY, folder)).start()

    def codec(self, text, name, layout, values):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        (folder / "T.udt").write_text(text, encoding="utf-8")
        plan = tcpstd.Layout.of(folder / "T.udt", layout, name=name)
        cpu = self.cpu(T__udt=text, Codec__scl=plan.scl(), D__db=f"""DATA_BLOCK "D"
VAR
  little : Bool;
  start : DInt;
  length : DInt;
  written : DInt;
  taken : DInt;
  x : "{name}";
  y : "{name}";
  tx : "Tcp_typeBuffer";
  rx : "Tcp_typeBuffer";
END_VAR
BEGIN
END_DATA_BLOCK
""", Main__scl=f"""ORGANIZATION_BLOCK "Main" {{ S7_Optimized_Access := \'TRUE\' }}
BEGIN
  "D".taken := "{name}_FromBytes"(start := "D".start, length := "D".length, little := "D".little, value := "D".x, buffer := "D".rx);
  "D".written := "{name}_ToBytes"(start := "D".start, little := "D".little, value := "D".x, buffer := "D".tx);
END_ORGANIZATION_BLOCK
""")
        db = cpu.dbs["D"]
        for little in (False, True):
            for start in (0, 10):
                data = plan.pack(values, little)
                self.assertEqual(data, plan.pack(plan.unpack(data, little), little))
                db.get("rx").get("data").items[start:start + len(data)] = list(data)
                for key, value in (("little", little), ("start", start), ("length", len(data))):
                    db.set(key, value)
                cpu.cycle()
                self.assertEqual("RUN", cpu.state, cpu.reason)
                self.assertEqual((start + plan.size,) * 2, (db.get("taken"), db.get("written")))
                self.assertEqual(data.hex(), bytes(db.get("tx").get("data").items[start:start + len(data)]).hex())
        self.assertEqual(plan.unpack(data, True), plan.unpack(plan.pack(db.get("x").plain(), True), True))
        db.set("length", plan.size - 1)
        cpu.cycle()
        self.assertEqual(-1, db.get("taken"))
        db.set("start", 2048 - plan.size + 1)
        cpu.cycle()
        self.assertEqual(-1, db.get("written"))
        return cpu

    def test_every_type_there_and_back(self):
        for layout in ("packed", "s7"):
            with self.subTest(layout):
                x = self.codec(EVERYTHING, "Everything", layout, VALUES).dbs["D"].get("x").plain()
                self.assertEqual((-1234, 4000000000, 1.5, "abc", "x", 2500, -0.1),
                                 tuple(x[k] for k in ("int1", "udint1", "real1", "text", "letter", "time1", "lreal1")))
                self.assertEqual((VALUES["list"], VALUES["flags"], VALUES["grid"], VALUES["pair"]),
                                 (x["list"], x["flags"], x["grid"], x["pair"]))

    def test_a_fieldbus_image_there_and_back(self):
        self.codec(IMAGE, "Image", "fieldbus", {
            "belt": {"run": True, "speed": 0.5, "lanes": [i % 3 == 0 for i in range(10)]},
            "eye": {"blocked": True, "count": 77, "raw": -3, "angle": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]},
            "clock": {"t_ns": 2 ** 40 + 1, "late": True}})

    PARSE = {"D__db": """DATA_BLOCK "D"
VAR
  kind : Int;
  little : Bool;
  newData : Bool;
  rcvdLen : DInt;
  length : DInt;
  type : Byte;
  node : Byte;
  frames : DInt;
  format : "Tcp_typeFormat";
  chunk : "Tcp_typeBuffer";
  payload : "Tcp_typeBuffer";
  frame : "Tcp_typeBuffer";
  frameLen : DInt;
END_VAR
BEGIN
END_DATA_BLOCK
""", "P_DB__db": 'DATA_BLOCK "P_DB"\n"Tcp_Parser"\nBEGIN\nEND_DATA_BLOCK\n', "Main__scl": """ORGANIZATION_BLOCK "Main" { S7_Optimized_Access := \'TRUE\' }
VAR_TEMP
  okay : Bool;
END_VAR
BEGIN
  #okay := "Tcp_Format"(kind := "D".kind, little := "D".little, format := "D".format);
  "P_DB"(newData := "D".newData, rcvdLen := "D".rcvdLen, timeout := T#300MS, format := "D".format, chunk := "D".chunk,
         payload := "D".payload);
  "D".newData := FALSE;
  "D".length := -1;
  IF "P_DB".frameReady THEN
    "D".length := "P_DB".payloadLen;
    "D".type := "P_DB".frameType;
    "D".node := "P_DB".node;
    "D".frameLen := "Tcp_Build"(frameType := "D".type, node := "D".node, payloadLen := "D".length, format := "D".format,
                                payload := "D".payload, frame := "D".frame);
  END_IF;
END_ORGANIZATION_BLOCK
"""}

    def feed(self, cpu, chunks, cycles=30):
        """The payloads that come out, one chunk in a cycle; every frame is built again and must be the same bytes."""
        db, found, chunks = cpu.dbs["D"], [], list(chunks)
        for _ in range(len(chunks) + cycles):
            if chunks:
                chunk = chunks.pop(0)
                db.get("chunk").get("data").items[:len(chunk)] = list(chunk)
                db.set("newData", True)
                db.set("rcvdLen", len(chunk))
            cpu.cycle()
            self.assertEqual("RUN", cpu.state, cpu.reason)
            if db.get("length") >= 0:
                payload = bytes(db.get("payload").get("data").items[:db.get("length")])
                found.append((db.get("type"), db.get("node"), payload))
                self.frames.append(bytes(db.get("frame").get("data").items[:db.get("frameLen")]))
        return found

    def parser(self, name, little=False):
        cpu = self.cpu(**self.PARSE)
        cpu.dbs["D"].set("kind", tcpstd.KINDS[name])
        cpu.dbs["D"].set("little", little)
        self.frames = []
        return cpu, tcpstd.format_of(name, little)

    def test_every_format_in_one_chunk_and_byte_by_byte(self):
        for name in tcpstd.FORMATS:
            for little in (False, True):
                cpu, form = self.parser(name, little)
                typed = name == "fieldbus"
                want = [(3, 9, b"first"), (1, 9, b""), (7, 9, bytes(range(32, 132)))] if typed else \
                    [(0, 0, b"first"), (0, 0, b"2"), (0, 0, bytes(range(32, 132)))]
                frames = [tcpstd.encode(form, p, t, n) for t, n, p in want]
                stream = b"".join(frames)
                with self.subTest(name=name, little=little):
                    self.assertEqual(want, self.feed(cpu, [stream]))
                    self.assertEqual(frames, self.frames)  # Tcp_Build makes the same bytes
                    self.assertEqual(want, self.feed(cpu, [stream[i:i + 1] for i in range(len(stream))]))
                    self.assertEqual(want, [f for f in tcpstd.Parser(form).feed(stream)])
                    self.assertEqual((0, 0), (cpu.read('"P_DB".droppedBytes'), cpu.read('"P_DB".badFrames')))

    def test_rubbish_false_heads_and_a_bad_tail(self):
        cpu, form = self.parser("fieldbus")
        torn = bytearray(tcpstd.encode(form, b"torn", 1))
        torn[-1] = 0
        stream = b"\x12\x34" + form.head + b"\0\1\xff\xff\xff\xff" + bytes(torn) + tcpstd.encode(form, b"good", 1)
        self.assertEqual([(1, 0, b"good")], self.feed(cpu, [stream]))
        self.assertEqual(len(stream) - 18, cpu.read('"P_DB".droppedBytes'))
        self.assertEqual(2, cpu.read('"P_DB".badFrames'))

    def test_a_frame_longer_than_the_buffer_is_stepped_over(self):
        cpu, form = self.parser("fieldbus")
        stream = tcpstd.encode(form, form.head * 1500, 12) + tcpstd.encode(form, b"after", 1)
        self.assertEqual([(1, 0, b"after")], self.feed(cpu, [stream[i:i + 2048] for i in range(0, len(stream), 2048)]))
        self.assertEqual((1, 0), (cpu.read('"P_DB".skippedFrames'), cpu.read('"P_DB".droppedBytes')))

    def test_an_endless_line_is_dropped_with_its_end(self):
        cpu, form = self.parser("line")
        chunks = [b"x" * 1500] * 3 + [b"end\r\nnext\r\n"]
        self.assertEqual([(0, 0, b"next")], self.feed(cpu, chunks))

    def test_an_unfinished_frame_times_out(self):
        cpu, form = self.parser("fieldbus")
        self.assertEqual([], self.feed(cpu, [tcpstd.encode(form, b"lost", 1)[:12]], cycles=40))
        self.assertEqual([(1, 0, b"next")], self.feed(cpu, [tcpstd.encode(form, b"next", 1)]))


class Gateway(threading.Thread):
    """What the example needs of robot_studio's gateway: LAYOUT_CHECK, HOLD, an input image every 4 ms."""

    def __init__(self, little, wrong=False):
        super().__init__(daemon=True)
        self.little, self.wrong = little, wrong
        self.inputs = tcpstd.Layout.of(EXAMPLE / "src" / "Line_Inputs.udt", "fieldbus")
        self.outputs = tcpstd.Layout.of(EXAMPLE / "src" / "Line_Outputs.udt", "fieldbus")
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.port = self.listener.getsockname()[1]
        self.blocked, self.taken, self.seen, self.stop = False, [], [], False

    def run(self):
        self.listener.settimeout(10)
        sock, _ = self.listener.accept()
        form = tcpstd.format_of("fieldbus", self.little)
        parser, scan, checked = tcpstd.Parser(form), 0, False
        sock.settimeout(0.004)
        order = "<4I" if self.little else ">4I"
        while not self.stop:
            try:
                data = sock.recv(4096)
            except socket.timeout:
                data = b""
            for type_, node, payload in parser.feed(data):
                self.seen.append((type_, node))
                if type_ == 7:
                    own = (self.inputs.fingerprint, self.inputs.size, self.outputs.fingerprint, self.outputs.size)
                    checked = not self.wrong and struct.unpack(order, payload) == own
                    sock.sendall(tcpstd.encode(form, struct.pack(order, *own) + bytes([checked]), 7))
                elif type_ == 13:
                    now = self.outputs.pack({"belt": {"run": False, "speed": 0.75}}, self.little)
                    sock.sendall(b"rubbish" + tcpstd.encode(form, now, 13))
                elif type_ == 1:
                    self.taken.append(self.outputs.unpack(payload, self.little))
            scan += 1
            image = {"belt": {"running": True, "speed": 0.5}, "eye": {"blocked": self.blocked, "count": scan},
                     "clock": {"t_ns": scan * 4_000_000, "scan": scan}}
            sock.sendall(tcpstd.encode(form, self.inputs.pack(image, self.little), 1))
        sock.close()
        self.listener.close()


@unittest.skipUnless(HAVE_SOFTPLC, "softplc not found")
class ExampleAgainstAGateway(unittest.TestCase):
    def run_example(self, little, until, **options):
        gateway = Gateway(little, **options)
        gateway.start()
        cpu = Cpu(program.load(EXAMPLE)).start()
        try:
            cpu.write('"Line_DB".port', gateway.port)
            cpu.write('"Line_DB".little', little)
            end = time.monotonic() + 15
            while time.monotonic() < end and not until(cpu, gateway):
                cpu.cycle()
                self.assertEqual("RUN", cpu.state, cpu.reason)
            self.assertTrue(until(cpu, gateway), (gateway.seen[-5:], cpu.read('"Line_Client_DB".droppedBytes')))
        finally:
            gateway.stop = True
            gateway.join(5)
            cpu.close()
        return cpu, gateway

    def test_the_whole_session_in_both_byte_orders(self):
        for little in (False, True):
            with self.subTest(little=little):
                def done(cpu, gateway):
                    gateway.blocked = len(gateway.taken) > 20
                    return len(gateway.taken) > 40
                cpu, gateway = self.run_example(little, done)
                self.assertEqual([(7, 1), (13, 1), (1, 1)], list(dict.fromkeys(gateway.seen)))
                self.assertEqual({"run": True, "speed": 1.5}, gateway.taken[15]["belt"])
                self.assertEqual({"run": False, "speed": 1.5}, gateway.taken[-1]["belt"])
                self.assertGreater(gateway.taken[-1]["clock"]["ack_ns"], 0)
                self.assertEqual(7, cpu.read('"Line_Client_DB".droppedBytes'))  # the "rubbish"

    def test_another_layout_is_said_and_nothing_is_written(self):
        _, gateway = self.run_example(False, lambda cpu, g: cpu.read('"Line_Client_DB".layoutMismatch'), wrong=True)
        self.assertEqual([], gateway.taken)


if __name__ == "__main__":
    unittest.main()
