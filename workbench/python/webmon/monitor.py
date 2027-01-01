"""The sampling loop: watched variables, their history, and repeated writes ("force")."""
import threading
import time
from collections import deque

from .model import SIZES
from .s7 import S7Link, encode

HISTORY = 6000  # samples kept: 20 minutes at 200 ms
# seconds without a page asking, after which forces end. A browser may let a hidden tab ask only once a minute
PAGE_GONE = 90


class Monitor:
    def __init__(self, link_factory=None):
        if link_factory is None:  # S7 where there is an absolute address, OPC UA for the rest (locally or via the bridge)
            from .hybrid import HybridLink as link_factory
        self.link_factory = link_factory
        self.lock = threading.RLock()
        self.link = None
        self.variables = {}
        self.watched = []
        self.forces = {}  # name -> (text, bytes)
        self.history = deque(maxlen=HISTORY)  # (sequence, time, {name: value})
        self.errors = {}
        self.sequence = 0
        self.interval = 0.2
        self.message = ""
        self.notice = ""  # why forces ended by themselves
        self._seen = time.monotonic()
        self._stop = threading.Event()
        self._thread = None

    def set_project(self, variables):
        with self.lock:
            self.variables = variables
            self.watched = [n for n in self.watched if n in variables]
            self.forces = {}
            self.history.clear()
            self.errors = {}

    def connect(self, address, rack=0, slot=1, interval=0.2):
        self.disconnect()
        link = self.link_factory(address, rack, slot)
        with self.lock:
            self.link, self.message, self.notice = link, "", ""
            self.interval = min(max(interval, 0.05), 5.0)
            self.history.clear()
            self._stop = threading.Event()
            self._thread = threading.Thread(target=self._run, args=(self._stop,), daemon=True)
            self._thread.start()

    def disconnect(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=10)
        with self.lock:
            if self.link:
                self.link.close()
            self.link, self._thread = None, None
            self.forces = {}  # a force must not come back with the next connection

    def cpu(self):
        with self.lock:
            if not self.link:
                return {"connected": False}
            try:
                return dict(self.link.cpu(), connected=True)
            except Exception:
                return {"connected": True, "state": "?"}

    def watch(self, names):
        with self.lock:
            self.watched = [n for n in names if n in self.variables]

    def _variable(self, name):
        if name not in self.variables:
            raise ValueError(f"unknown variable {name}")
        return self.variables[name]

    def write(self, name, text):
        """Writes once, then looks whether the value stayed: {kept, now, shares}."""
        with self.lock:
            variable = self._variable(name)
            if not self.link:
                raise ValueError("not connected")
            data = encode(variable, text)
            self.link.write(variable, data)
            time.sleep(0.05)  # a few PLC cycles: what the program writes too is back by then
            values, errors = self.link.read([variable])
            if name in errors:
                return {"kept": True, "now": None, "shares": []}  # written; it just cannot be read back
            try:
                kept = encode(variable, values[name]) == data
            except ValueError:
                kept = True
            return {"kept": kept, "now": values[name], "shares": [] if kept else self._sharing(variable)}

    def _sharing(self, variable):
        """The other variables that use some of the same memory, as "name (address)"."""
        def bits(v):
            first = v.byte * 8 + v.bit
            size = SIZES.get(v.type) or 8 * (int(v.type[7:-1]) + 2 if "[" in v.type else 256)  # bits; else a String
            return first, first + size

        first, after = bits(variable)
        return [f"{v.name} ({v.address})" for v in self.variables.values()
                if v.name != variable.name and (v.area, v.db) == (variable.area, variable.db)
                and bits(v)[0] < after and first < bits(v)[1]]

    def force(self, name, text):
        """Writes the value now and again before every sample; None releases."""
        with self.lock:
            if text is None:
                self.forces.pop(name, None)
                return
            self.write(name, text)
            self.forces[name] = (str(text), encode(self.variables[name], text))
            self.notice = ""
            self.seen()

    def seen(self):
        """A page is there."""
        self._seen = time.monotonic()

    def read_one(self, name):
        with self.lock:
            variable = self._variable(name)
            if not self.link:
                raise ValueError("not connected")
            values, errors = self.link.read([variable])
            if name in errors:
                raise ValueError(errors[name])
            return values[name]

    def read_many(self, names):
        with self.lock:
            variables = [self._variable(n) for n in names]
            if not self.link:
                raise ValueError("not connected")
            values, errors = self.link.read(variables)
            if errors:
                raise ValueError(next(iter(errors.values())))
            return values

    def sample(self):
        with self.lock:
            if not self.link:
                return
            if self.forces and time.monotonic() - self._seen > PAGE_GONE:
                self.forces = {}
                self.notice = f"forces ended: no page asked for {PAGE_GONE} s"
            for name, (_, data) in self.forces.items():
                self.link.write(self.variables[name], data)
            values, self.errors = self.link.read([self.variables[n] for n in self.watched])
            self.sequence += 1
            self.history.append((self.sequence, time.time(), values))

    def _run(self, stop):
        while not stop.is_set():
            started = time.monotonic()
            try:
                self.sample()
                self.message = ""
            except Exception as error:  # keep trying: the PLC may come back
                self.message = f"{type(error).__name__}: {error}"
                stop.wait(1)
            stop.wait(max(0.0, self.interval - (time.monotonic() - started)))

    def state(self, since):
        with self.lock:
            return {
                "connected": self.link is not None,
                "message": self.message or self.notice,
                "sequence": self.sequence,
                "watched": self.watched,
                "forces": {name: text for name, (text, _) in self.forces.items()},
                "errors": self.errors,
                "samples": [[t, values] for s, t, values in self.history if s > since],
            }
