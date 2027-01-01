"""The standard instructions of an S7-1500 that a first test needs: math and selection, conversions,
IEC timers and counters, edge detection. Semantics from the TIA help; what differs is said where it
is known. Everything else is refused by name (see the registry)."""
import math
import re
import struct

from . import Block, Function, Registry
from ..values import INTEGERS, MILLISECONDS, NANOSECONDS, Fault, Unsupported, coerce, copied


def _values(args, *names):
    """Positional or named (IN1, IN2, ...) arguments, in order."""
    found = list(args.get(None, []))
    for name in names:
        if name in args:
            found.append(args[name])
    return found


def _numbered(args, prefix="IN"):
    found = list(args.get(None, []))
    numbered = sorted((int(k[len(prefix):]), v) for k, v in args.items()
                      if k and k.startswith(prefix) and k[len(prefix):].isdigit())
    return found + [v for _, v in numbered]


class _Simple(Function):
    def __init__(self, name, run, *names):
        self.name, self.run, self.names = name, run, names

    def call(self, cpu, args):
        return self.run(args)


def _need(values, n, name):
    if len(values) < n:
        raise Unsupported(f"{name} needs {n} inputs")
    return values


def _limit(args):
    low, value, high = args.get("MN"), args.get("IN"), args.get("MX")
    if None in (low, value, high):
        low, value, high = _need(list(args.get(None, [])), 3, "LIMIT")[:3]
    return max(low, min(value, high))


def _sel(args):
    g, a, b = (args.get("G"), args.get("IN0"), args.get("IN1"))
    if g is None:
        g, a, b = _need(list(args.get(None, [])), 3, "SEL")[:3]
    return b if g else a


def _one(args, name):
    values = _values(args, "IN")
    return _need(values, 1, name)[0]


def _round(value):  # TIA ROUND: to the nearest, a half to the even number (10.5 -> 10, 11.5 -> 12)
    return int(round(value))


def _norm(args):
    low, value, high = args.get("MIN"), args.get("VALUE"), args.get("MAX")
    return (value - low) / (high - low) if high != low else 0.0


def _scale(args):
    low, value, high = args.get("MIN"), args.get("VALUE"), args.get("MAX")
    return value * (high - low) + low


def _encoded(value):  # ENCO: the number of the lowest bit that is set, 0 when none is
    value = int(value) & 0xFFFFFFFFFFFFFFFF
    return (value & -value).bit_length() - 1 if value else 0


def _stp(args):
    raise Fault("STP: the program put the CPU in STOP")


FUNCTIONS = [
    _Simple("MIN", lambda a: min(_need(_numbered(a), 2, "MIN"))),
    _Simple("MAX", lambda a: max(_need(_numbered(a), 2, "MAX"))),
    _Simple("LIMIT", _limit),
    _Simple("SEL", _sel),
    _Simple("ABS", lambda a: abs(_one(a, "ABS"))),
    _Simple("SQR", lambda a: _one(a, "SQR") ** 2),
    _Simple("SQRT", lambda a: math.sqrt(_one(a, "SQRT"))),
    _Simple("EXP", lambda a: math.exp(_one(a, "EXP"))),
    _Simple("LN", lambda a: math.log(_one(a, "LN"))),
    _Simple("SIN", lambda a: math.sin(_one(a, "SIN"))),
    _Simple("COS", lambda a: math.cos(_one(a, "COS"))),
    _Simple("TAN", lambda a: math.tan(_one(a, "TAN"))),
    _Simple("TRUNC", lambda a: int(_one(a, "TRUNC"))),
    _Simple("ROUND", lambda a: _round(_one(a, "ROUND"))),
    _Simple("CEIL", lambda a: math.ceil(_one(a, "CEIL"))),
    _Simple("FLOOR", lambda a: math.floor(_one(a, "FLOOR"))),
    _Simple("ASIN", lambda a: math.asin(_one(a, "ASIN"))),
    _Simple("ACOS", lambda a: math.acos(_one(a, "ACOS"))),
    _Simple("ATAN", lambda a: math.atan(_one(a, "ATAN"))),
    _Simple("FRAC", lambda a: _one(a, "FRAC") - math.trunc(_one(a, "FRAC"))),
    _Simple("DECO", lambda a: 1 << (int(_one(a, "DECO")) % 32)),
    _Simple("ENCO", lambda a: _encoded(_one(a, "ENCO"))),
    _Simple("STP", _stp),
    _Simple("NORM_X", _norm),
    _Simple("SCALE_X", _scale),
    _Simple("MOVE", lambda a: _one(a, "MOVE")),
]


# a bit string and a floating-point number of the same size: the bits are copied, the number is not converted
BIT_COPIES = {("DWord", "Real"): (">I", ">f"), ("Real", "DWord"): (">f", ">I"),
              ("LWord", "LReal"): (">Q", ">d"), ("LReal", "LWord"): (">d", ">Q")}


NANO = 1_000_000  # nanoseconds in a millisecond


def _whole_ms(nanoseconds):
    """Toward zero, as the C++ program does."""
    return nanoseconds // NANO if nanoseconds >= 0 else -(-nanoseconds // NANO)


class Convert(Function):
    """X_TO_Y: the value as type Y (Real -> integer rounds, as TIA's conversion does; DWord <-> Real and
    LWord <-> LReal copy the bits)."""

    def __init__(self, source, target):
        self.name, self.source, self.target = f"{source}_TO_{target}", source, target

    def call(self, cpu, args):
        value = _one(args, self.name)
        if isinstance(value, str) and self.target not in ("Char", "WChar"):
            value = ord(value[:1] or "\0")
        elif self.target in ("Char", "WChar") and not isinstance(value, str):
            return chr(int(value) & (0xFF if self.target == "Char" else 0xFFFF))
        # an LTime, LTOD or LDT counts nanoseconds on a CPU, and milliseconds in here: its number says the nanoseconds
        if self.source in NANOSECONDS and self.target not in MILLISECONDS:
            value = int(value) * NANO
        elif self.target in NANOSECONDS and self.source not in MILLISECONDS:
            value = _whole_ms(int(value))
        copy = BIT_COPIES.get((self.source, self.target))
        if copy:
            return struct.unpack(copy[1], struct.pack(copy[0], coerce(value, self.source)))[0]
        if cpu.sanitizer:
            cpu.sanitizer.converted(value, self.source, self.target)
        if self.target in INTEGERS and isinstance(value, float):
            value = _round(value) if math.isfinite(value) else 0
        return coerce(value, self.target)


class Shift(Function):
    """SHL, SHR, ROL, ROR: within the width of IN's data type."""
    by_reference = True

    def __init__(self, name):
        self.name = name

    def call(self, cpu, args):
        source = args.get("IN") or (args[None][0] if args.get(None) else None)
        count = args.get("N") or (args[None][1] if len(args.get(None, [])) > 1 else None)
        if source is None or count is None:
            raise Unsupported(f"{self.name} needs IN and N")
        value, n = source.get(), int(count.get())
        kind = source.type if isinstance(source.type, str) else None
        bits = INTEGERS.get(kind, (32, False))[0] if kind else 32
        mask = (1 << bits) - 1
        value &= mask
        if self.name == "SHL":
            result = (value << n) & mask if n < bits else 0
        elif self.name == "SHR":
            result = value >> n if n < bits else 0
        elif self.name == "ROL":
            n %= bits
            result = ((value << n) | (value >> (bits - n))) & mask
        else:
            n %= bits
            result = ((value >> n) | (value << (bits - n))) & mask
        return coerce(result, kind) if kind else result


class Demux(Function):
    """DEMUX(K, IN, OUT0 =>, OUT1 =>, ..., OUTELSE =>): IN into output number K; the others keep their values."""
    name, by_reference = "DEMUX", True

    def call(self, cpu, args):
        if "K" not in args or "IN" not in args:
            raise Unsupported("DEMUX needs K, IN and its outputs")
        target = args.get(f"OUT{int(args['K'].get())}") or args.get("OUTELSE")
        if target:
            target.set(args["IN"].get())


class Timer(Function):
    """RESET_TIMER(timer) and PRESET_TIMER(PT, timer): on the instance of an IEC timer."""
    by_reference = True

    def __init__(self, name):
        self.name = name

    def call(self, cpu, args):
        given = list(args.get(None, []))
        timer = args.get("TIMER") or (given[-1] if given else None)
        state = timer.get() if timer else None
        if state is None or not hasattr(state, "has") or not state.has("PT"):
            raise Unsupported(f"{self.name} needs the instance of an IEC timer")
        if self.name == "PRESET_TIMER":
            preset = args.get("PT") or (given[0] if len(given) > 1 else None)
            if preset is None:
                raise Unsupported("PRESET_TIMER needs PT and the timer")
            state.set("PT", preset.get())
            return
        for member, start in (("_START", -1), ("_SUM", 0), ("ET", 0), ("Q", False)):
            if state.has(member):
                state.set(member, start)


class CountOfElements(Function):
    name, names, by_reference = "COUNTOFELEMENTS", (), True

    def call(self, cpu, args):
        given = list(args.get(None, [])) or list(args.values())[1:]
        found = given[0].get() if given else None
        if not hasattr(found, "items"):
            raise Unsupported("CountOfElements of something other than an array")
        count = 1
        while hasattr(found, "items"):
            count *= len(found.items)
            found = found.items[0] if found.items else None
        return count


class Memory(Function):
    """PEEK, PEEK_WORD, ..., POKE, POKE_BOOL, POKE_BLK on I, Q, M and data blocks with standard access."""
    by_reference = True
    PARAMETERS = {"PEEK": ("AREA", "DBNUMBER", "BYTEOFFSET"), "PEEK_WORD": ("AREA", "DBNUMBER", "BYTEOFFSET"),
                  "PEEK_DWORD": ("AREA", "DBNUMBER", "BYTEOFFSET"), "PEEK_LWORD": ("AREA", "DBNUMBER", "BYTEOFFSET"),
                  "PEEK_BOOL": ("AREA", "DBNUMBER", "BYTEOFFSET", "BITOFFSET"),
                  "POKE": ("AREA", "DBNUMBER", "BYTEOFFSET", "VALUE"),
                  "POKE_BOOL": ("AREA", "DBNUMBER", "BYTEOFFSET", "BITOFFSET", "VALUE"),
                  "POKE_BLK": ("AREA_SRC", "DBNUMBER_SRC", "BYTEOFFSET_SRC", "AREA_DEST", "DBNUMBER_DEST",
                               "BYTEOFFSET_DEST", "COUNT")}
    WIDTH = {"PEEK": 1, "PEEK_WORD": 2, "PEEK_DWORD": 4, "PEEK_LWORD": 8}

    def __init__(self, name):
        self.name = name

    def call(self, cpu, args):
        from ..memory import read_bytes, write_bytes
        wanted = self.PARAMETERS[self.name]
        given = list(args.get(None, [])) or [args.get(n) for n in wanted]
        if len(given) != len(wanted) or None in given:
            raise Unsupported(f"{self.name} needs {', '.join(wanted)}")
        if self.name == "POKE_BLK":
            area, number, start, to_area, to_number, to, count = (int(p.get()) for p in given)
            write_bytes(cpu, to_area, to_number, to, read_bytes(cpu, area, number, start, count))
            return None
        area, number, start = (int(p.get()) for p in given[:3])
        if self.name in self.WIDTH:
            return int.from_bytes(read_bytes(cpu, area, number, start, self.WIDTH[self.name]), "big")
        if self.name == "POKE":
            bits = INTEGERS.get(given[3].type if isinstance(given[3].type, str) else "", (0,))[0]
            if not bits:
                raise Unsupported("POKE: give VALUE a data type (a variable, or B#16#.., W#16#.., DW#16#..)")
            value = int(given[3].get()) & ((1 << bits) - 1)
            write_bytes(cpu, area, number, start, value.to_bytes(bits // 8, "big"))
            return None
        bit = int(given[3].get())
        if not 0 <= bit < 8:
            raise Fault(f"{self.name}: bit {bit} is not 0..7")
        held = read_bytes(cpu, area, number, start, 1)[0]
        if self.name == "PEEK_BOOL":
            return bool(held >> bit & 1)
        held = held | 1 << bit if given[4].get() else held & ~(1 << bit) & 0xFF
        write_bytes(cpu, area, number, start, bytes([held]))


class Mux(Function):
    """MUX(K, IN0, IN1, ..., INELSE): input number K, or INELSE."""
    name = "MUX"

    def call(self, cpu, args):
        if "K" not in args or "INELSE" not in args:
            raise Unsupported("MUX needs K, IN0, ... and INELSE")
        return args.get(f"IN{args['K']}", args["INELSE"])


class Swap(Function):
    """SWAP: the bytes of a Word, DWord or LWord the other way round."""
    name, by_reference = "SWAP", True

    def call(self, cpu, args):
        source = args.get("IN") or (args[None][0] if args.get(None) else None)
        bits = INTEGERS.get(source.type if source is not None else None, (0,))[0]
        if bits < 16:
            raise Unsupported("SWAP of something else than a Word, DWord or LWord")
        value = int(source.get()) & ((1 << bits) - 1)
        return coerce(int.from_bytes(value.to_bytes(bits // 8, "little"), "big"), source.type)


class BlockMove(Function):
    """MOVE_BLK/UMOVE_BLK(IN := a[i], COUNT := n, OUT => b[j]); FILL_BLK/UFILL_BLK(IN := value, ...)."""
    by_reference = True

    def __init__(self, name):
        self.name = name

    def call(self, cpu, args):
        source, count, target = args.get("IN"), args.get("COUNT"), args.get("OUT")
        if not (source and count and target):
            raise Unsupported(f"{self.name} needs IN, COUNT and OUT")
        n = int(count.get())
        if not hasattr(target, "array") or ("FILL" not in self.name and not hasattr(source, "array")):
            raise Unsupported(f"{self.name}: an element of an array is expected")
        if "FILL" in self.name:
            values = [source.get()] * max(0, n)
        else:
            values = [source.array.get(source.index + k) for k in range(n)]  # all first: the two may overlap
        for k, value in enumerate(values):
            target.array.set(target.index + k, copied(value))


class Serialize(Function):
    """Serialize(SRC_VARIABLE, DEST_ARRAY, POS): the variable in S7's standard layout into an Array of Byte
    from POS; POS then points after it. RET_VAL 0, or 16#80B0-ish errors (as negative Int)."""
    name, by_reference = "Serialize", True

    def call(self, cpu, args):
        from ..layout import write
        source, array, pos = args.get("SRC_VARIABLE"), args.get("DEST_ARRAY"), args.get("POS")
        if not (source and array and pos):
            raise Unsupported("Serialize needs SRC_VARIABLE, DEST_ARRAY and POS")
        target = array.get()
        if not hasattr(target, "items"):
            raise Fault("Serialize: DEST_ARRAY is not an array")
        try:
            items = target.items
            end = write(source.get(), source.type, items, int(pos.get()))
            if target.items is not items:  # a view of I, Q or M (areas.py) gives a copy of its bytes
                for n, value in enumerate(items):
                    target.set(target.low + n, value)
        except Fault:
            if cpu.sanitizer:
                cpu.sanitizer.report("buffer", f"Serialize: the variable does not fit in {len(target.items)} bytes from "
                                               f"POS {pos.get()}: nothing is written")
            return coerce(0x80B4, "Int")  # the array is too small (TIA: 16#80B4 in RET_VAL)
        pos.set(end)
        return 0


class Deserialize(Function):
    """Deserialize(SRC_ARRAY, DEST_VARIABLE, POS): the reverse of Serialize."""
    name, by_reference = "Deserialize", True

    def call(self, cpu, args):
        from ..layout import read
        array, target, pos = args.get("SRC_ARRAY"), args.get("DEST_VARIABLE"), args.get("POS")
        if not (array and target and pos):
            raise Unsupported("Deserialize needs SRC_ARRAY, DEST_VARIABLE and POS")
        source = array.get()
        if not hasattr(source, "items"):
            raise Fault("Deserialize: SRC_ARRAY is not an array")
        current = target.get()
        try:
            found, end = read(source.items, int(pos.get()), current, target.type)
        except Fault:
            return coerce(0x80B4, "Int")
        if found is not current:
            target.set(found)
        pos.set(end)
        return 0


TYPES = "Bool Byte Word DWord LWord SInt Int DInt LInt USInt UInt UDInt ULInt Real LReal Time LTime".split()
BY_UPPER = {t.upper(): t for t in TYPES}
BY_UPPER.update(CHAR="Char", WCHAR="WChar", DATE="Date", TOD="Time_Of_Day", TIME_OF_DAY="Time_Of_Day",
                LTOD="LTime_Of_Day", LTIME_OF_DAY="LTime_Of_Day", LDT="LDT")


def _conversion(name):
    found = re.fullmatch(r"([A-Z_]+?)_TO_([A-Z_]+)", name.upper())
    if found and found[1] in BY_UPPER and found[2] in BY_UPPER:
        if "LDT" in found.groups() and not {BY_UPPER[found[1]], BY_UPPER[found[2]]} <= {"LDT", "LInt", "ULInt", "LWord"}:
            return None  # LDT_TO_DATE and the like take a part of it: not modelled
        return Convert(BY_UPPER[found[1]], BY_UPPER[found[2]])
    return None


# ---- IEC timers (S7-1500: the instance updates when called) ----
class _Timer(Block):
    members = {"IN": ("Bool", False), "PT": ("Time", 0), "Q": ("Bool", False), "ET": ("Time", 0),
               "_START": ("LTime", -1), "_IN": ("Bool", False)}

    def run(self, cpu, state):
        raise NotImplementedError


class TON(_Timer):
    name, types = "TON", ("TON", "TON_TIME", "TON_LTIME", "IEC_TIMER", "IEC_LTIMER")

    def run(self, cpu, state):
        now, go = cpu.now_ms, state.get("IN")
        if not go:
            state.set("_START", -1)
            state.set("Q", False)
            state.set("ET", 0)
        else:
            if state.get("_START") < 0:
                state.set("_START", now)
            elapsed = now - state.get("_START")
            state.set("ET", min(elapsed, state.get("PT")))
            state.set("Q", elapsed >= state.get("PT"))
        state.set("_IN", go)


class TOF(_Timer):
    name, types = "TOF", ("TOF", "TOF_TIME", "TOF_LTIME")

    def run(self, cpu, state):
        now, go = cpu.now_ms, state.get("IN")
        if go:
            state.set("_START", -1)
            state.set("Q", True)
            state.set("ET", 0)
        elif state.get("Q"):
            if state.get("_START") < 0:
                state.set("_START", now)
            elapsed = now - state.get("_START")
            state.set("ET", min(elapsed, state.get("PT")))
            if elapsed >= state.get("PT"):
                state.set("Q", False)
        state.set("_IN", go)


class TP(_Timer):
    name, types = "TP", ("TP", "TP_TIME", "TP_LTIME")

    def run(self, cpu, state):
        now, go = cpu.now_ms, state.get("IN")
        if go and not state.get("_IN") and not state.get("Q"):
            state.set("_START", now)
            state.set("Q", True)
        if state.get("Q"):
            elapsed = now - state.get("_START")
            state.set("ET", min(elapsed, state.get("PT")))
            if elapsed >= state.get("PT"):
                state.set("Q", False)
        elif not go:
            state.set("ET", 0)
        state.set("_IN", go)


class TONR(Block):
    """Adds up the time IN was TRUE; Q and the sum stay until R."""
    name, types = "TONR", ("TONR", "TONR_TIME", "TONR_LTIME")
    members = {"IN": ("Bool", False), "R": ("Bool", False), "PT": ("Time", 0), "Q": ("Bool", False),
               "ET": ("Time", 0), "_START": ("LTime", -1), "_SUM": ("LTime", 0)}

    def run(self, cpu, state):
        now = cpu.now_ms
        if state.get("R"):
            for member, value in (("_START", -1), ("_SUM", 0), ("ET", 0), ("Q", False)):
                state.set(member, value)
            return
        total = state.get("_SUM")
        if state.get("IN"):
            if state.get("_START") < 0:
                state.set("_START", now)
            total += now - state.get("_START")
            state.set("Q", total >= state.get("PT"))
        elif state.get("_START") >= 0:
            total += now - state.get("_START")
            state.set("_SUM", total)
            state.set("_START", -1)
        state.set("ET", min(total, state.get("PT")))


class CTUD(Block):
    name, types = "CTUD", ("CTUD", "CTUD_INT", "CTUD_DINT")
    members = {"CU": ("Bool", False), "CD": ("Bool", False), "R": ("Bool", False), "LD": ("Bool", False),
               "PV": ("Int", 0), "QU": ("Bool", False), "QD": ("Bool", False), "CV": ("Int", 0),
               "_CU": ("Bool", False), "_CD": ("Bool", False)}

    def run(self, cpu, state):
        up = state.get("CU") and not state.get("_CU")
        down = state.get("CD") and not state.get("_CD")
        value = state.get("CV")
        if state.get("R"):
            state.set("CV", 0)
        elif state.get("LD"):
            state.set("CV", state.get("PV"))
        elif up and not down and value < 32767:
            state.set("CV", value + 1)
        elif down and not up and value > -32768:
            state.set("CV", value - 1)
        state.set("_CU", state.get("CU"))
        state.set("_CD", state.get("CD"))
        state.set("QU", state.get("CV") >= state.get("PV"))
        state.set("QD", state.get("CV") <= 0)


class CTU(Block):
    name, types = "CTU", ("CTU", "CTU_INT", "CTU_DINT", "CTU_UDINT", "CTU_SINT", "CTU_USINT", "CTU_UINT", "IEC_COUNTER")
    members = {"CU": ("Bool", False), "R": ("Bool", False), "PV": ("Int", 0), "Q": ("Bool", False),
               "CV": ("Int", 0), "_CU": ("Bool", False)}

    def run(self, cpu, state):
        if state.get("R"):
            state.set("CV", 0)
        elif state.get("CU") and not state.get("_CU") and state.get("CV") < 32767:
            state.set("CV", state.get("CV") + 1)
        state.set("_CU", state.get("CU"))
        state.set("Q", state.get("CV") >= state.get("PV"))


class CTD(Block):
    name, types = "CTD", ("CTD", "CTD_INT", "CTD_DINT")
    members = {"CD": ("Bool", False), "LD": ("Bool", False), "PV": ("Int", 0), "Q": ("Bool", False),
               "CV": ("Int", 0), "_CD": ("Bool", False)}

    def run(self, cpu, state):
        if state.get("LD"):
            state.set("CV", state.get("PV"))
        elif state.get("CD") and not state.get("_CD") and state.get("CV") > -32768:
            state.set("CV", state.get("CV") - 1)
        state.set("_CD", state.get("CD"))
        state.set("Q", state.get("CV") <= 0)


class R_TRIG(Block):
    name, types = "R_TRIG", ("R_TRIG",)
    members = {"CLK": ("Bool", False), "Q": ("Bool", False), "_M": ("Bool", False)}

    def run(self, cpu, state):
        clk = state.get("CLK")
        state.set("Q", clk and not state.get("_M"))
        state.set("_M", clk)


class F_TRIG(Block):
    name, types = "F_TRIG", ("F_TRIG",)
    members = {"CLK": ("Bool", False), "Q": ("Bool", False), "_M": ("Bool", True)}

    def run(self, cpu, state):
        clk = state.get("CLK")
        state.set("Q", not clk and state.get("_M"))
        state.set("_M", clk)


def _text(name, *parameters):
    """The arguments of a string instruction, by position or name."""
    def read(args):
        found = list(args.get(None, [])) + [args[p] for p in parameters if p in args]
        return _need(found, len(parameters), name)
    return read


def _strings():
    """LEN, LEFT, RIGHT, MID, FIND, CONCAT: positions count from 1, and FIND gives 0 for nothing found."""
    size, left, right, mid, find = (_text("LEN", "IN"), _text("LEFT", "IN", "L"), _text("RIGHT", "IN", "L"),
                                    _text("MID", "IN", "L", "P"), _text("FIND", "IN1", "IN2"))

    def middle(args):
        text, length, first = mid(args)
        return text[max(first - 1, 0):max(first - 1, 0) + max(length, 0)]

    def last(args):
        text, length = right(args)
        return text[-length:] if length > 0 else ""
    delete, insert, replace = (_text("DELETE", "IN", "L", "P"), _text("INSERT", "IN1", "IN2", "P"),
                               _text("REPLACE", "IN1", "IN2", "L", "P"))

    def deleted(args):
        text, length, first = delete(args)
        return text if first < 1 or length <= 0 else text[:first - 1] + text[first - 1 + length:]

    def inserted(args):
        text, what, after = insert(args)
        return text[:max(after, 0)] + what + text[max(after, 0):]

    def replaced(args):
        text, what, length, first = replace(args)
        return text if first < 1 else text[:first - 1] + what + text[first - 1 + max(length, 0):]
    return [_Simple("DELETE", deleted), _Simple("INSERT", inserted), _Simple("REPLACE", replaced),
            _Simple("LEN", lambda a: len(size(a)[0])), _Simple("LEFT", lambda a: left(a)[0][:max(left(a)[1], 0)]),
            _Simple("RIGHT", last), _Simple("MID", middle), _Simple("FIND", lambda a: find(a)[0].find(find(a)[1]) + 1),
            _Simple("CONCAT", lambda a: "".join(_numbered(a)))]


class CharsToString(Function):
    """Chars_TO_Strg: Cnt characters (0: all) of an array of Byte or Char, from pChars, into a String."""
    name = "CHARS_TO_STRG"
    by_reference = True

    def call(self, cpu, args):
        items = args["CHARS"].get().items
        first, count = int(args["PCHARS"].get()), int(args["CNT"].get()) or len(items)
        if first < 0 or first + count > len(items):
            raise Fault("Chars_TO_Strg: outside the array")
        text = "".join(c if isinstance(c, str) else chr(c) for c in items[first:first + count])
        args["STRG"].set(text.split("\0")[0])


class StringToChars(Function):
    """Strg_TO_Chars: a String's characters into an array of Byte or Char, from pChars; Cnt says how many."""
    name = "STRG_TO_CHARS"
    by_reference = True

    def call(self, cpu, args):
        array, first, text = args["CHARS"].get(), int(args["PCHARS"].get()), args["STRG"].get()
        if first < 0 or first + len(text) > len(array.items):
            raise Fault("Strg_TO_Chars: outside the array")
        for n, c in enumerate(text):
            array.set(array.low + first + n, c if array.element == "Char" else ord(c) & 0xFF)
        if "CNT" in args:
            args["CNT"].set(len(text))


def install(registry: Registry):
    for function in FUNCTIONS:
        registry.add(function)
    for name in ("SHL", "SHR", "ROL", "ROR"):
        registry.add(Shift(name))
    registry.add(Serialize)
    registry.add(Deserialize)
    for function in _strings():
        registry.add(function)
    registry.add(CharsToString)
    registry.add(StringToChars)
    registry.add(Mux)
    for name in Memory.PARAMETERS:
        registry.add(Memory(name))
    registry.add(Demux)
    registry.add(CountOfElements)
    registry.add(Timer("RESET_TIMER"))
    registry.add(Timer("PRESET_TIMER"))
    registry.add(Swap)
    for name in ("MOVE_BLK", "UMOVE_BLK", "FILL_BLK", "UFILL_BLK"):
        registry.add(BlockMove(name))
    for block in (TON, TOF, TP, TONR, CTU, CTD, CTUD, R_TRIG, F_TRIG):
        registry.add(block)
    if _conversion not in Registry.patterns:
        Registry.patterns.append(_conversion)
