"""Listening to a network adapter: passive, it sends nothing. Uses Npcap on Windows (as TIA and
Wireshark install it) and libpcap on Linux (root or the capture capability needed), through ctypes, so
nothing else has to be installed.

    frames = capture(adapter, seconds=30, snap=128, limit=200_000)   # [(time, frame, length on the wire)]

snap=128 keeps the headers only: enough for every check in analyze.py, and payloads (which may hold
passwords of plain-text protocols) are not kept.

What a PC sees depends on where it is plugged: a switch forwards to it only its own traffic, broadcasts
and multicasts. To see two other devices talk, use a switch's mirror (SPAN) port or a TAP.
"""
import ctypes
import ctypes.util
import os
import platform
import time
from pathlib import Path

MAX_SECONDS, MAX_FRAMES = 300, 1_000_000


class _Header(ctypes.Structure):
    _fields_ = [("seconds", ctypes.c_long), ("microseconds", ctypes.c_long),
                ("captured", ctypes.c_uint), ("length", ctypes.c_uint)]


def _library():
    if platform.system() == "Windows":
        npcap = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "Npcap" / "wpcap.dll"
        if not npcap.is_file():
            raise RuntimeError("Npcap is not installed (TIA Portal and Wireshark bring it)")
        return ctypes.CDLL(str(npcap)), "\\Device\\NPF_{}"
    name = ctypes.util.find_library("pcap")
    if not name:
        raise RuntimeError("libpcap is not installed (apt install libpcap0.8)")
    return ctypes.CDLL(name), "{}"


def capture(adapter, seconds=30.0, snap=128, limit=200_000, stop=None):
    """Frames seen on the adapter (Windows: its GUID; Linux: its name) for `seconds`."""
    seconds, limit = min(float(seconds), MAX_SECONDS), min(int(limit), MAX_FRAMES)
    lib, pattern = _library()
    lib.pcap_open_live.restype = ctypes.c_void_p
    lib.pcap_open_live.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_char_p]
    lib.pcap_next_ex.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.POINTER(_Header)),
                                 ctypes.POINTER(ctypes.POINTER(ctypes.c_ubyte))]
    lib.pcap_close.argtypes = [ctypes.c_void_p]
    error = ctypes.create_string_buffer(256)
    # Windows: the adapter's GUID, written with its braces (\Device\NPF_{...}), as webmon/scan.py does
    device = pattern.format("{" + adapter.strip("{}") + "}" if platform.system() == "Windows" else adapter)
    handle = lib.pcap_open_live(device.encode(), int(snap), 1, 100, error)  # promiscuous, 100 ms read timeout
    if not handle:
        raise RuntimeError(f"cannot listen on {adapter}: {error.value.decode(errors='replace')}")
    frames = []
    header, data = ctypes.POINTER(_Header)(), ctypes.POINTER(ctypes.c_ubyte)()
    end = time.monotonic() + seconds
    try:
        while time.monotonic() < end and len(frames) < limit and not (stop and stop()):
            result = lib.pcap_next_ex(handle, ctypes.byref(header), ctypes.byref(data))
            if result == 1:
                h = header.contents
                frames.append((h.seconds + h.microseconds / 1e6, ctypes.string_at(data, h.captured), h.length))
            elif result < 0:
                break
    finally:
        lib.pcap_close(handle)
    return frames


def link_of(adapter):
    """{speed_mbps, full_duplex} of a Windows adapter (by name or GUID), or {} where unknown."""
    if platform.system() != "Windows":
        try:
            speed = int(Path(f"/sys/class/net/{adapter}/speed").read_text())
            duplex = Path(f"/sys/class/net/{adapter}/duplex").read_text().strip()
            return {"speed_mbps": speed, "full_duplex": duplex == "full"} if speed > 0 else {}
        except (OSError, ValueError):
            return {}
    import json
    import subprocess
    script = ("Get-NetAdapter | Where-Object { $_.InterfaceGuid -eq '" + "{" + adapter.strip("{}") + "}'"
              " -or $_.Name -eq '" + adapter.replace("'", "''") + "' } | Select-Object -First 1 |"
              " ForEach-Object { [pscustomobject]@{ speed = $_.Speed; duplex = [string]$_.FullDuplex } } | ConvertTo-Json")
    done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                          capture_output=True, text=True, timeout=30)
    try:
        found = json.loads(done.stdout or "{}")
        return {"speed_mbps": int(found["speed"]) // 1_000_000, "full_duplex": found["duplex"].lower() == "true"}
    except (ValueError, KeyError, TypeError, AttributeError):
        return {}
