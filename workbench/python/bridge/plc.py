"""PLC access through the bridge: tags over OPC UA (symbols) or S7 (absolute addresses), test scripts,
and the decision whether a person must confirm.

Targets:
- **PLCSIM**: an address that a running PLCSIM Advanced instance on this PC owns. Writes, scripts and
  downloads go ahead: the simulator is where changes are tested.
- **real**: any other address. Reading goes ahead. Every download, and writes, wait until a person
  confirms at this PC's screen (Approver). A confirmation cannot be given over the bridge.

Tags:
    OPC UA   "Data".speed   "Data".arr[3]   ns=3;s="Data"."speed"         (S7-1200/1500 server, port 4840)
    S7       %MW10  %MD4:Real  %I0.0  %Q0.1  %DB1.DBW2:Int  %DB1.DBX0.0  (PUT/GET on, DBs not optimized)

Scripts (one step per line, # comment):
    set "Cmd".start = true
    expect "Rig".running == true within 2
    expect "Rig".speed ~ 600 +- 5 within 3
    wait 0.5
"""
import contextlib
import json
import sys
from pathlib import Path
import operator
import re
import secrets
import struct
import threading
import time
from dataclasses import dataclass, field
from urllib.parse import urlparse

from . import identity

S7_DEFAULT = {"X": "Bool", "": "Bool", "B": "Byte", "W": "Int", "D": "DInt", "L": "LInt"}
S7_FORMAT = {"Byte": ">B", "USInt": ">B", "SInt": ">b", "Char": ">c", "Word": ">H", "UInt": ">H", "Int": ">h",
             "DWord": ">I", "UDInt": ">I", "DInt": ">i", "Real": ">f", "Time": ">i", "LWord": ">Q",
             "ULInt": ">Q", "LInt": ">q", "LReal": ">d"}
OPERATORS = {"==": operator.eq, "!=": operator.ne, ">=": operator.ge, "<=": operator.le, ">": operator.gt, "<": operator.lt}
NAME = r'("[^"]*"(?:\.[^\s=<>!~]+)?|[^\s=<>!~]+)'
SIEMENS_URI = "http://www.siemens.com/simatic-s7-opcua"
MAX_SECONDS = 600
APPROVAL_SECONDS = 300
MAX_SCRIPT_SECONDS = 3600  # all waits and "within" of a script together
AUTO_HOURS = 8  # then writes that were freed are confirmed again
PROTOCOLS = {"opcua": "OPC UA", "s7": "S7"}
STATE_SECONDS = 10  # a status is shown that long before the PLC is asked again: it has only a few connections
S7_GAP, S7_BLOCK = 16, 200  # bytes: tags this close are read in one request, which fits the smallest PDU
STOPPED = "stopped: the connection was closed"


class Denied(Exception):
    """A person did not confirm, or no person can confirm here."""


# ---- who may decide ----

class NoPerson:
    """Where nobody can confirm (no desktop): anything that needs a person is refused."""

    def ask(self, request, timeout=APPROVAL_SECONDS):
        raise Denied("this needs a person to confirm at the PC, and the bridge has no desktop to ask on")


class DesktopApprover:
    """A window on the PC's screen: what will be done, exactly, and Allow or Deny. Deny has the focus;
    Esc, closing the window, or no answer within the time deny.

    The window runs in a process of its own (bridge/approve_window.py): Tk objects that a garbage
    collection frees in another thread abort the whole process ("Tcl_AsyncDelete: async handler deleted
    by the wrong thread"), and that took the bridge down on 2026-12-28. Now the worst a failing window
    can do is deny one request."""

    def __init__(self, command=None):
        self.command = command or [sys.executable, "-I", str(Path(__file__).with_name("approve_window.py"))]

    def ask(self, request, timeout=APPROVAL_SECONDS, answered=lambda: False):
        """answered: whether the request was decided elsewhere (the editor); the window then closes."""
        import subprocess
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # Windows: no console window beside it
        child = subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True, creationflags=flags)
        try:
            child.stdin.write(json.dumps({"request": request, "timeout": timeout}) + "\n")
            child.stdin.flush()  # and stays open: closing it tells the window to close
        except OSError:
            pass
        deadline = time.monotonic() + timeout + 5
        while child.poll() is None:
            if answered() or time.monotonic() > deadline:
                # the window closes itself. Killing alone is not enough: a virtual environment's python.exe on
                # Windows only starts the real one, whose window could stay
                for close in (child.stdin.close, lambda: child.wait(3)):
                    try:
                        close()
                    except (OSError, subprocess.TimeoutExpired):
                        pass
                if child.poll() is None:
                    child.kill()
                    child.wait()
                raise Denied("decided elsewhere, or no answer in time")
            time.sleep(0.2)
        try:
            child.stdin.close()
        except OSError:
            pass
        said = child.stdout.read().strip()
        try:
            decision = json.loads(said.splitlines()[-1]) if said else {}
        except ValueError:
            decision = {}
        if child.returncode != 0 and not said:
            raise RuntimeError(f"the approval window did not open: {child.stderr.read().strip()[-300:]}")
        if not decision.get("allow"):
            raise Denied(f"not confirmed at the PC (denied, closed, or no answer within {timeout} s)")
        return {"allow": True, "scope": decision.get("scope", "once"), "minutes": int(decision.get("minutes", 0))}


class ApprovalBoard:
    """Requests waiting for a person, answered at the PC's window or, if allowed, from the editor.

    mode "off":  only the PC's window.
    mode "totp": the editor may answer; allowing needs the current code of the authenticator app on the
                 person's phone (the secret stays on this PC), so an AI agent on the editor's machine,
                 which can read everything the editor can, still cannot allow by itself.
    mode "open": the editor may answer with nothing more: anyone holding the bridge's tokens, an AI
                 agent on the editor's machine included, can allow.
    Denying never needs a code. Whichever answer comes first decides; the PC's window then closes.
    """

    MAX_WRONG, LOCK_SECONDS = 5, 300

    def __init__(self, desktop=None, mode="off", secret=None, log=print):
        if mode not in ("off", "totp", "open"):
            raise ValueError("remote approval: off, totp or open")
        if mode == "totp" and not secret:
            raise ValueError("remote approval with totp needs a secret (python -m bridge.totp new <file>)")
        self.desktop, self.mode, self.secret, self.log = desktop, mode, secret, log
        self.pending = {}
        self.recent = []  # the last ones decided: {id, allowed, by, request}, for the editors that showed them
        self.decided = lambda request, allowed, by: None  # the bridge's log of who did what
        self._changed, self._deciding = threading.Condition(), threading.Lock()
        self._used_steps = set()
        self._wrong, self._locked_until = 0, 0.0

    # the approver PlcService calls
    def ask(self, request, timeout=APPROVAL_SECONDS):
        key = secrets.token_hex(8)
        entry = {"id": key, "request": request, "created": time.time(), "decision": None, "by": None,
                 "event": threading.Event()}
        with self._changed:
            self.pending[key] = entry
            self._changed.notify_all()
        if self.desktop is not None:
            def window():
                try:
                    decision = self.desktop.ask(request, timeout, answered=entry["event"].is_set)
                    self._decide(entry, decision, "the PC")
                except Denied as error:
                    if not entry["event"].is_set():
                        self._decide(entry, None, "the PC", why=str(error))
                except Exception as error:  # no desktop after all: the editor may still answer
                    self.log(f"approval window could not open: {error}")
            threading.Thread(target=window, daemon=True).start()
        entry["event"].wait(timeout)
        with self._changed:
            self.pending.pop(key, None)
            self._changed.notify_all()
        if entry["decision"] is None:
            raise Denied(entry.get("why") or f"not confirmed (denied, closed, or no answer within {timeout} s)")
        return entry["decision"]

    def _decide(self, entry, decision, by, why=None):
        with self._deciding:  # the PC's window and the editor may answer at the same moment: one of them counts
            return self._decide_once(entry, decision, by, why)

    def _decide_once(self, entry, decision, by, why):
        if entry["event"].is_set():
            return False
        entry.update(decision=decision, by=by, why=why or f"denied in {by}")
        try:
            self.decided(entry["request"], bool(decision), by)
        except OSError as error:  # what cannot be logged does not happen
            entry.update(decision=None, why=f"the activity log cannot be written: {error}")
            decision = None
        self.recent = [*self.recent[-19:], {"id": entry["id"], "allowed": bool(decision), "by": by, "request": entry["request"]}]
        entry["event"].set()
        verdict = "ALLOWED" if decision else "denied"
        self.log(f"approval {entry['id']}: {verdict} in {by}: {entry['request'].get('action')} "
                 f"{entry['request'].get('address')}")
        return True

    # what the editor sees and answers
    def open_requests(self, wait=0):
        if self.mode == "off":
            return []
        with self._changed:
            if not self.pending and wait:
                self._changed.wait(min(wait, 25))
            return [{"id": e["id"], "request": {k: v for k, v in e["request"].items()},
                     "needs_code": self.mode == "totp", "created": e["created"]} for e in self.pending.values()]

    def answer(self, key, allow, scope="once", code=None, by="the editor"):
        if self.mode == "off":
            raise PermissionError("approval from the editor is off on this bridge")
        entry = self.pending.get(key)
        if entry is None:
            raise KeyError("no such request (answered already, or timed out)")
        if not allow:
            self._decide(entry, None, by)
            return {"decided": "denied"}
        if self.mode == "totp":
            from . import totp
            now = time.monotonic()
            if now < self._locked_until:
                raise PermissionError(f"too many wrong codes: approval from the editor is locked for "
                                      f"{int(self._locked_until - now)} s")
            step = totp.matches(self.secret, code)
            if step is None or step in self._used_steps:
                self._wrong += 1
                if self._wrong >= self.MAX_WRONG:
                    self._wrong, self._locked_until = 0, now + self.LOCK_SECONDS
                    self.log("approval: too many wrong codes, approval from the editor locked for 5 minutes")
                raise PermissionError("wrong or already used code")
            self._wrong = 0
            self._used_steps.add(step)
        decision = {"allow": True, "scope": scope if scope in ("once", "session") else "once",
                    "minutes": 10 if scope == "session" else 0}
        self._decide(entry, decision, by)
        return {"decided": "allowed"}


def default_approver():
    try:
        import tkinter
        tkinter.Tk().destroy()  # a desktop is there
        return DesktopApprover()
    except Exception:
        return NoPerson()


# ---- which PLC is which ----

class Targets:
    """PLCSIM or real, decided by where Windows sends the traffic, not by the interface a request names.

    Seen on the first deployment: through each of four adapters (PLCSIM, loopback, Wi-Fi, VPN) TIA
    reached the same PLCSIM instance, because for an IP connection Windows' routing picks the adapter.
    So a target is PLCSIM only when
      - a running PLCSIM Advanced instance owns the address, and
      - Windows routes that address to the PLCSIM virtual adapter, or to its loopback adapter while
        that one is not bridged to a real network.
    The PLCSIM softbus (interface "PLCSIM") is not IP and reaches simulators only. Anything else, or
    anything that cannot be found out, is real.
    """

    def __init__(self, instances=None, loopback_isolated=None, route=None):
        self._instances = instances or plcsim_instances
        self._loopback_isolated = loopback_isolated or loopback_is_isolated
        self._route = route or route_adapter

    def addresses(self):
        try:
            return {a for i in self._instances() for a in i.get("addresses", [])}
        except Exception:
            return set()

    def kind(self, address, interface=None):
        if interface is not None and interface.strip().upper() == "PLCSIM":
            return "plcsim"  # the softbus reaches simulators only
        if address not in self.addresses():
            return "real"
        try:
            adapter = (self._route(address) or "").upper()
        except Exception:
            return "real"
        if "LOOPBACK" in adapter:
            try:
                return "plcsim" if self._loopback_isolated(adapter) else "real"
            except Exception:
                return "real"
        return "plcsim" if "PLCSIM" in adapter else "real"


def route_adapter(address):
    """The description of the adapter Windows would send traffic for the address through."""
    import subprocess
    if not re.fullmatch(r"[0-9.]+", address or ""):
        return ""
    script = (f"$r = Find-NetRoute -RemoteIPAddress '{address}' -ErrorAction Stop | Select-Object -First 1;"
              "(Get-NetAdapter -IncludeHidden -InterfaceIndex $r.InterfaceIndex).InterfaceDescription")
    done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                          capture_output=True, text=True, timeout=30)
    return done.stdout.strip()


def loopback_is_isolated(interface):
    """True when no Windows loopback adapter is a member of a network bridge (MAC bridge protocol bound)."""
    import subprocess
    script = ("$a = Get-NetAdapter -IncludeHidden | Where-Object InterfaceDescription -like '*Loopback*';"
              "if (-not $a) { 'none' } else { $b = $a | ForEach-Object { Get-NetAdapterBinding -Name $_.Name -ComponentID ms_bridge "
              "-ErrorAction SilentlyContinue } | Where-Object Enabled; if ($b) { 'bridged' } else { 'isolated' } }")
    done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                          capture_output=True, text=True, timeout=30)
    return done.stdout.strip().endswith("isolated")


def plcsim_instances():
    """[{name, state, addresses}] of PLCSIM Advanced on this PC; [] where it is not installed."""
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    try:
        from vscode_bridge import plcsim
        return plcsim("list", None)
    except Exception:
        return []


# ---- links ----

def s7_tag(text):
    """(area, db, start byte, bit, type) of %MW10, %MD4:Real, %DB1.DBX0.0 ..."""
    from sclang.addresses import read
    address, _, wanted = text.partition(":")
    where, problem = read(address)
    if problem or where is None:
        raise ValueError(problem or f"{text}: an S7 tag is an absolute address such as %MW10 or %DB1.DBX0.0")
    letter = re.match(r"%\s*(?:DB\d+\.DB([XBWDL])|[IQMEA]([XBWDL]?))", address.strip().upper())
    size = (letter.group(1) or letter.group(2) or "") if letter else ""
    type_name = wanted.strip() or S7_DEFAULT[size]
    if where.bits == 1 and type_name != "Bool":
        raise ValueError(f"{text}: a bit address is a Bool")
    if type_name != "Bool" and struct.calcsize(S7_FORMAT[type_name]) * 8 != where.bits:
        raise ValueError(f"{text}: {type_name} does not fit a {where.bits}-bit address")
    return where.area, where.db, where.first // 8, where.first % 8, type_name


def convert(value, type_name):
    """A JSON value (or text) as the given type."""
    if type_name in ("Bool", "Boolean"):
        if isinstance(value, str):
            if value.strip().lower() in ("true", "1"):
                return True
            if value.strip().lower() in ("false", "0"):
                return False
            raise ValueError(f"{value!r} is not a Bool")
        return bool(value)
    if type_name in ("Real", "LReal", "Float", "Double"):
        return float(value)
    if type_name in ("String", "WString"):
        return str(value)
    if isinstance(value, float) and not value.is_integer():
        raise ValueError(f"{value} is not a whole number")
    return int(value) if not isinstance(value, str) else int(value.strip(), 0)


class S7Link:
    AREAS = {"I": "PE", "Q": "PA", "M": "MK", "DB": "DB"}

    def __init__(self, address, rack=0, slot=1, port=102, client=None):
        if client is None:
            from snap7.client import Client
            client = Client()
            client.connect(address, int(rack), int(slot), int(port))
        self.client = client

    def _area(self, area):
        from snap7.type import Area
        return getattr(Area, self.AREAS[area])

    def read(self, tags):
        """Tags that lie close together are read in one request: each is a round trip to the PLC."""
        tags, blocks = list(tags), []  # blocks: [area, db, first byte, end, [(tag, byte, bit, type)]]
        for (area, db, byte, bit, type_name), tag in sorted(((s7_tag(t), t) for t in tags),
                                                            key=lambda p: (p[0][0], p[0][1] or 0, p[0][2])):
            end = byte + (1 if type_name == "Bool" else struct.calcsize(S7_FORMAT[type_name]))
            last = blocks[-1] if blocks else None
            if last and last[:2] == [area, db] and byte <= last[3] + S7_GAP and end - last[2] <= S7_BLOCK:
                last[3] = max(last[3], end)
                last[4].append((tag, byte, bit, type_name))
            else:
                blocks.append([area, db, byte, end, [(tag, byte, bit, type_name)]])
        values = {}
        for area, db, first, end, members in blocks:
            data = bytes(self.client.read_area(self._area(area), db, first, end - first))
            for tag, byte, bit, type_name in members:
                if type_name == "Bool":
                    values[tag] = bool(data[byte - first] >> bit & 1)
                else:
                    value = struct.unpack_from(S7_FORMAT[type_name], data, byte - first)[0]
                    values[tag] = value.decode("latin-1") if isinstance(value, bytes) else value
        return {tag: values[tag] for tag in tags}

    def write(self, values):
        from snap7.type import WordLen
        for tag, value in values.items():
            area, db, byte, bit, type_name = s7_tag(tag)
            if type_name == "Bool":  # a bit write, so that the neighbours are not touched
                self.client.write_area(self._area(area), db, byte * 8 + bit,
                                       bytearray([1 if convert(value, "Bool") else 0]), WordLen.Bit)
            else:
                packed = struct.pack(S7_FORMAT[type_name], convert(value, type_name) if type_name != "Char"
                                     else str(value).encode("latin-1")[:1])
                self.client.write_area(self._area(area), db, byte, bytearray(packed))

    def close(self):
        try:
            self.client.disconnect()
        except Exception:
            pass


class OpcUaLink:
    def __init__(self, address, port=4840, url=None, user=None, password=None, client=None):
        if client is None:
            from asyncua.sync import Client
            client = Client(url or f"opc.tcp://{address}:{int(port)}")
            if user:
                client.set_user(user)
                client.set_password(password or "")
            client.connect()
        self.client = client
        try:
            self.namespace = client.get_namespace_index(SIEMENS_URI)
        except Exception:
            self.namespace = 3  # where S7-1200/1500 keep the PLC's tags

    def node(self, tag):
        from asyncua import ua  # asyncua 3 takes NodeIds only, not text
        if tag.startswith("ns="):
            return self.client.get_node(ua.NodeId.from_string(tag))
        # "Data".speed -> "Data"."speed"; an index stays with its name, quoted or not: a[1] and "a"[1] -> "a"[1]
        parts = re.findall(r'(?:"([^"]*)"|([^."\[\]]+))(\[[\d, ]+\])?', tag)
        quoted = ".".join(f'"{name or bare}"{index}' for name, bare, index in parts)
        return self.client.get_node(ua.NodeId(quoted, self.namespace))

    def read(self, tags):
        values, errors = self._read(tags)
        for error in errors.values():
            raise error
        return values

    def read_each(self, tags):
        """(values, errors): a name the PLC does not have is an error of its own and spoils no other."""
        values, errors = self._read(tags)
        return values, {tag: str(error)[:200] or type(error).__name__ for tag, error in errors.items()}

    def _read(self, tags):
        """All in one request, or a few: a request for each name made a table of 50 take seconds."""
        nodes, values, errors = {}, {}, {}
        for tag in tags:
            try:
                nodes[tag] = self.node(tag)
            except Exception as error:  # not a name at all
                errors[tag] = error
        names = list(nodes)
        for at in range(0, len(names), 200):  # a PLC takes a limited number at once
            part = names[at:at + 200]
            for tag, found in zip(part, self.client.read_attributes([nodes[n] for n in part])):
                try:
                    found.StatusCode.check()
                    values[tag] = _plain(found.Value.Value)
                except Exception as error:
                    errors[tag] = error
        return values, errors

    def write(self, values):
        from asyncua import ua
        for tag, value in values.items():
            node = self.node(tag)
            variant = node.read_data_type_as_variant_type()
            kind = {ua.VariantType.Boolean: "Bool", ua.VariantType.Float: "Real", ua.VariantType.Double: "LReal",
                    ua.VariantType.String: "String"}.get(variant, "Int")
            # without timestamps: S7-1200/1500 servers refuse a write that carries a SourceTimestamp
            node.write_data_value(ua.DataValue(ua.Variant(convert(value, kind), variant)))

    def close(self):
        try:
            self.client.disconnect()
        except Exception:
            pass


def _plain(value):
    if isinstance(value, (bool, int, float, str)) or value is None:
        return value
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return str(value)


def open_link(protocol, address, options):
    if protocol == "s7":
        return S7Link(address, **{k: options[k] for k in ("rack", "slot", "port") if k in options})
    if protocol == "opcua":
        return OpcUaLink(address, **{k: options[k] for k in ("port", "url", "user", "password") if k in options})
    raise ValueError("protocol: opcua or s7")


# ---- scripts ----

def parse_script(script):
    steps = []
    for number, line in enumerate(script.splitlines(), 1):
        text = re.sub(r"(^|\s)#.*$", "", line).strip()  # "#" after a space starts a comment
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
    if sum(s.get("seconds", 0) for s in steps) > MAX_SCRIPT_SECONDS:
        raise ValueError(f"the waits and time limits of a script add up to at most {MAX_SCRIPT_SECONDS} seconds")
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


def _same(actual, expected):
    if isinstance(actual, bool) or isinstance(expected, bool):
        return actual, convert(expected, "Bool") if not isinstance(expected, bool) else expected
    if isinstance(actual, (int, float)) and isinstance(expected, (int, float)):
        return actual, expected
    return str(actual), str(expected)


def _from(by):
    """For a request: whose it is. Without it (no bridge between) everybody who listens is asked."""
    return {"from": {"user": by.user, "window": by.window}} if isinstance(by, identity.Asker) else {}


def _asked(by):
    return ["", f"asked by:  {by}"] if by else []


# ---- the service the bridge calls ----

UNCHECKED = "not checked"  # a connection's kind until a write needs it


@dataclass
class Connection:
    protocol: str
    address: str
    kind: str
    link: object
    granted_until: float = 0.0
    log: list = field(default_factory=list)
    used: float = field(default_factory=time.monotonic)
    halted: bool = False  # stop is set for the script that runs, not for the connection
    leased: bool = False  # made with the bridge's lease, and closed when that ends
    stop: threading.Event = field(default_factory=threading.Event)  # set: what still runs on it ends


class PlcService:
    def __init__(self, targets=None, approver=None, opener=open_link, poll=0.02, confirm="all"):
        """confirm: "all" - a person confirms every download and write, PLCSIM included (the default: a
        simulator then behaves like a real PLC, and a lab PLC is simply a real one); "real" - PLCSIM goes
        ahead, only real PLCs are confirmed (for fast simulator runs)."""
        if confirm not in ("all", "real"):
            raise ValueError("confirm: all or real")
        self.confirm = confirm
        self.free_for_all = set()  # "opcua", "s7": started with --opcua-writes auto, --s7-writes auto: nobody's are confirmed
        self._free = {}  # (protocol, user) -> (at real PLCs too, until when): whose writes are free of confirmation
        self._shown = {}  # address: (when, kind) for state()
        self._states = {}  # (address, rack, slot): (when, what state() found)
        self.targets = targets or Targets()
        self.approver = approver or NoPerson()
        self.opener = opener
        self.poll = poll
        self.connections = {}
        self._lock = threading.Lock()
        self._writing = {}  # address -> the lock of whoever writes there: writers of one PLC take turns

    def instances(self):
        return self.targets._instances() if hasattr(self.targets, "_instances") else []

    # ---- the network (netdiag) ----
    captures = None  # where captures are kept on the PC (the bridge sets it: <first root>/captures)

    def _network_kind(self, subnet):
        """"plcsim" when every adapter of this PC on the subnet is the PLCSIM adapter or an isolated loopback
        adapter; "real" otherwise, and when unknown."""
        import ipaddress
        network = ipaddress.ip_network(subnet, strict=False)
        try:
            on = [a for a in self.adapters() for address in a.get("addresses") or []
                  if ipaddress.ip_address(address.split("/")[0]) in network]
            if not on:
                return "real"
            for adapter in on:
                described = (adapter.get("description") or "").upper()
                if "PLCSIM" in described:
                    continue
                if "LOOPBACK" in described and self.targets._loopback_isolated(described):
                    continue
                return "real"
            return "plcsim"
        except Exception:  # noqa: BLE001 - unknown counts as real
            return "real"

    def net_scan(self, subnet, ports=None, rate=20.0, may=lambda kind: None, by=""):
        """Devices on a subnet (netdiag/scan.py: ping, a TCP connect to industrial ports, slowly). Active: on
        a real network a person confirms first, as for a write."""
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from netdiag import scan as netscan
        targets = netscan.addresses(subnet)  # refuses more than a /24 before anyone is asked
        rate = max(1.0, min(float(rate or 20), 100.0))
        chosen = sorted(int(p) for p in (ports or netscan.PORTS))
        kind = self._network_kind(subnet)
        may(kind)
        if self.needs_person(kind):
            command = "\n".join([f"network scan of {subnet}: {len(targets)} addresses",
                                  f"  ping, then a TCP connect (opened and closed at once) to ports {', '.join(map(str, chosen))}",
                                  f"  at most {rate:g} probes per second, 8 at a time; nothing else is sent",
                                  "", "Some older devices misbehave when scanned: allow it only where that is acceptable.", *_asked(by)])
            self.approver.ask({**_from(by), "action": "scan", "address": subnet, "protocol": "ping+tcp",
                               "target": "PLCSIM network" if kind == "plcsim" else "real network",
                               "values": f"{len(targets)} addresses, ports {chosen}", "command": command})
        try:
            own = {address.split("/")[0] for a in self.adapters() for address in a.get("addresses") or []}
        except Exception:  # noqa: BLE001 - the scan still works, without marking this PC's addresses
            own = set()
        own |= netscan.local_addresses()  # hidden adapters too
        devices = netscan.scan(subnet, chosen, rate, own=own, services=netscan.listeners(chosen))
        return {"subnet": subnet, "kind": kind, "devices": devices, "findings": netscan.findings(devices)}

    def net_capture(self, adapter, seconds=30, snap=128):
        """Listen on one of the PC's adapters (passive: sends nothing), keep the frames' headers in a pcap file
        on the PC (for Wireshark), and analyze them (netdiag/analyze.py)."""
        import sys
        import time as _time
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from netdiag import analyze, decode, write
        from netdiag.capture import capture, link_of
        listed = {a["id"]: a for a in self.adapters()}
        by_name = {a["name"].lower(): a for a in listed.values()}
        chosen = listed.get(adapter) or by_name.get(str(adapter).lower())
        if chosen is None:
            raise ValueError(f"no adapter {adapter!r} that is up: " + ", ".join(a["name"] for a in listed.values()))
        snap = max(64, min(int(snap or 128), 1600))
        frames = capture(chosen["id"], float(seconds), snap)
        saved = None
        if self.captures:
            folder = Path(self.captures)
            folder.mkdir(parents=True, exist_ok=True)
            saved = folder / f"{_time.strftime('%Y%m%d-%H%M%S')}-{chosen['name'].replace(' ', '_')}.pcap"
            write(saved, frames, snap)
            kept = sorted(folder.glob("*.pcap"))
            for old in kept[:-10]:  # the ten newest stay
                old.unlink(missing_ok=True)
        result = analyze([decode(*f) for f in frames], seconds=float(seconds), link=link_of(chosen["id"]))
        return {**result, "adapter": chosen["name"], "file": str(saved) if saved else None, "snap": snap}

    def diagnose_tcp(self, plc, server="", port=0, status=None, connected=None, attempts=None):
        """Why the PLC's TCP client cannot reach a server on this PC (bridge/diagnose.py). Reads only."""
        from . import diagnose
        facts = self._probe(plc, server, port)
        try:
            plcsim = self.targets.kind(plc) == "plcsim"
        except Exception:  # noqa: BLE001 - only a hint for the analysis
            plcsim = False
        return {**diagnose.analyze(facts, status, plcsim, connected, attempts), "facts": facts, "plcsim": plcsim}

    @staticmethod
    def _probe(plc, server, port):
        from . import diagnose
        return diagnose.collect(plc, server, port)

    def state(self, address, rack=0, slot=1):
        """{state: RUN | STOP | ?, kind, instance?, error?} of the PLC at the address. Read only, and kept for
        STATE_SECONDS, however many editors ask."""
        asked = address, rack, slot
        when, found = self._states.get(asked, (0, None))
        if found is None or time.monotonic() - when >= STATE_SECONDS:
            found = self._ask_state(address, rack, slot)
            self._states[asked] = time.monotonic(), found
        return dict(found)

    def _ask_state(self, address, rack, slot):
        at, kind = self._shown.get(address, (0, None))
        if kind is None or time.monotonic() - at > 60:  # only shown here, and slow to find out: a download looks anew
            kind = self.targets.kind(address)
            self._shown[address] = time.monotonic(), kind
        found = {"address": address, "kind": kind, "confirm": self.needs_person(kind)}
        instance = next((i for i in self.instances() if address in i.get("addresses", [])), None)
        if kind == "plcsim" and instance:
            found.update(state=str(instance.get("state", "?")).upper(), instance=instance.get("name"))
            return found
        try:  # an S7 state query: reads the CPU's operating state, changes nothing
            from snap7.client import Client
            client = Client()
            client.connect(address, int(rack), int(slot))
            try:
                said = str(client.get_cpu_state())
            finally:
                client.disconnect()
            found["state"] = "RUN" if said.endswith("Run") else "STOP" if said.endswith("Stop") else "?"
        except Exception as error:
            found.update(state="?", error=str(error)[:200])
        return found

    def plcsim(self, action, name=None):
        """PLCSIM Advanced instances after list | start | stop | restart. Its API reaches simulators only,
        so this needs no confirmation."""
        if action not in ("list", "start", "stop", "restart"):
            raise ValueError("action: list, start, stop or restart")
        if action != "list" and not name:
            raise ValueError("name the PLCSIM instance")
        if action != "list" and name not in {i.get("name") for i in self.instances()}:
            raise ValueError(f"no PLCSIM instance named {name}")
        self._states.clear()  # a simulator started or stopped shows at once
        return self._plcsim(action, name)

    @staticmethod
    def _plcsim(action, name):
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from vscode_bridge import plcsim
        return plcsim(action, name)

    @staticmethod
    def _dcp():
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from webmon import scan as dcp
        return dcp

    def adapters(self):
        """The PC's network adapters that are up: [{id, name, description, mac, addresses}]."""
        return self._dcp().interfaces()

    def scan(self, adapter=None):
        """PROFINET devices by DCP "identify all" (TIA's accessible devices), on one adapter or on all.
        Needs Npcap. Reads only: DCP identify changes nothing."""
        dcp = self._dcp()
        if adapter:
            return dcp.scan(adapter)  # {"interface", "devices"}
        found = []
        for chosen in dcp.interfaces():
            entry = {"interface": chosen}
            try:
                entry["devices"] = dcp.scan(chosen["id"])["devices"]
            except Exception as error:  # Npcap missing, adapter without layer 2 access, ...
                entry["error"] = str(error)
            found.append(entry)
        return found

    def connect(self, protocol, address, leased=False, **options):
        """Whether the address is a simulator is not looked up here: that takes Windows about 5 seconds, a hundred
        times the connection itself, and reading does not need to know. See kind_of()."""
        if not re.fullmatch(r"[A-Za-z0-9.\-:]+", address or ""):
            raise ValueError("address: an IP address or host name")
        url = options.get("url")  # the address decides PLCSIM or real, so a url must lead to that same host
        if url and urlparse(url).hostname != address.lower():
            raise ValueError(f"url: its host must be the address, {address}")
        link = self.opener(protocol, address, options)
        key = secrets.token_hex(8)
        with self._lock:
            self.connections[key] = Connection(protocol, address, UNCHECKED, link, leased=leased)
        return {"id": key, "kind": UNCHECKED, "protocol": protocol, "address": address}

    def kind_of(self, key, look=False):
        """"plcsim", "real" or UNCHECKED for a connection, None for one that isn't there. look: find out, which takes
        seconds: only for a write whose permission depends on it."""
        found = self.connections.get(key)
        if found and look and found.kind == UNCHECKED:
            found.kind = self.targets.kind(found.address)
        return found and found.kind

    def _asks(self, key, connection):
        """Whether a person must confirm a write. With confirm "all" the address makes no difference."""
        return self.confirm == "all" or self.needs_person(self.kind_of(key, look=True))

    def address_of(self, key):
        """The address a connection goes to, None for one that isn't there."""
        found = self.connections.get(key)
        return found and found.address.lower()

    def addresses(self):
        """The addresses with a connection."""
        return {c.address.lower() for c in list(self.connections.values())}

    def connections_to(self, address=None, leased=False, unused=0):
        """The connections to an address (None: to any); leased: made with the bridge's lease; unused: for so many seconds."""
        return [key for key, c in list(self.connections.items()) if address in (None, c.address.lower())
                and (c.leased or not leased) and time.monotonic() - c.used >= unused]

    def _get(self, key):
        found = self.connections.get(key)
        if found is None:
            raise ValueError("no such connection (connect first)")
        found.used = time.monotonic()
        return found

    def read(self, key, tags, each=False):
        """each: {"values", "errors"}, where a name that is not there spoils no other."""
        link, tags = self._get(key).link, list(tags)
        if not each:
            return link.read(tags)
        if hasattr(link, "read_each"):
            values, errors = link.read_each(tags)
        else:
            values, errors = link.read(tags), {}
        return {"values": values, "errors": errors}

    def needs_person(self, kind):
        return self.confirm == "all" or kind != "plcsim"

    @staticmethod
    def _what(kind):
        return {"plcsim": "PLCSIM simulator", UNCHECKED: "PLC (a real one or a simulator: not checked)"}.get(kind, "real PLC")

    # ---- writes that nobody confirms, one by one: freed for OPC UA and for S7, each by itself ----
    def auto(self, protocol, user=""):
        return protocol in self.free_for_all or self._switched(protocol, user) is not None

    def _switched(self, protocol, user):
        """None: this user's writes over the protocol are confirmed. Else whether they are free at real PLCs too."""
        real, until = self._free.get((protocol, user or ""), (None, 0))
        return real if time.monotonic() < until else None

    def set_auto(self, protocol, on, user="", by=""):
        """Whether this user's writes over OPC UA, or S7, are free of confirmation: at real PLCs too when the role covers
        them now. Switching it on waits for a person, as a write does, so that no program frees its own writes; off needs
        nobody. It lasts AUTO_HOURS, or until it is switched off or the bridge ends. Downloads are confirmed as before, and
        so are writes over the other protocol."""
        name, user = PROTOCOLS[protocol], user or ""
        if not on:
            self._free.pop((protocol, user), None)
        elif protocol not in self.free_for_all:
            real = getattr(by, "real", False)
            had = self._switched(protocol, user)
            already = had is not None and (had or not real)
            if not already and self.needs_person("real" if real else "plcsim"):
                reach = "real PLCs and PLCSIM" if real else "PLCSIM simulators"  # who may answer goes by the first word
                command = "\n".join([f"{name} writes to {reach}: stop asking for a confirmation.",
                                     f"Every later {name} write and test script of {user or 'the bridge token'} then runs at once,",
                                     f"from any program that has this login or token, for {AUTO_HOURS} hours, unless switched off before.",
                                     *_asked(by)])
                self.approver.ask({**_from(by), "action": f"{protocol}-auto", "address": reach, "target": reach, "command": command})
            self._free[protocol, user] = real, time.monotonic() + 3600 * AUTO_HOURS
        return {f"{protocol}_auto": self.auto(protocol, user), "for_all": protocol in self.free_for_all}

    def _unasked(self, key, connection, by):
        user, protocol = getattr(by, "user", ""), connection.protocol
        if protocol not in PROTOCOLS or not self.auto(protocol, user):
            return False
        # allowed as an engineer: simulators
        return protocol in self.free_for_all or self._switched(protocol, user) or self.kind_of(key, look=True) == "plcsim"

    @staticmethod
    def _granted(connection, decision):
        if decision.get("scope") == "session":
            connection.granted_until = time.monotonic() + 60 * decision.get("minutes", 10)

    def _may_write(self, key, connection, what, by=""):
        if self._unasked(key, connection, by) or connection.granted_until > time.monotonic() or not self._asks(key, connection):
            return
        try:  # what the PLC holds now, so the person sees the change, not only the new value
            now = connection.link.read(list(what))
        except Exception:
            now = {}
        for tag, value in what.items():
            if type(now.get(tag)) is int:  # before a person is asked about a value that would not be written
                convert(value, "Int")
        lines = [f"{connection.protocol} write to {connection.address}:"]
        lines += [f"  {tag}: {json.dumps(now.get(tag, '?'))} -> {json.dumps(value)}" for tag, value in what.items()]
        decision = self.approver.ask({**_from(by), "action": "write", "address": connection.address, "protocol": connection.protocol,
                                      "target": self._what(connection.kind), "values": what, "command": "\n".join(lines + _asked(by))})
        self._granted(connection, decision)

    def write(self, key, values, by=""):
        """by: who asks, for the person who confirms."""
        connection = self._get(key)
        self._may_write(key, connection, values, by)  # may wait for a person: outside the lock
        with self._writer(connection):
            if connection.stop.is_set():
                raise ValueError(STOPPED)
            connection.link.write(dict(values))
        return {"written": list(values)}

    @contextlib.contextmanager
    def _writer(self, connection):
        """One writer at a time for each PLC, so that nobody's value lands in the middle of another's test script."""
        with self._lock:
            lock = self._writing.setdefault(connection.address.lower(), threading.Lock())
        with lock:
            try:
                yield
            finally:
                connection.used = time.monotonic()

    def run(self, key, script, by=""):
        connection = self._get(key)
        steps = parse_script(script)
        sets = [f"{s['name']} = {s['value']}" for s in steps if s["kind"] == "set"]  # every write, in order
        if sets and not self._unasked(key, connection, by) and connection.granted_until <= time.monotonic() and self._asks(key, connection):
            command = "\n".join([f"{connection.protocol} test script on {connection.address}; it writes:"] +
                                [f"  line {s['line']}: {s['name']} = {json.dumps(s['value'])}" for s in steps if s["kind"] == "set"] +
                                ["", "the whole script:"] + [f"  {s['line']:>3}  {s['text']}" for s in steps] + _asked(by))
            decision = self.approver.ask({**_from(by), "action": "write", "address": connection.address, "protocol": connection.protocol,
                                          "target": self._what(connection.kind),
                                          "values": "a test script writing " + ", ".join(sets), "command": command})
            self._granted(connection, decision)  # "once" covers this script and nothing after it
        try:
            with self._writer(connection) if sets else contextlib.nullcontext():
                return self._run_steps(connection, steps)
        finally:
            if connection.halted and self.connections.get(key) is connection:  # only the script was stopped
                connection.halted = False
                connection.stop.clear()

    def stop_script(self, key):
        """Ends the script that runs on the connection, which stays open."""
        connection = self.connections.get(key)
        if connection and not connection.stop.is_set():
            connection.halted = True
            connection.stop.set()

    def _run_steps(self, connection, steps):
        results = []
        for step in steps:
            started = time.monotonic()
            result = {"line": step["line"], "text": step["text"]}
            try:
                if connection.stop.is_set():
                    raise RuntimeError(STOPPED)
                if step["kind"] == "set":
                    connection.link.write({step["name"]: step["value"]})
                    result.update(ok=True)
                elif step["kind"] == "wait":
                    if connection.stop.wait(step["seconds"]):
                        raise RuntimeError(STOPPED)
                    result.update(ok=True)
                else:
                    end = started + step["seconds"]
                    while True:
                        actual = connection.link.read([step["name"]])[step["name"]]
                        if step["kind"] == "near":
                            ok = isinstance(actual, (int, float)) and abs(actual - step["value"]) <= step["tolerance"]
                        else:
                            a, e = _same(actual, step["value"])
                            ok = OPERATORS[step["operator"]](a, e)
                        if ok or time.monotonic() >= end:
                            break
                        if connection.stop.wait(self.poll):
                            raise RuntimeError(STOPPED)
                    result.update(ok=ok, read=actual)
            except Exception as error:
                result.update(ok=False, error=str(error))
                results.append(result)
                break
            result["ms"] = round((time.monotonic() - started) * 1000)
            results.append(result)
            if not result["ok"]:  # what follows counted on it: nothing more is written
                break
        passed = all(r.get("ok") for r in results) and len(results) == len(steps)
        return {"passed": passed, "results": results}

    def cancel(self, key):
        """Ends a script that runs on the connection, without waiting for its turn as disconnect() does."""
        connection = self.connections.get(key)
        if connection:
            connection.stop.set()

    def disconnect(self, key):
        connection = self.connections.pop(key, None)
        if connection:
            connection.stop.set()
            connection.link.close()
        return {}

    def close_unused(self, seconds, key=None):
        """A client that was killed says no goodbye, and a PLC has only a few sessions. key: only that connection."""
        for found in self.connections_to(unused=seconds):
            if key in (None, found):
                self.disconnect(found)

    def close_all(self):
        for key in list(self.connections):
            self.disconnect(key)

    def confirm_download(self, details, may=lambda kind: None, by=""):
        """Raises Denied unless a person confirms, or the target is PLCSIM and confirm is "real". may(kind) raises
        for a user whose role does not reach that kind of PLC."""
        kind = self.targets.kind(details["address"], details.get("interface"))
        may(kind)
        if not self.needs_person(kind):
            return "plcsim"
        self.approver.ask({**_from(by), "action": "download", "target": self._what(kind), **details})
        return f"{kind}, confirmed"
