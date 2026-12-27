"""netdiag: why an automation network is slow or a device is not reached. Passive capture and analysis
(analyze.py), a careful subnet scan (scan.py), capture files in and out (pcapfile.py).

    python -m netdiag analyze capture.pcapng
    python -m netdiag capture <adapter> --seconds 30 -o capture.pcap
    python -m netdiag scan 192.168.0.0/24
"""
from .analyze import analyze, report
from .packets import decode
from .pcapfile import read, write


def analyze_file(path, link=None):
    return analyze([decode(t, f, w) for t, f, w in read(path)], link=link)


__all__ = ["analyze", "analyze_file", "decode", "read", "report", "write"]
