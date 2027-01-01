"""Values for the editor's monitor (watch table and trends), from a source named by a URL:

    opc.tcp://127.0.0.1:4841     an OPC UA server: softplc, or a PLC / PLCSIM reached from this machine
    bridge:192.168.10.20         the PLC at that address, read through the bridge (PLC_BRIDGE_URL), over OPC UA

Run as "vscode_bridge.py watch --source URL [--root FOLDER] [--write]". JSON lines in: {"watch": [names]},
{"write": {"name": ..., "value": ...}} or a list of those, {"browse": true},
{"names": true} (read the folder again). JSON lines out: {"names": [{name, address}]},
{"source": {...}}, {"values": {...}, "errors": {...}, "at": when, in ms since 1970, "ms": how long the PLC took to answer}, {"browse": [{name, type}]},
{"error": why there is no connection}, {"message": what else went wrong}.

softplc is written directly. A PLC is read only, except through the bridge with --write, which the editor gives for the
page where a person types values, and for nothing else (not for the AI's tools). The bridge then checks the user's role,
has the write confirmed, and logs it, as for every other write.
"""
import json
import queue
import re
import sys
import threading
import time

SOFTPLC = "plc-coding softplc"  # the server name softplc's OPC UA server gives


def address_text(at):
    """%I0.1, %QW2, %MD4: a tag's address as TIA writes it."""
    size = {1: "", 8: "B", 16: "W", 32: "D", 64: "L"}.get(at.bits, "")
    byte = at.first // 8
    return f"%{at.area}{size}{byte}" + (f".{at.first % 8}" if at.bits == 1 else "") + (":P" if at.peripheral else "")


def names_of(folder):
    """[{name, address}] of the DB members and tags the folder declares, named as OPC UA names them; [] when it
    can't be loaded. Only a tag has an address here."""
    try:
        from softplc import program
        from softplc.cpu import Cpu
        cpu = Cpu(program.load(folder)).start()  # the DBs exist once started
        found = []
        for name, _, _, kind in cpu.leaves():
            tag = cpu.program.tags.get(name.strip('"').upper()) if '"."' not in name else None
            found.append({"name": name, "address": address_text(tag.address) if tag else "", "type": str(kind)})
        return found
    except Exception:  # no softplc, or a folder that doesn't load: names can still be typed
        return []


class Direct:
    """An OPC UA server reached from this machine."""
    period = 0.3

    def __init__(self, url):
        from asyncua.sync import Client, ThreadLoop

        from bridge.plc import OpcUaLink
        # the library's thread, ours to end: a lost connection would otherwise keep the process alive
        self.loop = ThreadLoop()
        self.loop.daemon = True
        self.loop.start()
        try:
            client = Client(url, timeout=5, tloop=self.loop)
            client.connect()
        except Exception:
            self.loop.stop()
            raise
        self.link = OpcUaLink("", client=client)
        try:
            servers = {e.Server.ApplicationName.Text for e in client.get_endpoints()}
        except Exception:  # not knowing what it is means not writing to it
            servers = set()
        self.server = next(iter(servers), "")
        self.writable = servers == {SOFTPLC}
        self.what = "softplc" if self.writable else "OPC UA server (read only)"
        self.why = "" if self.writable else "read only: values are changed through the bridge (choose Bridge) or in the simulation"

    def read(self, names):
        return self.link.read(names)

    def read_all(self, names):
        return self.link.read_each(names)

    def ping(self):
        from asyncua import ua
        self.link.client.get_node(ua.NodeId(2258)).read_value()  # the server's clock

    def browse(self, limit=3000):
        """[{name, type}] of the PLC's variables: the string NodeIds in the Siemens namespace."""
        found, seen, todo = [], set(), [(self.link.client.nodes.objects, 0)]
        while todo and len(found) < limit and len(seen) < 20 * limit:
            node, depth = todo.pop(0)
            inside = 0
            for ref in node.get_children_descriptions():
                nodeid = ref.NodeId
                key = (nodeid.NamespaceIndex, nodeid.Identifier)
                if key in seen or key == (0, 2253):  # 2253: the server's own object
                    continue
                seen.add(key)
                inside += 1
                child = self.link.client.get_node(nodeid)
                variable = int(ref.NodeClass) == 2
                own = nodeid.NamespaceIndex == self.link.namespace and str(nodeid.Identifier).startswith('"')
                below = len(todo)
                if depth < 8:
                    todo.append((child, depth + 1))
                if variable and own:
                    found.append({"name": str(nodeid.Identifier), "type": "", "node": child, "at": below})
        rows = []
        for entry in found[:limit]:  # a structure is its members, not a value of its own
            name = entry["name"]
            if any(other["name"].startswith((name + ".", name + "[")) for other in found):
                continue
            try:
                kind = entry["node"].read_data_type_as_variant_type().name
            except Exception:
                kind = ""
            rows.append({"name": name, "type": kind})
        return rows

    def write(self, name, value):
        if not self.writable:
            raise ValueError("only softplc is written directly: a PLC is written through the bridge")
        self.link.write({name: value})

    def close(self):
        try:
            self.link.close()
        finally:
            self.loop.stop()


def spelled(name):
    """"Results"."ok"[1] as "Results".ok[1]: a bridge before 0.68 loses the index behind a quoted name."""
    return re.sub(r'"(\w+)"(?=\[\d+\])', r"\1", name)


class Bridged:
    """A PLC read through the bridge."""
    period = 1.0
    KEEP = 600  # seconds that the connection for writing stays open unused: as long as "allow for 10 minutes" lasts

    def __init__(self, address, write=False):
        import tia
        if not tia.bridge_url():
            raise ValueError("no bridge is set (PLC Proof: Set Bridge URL…)")
        self.session = tia.bridge_session(lease=False)  # reading a PLC takes nobody's turn
        self.plc = self.session.connect_plc("opcua", address)
        self.old = False  # a bridge that cannot say which names are wrong
        self.address = address
        self.writable, self.why = False, "read only here"
        if write:
            role = self._role()
            self.writable = role != "viewer"
            self.why = "" if self.writable else "your user has the role viewer: it may look, and change nothing"
        self.what = f"PLC {address} through the bridge" + ("" if self.writable else " (read only)")
        self.writer, self.writing, self.wrote = None, threading.Lock(), 0.0

    def _role(self):
        from bridge.__main__ import status
        return status(self.session.url).get("role", "")  # "" from an older bridge: it says so itself when asked to write

    def read(self, names):
        asked = {spelled(n): n for n in names}
        return {asked.get(n, n): value for n, value in self.plc.read(*asked).items()}

    def read_all(self, names):
        if self.writer and time.monotonic() - self.wrote > self.KEEP and self.writing.acquire(blocking=False):
            try:
                self._close_writer()  # a PLC has only a few sessions
            finally:
                self.writing.release()
        if not self.old:
            try:
                asked = {spelled(n): n for n in names}
                return tuple({asked.get(n, n): found for n, found in part.items()} for part in self.plc.read_each(*asked))
            except Exception:  # an older bridge, or a lost connection: read_each() below finds out which
                self.old = True
        raise NotImplementedError

    def ping(self):
        self.plc.read("ns=0;i=2258")  # the server's clock

    def browse(self):
        return None  # the bridge reads by name only

    def write_later(self, values, tell):
        """Writes in a thread of its own and over a connection of its own: it may wait for a person, and the values go on
        meanwhile. tell(error): "" when it was done. All values are one request, so they are confirmed once."""
        def work():
            with self.writing:
                try:
                    self._write(values)
                    error = ""
                except Exception as problem:
                    error = re.sub(r"^bridge: (HTTP \d+ )?", "", str(problem)) or type(problem).__name__
                    # one after the other: the first ones may be there when a later one fails
                    if len(values) > 1 and not re.search(r"HTTP 40[0-9]|not confirmed|decided elsewhere|not reachable", str(problem)):
                        error += " (of these values, the ones before it may have been written)"
                self.wrote = time.monotonic()
            tell(error)
        if not self.writable:
            return tell(self.why)
        threading.Thread(target=work, daemon=True).start()

    def _write(self, values):
        import tia
        for again in (True, False):
            if self.writer is None:
                session = tia.bridge_session(lease=False)
                self.writer = (session.connect_plc("opcua", self.address), session)
            try:
                return self.writer[0].write({spelled(n): v for n, v in values.items()})
            except Exception as error:
                if not again or "no such connection" not in str(error):
                    raise
                self.writer = None  # the bridge closed it, being unused: nothing was written

    def _close_writer(self):
        for thing in self.writer or ():
            try:
                thing.close()
            except Exception:
                pass
        self.writer = None

    def close(self):
        if self.writing.acquire(blocking=False):  # else a write waits for a person: the bridge closes that connection
            try:
                self._close_writer()
            finally:
                self.writing.release()
        for thing in (self.plc, self.session):
            try:
                thing.close()
            except Exception:
                pass


def open_source(url, write=False):
    if url.startswith("opc.tcp://"):
        return Direct(url)
    if url.startswith("bridge:") and url[7:].strip():
        return Bridged(url[7:].strip(), write)
    raise ValueError(f"not a data source: {url!r}: opc.tcp://host:port, or bridge:PLC-address")


def explain(error, url=""):
    """The error as the page shows it; a missing library with the command for the Python that runs this."""
    if isinstance(error, ModuleNotFoundError) and error.name == "asyncua":
        return (f'the Python library asyncua is missing. In a terminal:  & "{sys.executable}" -m pip install asyncua'
                "  then press Connect" if sys.platform == "win32" else
                f'the Python library asyncua is missing. In a terminal:  "{sys.executable}" -m pip install asyncua'
                "  then press Connect")
    if url.startswith("opc.tcp://") and (isinstance(error, ConnectionRefusedError) or "Connect call failed" in str(error)):
        here = url.startswith(("opc.tcp://127.0.0.1", "opc.tcp://localhost"))
        return f"nothing answers at {url}: " + ("start the simulation in the side bar" if here else
                                                "is the PLC's OPC UA server on, and does this machine reach it? If only the "
                                                "TIA PC reaches it, choose Bridge")
    if "BadTooManySessions" in str(error):
        return ("the PLC has no free OPC UA session: close other clients (Monitor pages, editors, UaExpert, an HMI), or allow more "
                "in TIA Portal (the CPU's properties, OPC UA > Server > Options)")
    if url.startswith("bridge:") and "holds the lease" in str(error):  # since 0.46.3 a PLC's values need no lease
        return ("the bridge on the TIA PC is older than this extension and gives a PLC's values only to who has the turn at TIA Portal: update it "
                "(scripts/update.ps1) and restart it")
    if url.startswith("bridge:") and re.search(r"TimeoutError|ConnectionRefusedError|WinError (1225|10060|10061)|Connect call failed", str(error)):
        return (f"{url[7:]} doesn't answer the bridge's PC over OPC UA: is the PLC on, a program with the OPC UA server "
                "enabled loaded, and the address right?")
    return str(error) or type(error).__name__


AGAIN = 15  # seconds until a name the PLC refused is asked for again (a download may bring it)
SPEND = 1.0  # seconds of one round for finding which names are refused; the rest waits for the next round


def read_each(source, names):
    """(values, errors). One name the PLC does not know spoils a read of many: which one it is, is found by halves,
    and remembered, so that the good names go on being read together. Over a bridge each read takes a while."""
    if not names:
        source.ping()  # a lost connection shows with an empty table too
        return {}, {}
    if hasattr(source, "read_all"):
        try:
            return source.read_all(list(dict.fromkeys(names)))
        except NotImplementedError:
            pass
    if not hasattr(source, "good"):
        source.good, source.refused, source.unsure = set(), {}, []
    begin, wanted = time.monotonic(), dict.fromkeys(names)
    good = [n for n in wanted if n in source.good]
    unsure = [g for g in ([n for n in group if n in wanted] for group in source.unsure) if g]
    new = [n for n in wanted if n not in source.good and n not in source.refused and not any(n in g for g in unsure)]
    again = [n for n in wanted if n in source.refused and source.refused[n][1] <= begin][:1]
    values, checked, first = {}, False, True
    # the good names with the new ones: one read when nothing is wrong
    groups = [good + new] + unsure + [[n] for n in again] if not unsure else [good] + unsure + [new] + [[n] for n in again]
    groups = [g for g in groups if g]
    while groups and (first or time.monotonic() - begin < SPEND):
        group, first = groups.pop(0), False
        try:
            values.update(source.read(group))
            checked = True  # it answers: what fails after this is a name
            source.good.update(group)
            for name in group:
                source.refused.pop(name, None)
        except Exception as error:
            if not checked:
                source.ping()  # raises when it is the connection, not a name
                checked = True
            source.good.difference_update(group)
            if len(group) == 1:
                source.refused[group[0]] = (str(error)[:200] or type(error).__name__, time.monotonic() + AGAIN)
            elif good and new and group == good + new:
                source.good.update(good)
                groups[:0] = [good, new]
            else:
                groups += [group[:len(group) // 2], group[len(group) // 2:]]
    source.unsure = [g for g in groups if not (len(g) == 1 and g[0] in source.refused)]
    return values, {n: source.refused[n][0] for n in wanted if n in source.refused}


def run(url, root, commands=None, out=None, opener=None, write=False):
    out = out or sys.stdout
    opener = opener or (lambda where: open_source(where, write))
    speaking = threading.Lock()  # a write tells its end from its own thread

    def emit(**message):
        with speaking:
            print(json.dumps(message), file=out, flush=True)

    inbox = queue.Queue()

    def listen():
        for line in commands or sys.stdin:
            inbox.put(line)
        inbox.put(None)

    threading.Thread(target=listen, daemon=True).start()
    offered = names_of(root) if root else []
    if root:
        emit(names=offered)
    watched, source, said = [], None, None
    while True:
        try:
            line = inbox.get(timeout=(0.01 if getattr(source, "unsure", None) else source.period) if source else 2 if said else 0.01)
        except queue.Empty:
            line = ""
        if line is None:
            break
        try:
            command = json.loads(line) if line.strip() else {}
        except ValueError:
            command = {}
        if "watch" in command:
            watched = [str(n) for n in command["watch"]]
        if "names" in command and root:  # the sources changed
            offered = names_of(root)
            emit(names=offered)
        try:
            if source is None:
                source = opener(url)
                said = None
                emit(source={"url": url, "what": source.what, "writable": source.writable, "why": getattr(source, "why", ""),
                             "simulation": isinstance(source, Direct) and source.writable})
            asked = command.get("write") or []
            asked = {str(w["name"]): w["value"] for w in ([asked] if isinstance(asked, dict) else asked)}
            if asked and hasattr(source, "write_later"):
                def tell(error, names=tuple(asked)):
                    for name in names:
                        emit(written={"name": name, "error": error[:300]})
                source.write_later(asked, tell)
            else:
                for name, value in asked.items():
                    try:
                        source.write(name, value)
                        emit(written={"name": name, "error": ""})
                    except Exception as error:  # said on the row that was written, not for the whole page
                        emit(written={"name": name, "error": str(error)[:200] or type(error).__name__})
            if "browse" in command:
                try:
                    there = source.browse()
                    if there is not None:
                        emit(browse=there)  # else the page keeps the folder's names
                    elif not offered:
                        emit(message="the bridge reads by name only: open the PLC's sources to choose from a list, or type a name")
                except Exception as error:
                    emit(message=str(error) or type(error).__name__)
            if not inbox.empty():
                continue
            asked_at = time.monotonic()
            values, errors = read_each(source, watched)
            emit(values=values, errors=errors, at=round(time.time() * 1000), ms=round(1000 * (time.monotonic() - asked_at), 1))
        except Exception as error:
            if source is not None:
                source.close()
                source = None
            if explain(error, url) != said:  # once, not at every retry
                said = explain(error, url)
                emit(error=said)
    if source is not None:
        source.close()
    return 0
