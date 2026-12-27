"""The test script format (set / expect / wait), as plc-coding's bridge reads it, so one script runs here,
on PLCSIM and on a real PLC:

    set "Cmd".start = true
    wait 0.1
    expect "Motor_DB".running == true within 2
    expect "Motor_DB".speed ~ 600 +- 5 within 10

"#" after a space starts a comment. Times are seconds, at most 600.
"""
import operator
import re

OPERATORS = {"==": operator.eq, "!=": operator.ne, ">=": operator.ge, "<=": operator.le, ">": operator.gt, "<": operator.lt}
NAME = r'("[^"]*"(?:\.[^\s=<>!~]+)?|[^\s=<>!~]+)'
MAX_SECONDS = 600


def parse_script(script):
    steps = []
    for number, line in enumerate(script.splitlines(), 1):
        text = re.sub(r"(^|\s)#.*$", "", line).strip()
        if not text:
            continue
        step = {"line": number, "text": text}
        if found := re.fullmatch(rf"set\s+{NAME}\s*=\s*(.+)", text):
            step.update(kind="set", name=found[1], value=_literal(found[2]))
        elif found := re.fullmatch(r"wait\s+(\S+)", text):
            step.update(kind="wait", seconds=_seconds(found[1]))
        elif found := re.fullmatch(rf"expect\s+{NAME}\s*~\s*(\S+)\s*\+-\s*(\S+)(?:\s+within\s+(\S+))?", text):
            step.update(kind="near", name=found[1], value=float(found[2]), tolerance=float(found[3]),
                        seconds=_seconds(found[4] or "1"))
        elif found := re.fullmatch(rf"expect\s+{NAME}\s*(==|!=|>=|<=|>|<)\s*(.+?)(?:\s+within\s+(\S+))?", text):
            step.update(kind="compare", name=found[1], operator=found[2], value=_literal(found[3]),
                        seconds=_seconds(found[4] or "1"))
        else:
            raise ValueError(f"line {number}: expected set NAME = VALUE | expect NAME OP VALUE [within S] | "
                             "expect NAME ~ V +- T [within S] | wait S")
        steps.append(step)
    if not steps:
        raise ValueError("the script has no steps")
    return steps


def _literal(text):
    text = text.strip()
    if text.lower() in ("true", "false"):
        return text.lower() == "true"
    try:
        return int(text, 0)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        return text.strip('"\'')


def _seconds(text):
    value = float(text)
    if not 0 <= value <= MAX_SECONDS:
        raise ValueError(f"a time is between 0 and {MAX_SECONDS} seconds")
    return value


def same(actual, expected):
    """Both sides in a form that compares: Bool with Bool, numbers with numbers, else text."""
    if isinstance(actual, bool) or isinstance(expected, bool):
        if not isinstance(expected, bool):
            text = str(expected).strip().lower()
            if text not in ("true", "1", "false", "0"):
                raise ValueError(f"{expected!r} is not a Bool")
            expected = text in ("true", "1")
        return actual, expected
    if isinstance(actual, (int, float)) and isinstance(expected, (int, float)):
        return actual, expected
    return str(actual), str(expected)
