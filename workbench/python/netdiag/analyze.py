"""What a capture says about a network: the numbers, then findings, most serious first, each with the
evidence and what usually causes it.

    result = analyze(packets, seconds=None, link={"speed_mbps": 100, "full_duplex": True})
    result["findings"]   [{level, topic, text, remedy}]
    result["summary"]    totals, rates, protocols, top talkers
    result["tcp"]        per connection: packets, retransmissions, zero windows, resets, handshake time
    result["s7"], ["modbus"]   response times per PLC
    result["profinet"]   cyclic frame interval and gaps per device

Thresholds are rules of thumb for automation networks, written next to each check; they say where to
look, not what is certain.
"""
import statistics
from collections import Counter, defaultdict

from .packets import ACK, FIN, RST, SYN

BROADCAST_WARN, BROADCAST_ERROR = 300, 2000     # broadcast + multicast frames per second (not PROFINET)
ARP_WARN = 50                                   # ARP frames per second
RETRANS_WARN, RETRANS_ERROR = 0.01, 0.05        # share of a connection's data segments sent again
S7_WARN_MS, S7_ERROR_MS = 100, 500              # 95th percentile of S7 response time
MODBUS_WARN_MS, MODBUS_ERROR_MS = 100, 500
PN_GAP = 3.0                                    # a PROFINET cyclic gap this many times the usual interval
UTILISATION_WARN = 0.5                          # share of the link's speed
TINY_RATE, TINY_BYTES = 50, 8                   # data segments per second, average payload bytes


def _percentile(values, share):
    ordered = sorted(values)
    if not ordered:
        return None
    return ordered[min(len(ordered) - 1, int(round(share * (len(ordered) - 1))))]


def _not_after(a, b):
    """Sequence number a is at or before b (modulo 2**32)."""
    return ((b - a) & 0xFFFFFFFF) < 0x80000000


def _ms(value):
    return None if value is None else round(value * 1000, 1)


def analyze(packets, seconds=None, link=None):
    packets = [p for p in packets if p is not None]
    findings = []

    def say(level, topic, text, remedy=""):
        findings.append({"level": level, "topic": topic, "text": text, "remedy": remedy})

    if not packets:
        say("warning", "capture", "no frames were captured",
            "check the adapter, that the capture had rights (Npcap, or root on Linux), and that traffic passes "
            "this port (a switch only forwards to a PC what is meant for it: use a mirror port or a TAP)")
        return {"findings": findings, "summary": {"frames": 0}, "tcp": [], "s7": [], "modbus": [], "profinet": []}

    start, end = packets[0].time, packets[-1].time
    duration = seconds or max(end - start, 1e-3)
    total_bytes = sum(p.length for p in packets)
    protocols = Counter()
    for p in packets:
        if p.pn_frame_id is not None:
            protocols["PROFINET"] += 1
        elif p.arp_op:
            protocols["ARP"] += 1
        elif p.s7:
            protocols["S7comm"] += 1
        elif p.modbus:
            protocols["Modbus TCP"] += 1
        elif p.proto == 6:
            protocols["TCP " + str(min(p.sport, p.dport))] += 1
        elif p.proto == 17:
            protocols["UDP " + str(min(p.sport, p.dport))] += 1
        elif p.proto == 1:
            protocols["ICMP"] += 1
        else:
            protocols[f"EtherType 16#{p.ethertype:04X}"] += 1
    talkers = Counter()
    for p in packets:
        talkers[p.src or p.src_mac] += p.length
    summary = {
        "frames": len(packets), "seconds": round(duration, 3), "bytes": total_bytes,
        "frames_per_s": round(len(packets) / duration, 1), "mbit_per_s": round(total_bytes * 8 / duration / 1e6, 3),
        "protocols": dict(protocols.most_common(12)),
        "top_talkers": [{"who": who, "bytes": n, "share": round(n / total_bytes, 3)} for who, n in talkers.most_common(5)],
        "vlans": sorted({p.vlan for p in packets if p.vlan is not None}),
    }

    # ---- the link ----
    if link:
        speed = link.get("speed_mbps")
        if speed:
            use = summary["mbit_per_s"] / speed
            summary["utilisation"] = round(use, 3)
            if speed <= 10:
                say("warning", "link", f"the PC's link runs at {speed} Mbit/s",
                    "a 10 Mbit/s link is usually a bad cable, a wrong auto-negotiation or an old hub")
            if use > UTILISATION_WARN:
                say("warning", "link", f"the capture used {use:.0%} of the PC's {speed} Mbit/s link",
                    "the link is busy: find the top talkers below")
        if link.get("full_duplex") is False:
            say("error", "link", "the PC's link is half duplex",
                "half duplex on a switched network is nearly always a duplex mismatch: set both ends to "
                "auto-negotiation (or both to the same fixed speed and duplex). It causes collisions and "
                "TCP retransmissions")

    # ---- broadcast, multicast, ARP, duplicate addresses ----
    flood = [p for p in packets if (p.broadcast or p.multicast) and p.pn_frame_id is None]
    rate = len(flood) / duration
    summary["broadcast_per_s"] = round(rate, 1)
    if rate > BROADCAST_ERROR:
        say("error", "broadcast", f"{rate:.0f} broadcast/multicast frames per second",
            "a broadcast storm: usually a network loop (two cables between switches without spanning tree), "
            "or a faulty device. Every device must look at each of these frames, which slows PLCs down")
    elif rate > BROADCAST_WARN:
        say("warning", "broadcast", f"{rate:.0f} broadcast/multicast frames per second",
            "more than an automation network usually has: look at who sends them (summary, top talkers)")
    arps = [p for p in packets if p.arp_op]
    if arps and len(arps) / duration > ARP_WARN:
        senders = Counter(p.arp_sender_ip for p in arps).most_common(3)
        say("warning", "arp", f"{len(arps) / duration:.0f} ARP frames per second (most from "
                              + ", ".join(f"{ip} ({n})" for ip, n in senders) + ")",
            "a device searching for many addresses (a scan), or addresses that keep expiring")
    owners = defaultdict(set)
    for p in arps:
        if p.arp_sender_ip and p.arp_sender_ip != "0.0.0.0":
            owners[p.arp_sender_ip].add(p.arp_sender_mac)
    for address, macs in sorted(owners.items()):
        if len(macs) > 1:
            say("error", "duplicate ip", f"{address} is answered by {len(macs)} devices: {', '.join(sorted(macs))}",
                "an IP address used twice: connections to it break or go to the wrong device. Give each device "
                "its own address")

    # ---- TCP connections ----
    flows = {}
    for p in packets:
        if p.proto != 6 or p.sport is None:
            continue
        key = tuple(sorted([(p.src, p.sport), (p.dst, p.dport)]))
        flow = flows.setdefault(key, {"a": key[0], "b": key[1], "packets": 0, "bytes": 0, "data": 0,
                                      "retransmissions": 0, "zero_windows": 0, "resets": 0, "dup_acks": 0, "_payload": 0,
                                      "_next": {}, "_last_ack": {}, "_syn": None, "handshake_ms": None,
                                      "_first": p.time, "_last": p.time})
        flow["packets"] += 1
        flow["bytes"] += p.length
        flow["_last"] = p.time
        side = (p.src, p.sport)
        if p.flags & SYN and not p.flags & ACK:
            flow["_syn"] = p.time
        elif p.flags & SYN and p.flags & ACK and flow["_syn"] is not None and flow["handshake_ms"] is None:
            flow["handshake_ms"] = _ms(p.time - flow["_syn"])
        if p.flags & RST:
            flow["resets"] += 1
        if p.window == 0 and not p.flags & (RST | SYN | FIN):
            flow["zero_windows"] += 1
        if p.payload:
            flow["data"] += 1
            flow["_payload"] += p.payload
            expected = flow["_next"].get(side)
            end = (p.seq + p.payload) & 0xFFFFFFFF
            if expected is not None and _not_after(end, expected):
                flow["retransmissions"] += 1  # ends at or before what this side already sent
            else:
                flow["_next"][side] = end
        elif p.flags & ACK and not p.flags & (SYN | FIN | RST):
            last = flow["_last_ack"].get(side)
            if last == (p.ack, p.window):
                flow["dup_acks"] += 1
            flow["_last_ack"][side] = (p.ack, p.window)
    tcp = []
    for flow in flows.values():
        row = {k: v for k, v in flow.items() if not k.startswith("_") or k == "_payload"}
        row["a"], row["b"] = f"{flow['a'][0]}:{flow['a'][1]}", f"{flow['b'][0]}:{flow['b'][1]}"
        row["retransmission_share"] = round(flow["retransmissions"] / flow["data"], 4) if flow["data"] else 0.0
        row["seconds"] = round(flow["_last"] - flow["_first"], 3)
        tcp.append(row)
    tcp.sort(key=lambda r: (-r["retransmissions"], -r["bytes"]))
    for row in tcp:
        share, pair = row["retransmission_share"], f"{row['a']} ↔ {row['b']}"
        if row["data"] >= 20 and share > RETRANS_ERROR:
            say("error", "tcp", f"{share:.1%} of the data on {pair} was sent again ({row['retransmissions']} of {row['data']})",
                "packets are being lost: a bad cable or connector, a duplex mismatch, an overloaded switch "
                "port, or electrical noise. Check the port counters (CRC errors) of the switch on this path")
        elif row["data"] >= 20 and share > RETRANS_WARN:
            say("warning", "tcp", f"{share:.1%} of the data on {pair} was sent again ({row['retransmissions']} of {row['data']})",
                "some packet loss on this path")
        if row["zero_windows"]:
            say("warning", "tcp", f"{pair}: the receiver said 'zero window' {row['zero_windows']} times",
                "the receiving side cannot read fast enough (a slow application, a busy PLC, a full buffer): "
                "the network is not the bottleneck here")
        if row["resets"] >= 3:
            say("warning", "tcp", f"{pair}: {row['resets']} resets",
                "connections refused or torn down: a closed port, a device restarting, or a firewall")
        average = row["_payload"] / row["data"] if row["data"] else 0
        if row["seconds"] > 0 and row["data"] / row["seconds"] > TINY_RATE and average < TINY_BYTES:
            say("info", "tcp", f"{pair}: {row['data'] / row['seconds']:.0f} data segments per second of {average:.1f} "
                               f"bytes on average", "a sender that writes a few bytes at a time (no buffering, "
                               "Nagle off): many frames for little data, more work for the PLC and the network. "
                               "Send whole telegrams at once")
        if row["handshake_ms"] and row["handshake_ms"] > 100:
            say("warning", "tcp", f"{pair}: the connection took {row['handshake_ms']} ms to answer",
                "a slow or distant partner; on a local network this should be a few ms")

    # ---- S7 and Modbus response times ----
    def timings(kind, request_of, response_of, warn, error, name):
        asked, rows = {}, defaultdict(list)
        for p in packets:
            key = request_of(p)
            if key:
                asked[(p.src, p.dst, key)] = p.time
                continue
            key = response_of(p)
            if key:
                sent = asked.pop((p.dst, p.src, key), None)
                if sent is not None:
                    rows[p.src].append(p.time - sent)
        found = []
        for server, delays in sorted(rows.items()):
            p95 = _percentile(delays, 0.95)
            found.append({"server": server, "requests": len(delays), "median_ms": _ms(statistics.median(delays)),
                          "p95_ms": _ms(p95), "max_ms": _ms(max(delays))})
            if p95 * 1000 > error:
                say("error", kind, f"{name} answers from {server} take {_ms(p95)} ms (95th percentile, "
                                   f"{len(delays)} requests; median {_ms(statistics.median(delays))} ms)",
                    "the PLC answers slowly: its communication load (the CPU's 'Cycle load due to "
                    "communication' setting), a long cycle time, or too many connections. Compare with the "
                    "network: if TCP shows no retransmissions, the delay is in the PLC")
            elif p95 * 1000 > warn:
                say("warning", kind, f"{name} answers from {server} take {_ms(p95)} ms (95th percentile, "
                                     f"{len(delays)} requests)", "watch the PLC's cycle time and communication load")
        if asked and len(asked) > 2:
            say("info", kind, f"{len(asked)} {name} requests had no answer in the capture",
                "at the end of a capture this is normal; many of them mean lost answers or a PLC that drops requests")
        return found

    s7 = timings("s7", lambda p: p.s7 and p.s7[0] == 1 and p.s7[1], lambda p: p.s7 and p.s7[0] in (2, 3) and p.s7[1],
                 S7_WARN_MS, S7_ERROR_MS, "S7")
    modbus = timings("modbus", lambda p: p.modbus and p.dport == 502 and p.modbus[0] + 1,
                     lambda p: p.modbus and p.sport == 502 and p.modbus[0] + 1, MODBUS_WARN_MS, MODBUS_ERROR_MS, "Modbus")

    # ---- PROFINET cyclic frames ----
    cyclic = defaultdict(list)
    for p in packets:
        if p.pn_frame_id is not None and 0x8000 <= p.pn_frame_id <= 0xBFFF:
            cyclic[(p.src_mac, p.pn_frame_id)].append(p.time)
    profinet = []
    for (source, frame_id), times in sorted(cyclic.items()):
        if len(times) < 10:
            continue
        gaps = [b - a for a, b in zip(times, times[1:])]
        usual = statistics.median(gaps)
        late = [g for g in gaps if g > PN_GAP * usual]
        jitter = statistics.pstdev(gaps)
        profinet.append({"source": source, "frame_id": f"16#{frame_id:04X}", "frames": len(times),
                         "interval_ms": _ms(usual), "jitter_ms": _ms(jitter), "max_gap_ms": _ms(max(gaps)),
                         "late": len(late)})
        if late:
            say("warning", "profinet", f"PROFINET frames from {source} (16#{frame_id:04X}, every {_ms(usual)} ms): "
                                       f"{len(late)} gaps over {PN_GAP:g}× the interval, the longest {_ms(max(gaps))} ms",
                "frames lost or delayed: a busy switch without PROFINET priority (QoS), a bad cable, or a "
                "mirror port that drops frames. Three missed frames trip the device's watchdog")

    # ---- ICMP ----
    unreachable = [p for p in packets if p.icmp_type == 3]
    if unreachable:
        kinds = Counter((p.src, p.icmp_code) for p in unreachable).most_common(3)
        names = {0: "network", 1: "host", 3: "port", 4: "fragmentation needed", 13: "administratively prohibited"}
        say("info", "icmp", f"{len(unreachable)} 'destination unreachable' messages: "
                            + ", ".join(f"{who} ({names.get(code, code)}) ×{n}" for (who, code), n in kinds),
            "a router or host refusing traffic: a missing route, a closed port, a firewall, or an MTU problem "
            "('fragmentation needed')")
    if any(p.fragment for p in packets):
        say("info", "ip", f"{sum(p.fragment for p in packets)} fragmented IP packets",
            "packets larger than a link's MTU: usually harmless, but slower; an MTU mismatch shows up as ICMP "
            "'fragmentation needed'")

    for row in tcp:
        row["payload_bytes"] = row.pop("_payload", 0)
    if not any(f["level"] in ("error", "warning") for f in findings):
        say("ok", "summary", f"nothing unusual in {len(packets)} frames over {summary['seconds']} s "
                             f"({summary['mbit_per_s']} Mbit/s)")
    order = {"error": 0, "warning": 1, "info": 2, "ok": 3}
    findings.sort(key=lambda f: order.get(f["level"], 9))
    return {"findings": findings, "summary": summary, "tcp": tcp[:20], "s7": s7, "modbus": modbus, "profinet": profinet}


def report(result):
    marks = {"error": "✗", "warning": "!", "info": "·", "ok": "✓"}
    summary = result["summary"]
    lines = [f"{summary.get('frames', 0)} frames in {summary.get('seconds', 0)} s, {summary.get('mbit_per_s', 0)} Mbit/s, "
             f"{summary.get('broadcast_per_s', 0)} broadcast/s"]
    if summary.get("protocols"):
        lines.append("  " + ", ".join(f"{k} {v}" for k, v in summary["protocols"].items()))
    for f in result["findings"]:
        lines.append(f"{marks.get(f['level'], '?')} [{f['topic']}] {f['text']}")
        if f.get("remedy"):
            lines.append(f"    → {f['remedy']}")
    for row in result.get("s7", []) + result.get("modbus", []):
        lines.append(f"  {row['server']}: {row['requests']} answers, median {row['median_ms']} ms, p95 {row['p95_ms']} ms")
    return "\n".join(lines)
