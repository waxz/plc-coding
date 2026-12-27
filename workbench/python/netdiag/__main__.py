import argparse
import json
import sys

from . import analyze, analyze_file, decode, report, write


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m netdiag", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("analyze", help="a capture file (pcap or pcapng, e.g. from Wireshark)")
    command.add_argument("file")
    command.add_argument("--speed", type=int, help="the link's speed in Mbit/s, for the utilisation")
    command.add_argument("--json", action="store_true")
    command = commands.add_parser("capture", help="listen on an adapter (Npcap / libpcap), then analyze")
    command.add_argument("adapter", help="Windows: the adapter's GUID; Linux: its name (eth0)")
    command.add_argument("--seconds", type=float, default=30)
    command.add_argument("--snap", type=int, default=128, help="bytes kept per frame (128: headers only)")
    command.add_argument("-o", "--output", help="also write the frames to this pcap file")
    command.add_argument("--json", action="store_true")
    command = commands.add_parser("scan", help="the devices on a subnet: ping and a TCP connect to industrial ports")
    command.add_argument("subnet", help="e.g. 192.168.0.0/24 (at most 256 addresses)")
    command.add_argument("--ports", help="comma-separated, instead of the industrial default")
    command.add_argument("--rate", type=float, default=20, help="probes per second (default 20)")
    command.add_argument("--json", action="store_true")
    arguments = parser.parse_args(argv)

    if arguments.command == "analyze":
        result = analyze_file(arguments.file, {"speed_mbps": arguments.speed} if arguments.speed else None)
    elif arguments.command == "capture":
        from .capture import capture, link_of
        frames = capture(arguments.adapter, arguments.seconds, arguments.snap)
        if arguments.output:
            write(arguments.output, frames, arguments.snap)
        result = analyze([decode(*f) for f in frames], seconds=arguments.seconds, link=link_of(arguments.adapter))
    else:
        from .scan import findings, scan
        ports = [int(p) for p in arguments.ports.split(",")] if arguments.ports else None
        devices = scan(arguments.subnet, ports, arguments.rate, say=lambda t: print(t, file=sys.stderr))
        if arguments.json:
            print(json.dumps({"devices": devices, "findings": findings(devices)}, indent=1))
        else:
            for d in devices:
                ports = ", ".join(f"{p} {n}" for p, n in d["ports"].items())
                print(f"{d['ip']:15} {d['mac'] or '-':17} {d['vendor'] or '':20} {d['kind']:28} "
                      f"{str(d['ping_ms']) + ' ms' if d['ping_ms'] is not None else '':8} {ports}")
        return 0
    print(json.dumps(result, indent=1) if arguments.json else report(result))
    return 1 if any(f["level"] == "error" for f in result["findings"]) else 0


def run(argv=None):
    try:
        return main(argv)
    except (RuntimeError, ValueError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(run())
