"""Open user communication over TCP: TCON, TSEND, TRCV, TDISCON on real sockets of this machine, with
the TCON_IP_v4 parameter type. A program that uses them makes the CPU run in real time (cpu.realtime), so
a partner on the network sees the cycle times it would see from a PLC.

Behaviour (TIA help, S7-1500), as modelled:
- TCON starts on a rising edge of REQ. Active (ActiveEstablished): it keeps trying, BUSY, until the
  partner accepts; passive: it listens on LocalPort and accepts one partner. DONE for one call.
- TSEND sends LEN bytes of DATA (all of DATA when LEN is 0) on a rising edge of REQ; DONE for one call.
- TRCV with EN_R: ADHOC := TRUE delivers what has arrived (up to DATA's size), with NDR and RCVD_LEN;
  otherwise it waits until LEN bytes (DATA's size when LEN is 0) have arrived.
- A partner that closes the connection: ERROR with STATUS 16#80A1 at the next TRCV or TSEND.
- TDISCON closes on a rising edge of REQ.
Status codes are those the TIA help lists; timings are this machine's.
"""
import select
import socket
import time

from . import Block, Registry
from ..values import Struct, Unsupported, coerce

VARIANT = "Variant"
RETRY_S = 1.0
NOT_CONNECTED = 0x80A1
EXISTS = 0x80A3
BAD_PARAMETER = 0x80B6


class Connection:
    def __init__(self, cpu, parameters):
        self.cpu = cpu
        kind = parameters.get("ConnectionType")
        if kind not in (0x0B, 0x11):
            raise ValueError("ConnectionType: 16#0B (TCP) here")
        self.active = parameters.get("ActiveEstablished")
        address = parameters.get("RemoteAddress").get("ADDR")
        self.remote = (".".join(str(b) for b in address.items), parameters.get("RemotePort"))
        self.local_port = parameters.get("LocalPort")
        self.sock, self.listener, self.state, self.next_try = None, None, "connecting", 0.0
        self.rx, self.reported = bytearray(), False
        cpu.resources.append(self)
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
            if self.sock is None:
                if now < self.next_try:
                    return
                self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                self.sock.setblocking(False)
                self.sock.connect_ex(self.remote)
            _, writable, _ = select.select([], [self.sock], [], 0)
            if writable:
                error = self.sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
                if error == 0:
                    self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    self.state = "up"
                else:  # refused: an S7 TCON keeps trying while BUSY
                    self.sock.close()
                    self.sock, self.next_try = None, now + RETRY_S

    def receive(self, limit):
        """Up to limit new bytes, b"" when nothing arrived; None when the partner closed."""
        try:
            data = self.sock.recv(limit)
        except BlockingIOError:
            return b""
        except OSError:
            data = b""
            self.state = "down"
            return None
        if not data:
            self.state = "down"
            return None
        return data

    def send(self, data):
        self.sock.setblocking(True)
        self.sock.settimeout(2)
        try:
            self.sock.sendall(data)
        except OSError:
            self.state = "down"
            raise
        finally:
            self.sock.setblocking(False)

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
            except (ValueError, OSError):
                state.set("ERROR", True)
                state.set("STATUS", BAD_PARAMETER)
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
            state.set("STATUS", NOT_CONNECTED)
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
            state.set("STATUS", NOT_CONNECTED)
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
                state.set("STATUS", NOT_CONNECTED)
            return
        data = state.get("DATA")
        size = len(data.items) if hasattr(data, "items") else 0
        wanted = size if state.get("ADHOC") or not state.get("LEN") else min(size, state.get("LEN"))
        new = found.receive(max(1, size - len(found.rx)))
        if new is None:
            state.set("ERROR", True)
            state.set("BUSY", False)
            state.set("STATUS", NOT_CONNECTED)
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
    for block in (TCON, TSEND, TRCV, TDISCON):
        registry.add(block)
