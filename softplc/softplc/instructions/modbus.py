"""MB_SERVER and MB_CLIENT: Modbus TCP on this machine's sockets, the connection described by a TCON_IP_v4.

MB_SERVER (one request each call): function codes 1 and 5/15 are the %Q bits 0..8191, 2 the %I bits, 4 the words
%IW0..%IW1022, 3 and 6/16 the words of MB_HOLD_REG. NDR: a client wrote; DR: a client read.
MB_CLIENT: while REQ is TRUE and no job runs, one starts. MB_DATA_ADDR: 1.. coils, 10001.. inputs, 30001.. input
registers, 40001.. or 400001.. holding registers. MB_MODE 0 reads, 1 writes (one value: function 5 or 6), 2 writes
with 15 or 16.

STATUS: 7000 nothing to do, 7001 connecting, 7002 waiting for the partner, 80C5 the partner refuses or has closed,
8381 / 8383 / 8382 the Modbus exceptions 1, 2 and 3, 8384 any other and a wrong coil value: these as a CPU 1511-1 PN in PLCSIM
Advanced gave them (partner.py). Not compared: 80C8 no connection within 10 s or no answer within 2 s, 8188 / 8189 / 818A a bad mode, address or length.
"""
import struct
import time

from . import Block, Registry
from .communication import BAD_PARAMETER, BY_PARTNER, UDP, VARIANT, Connection
from .remote import _bytes_of
from ..values import Struct, Unsupported

NO_ANSWER, BAD_MODE, BAD_ADDRESS, BAD_LENGTH = 0x80C8, 0x8188, 0x8189, 0x818A
EXCEPTIONS, OTHER_EXCEPTION = {1: 0x8381, 2: 0x8383, 3: 0x8382}, 0x8384
TIMEOUT_S, CONNECT_S = 2.0, 10.0  # for an answer, and for the connection before it
BITS, INPUT_WORDS = 8192, 512
READS = {"coil": 1, "input": 2, "holding": 3, "register": 4}
MOST = {1: 2000, 2: 2000, 3: 125, 4: 125, 5: 1, 6: 1, 15: 1968, 16: 123}  # values in one request


def bits_of(data, first, count):
    """count bits from bit `first` of the bytes, packed from bit 0 as Modbus sends them."""
    out = bytearray((count + 7) // 8)
    for n in range(count):
        if data[(first + n) // 8] >> (first + n) % 8 & 1:
            out[n // 8] |= 1 << n % 8
    return bytes(out)


def put_bits(target, first, count, data):
    for n in range(count):
        at, bit = divmod(first + n, 8)
        set_ = data[n // 8] >> n % 8 & 1
        target[at] = target[at] | 1 << bit if set_ else target[at] & ~(1 << bit) & 0xFF


def target_of(address):
    """(table, offset from 0) of MB_DATA_ADDR, or None."""
    for low, high, table in ((1, 9999, "coil"), (10001, 19999, "input"), (30001, 39999, "register"),
                             (40001, 49999, "holding"), (400001, 465536, "holding")):
        if low <= address <= high:
            return table, address - low
    return None


class _Modbus(Block):
    def connection(self, cpu, state):
        """The connection of CONNECT (made when there is none), after one step; None: bad parameters."""
        found = getattr(state, "link", None)
        if found is None or found.state == "down":
            parameters = state.get("CONNECT")
            if not isinstance(parameters, Struct):
                raise Unsupported(f"{self.name}'s CONNECT other than a TCON_IP_v4")
            if parameters.get("ConnectionType") == UDP:
                return None
            try:
                found = state.link = Connection(cpu, parameters)
            except (ValueError, OSError):
                return None
        found.progress()
        return found

    @staticmethod
    def drop(state):
        found, state.link = getattr(state, "link", None), None
        if found is not None:
            found.close()

    @staticmethod
    def end(state, status, error=True):
        state.set("ERROR", error)
        state.set("STATUS", status)

    def held(self, cpu, state, name):
        place = state.written.get(name)
        if place is None:
            raise Unsupported(f"{self.name} without {name}")
        (_, size), read, write = _bytes_of(cpu, place)
        return size, read, write


class MB_SERVER(_Modbus):
    name, types, places = "MB_SERVER", ("MB_SERVER",), ("MB_HOLD_REG",)
    members = {"DISCONNECT": ("Bool", False), "CONNECT": (VARIANT, None), "NDR": ("Bool", False),
               "DR": ("Bool", False), "ERROR": ("Bool", False), "STATUS": ("Word", 0x7000)}

    def run(self, cpu, state):
        cpu.realtime = True
        for name in ("NDR", "DR", "ERROR"):
            state.set(name, False)
        if state.get("DISCONNECT"):
            self.drop(state)
            state.set("STATUS", 0x7000)
            return
        found = self.connection(cpu, state)
        if found is None:
            return self.end(state, BAD_PARAMETER)
        if found.state != "up":
            state.set("STATUS", 0x7001)
            return
        new = found.receive(max(1, 1024 - len(found.rx)))
        if new is None:  # the client has left: said once, and the block listens again
            self.drop(state)
            return self.end(state, BY_PARTNER)
        found.rx += new
        if len(found.rx) < 8:
            state.set("STATUS", 0x7002)
            return
        transaction, protocol, length, unit = struct.unpack(">HHHB", found.rx[:7])
        if protocol or not 2 <= length <= 254:
            self.drop(state)
            return self.end(state, 0x8380)
        if len(found.rx) < 6 + length:
            state.set("STATUS", 0x7002)
            return
        request = bytes(found.rx[7:6 + length])
        del found.rx[:6 + length]
        answer, code = self.answer(cpu, state, request)
        if code:
            answer = bytes([request[0] | 0x80, code])
        try:
            found.send(struct.pack(">HHHB", transaction, 0, len(answer) + 1, unit) + answer)
        except OSError:
            self.drop(state)
            return self.end(state, BY_PARTNER)
        if code:  # a coil that is neither 0 nor FF00 is a wrong value, not a wrong length
            return self.end(state, OTHER_EXCEPTION if request[0] == 5 and code == 3 else EXCEPTIONS[code])
        state.set("NDR" if request[0] in (5, 6, 15, 16) else "DR", True)
        state.set("STATUS", 0)

    def answer(self, cpu, state, request):
        """(the answer's PDU, 0) or (None, the exception code)."""
        function = request[0]
        if function not in MOST or len(request) < 5:
            return None, 1
        first, count = struct.unpack(">HH", request[1:5])
        if function == 5:
            if count not in (0, 0xFF00):
                return None, 3
            if first >= BITS:
                return None, 2
            put_bits(cpu.outputs, first, 1, b"\x01" if count else b"\x00")
            return request[:5], 0
        if function == 6:
            size, read, write = self.held(cpu, state, "MB_HOLD_REG")
            if 2 * first + 2 > size:
                return None, 2
            data = bytearray(read(size))
            data[2 * first:2 * first + 2] = request[3:5]
            write(bytes(data))
            return request[:5], 0
        if not 1 <= count <= MOST[function]:
            return None, 3
        if function in (15, 16):
            wanted = (count + 7) // 8 if function == 15 else 2 * count
            if len(request) < 6 + wanted or request[5] != wanted:
                return None, 3
        if function in (1, 2, 15):
            if first + count > BITS:
                return None, 2
            if function == 15:
                put_bits(cpu.outputs, first, count, request[6:])
                return request[:5], 0
            data = bits_of(cpu.outputs if function == 1 else cpu.inputs, first, count)
        elif function == 4:
            if first + count > INPUT_WORDS:
                return None, 2
            data = bytes(cpu.inputs[2 * first:2 * (first + count)])
        else:
            size, read, write = self.held(cpu, state, "MB_HOLD_REG")
            if 2 * (first + count) > size:
                return None, 2
            held = bytearray(read(size))
            if function == 16:
                held[2 * first:2 * (first + count)] = request[6:6 + 2 * count]
                write(bytes(held))
                return request[:5], 0
            data = bytes(held[2 * first:2 * (first + count)])
        return bytes([function, len(data)]) + data, 0


class MB_CLIENT(_Modbus):
    name, types, places = "MB_CLIENT", ("MB_CLIENT",), ("MB_DATA_PTR",)
    members = {"REQ": ("Bool", False), "DISCONNECT": ("Bool", False), "MB_MODE": ("USInt", 0),
               "MB_DATA_ADDR": ("UDInt", 0), "MB_DATA_LEN": ("UInt", 0), "CONNECT": (VARIANT, None),
               "DONE": ("Bool", False), "BUSY": ("Bool", False), "ERROR": ("Bool", False), "STATUS": ("Word", 0x7000)}

    def run(self, cpu, state):
        cpu.realtime = True
        for name in ("DONE", "BUSY", "ERROR"):
            state.set(name, False)
        job = getattr(state, "job", None)
        if state.get("DISCONNECT"):
            state.job = None
            self.drop(state)
            state.set("STATUS", 0x7000)
            return
        if job is None:
            if not state.get("REQ"):
                state.set("STATUS", 0x7000)
                return
            job, problem = self.start(cpu, state)
            if problem:
                return self.end(state, problem)
            state.job = job
        found = self.connection(cpu, state)
        if found is None:
            return self.fail(state, BAD_PARAMETER)
        if found.state == "down":
            return self.fail(state, found.status)
        if time.monotonic() > job["until"]:
            return self.fail(state, NO_ANSWER)
        if found.state != "up":
            state.set("BUSY", True)
            state.set("STATUS", 0x7001)
            return
        if not job["sent"]:
            found.rx.clear()
            try:
                found.send(job["request"])
            except OSError:
                return self.fail(state, BY_PARTNER)
            job["sent"], job["until"] = True, time.monotonic() + TIMEOUT_S
        new = found.receive(max(1, 1024 - len(found.rx)))
        if new is None:
            return self.fail(state, BY_PARTNER)
        found.rx += new
        if len(found.rx) < 9 or len(found.rx) < 6 + struct.unpack(">H", found.rx[4:6])[0]:
            state.set("BUSY", True)
            state.set("STATUS", 0x7002)
            return
        length = struct.unpack(">H", found.rx[4:6])[0]
        answer = bytes(found.rx[7:6 + length])
        same = bytes(found.rx[:2]) == job["request"][:2] and answer[:1] and answer[0] & 0x7F == job["function"]
        del found.rx[:6 + length]
        if not same:
            return self.fail(state, 0x8380)
        if answer[0] & 0x80:
            state.job = None
            return self.end(state, EXCEPTIONS.get(answer[1], OTHER_EXCEPTION))
        if job["function"] <= 4:
            count = job["count"]
            wanted = (count + 7) // 8 if job["function"] <= 2 else 2 * count
            if len(answer) < 2 + wanted:
                return self.fail(state, 0x8380)
            size, read, write = self.held(cpu, state, "MB_DATA_PTR")
            held = bytearray(read(size))
            if job["function"] <= 2:
                put_bits(held, 0, count, answer[2:])
            else:
                held[:wanted] = answer[2:2 + wanted]
            write(bytes(held))
        state.job = None
        state.set("DONE", True)
        state.set("STATUS", 0)

    def start(self, cpu, state):
        """(the job, None) or (None, the STATUS that says why not)."""
        mode, count = state.get("MB_MODE"), state.get("MB_DATA_LEN")
        where = target_of(state.get("MB_DATA_ADDR"))
        if mode not in (0, 1, 2):
            return None, BAD_MODE
        if where is None or (mode and where[0] not in ("coil", "holding")):
            return None, BAD_ADDRESS
        table, first = where
        bits = table in ("coil", "input")
        function = READS[table] if not mode else (5 if bits else 6) if mode == 1 and count == 1 else 15 if bits else 16
        if not 1 <= count <= MOST[function]:
            return None, BAD_LENGTH
        size, read, _ = self.held(cpu, state, "MB_DATA_PTR")
        wanted = (count + 7) // 8 if bits else 2 * count
        if wanted > size:
            return None, BAD_LENGTH
        if not mode:
            pdu = struct.pack(">BHH", function, first, count)
        else:
            data = bytes(read(size))
            if function == 5:
                pdu = struct.pack(">BHH", 5, first, 0xFF00 if data[0] & 1 else 0)
            elif function == 6:
                pdu = struct.pack(">BH", 6, first) + data[:2]
            else:
                body = bits_of(data, 0, count) if bits else data[:wanted]
                pdu = struct.pack(">BHHB", function, first, count, len(body)) + body
        state.transaction = (getattr(state, "transaction", 0) + 1) & 0xFFFF
        request = struct.pack(">HHHB", state.transaction, 0, len(pdu) + 1, 1) + pdu
        return {"request": request, "function": function, "count": count, "sent": False,
                "until": time.monotonic() + CONNECT_S}, None

    def fail(self, state, status):
        state.job = None
        self.drop(state)
        self.end(state, status)


def install(registry: Registry):
    registry.add(MB_SERVER)
    registry.add(MB_CLIENT)
