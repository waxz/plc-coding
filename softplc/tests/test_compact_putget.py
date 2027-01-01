"""TSEND_C, TRCV_C, PUT and GET, in the interpreter and compiled. PUT and GET talk to snap7's S7 server, so the C++
program's S7 client is checked against someone else's."""
import socket
import unittest

from softplc import cpp, program
from softplc.cpu import Cpu

from tests.test_cpp import HAVE, Echo, written

try:
    from snap7.server import Server
    from snap7.type import SrvArea
except ImportError:
    Server = None


def backends():
    if not HAVE:
        return [Cpu]
    from softplc.native import NativeCpu
    return [Cpu, NativeCpu]


COMPACT = """FUNCTION_BLOCK "Client"
VAR_INPUT port : UInt; END_VAR
VAR p : TCON_IP_v4; s : TSEND_C; r : TRCV_C; tx : Array[0..4] of Byte; rx : Array[0..9] of Byte; got : UDInt;
    sent : Int; opening : Bool; idle : Bool; closed : Bool; stop : Bool; END_VAR
BEGIN
#p.ConnectionType := 16#0B; #p.ActiveEstablished := TRUE; #p.RemoteAddress.ADDR[1] := 127;
#p.RemoteAddress.ADDR[4] := 1; #p.RemotePort := #port; #p.ID := 7;
#tx[0] := 104; #tx[1] := 101; #tx[2] := 108; #tx[3] := 108; #tx[4] := 111;
#s(REQ := TRUE, CONT := NOT #stop, LEN := 5, CONNECT := #p, DATA := #tx);
#r(EN_R := TRUE, CONT := NOT #stop, ADHOC := TRUE, CONNECT := #p, DATA := #rx);
IF #s.STATUS = 16#7001 THEN #opening := TRUE; END_IF;
IF #s.DONE THEN #sent := #sent + 1; END_IF;
IF #s.STATUS = 16#7004 THEN #idle := TRUE; END_IF;
IF #r.DONE THEN #got := #got + #r.RCVD_LEN; END_IF;
IF #stop AND #s.STATUS = 16#7000 AND #r.STATUS = 16#7000 THEN #closed := TRUE; END_IF;
#stop := #got >= 5;
END_FUNCTION_BLOCK
DATA_BLOCK "Client_DB" "Client" BEGIN END_DATA_BLOCK
DATA_BLOCK "D" VAR port : UInt; END_VAR BEGIN END_DATA_BLOCK
ORGANIZATION_BLOCK "Main"
BEGIN
    "Client_DB"(port := "D".port);
END_ORGANIZATION_BLOCK
"""

REMOTE = """DATA_BLOCK "L"
{ S7_Optimized_Access := 'FALSE' }
VAR send : Array[0..2] of Byte; got : Array[0..3] of Byte; word : Word; bit : Bool; real : Real;
    big : Array[0..599] of Byte; back : Array[0..599] of Byte; END_VAR
BEGIN
END_DATA_BLOCK
FUNCTION_BLOCK "C"
VAR g : GET; p : PUT; large : PUT; again : GET; missing : GET; short : GET; nowhere : PUT; cycles : Int; i : Int;
    ndr : Int; done : Int; over : Int; returned : Int; refused : Word; mismatch : Word; unknown : Word; END_VAR
BEGIN
    #cycles := #cycles + 1;
    "L".send[0] := 16#AA; "L".send[2] := 16#BB; "L".real := 2.5;
    FOR #i := 0 TO 599 DO "L".big[#i] := INT_TO_BYTE(#i MOD 251); END_FOR;
    #g(REQ := #cycles > 1, ID := W#16#100, ADDR_1 := P#DB10.DBX4.0 BYTE 4, RD_1 := "L".got,
       ADDR_2 := P#DB10.DBX0.0 WORD 1, RD_2 := "L".word, ADDR_3 := P#DB10.DBX1.0 BOOL 1, RD_3 := "L".bit);
    IF #g.NDR THEN #ndr := #ndr + 1; END_IF;
    #p(REQ := #ndr > 0, ID := W#16#100, ADDR_1 := P#M0.0 BYTE 3, SD_1 := "L".send, ADDR_2 := P#M4.0 REAL 1,
       SD_2 := "L".real, ADDR_3 := P#M8.3 BOOL 1, SD_3 := "L".bit, ADDR_4 := P#M10.0 BYTE 2, SD_4 := P#DB1.DBX4.0 BYTE 2);
    IF #p.DONE THEN #done := #done + 1; END_IF;
    #large(REQ := #done > 0, ID := W#16#100, ADDR_1 := P#DB11.DBX0.0 BYTE 600, SD_1 := "L".big);
    IF #large.DONE THEN #over := #over + 1; END_IF;
    #again(REQ := #over > 0, ID := W#16#100, ADDR_1 := P#DB11.DBX0.0 BYTE 600, RD_1 := "L".back);
    IF #again.NDR THEN #returned := #returned + 1; END_IF;
    #missing(REQ := #cycles > 1, ID := W#16#100, ADDR_1 := P#DB99.DBX0.0 BYTE 4, RD_1 := "L".got);
    IF #missing.ERROR THEN #refused := #missing.STATUS; END_IF;
    #short(REQ := #cycles > 1, ID := W#16#100, ADDR_1 := P#DB10.DBX0.0 BYTE 2, RD_1 := "L".got);
    IF #short.ERROR THEN #mismatch := #short.STATUS; END_IF;
    #nowhere(REQ := #cycles > 1, ID := W#16#200, ADDR_1 := P#M0.0 BYTE 3, SD_1 := "L".send);
    IF #nowhere.ERROR THEN #unknown := #nowhere.STATUS; END_IF;
END_FUNCTION_BLOCK
DATA_BLOCK "C_DB" "C" BEGIN END_DATA_BLOCK
ORGANIZATION_BLOCK "Main"
BEGIN
    "C_DB"();
END_ORGANIZATION_BLOCK
"""


class CompactConnections(unittest.TestCase):
    def test_they_open_send_receive_and_close(self):
        for make in backends():
            for after in (0.0, 3.0):
                with self.subTest(make.__name__, after=after), written({"Main.scl": COMPACT}) as folder:
                    echo = Echo(after)
                    cpu = make(program.load(folder)).start()
                    try:
                        cpu.write('"D".port', echo.port)
                        cpu.advance(after + 8 if after else 0.5)
                        self.assertEqual("RUN", cpu.state, cpu.reason)
                        self.assertTrue(cpu.realtime)
                        self.assertEqual((5, 1), (cpu.read('"Client_DB".got'), cpu.read('"Client_DB".sent')))
                        self.assertEqual(list(b"HELLO"), [cpu.read(f'"Client_DB".rx[{n}]') for n in range(5)])
                        self.assertTrue(cpu.read('"Client_DB".closed'))
                        if after:
                            self.assertTrue(cpu.read('"Client_DB".opening'))
                    finally:
                        cpu.close()
                        echo.close()


@unittest.skipUnless(Server, "python-snap7 is not installed")
class PutAndGet(unittest.TestCase):
    def setUp(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        self.server = Server(log=False)
        self.db10, self.db11, self.marks = bytearray(range(16)), bytearray(600), bytearray(16)
        self.server.register_area(SrvArea.DB, 10, self.db10)
        self.server.register_area(SrvArea.DB, 11, self.db11)
        self.server.register_area(SrvArea.MK, 0, self.marks)
        self.server.start_to("127.0.0.1", self.port)
        self.addCleanup(self.server.stop)

    def test_against_an_s7_server(self):
        for make in backends():
            self.db11[:], self.marks[:] = bytes(600), bytes(16)
            with self.subTest(make.__name__), written({"Main.scl": REMOTE, "softplc.json":
                    '{"s7_connections": {"16#100": "127.0.0.1:%d"}}' % self.port}) as folder:
                loaded = program.load(folder)
                loaded.numbers["L"] = 1  # P#DB1 in the program is "L"
                cpu = make(loaded).start()
                try:
                    read = lambda name: cpu.read(f'"C_DB".{name}')  # noqa: E731
                    cpu.advance(1.5)
                    for _ in range(30):  # a busy machine takes longer
                        if read("returned") or cpu.state != "RUN":
                            break
                        cpu.advance(0.5)
                    self.assertEqual("RUN", cpu.state, cpu.reason)
                    self.assertTrue(cpu.realtime)
                    self.assertEqual((1, 1, 1, 1), (read("ndr"), read("done"), read("over"), read("returned")))
                    self.assertEqual((8, 4, 1), (read("refused"), read("mismatch"), read("unknown")))
                    self.assertEqual([4, 5, 6, 7], [cpu.read(f'"L".got[{n}]') for n in range(4)])
                    self.assertEqual((1, True), (cpu.read('"L".word'), cpu.read('"L".bit')))
                    # send, REAL 2.5, a bit at M8.3, and two bytes of DB1 from byte 4 (got[1], got[2] of L)
                    self.assertEqual("aa00bb00" "40200000" "0800" "0405", self.marks[:12].hex()[:24])
                    self.assertEqual(bytes(n % 251 for n in range(600)), bytes(self.db11))  # more than one PDU
                    self.assertEqual([599 % 251, 300 % 251], [cpu.read('"L".back[599]'), cpu.read('"L".back[300]')])
                finally:
                    cpu.close()


if __name__ == "__main__":
    unittest.main()
