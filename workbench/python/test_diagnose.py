"""The TCP diagnosis (bridge/diagnose.py, bridge/ouc.py): today's case on PLCSIM Advanced, and the other
usual causes, from facts shaped as diagnose_tcp.ps1 writes them. Also through the HTTP bridge.

    python -m unittest test_diagnose
"""
import copy
import os
import secrets
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from bridge.diagnose import analyze, report
from bridge.ouc import decode

# the TIA PC on 2026-12-28, as far as this case goes
PC = {
    "plc": "192.168.10.20", "server": "192.168.10.2", "port": 2000,
    "adapters": [
        {"name": "Ethernet 2", "description": "Siemens PLCSIM Virtual Ethernet Adapter", "addresses": ["192.168.10.11/24"],
         "category": "Public"},
        {"name": "Loopback", "description": "Microsoft KM-TEST Loopback Adapter", "addresses": ["192.168.10.2/24"],
         "category": "none (counts as Public)"},
        {"name": "WiFi", "description": "MediaTek Wi-Fi 6E", "addresses": ["192.168.0.103/24"], "category": "Private"},
    ],
    "to_plc": {"address": "192.168.10.20", "interface": "Loopback", "source": "192.168.10.2"},
    "listeners": [{"address": "0.0.0.0", "pid": 4242, "process": "python", "path": r"C:\Python312\python.exe"}],
    "firewall": [{"name": "Domain", "enabled": "True", "inbound": "NotConfigured"},
                 {"name": "Private", "enabled": "True", "inbound": "NotConfigured"},
                 {"name": "Public", "enabled": "True", "inbound": "NotConfigured"}],
    "rules": [{"name": "python", "program": r"C:\Python312\python.exe", "action": "Allow", "enabled": "True",
               "profile": "Private, Public"}],
}


def facts(**changes):
    found = copy.deepcopy(PC)
    found.update(changes)
    return found


def levels(result, level):
    return [f["text"] for f in result["findings"] if f["level"] == level]


class Decoding(unittest.TestCase):
    def test_codes_in_any_spelling(self):
        for spelled in (0x80C6, 32966, "32966", "16#80C6", "W#16#80C6"):
            self.assertEqual("partner not reachable", decode(spelled)["short"], spelled)
        self.assertEqual("unknown", decode(0x8123)["short"])


class Analysis(unittest.TestCase):
    def test_todays_case_the_loopback_address_on_plcsim(self):
        result = analyze(facts(), status=0x80C6, plcsim=True)
        first = result["findings"][0]
        self.assertEqual("error", first["level"])
        self.assertIn("PLCSIM Virtual Ethernet Adapter", first["text"])
        self.assertIn("192.168.10.11", first["remedy"])
        self.assertTrue(any("16#80C6" in t for t in levels(result, "error")))
        self.assertIn("✗", report(result))

    def test_the_plcsim_address_is_fine(self):
        result = analyze(facts(server="192.168.10.11"), status=0x7002, plcsim=True)
        self.assertEqual([], levels(result, "error"))
        self.assertTrue(any("listened on by python" in t for t in levels(result, "ok")))
        self.assertTrue(any("firewall lets it in on the Public profile" in t for t in levels(result, "ok")))

    def test_a_connected_client_makes_its_last_error_history(self):
        result = analyze(facts(server="192.168.10.11"), status=0x80C5, plcsim=True, connected=True, attempts=20)
        self.assertEqual([], levels(result, "error"))
        self.assertTrue(any("connected now (after 20" in t for t in levels(result, "ok")))
        self.assertTrue(any("last error, from before it connected: 16#80C5" in t for t in levels(result, "info")))

    def test_nothing_listening(self):
        result = analyze(facts(server="192.168.10.11", listeners=[]), status=0x80C5)
        self.assertIn("nothing listens on TCP port 2000 on this PC", levels(result, "error")[0])

    def test_a_server_bound_to_another_address(self):
        listeners = [dict(PC["listeners"][0], address="127.0.0.1")]
        result = analyze(facts(server="192.168.10.11", listeners=listeners))
        self.assertTrue(any("listens on 127.0.0.1 only" in t for t in levels(result, "error")))

    def test_the_firewall_without_a_rule_for_that_profile(self):
        rules = [dict(PC["rules"][0], profile="Private")]
        result = analyze(facts(server="192.168.10.11", rules=rules), status=0x80C4)
        found = [f for f in result["findings"] if "no inbound rule" in f["text"]]
        self.assertEqual(1, len(found))
        self.assertIn("New-NetFirewallRule", found[0]["remedy"])
        self.assertIn("-Profile Public", found[0]["remedy"])

    def test_a_block_rule_wins(self):
        rules = PC["rules"] + [{"name": "no python", "program": r"C:\Python312\python.exe", "action": "Block",
                                "enabled": "True", "profile": "Any"}]
        result = analyze(facts(server="192.168.10.11", rules=rules))
        self.assertTrue(any("blocks it" in t for t in levels(result, "error")))

    def test_an_address_that_is_not_the_pcs(self):
        result = analyze(facts(server="192.168.10.99"))
        self.assertIn("192.168.10.99 is not an address of this PC", levels(result, "error")[0])

    def test_another_subnet_needs_a_router(self):
        result = analyze(facts(server="192.168.0.103"))
        self.assertTrue(any("not on the PLC's subnet" in t for t in levels(result, "warning")))


class ThroughTheBridge(unittest.TestCase):
    def test_the_client_gets_the_findings(self):
        from bridge.client import HttpTia
        from bridge.plc import PlcService, Targets
        from bridge.server import Bridge, make_server, tia_starter
        here = Path(tempfile.mkdtemp())
        token = secrets.token_urlsafe(32)
        service = PlcService(Targets(lambda: [{"name": "1224", "state": "Run", "addresses": ["192.168.10.20"]}],
                                     loopback_isolated=lambda a: True, route=lambda a: "Loopback"), confirm="real")
        service._probe = lambda plc, server, port: facts(server=server, port=port)
        fake = str(Path(__file__).with_name("fake_serve.py"))
        bridge = Bridge(tia_starter(None, str(here), command=[sys.executable, fake]), token, plc=service, roots=[here])
        server = make_server(bridge, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        saved = {k: os.environ.get(k) for k in ("PLC_BRIDGE_TOKEN", "PLC_CODING_CREDENTIALS")}
        os.environ.update(PLC_BRIDGE_TOKEN=token, PLC_CODING_CREDENTIALS=str(here / "cfg" / "c.json"))
        try:
            with HttpTia(f"http://127.0.0.1:{server.server_address[1]}") as tia:
                result = tia.diagnose_tcp("192.168.10.20", "192.168.10.2", 2000, status="16#80C6")
            self.assertTrue(result["plcsim"])
            self.assertIn("192.168.10.11", result["findings"][0]["remedy"])
        finally:
            for k, v in saved.items():
                os.environ.pop(k, None)
                if v is not None:
                    os.environ[k] = v
            server.shutdown()
            server.server_close()
            bridge.close()
            shutil.rmtree(here)


if __name__ == "__main__":
    unittest.main()
