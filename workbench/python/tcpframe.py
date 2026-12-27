"""The PC side of the TcpFrame library (library/tcpframe): the same frames, a stream parser, and a test
server that answers the demo PLC program (examples/tcpframe) and can make TCP's habits worse on purpose.

    frame:  16#A5 16#5A | length (UInt, big-endian, <= 1018) | payload | CRC-16/CCITT-FALSE(length + payload)

    python -m tcpframe serve [--host 0.0.0.0] [--port 2000] [--mode normal|split|coalesce|junk|all]

Modes, for each reply to a demo telegram:
    normal    one send per frame
    split     the frame in pieces of 1 to 3 bytes, 2 ms apart (fragmentation)
    coalesce  replies two at a time in one send: reply n waits for request n+1 (coalescing)
    junk      5 to 20 bytes of rubbish before each frame, a false header with a bad CRC among them
    all       junk, then coalesce, then split
"""
import argparse
import random
import socket
import socketserver
import struct
import sys
import threading
import time

HEADER = b"\xA5\x5A"
MAX_PAYLOAD = 1018


def crc16(data, crc=0xFFFF):
    """CRC-16/CCITT-FALSE: crc16(b"123456789") == 0x29B1."""
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else (crc << 1)
            crc &= 0xFFFF
    return crc


def encode(payload):
    if len(payload) > MAX_PAYLOAD:
        raise ValueError(f"a payload has at most {MAX_PAYLOAD} bytes")
    body = struct.pack(">H", len(payload)) + bytes(payload)
    return HEADER + body + struct.pack(">H", crc16(body))


class Parser:
    """Frames out of a byte stream, with the PLC receiver's rules: resynchronise one byte at a time."""

    def __init__(self):
        self.buffer = bytearray()
        self.stats = {"frames": 0, "crc_errors": 0, "length_errors": 0, "dropped": 0}

    def feed(self, data):
        self.buffer += data
        frames = []
        while True:
            start = self.buffer.find(HEADER)
            if start < 0:
                keep = 1 if self.buffer[-1:] == HEADER[:1] else 0
                self.stats["dropped"] += len(self.buffer) - keep
                del self.buffer[:len(self.buffer) - keep]
                return frames
            if start:
                self.stats["dropped"] += start
                del self.buffer[:start]
            if len(self.buffer) < 4:
                return frames
            length = struct.unpack_from(">H", self.buffer, 2)[0]
            if length > MAX_PAYLOAD:
                self.stats["length_errors"] += 1
                self.stats["dropped"] += 1
                del self.buffer[:1]
                continue
            if len(self.buffer) < length + 6:
                return frames
            body = bytes(self.buffer[2:4 + length])
            if crc16(body) != struct.unpack_from(">H", self.buffer, 4 + length)[0]:
                self.stats["crc_errors"] += 1
                self.stats["dropped"] += 1
                del self.buffer[:1]
                continue
            frames.append(body[2:])
            self.stats["frames"] += 1
            del self.buffer[:length + 6]


# ---- the demo telegram (examples/tcpframe/src/TcpDemo_typeTelegram.udt), laid out by hand ----
TELEGRAM_SIZE = 32


def pack_telegram(t):
    flags = (1 if t["enable"] else 0) | (2 if t["reverse"] else 0)
    text = t["text"].encode("latin-1")[:10]
    return (struct.pack(">HIfBB4h", t["cmd"], t["seq"], t["setpoint"], flags, t["mode"], *t["values"])
            + bytes([10, len(text)]) + text.ljust(10, b"\0"))


def unpack_telegram(data):
    if len(data) != TELEGRAM_SIZE:
        raise ValueError(f"a telegram has {TELEGRAM_SIZE} bytes, not {len(data)}")
    cmd, seq, setpoint, flags, mode, *values = struct.unpack_from(">HIfBB4h", data)
    length = min(data[21], 10)
    return {"cmd": cmd, "seq": seq, "setpoint": setpoint, "enable": bool(flags & 1), "reverse": bool(flags & 2),
            "mode": mode, "values": values, "text": data[22:22 + length].decode("latin-1")}


def reply_to(request):
    """What the server answers: cmd 2, setpoint doubled, values reversed, enable inverted, text "ok"."""
    return {**request, "cmd": 2, "setpoint": request["setpoint"] * 2, "values": list(reversed(request["values"])),
            "enable": not request["enable"], "text": "ok"}


# ---- the server ----
class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, address, mode="normal", seed=1):
        super().__init__(address, Handler)
        self.mode, self.random = mode, random.Random(seed)
        self.stats = {"connections": 0, "requests": 0, "replies": 0, "bad_requests": 0, "parser": {}}

    def log(self, text):
        print(text, flush=True)


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        server, sock = self.server, self.request
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        server.stats["connections"] += 1
        parser, held = Parser(), []
        while True:
            try:
                data = sock.recv(4096)
            except OSError:
                break
            if not data:
                break
            for payload in parser.feed(data):
                try:
                    request = unpack_telegram(payload)
                except ValueError:
                    server.stats["bad_requests"] += 1
                    continue
                server.stats["requests"] += 1
                frame = encode(pack_telegram(reply_to(request)))
                self.send(frame, held)
            server.stats["parser"] = dict(parser.stats)

    def send(self, frame, held):
        server, sock, mode = self.server, self.request, self.server.mode
        pieces = [frame]
        if mode in ("junk", "all"):
            rubbish = bytes(server.random.randrange(256) for _ in range(server.random.randrange(5, 21)))
            false_header = HEADER + struct.pack(">H", 4) + b"\x01\x02\x03\x04\xBE\xEF"  # bad CRC
            pieces = [rubbish[:3] + false_header + rubbish[3:] + frame]
        if mode in ("coalesce", "all"):
            held.append(pieces[0])
            if len(held) < 2:
                return
            pieces = [b"".join(held)]
            held.clear()
        data = pieces[0]
        if mode in ("split", "all"):
            at = 0
            while at < len(data):
                size = server.random.randrange(1, 4)
                sock.sendall(data[at:at + size])
                at += size
                time.sleep(0.002)
        else:
            sock.sendall(data)
        server.stats["replies"] += data.count(HEADER + b"\x00\x20")  # frames of 32-byte payloads


def serve(host="0.0.0.0", port=2000, mode="normal"):
    """A server in a thread: (server, thread). server.shutdown() stops it."""
    server = Server((host, port), mode)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m tcpframe", description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("serve")
    command.add_argument("--host", default="0.0.0.0")
    command.add_argument("--port", type=int, default=2000)
    command.add_argument("--mode", choices=("normal", "split", "coalesce", "junk", "all"), default="normal")
    arguments = parser.parse_args(argv)
    server = Server((arguments.host, arguments.port), arguments.mode)
    print(f"tcpframe: serving on {arguments.host}:{arguments.port}, mode {arguments.mode}", flush=True)
    try:
        last = None
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        while True:
            time.sleep(2)
            shown = (server.stats["requests"], server.stats["replies"])
            if shown != last:
                print(f"  requests {server.stats['requests']}, replies {server.stats['replies']}, "
                      f"bad {server.stats['bad_requests']}, parser {server.stats['parser']}", flush=True)
                last = shown
    except KeyboardInterrupt:
        server.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
