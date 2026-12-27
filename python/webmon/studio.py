"""The game's own workshop: edit its SCL, compile it with TIA, upload it and connect to it.

It is separate from the monitor: nothing is built or loaded until the page asks, and the game has
its own project, variable addresses and PLC connection. Edits are kept in the workspace folder;
the originals in examples/game stay as they are.
"""
import ipaddress
import re
import shutil
import threading
import time
from pathlib import Path

from .model import load_export
from .monitor import Monitor

ROOT = Path(__file__).resolve().parents[2]
ORIGINALS = ROOT / "examples" / "game"
WORKSPACE = ROOT / "game_workspace"
FILES = ("Input.scl", "Rally.scl", "NightShift.scl", "Reversi.scl", "Main.scl")
INTERFACE = "Siemens PLCSIM Virtual Ethernet Adapter"
CPU = "OrderNumber:6ES7 511-1AK02-0AB0/V2.8"
MAX_SOURCE = 500_000


def explain(messages, sources):
    """The errors of a compile, with TIA's lines (counted from a block's BEGIN) as file rows."""
    starts = {}  # block name -> (file name, line number of its BEGIN)
    for path in sources:
        block = None
        for number, line in enumerate(Path(path).read_text(encoding="utf-8-sig").splitlines(), 1):
            if found := re.match(r'\s*(?:FUNCTION_BLOCK|ORGANIZATION_BLOCK|FUNCTION)\s+"([^"]+)"', line):
                block = found[1]
            elif block and line.strip() == "BEGIN":
                starts[block], block = (Path(path).name, number), None
    rows, block = [], None
    for message in messages:
        text = message.get("text", "")
        if found := re.fullmatch(r"(.+?) \((?:FB|OB|FC)\d+\)", text):
            block = found[1]
        elif message.get("state") == "Error" and (found := re.fullmatch(r"(\d+) (.+)", text, re.S)) and block in starts:
            name, begin = starts[block]
            rows.append(f"{name} Row {begin + int(found[1])}: {found[2]}")
    # an error without a line (hardware, a setting): show what TIA said
    return rows or [m["text"] for m in messages if m.get("state") == "Error" and m.get("text")]


def build(sources, directory, address, interface, trust_plc, download, log):
    """Makes a project from the sources, compiles, optionally downloads; returns the export folder."""
    from tia import Tia
    with Tia() as tia:
        log("Creating a project…")
        tia.create_project(directory, "Games")
        tia.set_simulation(True)
        plc = tia.add_device(CPU, "PLC_1")
        plc.set_ip(address, mask="255.255.255.0")
        tia.run("device", "attribute", "ProtectionEnablePutGetCommunication", "true", "--device", "PLC_1")
        log("Generating blocks from the SCL…")
        plc.import_sources(*sources)
        log("Compiling…")
        for hardware in (True, False):
            result = plc.compile(hardware=hardware)
            if result["errors"]:
                raise ValueError("\n".join(explain(result["messages"], sources)) or "compile failed")
        log("Compiled without errors.")
        export = Path(directory) / "export"
        plc.blocks.export(export / "blocks", with_offsets=True)
        if download:
            log("Downloading: the CPU stops and starts again…")
            result = plc.download("PN/IE", interface, confirm=True, target="1 X1", allow_stop=True,
                                  hardware=True, trust_plc=trust_plc)
            if result["errors"]:
                raise ValueError("\n".join(m["text"] for m in result["messages"]))
        return export


class Studio:
    def __init__(self, workspace=WORKSPACE, builder=build, monitor=None):
        self.workspace = Path(workspace)
        self.builder = builder
        self.monitor = monitor or Monitor()
        self.state, self.log = "idle", []
        self._lock = threading.Lock()

    # ---- source files ----
    def _file(self, name):
        if name not in FILES:  # the name comes from the page
            raise ValueError(f"unknown file {name}")
        return self.workspace / "source" / name

    def source(self, name):
        edited = self._file(name)
        path = edited if edited.is_file() else ORIGINALS / name
        return {"file": name, "files": list(FILES), "edited": edited.is_file(),
                "text": path.read_text(encoding="utf-8-sig")}

    def save(self, name, text):
        path = self._file(name)
        if not isinstance(text, str) or len(text) > MAX_SOURCE:
            raise ValueError("the source is missing or too large")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text.replace("\r\n", "\n"), encoding="utf-8-sig")

    def reset(self, name):
        self._file(name).unlink(missing_ok=True)

    # ---- build and upload ----
    def start(self, address, interface=INTERFACE, trust_plc=False, download=True):
        address = str(ipaddress.IPv4Address(address))
        with self._lock:
            if self.state == "working":
                raise ValueError("already working")
            self.state, self.log = "working", []
        thread = threading.Thread(target=self._run, args=(address, interface, bool(trust_plc), bool(download)),
                                  daemon=True)
        thread.start()
        return thread

    def _run(self, address, interface, trust_plc, download):
        try:
            directory = self.workspace / "build" / time.strftime("%Y%m%d-%H%M%S")
            directory.mkdir(parents=True, exist_ok=True)
            sources = []
            for name in FILES:  # what is compiled is exactly what the editor shows
                copy = directory / name
                copy.write_text(self.source(name)["text"], encoding="utf-8-sig")
                sources.append(copy)
            if download:
                self.monitor.disconnect()  # the addresses are about to change
            export = self.builder(sources, directory, address, interface, trust_plc, download, self.log.append)
            if download:
                shutil.rmtree(self.workspace / "export", ignore_errors=True)
                shutil.copytree(export, self.workspace / "export")
                self.connect(address)
                self.log.append("The games are in the PLC. Choose one and press Start.")
            else:
                self.log.append("Check finished; the PLC was not touched.")
            for old in (self.workspace / "build").iterdir():  # our own projects, only the last is kept
                if old != directory:
                    shutil.rmtree(old, ignore_errors=True)
            self.state = "done"
        except Exception as error:
            self.log.append(str(error))
            self.state = "failed"

    def connect(self, address):
        """Uses the addresses of the last upload."""
        export = self.workspace / "export"
        if not export.is_dir():
            raise ValueError("Press “Load game into PLC” first.")
        self.monitor.set_project(load_export(export).variables)
        self.monitor.connect(str(ipaddress.IPv4Address(address)), interval=5.0)

    def status(self):
        return {"state": self.state, "log": list(self.log), "connected": self.monitor.link is not None,
                "uploaded": (self.workspace / "export").is_dir()}
