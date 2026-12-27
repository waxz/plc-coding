"""Frames into what the analysis needs: Ethernet (with VLAN tags), ARP, IPv4, ICMP, TCP, UDP, PROFINET
RT, and the request/response identity of S7comm (TCP 102) and Modbus TCP (502). Headers only: a capture
of 128 bytes per frame is enough, and payloads are not kept.
"""
import struct
from dataclasses import dataclass

PROFINET = 0x8892
ARP = 0x0806
IPV4 = 0x0800
VLAN = (0x8100, 0x88A8)


@dataclass
class Packet:
    time: float
    length: int                 # on the wire, as captured (snap length may cut it)
    src_mac: str
    dst_mac: str
    ethertype: int
    vlan: int = None
    src: str = None             # IPv4
    dst: str = None
    proto: int = None           # 6 TCP, 17 UDP, 1 ICMP
    ttl: int = None
    fragment: bool = False
    sport: int = None
    dport: int = None
    seq: int = None
    ack: int = None
    flags: int = 0              # TCP flags
    window: int = None
    payload: int = 0            # TCP/UDP payload length, from the IP header (not the snap length)
    icmp_type: int = None
    icmp_code: int = None
    arp_op: int = None          # 1 request, 2 reply
    arp_sender_ip: str = None
    arp_sender_mac: str = None
    arp_target_ip: str = None
    pn_frame_id: int = None     # PROFINET
    s7: tuple = None            # (rosctr, pdu ref)
    modbus: tuple = None        # (transaction id, function)

    @property
    def broadcast(self):
        return self.dst_mac == "ff:ff:ff:ff:ff:ff"

    @property
    def multicast(self):
        return int(self.dst_mac[:2], 16) & 1 == 1 and not self.broadcast


FIN, SYN, RST, PSH, ACK = 0x01, 0x02, 0x04, 0x08, 0x10


def mac(raw):
    return ":".join(f"{b:02x}" for b in raw)


def ip(raw):
    return ".".join(str(b) for b in raw)


def decode(time, frame, wire=None):
    """wire: the frame's length on the wire, when the capture kept only its start."""
    if len(frame) < 14:
        return None
    packet = Packet(time, wire or len(frame), mac(frame[6:12]), mac(frame[0:6]), struct.unpack_from(">H", frame, 12)[0])
    at = 14
    while packet.ethertype in VLAN and len(frame) >= at + 4:
        packet.vlan = struct.unpack_from(">H", frame, at)[0] & 0x0FFF
        packet.ethertype = struct.unpack_from(">H", frame, at + 2)[0]
        at += 4
    if packet.ethertype == PROFINET and len(frame) >= at + 2:
        packet.pn_frame_id = struct.unpack_from(">H", frame, at)[0]
    elif packet.ethertype == ARP and len(frame) >= at + 28:
        packet.arp_op = struct.unpack_from(">H", frame, at + 6)[0]
        packet.arp_sender_mac = mac(frame[at + 8:at + 14])
        packet.arp_sender_ip = ip(frame[at + 14:at + 18])
        packet.arp_target_ip = ip(frame[at + 24:at + 28])
    elif packet.ethertype == IPV4 and len(frame) >= at + 20:
        header = (frame[at] & 0x0F) * 4
        total, = struct.unpack_from(">H", frame, at + 2)
        flags_offset, = struct.unpack_from(">H", frame, at + 6)
        packet.fragment = bool(flags_offset & 0x2000) or (flags_offset & 0x1FFF) != 0
        packet.ttl, packet.proto = frame[at + 8], frame[at + 9]
        packet.src, packet.dst = ip(frame[at + 12:at + 16]), ip(frame[at + 16:at + 20])
        packet.length = max(packet.length, at + total)  # the length on the wire, even when the capture was cut
        body = at + header
        if packet.proto == 6 and len(frame) >= body + 20:
            packet.sport, packet.dport, packet.seq, packet.ack = struct.unpack_from(">HHII", frame, body)
            offset = (frame[body + 12] >> 4) * 4
            packet.flags = frame[body + 13]
            packet.window, = struct.unpack_from(">H", frame, body + 14)
            packet.payload = max(0, total - header - offset)
            data = body + offset
            if packet.payload and 102 in (packet.sport, packet.dport):
                packet.s7 = _s7(frame, data)
            elif packet.payload and 502 in (packet.sport, packet.dport) and len(frame) >= data + 8:
                transaction, = struct.unpack_from(">H", frame, data)
                packet.modbus = (transaction, frame[data + 7])
        elif packet.proto == 17 and len(frame) >= body + 8:
            packet.sport, packet.dport, length = struct.unpack_from(">HHH", frame, body)
            packet.payload = max(0, length - 8)
        elif packet.proto == 1 and len(frame) >= body + 2:
            packet.icmp_type, packet.icmp_code = frame[body], frame[body + 1]
    return packet


def _s7(frame, at):
    """(ROSCTR, PDU reference) of an S7comm PDU inside TPKT/COTP data, or None."""
    if len(frame) < at + 7 or frame[at] != 3:  # TPKT version 3
        return None
    cotp = at + 4
    length = frame[cotp]
    if frame[cotp + 1] != 0xF0:  # COTP data (DT); connection setup has no S7 PDU
        return None
    s7 = cotp + 1 + length
    if len(frame) < s7 + 6 or frame[s7] != 0x32:
        return None
    rosctr = frame[s7 + 1]
    reference, = struct.unpack_from(">H", frame, s7 + 4)
    return rosctr, reference
