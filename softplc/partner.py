"""This PC as the partner of examples/communication: each communication instruction exchanges real data with Python's
own protocol libraries (sockets, snap7, pymodbus), on a PLC or in softplc.

    python partner.py                                            softplc, both backends, over 127.0.0.1
    python partner.py --against opc.tcp://192.168.10.20:4840     a PLC or PLCSIM that runs the example
    python partner.py --against ... --record                     and note what passed for COVERAGE.md

Over OPC UA it only reads. The program repeats each exchange by itself and counts the good ones, so nothing has to be
written into the PLC: what reaches it are the test data of PassiveTcp and ModbusServer, and the answers to its requests.
The partners listen on the one address of this PC that leads to the PLC, for the time of the run.
"""
import argparse
import contextlib
import json
import re
import shutil
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

import verify  # first: it puts this folder on the path
import coverage_report
from asyncua import ua
from asyncua.sync import Client as OpcUaClient
from pymodbus.client import ModbusTcpClient
from snap7.server import Server as S7Server
from snap7.type import SrvArea

EXAMPLE = verify.HERE.parent / "examples" / "communication"
ECHO, COMPACT, DATAGRAMS, STREAM, MODBUS, S7 = 2010, 2011, 2012, 2013, 2503, 102  # here
PASSIVE, MODBUS_SERVER = 2020, 2502  # in the PLC
SECONDS = 20  # for one exchange to come right


def received(connection, size):
    data = b""
    while len(data) < size:
        part = connection.recv(size - len(data))
        if not part:
            return b""
        data += part
    return data


class Listener:
    """A TCP server for one client at a time. serve(connection) returns when the client has closed."""

    def __init__(self, address, port):
        self.socket, self.connection = socket.create_server((address, port)), None
        self.opened, self.closed, self.how, self.messages, self.stopped = 0, 0, "", [], False
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while not self.stopped:
            try:
                connection, _ = self.socket.accept()
            except OSError:
                return
            self.opened += 1
            self.connection = connection
            with connection:
                connection.settimeout(10)
                try:
                    self.serve(connection)
                except ConnectionResetError:  # an S7-1500's way to close
                    self.how = "with a reset"
                except OSError:
                    continue
                else:
                    self.how = "normally"
                self.closed += 1

    def close(self):
        self.stopped = True
        self.socket.close()
        if self.connection:
            with contextlib.suppress(OSError):  # else its thread would go on answering
                self.connection.shutdown(socket.SHUT_RDWR)


class Turning(Listener):
    """Sends each four bytes back in reverse order."""

    def serve(self, connection):
        while data := received(connection, 4):
            self.messages.append(data)
            connection.sendall(data[::-1])


class Collecting(Listener):
    def serve(self, connection):
        while data := received(connection, 4):
            self.messages.append(data)


class Sending(Listener):
    """Sends RCV and a running number until the client closes."""

    def serve(self, connection):
        connection.settimeout(0.3)
        while True:
            data = b"RCV" + bytes([len(self.messages) % 200])
            connection.sendall(data)
            self.messages.append(data)
            with contextlib.suppress(TimeoutError):
                if not connection.recv(1):
                    return


class Refusing(Listener):
    """A Modbus server that answers each request with the same exception."""
    code = 1

    def serve(self, connection):
        while head := received(connection, 7):
            size = int.from_bytes(head[4:6], "big") - 1
            request = received(connection, size)
            connection.sendall(head[:4] + b"\0\3" + head[6:] + bytes([request[0] | 0x80, self.code]))
            self.messages.append(self.code)


class Datagrams:
    def __init__(self, address, port):
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.bind((address, port))
        self.messages, self.senders = [], set()
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            try:
                data, sender = self.socket.recvfrom(100)
                self.messages.append(data)
                self.senders.add(sender)
                self.socket.sendto(data[::-1], sender)
            except ConnectionResetError:  # Windows: an answer nobody took
                continue
            except OSError:
                return

    def close(self):
        self.socket.close()


class Values:
    """Reads a PLC by name over OPC UA. It has no way to write."""

    def __init__(self, url):
        self.client = OpcUaClient(url)
        self.client.connect()
        self.namespace = self.client.get_namespace_index(verify.SIEMENS)

    def __call__(self, name):
        quoted = re.sub(r"\.(\w+)", r'."\1"', name)
        return self.client.get_node(ua.NodeId(quoted, self.namespace)).read_value()

    def close(self):
        self.client.disconnect()


def until(test, seconds=SECONDS):
    end = time.monotonic() + seconds
    while not test():
        if time.monotonic() > end:
            return False
        time.sleep(0.1)
    return True


def exchange(read, plc, here, s7_port=S7):
    """[(rows of COVERAGE.md, what was done, passed or None when it can't be tried, what was seen)]."""
    found, partners, guard = [], [], threading.Lock()

    def check(rows, what, test, seen=lambda: ""):
        try:
            passed = test()
        except Exception as error:  # noqa: BLE001 - a partner that can't is a failed check
            passed, seen = False, lambda error=error: f"{type(error).__name__}: {str(error).splitlines()[0][:100]}"
        with guard:
            found.append((rows, what, passed, seen()))

    def block(name):
        """(its counter's growth since now, its last error)"""
        before = read(f'"{name}_DB".good')
        return (lambda: read(f'"{name}_DB".good') - before), lambda: f"last error 16#{read(f'''"{name}_DB".status'''):04X}"

    try:
        check(("TSEND_C",), "a partner that leaves: no error, and it connects again by itself", lambda: returns(read, here),
              lambda: f"last STATUS 16#{read('"CompactSend_DB".snd.STATUS'):04X}")
        # before anyone listens here
        tries = {name: read(f'"{name}_DB".bad') for name in ("ActiveTcp", "CompactSend", "CompactReceive", "ModbusClient")}
        for name, row in (("ActiveTcp", "TCON, TDISCON"), ("CompactSend", "TSEND_C"), ("CompactReceive", "TRCV_C"), ("ModbusClient", "MB_CLIENT")):
            check((row,), "nobody listens at the partner: ERROR, STATUS 16#80C5", lambda name=name: until(
                lambda: read(f'"{name}_DB".bad') > tries[name] and read(f'"{name}_DB".status') == 0x80C5),
                lambda name=name: "16#%04X" % read(f'"{name}_DB".status'))
        modbus_exceptions(read, here, check)
        echo, compact, stream = Turning(here, ECHO), Collecting(here, COMPACT), Sending(here, STREAM)
        partners += [echo, compact, stream]
        datagrams = Datagrams(here, DATAGRAMS)
        partners.append(datagrams)
        modbus = verify.ModbusPartner(here, MODBUS)
        partners.append(modbus)
        db10, s7 = bytearray(16), S7Server(log=False)
        s7.register_area(SrvArea.DB, 10, db10)
        s7.start_to(here, s7_port)
        try:
            good, error = block("ActiveTcp")
            closed = read('"ActiveTcp_DB".closed')
            check(("TSEND, TRCV", "TCON, TDISCON"), "active: connects, sends, gets its bytes back turned, three times",
                  lambda: until(lambda: good() >= 3) and all(m[:3] == b"PLC" for m in echo.messages) and len(set(echo.messages)) >= 3, error)
            check(("TCON, TDISCON",), "TDISCON closes, and the partner sees it",
                  lambda: until(lambda: echo.closed >= 2 and read('"ActiveTcp_DB".closed') - closed >= 2), lambda: f"closed {echo.how}")
            failed = read('"PassiveTcp_DB".bad')
            check(("TSEND, TRCV", "TCON, TDISCON"), "passive: two clients send twice and leave, which TRCV says with 16#80C5",
                  lambda: all([client(plc, b"abcd", b"efgh"), client(plc, b"ijkl", b"mnop")])
                  and until(lambda: read('"PassiveTcp_DB".leaving') == 0x80C5, 3) and read('"PassiveTcp_DB".bad') == failed,
                  lambda: f"16#{read('''\"PassiveTcp_DB\".leaving'''):04X} when the client left; last error 16#{read('''\"PassiveTcp_DB\".status'''):04X}")

            good, error = block("CompactSend")
            check(("TSEND_C",), "opens by itself and sends, and CONT = FALSE closes",
                  lambda: until(lambda: good() >= 6 and compact.closed >= 1) and all(m[:3] == b"PLC" for m in compact.messages),
                  lambda: f"closed {compact.how}")
            good, error = block("CompactReceive")
            check(("TRCV_C",), "opens by itself and receives, and CONT = FALSE closes",
                  lambda: until(lambda: good() >= 6 and stream.closed >= 1), lambda: f"closed {stream.how}")
            good, error = block("Datagrams")
            check(("TUSEND", "TURCV"), "a datagram and its answer, three times",
                  lambda: until(lambda: good() >= 3) and all(m[:3] == b"PLC" for m in datagrams.messages)
                  and datagrams.senders == {(plc, 2022)}, error)
            check(("TURCV",), "ADDR names the sender", lambda: read('"Datagrams_DB".fromPort') == DATAGRAMS
                  and [read(f'"Datagrams_DB".fromAddress[{n}]') for n in range(4)] == [int(x) for x in here.split(".")])

            good, error = block("S7Link")
            bad = read('"S7Link_DB".bad')
            until(lambda: good() >= 2 or read('"S7Link_DB".bad') - bad >= 3)
            if not good() and read('"S7Link_DB".status') == 1:
                check(("PUT", "GET"), "not tried: the PLC has no S7 connection to this PC with the ID 16#100", lambda: None, error)
            else:
                check(("PUT", "GET"), "snap7's server has the bytes in DB10, and they come back",
                      lambda: until(lambda: good() >= 2) and bytes(db10[:3]) == b"\xde\xad\xbe", error)
            modbus_server(read, plc, check)
            modbus_client(read, here, check)
        finally:
            s7.stop()
    finally:
        for partner in partners:
            partner.close()
    return found


def returns(read, here):
    """Leaves CompactSend's connection while it is in use, and comes back after 3 s. Ends when the PLC has closed."""
    def accept():
        with socket.create_server((here, COMPACT)) as listener:
            listener.settimeout(SECONDS)
            connection, _ = listener.accept()
            connection.settimeout(5)
            return connection
    for _ in range(5):
        with accept() as connection:
            data = received(connection, 4)
            if data and data[3] % 5:
                time.sleep(0.08)  # into the pause of 200 ms: TSEND_C has to be done with this one
                break
            with contextlib.suppress(OSError):  # the last one before the PLC closes by itself
                received(connection, 4)
    else:
        return False
    bad = read('"CompactSend_DB".bad')
    time.sleep(3)
    if read('"CompactSend_DB".bad') != bad:
        return False
    with accept() as connection, contextlib.suppress(ConnectionResetError):
        back = received(connection, 4)
        while received(connection, 4):
            pass
    return back[:3] == b"PLC"


def client(plc, *messages):
    """Connects to PassiveTcp, which may still be closing the connection before, and sends."""
    end = time.monotonic() + SECONDS
    while True:
        try:
            with socket.create_connection((plc, PASSIVE), timeout=3) as connection:
                for message in messages:
                    connection.sendall(message)
                    if received(connection, 4) != message[::-1]:
                        return False
                time.sleep(0.3)  # the answer is here before the PLC's TSEND is done: leaving now, TSEND would say so, not TRCV
                return True
        except OSError:
            if time.monotonic() > end:
                raise
            time.sleep(0.2)


def modbus_server(read, plc, check):
    row, db = ("MB_SERVER",), '"ModbusServer_DB"'
    error = lambda: f"last error 16#{read(f'{db}.status'):04X}, refused 16#{read(f'{db}.refused'):04X}"  # noqa: E731
    with contextlib.closing(ModbusTcpClient(plc, port=MODBUS_SERVER, timeout=3)) as modbus:
        check(row, "pymodbus connects", lambda: until(modbus.connect), error)
        mark = int(time.time()) % 60000
        writes, reads = read(f"{db}.writes"), read(f"{db}.reads")

        def registers():
            modbus.write_registers(1, [mark, 200, 300])
            modbus.write_register(9, 0xBEEF)
            back = modbus.read_holding_registers(0, count=10).registers
            return back[1:4] == [mark, 200, 300] and back[9] == 0xBEEF and until(lambda: read('"Holding".reg[1]') == mark, 3)
        check(row, "functions 16, 6, 3: holding registers are MB_HOLD_REG", registers, error)
        check(row, "functions 2 and 4: %I and %IW can be read", lambda: len(modbus.read_discrete_inputs(0, count=8).bits) == 8
              and len(modbus.read_input_registers(0, count=1).registers) == 1, error)
        check(row, "a register beyond MB_HOLD_REG: exception 2, STATUS 16#8383", lambda: modbus.read_holding_registers(
            50, count=1).exception_code == 2 and until(lambda: read(f"{db}.refused") == 0x8383, 3), error)
        check(row, "NDR for each write, DR for each read", lambda: until(
            lambda: read(f"{db}.writes") - writes == 2 and read(f"{db}.reads") - reads == 3, 3),
            lambda: f"{read(f'{db}.writes') - writes} writes, {read(f'{db}.reads') - reads} reads")

    def wrong():  # requests no library sends; one with the status 16#8383 before each, so that the next one is seen
        with socket.create_connection((plc, MODBUS_SERVER), timeout=3) as raw:
            def ask(*pdu):
                raw.sendall(bytes([0, 7, 0, 0, 0, len(pdu) + 1, 1, *pdu]))
                return received(raw, 9)[7:]
            for pdu, answer, status in (((0x41, 0, 0, 0, 1), (0xC1, 1), 0x8381), ((3, 0, 0, 0, 0), (0x83, 3), 0x8382),
                                        ((5, 0, 0, 0x12, 0x34), (0x85, 3), 0x8384)):
                if ask(3, 0, 50, 0, 1) != bytes([0x83, 2]) or not until(lambda: read(f"{db}.refused") == 0x8383, 3) \
                        or ask(*pdu) != bytes(answer) or not until(lambda status=status: read(f"{db}.refused") == status, 3):
                    return False
        return True

    def soon():  # the one client before is still leaving: a CPU resets the next one until it listens again
        with contextlib.suppress(OSError):
            return wrong()
        return False
    check(row, "unknown function 16#8381, no registers 16#8382, a wrong coil value 16#8384", lambda: until(soon, 10), error)
    check(row, "a client that leaves: 16#80C5", lambda: until(lambda: read(f"{db}.status") == 0x80C5, 3), error)


def modbus_exceptions(read, here, check):
    refusing = Refusing(here, MODBUS)
    seen = []

    def each():
        for code, status in ((1, 0x8381), (2, 0x8383), (3, 0x8382), (4, 0x8384), (11, 0x8384)):
            refusing.code, before = code, len(refusing.messages)
            until(lambda before=before: len(refusing.messages) >= before + 2, 8)  # the first may have been under way
            until(lambda status=status: read('"ModbusClient_DB".status') == status, 2)
            seen.append((code, read('"ModbusClient_DB".status'), status))
        return all(got == wanted for _, got, wanted in seen)
    try:
        check(("MB_CLIENT",), "answers with the exceptions 1, 2, 3, 4, 11", each, lambda: ", ".join(f"16#{s[1]:04X}" for s in seen))
    finally:
        refusing.close()


def modbus_client(read, here, check):
    row, db = ("MB_CLIENT",), '"ModbusClient_DB"'
    error = lambda: f"last error 16#{read(f'{db}.status'):04X}, refused 16#{read(f'{db}.refused'):04X}"  # noqa: E731
    before = read(f"{db}.turn")
    check(row, "seven jobs, twice", lambda: until(lambda: read(f"{db}.turn") - before >= 2), error)

    def values():
        with contextlib.closing(ModbusTcpClient(here, port=MODBUS, timeout=3)) as modbus:
            modbus.connect()
            held = modbus.read_holding_registers(0, count=4).registers
            coils = modbus.read_coils(0, count=10).bits[:10]
        wanted = [n in (0, 3, 9) for n in range(10)]
        back = [read(f'"Master".back[{n}]') for n in range(4)]
        return (held[1:] == back[1:] == [22, 33, 44] and held[0] > before and back[0] > before
                and coils == wanted == [read(f'"Master".coilsBack[{n}]') for n in range(10)])
    check(row, "functions 16, 3, 15, 1: registers and coils there and back", values, error)
    check(row, "functions 2 and 4: inputs", lambda: [read(f'"Master".inputs[{n}]') for n in range(4)] == [True, False, True, True]
          and [read(f'"Master".analog[{n}]') for n in range(2)] == [1234, 5678], error)
    check(row, "an unknown address: STATUS 16#8383", lambda: read(f"{db}.refused") == 0x8383, error)


def in_softplc(backend):
    here, s7_port = "127.0.0.1", verify.free_port()
    with tempfile.TemporaryDirectory() as folder:
        shutil.copytree(EXAMPLE / "src", folder, dirs_exist_ok=True)
        data = Path(folder, "Partner.db")
        text, changed = re.subn(r"(address\[(\d)\] := )[^;]+;.*", lambda m: f"{m[1]}{here.split('.')[int(m[2])]};",
                                data.read_text(encoding="utf-8"))
        if changed != 4:
            raise RuntimeError('"Partner".address is not four start values')
        data.write_text(text, encoding="utf-8")
        Path(folder, "softplc.json").write_text(json.dumps({"s7_connections": {"16#100": f"{here}:{s7_port}"}}), encoding="utf-8")
        plc = verify.Plc(folder, backend)
        try:
            return exchange(plc.read, here, here, s7_port)
        finally:
            plc.close()


def against(url):
    plc = urlparse(url).hostname
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.connect((plc, 9))  # sends nothing: it tells which of this PC's addresses leads there
        here = probe.getsockname()[0]
    read = Values(url)
    try:
        try:
            wanted = ".".join(str(read(f'"Partner".address[{n}]')) for n in range(4))
        except ua.UaError as error:
            raise SystemExit(f'this PLC has no "Partner" block to read ({str(error).splitlines()[0]}): is examples/communication on it?') from None
        if wanted != here:
            raise SystemExit(f'the program looks for its partner at {wanted}; this PC is {here} for the PLC. '
                             "Put that into examples/communication/src/Partner.db and deploy it again.")
        return exchange(read, plc, here)
    finally:
        read.close()


def show(name, found):
    failed = [one for one in found if one[2] is False]
    print(f"{name}: {sum(one[2] is True for one in found)} of {len(found)} checks passed, {len(failed)} failed")
    for rows, what, passed, seen in found:
        print(f"  {'ok  ' if passed else 'FAIL' if passed is False else '-   '} {', '.join(rows)}: {what}{f' ({seen})' if seen else ''}")
    return len(failed)


def passed_rows(found):
    """The rows whose checks all passed."""
    return {row for rows, *_ in found for row in rows} - {row for rows, _, passed, _ in found if not passed for row in rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--against", metavar="URL", help="a PLC that runs examples/communication: opc.tcp://192.168.10.20:4840")
    parser.add_argument("--record", action="store_true", help="with --against: note the instructions that passed for COVERAGE.md")
    arguments = parser.parse_args()
    if not arguments.against:
        return 1 if sum(show(backend, in_softplc(backend)) for backend in ("python", "cpp")) else 0
    found = against(arguments.against)
    failed = show(arguments.against, found)
    if arguments.record:
        good = passed_rows(found)
        verify.noted([(n, row) for n, row in enumerate(coverage_report.ROWS) if row["what"] in good], "Communication")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
