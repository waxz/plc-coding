"""Finds PROFINET devices on one network interface, the way TIA's "accessible devices" does.

It sends a DCP "identify all" (a layer 2 multicast, so devices without a usable IP answer too) and
collects the answers. Sending raw frames needs Npcap, which TIA or Wireshark installations bring.
"""
import ctypes
import json
import os
import struct
import subprocess
import time
from pathlib import Path

MULTICAST = bytes.fromhex("010ecf000000")
ETHERTYPE = 0x8892
ROLES = {0x01: "IO device", 0x02: "IO controller", 0x04: "IO multidevice", 0x08: "IO supervisor"}
NPCAP = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "Npcap"


_listed = []  # the last list, so that a scan does not have to read the adapters again


def interfaces():
    """Adapters that are up: [{id, name, description, mac, addresses}]."""
    script = ("$ip = Get-NetIPAddress -AddressFamily IPv4; Get-NetAdapter | Where-Object Status -eq 'Up' | ForEach-Object {"
              " $i = $_.ifIndex; [pscustomobject]@{ id=$_.InterfaceGuid; name=$_.Name; description=$_.InterfaceDescription;"
              " mac=$_.MacAddress; addresses=@($ip | Where-Object InterfaceIndex -eq $i | ForEach-Object IPAddress) } }"
              " | ConvertTo-Json -Depth 3")
    done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                          capture_output=True, text=True, timeout=30)
    if done.returncode:
        raise ValueError(f"cannot list the network interfaces: {done.stderr.strip()}")
    found = json.loads(done.stdout or "[]")
    found = found if isinstance(found, list) else [found]
    # a tunnel without a hardware address cannot carry PROFINET
    _listed[:] = sorted((a for a in found if a["mac"]), key=lambda a: a["name"])
    return list(_listed)


def request(source, xid):
    """The identify-all frame: every device answers, after up to 1.28 s of random delay."""
    block = struct.pack(">BBH", 0xFF, 0xFF, 0)
    header = struct.pack(">HBBIHH", 0xFEFE, 5, 0, xid, 0x0080, len(block))
    return (MULTICAST + source + struct.pack(">H", ETHERTYPE) + header + block).ljust(60, b"\0")


def parse(frame, xid):
    """The device behind an identify answer to our request, or None for any other frame."""
    offset = 12
    if frame[offset:offset + 2] == b"\x81\x00":  # VLAN tag
        offset += 4
    if frame[offset:offset + 2] != struct.pack(">H", ETHERTYPE) or len(frame) < offset + 14:
        return None
    frame_id, service, kind, answered, _, length = struct.unpack_from(">HBBIHH", frame, offset + 2)
    if (frame_id, service, kind, answered) != (0xFEFF, 5, 1, xid):
        return None
    device = {"mac": "-".join(f"{b:02X}" for b in frame[6:12]), "name": "", "type": "", "ip": "",
              "mask": "", "gateway": "", "vendor": "", "role": ""}
    position, end = offset + 14, min(offset + 14 + length, len(frame))
    while position + 4 <= end:
        option, sub, size = struct.unpack_from(">BBH", frame, position)
        value = frame[position + 6:position + 4 + size]  # after the 2 bytes of block info
        if (option, sub) == (2, 1):
            device["type"] = value.decode("utf-8", "replace")
        elif (option, sub) == (2, 2):
            device["name"] = value.decode("utf-8", "replace")
        elif (option, sub) == (2, 3) and len(value) >= 4:
            device["vendor"] = "{:04X}:{:04X}".format(*struct.unpack_from(">HH", value))
        elif (option, sub) == (2, 4) and value:
            device["role"] = ", ".join(text for bit, text in ROLES.items() if value[0] & bit)
        elif (option, sub) == (1, 2) and len(value) >= 12:
            for i, key in enumerate(("ip", "mask", "gateway")):
                device[key] = ".".join(str(b) for b in value[4 * i:4 * i + 4])
        position += 4 + size + size % 2
    return device


class _Header(ctypes.Structure):
    _fields_ = [("seconds", ctypes.c_long), ("microseconds", ctypes.c_long),
                ("captured", ctypes.c_uint), ("length", ctypes.c_uint)]


class Npcap:
    def __init__(self, adapter):
        if not (NPCAP / "wpcap.dll").is_file():
            raise ValueError("Scanning needs Npcap (it comes with Wireshark): it is not installed.")
        os.add_dll_directory(str(NPCAP))
        self.lib = ctypes.CDLL(str(NPCAP / "wpcap.dll"))
        self.lib.pcap_open_live.restype = ctypes.c_void_p
        self.lib.pcap_sendpacket.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        self.lib.pcap_next_ex.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.POINTER(_Header)),
                                          ctypes.POINTER(ctypes.POINTER(ctypes.c_ubyte))]
        self.lib.pcap_close.argtypes = [ctypes.c_void_p]
        error = ctypes.create_string_buffer(256)
        self.handle = self.lib.pcap_open_live(f"\\Device\\NPF_{adapter}".encode(), 2000, 1, 100, error)
        if not self.handle:
            raise ValueError(f"cannot open the interface: {error.value.decode(errors='replace')}")

    def send(self, frame):
        if self.lib.pcap_sendpacket(self.handle, frame, len(frame)):
            raise ValueError("cannot send on this interface")

    def receive(self):
        header, data = ctypes.POINTER(_Header)(), ctypes.POINTER(ctypes.c_ubyte)()
        if self.lib.pcap_next_ex(self.handle, ctypes.byref(header), ctypes.byref(data)) != 1:
            return None
        return ctypes.string_at(data, header.contents.captured)

    def close(self):
        self.lib.pcap_close(self.handle)


def identify(adapter, mac, seconds=3.0, port=Npcap):
    """Scans from the adapter (its GUID) with its hardware address; devices sorted by IP."""
    xid = int.from_bytes(os.urandom(4), "big")
    link = port(adapter)
    try:
        link.send(request(bytes.fromhex(mac.replace("-", "").replace(":", "")), xid))
        found, deadline = {}, time.monotonic() + seconds
        while time.monotonic() < deadline:
            frame = link.receive()
            device = frame and parse(frame, xid)
            if device:
                found[device["mac"]] = device
    finally:
        link.close()
    return sorted(found.values(), key=lambda d: (tuple(int(p) for p in d["ip"].split(".")) if d["ip"] else (), d["mac"]))


def scan(adapter_id):
    """Only an interface from our own list is accepted: the id comes from the page."""
    chosen = next((a for a in _listed or interfaces() if a["id"] == adapter_id), None)
    if chosen is None:
        raise ValueError("choose an interface that is up")
    return {"interface": chosen, "devices": identify(chosen["id"], chosen["mac"])}
