"""The CPU's clock and DTL: RD_SYS_T, RD_LOC_T, WR_SYS_T, WR_LOC_T, T_ADD, T_SUB, T_DIFF, CONCAT_DATE_TOD,
SET_TIMEZONE. T_CONV is written in SCL by its data types (TIME_TO_DINT). WR_SYS_T and WR_LOC_T set this CPU's clock only,
not the machine's.

The clock starts at this machine's time when the CPU is made and goes on with the CPU's cycles, so in simulated
time it runs as fast as the program does. Local time is this machine's time zone until the
program calls SET_TIMEZONE, which holds until the simulation is started anew. A DTL's resolution here is a
microsecond (an S7-1500's is a nanosecond)."""
from datetime import datetime, timedelta, timezone

from . import Block, Function, Registry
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


def written(value):
    """The value of a DTL# literal (sclang.parser.Moment) as a DTL."""
    found = Struct("struct")
    for (name, type_, _), part in zip(MEMBERS, value):
        found.add(name, type_, part)
    return found


class Part(Function):
    """DTL_TO_DATE, DTL_TO_TOD: the day, or the time of it."""

    def __init__(self, name, day):
        self.name, self.day = name, day

    def call(self, cpu, args):
        given = args.get("IN", args[None][0] if args.get(None) else None)
        passed = moment(given, self.name) - datetime(1990, 1, 1)
        return passed.days if self.day else passed.seconds * 1000 + passed.microseconds // 1000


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
        if self.local:
            now = cpu.zone.local(now.replace(tzinfo=None)) if cpu.zone else now.astimezone()
        place.set(dtl(now.replace(tzinfo=None)))
        return 0


class SetClock(Function):
    """WR_SYS_T(IN := #time), WR_LOC_T: the CPU's clock shows this time from now on."""

    def __init__(self, name, local):
        self.name, self.local = name, local

    def call(self, cpu, args):
        given = args.get("IN", args[None][0] if args.get(None) else None)
        if given is None or "LOCTIME" in args and self.name != "WR_LOC_T":
            raise Unsupported(f"{self.name} without IN")
        when = moment(given, self.name)
        if self.local and cpu.zone:
            when = cpu.zone.system(when).replace(tzinfo=timezone.utc)
        else:
            when = when.astimezone(timezone.utc) if self.local else when.replace(tzinfo=timezone.utc)
        cpu.started_at = when - timedelta(milliseconds=cpu.now_ms)
        return 0


RULES = [("Bias", "Int"), ("DaylightBias", "Int"), *((f"{change}Start{part}", "USInt") for change in ("Daylight", "Standard")
                                                    for part in ("Month", "Week", "Weekday", "Hour", "Minute")), ("TimeZoneName", "String")]
LIMITS = {"Month": (1, 12), "Week": (1, 5), "Weekday": (1, 7), "Hour": (0, 23), "Minute": (0, 59)}


class Zone:
    """The rules of a TimeTransformationRule. Daylight saving time begins at a time of standard time and ends at one of
    daylight saving time; in the south it ends earlier in the year than it begins."""

    def __init__(self, rule):
        read = lambda name: int(rule.get(name))  # noqa: E731
        self.bias, self.saving = timedelta(minutes=read("Bias")), timedelta(minutes=read("DaylightBias"))
        self.changes = [[read(f"{change}Start{part}") for part in LIMITS] for change in ("Daylight", "Standard")]
        good = abs(read("Bias")) <= 1439 and 0 <= read("DaylightBias") <= 120
        if self.saving:
            good = good and all(low <= value <= high for change in self.changes for value, (low, high) in zip(change, LIMITS.values()))
        if not good:
            raise ValueError("TimeTransformationRule")

    @staticmethod
    def at(year, change):
        """The moment of a change: the week-th weekday of the month (1 is Sunday), 5 the last one."""
        month, week, weekday, hour, minute = change
        day = datetime(year, month, 1, hour, minute)
        day += timedelta(days=(weekday - 1 - day.isoweekday() % 7) % 7 + 7 * (week - 1))
        return day if day.month == month else day - timedelta(days=7)

    def local(self, utc):
        standard = utc + self.bias
        if not self.saving:
            return standard
        begin, end = (self.at(standard.year, change) for change in self.changes)
        began, ended = standard >= begin, standard + self.saving >= end
        daylight = began and not ended if begin < end else began or not ended
        return standard + self.saving if daylight else standard

    def system(self, local):
        """UTC. In the hour that there is twice: the first of the two."""
        early = local - self.bias - self.saving
        return early if self.local(early) == local else local - self.bias


class SetTimezone(Block):
    """SET_TIMEZONE: done at the call after the one with REQ's rising edge. 16#808F: rules that make no time zone."""
    name, types = "SET_TIMEZONE", ("SET_TIMEZONE",)
    members = {"REQ": ("Bool", False), "TIMEZONE": ("Variant", None), "DONE": ("Bool", False), "BUSY": ("Bool", False),
               "ERROR": ("Bool", False), "STATUS": ("Word", 0x7000), "_REQ": ("Bool", False)}

    def run(self, cpu, state):
        edge = state.get("REQ") and not state.get("_REQ")
        state.set("_REQ", state.get("REQ"))
        rule, busy, status = state.get("TIMEZONE"), state.get("BUSY"), 0x7000
        if not (isinstance(rule, Struct) and rule.has("DaylightBias")):
            raise Unsupported("SET_TIMEZONE's TimeZone other than a TimeTransformationRule")
        if busy:
            try:
                cpu.zone, status = Zone(rule), 0
            except ValueError:
                status = 0x808F
        elif edge:
            status = 0x7001
        state.set("BUSY", status == 0x7001)
        state.set("DONE", status == 0)
        state.set("ERROR", status == 0x808F)
        state.set("STATUS", status)


class Combine(Function):
    """CONCAT_DATE_TOD(IN1 := a Date, IN2 := a Time_Of_Day): the two as a DTL. T_COMBINE in TIA's instruction list."""
    name = "CONCAT_DATE_TOD"

    def call(self, cpu, args):
        date, time_of_day = _pair(args, self.name)
        return dtl(datetime(1990, 1, 1) + timedelta(days=date, milliseconds=time_of_day))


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
    registry.dtl = written
    registry.add_struct("DTL", [(name, type_) for name, type_, _ in MEMBERS])
    for name, _, start in MEMBERS:
        registry.structs["DTL"][1][name].init = ("lit", "Integer", start, (0, 0))
    registry.add_struct("TimeTransformationRule", RULES)
    registry.add(SetTimezone)
    for function in (ReadClock("RD_SYS_T", False), ReadClock("RD_LOC_T", True), TimeSum("T_ADD", 1),
                     TimeSum("T_SUB", -1), TimeDifference, Runtime,
                     SetClock("WR_SYS_T", False), SetClock("WR_LOC_T", True), Combine, Bound("LOWER_BOUND", False),
                     Bound("UPPER_BOUND", True), Part("DTL_TO_DATE", True), Part("DTL_TO_TOD", False),
                     Part("DTL_TO_TIME_OF_DAY", False)):
        registry.add(function)
