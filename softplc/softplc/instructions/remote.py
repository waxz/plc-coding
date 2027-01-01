"""PUT and GET: S7 communication to another CPU, or to softplc's own S7 server (--s7-port), through snap7.

In TIA Portal the connection ID belongs to an S7 connection of the hardware configuration, which a program's
sources don't hold. Here softplc.json says where each leads:

    {"s7_connections": {"16#100": "192.168.0.2", "16#101": {"host": "127.0.0.1", "port": 1102, "rack": 0, "slot": 1}}}

- ADDR_i is a pointer into the partner: P#DB10.DBX0.0 BYTE 8, P#M0.0 WORD 2. SD_i and RD_i are a variable of
  this program or such a pointer, of the same number of bytes.
- A job starts on a rising edge of REQ and runs beside the cycle; DONE (GET: NDR) or ERROR is TRUE in the one
  call after it ended. The program runs on the wall clock then.
- STATUS with ERROR: 1 no connection, 4 pointers or lengths don't fit, 8 the partner refused the access; 7002 a job
  is running. Not compared with a CPU.
"""
import re
import threading

from . import Block, Registry
from ..values import Array, Struct, Unsupported

NO_CONNECTION, MISMATCH, REFUSED, RUNNING = 1, 4, 8, 0x7002
NUMBERS = (1, 2, 3, 4)
REMOTE_AREAS = {0x81: "PE", 0x82: "PA", 0x83: "MK", 0x84: "DB"}


def partners(program):
    """{connection ID: (host, port, rack, slot)} of softplc.json's s7_connections."""
    found = {}
    for key, value in (program.s7_connections or {}).items():
        number = re.fullmatch(r"(?:W#)?16#([0-9A-Fa-f]+)|(\d+)", str(key))
        if not number:
            raise Unsupported(f's7_connections: "{key}" is not a connection ID (256, "16#100")')
        value = value if isinstance(value, dict) else dict(zip(("host", "port"), str(value).rsplit(":", 1)))
        found[int(number[1], 16) if number[1] else int(number[2])] = (
            str(value["host"]), int(value.get("port", 102)), int(value.get("rack", 0)), int(value.get("slot", 1)))
    return found


def _bytes_of(cpu, place):
    """((fewest, most) bytes, read(count), write(data)) of SD_i or RD_i."""
    from ..memory import Layout, Mapped, _Held, read_bytes, write_bytes
    pointer = getattr(place, "pointer", None)
    if pointer is not None:
        size = pointer.size
        if pointer.kind == "BOOL":
            def read():
                return bytes([read_bytes(cpu, pointer.area, pointer.db, pointer.byte, 1)[0] >> pointer.bit & 1])

            def write(data):
                held = read_bytes(cpu, pointer.area, pointer.db, pointer.byte, 1)[0]
                held = held | 1 << pointer.bit if data[0] & 1 else held & ~(1 << pointer.bit) & 0xFF
                write_bytes(cpu, pointer.area, pointer.db, pointer.byte, bytes([held]))
            return (1, 1), lambda count: read(), write
        return ((size, size), lambda count: read_bytes(cpu, pointer.area, pointer.db, pointer.byte, count),
                lambda data: write_bytes(cpu, pointer.area, pointer.db, pointer.byte, data))
    value = place.get()
    if isinstance(value, (Struct, Array)):
        root = lambda: place.get()  # noqa: E731
        mapped = Mapped(Layout(value), root, "SD/RD")
    else:
        held = _Place(place)
        mapped = Mapped(Layout(value, place.type), lambda: held, "SD/RD")
    layout = mapped.layout  # an array or a structure is padded to an even size: the pointer may say either
    end = max((byte + (length if bit is None else 1) for byte, bit, _, length, _ in layout.fields), default=0)
    return ((end, layout.size), lambda count: bytes(mapped.read(0, count)),
            lambda data: mapped.write(0, data))


class _Place:
    def __init__(self, place):
        self.get, self.set = place.get, place.set


class _Job:
    """The S7 requests of one PUT or GET, in a thread of their own: the cycle goes on."""

    def __init__(self, client, parts, write):
        self.status, self.read = 0, []
        self.thread = threading.Thread(target=self._run, args=(client, parts, write), daemon=True)
        self.thread.start()

    def _run(self, client, parts, write):
        from snap7.type import Area
        with client.lock:
            try:
                connected = client.connected()
            except Exception:  # noqa: BLE001 - snap7 raises its own kinds
                self.status = NO_CONNECTION
                return
            try:
                for pointer, data in parts:
                    area, db = getattr(Area, REMOTE_AREAS[pointer.area]), pointer.db if pointer.area == 0x84 else 0
                    if pointer.kind == "BOOL":
                        from snap7.type import WordLen
                        at = pointer.byte * 8 + pointer.bit
                        if write:
                            connected.write_area(area, db, at, bytearray(data), WordLen.Bit)
                        else:
                            self.read.append(bytes(connected.read_area(area, db, at, 1, WordLen.Bit)))
                    elif write:
                        connected.write_area(area, db, pointer.byte, bytearray(data))
                    else:
                        self.read.append(bytes(connected.read_area(area, db, pointer.byte, pointer.size)))
            except Exception:  # noqa: BLE001
                client.close()
                self.status = REFUSED


class _Client:
    def __init__(self, where):
        self.where, self.client, self.lock = where, None, threading.Lock()

    def connected(self):
        if self.client is None:
            try:
                from snap7.client import Client
            except ImportError:
                raise Unsupported("PUT and GET need python-snap7: pip install python-snap7") from None
            host, port, rack, slot = self.where
            client = Client()
            client.connect(host, rack, slot, port)
            self.client = client
        return self.client

    def close(self):
        client, self.client = self.client, None
        if client is not None:
            try:
                client.disconnect()
            except Exception:  # noqa: BLE001 - closing what may already be gone
                pass


class _Transfer(Block):
    places = tuple(f"{prefix}_{n}" for prefix in ("ADDR", "SD", "RD") for n in NUMBERS)  # taken as they are written
    write = False

    def run(self, cpu, state):
        cpu.realtime = True
        done = "DONE" if self.write else "NDR"
        state.set(done, False)
        state.set("ERROR", False)
        now = bool(state.get("REQ"))
        edge, state.req = now and not getattr(state, "req", False), now
        job = getattr(state, "job", None)
        local = "SD" if self.write else "RD"
        if job is None and edge:
            parts, numbers = [], []
            for n in NUMBERS:
                address, held = state.written.get(f"ADDR_{n}"), state.written.get(f"{local}_{n}")
                if address is None and held is None:
                    continue
                pointer = getattr(address, "pointer", None)
                if pointer is None or held is None:
                    raise Unsupported(f"{self.name}: ADDR_{n} has to be a P# pointer, with {local}_{n}")
                if pointer.area not in REMOTE_AREAS:
                    raise Unsupported(f"{self.name}: ADDR_{n} is not in I, Q, M or a data block")
                (fewest, most), read, _ = _bytes_of(cpu, held)
                if not fewest <= pointer.size <= most:
                    return self.end(state, MISMATCH)
                parts.append((pointer, read(pointer.size) if self.write else None))
                numbers.append(n)
            if not parts:
                raise Unsupported(f"{self.name} needs ADDR_1 and {local}_1")
            client = self.client(cpu, state.get("ID"))
            if client is None:
                return self.end(state, NO_CONNECTION)
            state.job, state.numbers = _Job(client, parts, self.write), numbers
            state.set("STATUS", RUNNING)
        elif job is None:
            state.set("STATUS", 0x7000)
        elif job.thread.is_alive():
            state.set("STATUS", RUNNING)
        else:
            state.job = None
            if job.status:
                return self.end(state, job.status)
            if not self.write:
                for n, data in zip(state.numbers, job.read):
                    if f"RD_{n}" in state.written:
                        _bytes_of(cpu, state.written[f"RD_{n}"])[2](data)
            state.set(done, True)
            state.set("STATUS", 0)

    @staticmethod
    def end(state, status):
        state.set("ERROR", True)
        state.set("STATUS", status)

    @staticmethod
    def client(cpu, number):
        if not hasattr(cpu, "s7_clients"):
            cpu.s7_clients = {}
        client = cpu.s7_clients.get(number)
        if client is None:
            where = partners(cpu.program).get(number)
            if where is None:
                return None
            client = cpu.s7_clients[number] = _Client(where)
            cpu.resources.append(client)
        return client


class PUT(_Transfer):
    name, types, write = "PUT", ("PUT",), True
    members = {"REQ": ("Bool", False), "ID": ("Word", 0), "DONE": ("Bool", False), "ERROR": ("Bool", False),
               "STATUS": ("Word", 0x7000)}


class GET(_Transfer):
    name, types = "GET", ("GET",)
    members = {"REQ": ("Bool", False), "ID": ("Word", 0), "NDR": ("Bool", False), "ERROR": ("Bool", False),
               "STATUS": ("Word", 0x7000)}


def install(registry: Registry):
    registry.add(PUT)
    registry.add(GET)
