"""Open user communication over TCP and UDP: TCON, TSEND, TRCV, TUSEND, TURCV, TDISCON on real sockets of this machine, with
the TCON_IP_v4 parameter type. A program that uses them makes the CPU run in real time (cpu.realtime), so
a partner on the network sees the cycle times it would see from a PLC.

Behaviour (TIA help, S7-1500), as modelled:
- TCON starts on a rising edge of REQ. Active (ActiveEstablished): BUSY until the partner accepts; where nobody listens it
  ends with the ERROR 16#80C5, as a CPU 1511-1 PN in PLCSIM Advanced did, and the program has to start it again. A partner
  that doesn't answer at all: it goes on trying (not compared with a CPU). Passive: it listens on LocalPort and accepts one partner. DONE for one call.
- TSEND sends LEN bytes of DATA (all of DATA when LEN is 0) on a rising edge of REQ; DONE for one call.
- TRCV with EN_R: ADHOC := TRUE delivers what has arrived (up to DATA's size), with NDR and RCVD_LEN;
  otherwise it waits until LEN bytes (DATA's size when LEN is 0) have arrived.
- A partner that closes the connection: ERROR with STATUS 16#80C5 at the next TRCV or TSEND (seen on that CPU for TRCV).
  The CPU closes its own connections with a reset; here it is a normal close.
- TDISCON closes on a rising edge of REQ.
- UDP (ConnectionType 16#13): TCON opens LocalPort, with ActiveEstablished FALSE. TUSEND sends one datagram to ADDR, a
  TADDR_Param; TURCV delivers one at a time and writes its sender there. One that DATA has no room for is lost: 16#80C9.
Status codes are those the TIA help lists; timings are this machine's.
"""
import errno
import select
import socket
import time

from . import Block, Registry
from ..values import Struct, Unsupported, coerce

VARIANT = "Variant"
RETRY_S = 1.0
NOT_CONNECTED = 0x80A1
BY_PARTNER = 0x80C5  # it refuses the connection, or has closed it
EXISTS = 0x80A3
BAD_PARAMETER = 0x80B6
WRONG_PROTOCOL = 0x80B3
TCP, UDP = (0x0B, 0x11), 0x13
DATAGRAM = 2048  # the most bytes of one (S7-1500 from V2.5)


class Refused(ValueError):
    def __init__(self, status):
        super().__init__(f"16#{status:04X}")
        self.status = status


class Connection:
    def __init__(self, cpu, parameters):
        self.cpu = cpu
        kind = parameters.get("ConnectionType")
        if kind not in (*TCP, UDP):
            raise ValueError("ConnectionType: 16#0B (TCP) or 16#13 (UDP) here")
        self.udp = kind == UDP
        self.active = parameters.get("ActiveEstablished")
        address = parameters.get("RemoteAddress").get("ADDR")
        self.remote = (".".join(str(b) for b in address.items), parameters.get("RemotePort"))
        self.local_port = parameters.get("LocalPort")
        self.sock, self.listener, self.state, self.next_try = None, None, "connecting", 0.0
        self.rx, self.reported = bytearray(), False
        self.refused = False  # already when it was asked for: said at the next call
        self.status = NOT_CONNECTED  # why it is down
        self.returning = False  # TSEND_C's, after the partner left: it goes on trying
        if self.udp:
            if self.active or not self.local_port:
                raise Refused(0x80B5 if self.active else 0x80B7)
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                self.sock.bind(("0.0.0.0", self.local_port))
            except OSError:
                self.sock.close()
                raise Refused(NOT_CONNECTED) from None  # the port is taken
            self.sock.setblocking(False)
            self.state = "up"
        cpu.resources.append(self)
        if self.udp:
            return
        if not self.active:
            self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.listener.bind(("0.0.0.0", self.local_port))
            self.listener.listen(1)
            self.listener.setblocking(False)
            self.state = "listening"

    def progress(self):
        if self.state == "listening":
            try:
                self.sock, _ = self.listener.accept()
                self.sock.setblocking(False)
                self.state = "up"
            except BlockingIOError:
                pass
        elif self.state == "connecting":
            now = time.monotonic()
            if self.refused:
                self.refused = False
                return self.lost()
            asks = self.sock is None
            if asks:
                if now < self.next_try:
                    return
                self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                self.sock.setblocking(False)
                if self.sock.connect_ex(self.remote) == errno.ECONNREFUSED:
                    self.refused = True
                    return
            # Windows reports a refused connect in the third list only
            _, writable, failed = select.select([], [self.sock], [self.sock], 0)
            if writable or failed:
                error = self.sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
                if error == 0 and writable:
                    self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    self.state = "up"
                elif error == errno.ECONNREFUSED and asks:
                    self.refused = True  # Linux knows at once on this machine; with a PLC the call that asks never does
                elif error == errno.ECONNREFUSED:
                    self.lost()
                else:
                    self.sock.close()
                    self.sock, self.next_try = None, now + RETRY_S

    def lost(self):
        """The partner refused the connection or closed it."""
        if self.returning and self.state == "connecting":
            self.sock.close()
            self.sock, self.next_try = None, time.monotonic() + RETRY_S
            return
        self.close()
        self.status = BY_PARTNER

    def left(self):
        """Has the partner closed it? Nothing that came in is taken."""
        try:
            return not self.sock.recv(1, socket.MSG_PEEK)
        except BlockingIOError:
            return False
        except OSError:
            return True

    def again(self):
        """Open it anew, for as long as it takes."""
        self.sock.close()
        self.rx.clear()
        self.sock, self.next_try, self.returning = None, 0.0, True
        self.state = "connecting" if self.active else "listening"

    def receive(self, limit):
        """Up to limit new bytes, b"" when nothing arrived; None when the partner closed."""
        try:
            data = self.sock.recv(limit)
        except BlockingIOError:
            return b""
        except OSError:
            data = b""
        if not data:
            self.lost()
            return None
        return data

    def send(self, data):
        self.sock.setblocking(True)
        self.sock.settimeout(2)
        try:
            self.sock.sendall(data)
            self.sock.setblocking(False)
        except OSError:
            self.lost()
            raise

    def datagram(self):
        """(bytes, (address, port)) of the next one, or None."""
        try:
            return self.sock.recvfrom(65536)
        except OSError:  # nothing there; or Windows says that nobody took the last one sent
            return None

    def close(self):
        for s in (self.sock, self.listener):
            if s is not None:
                try:
                    s.close()
                except OSError:
                    pass
        self.sock = self.listener = None
        self.state = "down"


def connections(cpu):
    if not hasattr(cpu, "connections"):
        cpu.connections = {}
    return cpu.connections


def _edge(state, name="REQ"):
    now = bool(state.get(name))
    edge = now and not state.get("_" + name)
    state.set("_" + name, now)
    return edge


def _bytes(data, length):
    if not hasattr(data, "items"):
        raise Unsupported("TSEND/TRCV DATA other than an Array of Byte or Char")
    items = data.items[:length] if length else data.items
    return bytes(ord(b) & 0xFF if isinstance(b, str) else int(b) & 0xFF for b in items)


def _fill(data, received):
    for n, b in enumerate(received):
        data.set(data.low + n, chr(b) if data.element == "Char" else b)


class TCON(Block):
    name, types = "TCON", ("TCON",)
    members = {"REQ": ("Bool", False), "ID": ("Word", 0), "CONNECT": (VARIANT, None), "DONE": ("Bool", False),
               "BUSY": ("Bool", False), "ERROR": ("Bool", False), "STATUS": ("Word", 0x7000), "_REQ": ("Bool", False)}

    def run(self, cpu, state):
        cpu.realtime = True
        state.set("DONE", False)
        state.set("ERROR", False)
        table = connections(cpu)
        key = state.get("ID")
        found = table.get(key)
        if _edge(state):
            if found is not None and found.state != "down":
                state.set("ERROR", True)
                state.set("STATUS", EXISTS)
                return
            parameters = state.get("CONNECT")
            if not isinstance(parameters, Struct):
                raise Unsupported("TCON's CONNECT other than a TCON_IP_v4")
            try:
                found = table[key] = Connection(cpu, parameters)
            except (ValueError, OSError) as error:
                state.set("ERROR", True)
                state.set("STATUS", getattr(error, "status", BAD_PARAMETER))
                return
        if found is None or found.reported:
            state.set("BUSY", False)
            state.set("STATUS", 0x7000)
            return
        found.progress()
        if found.state == "up":
            found.reported = True
            state.set("DONE", True)
            state.set("BUSY", False)
            state.set("STATUS", 0)
        elif found.state == "down":
            del table[key]  # no connection is left: TDISCON would say so
            state.set("ERROR", True)
            state.set("BUSY", False)
            state.set("STATUS", found.status)
        else:
            state.set("BUSY", True)
            state.set("STATUS", 0x7002)


class TSEND(Block):
    name, types = "TSEND", ("TSEND",)
    members = {"REQ": ("Bool", False), "ID": ("Word", 0), "LEN": ("UDInt", 0), "DATA": (VARIANT, None),
               "DONE": ("Bool", False), "BUSY": ("Bool", False), "ERROR": ("Bool", False), "STATUS": ("Word", 0x7000),
               "_REQ": ("Bool", False)}

    def run(self, cpu, state):
        state.set("DONE", False)
        state.set("ERROR", False)
        state.set("BUSY", False)
        if not _edge(state):
            return
        found = connections(cpu).get(state.get("ID"))
        if found is None or found.state != "up":
            state.set("ERROR", True)
            state.set("STATUS", found.status if found else NOT_CONNECTED)
            return
        if found.udp:
            state.set("ERROR", True)
            state.set("STATUS", WRONG_PROTOCOL)
            return
        try:
            data, length = state.get("DATA"), state.get("LEN")
            if cpu.sanitizer and length > len(getattr(data, "items", ())):
                cpu.sanitizer.report("buffer", f"TSEND: LEN is {length}, and DATA has {len(data.items)} bytes")
            sent, began = _bytes(data, length), time.perf_counter()
            found.send(sent)
            if cpu.profiler:
                cpu.profiler.link(state.get("ID"), sends=1, sentBytes=len(sent), sendMs=(time.perf_counter() - began) * 1000)
        except OSError:
            if cpu.profiler:
                cpu.profiler.link(state.get("ID"), errors=1)
            state.set("ERROR", True)
            state.set("STATUS", found.status)
            return
        state.set("DONE", True)
        state.set("STATUS", 0)


class TRCV(Block):
    name, types = "TRCV", ("TRCV",)
    members = {"EN_R": ("Bool", False), "ID": ("Word", 0), "LEN": ("UDInt", 0), "ADHOC": ("Bool", False),
               "DATA": (VARIANT, None), "NDR": ("Bool", False), "BUSY": ("Bool", False), "ERROR": ("Bool", False),
               "STATUS": ("Word", 0x7000), "RCVD_LEN": ("UDInt", 0)}

    def run(self, cpu, state):
        state.set("NDR", False)
        state.set("ERROR", False)
        state.set("RCVD_LEN", 0)
        if not state.get("EN_R"):
            state.set("BUSY", False)
            state.set("STATUS", 0x7000)
            return
        found = connections(cpu).get(state.get("ID"))
        if found is None or found.state != "up":
            state.set("BUSY", False)
            if found is not None and found.state == "down":
                state.set("ERROR", True)
                state.set("STATUS", found.status)
            return
        if found.udp:
            state.set("BUSY", False)
            state.set("ERROR", True)
            state.set("STATUS", WRONG_PROTOCOL)
            return
        data = state.get("DATA")
        size = len(data.items) if hasattr(data, "items") else 0
        wanted = size if state.get("ADHOC") or not state.get("LEN") else min(size, state.get("LEN"))
        new = found.receive(max(1, size - len(found.rx)))
        if new is None:
            state.set("ERROR", True)
            state.set("BUSY", False)
            state.set("STATUS", found.status)
            return
        found.rx += new
        if cpu.profiler:
            cpu.profiler.received(state.get("ID"), len(new), len(found.rx))
        ready = found.rx[:wanted] if state.get("ADHOC") else (found.rx[:wanted] if len(found.rx) >= wanted else b"")
        if ready:
            _fill(data, ready)
            del found.rx[:len(ready)]
            state.set("NDR", True)
            state.set("RCVD_LEN", len(ready))
            state.set("BUSY", False)
            state.set("STATUS", 0)
        else:
            state.set("BUSY", True)
            state.set("STATUS", 0x7002)


def _partner(state, name):
    found = state.get("ADDR")
    if not (isinstance(found, Struct) and found.has("REM_IP_ADDR")):
        raise Unsupported(f"{name}'s ADDR other than a TADDR_Param")
    return found


class TUSEND(Block):
    name, types = "TUSEND", ("TUSEND",)
    members = {"REQ": ("Bool", False), "ID": ("Word", 0), "LEN": ("UDInt", 0), "DATA": (VARIANT, None), "ADDR": (VARIANT, None),
               "DONE": ("Bool", False), "BUSY": ("Bool", False), "ERROR": ("Bool", False), "STATUS": ("Word", 0x7000),
               "_REQ": ("Bool", False)}

    def run(self, cpu, state):
        cpu.realtime = True
        state.set("DONE", False)
        state.set("ERROR", False)
        if not _edge(state):
            state.set("STATUS", 0x7000)
            return
        status = self.sent(connections(cpu).get(state.get("ID")), state.get("DATA"), state.get("LEN"), _partner(state, self.name))
        state.set("DONE", not status)
        state.set("ERROR", bool(status))
        state.set("STATUS", status)

    @staticmethod
    def sent(found, data, length, partner):
        if not 1 <= length <= DATAGRAM:
            return 0x8085
        if length > len(getattr(data, "items", ())):
            return 0x8088
        if found is None or found.state != "up":
            return NOT_CONNECTED
        address, port = partner.get("REM_IP_ADDR").items, partner.get("REM_PORT_NR")
        if not found.udp or not port:
            return WRONG_PROTOCOL
        if not any(address):
            return 0x80A4
        try:
            found.sock.sendto(_bytes(data, length), (".".join(map(str, address)), port))
        except OSError:
            return 0x80C6
        return 0


class TURCV(Block):
    name, types = "TURCV", ("TURCV",)
    members = {"EN_R": ("Bool", False), "ID": ("Word", 0), "LEN": ("UDInt", 0), "DATA": (VARIANT, None), "ADDR": (VARIANT, None),
               "NDR": ("Bool", False), "BUSY": ("Bool", False), "ERROR": ("Bool", False), "STATUS": ("Word", 0x7000),
               "RCVD_LEN": ("UDInt", 0)}

    def run(self, cpu, state):
        cpu.realtime = True
        state.set("RCVD_LEN", 0)
        status = self.received(cpu, state) if state.get("EN_R") else 0x7000
        state.set("NDR", status == 0)
        state.set("BUSY", status == 0x7002)
        state.set("ERROR", status > 0x8000)
        state.set("STATUS", status)

    def received(self, cpu, state):
        found, data, length, partner = (connections(cpu).get(state.get("ID")), state.get("DATA"), state.get("LEN"),
                                        _partner(state, self.name))
        if not hasattr(data, "items"):
            raise Unsupported("TURCV's DATA other than an Array of Byte or Char")
        if length > DATAGRAM:
            return 0x8085
        if length > len(data.items):
            return 0x8088
        if found is None or found.state != "up":
            return NOT_CONNECTED
        if not found.udp:
            return WRONG_PROTOCOL
        came = found.datagram()
        if came is None:
            return 0x7002
        content, (address, port) = came
        if len(content) > (length or len(data.items)):
            return 0x80C9
        _fill(data, content)
        for n, part in enumerate(address.split(".")):
            partner.get("REM_IP_ADDR").set(1 + n, int(part))
        partner.set("REM_PORT_NR", port)
        state.set("RCVD_LEN", len(content))
        return 0


class _Compact(Block):
    """TSEND_C and TRCV_C: they open the connection of CONNECT while CONT is TRUE, and close it when it is not.
    STATUS while nothing else is said: 7000 no connection, 7001 opening it, 7004 open and idle. After an error
    the connection is closed, and opened again at the next call with CONT.

    As a CPU 1511-1 PN in PLCSIM Advanced did: where nobody listens, both end with the ERROR 16#80C5. When the partner leaves
    an open connection, TRCV_C says so with 16#80C5; TSEND_C says nothing, has the STATUS 7002 and opens it again by
    itself, and a REQ of that time is sent then."""

    def connection(self, cpu, state):
        """The connection, up; None while it is not (the outputs say why)."""
        cpu.realtime = True
        state.set("DONE", False)
        state.set("ERROR", False)
        state.set("BUSY", False)
        table = connections(cpu)
        mine = getattr(state, "opened", None)
        if state.get("COM_RST") or not state.get("CONT"):
            if mine is not None:
                if table.get(mine) is not None:
                    table.pop(mine).close()
                state.opened = None
            state.set("STATUS", 0x7000)
            return None
        parameters = state.get("CONNECT")
        if not isinstance(parameters, Struct):
            raise Unsupported(f"{self.name}'s CONNECT other than a TCON_IP_v4")
        if parameters.get("ConnectionType") == UDP:
            raise Unsupported(f"{self.name} over UDP: use TCON with TUSEND and TURCV")
        key = parameters.get("ID")
        found = table.get(key)  # TSEND_C and TRCV_C of one ID share the connection
        if found is None or found.state == "down":
            try:
                found = table[key] = Connection(cpu, parameters)
            except (ValueError, OSError):
                self.fail(state, BAD_PARAMETER)
                return None
        state.opened = key
        state.set("S_CONID", key)
        found.progress()
        if found.state == "down":
            return self.broken(cpu, state)
        if self.name == "TSEND_C" and found.state == "up" and found.left():
            found.again()
        if found.state != "up":
            state.set("BUSY", not found.returning)
            state.set("STATUS", 0x7002 if found.returning else 0x7001)
            return None
        found.reported = True
        return found

    @staticmethod
    def fail(state, status):
        state.set("BUSY", False)
        state.set("ERROR", True)
        state.set("STATUS", status)

    def broken(self, cpu, state):
        found = connections(cpu).pop(state.opened, None)
        if found is not None:
            found.close()
        self.fail(state, found.status if found else NOT_CONNECTED)


class TSEND_C(_Compact):
    name, types = "TSEND_C", ("TSEND_C",)
    members = {"REQ": ("Bool", False), "CONT": ("Bool", False), "LEN": ("UDInt", 0), "COM_RST": ("Bool", False),
               "CONNECT": (VARIANT, None), "DATA": (VARIANT, None), "DONE": ("Bool", False), "BUSY": ("Bool", False),
               "ERROR": ("Bool", False), "STATUS": ("Word", 0x7000), "S_CONID": ("Word", 0), "_REQ": ("Bool", False),
               "_PENDING": ("Bool", False)}

    def run(self, cpu, state):
        if _edge(state):
            state.set("_PENDING", True)  # sent once the connection stands
        if not state.get("CONT") or state.get("COM_RST"):
            state.set("_PENDING", False)
        found = self.connection(cpu, state)
        if found is None:
            return
        if not state.get("_PENDING"):
            state.set("STATUS", 0x7004)
            return
        state.set("_PENDING", False)
        data = state.get("DATA")
        try:
            found.send(_bytes(data, state.get("LEN")))
        except OSError:
            return self.broken(cpu, state)
        state.set("DONE", True)
        state.set("STATUS", 0)


class TRCV_C(_Compact):
    name, types = "TRCV_C", ("TRCV_C",)
    members = {"EN_R": ("Bool", False), "CONT": ("Bool", False), "LEN": ("UDInt", 0), "ADHOC": ("Bool", False),
               "COM_RST": ("Bool", False), "CONNECT": (VARIANT, None), "DATA": (VARIANT, None), "DONE": ("Bool", False),
               "BUSY": ("Bool", False), "ERROR": ("Bool", False), "STATUS": ("Word", 0x7000),
               "RCVD_LEN": ("UDInt", 0), "S_CONID": ("Word", 0)}

    def run(self, cpu, state):
        state.set("RCVD_LEN", 0)
        found = self.connection(cpu, state)
        if found is None:
            return
        if not state.get("EN_R"):
            state.set("STATUS", 0x7004)
            return
        data = state.get("DATA")
        size = len(data.items) if hasattr(data, "items") else 0
        wanted = size if state.get("ADHOC") or not state.get("LEN") else min(size, state.get("LEN"))
        new = found.receive(max(1, size - len(found.rx)))
        if new is None:
            return self.broken(cpu, state)
        found.rx += new
        ready = found.rx[:wanted] if state.get("ADHOC") or len(found.rx) >= wanted else b""
        if not ready:
            state.set("BUSY", True)
            state.set("STATUS", 0x7002)
            return
        _fill(data, ready)
        del found.rx[:len(ready)]
        state.set("DONE", True)
        state.set("RCVD_LEN", len(ready))
        state.set("STATUS", 0)


class TDISCON(Block):
    name, types = "TDISCON", ("TDISCON",)
    members = {"REQ": ("Bool", False), "ID": ("Word", 0), "DONE": ("Bool", False), "BUSY": ("Bool", False),
               "ERROR": ("Bool", False), "STATUS": ("Word", 0x7000), "_REQ": ("Bool", False)}

    def run(self, cpu, state):
        state.set("DONE", False)
        state.set("ERROR", False)
        if not _edge(state):
            return
        found = connections(cpu).pop(state.get("ID"), None)
        if found is not None:
            found.close()
        state.set("DONE", True)
        state.set("STATUS", 0)


def install(registry: Registry):
    registry.add_struct("IP_V4", [("ADDR", ("array", "Byte", [(1, 4)]))])
    registry.add_struct("TCON_IP_v4", [
        ("InterfaceId", ("named", "HW_ANY", False)), ("ID", ("named", "CONN_OUC", False)),
        ("ConnectionType", "Byte"), ("ActiveEstablished", "Bool"), ("RemoteAddress", ("named", "IP_V4", False)),
        ("RemotePort", "UInt"), ("LocalPort", "UInt")])
    registry.add_struct("TADDR_Param", [("REM_IP_ADDR", ("array", "USInt", [(1, 4)])), ("REM_PORT_NR", "UInt"), ("RESERVED", "Word")])
    for block in (TCON, TSEND, TRCV, TUSEND, TURCV, TDISCON, TSEND_C, TRCV_C):
        registry.add(block)
