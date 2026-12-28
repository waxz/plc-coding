"""The standard instructions of an S7-1500 that a first test needs: math and selection, conversions,
IEC timers and counters, edge detection. Semantics from the TIA help; what differs is said where it
is known. Everything else is refused by name (see the registry)."""
import math
import re
import struct

from . import Block, Function, Registry
from ..values import INTEGERS, Fault, Unsupported, coerce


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


def _round(value):  # TIA ROUND: to the nearest, halves away from zero
    return int(math.floor(abs(value) + 0.5)) * (1 if value >= 0 else -1)


def _norm(args):
    low, value, high = args.get("MIN"), args.get("VALUE"), args.get("MAX")
    return (value - low) / (high - low) if high != low else 0.0


def _scale(args):
    low, value, high = args.get("MIN"), args.get("VALUE"), args.get("MAX")
    return value * (high - low) + low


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
    _Simple("NORM_X", _norm),
    _Simple("SCALE_X", _scale),
    _Simple("MOVE", lambda a: _one(a, "MOVE")),
]


# a bit string and a floating-point number of the same size: the bits are copied, the number is not converted
BIT_COPIES = {("DWord", "Real"): (">I", ">f"), ("Real", "DWord"): (">f", ">I"),
              ("LWord", "LReal"): (">Q", ">d"), ("LReal", "LWord"): (">d", ">Q")}


class Convert(Function):
    """X_TO_Y: the value as type Y (Real -> integer rounds, as TIA's conversion does; DWord <-> Real and
    LWord <-> LReal copy the bits)."""

    def __init__(self, source, target):
        self.name, self.source, self.target = f"{source}_TO_{target}", source, target

    def call(self, cpu, args):
        value = _one(args, self.name)
        copy = BIT_COPIES.get((self.source, self.target))
        if copy:
            return struct.unpack(copy[1], struct.pack(copy[0], coerce(value, self.source)))[0]
        if self.target in INTEGERS and isinstance(value, float):
            value = _round(value)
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
            end = write(source.get(), source.type, target.items, int(pos.get()))
        except Fault:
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


def _conversion(name):
    found = re.fullmatch(r"([A-Z]+)_TO_([A-Z]+)", name.upper())
    if found and found[1] in BY_UPPER and found[2] in BY_UPPER:
        return Convert(BY_UPPER[found[1]], BY_UPPER[found[2]])
    return None


# ---- IEC timers (S7-1500: the instance updates when called) ----
class _Timer(Block):
    members = {"IN": ("Bool", False), "PT": ("Time", 0), "Q": ("Bool", False), "ET": ("Time", 0),
               "_START": ("LTime", -1), "_IN": ("Bool", False)}

    def run(self, cpu, state):
        raise NotImplementedError


class TON(_Timer):
    name, types = "TON", ("TON_TIME", "TON_LTIME", "IEC_TIMER", "IEC_LTIMER")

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
    name, types = "TOF", ("TOF_TIME", "TOF_LTIME")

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
    name, types = "TP", ("TP_TIME", "TP_LTIME")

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


class CTU(Block):
    name, types = "CTU", ("CTU_INT", "CTU_DINT", "CTU_UDINT", "CTU_SINT", "CTU_USINT", "CTU_UINT", "IEC_COUNTER")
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
    name, types = "CTD", ("CTD_INT", "CTD_DINT")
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


def install(registry: Registry):
    for function in FUNCTIONS:
        registry.add(function)
    for name in ("SHL", "SHR", "ROL", "ROR"):
        registry.add(Shift(name))
    registry.add(Serialize)
    registry.add(Deserialize)
    for block in (TON, TOF, TP, CTU, CTD, R_TRIG, F_TRIG):
        registry.add(block)
    if _conversion not in Registry.patterns:
        Registry.patterns.append(_conversion)
