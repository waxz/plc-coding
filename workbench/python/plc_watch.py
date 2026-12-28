"""Values for the editor's monitor (watch table and trends), from a source named by a URL:

    opc.tcp://127.0.0.1:4841     an OPC UA server: softplc, or a PLC / PLCSIM reached from this machine
    bridge:192.168.10.20         the PLC at that address, read through the bridge (PLC_BRIDGE_URL), over OPC UA

Run as "vscode_bridge.py watch --source URL [--root FOLDER]". JSON lines in: {"watch": [names]},
{"write": {"name": ..., "value": ...}}, {"browse": true}. JSON lines out: {"names": [{name, address}]},
{"source": {...}}, {"values": {...}, "errors": {...}, "t": seconds}, {"browse": [{name, type}]},
{"error": why there is no connection}, {"message": what else went wrong}.

"vscode_bridge.py watch-scan HOST..." looks for OPC UA servers on those hosts: {"result": {"found": [...]}}.

Only softplc can be written here. A PLC is read only: a write to one waits for a person to confirm it, which the
project viewer's watch table does, and this monitor doesn't.
"""
import json
import queue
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


PORTS = (4840, 4841, 4842)  # a PLC's and PLCSIM's, softplc's


def scan(hosts, ports=PORTS, wait=0.6):
    """[{url, label}] of the OPC UA servers that answer on the hosts given: no sweep of a network."""
    import socket
    from concurrent.futures import ThreadPoolExecutor

    def probe(at):
        host, port = at
        try:
            socket.create_connection((host, port), wait).close()
        except OSError:
            return None
        url = f"opc.tcp://{host}:{port}"
        try:
            source = Direct(url)
        except Exception:
            return None
        try:
            return {"url": url, "label": f"{source.server or 'OPC UA server'} at {host}:{port}"}
        finally:
            source.close()

    wanted = [(h, p) for h in dict.fromkeys(hosts) if h for p in ports]
    with ThreadPoolExecutor(8) as pool:
        return [found for found in pool.map(probe, wanted) if found]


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
        self.what = "softplc" if self.writable else "OPC UA server (read only here)"

    def read(self, names):
        return self.link.read(names)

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
            raise ValueError("only softplc is written from here: use the project viewer's watch table for a PLC")
        self.link.write({name: value})

    def close(self):
        try:
            self.link.close()
        finally:
            self.loop.stop()


class Bridged:
    """A PLC read through the bridge."""
    period = 1.0
    writable = False

    def __init__(self, address):
        import tia
        if not tia.bridge_url():
            raise ValueError("no bridge is set (TIA SCL: Set Bridge URL…)")
        self.session = tia.bridge_session()
        self.plc = self.session.connect_plc("opcua", address)
        self.what = f"PLC {address} through the bridge (read only here)"

    def read(self, names):
        return self.plc.read(*names)

    def ping(self):
        pass  # nothing to ask without a name

    def browse(self):
        raise ValueError("the bridge reads by name only: the list shows the folder's variables")

    def write(self, name, value):
        raise ValueError("a PLC is read only here: write it from the project viewer's watch table")

    def close(self):
        for thing in (self.plc, self.session):
            try:
                thing.close()
            except Exception:
                pass


def open_source(url):
    if url.startswith("opc.tcp://"):
        return Direct(url)
    if url.startswith("bridge:") and url[7:].strip():
        return Bridged(url[7:].strip())
    raise ValueError(f"not a data source: {url!r}: opc.tcp://host:port, or bridge:PLC-address")


def explain(error):
    """The error as the page shows it; a missing library with the command for the Python that runs this."""
    if isinstance(error, ModuleNotFoundError) and error.name == "asyncua":
        return (f'the Python library asyncua is missing. In a terminal:  & "{sys.executable}" -m pip install asyncua'
                "  then press Connect" if sys.platform == "win32" else
                f'the Python library asyncua is missing. In a terminal:  "{sys.executable}" -m pip install asyncua'
                "  then press Connect")
    return str(error) or type(error).__name__


def read_each(source, names):
    """(values, errors): all at once, or one by one when a name spoils the read."""
    if not names:
        source.ping()  # a lost connection shows with an empty table too
        return {}, {}
    try:
        return dict(source.read(names)), {}
    except Exception:
        values, errors = {}, {}
        for name in names:
            try:
                values[name] = source.read([name])[name]
            except Exception as error:
                errors[name] = str(error)[:200] or type(error).__name__
        if not values:  # nothing answers: the connection, not a name
            source.read(names[:1])
        return values, errors


def run(url, root, commands=None, out=None, opener=open_source):
    out = out or sys.stdout

    def emit(**message):
        print(json.dumps(message), file=out, flush=True)

    inbox = queue.Queue()

    def listen():
        for line in commands or sys.stdin:
            inbox.put(line)
        inbox.put(None)

    threading.Thread(target=listen, daemon=True).start()
    if root:
        emit(names=names_of(root))
    watched, source, started, said = [], None, time.monotonic(), None
    while True:
        try:
            line = inbox.get(timeout=source.period if source else 2 if said else 0.01)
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
        try:
            if source is None:
                source = opener(url)
                said = None
                emit(source={"url": url, "what": source.what, "writable": source.writable})
            if "write" in command:
                name = command["write"]["name"]
                try:
                    source.write(name, command["write"]["value"])
                    emit(written={"name": name, "error": ""})
                except Exception as error:  # said on the row that was written, not for the whole page
                    emit(written={"name": name, "error": str(error)[:200] or type(error).__name__})
            if "browse" in command:
                try:
                    emit(browse=source.browse())
                except Exception as error:
                    emit(message=str(error) or type(error).__name__)
            if not inbox.empty():
                continue
            values, errors = read_each(source, watched)
            emit(values=values, errors=errors, t=round(time.monotonic() - started, 3))
        except Exception as error:
            if source is not None:
                source.close()
                source = None
            if explain(error) != said:  # once, not at every retry
                said = explain(error)
                emit(error=said)
    if source is not None:
        source.close()
    return 0
