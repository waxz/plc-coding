"""netdiag: the analysis of a capture (each usual cause of a slow automation network, built frame by
frame), capture files in and out, and the careful scan.

    python -m unittest test_netdiag
"""
import os
import socket
import struct
import tempfile
import threading
import unittest

from netdiag import analyze, decode, read, write
from netdiag.scan import addresses, scan

PC, PLC, HMI = "00:1b:1b:00:00:01", "00:1b:1b:00:00:02", "00:0c:29:00:00:03"
BROADCAST = "ff:ff:ff:ff:ff:ff"


def raw_mac(text):
    return bytes(int(x, 16) for x in text.split(":"))


def raw_ip(text):
    return bytes(int(x) for x in text.split("."))


def ether(src, dst, kind, body):
    return raw_mac(dst) + raw_mac(src) + struct.pack(">H", kind) + body


def ipv4(src, dst, proto, body):
    header = struct.pack(">BBHHHBBH4s4s", 0x45, 0, 20 + len(body), 0, 0x4000, 64, proto, 0, raw_ip(src), raw_ip(dst))
    return header + body


def tcp(sport, dport, seq, ack, flags, payload=b"", window=8192):
    return struct.pack(">HHIIBBHHH", sport, dport, seq, ack, 5 << 4, flags, window, 0, 0) + payload


def tcp_frame(src_mac, dst_mac, src, dst, sport, dport, seq, ack=0, flags=0x18, payload=b"", window=8192):
    return ether(src_mac, dst_mac, 0x0800, ipv4(src, dst, 6, tcp(sport, dport, seq, ack, flags, payload, window)))


def s7(rosctr, reference):
    pdu = struct.pack(">BBHHHH", 0x32, rosctr, 0, reference, 2, 0) + b"\x04\x01"
    cotp = b"\x02\xf0\x80"
    return struct.pack(">BBH", 3, 0, 4 + len(cotp) + len(pdu)) + cotp + pdu


def arp(op, sender_mac, sender_ip, target_ip):
    body = struct.pack(">HHBBH6s4s6s4s", 1, 0x0800, 6, 4, op, raw_mac(sender_mac), raw_ip(sender_ip),
                       b"\0" * 6, raw_ip(target_ip))
    return ether(sender_mac, BROADCAST, 0x0806, body)


def packets(frames):
    return [decode(t, f) for t, f in frames]


def findings(result, level=None, topic=None):
    return [f for f in result["findings"] if (level is None or f["level"] == level) and (topic is None or f["topic"] == topic)]


def s7_conversation(count, delay, start=0.0):
    """count S7 requests from the HMI to the PLC, each answered after delay seconds."""
    frames, t, seq_c, seq_s = [], start, 1000, 5000
    for n in range(count):
        request = s7(1, n + 1)
        frames.append((t, tcp_frame(HMI, PLC, "192.168.0.50", "192.168.0.10", 50000, 102, seq_c, seq_s, payload=request)))
        seq_c += len(request)
        answer = s7(3, n + 1)
        frames.append((t + delay, tcp_frame(PLC, HMI, "192.168.0.10", "192.168.0.50", 102, 50000, seq_s, seq_c, payload=answer)))
        seq_s += len(answer)
        t += 0.1
    return frames


class Analysis(unittest.TestCase):
    def test_a_healthy_network_says_so(self):
        result = analyze(packets(s7_conversation(50, 0.004)))
        self.assertEqual(["ok"], [f["level"] for f in result["findings"]])
        self.assertEqual(4.0, result["s7"][0]["median_ms"])
        self.assertEqual(100, result["summary"]["protocols"]["S7comm"])

    def test_slow_s7_answers_point_at_the_plc(self):
        frames = s7_conversation(40, 0.010) + s7_conversation(10, 0.700, start=5.0)
        result = analyze(packets(sorted(frames)))
        found = findings(result, "error", "s7")
        self.assertEqual(1, len(found))
        self.assertIn("192.168.0.10", found[0]["text"])
        self.assertIn("communication load", found[0]["remedy"])

    def test_packet_loss_shows_as_retransmissions(self):
        frames, seq = [], 1
        for n in range(100):
            payload = b"x" * 100
            frames.append((n * 0.01, tcp_frame(HMI, PLC, "192.168.0.50", "192.168.0.10", 50001, 4840, seq, payload=payload)))
            if n % 12 == 5:  # sent again: lost on the way
                frames.append((n * 0.01 + 0.2, tcp_frame(HMI, PLC, "192.168.0.50", "192.168.0.10", 50001, 4840, seq, payload=payload)))
            seq += 100
        result = analyze(packets(sorted(frames)))
        found = findings(result, "error", "tcp")
        self.assertEqual(1, len(found), result["findings"])
        self.assertIn("sent again (8 of 108)", found[0]["text"])
        self.assertIn("cable", found[0]["remedy"])

    def test_a_sender_of_tiny_segments(self):
        frames, seq = [], 1
        for n in range(300):
            frames.append((n * 0.005, tcp_frame(PC, PLC, "192.168.10.11", "192.168.10.20", 2000, 59658, seq, payload=b"ab")))
            seq += 2
        result = analyze(packets(frames))
        found = [f for f in findings(result, "info", "tcp") if "data segments per second" in f["text"]]
        self.assertEqual(1, len(found))
        self.assertIn("2.0 bytes on average", found[0]["text"])
        self.assertEqual(600, result["tcp"][0]["payload_bytes"])

    def test_a_receiver_that_cannot_keep_up(self):
        frames = [(n * 0.01, tcp_frame(PLC, HMI, "192.168.0.10", "192.168.0.50", 4840, 50001, 1, 1 + n, flags=0x10,
                                       window=0 if n % 10 == 0 else 8192)) for n in range(40)]
        result = analyze(packets(frames))
        self.assertTrue(any("zero window" in f["text"] for f in findings(result, "warning", "tcp")))

    def test_a_broadcast_storm(self):
        frames = [(n / 3000, ether(HMI, BROADCAST, 0x0800, ipv4("192.168.0.50", "192.168.0.255", 17,
                                                                 struct.pack(">HHHH", 137, 137, 8, 0)))) for n in range(3000)]
        result = analyze(packets(frames))
        found = findings(result, "error", "broadcast")
        self.assertEqual(1, len(found))
        self.assertIn("loop", found[0]["remedy"])

    def test_an_ip_address_used_twice(self):
        frames = [(0.0, arp(2, PLC, "192.168.0.10", "192.168.0.1")), (0.5, arp(2, HMI, "192.168.0.10", "192.168.0.1")),
                  (1.0, arp(2, PC, "192.168.0.1", "192.168.0.10"))]
        result = analyze(packets(frames))
        found = findings(result, "error", "duplicate ip")
        self.assertEqual(1, len(found))
        self.assertIn("192.168.0.10 is answered by 2 devices", found[0]["text"])

    def test_profinet_frames_with_gaps(self):
        frames, t = [], 0.0
        for n in range(500):
            t += 0.010 if n in (100, 300, 301) else 0.002
            frames.append((t, ether(PLC, "00:1b:1b:00:00:09", 0x8892, struct.pack(">H", 0x8001) + b"\0" * 40)))
        result = analyze(packets(frames))
        self.assertEqual(2.0, result["profinet"][0]["interval_ms"])
        self.assertEqual(3, result["profinet"][0]["late"])
        self.assertEqual(1, len(findings(result, "warning", "profinet")))

    def test_modbus_answers_are_timed(self):
        frames, seq_c, seq_s = [], 1, 1
        for n in range(20):
            request = struct.pack(">HHHBB", n, 0, 6, 1, 3) + b"\0\0\0\x0a"
            answer = struct.pack(">HHHBB", n, 0, 5, 1, 3) + b"\x02\0\0"
            frames.append((n * 0.1, tcp_frame(HMI, PLC, "192.168.0.50", "192.168.0.20", 50002, 502, seq_c, seq_s, payload=request)))
            frames.append((n * 0.1 + 0.150, tcp_frame(PLC, HMI, "192.168.0.20", "192.168.0.50", 502, 50002, seq_s, seq_c, payload=answer)))
            seq_c, seq_s = seq_c + len(request), seq_s + len(answer)
        result = analyze(packets(sorted(frames)))
        self.assertEqual(150.0, result["modbus"][0]["median_ms"])
        self.assertEqual(1, len(findings(result, "warning", "modbus")))

    def test_a_half_duplex_link(self):
        result = analyze(packets(s7_conversation(5, 0.002)), link={"speed_mbps": 10, "full_duplex": False})
        texts = [f["text"] for f in findings(result, topic="link")]
        self.assertTrue(any("half duplex" in t for t in texts))
        self.assertTrue(any("10 Mbit/s" in t for t in texts))

    def test_no_frames(self):
        result = analyze([])
        self.assertIn("mirror port", result["findings"][0]["remedy"])


class Files(unittest.TestCase):
    def test_pcap_headers_only_keeps_the_length_on_the_wire(self):
        frames = s7_conversation(3, 0.005)
        frames.append((1.0, tcp_frame(HMI, PLC, "192.168.0.50", "192.168.0.10", 50003, 80, 1, payload=b"y" * 1000)))
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "c.pcap")
            write(path, frames, snap=128)
            back = list(read(path))
        self.assertEqual(len(frames), len(back))
        self.assertEqual(128, len(back[-1][1]))
        big = decode(*back[-1])
        self.assertEqual((1054, 1000), (big.length, big.payload))
        self.assertEqual((3, 1), decode(*back[1]).s7)

    def test_pcapng(self):
        frame = s7_conversation(1, 0.001)[0][1]

        def block(kind, body):
            body += b"\0" * (-len(body) % 4)
            return struct.pack("<II", kind, len(body) + 12) + body + struct.pack("<I", len(body) + 12)
        data = (block(0x0A0D0D0A, struct.pack("<IHHq", 0x1A2B3C4D, 1, 0, -1))
                + block(1, struct.pack("<HHI", 1, 0, 65535))
                + block(6, struct.pack("<IIIII", 0, 0, 1_500_000, len(frame), len(frame)) + frame))
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "c.pcapng")
            with open(path, "wb") as out:
                out.write(data)
            back = list(read(path))
        self.assertEqual(1, len(back))
        self.assertAlmostEqual(1.5, back[0][0])
        self.assertEqual((1, 1), decode(*back[0]).s7)


class Scan(unittest.TestCase):
    def test_at_most_a_slash_24(self):
        self.assertEqual(254, len(addresses("10.0.0.0/24")))
        with self.assertRaises(ValueError):
            addresses("10.0.0.0/23")

    def test_found_devices_and_their_kind(self):
        def fake_ping(address, timeout):
            return 0.8 if address in ("192.168.0.10", "192.168.0.20") else None

        def fake_connect(address, port, timeout):
            return (address, port) in {("192.168.0.10", 102), ("192.168.0.10", 80), ("192.168.0.30", 502)}
        found = scan("192.168.0.0/27", rate=10000, probe=(fake_ping, fake_connect))
        self.assertEqual(["192.168.0.10", "192.168.0.20", "192.168.0.30"], [d["ip"] for d in found])
        self.assertEqual("Siemens PLC or HMI (S7)", found[0]["kind"])
        self.assertEqual({102: "S7comm (Siemens)", 80: "HTTP"}, found[0]["ports"])
        self.assertEqual("Modbus TCP device", found[2]["kind"])

    def test_the_pcs_own_addresses_are_not_plcs(self):
        def fake_ping(address, timeout):
            return {"192.168.10.1": 1.0, "192.168.10.2": 1.0, "192.168.10.11": 1.0, "192.168.10.20": 6.0}.get(address)

        def fake_connect(address, port, timeout):
            return address in ("192.168.10.1", "192.168.10.2", "192.168.10.11", "192.168.10.20") and port in (102, 4840)
        import netdiag.scan as netscan
        original = netscan.neighbours
        netscan.neighbours = lambda: {"192.168.10.20": "02:c0:a8:0a:0b:00"}
        try:
            found = scan("192.168.10.0/27", ports=[102, 4840], rate=10000, probe=(fake_ping, fake_connect),
                         own={"192.168.10.2", "192.168.10.11"}, services={102: "s7oiehsx64", 4840: "opcualds"})
        finally:
            netscan.neighbours = original
        kinds = {d["ip"]: d["kind"] for d in found}
        self.assertEqual("this PC: 102 s7oiehsx64, 4840 opcualds", kinds["192.168.10.2"])
        self.assertTrue(kinds["192.168.10.1"].startswith("probably this PC"))
        self.assertEqual("Siemens PLC or HMI (S7)", kinds["192.168.10.20"])
        self.assertEqual("virtual (locally administered)", found[-1]["vendor"])

    def test_a_real_connect_on_this_machine(self):
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(4)
        port = listener.getsockname()[1]
        threading.Thread(target=lambda: [listener.accept()[0].close() for _ in range(2)], daemon=True).start()
        try:
            found = scan("127.0.0.1/32", ports=[port], rate=100, ping_first=False)
        finally:
            listener.close()
        self.assertEqual([{port: ""}], [d["ports"] for d in found])

    def test_the_pace_is_kept(self):
        import time
        started = time.monotonic()
        scan("192.168.0.0/29", ports=[102], rate=20, probe=(lambda a, t: None, lambda a, p, t: False))
        self.assertGreaterEqual(time.monotonic() - started, 0.55)  # 6 addresses x (ping + 1 port) at 20 per s


class ThroughTheBridgeService(unittest.TestCase):
    """PlcService.net_scan and net_capture, as the bridge runs them on the PC."""

    def service(self, decisions, route="Intel(R) Ethernet Connection"):
        from bridge.plc import Denied, PlcService, Targets

        class Person:
            asked = []

            def ask(self, request, timeout=300):
                Person.asked.append(request)
                if not decisions.pop(0):
                    raise Denied("denied at the PC")
                return {"allow": True, "scope": "once"}
        service = PlcService(Targets(lambda: [], loopback_isolated=lambda a: True, route=lambda a: route),
                             approver=Person(), confirm="all")
        return service, Person.asked

    def test_a_real_network_is_scanned_only_after_a_person_allows_it(self):
        import netdiag.scan as netscan
        from bridge.plc import Denied
        probed = []
        original = netscan.scan
        netscan.scan = lambda subnet, ports, rate, **k: probed.append(subnet) or []
        local, listening = netscan.local_addresses, netscan.listeners
        netscan.local_addresses, netscan.listeners = (lambda: set()), (lambda ports: {})
        try:
            service, asked = self.service([False, True])
            service.adapters = lambda: []
            with self.assertRaises(Denied):
                service.net_scan("192.168.0.0/24")
            self.assertEqual([], probed)  # nothing was sent
            self.assertEqual("scan", asked[0]["action"])
            self.assertIn("254 addresses", asked[0]["command"])
            self.assertIn("real network", asked[0]["target"])
            result = service.net_scan("192.168.0.0/24", ports=[102], rate=500)
            self.assertEqual((["192.168.0.0/24"], "real"), (probed, result["kind"]))
            self.assertIn("at most 100 probes per second", asked[1]["command"])  # the rate is capped
        finally:
            netscan.scan = original
            netscan.local_addresses, netscan.listeners = local, listening

    def test_a_subnet_only_on_plcsim_and_an_isolated_loopback_is_plcsim(self):
        service, _ = self.service([])
        service.adapters = lambda: [
            {"id": "{A}", "name": "Ethernet 2", "description": "Siemens PLCSIM Virtual Ethernet Adapter", "addresses": ["192.168.10.11"]},
            {"id": "{B}", "name": "Loopback", "description": "Microsoft KM-TEST Loopback Adapter", "addresses": ["192.168.10.2"]},
            {"id": "{C}", "name": "WiFi", "description": "MediaTek Wi-Fi", "addresses": ["192.168.0.103"]}]
        self.assertEqual("plcsim", service._network_kind("192.168.10.0/24"))
        self.assertEqual("real", service._network_kind("192.168.0.0/24"))
        self.assertEqual("real", service._network_kind("10.9.9.0/24"))  # no adapter of ours there: unknown, real

    def test_too_big_a_subnet_is_refused_before_anyone_is_asked(self):
        service, asked = self.service([True])
        with self.assertRaises(ValueError):
            service.net_scan("10.0.0.0/16")
        self.assertEqual([], asked)

    def test_a_capture_is_analyzed_and_kept_on_the_pc(self):
        import netdiag.capture as netcapture
        frames = [(t, f, len(f)) for t, f in s7_conversation(20, 0.003)]
        saved = netcapture.capture, netcapture.link_of
        netcapture.capture = lambda adapter, seconds, snap: frames
        netcapture.link_of = lambda adapter: {"speed_mbps": 100, "full_duplex": True}
        try:
            service, _ = self.service([])
            service.adapters = lambda: [{"id": "{G}", "name": "Plant", "description": "x", "mac": "m", "addresses": []}]
            with tempfile.TemporaryDirectory() as folder:
                service.captures = folder
                result = service.net_capture("plant", seconds=5)
                self.assertTrue(os.path.isfile(result["file"]))
                self.assertEqual(40, len(list(read(result["file"]))))
            self.assertEqual("Plant", result["adapter"])
            self.assertEqual(3.0, result["s7"][0]["median_ms"])
            self.assertEqual(["ok"], [f["level"] for f in result["findings"]])
        finally:
            netcapture.capture, netcapture.link_of = saved


if __name__ == "__main__":
    unittest.main()
