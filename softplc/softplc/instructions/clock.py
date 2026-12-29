"""The CPU's clock and DTL: RD_SYS_T, RD_LOC_T, T_ADD, T_SUB, T_DIFF.
T_COMBINE, T_CONV and setting the clock are not here.

The clock starts at this machine's time when the CPU is made and goes on with the CPU's cycles, so in simulated
time it runs as fast as the program does. Local time is this machine's time zone. A DTL's resolution here is a
microsecond (an S7-1500's is a nanosecond)."""
from datetime import datetime, timedelta, timezone

from . import Function, Registry
from ..values import Array, Fault, Struct, Unsupported

MEMBERS = [("YEAR", "UInt", 1970), ("MONTH", "USInt", 1), ("DAY", "USInt", 1), ("WEEKDAY", "USInt", 5),
           ("HOUR", "USInt", 0), ("MINUTE", "USInt", 0), ("SECOND", "USInt", 0), ("NANOSECOND", "UDInt", 0)]


def is_dtl(value):
    return isinstance(value, Struct) and value.has("NANOSECOND") and value.has("WEEKDAY")


def moment(value, name):
    """A DTL as a datetime."""
    if not is_dtl(value):
        raise Unsupported(f"{name} of something other than a DTL")
    year, month, day, _, hour, minute, second, nano = (value.get(m) for m, _, _ in MEMBERS)
    try:
        return datetime(year, month, day, hour, minute, second, nano // 1000)
    except ValueError:
        raise Fault(f"{name}: {year}-{month}-{day} {hour}:{minute}:{second} is not a date and time") from None


def dtl(when):
    found = Struct("struct")
    values = (when.year, when.month, when.day, when.isoweekday() % 7 + 1,  # 1 is Sunday
              when.hour, when.minute, when.second, when.microsecond * 1000)
    for (name, type_, _), value in zip(MEMBERS, values):
        found.add(name, type_, value)
    return found


def _pair(args, name):
    given = list(args.get(None, [])) + [args[k] for k in ("IN1", "IN2") if k in args]
    if len(given) != 2:
        raise Unsupported(f"{name} needs IN1 and IN2")
    return given


class ReadClock(Function):
    """RD_SYS_T(#now) or RD_SYS_T(OUT => #now): 0, and the time in a DTL."""
    by_reference = True

    def __init__(self, name, local):
        self.name, self.local = name, local

    def call(self, cpu, args):
        place = args.get("OUT") or (args[None][0] if args.get(None) else None)
        if place is None:
            raise Unsupported(f"{self.name} without its output")
        if not is_dtl(place.get()):
            raise Unsupported(f"{self.name} into something other than a DTL")
        now = cpu.started_at + timedelta(milliseconds=cpu.now_ms)
        place.set(dtl(now.astimezone().replace(tzinfo=None) if self.local else now.replace(tzinfo=None)))
        return 0


class TimeSum(Function):
    """T_ADD, T_SUB: a DTL or a Time, and a Time."""

    def __init__(self, name, sign):
        self.name, self.sign = name, sign

    def call(self, cpu, args):
        first, span = _pair(args, self.name)
        if isinstance(first, Struct):
            return dtl(moment(first, self.name) + timedelta(milliseconds=self.sign * span))
        return first + self.sign * span


class TimeDifference(Function):
    """T_DIFF: IN1 - IN2 of two DTLs, a Time in ms."""
    name = "T_DIFF"

    def call(self, cpu, args):
        first, second = _pair(args, self.name)
        return int((moment(first, self.name) - moment(second, self.name)) / timedelta(milliseconds=1))


class Runtime(Function):
    """RUNTIME(#memory): the seconds since the last call with this memory. The clock here moves between cycles only."""
    name = "RUNTIME"
    by_reference = True

    def call(self, cpu, args):
        place = args.get("MEM") or (args[None][0] if args.get(None) else None)
        if place is None:
            raise Unsupported("RUNTIME without its memory")
        now = cpu.now_ms / 1000
        passed = now - place.get()
        place.set(now)
        return passed


class Bound(Function):
    """LOWER_BOUND, UPPER_BOUND of an array, for an Array[*] parameter."""
    by_reference = True

    def __init__(self, name, upper):
        self.name, self.upper = name, upper

    def call(self, cpu, args):
        places = list(args.get(None, [])) + [args[k] for k in ("ARR", "DIM") if k in args]
        found = places[0].get() if places else None
        for _ in range(int(places[1].get()) - 1 if len(places) > 1 else 0):
            found = found.items[0]
        if not isinstance(found, Array):
            raise Unsupported(f"{self.name} of something other than an array")
        return found.low + (len(found.items) - 1 if self.upper else 0)


def started_at():
    return datetime.now(timezone.utc)


def install(registry: Registry):
    registry.add_struct("DTL", [(name, type_) for name, type_, _ in MEMBERS])
    for name, _, start in MEMBERS:
        registry.structs["DTL"][1][name].init = ("lit", "Integer", start, (0, 0))
    for function in (ReadClock("RD_SYS_T", False), ReadClock("RD_LOC_T", True), TimeSum("T_ADD", 1),
                     TimeSum("T_SUB", -1), TimeDifference, Runtime, Bound("LOWER_BOUND", False),
                     Bound("UPPER_BOUND", True)):
        registry.add(function)
