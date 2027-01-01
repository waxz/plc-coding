"""What a running simulation takes: the cycle, the data blocks, the areas its tags use, this PC's memory."""
import ctypes
import os
import sys
from pathlib import Path

from .values import Unsupported


def process_bytes():
    """The memory this process holds now, or None where it can't be told."""
    try:
        if os.name == "nt":
            from ctypes import wintypes

            class Counters(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD), ("peak", ctypes.c_size_t),
                            ("working", ctypes.c_size_t), ("rest", ctypes.c_size_t * 6)]

            current = ctypes.windll.kernel32.GetCurrentProcess
            current.restype = wintypes.HANDLE
            read = ctypes.windll.psapi.GetProcessMemoryInfo
            read.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
            found = Counters(cb=ctypes.sizeof(Counters))
            return found.working if read(current(), ctypes.byref(found), found.cb) else None
        if sys.platform.startswith("linux"):
            return int(Path("/proc/self/statm").read_text().split()[1]) * os.sysconf("SC_PAGE_SIZE")
    except (OSError, AttributeError, ValueError, IndexError):
        return None
    return None


def sizes(cpu):
    """What does not change while it runs."""
    from .s7 import fields
    data, unknown = 0, 0
    for db in cpu.dbs.values():
        try:
            data += fields(db)[1]
        except Unsupported:
            unknown += 1
    areas = {"I": 0, "Q": 0, "M": 0}
    for tag in cpu.program.tags.values():
        if tag.address is not None and tag.address.area in areas:
            bits = tag.address.bits
            areas[tag.address.area] = max(areas[tag.address.area], (tag.address.first + bits + 7) // 8)
    files = {str(block.file) for block in cpu.program.blocks.values() if getattr(block, "file", "")}
    program = sum(Path(f).stat().st_size for f in files if Path(f).is_file())
    return {"data_bytes": data, "data_unknown": unknown, "data_limit": cpu.meter.type.data_bytes if cpu.meter else None,
            "cpu": cpu.meter.type.name if cpu.meter else None, "areas": areas, "program_bytes": program,
            "blocks": len(cpu.program.blocks)}
