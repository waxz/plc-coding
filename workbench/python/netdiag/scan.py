"""Which devices are on a subnet, carefully: industrial devices are not all robust, and some older PLCs
and drives misbehave under aggressive scans. So:

- only the subnet asked for, at most 256 addresses (a /24);
- a ping, then a plain TCP connect to a few well-known industrial ports, closed at once: no SYN tricks,
  no UDP, no service probing, no payload;
- slow by default (20 probes per second, 8 at a time), so no device sees a burst;
- the PC's own neighbour table (ARP) for the hardware addresses, and their vendor where known.

    found = scan("192.168.0.0/24")      # [{ip, mac, vendor, ports: {102: "S7comm"}, ping_ms, kind}]

The bridge asks a person before scanning a real network (as before a write).
"""
import ipaddress
import platform
import re
import socket
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

PORTS = {102: "S7comm (Siemens)", 502: "Modbus TCP", 4840: "OPC UA", 44818: "EtherNet/IP", 80: "HTTP",
         443: "HTTPS", 20000: "DNP3", 2404: "IEC 60870-5-104", 1883: "MQTT"}
MAX_HOSTS = 256

# the start of the hardware address (OUI) for vendors met in automation; not complete
VENDORS = {
    "00:1b:1b": "Siemens", "00:0e:8c": "Siemens", "08:00:06": "Siemens", "28:63:36": "Siemens",
    "00:1c:06": "Siemens", "ac:64:17": "Siemens", "8c:f3:19": "Siemens", "e0:dc:a0": "Siemens",
    "20:87:56": "Siemens", "00:1f:f8": "Siemens", "b4:b1:5a": "Siemens",
    "00:80:f4": "Schneider Electric", "00:00:54": "Schneider Electric", "00:00:bc": "Rockwell Automation",
    "00:1d:9c": "Rockwell Automation", "f4:54:33": "Rockwell Automation", "00:30:de": "WAGO",
    "00:01:05": "Beckhoff", "00:0b:ab": "Advantech", "00:a0:45": "Phoenix Contact", "00:07:7c": "Westermo",
    "00:20:4a": "Pronet (Lantronix)", "00:30:11": "HMS (Anybus)", "00:60:35": "Dallas", "00:0c:29": "VMware",
    "00:50:56": "VMware", "08:00:27": "VirtualBox", "00:15:5d": "Hyper-V", "02:00:4c": "Microsoft (loopback)",
}


def vendor(mac):
    mac = (mac or "").lower().replace("-", ":")
    known = VENDORS.get(mac[:8], "")
    if not known and len(mac) >= 2 and int(mac[:2], 16) & 0x02:
        return "virtual (locally administered)"
    return known


def local_addresses():
    """This PC's IPv4 addresses, hidden adapters included."""
    try:
        if platform.system() == "Windows":
            text = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                                   "Get-NetIPAddress -AddressFamily IPv4 | ForEach-Object IPAddress"],
                                  capture_output=True, text=True, timeout=30).stdout
        else:
            text = subprocess.run(["ip", "-4", "-o", "addr"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return set()
    if platform.system() == "Windows":
        found = {line.strip() for line in text.splitlines() if re.fullmatch(r"\d+\.\d+\.\d+\.\d+", line.strip())}
    else:
        found = set(re.findall(r"\binet (\d+\.\d+\.\d+\.\d+)", text))
    return found - {"0.0.0.0"}


def addresses(subnet):
    network = ipaddress.ip_network(subnet, strict=False)
    hosts = list(network.hosts()) if network.num_addresses > 2 else list(network)
    if len(hosts) > MAX_HOSTS:
        raise ValueError(f"{subnet}: {len(hosts)} addresses; at most {MAX_HOSTS} (a /24) per scan")
    return [str(h) for h in hosts]


def ping(address, timeout=1.0):
    """Round trip in ms, or None."""
    windows = platform.system() == "Windows"
    command = ["ping", "-n", "1", "-w", str(int(timeout * 1000)), address] if windows else \
        ["ping", "-c", "1", "-W", str(max(1, int(round(timeout)))), address]
    started = time.monotonic()
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=timeout + 2)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if done.returncode != 0 or ("TTL=" not in done.stdout.upper() and "ttl=" not in done.stdout):
        return None
    found = re.search(r"time[=<]\s*([\d.,]+)\s*ms", done.stdout, re.I)
    return float(found[1].replace(",", ".")) if found else round((time.monotonic() - started) * 1000, 1)


def connect(address, port, timeout=1.0):
    """Whether a TCP connection opens (then closed at once)."""
    try:
        with socket.create_connection((address, port), timeout=timeout):
            return True
    except OSError:
        return False


def neighbours():
    """{ip: mac} from the PC's ARP table."""
    found = {}
    try:
        if platform.system() == "Windows":
            text = subprocess.run(["arp", "-a"], capture_output=True, text=True, timeout=10).stdout
        else:
            text = subprocess.run(["ip", "neigh"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return found
    for line in text.splitlines():
        hit = re.search(r"(\d+\.\d+\.\d+\.\d+)\D+?([0-9a-fA-F]{2}([-:][0-9a-fA-F]{2}){5})", line)
        if hit:
            found[hit[1]] = hit[2].lower().replace("-", ":")
    return found


def listeners(ports):
    """{port: process name} of what listens on this PC on those ports (Windows; {} elsewhere)."""
    if platform.system() != "Windows":
        return {}
    wanted = ",".join(str(int(p)) for p in ports)
    script = (f"Get-NetTCPConnection -State Listen -LocalPort {wanted} -ErrorAction SilentlyContinue | "
              "ForEach-Object { \"$($_.LocalPort) $((Get-Process -Id $_.OwningProcess).ProcessName)\" }")
    try:
        text = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                              capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.TimeoutExpired):
        return {}
    found = {}
    for line in text.splitlines():
        port, _, name = line.strip().partition(" ")
        if port.isdigit():
            found[int(port)] = name
    return found


class Pacer:
    """At most `rate` probes per second, across threads."""

    def __init__(self, rate):
        self.gap, self.next, self.lock = 1.0 / rate, time.monotonic(), threading.Lock()

    def wait(self):
        with self.lock:
            now = time.monotonic()
            when = max(now, self.next)
            self.next = when + self.gap
        time.sleep(max(0.0, when - now))


def scan(subnet, ports=None, rate=20.0, workers=8, timeout=1.0, ping_first=True, say=lambda text: None,
         probe=None, own=None, services=None):
    """[{ip, mac, vendor, ping_ms, ports, kind, local}] of the devices that answered, by address.
    own: this PC's addresses (found when not given); services: {port: process} listening on this PC, to
    name what answers on its own addresses. probe: (ping, connect) instead of the real ones (tests)."""
    do_ping, do_connect = probe or (ping, connect)
    ports = sorted(ports or PORTS)
    pacer = Pacer(rate)
    targets = addresses(subnet)
    say(f"scanning {len(targets)} addresses of {subnet}, ports {', '.join(map(str, ports))}, {rate:g} probes/s")

    def one(address):
        pacer.wait()
        rtt = do_ping(address, timeout) if ping_first else None
        open_ports = {}
        for port in ports:
            pacer.wait()
            if do_connect(address, port, timeout):
                open_ports[port] = PORTS.get(port, "")
        if rtt is None and not open_ports:
            return None
        return {"ip": address, "ping_ms": rtt, "ports": open_ports}

    with ThreadPoolExecutor(max_workers=max(1, min(workers, 16))) as pool:
        found = [r for r in pool.map(one, targets) if r]
    table = neighbours()
    own = set(local_addresses() if own is None else own)
    own_ports = {tuple(sorted(d["ports"])) for d in found if d["ip"] in own}
    for device in found:
        device["mac"] = table.get(device["ip"], "")
        device["vendor"] = vendor(device["mac"])
        if device["ip"] in own:
            device["local"] = "this PC"
        elif not device["mac"] and own_ports and tuple(sorted(device["ports"])) in own_ports \
                and (device["ping_ms"] or 0) < 2:
            device["local"] = "probably this PC (no hardware address; the same services answer)"
        device["kind"] = kind_of(device, services)
    say(f"{len(found)} devices answered")
    return sorted(found, key=lambda d: ipaddress.ip_address(d["ip"]))


def kind_of(device, services=None):
    ports = device.get("ports", {})
    if device.get("local"):
        named = [f"{p} {services[p]}" for p in sorted(ports) if services and p in services]
        return device["local"] + (f": {', '.join(named)}" if named else "")
    if 102 in ports:
        return "Siemens PLC or HMI (S7)"
    if 44818 in ports:
        return "EtherNet/IP device"
    if 502 in ports:
        return "Modbus TCP device"
    if 4840 in ports:
        return "OPC UA server"
    if 80 in ports or 443 in ports:
        return "web interface"
    return "answers ping" if device.get("ping_ms") is not None else "unknown"


def findings(devices, expected=None):
    """What a scan alone can say: devices without a known vendor, PLCs open on many ports, and devices
    expected but missing (expected: {ip: name})."""
    found = []
    seen = {d["ip"] for d in devices}
    for address, name in sorted((expected or {}).items()):
        if address not in seen:
            found.append({"level": "warning", "topic": "missing", "text": f"{name} ({address}) did not answer",
                          "remedy": "check that it is powered, cabled and on this subnet"})
    for device in devices:
        if device.get("ping_ms") and device["ping_ms"] > 50:
            found.append({"level": "info", "topic": "slow ping",
                          "text": f"{device['ip']} answers ping in {device['ping_ms']} ms",
                          "remedy": "on a local network a ping takes under 2 ms: a busy device or a congested path"})
    return found
