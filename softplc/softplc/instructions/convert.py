"""S_CONV, STRG_VAL, VAL_STRG, ATH, HTA, MOVE_BLK_VARIANT and RE_TRIGR.

The string conversions follow the TIA help for V20 (STEP 7, "String + Char"), read as a summary; not compared with a
CPU. There is no ENO here: a number that can't be read is 0, one that doesn't fit its field is left as blanks.

- STRG_VAL: from position P (1 is the first), leading blanks skipped, up to the first character that doesn't belong.
  FORMAT 0: "." the decimal point, "," ignored; 1: the other way round; 2 and 3: the same, with an exponent. An
  integer is rounded. No digits, or a number out of range: 0.
- VAL_STRG: SIZE characters from position P of OUT, right-justified (SIZE 0: as many as needed); P stays as it
  is (measured: S7-1500, V21). PREC decimals (for an integer: the point moves left). FORMAT bit 0: ",", bit 1: exponential, bit 2: "+".
- STRING_TO_INT and the like: S_CONV of TIA's instruction list, which SCL writes by the data types.
- S_CONV: a string or character to a number or string. A number to a string is not modelled: its format is not
  certain enough; VAL_STRG says it exactly.
- ATH: N characters as hexadecimal digits, two to a byte, the first byte the highest one; an odd number gets a 0 behind
  it, another character counts as 0 and gives 16#0007. Into Chars or a String go the digits themselves, in capitals.
  HTA: N bytes, two digits each. Both write only what the result has: the rest of OUT stays as it is. Too few characters
  or bytes in IN (16#8182) or too little room (16#8482): ATH writes nothing, HTA what fits.
"""
import math
import re

from . import Function, Registry
from ..values import INTEGERS, REALS, Array, Fault, Unsupported, coerce

BOUNDS = {"SInt": (-128, 127), "Int": (-32768, 32767), "DInt": (-2 ** 31, 2 ** 31 - 1), "LInt": (-2 ** 63, 2 ** 63 - 1),
          "USInt": (0, 255), "UInt": (0, 65535), "UDInt": (0, 2 ** 32 - 1), "ULInt": (0, 2 ** 64 - 1),
          "Byte": (0, 255), "Word": (0, 65535), "DWord": (0, 2 ** 32 - 1), "LWord": (0, 2 ** 64 - 1)}
NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)"
FAILED = -32588  # W#16#80B4 as an Int, as Serialize says it


TEXTS, CHARS = ("String", "WString"), ("Char", "WChar")
NUMBERS = {"Byte": 1, "SInt": 1, "USInt": 1, "Word": 2, "Int": 2, "UInt": 2, "DWord": 4, "DInt": 4, "UDInt": 4,
           "LWord": 8, "LInt": 8, "ULInt": 8}  # bytes of each
# what IN and OUT may be: (one variable, the elements of an array)
ATH_IN = ({*TEXTS, *CHARS, "Byte"}, {*CHARS, "Byte", "Word"})
ATH_OUT = ({*TEXTS, *CHARS, *NUMBERS}, {*CHARS, "Byte", "Word"})
HTA_IN = ({*TEXTS, *CHARS, *NUMBERS}, {*CHARS, "Byte", "Word", "DWord", "LWord"})
HTA_OUT = (set(TEXTS), {*CHARS, "Byte", "Word"})


def usable(type_, element, allowed):
    """element: of the array it is, else None."""
    return (type_ if element is None else element) in allowed[element is not None]


def _value(args, name, key):
    if key not in args:
        raise Unsupported(f"{name} without {key}")
    given = args[key]
    return given.get() if hasattr(given, "get") else given


def _place(args, name, key):
    given = args.get(key)
    if not hasattr(given, "set"):
        raise Unsupported(f"{name}: {key} has to be a variable")
    return given


def parse_number(text, format_, type_):
    """The number at the start of the text, as this data type; 0 when there is none."""
    decimal, ignored = (",", ".") if format_ & 1 else (".", ",")
    text = text.lstrip(" ").replace(ignored, "").replace(decimal, ".")
    found = re.match(NUMBER + (r"(?:[eE][+-]?\d+)?" if format_ & 2 else ""), text)
    if not found:
        return 0
    if type_ in REALS:
        return coerce(float(found[0]), type_)
    if type_ not in BOUNDS:
        raise Unsupported(f"a number from a text into a {type_}")
    value = float(found[0])
    if not math.isfinite(value):
        return 0
    # whole digits are kept exact; only a number with a point or an exponent goes through a float
    value = int(found[0]) if re.fullmatch(r"[+-]?\d+", found[0]) else round(value)
    low, high = BOUNDS[type_]
    return value if low <= value <= high else 0


def format_number(value, precision, format_):
    """A number as VAL_STRG writes it."""
    if isinstance(value, float) and not math.isfinite(value):
        return "NaN" if value != value else "+INF" if value > 0 else "-INF"
    sign = "-" if value < 0 else "+" if format_ & 4 else ""
    if format_ & 2:
        mantissa, exponent = f"{abs(value):.{precision}E}".split("E")
        body = f"{mantissa}E{int(exponent):+d}"
    elif isinstance(value, float):
        body = f"{abs(value):.{precision}f}"
    else:
        body = str(abs(int(value))).rjust(precision + 1, "0")
        if precision:
            body = body[:-precision] + "." + body[-precision:]
    return sign + (body.replace(".", ",") if format_ & 1 else body)


class StrgVal(Function):
    name, by_reference = "STRG_VAL", True

    def call(self, cpu, args):
        text, format_, position = (_value(args, self.name, k) for k in ("IN", "FORMAT", "P"))
        out = _place(args, self.name, "OUT")
        if format_ > 3:
            raise Fault(f"STRG_VAL: there is no FORMAT 16#{format_:04X}")
        usable = 1 <= position <= len(text)
        out.set(parse_number(text[position - 1:] if usable else "", format_, str(out.type)))


class ValStrg(Function):
    name, by_reference = "VAL_STRG", True

    def call(self, cpu, args):
        value, size, precision, format_ = (_value(args, self.name, k) for k in ("IN", "SIZE", "PREC", "FORMAT"))
        position, out = _place(args, self.name, "P"), _place(args, self.name, "OUT")
        if format_ > 7:
            raise Fault(f"VAL_STRG: there is no FORMAT 16#{format_:04X}")
        written = format_number(value, precision, format_)
        width, start = size or len(written), position.get()
        length = getattr(out.type, "length", None) or 254
        if start < 1 or start - 1 + width > length:
            return  # it does not fit into the String: nothing is written
        written = written.rjust(width) if len(written) <= width else " " * width
        held = out.get().ljust(start - 1)
        out.set(held[:start - 1] + written + held[start - 1 + width:])


class SConv(Function):
    name, by_reference = "S_CONV", True

    def call(self, cpu, args):
        value = _value(args, self.name, "IN")
        out = _place(args, self.name, "OUT")
        target = str(out.type)
        if not isinstance(value, str):
            raise Unsupported("S_CONV of a number to a string: its format is not modelled, use VAL_STRG")
        if target in ("String", "Char"):
            out.set(value[:1] if target == "Char" else value)
        elif target in INTEGERS or target in REALS:
            text = value.lstrip(" ")
            out.set(parse_number(text, 0, target) if re.fullmatch(NUMBER, text) else 0)
        else:
            raise Unsupported(f"S_CONV to a {target}")


class _Hex(Function):
    by_reference = True

    def call(self, cpu, args):
        source, count, target = args.get("IN"), int(_value(args, self.name, "N")), _place(args, self.name, "OUT")
        if source is None:
            raise Unsupported(f"{self.name} without IN")
        given, held = source.get(), target.get()
        from_, to = (x.element if isinstance(x, Array) else None for x in (given, held))
        allowed_in, allowed_out = (ATH_IN, ATH_OUT) if self.name == "ATH" else (HTA_IN, HTA_OUT)
        if source.type is None and isinstance(given, str):
            source.type = "String"  # a text written there
        if not usable(source.type, from_, allowed_in):
            return 0x8151
        if not usable(target.type, to, allowed_out):
            return 0x8451
        items = given.items if isinstance(given, Array) else given if isinstance(given, str) else [given]
        return self.convert(items, from_ or source.type, count, target, held, to)

    @staticmethod
    def room(target, held):
        if isinstance(held, Array):
            return len(held.items)
        return (getattr(target.type, "length", None) or 254) if target.type in TEXTS else 1


class AsciiToHex(_Hex):
    name = "ATH"

    def convert(self, items, type_, count, target, held, element):
        if not 0 <= count <= len(items):
            return 0x8182
        codes = [ord(c) if isinstance(c, str) else c for c in items[:count]]
        digits = [chr(c).upper() if c < 128 and chr(c) in "0123456789abcdefABCDEF" else None for c in codes]
        status, text = 7 if None in digits else 0, "".join(d or "0" for d in digits)
        kind = element or target.type
        if kind in TEXTS + CHARS:
            if count > self.room(target, held):
                return 0x8482
            if isinstance(held, Array):
                for n, digit in enumerate(text):
                    held.set(held.low + n, digit)
            elif text or kind in TEXTS:
                target.set(text)
            return status
        found, size = bytes.fromhex(text + "0" * (count % 2)), NUMBERS[kind]
        if len(found) > size * self.room(target, held):
            return 0x8482
        places = [(held.get(held.low + n), lambda v, n=n: held.set(held.low + n, v)) for n in range(len(held.items))] \
            if isinstance(held, Array) else [(held, target.set)]
        for n, (before, put) in enumerate(places[:-(-len(found) // size)]):
            part = found[n * size:(n + 1) * size]
            put(coerce(int.from_bytes(part + (before & (1 << 8 * size) - 1).to_bytes(size, "big")[len(part):], "big"), kind))
        return status


class HexToAscii(_Hex):
    name = "HTA"

    def convert(self, items, type_, count, target, held, element):
        size = NUMBERS.get(type_, 1)
        data = b"".join((ord(v) & 0xFF if isinstance(v, str) else v & (1 << 8 * size) - 1).to_bytes(size, "big") for v in items)
        if not 0 <= count <= len(data):
            return 0x8182
        text, room = data[:count].hex().upper(), self.room(target, held)
        if isinstance(held, Array):
            for n, digit in enumerate(text[:room]):
                held.set(held.low + n, digit if element in CHARS else ord(digit))
        else:
            target.set(text[:room])
        return 0x8482 if len(text) > room else 0


class StringTo(Function):
    """STRING_TO_INT, STRING_TO_REAL, ...: the number a text says, 0 when it says none."""

    def __init__(self, target):
        self.name, self.target = f"STRING_TO_{target}", target

    def call(self, cpu, args):
        given = args[None][0] if args.get(None) else args.get("IN")
        if not isinstance(given, str):
            raise Unsupported(f"{self.name} needs one text")
        text = given.lstrip(" ")
        return parse_number(text, 0, self.target) if re.fullmatch(NUMBER, text) else 0


STRING_TARGETS = {f"STRING_TO_{t.upper()}": t for t in (*[b for b in BOUNDS if INTEGERS.get(b) and b not in ("Byte", "Word", "DWord", "LWord")], "Real", "LReal")}


class MoveVariant(Function):
    """MOVE_BLK_VARIANT(SRC, COUNT, SRC_INDEX, DEST_INDEX, DEST => ): elements of one array into another, the
    indexes counted from 0."""
    name, by_reference = "MOVE_BLK_VARIANT", True

    def call(self, cpu, args):
        source, target = _place(args, self.name, "SRC").get(), _place(args, self.name, "DEST").get()
        count, first, at = (_value(args, self.name, k) for k in ("COUNT", "SRC_INDEX", "DEST_INDEX"))
        if not isinstance(source, Array) or not isinstance(target, Array) or str(source.element) != str(target.element):
            raise Unsupported("MOVE_BLK_VARIANT: two arrays of one data type")
        if first < 0 or at < 0 or first + count > len(source.items) or at + count > len(target.items):
            return FAILED
        moved = [source.get(source.low + first + n) for n in range(count)]
        for n, item in enumerate(moved):
            holder = target.get(target.low + at + n)
            if hasattr(holder, "assign"):
                holder.assign(item)
            else:
                target.set(target.low + at + n, item)
        return 0


class Retrigger(Function):
    """RE_TRIGR: the cycle monitoring time starts again (it counts only with a CPU type)."""
    name = "RE_TRIGR"

    def call(self, cpu, args):
        if cpu.meter:
            cpu.meter.limit = cpu.meter.ns + cpu.meter.max_cycle_ms * 1e6


def install(registry: Registry):
    for target in STRING_TARGETS.values():
        registry.add(StringTo(target))
    for function in (StrgVal, ValStrg, SConv, AsciiToHex, HexToAscii, MoveVariant, Retrigger):
        registry.add(function)
