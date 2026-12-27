"""Capture files: read pcap and pcapng (what Wireshark, tshark, tcpdump and pktmon write), write pcap.

    for seconds, frame, length_on_the_wire in read("capture.pcapng"): ...
    write("out.pcap", [(seconds, frame), ...])

Only Ethernet captures (link type 1) are used; other blocks and link types are skipped.
"""
import struct

ETHERNET = 1


def read(path):
    with open(path, "rb") as file:
        data = file.read()
    magic = data[:4]
    if magic in (b"\xd4\xc3\xb2\xa1", b"\xa1\xb2\xc3\xd4", b"\x4d\x3c\xb2\xa1", b"\xa1\xb2\x3c\x4d"):
        yield from _pcap(data)
    elif magic == b"\x0a\x0d\x0d\x0a":
        yield from _pcapng(data)
    else:
        raise ValueError(f"{path}: not a pcap or pcapng file")


def _pcap(data):
    little = data[:4] in (b"\xd4\xc3\xb2\xa1", b"\x4d\x3c\xb2\xa1")
    nano = data[:4] in (b"\x4d\x3c\xb2\xa1", b"\xa1\xb2\x3c\x4d")
    order = "<" if little else ">"
    link = struct.unpack_from(order + "I", data, 20)[0]
    if link != ETHERNET:
        raise ValueError(f"link type {link}: only Ethernet captures are read")
    at = 24
    while at + 16 <= len(data):
        seconds, fraction, captured, original = struct.unpack_from(order + "IIII", data, at)
        at += 16
        yield seconds + fraction / (1e9 if nano else 1e6), data[at:at + captured], original
        at += captured


def _pcapng(data):
    order, links, resolution = "<", {}, {}
    at = 0
    while at + 12 <= len(data):
        kind = struct.unpack_from(order + "I", data, at)[0]
        if kind == 0x0A0D0D0A:  # section header: its byte order
            order = "<" if data[at + 8:at + 12] == b"\x4d\x3c\x2b\x1a" else ">"
            links, resolution = {}, {}
        length = struct.unpack_from(order + "I", data, at + 4)[0]
        if length < 12:
            break
        body = data[at + 8:at + length - 4]
        if kind == 1:  # interface description
            interface = len(links)
            links[interface] = struct.unpack_from(order + "H", body, 0)[0]
            resolution[interface] = 1e-6
            options = body[8:]
            pos = 0
            while pos + 4 <= len(options):
                code, size = struct.unpack_from(order + "HH", options, pos)
                if code == 0:
                    break
                if code == 9 and size >= 1:  # if_tsresol
                    value = options[pos + 4]
                    resolution[interface] = 2 ** -(value & 0x7F) if value & 0x80 else 10 ** -value
                pos += 4 + (size + 3) // 4 * 4
        elif kind == 6:  # enhanced packet
            interface, high, low, captured, original = struct.unpack_from(order + "IIIII", body, 0)
            if links.get(interface) == ETHERNET:
                yield ((high << 32) | low) * resolution.get(interface, 1e-6), body[20:20 + captured], original
        elif kind == 3:  # simple packet
            if links.get(0) == ETHERNET:
                original, = struct.unpack_from(order + "I", body, 0)
                yield 0.0, body[4:], original
        at += length


def write(path, frames, snap=65535):
    """frames: [(seconds, bytes)] or [(seconds, bytes, length on the wire)] as an Ethernet pcap; frames are
    cut to `snap` bytes (headers only with 128)."""
    with open(path, "wb") as out:
        out.write(struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, snap, ETHERNET))
        for seconds, frame, *wire in frames:
            whole = int(seconds)
            kept = frame[:snap]
            original = wire[0] if wire else len(frame)
            out.write(struct.pack("<IIII", whole, int(round((seconds - whole) * 1e6)), len(kept), original))
            out.write(kept)
