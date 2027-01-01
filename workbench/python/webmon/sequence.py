"""Interactive test: write values, then wait for the PLC's feedback.

One step per line, # starts a comment:

    set Cmd.start = true
    expect Rig_DB.running == true within 1
    expect Rig_DB.speed ~ 600 +- 5 within 3
    wait 0.5

``expect`` passes as soon as the condition holds and reports how long that took.
"""
import operator
import re
import threading
import time

from .s7 import decode, encode

OPERATORS = {"==": operator.eq, "!=": operator.ne, ">=": operator.ge, "<=": operator.le,
             ">": operator.gt, "<": operator.lt}
POLL = 0.02
MAX_SECONDS = 600


def _value(variable, text):
    """The text as the variable's type, checked the same way a write is."""
    return decode(variable if variable.type != "Bool" else _bit_zero(variable), encode(variable, text))


def _bit_zero(variable):
    from dataclasses import replace
    return replace(variable, bit=0)


def _seconds(text):
    value = float(text)
    if not 0 <= value <= MAX_SECONDS:
        raise ValueError(f"a time is between 0 and {MAX_SECONDS} seconds")
    return value


def parse(script, variables):
    """Returns steps; raises ValueError with the line number before anything is written."""
    steps = []
    for number, line in enumerate(script.splitlines(), 1):
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        try:
            step = {"line": number, "text": line}
            if found := re.fullmatch(r"set\s+(\S+)\s*=\s*(.+)", line):
                name, step["kind"] = found[1], "set"
                step["raw"] = found[2]
                encode(variables[name], found[2])
            elif found := re.fullmatch(r"wait\s+(\S+)", line):
                name, step["kind"], step["seconds"] = None, "wait", _seconds(found[1])
            elif found := re.fullmatch(r"expect\s+(\S+)\s*~\s*(\S+)\s*\+-\s*(\S+)(?:\s+within\s+(\S+))?", line):
                name, step["kind"] = found[1], "near"
                if variables[name].type in ("Bool", "Char") or variables[name].type.startswith("String"):
                    raise ValueError("~ compares numbers")
                step.update(value=float(found[2]), tolerance=float(found[3]), seconds=_seconds(found[4] or "1"))
            elif found := re.fullmatch(r"expect\s+(\S+)\s*(==|!=|>=|<=|>|<)\s*(.+?)(?:\s+within\s+(\S+))?", line):
                name, step["kind"], step["operator"] = found[1], "compare", found[2]
                step.update(value=_value(variables[found[1]], found[3]), seconds=_seconds(found[4] or "1"))
            else:
                raise ValueError("expected: set NAME = VALUE | expect NAME OP VALUE [within S] | wait S")
            step["name"] = name
            steps.append(step)
        except KeyError as error:
            raise ValueError(f"line {number}: unknown variable {error.args[0]}") from None
        except ValueError as error:
            raise ValueError(f"line {number}: {error}") from None
    if not steps:
        raise ValueError("the test has no steps")
    return steps


class Runner:
    def __init__(self, monitor):
        self.monitor = monitor
        self.results = []
        self.running = False
        self._stop = threading.Event()
        self._lock = threading.Lock()

    def state(self):
        return {"running": self.running, "results": list(self.results)}

    def start(self, script):
        with self._lock:
            if self.running:
                raise ValueError("a test is already running")
            if not self.monitor.link:
                raise ValueError("not connected")
            steps = parse(script, self.monitor.variables)
            self.results, self.running, self._stop = [], True, threading.Event()
        thread = threading.Thread(target=self._run, args=(steps, self._stop), daemon=True)
        thread.start()
        return thread

    def stop(self):
        self._stop.set()

    def _run(self, steps, stop):
        try:
            for step in steps:
                if stop.is_set():
                    break
                result = {"line": step["line"], "text": step["text"]}
                started = time.monotonic()
                try:
                    result.update(self._step(step, stop))
                except Exception as error:  # the connection is gone or the PLC refused: no point going on
                    result.update(ok=False, detail=str(error))
                    self.results.append(result)
                    break
                result["ms"] = round((time.monotonic() - started) * 1000)
                self.results.append(result)
                if not result["ok"]:  # what follows counted on it: nothing more is written
                    break
        finally:
            self.running = False

    def _step(self, step, stop):
        if step["kind"] == "set":
            self.monitor.write(step["name"], step["raw"])
            return {"ok": True, "detail": ""}
        if step["kind"] == "wait":
            stop.wait(step["seconds"])
            return {"ok": True, "detail": ""}
        end = time.monotonic() + step["seconds"]
        while True:
            actual = self.monitor.read_one(step["name"])
            if step["kind"] == "near":
                ok = isinstance(actual, (int, float)) and abs(actual - step["value"]) <= step["tolerance"]
            else:
                ok = OPERATORS[step["operator"]](actual, step["value"])
            if ok or time.monotonic() >= end or stop.is_set():
                return {"ok": ok, "detail": f"read {str(actual).lower() if isinstance(actual, bool) else actual}"}
            time.sleep(POLL)
