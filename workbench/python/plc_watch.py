"""Values for the editor's monitor (watch table and trends), from a source named by a URL:

    opc.tcp://127.0.0.1:4841     an OPC UA server: softplc, or a PLC / PLCSIM reached from this machine
    bridge:192.168.10.20         the PLC at that address, read through the bridge (PLC_BRIDGE_URL), over OPC UA

Run as "vscode_bridge.py watch --source URL [--root FOLDER]". JSON lines in: {"watch": [names]},
{"write": {"name": ..., "value": ...}}. JSON lines out: {"names": [...]}, {"source": {...}},
{"values": {...}, "errors": {...}, "t": seconds}, {"error": ...}.

Only softplc can be written here. A PLC is read only: a write to one waits for a person to confirm it, which the
project viewer's watch table does, and this monitor doesn't.
"""
import json
import queue
import sys
import threading
import time

SOFTPLC = "plc-coding softplc"  # the server name softplc's OPC UA server gives


def names_of(folder):
    """The DB members and tags the folder declares, as OPC UA names them; [] when it can't be loaded."""
    try:
        from softplc import program
        from softplc.cpu import Cpu
        return [leaf[0] for leaf in Cpu(program.load(folder)).start().leaves()]  # the DBs exist once started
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
        self.writable = servers == {SOFTPLC}
        self.what = "softplc" if self.writable else "OPC UA server (read only here)"

    def read(self, names):
        return self.link.read(names)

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
                try:
                    source.write(command["write"]["name"], command["write"]["value"])
                except Exception as error:
                    emit(error=f"not written: {error}")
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
