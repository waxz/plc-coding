"""The C++ backend as a running CPU: the program is compiled into a library (cpp.py), which runs the cycles; OPC UA,
S7 and test scripts reach it as they reach the interpreter's CPU.

    cpu = NativeCpu(program.load(folder))
    cpu.start()          # translated, compiled (kept in ~/.cache/softplc), startup OBs, then RUN

The CPU's tags stay what they are in Cpu: cpu.dbs and the %I, %Q, %M bytes. They mirror the library's memory: what a
client wrote goes in before a cycle, what the program changed comes out after it. One per process: the compiled
program's memory is the library's own.
"""
import ctypes
import struct

from . import cpp
from .cpu import Cpu
from .sanitizer import Sanitizer
from .values import Unsupported

SIZE = 65536
REALS = ("Real", "LReal")
UNSIGNED = ("ULInt", "LWord")
TEXTS = ("String", "Char", "WString", "WChar")


def _decode(type_, raw):
    if type_ == "Bool":
        return bool(raw)
    if type_ in REALS:
        return struct.unpack("<d", struct.pack("<q", raw))[0]
    return raw & 0xFFFFFFFFFFFFFFFF if type_ in UNSIGNED else raw


def _encode(type_, value):
    if type_ in REALS:
        return struct.unpack("<q", struct.pack("<d", float(value)))[0]
    raw = int(value) & 0xFFFFFFFFFFFFFFFF
    return raw - (1 << 64) if raw >> 63 else raw


class NativeCpu(Cpu):
    def __init__(self, program, extensions=(), cycle_ms=10, obs=None, cpu_type=None):
        if cpu_type:
            raise Unsupported("a CPU type needs the Python backend")
        super().__init__(program, extensions=extensions, cycle_ms=cycle_ms, obs=obs)
        self.library = None
        self.sanitizer = Sanitizer(self)  # holds the faults only: the compiled program makes no other checks

    def start(self):
        source, _ = cpp.library_source(self)
        self.library = library = cpp.load(source)
        self._build_dbs()
        self.schedule = self.obs()
        self.values = [(holder, key, type_) for _, holder, key, type_ in cpp.leaves_of(self.dbs)]
        self._raw, self._last = (ctypes.c_int64 * max(1, len(self.values)))(), [None] * len(self.values)
        self._seen = [holder.get(key) for holder, key, _ in self.values]
        self._areas = [((ctypes.c_uint8 * SIZE).from_buffer(data), library.sp_area(n))
                       for n, data in enumerate((self.inputs, self.outputs, self.memory))]
        library.sp_init()
        for mine, theirs in self._areas:
            ctypes.memmove(mine, theirs, SIZE)
        self.state, self.reason = "RUN", ""
        self._pull()
        return self

    def _push(self):
        for n, (holder, key, type_) in enumerate(self.values):
            value = holder.get(key)
            if value != self._seen[n]:
                if type_ in TEXTS:
                    raw = value.encode("latin-1", "replace")
                    self.library.sp_write(n, raw, len(raw))
                    self._last[n] = None
                else:
                    self.library.sp_set(n, _encode(type_, value))
                self._seen[n] = value
        for mine, theirs in self._areas:
            ctypes.memmove(theirs, mine, SIZE)

    def _pull(self):
        self.library.sp_get(self._raw)
        length = ctypes.c_int()
        for n, raw in enumerate(self._raw[:len(self.values)]):
            if self.values[n][2] in TEXTS:
                at = self.library.sp_read(n, ctypes.byref(length))
                raw = ctypes.string_at(at, length.value)
                if raw != self._last[n]:
                    holder, key, _ = self.values[n]
                    holder.set(key, raw.decode("latin-1"))
                    self._seen[n], self._last[n] = holder.get(key), raw
            elif raw != self._last[n]:
                holder, key, type_ = self.values[n]
                holder.set(key, _decode(type_, raw))
                self._seen[n], self._last[n] = holder.get(key), raw
        for mine, theirs in self._areas:
            ctypes.memmove(mine, theirs, SIZE)
        why = self.library.sp_stopped()
        if why:
            why = why.decode("utf-8", "replace")
            block, _, line = self.library.sp_where().decode("utf-8", "replace").rpartition(":")
            report = cpp.fault_report(self, block, int(line), why, self.cycles)
            self.sanitizer.found[(report["kind"], block, report["line"], "")] = report
            self.fault = report
            self.stop(f"fault in {block}: {why}")

    def cycle(self):
        if self.state != "RUN":
            self.now_ms += self.cycle_ms
            return
        self._push()
        self.library.sp_cycle(self.now_ms)
        self._pull()
        self.cycles += 1
        self.now_ms += self.cycle_ms
        if self.library.sp_realtime():
            self.realtime = True
            self.wait_for_the_clock()

    def close(self):
        if self.library:
            self.library.sp_close()  # the compiled program's TCP connections
        super().close()

    def resume(self):
        self._last = [None] * len(self.values)
        self._push()
        self.state, self.reason, self.fault = "RUN", "", None
        self.library.sp_resume(self.now_ms)
        self._pull()
