"""Runtime checks a CPU does not make, or makes without saying where: what -fsanitize is to g++.

    python -m softplc check <folder> --sanitize          python -m softplc test <folder> <script> --sanitize

    index        an array index outside its bounds                                   (stops the run)
    division     by zero; NaN or infinity stored in a Real                           (integers: stops the run)
    overflow     a number that does not fit the variable, or the type it is computed in
    conversion   X_TO_Y of a value Y cannot hold
    string       text cut off by a String[n]
    unset        a temporary read, or an FC's output or result left, before anything wrote it in this call
    buffer       TSEND, TRCV, Serialize, Deserialize beyond the array

Each place is reported once, with the values of the first time, the calls that led there, and how often it happened.
Byte, Word, DWord and LWord are bits, not numbers: cutting them is not reported. Off, it costs one test a statement.
"""
import math

from .values import INTEGERS, REALS

NUMBERS = {name for name in INTEGERS if name not in ("Byte", "Word", "DWord", "LWord", "Date", "Time_Of_Day", "S5Time")}
FATAL = {"index", "division"}


def called(callers):
    """The blocks that led to a place, the nearest first: as text, and with their files for who wants to open them."""
    return {"calls": [f'"{b.name}" line {n}' for b, n in callers],
            "stack": [{"block": b.name, "file": str(getattr(b, "file", "")), "line": n} for b, n in callers]}


def limits(type_):
    bits, signed = INTEGERS[type_]
    return (-(1 << bits - 1), (1 << bits - 1) - 1) if signed else (0, (1 << bits) - 1)


class Sanitizer:
    def __init__(self, cpu):
        self.cpu = cpu
        self.found = {}  # (kind, block, line, about) -> report
        self.block, self.line, self.column = None, 0, 0
        self.stack = []  # (block, line) of the callers

    # ---- where the program is ----
    def at(self, node):
        """Called for every statement; its position is the node's last part."""
        position = node[-1]
        if isinstance(position, tuple) and len(position) == 2 and isinstance(position[0], int):
            self.line, self.column = position

    def enter(self, block):
        self.stack.append((self.block, self.line, self.column))
        self.block = block

    def leave(self):
        self.block, self.line, self.column = self.stack.pop()

    def start(self, block):
        self.stack, self.block, self.line, self.column = [], block, getattr(block, "pos", (0, 0))[0], 1

    # ---- reports ----
    def report(self, kind, message, about="", line=None):
        block = self.block
        line = line or self.line
        key = (kind, getattr(block, "name", ""), line, about)
        if key in self.found:
            self.found[key]["count"] += 1
            return
        callers = [(b, n) for b, n, _ in reversed(self.stack) if b is not None]
        self.found[key] = {"file": getattr(block, "file", ""), "line": line, "column": self.column or 1,
                           "severity": "error" if kind in FATAL else "warning", "kind": kind, "message": message,
                           "block": getattr(block, "name", ""), **called(callers), "cycle": self.cpu.cycles, "count": 1}

    def fault(self, report):
        """What stopped the CPU. Returns the report that is listed: the check's own, if one saw it coming."""
        for held in self.found.values():
            if held["severity"] == "error" and (held["block"], held["line"]) == (report["block"], report["line"]) \
                    and (held["message"] in report["message"] or held["kind"] == "division" and "by zero" in report["message"]):
                held["stop"] = True
                return held
        key = (report["kind"], report["block"], report["line"], report["message"])
        if key in self.found:
            self.found[key]["count"] += 1
        return self.found.setdefault(key, report)

    def findings(self):
        """The reports as the compile step's findings, so that they are shown the same way."""
        found = []
        for report in self.found.values():
            more = f" [{report['kind']}; cycle {report['cycle']}" + (f", {report['count']} times" if report["count"] > 1 else "")
            called = f"; called from {', from '.join(report['calls'][:4])}" if report["calls"] else ""
            text = report["message"] + more + called + "]"
            if str(report["file"]).lower().endswith(".xml"):  # LAD, FBD: the line is one of the SCL it was turned into
                found.append({**report, "line": 1, "column": 1,
                              "message": f"{report['block']}, line {report['line']} of its SCL form (softplc scl): {text}"})
                continue
            found.append({**report, "message": text})
        return sorted(found, key=lambda f: (f["severity"] != "error", str(f["file"]), f["line"]))

    # ---- the checks ----
    def stored(self, value, type_, name):
        """Before a value goes into a variable of this type."""
        if isinstance(value, bool) or not isinstance(type_, str):
            return
        if type_ in NUMBERS and isinstance(value, (int, float)):
            low, high = limits(type_)
            if not low <= value <= high:
                self.report("overflow", f"{name} is a {type_} ({low}..{high}): {_short(value)} does not fit", name)
        elif type_ in REALS and isinstance(value, float) and not math.isfinite(value):
            self.report("division", f"{name} gets {_short(value)}", name)
        elif type_ == "Real" and isinstance(value, float) and abs(value) > 3.402823e38:
            self.report("overflow", f"{name} is a Real: {_short(value)} does not fit", name)
        elif type_ in ("String", "WString") and isinstance(value, str):
            length = getattr(type_, "length", None) or 254
            if len(value) > length:
                self.report("string", f"{name} is a String[{length}]: {len(value)} characters are cut to {length}", name)

    def computed(self, value, type_, operator):
        """The result of + - * of two integers of this type, before it goes anywhere."""
        if type_ in NUMBERS and isinstance(value, int):
            low, high = limits(type_)
            if not low <= value <= high:
                self.report("overflow", f"{type_} {operator} {type_} gives {value}, outside {low}..{high}: an S7 computes "
                                        f"in {type_}, whatever the result is stored in", operator)

    def converted(self, value, source, target):
        if target in NUMBERS and (source in NUMBERS or source in REALS) and isinstance(value, (int, float)):
            low, high = limits(target)
            if isinstance(value, float) and not math.isfinite(value) or not low <= value <= high:
                self.report("conversion", f"{source}_TO_{target}: {_short(value)} is outside {low}..{high}", target)


def _short(value):
    return f"{value:.7g}" if isinstance(value, float) else str(value)
