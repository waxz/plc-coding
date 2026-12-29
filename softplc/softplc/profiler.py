"""Where a program spends its cycle: per block, per line, per variable and per TCP connection.

    python -m softplc profile <folder> [script …] [--cycles 200] [--json]

Times are this machine's interpreter, not a CPU's: read the shares and the counts, not the milliseconds. A line's
time is its own, without the blocks it calls; a block has both, its own and with what it calls. Counts are exact.
"""
import time

from .values import Array, Struct


class Profiler:
    def __init__(self, cpu):
        self.cpu = cpu
        self.lines = {}      # (block, line) -> [times, own seconds]
        self.blocks = {}     # block name -> [calls, own seconds, seconds with its calls, longest call]
        self.memory = {}     # name -> [reads, writes, values moved]
        self.network = {}    # connection ID -> counters
        self.cycles = []     # seconds per cycle, without waiting for the wall clock
        self.files = {}
        self.stack = []      # (block name, line key, entered)
        self.key, self.since = None, 0.0
        self.names, self.sizes = {}, {}

    # ---- time ----
    def _spend(self, now):
        if self.key is not None:
            entry = self.lines.setdefault(self.key, [0, 0.0])
            entry[1] += now - self.since
            self.blocks[self.key[0]][1] += now - self.since
        self.since = now

    def at(self, node):
        position = node[-1]
        if self.key is None or not (isinstance(position, tuple) and len(position) == 2 and isinstance(position[0], int)):
            return
        self._spend(time.perf_counter())
        self.key = (self.key[0], position[0])
        self.lines.setdefault(self.key, [0, 0.0])[0] += 1

    def enter(self, block):
        now = time.perf_counter()
        self._spend(now)
        self.stack.append((self.key, now))
        self.blocks.setdefault(block.name, [0, 0.0, 0.0, 0.0])[0] += 1
        self.files[block.name] = getattr(block, "file", "")
        self.key = (block.name, block.pos[0])

    def leave(self):
        now = time.perf_counter()
        self._spend(now)
        name = self.key[0]
        self.key, entered = self.stack.pop()
        entry = self.blocks[name]
        entry[2] += now - entered
        entry[3] = max(entry[3], now - entered)

    def cycle(self, seconds):
        self.cycles.append(seconds)

    # ---- memory ----
    def access(self, node, value, write, frame, shown):
        key = id(node)
        name = self.names.get(key)
        if name is None:
            kind, first = node[1]
            text = shown(node, indexes=False)
            name = f'"{frame.block.name}".{text[1:]}' if kind == "local" else text
            self.names[key] = name
        entry = self.memory.setdefault(name, [0, 0, 0])
        entry[write] += 1
        entry[2] += 1 if not isinstance(value, (Array, Struct)) else self._size(key, value)

    def _size(self, key, value):
        if key not in self.sizes:
            self.sizes[key] = _count(value)
        return self.sizes[key]

    # ---- network ----
    def link(self, number, **counts):
        entry = self.network.setdefault(number, {
            "sends": 0, "sentBytes": 0, "sendMs": 0.0, "receives": 0, "receivedBytes": 0, "polls": 0, "errors": 0,
            "waitingBytes": 0, "longestGapMs": 0.0, "lastReceived": None})
        for name, count in counts.items():
            entry[name] += count
        return entry

    def received(self, number, size, waiting):
        entry, now = self.link(number, polls=1), time.monotonic()
        if size:
            entry["receives"] += 1
            entry["receivedBytes"] += size
            if entry["lastReceived"] is not None:
                entry["longestGapMs"] = max(entry["longestGapMs"], (now - entry["lastReceived"]) * 1000)
            entry["lastReceived"] = now
        entry["waitingBytes"] = max(entry["waitingBytes"], waiting)

    # ---- the result ----
    def result(self):
        total = sum(entry[1] for entry in self.blocks.values()) or 1e-9
        blocks = [{"block": name, "file": self.files[name], "calls": calls, "self": own / total, "total": whole / total,
                   "perCallMs": whole * 1000 / calls, "selfMs": own * 1000, "totalMs": whole * 1000, "longestMs": longest * 1000}
                  for name, (calls, own, whole, longest) in self.blocks.items()]
        lines = [{"file": self.files[name], "block": name, "line": line, "count": count, "self": own / total,
                  "ladder": str(self.files[name]).lower().endswith(".xml")}  # then a line of its SCL form (softplc scl)
                 for (name, line), (count, own) in self.lines.items()]
        memory = [{"name": name, "reads": reads, "writes": writes, "values": values}
                  for name, (reads, writes, values) in self.memory.items()]
        network = [{"id": number, **{k: v for k, v in entry.items() if k != "lastReceived"}}
                   for number, entry in self.network.items()]
        times = sorted(self.cycles)
        # "source" and "perCallMs": what a baseline measured on a CPU (RUNTIME around a call) is compared by
        return {"source": "softplc", "cycles": len(times), "cycleMs": {"average": sum(times) * 1000 / len(times), "longest": times[-1] * 1000,
                                                  "p95": times[int(len(times) * 0.95)] * 1000} if times else None,
                "blocks": sorted(blocks, key=lambda b: -b["self"]), "lines": sorted(lines, key=lambda x: -x["self"]),
                "memory": sorted(memory, key=lambda m: -m["values"]), "network": network}


def _count(value):
    if isinstance(value, Array):
        items = value.items
        return len(items) * _count(items[0]) if len(items) else 0
    if isinstance(value, Struct):
        return sum(_count(value.get(name)) for name in value.names)
    return 1


def text(found, top=12):
    """The result as a page of text."""
    out = []
    if found["cycleMs"]:
        c = found["cycleMs"]
        out.append(f"{found['cycles']} cycles on this machine: average {c['average']:.3f} ms, 95% under {c['p95']:.3f} ms, "
                   f"longest {c['longest']:.3f} ms (compare shares, not times, with a CPU)")
    out.append("\nblocks            own    with calls   calls")
    out += [f"  {b['block'][:28]:<28} {b['self']:6.1%} {b['total']:6.1%} {b['calls']:>9}" for b in found["blocks"][:top]]
    out.append("\nlines             own       times")
    out += [f"  {x['block'][:28] + ':' + str(x['line']):<34} {x['self']:6.1%} {x['count']:>9}  {'#' * round(x['self'] * 40)}"
            for x in found["lines"][:top]]
    out.append("\nvariables                                    reads    writes    values moved")
    out += [f"  {m['name'][:42]:<42} {m['reads']:>7} {m['writes']:>9} {m['values']:>12}" for m in found["memory"][:top]]
    if found["network"]:
        out.append("\nTCP connections")
        out += [f"  ID {n['id']}: sent {n['sentBytes']} bytes in {n['sends']} TSEND ({n['sendMs']:.1f} ms), received "
                f"{n['receivedBytes']} bytes in {n['receives']} of {n['polls']} TRCV calls, longest gap "
                f"{n['longestGapMs']:.0f} ms, at most {n['waitingBytes']} bytes waiting, {n['errors']} errors"
                for n in found["network"]]
    return "\n".join(out)
