"""A PLC TCP client talking to a TCP server on this PC, on PLCSIM Advanced.

    python python/workflow_tcp_plcsim.py C:\\Temp\\tcp --download --trust-plc

Creates a project, imports library/tcp/TcpClient.scl with the server's address, builds it,
downloads it to a running PLCSIM Advanced instance, and exchanges telegrams with the PLC.
The instance must be running (TCP/IP mode) with the address given by --plc-ip, and this PC's
adapter to it must have the address given by --pc-ip. Without --download it stops after the build.
"""
import argparse
import socket
import struct
import threading
import time
from pathlib import Path

from tia import Tia

CLIENT = [Path(__file__).resolve().parents[1] / "library" / "tcp" / name for name in ("TcpClient.scl", "TcpClient_DB.db")]
CPU = "OrderNumber:6ES7 511-1AK02-0AB0/V2.8"  # compiles without protection passwords
TELEGRAM = struct.Struct(">ii")  # S7 byte order: two DInt

MAIN = """\
ORGANIZATION_BLOCK "Main"
{{ S7_Optimized_Access := 'TRUE' }}
VERSION : 0.1

BEGIN
   "TcpClient_DB"(ip1 := {0}, ip2 := {1}, ip3 := {2}, ip4 := {3}, port := {port});
END_ORGANIZATION_BLOCK
"""


class Server:
    """Answers each telegram (sequence, echo) with (sequence, 2 * sequence).

    A telegram whose echo is the value sent for an earlier sequence proves that the PLC
    received it, so the data went both ways.
    """

    def __init__(self, host, port):
        self.listener = socket.create_server((host, port))
        self.address = self.listener.getsockname()
        self.telegrams = []  # (sequence, echo)
        self.confirmed = 0
        self.peer = None
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                connection, self.peer = self.listener.accept()
            except OSError:
                return  # closed
            print("PLC connected from %s:%d" % self.peer)
            with connection:
                self._talk(connection)
            print("PLC disconnected")

    def _talk(self, connection):
        pending = b""
        sent = set()
        while True:
            try:
                data = connection.recv(1024)
            except OSError:
                return
            if not data:
                return
            pending += data
            while len(pending) >= TELEGRAM.size:
                sequence, echo = TELEGRAM.unpack_from(pending)
                pending = pending[TELEGRAM.size:]
                self.telegrams.append((sequence, echo))
                self.confirmed += echo in sent
                connection.sendall(TELEGRAM.pack(sequence, 2 * sequence))
                sent.add(2 * sequence)

    def close(self):
        self.listener.close()


def build(tia, directory, args):
    print("Project:", tia.create_project(directory, "TcpDemo"))
    tia.set_simulation(True)
    plc = tia.add_device(CPU, "PLC_1")
    plc.set_ip(args.plc_ip, mask="255.255.255.0")

    main = directory / "Main.scl"
    main.write_text(MAIN.format(*args.pc_ip.split("."), port=args.port), encoding="utf-8-sig")
    plc.import_sources(*CLIENT, main)

    for hardware in (True, False):
        result = plc.compile(hardware=hardware)
        what = "Hardware" if hardware else "Software"
        print(f"{what} compile: {result['errors']} error(s), {result['warnings']} warning(s)")
        if result["errors"]:
            raise SystemExit("\n".join(m["text"] for m in result["messages"]))
    return plc


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("directory", type=Path, help="new project folder")
    parser.add_argument("--download", action="store_true", help="download to the PLCSIM instance")
    parser.add_argument("--trust-plc", action="store_true",
                        help="accept the PLC's certificate, which TIA does not know yet (a simulator you started)")
    parser.add_argument("--plc-ip", default="192.168.10.20")
    parser.add_argument("--pc-ip", default="192.168.10.11", help="this PC, where the server listens")
    parser.add_argument("--port", type=int, default=2000)
    parser.add_argument("--interface", default="Siemens PLCSIM Virtual Ethernet Adapter",
                        help="PC interface for the download (see 'tia interfaces')")
    parser.add_argument("--seconds", type=float, default=60, help="how long to wait for the PLC")
    args = parser.parse_args()
    directory = args.directory.resolve()
    directory.mkdir(parents=True, exist_ok=True)

    server = Server(args.pc_ip, args.port)  # before the download: the PLC connects as it starts
    print("Server listening on %s:%d" % server.address)
    try:
        with Tia() as tia:
            plc = build(tia, directory, args)
            if not args.download:
                print("Built. Pass --download to load it into PLCSIM and communicate.")
                return 0
            result = plc.download("PN/IE", args.interface, confirm=True, target="1 X1",
                                  allow_stop=True, hardware=True, trust_plc=args.trust_plc)
            print(f"Download: {result['state']}, {result['errors']} error(s)")
            if tia.notes.strip():
                print(tia.notes.strip())
            if result["errors"]:
                raise SystemExit("\n".join(m["text"] for m in result["messages"]))

        end = time.monotonic() + args.seconds
        while server.confirmed < 10 and time.monotonic() < end:
            time.sleep(0.5)
        for sequence, echo in server.telegrams[:8]:
            print(f"  from PLC: sequence {sequence}, last value {echo}")
        print(f"{len(server.telegrams)} telegrams received, {server.confirmed} echo a value from this server")
        return 0 if server.confirmed >= 10 else 1
    finally:
        server.close()


if __name__ == "__main__":
    raise SystemExit(main())
