"""The bridge's test scripts (set / expect / wait) run in the soft CPU, in simulated time: a "wait 10" takes
as long as 1000 cycles take to compute, not 10 seconds, and every run gives the same result.

Same script, same result format as plc-coding's bridge (PlcService.run), so a script that passes here is then
run unchanged on PLCSIM and on a real PLC through the bridge.
"""
import time

from .scripts import OPERATORS, parse_script, same

from .values import Fault, Unsupported


def run(cpu, script):
    steps = parse_script(script)
    results = []
    began = time.monotonic()
    for step in steps:
        started = cpu.now_ms
        result = {"line": step["line"], "text": step["text"]}
        try:
            if cpu.state != "RUN":
                raise Fault(f"the CPU is in STOP: {cpu.reason}")
            if step["kind"] == "set":
                cpu.write(step["name"], step["value"])
                result.update(ok=True)
            elif step["kind"] == "wait":
                cpu.advance(step["seconds"])
                result.update(ok=True)
            else:
                end = started + step["seconds"] * 1000
                while True:
                    actual = cpu.read(step["name"])
                    if step["kind"] == "near":
                        ok = isinstance(actual, (int, float)) and abs(actual - step["value"]) <= step["tolerance"]
                    else:
                        a, e = same(actual, step["value"])
                        ok = OPERATORS[step["operator"]](a, e)
                    if ok or cpu.now_ms >= end or cpu.state != "RUN":
                        break
                    cpu.cycle()
                result.update(ok=ok, read=actual)
                if not ok and cpu.state != "RUN":
                    result["error"] = f"the CPU went to STOP: {cpu.reason}"
        except (Fault, Unsupported, ValueError) as error:
            result.update(ok=False, error=str(error))
            results.append(result)
            break
        result["ms"] = round(cpu.now_ms - started)  # simulated
        results.append(result)
    passed = all(r.get("ok") for r in results) and len(results) == len(steps)
    return {"passed": passed, "results": results, "simulated_s": cpu.now_ms / 1000,
            "wall_s": round(time.monotonic() - began, 3), "cycles": cpu.cycles}
