"""Verifies the SCL instructions from outside: `softplc serve` runs PLC programs, and this script watches and drives
them with Python's own protocol libraries. It writes VERIFICATION.md.

    asyncua    reads each instruction's results by name, writes the commands
    snap7      reads the same results as bytes, at offsets worked out here; it is also the partner of PUT and GET
    pymodbus   the client of MB_SERVER and the server of MB_CLIENT
    socket     the partners of TCON, TSEND, TRCV, TDISCON, TSEND_C and TRCV_C

    python verify.py [--backend python|cpp|both]          (with build.py's environment, plus pymodbus)

The instruction program is made from coverage_report.py's rows: each is an FB that runs for three cycles, after
which its values stand still. The communication program is verify/Comm.scl.
"""
import argparse
import asyncio
import datetime
import json
import queue
import re
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import coverage_report  # noqa: E402

from asyncua import ua  # noqa: E402
from asyncua.sync import Client as OpcUaClient  # noqa: E402
from pymodbus.client import ModbusTcpClient  # noqa: E402
from pymodbus.datastore import ModbusDeviceContext, ModbusSequentialDataBlock, ModbusServerContext  # noqa: E402
from pymodbus.server import ModbusTcpServer  # noqa: E402
from snap7.client import Client as S7Client  # noqa: E402
from snap7.server import Server as S7Server  # noqa: E402
from snap7.type import Area, SrvArea  # noqa: E402

SIEMENS = "http://www.siemens.com/simatic-s7-opcua"
VALUES_DB, RESULTS_DB = 901, 900


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


# ---- the PLC, served in a process of its own ----
class Plc:
    def __init__(self, folder, backend):
        self.opcua_port, self.s7_port = free_port(), free_port()
        self.lines, self.said = queue.Queue(), []
        self.process = subprocess.Popen(
            [sys.executable, "-m", "softplc", "serve", str(folder), "--backend", backend, "--port", str(self.opcua_port),
             "--s7-port", str(self.s7_port), "--control"],
            cwd=HERE, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        threading.Thread(target=lambda: [self.lines.put(line.rstrip()) for line in self.process.stdout], daemon=True).start()
        try:
            self._wait("STATE ", 600)  # the first C++ build takes a while
            if backend == "cpp" and any(line.startswith("BACKEND python") for line in self.said):
                raise RuntimeError("C++ did not run this program: " + next(x for x in self.said if x.startswith("BACKEND")))
            if "STATE RUN" not in self.said:
                raise RuntimeError("the PLC is not in RUN:\n" + "\n".join(self.said))
            self.ua = OpcUaClient(f"opc.tcp://127.0.0.1:{self.opcua_port}/")
            self.ua.connect()
            self.namespace = self.ua.get_namespace_index(SIEMENS)
            self.s7 = S7Client()
            self.s7.connect("127.0.0.1", 0, 1, self.s7_port)
        except BaseException:
            self.close()
            raise

    def _wait(self, start, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            try:
                line = self.lines.get(timeout=1)
            except queue.Empty:
                if self.process.poll() is not None:
                    break
                continue
            self.said.append(line)
            if line.startswith(start):
                return
        raise RuntimeError("softplc did not start:\n" + "\n".join(self.said[-20:]))

    def node(self, name):
        quoted = re.sub(r"\.(\w+)", r'."\1"', name)  # as an S7-1500 names it: "DB"."member"[0]
        return self.ua.get_node(ua.NodeId(quoted, self.namespace))

    def read(self, name):
        return self.node(name).read_value()

    def write(self, name, value):
        node = self.node(name)
        node.write_value(value, node.read_data_type_as_variant_type())

    def until(self, test, seconds=10.0):
        end = time.monotonic() + seconds
        while True:
            if test():
                return True
            if time.monotonic() > end:
                return False
            time.sleep(0.05)

    def state(self):
        while not self.lines.empty():
            self.said.append(self.lines.get())
        return next((line for line in reversed(self.said) if line.startswith("STATE ")), "")

    def close(self):
        for undo in (lambda: self.ua.disconnect(), lambda: self.s7.disconnect()):
            try:
                undo()
            except Exception:  # noqa: BLE001 - not connected
                pass
        if self.process.poll() is None:
            self.process.stdin.close()  # --control: it ends when stdin does
            try:
                self.process.wait(20)
            except subprocess.TimeoutExpired:
                self.process.kill()


# ---- the instructions ----
SIZES = {"Byte": ">B", "USInt": ">B", "SInt": ">b", "Int": ">h", "UInt": ">H", "Word": ">H", "DInt": ">i", "UDInt": ">I",
         "DWord": ">I", "LInt": ">q", "ULInt": ">Q", "LWord": ">Q", "Real": ">f", "LReal": ">d", "Time": ">i"}


def declared(found):
    """{variable: data type} of a row's declarations."""
    return {name: kind for name, kind in re.findall(r"(\w+)(?:\s+AT\s+\w+)?\s*:\s*(\"\w+\"|\w+)", found["vars"])}


def literal(kind, value):
    if kind == "Bool":
        return "TRUE" if value else "FALSE"
    if kind in ("String", "Char", "WString", "WChar"):
        return ("" if kind == "String" else kind.upper() + "#") + "'" + value + "'"
    if kind == "Time":
        return f"T#{value}ms"
    if kind in ("Byte", "Word", "DWord", "LWord"):
        return f"16#{value:X}"
    return repr(value)


def offsets(kinds):
    """[(byte, bit)] of variables of these types in a standard-access block: S7's rules, written out here so that
    what snap7 reads is not decoded by softplc's own layout code."""
    found, byte, bit = [], 0, 0
    for kind in kinds:
        if kind == "Bool":
            found.append((byte, bit))
            byte, bit = (byte + 1, 0) if bit == 7 else (byte, bit + 1)
            continue
        if bit:
            byte, bit = byte + 1, 0
        if kind not in ("Byte", "USInt", "SInt", "Char"):
            byte += byte % 2
        found.append((byte, 0))
        byte += {"String": 256, "WString": 512, "WChar": 2}.get(kind) or struct.calcsize(SIZES[kind])
    return found, byte + (1 if bit else 0)


def from_s7(data, kind, byte, bit):
    if kind == "Bool":
        return bool(data[byte] >> bit & 1)
    if kind == "String":
        return bytes(data[byte + 2:byte + 2 + data[byte + 1]]).decode("latin-1")
    if kind == "WString":  # two lengths of two bytes, then UTF-16
        return bytes(data[byte + 4:byte + 4 + 2 * struct.unpack_from(">H", data, byte + 2)[0]]).decode("utf-16-be")
    if kind == "WChar":
        return bytes(data[byte:byte + 2]).decode("utf-16-be")
    return struct.unpack_from(SIZES[kind], data, byte)[0]


def timed(found):
    """A row whose value needs time to pass, not a number of cycles."""
    return any(f": {kind};" in found["vars"] for kind in ("TON", "TOF", "TP", "TONR"))


def instruction_program(rows):
    """(SCL, [(row number, what, variable, data type, expected)]). Each row runs for three cycles; one with a timer
    goes on for 200 ms, as a CPU's cycle is far shorter than the timers' times. Then the values stand still."""
    checks = [(n, found["what"], name, declared(found)[name], expected)
              for n, found in rows for name, expected in found["expect"].items()]
    text = coverage_report.files(rows).split('ORGANIZATION_BLOCK "Main"')[0]
    standard = "{ S7_Optimized_Access := 'FALSE' }\n"
    standard += "NON_RETAIN\n"  # else TIA makes a standard-access block retentive, and a restart would not run the steps again
    text += (f'DATA_BLOCK "Values"\n{standard}VAR\n' + "".join(f"    v{i} : {c[3]};\n" for i, c in enumerate(checks))
             + 'END_VAR\nBEGIN\nEND_DATA_BLOCK\n'
             f'DATA_BLOCK "Results"\n{standard}VAR\n    cycle : Int;\n    ok : Array[0..{len(checks) - 1}] of Bool;\n'
             'END_VAR\nBEGIN\nEND_DATA_BLOCK\n')
    calls = lambda wanted: "".join(f'        "T{n}_DB"();\n' for n, found in rows if timed(found) == wanted)  # noqa: E731
    copies = "".join(f'        "Values".v{i} := "T{n}_DB".{name};\n'
                     f'        "Results".ok[{i}] := "T{n}_DB".{name} = {literal(kind, expected)};\n'
                     for i, (n, _, name, kind, expected) in enumerate(checks))
    text += ('FUNCTION_BLOCK "Runner"\nVAR\n    hold : TON;\nEND_VAR\nBEGIN\n'
             '    #hold(IN := TRUE, PT := T#200ms);\n'
             '    IF "Results".cycle < 3 THEN\n' + calls(False) + calls(True) +
             '        "Results".cycle := "Results".cycle + 1;\n'
             '    ELSIF NOT #hold.Q THEN\n        ;\n' + calls(True) +
             '    ELSE\n' + copies + '        "Results".cycle := 4;\n    END_IF;\nEND_FUNCTION_BLOCK\n'
             'DATA_BLOCK "Runner_DB" "Runner" BEGIN END_DATA_BLOCK\n'
             'ORGANIZATION_BLOCK "Main"\n{ S7_Optimized_Access := \'TRUE\' }\nBEGIN\n    "Runner_DB"();\n'
             'END_ORGANIZATION_BLOCK\n')
    return text, checks


# ---- the same program on PLCSIM Advanced ----
def plc_rows():
    """The rows a TIA project can hold: not those that reach a data block by its number, which TIA gives."""
    return [(n, found) for n, found in enumerate(coverage_report.ROWS)
            if found["body"] is not None and found["expect"] and "16#84" not in found["body"] and "%DB" not in found["body"]
            and "not in the PLC program" not in found["note"]]  # it would set the PLC's clock, or write its load memory


EXAMPLE = HERE.parent / "examples" / "instructions"


def export(folder=EXAMPLE / "src", together=HERE / "verify" / "plcsim.scl"):
    """The instruction program as TIA sources, a block in a file: for a push and a download into a PLC of its own.
    folder: a project's src/, beside which the test script goes. together: every block in one file, or None."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    text, checks = instruction_program(plc_rows())
    # an instance data block is one line, and is tried first: else it would reach to the end of the block after it
    blocks = re.findall(r'^(DATA_BLOCK "(\w+)" "\w+" BEGIN END_DATA_BLOCK)$|'
                        r'^((TYPE|DATA_BLOCK|FUNCTION_BLOCK|FUNCTION|ORGANIZATION_BLOCK) "(\w+)".*?^END_\4)$', text, re.S | re.M)
    sources = []
    for one_line, instance, whole, _, name in blocks:
        body, name = (whole or one_line).replace(" BEGIN END_DATA_BLOCK", "\nBEGIN\nEND_DATA_BLOCK"), name or instance
        suffix = ".udt" if body.startswith("TYPE") else ".db" if body.startswith("DATA_BLOCK") else ".scl"
        (folder / (name + suffix)).write_text(body + "\n", encoding="utf-8", newline="\r\n")
        sources.append(body + "\n")
    if folder.name == "src":  # a project: its test says the same as --against says of a PLC
        script = folder.parent / "tests" / "instructions" / "values.txt"  # by PLC, as plc-project.json names it
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text("# Made by softplc/verify.py --export: don't edit. Every instruction gave the expected value.\n"
                          'wait 1\nexpect "Results".cycle == 4\n'
                          + "".join(f'expect "Results".ok[{i}] == TRUE   # {c[1]}: {c[2]}\n' for i, c in enumerate(checks)),
                          encoding="utf-8", newline="\n")
    # and all in one, each block after what it needs: one external source for TIA Portal to generate from
    if together:
        together = Path(together)
        together.parent.mkdir(parents=True, exist_ok=True)
        together.write_text("\n".join(sources), encoding="utf-8-sig", newline="\r\n")
    print(f"wrote {len(blocks)} blocks, {len(checks)} values to check, into {folder}" + (f", and all of them into {together}" if together else ""))


def against(url, record=False):
    """Reads what a PLC that runs the exported program holds, over OPC UA. Nothing is written to it.
    record: if its steps ran once, note the rows whose values are all right in plcsim.json, from where COVERAGE.md takes its PLCSIM column."""
    rows = plc_rows()
    _, checks = instruction_program(rows)
    client = OpcUaClient(url)
    client.connect()
    try:
        namespace = client.get_namespace_index(SIEMENS)

        def read(name):
            quoted = re.sub(r"\.(\w+)", r'."\1"', name)
            return client.get_node(ua.NodeId(quoted, namespace)).read_value()
        try:
            cycle = read('"Results".cycle')
        except Exception as error:  # noqa: BLE001 - what the server says is the answer
            print(f"this PLC has no \"Results\" block to read ({str(error).splitlines()[0]}): is the exported program on it?")
            return 2
        if cycle != 4:
            print(f"the program has not finished: \"Results\".cycle is {cycle}, 4 when done. Is the CPU in RUN?")
            return 2
        failed, wrong = 0, set()
        for i, (n, what, name, kind, expected) in enumerate(checks):
            try:
                value, own = read(f'"T{n}_DB".{name}'), read(f'"Results".ok[{i}]')
                if kind in ("Char", "WChar") and isinstance(value, int):
                    value = chr(value)  # a CPU's server gives a character as its number
                same_here = same(value, expected) or isinstance(expected, float) and abs(value - expected) < 1e-6
            except Exception as error:  # noqa: BLE001
                value, own, same_here = str(error).splitlines()[0], False, False
            if not (same_here and own):
                failed += 1
                wrong.add(n)
                print(f"FAIL {what}: {name} is {value!r}, expected {expected!r} (in the PLC: {own})")
        print(f"{url}: {len(checks) - failed} of {len(checks)} values as expected, {failed} not")
        falls = read('"T1_DB".down')  # one falling edge in the three cycles
        if not falls:
            print('The program skipped its steps: "Results".cycle was not 0 when the CPU started. Is "Results" NON_RETAIN on the PLC?')
        elif falls > 1:
            print('The program went through its steps more than once: something wrote "Results".cycle, a watch table for example. Edges '
                  "and timers give other values then. Start it with fresh data blocks to compare.")
        if record and falls != 1:  # a value may also be left from the program before the last download
            print("Not recorded, and what was recorded before stays: switch the CPU to STOP and RUN, then compare again.")
        elif record:
            noted([one for one in rows if one[0] not in wrong])
        return 1 if failed else 0
    finally:
        client.disconnect()


def noted(rows, group=None, cpu="a CPU 1511-1 PN in PLCSIM Advanced", tia="V21"):
    """group: what partner.py measured. Each of the two scripts leaves what the other one noted."""
    groups = {found["what"]: found["group"] for found in coverage_report.ROWS}
    kept = {what: held for what, held in coverage_report.measured().get("rows", {}).items()
            if (groups.get(what) == "Communication") != (group == "Communication")}
    coverage_report.MEASURED.write_text(json.dumps({
        "date": f"{datetime.date.today():%Y-%m-%d}", "cpu": cpu, "tia": tia,
        "rows": {**kept, **{found["what"]: coverage_report.fingerprint(found) for _, found in rows}}}, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {coverage_report.MEASURED}: python coverage_report.py takes it into COVERAGE.md")


def same(read, expected):
    return read == expected and isinstance(read, str) == isinstance(expected, str)


def verify_instructions(backend):
    """[(instruction, variable, expected, over OPC UA, over S7, the PLC's own comparison)]."""
    rows = [(n, found) for n, found in enumerate(coverage_report.ROWS)
            if found["body"] is not None and found["expect"]]
    text, checks = instruction_program(rows)
    with tempfile.TemporaryDirectory() as folder:
        Path(folder, "Main.scl").write_text(text, encoding="utf-8")
        numbers = {"Std": 1, "Values": VALUES_DB, "Results": RESULTS_DB, **{f"T{n}_DB": 100 + n for n, _ in rows}}
        Path(folder, "softplc.json").write_text(json.dumps({"numbers": numbers}), encoding="utf-8")
        plc = Plc(folder, backend)
        try:
            if not plc.until(lambda: plc.read('"Results".cycle') == 4, 30):
                raise RuntimeError(f"the program did not finish its three cycles: {plc.state()}")
            where, size = offsets([c[3] for c in checks])
            values = b"".join(bytes(plc.s7.read_area(Area.DB, VALUES_DB, at, min(200, size - at)))
                              for at in range(0, size, 200))
            bits = plc.s7.read_area(Area.DB, RESULTS_DB, 2, (len(checks) + 7) // 8)
            out = []
            for i, (n, what, name, kind, expected) in enumerate(checks):
                out.append((what, name, expected, same(plc.read(f'"T{n}_DB".{name}'), expected),
                            same(from_s7(values, kind, *where[i]), expected), bool(bits[i // 8] >> i % 8 & 1)))
            return out
        finally:
            plc.close()


# ---- the partners ----
class Echo:
    """A TCP server that answers in capitals."""

    def __init__(self):
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(1)
        self.port, self.received = self.listener.getsockname()[1], bytearray()
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        try:
            connection, _ = self.listener.accept()
            with connection:
                while data := connection.recv(100):
                    self.received += data
                    connection.sendall(data.upper())
        except OSError:
            pass

    def close(self):
        self.listener.close()


class ModbusPartner:
    """pymodbus's server, in an event loop of its own thread."""

    def __init__(self, address="127.0.0.1", port=None):
        self.address, self.port = address, port or free_port()
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self._do(self._start())

    async def _start(self):
        def block(values):  # the data store counts from 1
            return ModbusSequentialDataBlock(1, values + [0] * (100 - len(values)))
        device = ModbusDeviceContext(di=block([True, False, True, True]), co=block([]), ir=block([1234, 5678]), hr=block([]))
        self.server = ModbusTcpServer(ModbusServerContext(devices=device, single=True), address=(self.address, self.port))
        await self.server.serve_forever(background=True)

    def _do(self, job):
        return asyncio.run_coroutine_threadsafe(job, self.loop).result(10)

    def close(self):
        self._do(self.server.shutdown())
        self.loop.call_soon_threadsafe(self.loop.stop)


def verify_communication(backend):
    """[(instruction, what was done, passed)]."""
    echo, echo2, partner = Echo(), Echo(), ModbusPartner()
    s7_partner, db10, s7_port = S7Server(log=False), bytearray(16), free_port()
    s7_partner.register_area(SrvArea.DB, 10, db10)
    s7_partner.start_to("127.0.0.1", s7_port)
    listen_port, modbus_port = free_port(), free_port()
    found = []

    def check(instruction, what, passed):
        found.append((instruction, what, bool(passed)))

    def attempt(instruction, what, test):
        try:
            check(instruction, what, test())
        except Exception as error:  # noqa: BLE001 - a partner that can't is a failed check
            check(instruction, f"{what} ({str(error).splitlines()[0][:80]})", False)

    try:
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "Comm.scl").write_text((HERE / "verify" / "Comm.scl").read_text(encoding="utf-8"), encoding="utf-8")
            Path(folder, "softplc.json").write_text(json.dumps({
                "numbers": {"Cfg": 1, "IO": 2, "Holding": 3, "Master": 4, "Remote": 5},
                "s7_connections": {"16#100": f"127.0.0.1:{s7_port}"}}), encoding="utf-8")
            plc = Plc(folder, backend)
            try:
                # monitoring and commands, across the two protocols
                plc.write('"IO".fromOpcUa', 40)
                plc.s7.write_area(Area.DB, 2, 2, bytearray(struct.pack(">h", 2)))
                attempt("monitor", "written over OPC UA and over S7, the sum read over OPC UA",
                        lambda: plc.until(lambda: plc.read('"IO".sum') == 42))
                attempt("monitor", "the same sum read over S7",
                        lambda: struct.unpack(">i", plc.s7.read_area(Area.DB, 2, 4, 4))[0] == 42)
                before = plc.read('"IO".cycles')
                attempt("monitor", "the cycle counter runs", lambda: plc.until(lambda: plc.read('"IO".cycles') > before + 5))
                # I and M are the CPU's own bytes: the partner of MB_SERVER reads what S7 wrote
                plc.s7.write_area(Area.PE, 0, 0, bytearray([0b101, 0, 0x12, 0x34]))

                for name, port in (("echoPort", echo.port), ("echoPort2", echo2.port), ("listenPort", listen_port),
                                   ("modbusPort", modbus_port), ("partnerPort", partner.port)):
                    plc.write(f'"Cfg".{name}', port)
                plc.write('"Cfg".go', True)

                db = '"OpenComm_DB"'
                attempt("TCON, TSEND, TRCV", "active: connects, sends hello, receives HELLO", lambda: plc.until(
                    lambda: plc.read(f"{db}.echoed")) and bytes(echo.received) == b"hello"
                    and bytes(plc.read(f"{db}.rx[{n}]") for n in range(5)) == b"HELLO")
                attempt("TDISCON", "closes the connection", lambda: plc.until(lambda: plc.read(f"{db}.closed")))

                def passive():
                    with socket.socket() as client:
                        client.settimeout(5)
                        end = time.monotonic() + 5
                        while client.connect_ex(("127.0.0.1", listen_port)) != 0:
                            if time.monotonic() > end:
                                return False
                            client.close()
                            client = socket.socket()
                            client.settimeout(5)
                            time.sleep(0.1)
                        client.sendall(bytes([1, 2, 3, 4]))
                        answer = client.recv(4)
                        client.close()
                        return answer == bytes([2, 3, 4, 5])
                attempt("TCON, TSEND, TRCV", "passive: a socket client sends 4 bytes and gets each plus one", passive)

                db = '"CompactComm_DB"'
                attempt("TSEND_C, TRCV_C", "open, send world, receive WORLD", lambda: plc.until(
                    lambda: plc.read(f"{db}.received") == 5) and bytes(echo2.received) == b"world"
                    and bytes(plc.read(f"{db}.rx[{n}]") for n in range(5)) == b"WORLD" and plc.read(f"{db}.sent") == 1)
                attempt("TSEND_C, TRCV_C", "CONT = FALSE closes", lambda: plc.until(lambda: plc.read(f"{db}.closed")))

                attempt("PUT", "snap7's server has the bytes in DB10", lambda: plc.until(
                    lambda: plc.read('"Remote".done')) and bytes(db10[:4]) == b"\xde\xad\xbe\xef")
                attempt("GET", "reads them back", lambda: plc.until(lambda: plc.read('"Remote".ndr'))
                        and [plc.read(f'"Remote".got[{n}]') for n in range(4)] == [0xDE, 0xAD, 0xBE, 0xEF]
                        and bytes(plc.s7.read_area(Area.DB, 5, 4, 4)) == b"\xde\xad\xbe\xef")

                verify_modbus_server(plc, modbus_port, attempt)
                verify_modbus_client(plc, partner, attempt)
                check("all", "the PLC is still in RUN", plc.state() == "STATE RUN")
            finally:
                plc.close()
    finally:
        for partner_ in (echo, echo2, partner):
            partner_.close()
        s7_partner.stop()
    return found


def verify_modbus_server(plc, port, attempt):
    client = ModbusTcpClient("127.0.0.1", port=port, timeout=3)
    name, db = "MB_SERVER", '"ModbusSlave_DB"'
    try:
        attempt(name, "pymodbus connects", lambda: plc.until(client.connect))

        def registers():
            client.write_registers(1, [100, 200, 300]).isError()
            client.write_register(9, 0xBEEF)
            return (client.read_holding_registers(0, count=10).registers == [0, 100, 200, 300, 0, 0, 0, 0, 0, 0xBEEF]
                    and plc.read('"Holding".reg[2]') == 200
                    and bytes(plc.s7.read_area(Area.DB, 3, 18, 2)) == b"\xbe\xef")
        attempt(name, "functions 16, 6, 3: holding registers are MB_HOLD_REG", registers)

        def plc_value():
            plc.write('"Holding".reg[0]', 777)
            return plc.until(lambda: client.read_holding_registers(0, count=1).registers == [777])
        attempt(name, "a value written over OPC UA is read over Modbus", plc_value)

        def coils():
            client.write_coils(0, [True, False, True, True])
            client.write_coil(9, True)
            read = client.read_coils(0, count=10).bits[:10]
            outputs = bytes(plc.s7.read_area(Area.PA, 0, 0, 2))
            return read == [True, False, True, True, False, False, False, False, False, True] and outputs == b"\x0d\x02"
        attempt(name, "functions 15, 5, 1: coils are %Q", coils)
        attempt(name, "function 2: discrete inputs are %I",
                lambda: client.read_discrete_inputs(0, count=3).bits[:3] == [True, False, True])
        attempt(name, "function 4: input registers are %IW", lambda: client.read_input_registers(1, count=1).registers == [0x1234])
        attempt(name, "a register beyond MB_HOLD_REG: exception 2, STATUS 16#8383", lambda: (
            client.read_holding_registers(50, count=1).exception_code == 2
            and plc.until(lambda: plc.read(f"{db}.lastError") == 0x8383)))
        attempt(name, "NDR and DR counted by the program",
                lambda: plc.until(lambda: plc.read(f"{db}.writes") == 4 and plc.read(f"{db}.reads") >= 5))
    finally:
        client.close()


def verify_modbus_client(plc, partner, attempt):
    name = "MB_CLIENT"
    attempt(name, "all jobs finished", lambda: plc.until(lambda: plc.read('"Master".step') == 7, 20))
    client = ModbusTcpClient("127.0.0.1", port=partner.port, timeout=3)
    try:
        client.connect()
        attempt(name, "function 16: pymodbus's server has the registers",
                lambda: client.read_holding_registers(0, count=4).registers == [11, 22, 33, 44])
        attempt(name, "function 3: and they come back",
                lambda: [plc.read(f'"Master".back[{n}]') for n in range(4)] == [11, 22, 33, 44])
        wanted = [n in (0, 3, 9) for n in range(10)]
        attempt(name, "function 15: the server has the coils", lambda: client.read_coils(0, count=10).bits[:10] == wanted)
        attempt(name, "function 1: and they come back",
                lambda: [plc.read(f'"Master".coilsBack[{n}]') for n in range(10)] == wanted)
        attempt(name, "function 2: discrete inputs",
                lambda: [plc.read(f'"Master".inputs[{n}]') for n in range(4)] == [True, False, True, True])
        attempt(name, "function 4: input registers",
                lambda: [plc.read(f'"Master".analog[{n}]') for n in range(2)] == [1234, 5678])
        attempt(name, "an unknown address: STATUS 16#8383", lambda: plc.read('"Master".refused') == 0x8383)
    finally:
        client.close()


def report(results):
    mark = lambda ok: "pass" if ok else "**FAIL**"  # noqa: E731
    lines = ["# softplc: verified from outside", "",
             f"Made by `python verify.py` on {datetime.date.today():%Y-%m-%d}; don't edit by hand.", "",
             "`softplc serve` ran the programs; asyncua, snap7, pymodbus and sockets watched and drove them. This page is about",
             "softplc alone. Which instructions gave the same value on PLCSIM is in [COVERAGE.md](COVERAGE.md); the communication",
             "checks are compared with one by partner.py.", "",
             "## Summary", "", "| Backend | Instruction values | Communication checks |", "|---|---|---|"]
    for backend, (values, comm) in results.items():
        lines.append(f"| {backend} | {sum(all(v[3:]) for v in values)} of {len(values)} | {sum(c[2] for c in comm)} of {len(comm)} |")
    for backend, (values, comm) in results.items():
        lines += ["", f"## {backend}: communication", "", "| Instruction | Check | Result |", "|---|---|---|"]
        lines += [f"| {i} | {what} | {mark(ok)} |" for i, what, ok in comm]
        lines += ["", f"## {backend}: instructions", "",
                  "| Instruction | Variable | Expected | OPC UA | S7 | In the PLC |", "|---|---|---|---|---|---|"]
        for what, name, expected, ua, s7, own in values:
            what = what.replace("|", "\\|")
            lines.append(f"| `{what}` | {name} | `{expected!r}` | {mark(ua)} | {mark(s7)} | {mark(own)} |")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--backend", choices=("python", "cpp", "both"), default="both")
    parser.add_argument("--export", metavar="FOLDER", nargs="?", const=EXAMPLE / "src",
                        help="write the instruction program as TIA sources and stop: into examples/instructions/src")
    parser.add_argument("--against", metavar="URL",
                        help="read a PLC that runs the exported program: opc.tcp://192.168.10.20:4840")
    parser.add_argument("--record", action="store_true", help="with --against, when every value is right: note it for COVERAGE.md")
    arguments = parser.parse_args()
    if arguments.export:
        return export(arguments.export)
    if arguments.against:
        return against(arguments.against, arguments.record)
    chosen = arguments.backend
    results, failed = {}, 0
    for backend in ("python", "cpp") if chosen == "both" else (chosen,):
        print(f"{backend}: instructions ...", flush=True)
        values = verify_instructions(backend)
        print(f"{backend}: communication ...", flush=True)
        comm = verify_communication(backend)
        results[backend] = values, comm
        bad = [f"  {v[0]} {v[1]}: OPC UA {v[3]}, S7 {v[4]}, in the PLC {v[5]}" for v in values if not all(v[3:])]
        bad += [f"  {i}: {what}" for i, what, ok in comm if not ok]
        failed += len(bad)
        print(f"{backend}: {len(values)} values, {len(comm)} communication checks, {len(bad)} failed")
        for line in bad:
            print(line)
    if chosen == "both":
        (HERE / "VERIFICATION.md").write_text(report(results), encoding="utf-8", newline="\n")
        print(f"wrote {HERE / 'VERIFICATION.md'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
