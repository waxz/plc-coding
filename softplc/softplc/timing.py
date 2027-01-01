"""CPU types: how long the program would take on a real S7-1500, and what such a CPU refuses.

Python's own speed says nothing about a CPU's (it is slower per instruction, and differs from PC to PC). With a CPU
type chosen, the runner counts the operations it runs and charges each with the CPU's typical time. The simulated clock
moves on by that time when it is longer than the minimum cycle time, a cycle longer than the cycle monitoring time puts
the CPU in STOP, and data blocks that do not fit into the data work memory are refused.

The times are Siemens' "typ." processing times from the data sheets and manuals (bit, word, fixed point and floating
point operations). Siemens gives none for a block call, an array index or a system instruction: they are not charged
beyond the values they move. The result is therefore a LOWER BOUND of the cycle time, not a measurement.
"""
from dataclasses import dataclass

from .values import Fault

MAX_CYCLE_MS = 150  # TIA Portal's default "maximum cycle time"
KB, MB = 1024, 1024 * 1024


@dataclass(frozen=True)
class CpuType:
    name: str
    article: str
    bit_ns: float
    word_ns: float
    int_ns: float  # fixed point arithmetic
    real_ns: float  # floating point arithmetic
    data_bytes: int  # work memory for data


CPUS = {cpu.name: cpu for cpu in (
    CpuType("1511", "6ES7511-1AL03", 6, 7, 9, 37, 1536 * KB),
    CpuType("1511-AK", "6ES7511-1AK0x", 60, 72, 96, 384, 1 * MB),
    CpuType("1513", "6ES7513-1AM03", 25, 32, 42, 170, 2560 * KB),
    CpuType("1515", "6ES7515-2AM0x", 30, 36, 48, 192, 3 * MB),
    CpuType("1516", "6ES7516-3AN02", 10, 12, 16, 64, 5 * MB),
    CpuType("1518", "6ES7518-4AX00", 1, 2, 2, 6, 20 * MB),
)}


def cpu_type(chosen):
    """A CpuType from its name, or from {"bit_ns", "word_ns", "int_ns", "real_ns", "data_bytes"} of your own."""
    if isinstance(chosen, CpuType) or chosen is None:
        return chosen
    if isinstance(chosen, dict):
        try:
            return CpuType(str(chosen.get("name", "own")), "", *(float(chosen[k]) for k in ("bit_ns", "word_ns", "int_ns", "real_ns")),
                           int(chosen.get("data_bytes", 20 * MB)))
        except KeyError as error:
            raise ValueError(f"a CPU type of your own needs {error.args[0]}") from None
    found = CPUS.get(str(chosen).upper().removeprefix("CPU").strip())
    if found is None:
        raise ValueError(f"no CPU type {chosen}: {', '.join(CPUS)}")
    return found


class Meter:
    """The time of the running cycle. The interpreter charges it; past the limit the CPU faults."""

    def __init__(self, type_, max_cycle_ms=MAX_CYCLE_MS):
        self.type, self.max_cycle_ms = type_, max_cycle_ms
        self.ns, self.limit = 0.0, float("inf")

    def begin(self):
        self.ns, self.limit = 0.0, self.max_cycle_ms * 1e6

    def end(self):
        self.limit = float("inf")  # the startup OBs have no cycle monitoring
        return self.ns / 1e6

    def _add(self, ns):
        self.ns += ns
        if self.ns > self.limit:
            raise Fault(f"cycle time exceeded: more than {self.max_cycle_ms} ms on a CPU {self.type.name} (the cycle monitoring time)")

    def waited(self, microseconds):  # WAIT
        self._add(microseconds * 1000)

    def arithmetic(self, value, logic=False):
        """An operation with this as an operand. logic: AND, OR, XOR, NOT."""
        kind = type(value)
        self._add(self.type.bit_ns if kind is bool else self.type.real_ns if kind is float
                  else self.type.word_ns if logic else self.type.int_ns)

    def moved(self, value, count=1):
        self._add((self.type.bit_ns if type(value) is bool else self.type.word_ns) * count)
