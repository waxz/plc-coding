"""Why a PLC cannot open a TCP connection to a server on the bridge's PC: the PLC's STATUS in words, and
the PC's side read (diagnose_tcp.ps1: addresses, routes, listeners, firewall profiles and rules), then
put together into findings, most likely cause first. It changes nothing.

    analyze(facts, status=0x80C6, plcsim=True) -> {"findings": [{level, text, remedy}], "status": {...}}

Learnt on PLCSIM Advanced (2026-12-28): the PC reaches an instance through the KM-TEST loopback
adapter, but the instance reaches the PC only at the address of the PLCSIM Virtual Ethernet Adapter;
a client in the instance aimed at the loopback address gets 16#80C6.
"""
import ipaddress
import json
import subprocess
from pathlib import Path

from .ouc import decode

PROFILE = {"public": "Public", "private": "Private", "domainauthenticated": "Domain"}


def collect(plc, server="", port=0):
    """The PC's facts, from PowerShell (Windows only)."""
    script = Path(__file__).resolve().parents[1] / "diagnose_tcp.ps1"
    done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                           str(script), "-Plc", plc, "-Server", server or "", "-Port", str(int(port or 0))],
                          capture_output=True, text=True, timeout=60)
    if done.returncode:
        raise ValueError(done.stderr.strip()[-500:] or "diagnose_tcp.ps1 failed")
    return json.loads(done.stdout or "{}")


def _networks(adapter):
    found = []
    for text in adapter.get("addresses") or []:
        try:
            found.append(ipaddress.ip_interface(text))
        except ValueError:
            pass
    return found


def _list(value):
    return value if isinstance(value, list) else [value] if value else []


def analyze(facts, status=None, plcsim=False, connected=None, attempts=None):
    """connected: whether the PLC's client is connected now (a TcpFrame_Client's output); then a STATUS
    it latched earlier is history, not the present fault."""
    findings = []

    def say(level, text, remedy=""):
        findings.append({"level": level, "text": text, "remedy": remedy})

    plc, server, port = facts.get("plc", ""), facts.get("server", ""), int(facts.get("port") or 0)
    adapters = _list(facts.get("adapters"))
    decoded = decode(status) if status not in (None, "") else None
    plc_ip = ipaddress.ip_address(plc) if plc else None

    # which of the PC's adapters share the PLC's subnet, and which holds the server address
    on_subnet = [(a, n) for a in adapters for n in _networks(a) if plc_ip and plc_ip in n.network]
    holder = next(((a, n) for a in adapters for n in _networks(a) if server and str(n.ip) == server), None)
    plcsim_adapter = next(((a, n) for a, n in on_subnet if "PLCSIM" in (a.get("description") or "")), None)

    if server and holder is None:
        say("error", f"{server} is not an address of this PC",
            "use one of: " + ", ".join(f"{n.ip} ({a['name']})" for a, n in on_subnet) if on_subnet else "")
    if holder and plc_ip and plc_ip not in holder[1].network:
        say("warning", f"{server} ({holder[0]['name']}) is not on the PLC's subnet: the PLC needs a router "
                       "(its default gateway) to reach it",
            f"use an address of this PC in {plc_ip}'s subnet" + (": " + ", ".join(str(n.ip) for _, n in on_subnet) if on_subnet else ""))
    if plcsim and plcsim_adapter and holder and holder[0] is not plcsim_adapter[0]:
        say("error", f"the PLC is a PLCSIM Advanced instance, and {server} is on {holder[0]['name']} "
                     f"({holder[0].get('description')}): an instance reaches the PC only at the PLCSIM Virtual "
                     f"Ethernet Adapter's address, {plcsim_adapter[1].ip}",
            f"aim the PLC's TCP client at {plcsim_adapter[1].ip}")
    if len(on_subnet) > 1:
        say("info", f"{len(on_subnet)} adapters of this PC are on the PLC's subnet: "
                    + ", ".join(f"{a['name']} {n.ip}" for a, n in on_subnet)
                    + ". The PC picks one for its own connections; the PLC can reach only the one its network is on")

    # the server
    listeners = _list(facts.get("listeners"))
    if port:
        if not listeners:
            say("error", f"nothing listens on TCP port {port} on this PC", "start the server (and check its port)")
        else:
            bound = {str(l.get("address")) for l in listeners}
            if server and not ({"0.0.0.0", "::", server} & bound):
                say("error", f"the server listens on {', '.join(sorted(bound))} only, not on {server}",
                    "let it listen on 0.0.0.0 or on that address")
            else:
                who = ", ".join(sorted({f"{l.get('process')} (pid {l.get('pid')})" for l in listeners}))
                say("ok", f"port {port} is listened on by {who} on {', '.join(sorted(bound))}")

    # the firewall, on the network the server address is on
    if holder and port:
        category = str(holder[0].get("category") or "")
        profile = PROFILE.get(category.split(" ")[0].lower(), "Public")
        state = next((p for p in _list(facts.get("firewall")) if str(p.get("name")) == profile), None)
        if state and str(state.get("enabled")).lower() in ("true", "1"):
            rules = [r for r in _list(facts.get("rules")) if str(r.get("enabled")).lower() in ("true", "1")
                     and (str(r.get("profile")) == "Any" or profile in str(r.get("profile")))]
            blocks = [r for r in rules if str(r.get("action")) == "Block"]
            allows = [r for r in rules if str(r.get("action")) == "Allow"]
            program = next((l.get("path") for l in listeners if l.get("path")), "")
            if blocks:
                say("error", f"the firewall blocks it on {holder[0]['name']} ({profile} profile): rule "
                             + ", ".join(f"'{r['name']}'" for r in blocks),
                    "remove or disable that rule (a block rule wins over allow rules)")
            elif not allows and str(state.get("inbound")) != "Allow":
                say("error", f"the firewall has no inbound rule allowing port {port} or {program or 'the server'} "
                             f"on the {profile} profile ({holder[0]['name']} is {category})",
                    f'New-NetFirewallRule -DisplayName "PLC TCP {port}" -Direction Inbound -Protocol TCP '
                    f"-LocalPort {port} -Action Allow -Profile {profile}   (run as administrator)")
            else:
                say("ok", f"the firewall lets it in on the {profile} profile"
                          + (f" (rule {', '.join(repr(r['name']) for r in allows)})" if allows else ""))
        elif state:
            say("ok", f"the firewall is off for the {profile} profile")

    # the PLC's own word
    if connected:
        say("ok", "the PLC's client is connected now" + (f" (after {attempts} connection attempts)" if attempts else ""))
    if decoded and connected:
        say("info", f"its last error, from before it connected: {decoded['code']} ({decoded['short']}): "
                    f"{decoded['meaning']}")
    elif decoded:
        level = "ok" if decoded["code"] in ("16#0000", "16#7000") else "info" if decoded["code"].startswith("16#70") else "error"
        say(level, f"the PLC says {decoded['code']} ({decoded['short']}): {decoded['meaning']}", decoded["remedy"])
        hint = None if connected else {"16#80C6": "a missing path: see the address findings above",
                "16#80C4": "often the firewall: see the firewall finding above",
                "16#80C5": "the server side: see the listener finding above"}.get(decoded["code"])
        if hint:
            say("info", hint)

    order = {"error": 0, "warning": 1, "info": 2, "ok": 3}
    findings.sort(key=lambda f: order.get(f["level"], 9))
    return {"findings": findings, "status": decoded}


def report(result):
    marks = {"error": "✗", "warning": "!", "info": "·", "ok": "✓"}
    lines = []
    for f in result["findings"]:
        lines.append(f"{marks.get(f['level'], '?')} {f['text']}")
        if f.get("remedy"):
            lines.append(f"    → {f['remedy']}")
    return "\n".join(lines)
