"""PLC access through the bridge: who decides, real OPC UA and S7 servers on this machine, scripts,
and download through the bridge. The protocol tests need asyncua and python-snap7 (skipped without).

    python -m unittest test_plc
"""
import ctypes
import json
import secrets
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from bridge.client import HttpTia
from bridge.plc import Denied, NoPerson, PlcService, Targets, parse_script, convert
from bridge.server import Bridge, make_server, tia_starter
from tia import TiaError

FAKE = str(Path(__file__).with_name("fake_serve.py"))
SIM = [{"name": "sim1", "state": "Run", "addresses": ["192.168.0.1"]}]

try:
    import asyncua  # noqa: F401
    HAVE_OPCUA = True
except ImportError:
    HAVE_OPCUA = False
try:
    import snap7  # noqa: F401
    HAVE_S7 = True
except ImportError:
    HAVE_S7 = False


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Person:
    """Stands in for the window at the PC: records what was asked, answers as told."""

    def __init__(self, allow=True, scope="once"):
        self.allow, self.scope, self.asked = allow, scope, []

    def ask(self, request, timeout=300):
        self.asked.append(request)
        if not self.allow:
            raise Denied("denied at the PC")
        return {"allow": True, "scope": self.scope, "minutes": 10 if self.scope == "session" else 0}


class FakeLink:
    def __init__(self, values=None):
        self.values = dict(values or {})
        self.writes = []

    def read(self, tags):
        return {t: self.values.get(t) for t in tags}

    def write(self, values):
        self.writes.append(dict(values))
        self.values.update(values)

    def close(self):
        pass


class TargetTests(unittest.TestCase):
    LOOPBACK, VIRTUAL, WIFI = "Microsoft KM-TEST Loopback Adapter", "Siemens PLCSIM Virtual Ethernet Adapter", "MediaTek Wi-Fi 6E"

    def targets(self, route, isolated=True):
        return Targets(lambda: SIM, loopback_isolated=lambda adapter: isolated, route=lambda address: route)

    def test_where_windows_sends_the_traffic_decides(self):
        self.assertEqual("plcsim", self.targets(self.LOOPBACK).kind("192.168.0.1"))
        self.assertEqual("plcsim", self.targets(self.VIRTUAL).kind("192.168.0.1"))
        self.assertEqual("real", self.targets(self.WIFI).kind("192.168.0.1"))  # a real PLC may have that address
        # the interface a request names does not matter for IP: Windows' route does (seen on the PC)
        self.assertEqual("plcsim", self.targets(self.LOOPBACK).kind("192.168.0.1", self.WIFI))
        self.assertEqual("real", self.targets(self.WIFI).kind("192.168.0.1", self.VIRTUAL))

    def test_an_address_no_instance_owns_is_real(self):
        self.assertEqual("real", self.targets(self.LOOPBACK).kind("192.168.0.2"))
        self.assertEqual("real", Targets(lambda: 1 / 0, route=lambda a: self.LOOPBACK).kind("192.168.0.1"))

    def test_the_softbus_reaches_simulators_only(self):
        self.assertEqual("plcsim", self.targets(self.WIFI).kind("10.0.0.9", "PLCSIM"))

    def test_a_bridged_loopback_or_an_unknown_route_is_real(self):
        self.assertEqual("real", self.targets(self.LOOPBACK, isolated=False).kind("192.168.0.1"))
        self.assertEqual("real", Targets(lambda: SIM, route=lambda a: 1 / 0).kind("192.168.0.1"))
        self.assertEqual("real", Targets(lambda: SIM, loopback_isolated=lambda a: 1 / 0,
                                         route=lambda a: self.LOOPBACK).kind("192.168.0.1"))


class ServiceTests(unittest.TestCase):
    def service(self, person, link):
        return PlcService(Targets(lambda: SIM, loopback_isolated=lambda a: True, route=lambda a: "Loopback"), person, opener=lambda protocol, address, options: link, poll=0.001, confirm="real")

    def test_a_simulator_is_written_without_asking(self):
        person, link = Person(), FakeLink()
        service = self.service(person, link)
        key = service.connect("opcua", "192.168.0.1")["id"]
        service.write(key, {'"Cmd".start': True})
        self.assertEqual([], person.asked)
        self.assertEqual([{'"Cmd".start': True}], link.writes)

    def test_a_connection_nobody_uses_is_closed(self):
        service = self.service(Person(), FakeLink({"a": 1}))
        left, kept = (service.connect("opcua", "192.168.0.50")["id"] for _ in range(2))
        for connection in service.connections.values():
            connection.used -= 700
        service.read(kept, ["a"])
        service.close_unused(600)
        self.assertEqual([kept], list(service.connections))

    def test_a_real_plc_is_read_freely_and_written_only_after_a_person_confirms(self):
        person, link = Person(allow=False), FakeLink({'"Rig".speed': 600})
        service = self.service(person, link)
        found = service.connect("opcua", "192.168.0.50")
        self.assertEqual({'"Rig".speed': 600}, service.read(found["id"], ['"Rig".speed']))
        with self.assertRaises(Denied):
            service.write(found["id"], {'"Cmd".start': True})
        self.assertEqual([], link.writes)
        self.assertEqual("192.168.0.50", person.asked[0]["address"])

    def test_the_person_sees_the_change_and_the_command(self):
        person, link = Person(allow=False), FakeLink({'"Cmd".setpoint': 600})
        service = self.service(person, link)
        key = service.connect("opcua", "192.168.0.50")["id"]
        with self.assertRaises(Denied):
            service.write(key, {'"Cmd".setpoint': 601})
        self.assertIn('"Cmd".setpoint: 600 -> 601', person.asked[0]["command"])
        with self.assertRaises(Denied):
            service.run(key, 'set "Cmd".start = true\nexpect "Rig".running == true within 2')
        self.assertIn('line 1: "Cmd".start = true', person.asked[1]["command"])
        self.assertIn('expect "Rig".running == true within 2', person.asked[1]["command"])

    def test_confirm_all_treats_plcsim_like_a_real_plc(self):
        person, link = Person(allow=False), FakeLink({'"Cmd".setpoint': 600})
        service = PlcService(Targets(lambda: SIM, loopback_isolated=lambda a: True, route=lambda a: "Loopback"), person,
                             opener=lambda p, a, o: link, poll=0.001)  # confirm="all" is the default
        found = service.connect("opcua", "192.168.0.1")
        with self.assertRaises(Denied):
            service.write(found["id"], {'"Cmd".setpoint': 601})
        self.assertIn("not checked", person.asked[0]["target"])
        with self.assertRaises(Denied):
            service.run(found["id"], 'set "Cmd".start = true')
        with self.assertRaises(Denied):
            service.confirm_download({"address": "192.168.0.1", "interface": "PLCSIM", "device": "PLC_1"})
        self.assertEqual([], link.writes)
        person.allow = True
        self.assertEqual("plcsim, confirmed",
                         service.confirm_download({"address": "192.168.0.1", "interface": "PLCSIM", "device": "PLC_1"}))
        with self.assertRaises(ValueError):
            PlcService(confirm="nobody")

    def test_a_session_grant_covers_later_writes(self):
        person, link = Person(scope="session"), FakeLink()
        service = self.service(person, link)
        key = service.connect("s7", "192.168.0.50")["id"]
        service.write(key, {"%M0.0": True})
        service.write(key, {"%M0.1": True})
        self.assertEqual(1, len(person.asked))

    def test_without_a_person_nothing_real_is_changed(self):
        service = self.service(NoPerson(), FakeLink())
        key = service.connect("s7", "192.168.0.50")["id"]
        with self.assertRaises(Denied):
            service.write(key, {"%M0.0": True})

    def test_scripts(self):
        link = FakeLink({'"Rig".speed': 598, '"Rig".running': False})
        service = self.service(Person(), link)
        key = service.connect("opcua", "192.168.0.1")["id"]
        original = link.write

        def write(values):  # the "PLC" starts running when told to
            original(values)
            if values.get('"Cmd".start'):
                link.values['"Rig".running'] = True
        link.write = write
        result = service.run(key, 'set "Cmd".start = true\nexpect "Rig".running == true within 1\n'
                                  'expect "Rig".speed ~ 600 +- 5\nwait 0.01')
        self.assertTrue(result["passed"], result)
        self.assertRaisesRegex(ValueError, "at most 3600", service.run, key, "wait 600\n" * 7)
        stopper = threading.Timer(0.2, service.cancel, [key])
        stopper.start()
        began = time.monotonic()
        stopped = service.run(key, 'wait 30\nset "Cmd".start = false')
        self.assertLess(time.monotonic() - began, 10)
        self.assertEqual((False, 1), (stopped["passed"], len(stopped["results"])))
        self.assertIn("stopped", stopped["results"][0]["error"])
        service.connections[key].stop.clear()
        self.assertRaisesRegex(ValueError, "whole number", convert, 3.9, "Int")
        self.assertEqual(3, convert(3.0, "Int"))
        failed = service.run(key, 'expect "Rig".speed > 700 within 0.05\nset "Cmd".start = false')
        self.assertFalse(failed["passed"])
        self.assertEqual(1, len(failed["results"]))  # it ends there: the write after it is not made
        self.assertEqual(598, failed["results"][0]["read"])

    def test_a_script_for_a_real_plc_asks_once(self):
        person = Person()
        service = self.service(person, FakeLink())
        key = service.connect("opcua", "192.168.0.50")["id"]
        service.run(key, "set %M0.0 = true\nset %M0.1 = true\nset %M0.2 = true")
        self.assertEqual(1, len(person.asked))

    def test_approving_one_script_does_not_allow_later_writes(self):
        person = Person()  # "these values only"
        service = self.service(person, FakeLink())
        key = service.connect("opcua", "192.168.0.50")["id"]
        service.run(key, "set %M0.0 = true\nset %M0.0 = false")
        self.assertIn("%M0.0 = True", person.asked[0]["values"])  # every write is shown, not only the last
        self.assertIn("%M0.0 = False", person.asked[0]["values"])
        service.write(key, {"%M0.1": True})
        self.assertEqual(2, len(person.asked))

    def test_a_url_cannot_lead_past_the_checked_address(self):
        opened = []
        service = PlcService(Targets(lambda: SIM, loopback_isolated=lambda a: True, route=lambda a: "Loopback"), NoPerson(), opener=lambda *a: opened.append(a) or FakeLink(), confirm="real")
        for url in ("opc.tcp://192.168.0.50:4840", "opc.tcp://192.168.0.1@192.168.0.50:4840", "192.168.0.50"):
            with self.assertRaises(ValueError, msg=url):
                service.connect("opcua", "192.168.0.1", url=url)
        self.assertEqual([], opened)
        key = service.connect("opcua", "192.168.0.1", url="opc.tcp://192.168.0.1:4840/x")["id"]
        self.assertEqual("plcsim", service.kind_of(key, look=True))

    def test_connecting_and_reading_do_not_look_up_what_the_address_is(self):
        looked = []
        class Slow(Targets):
            def kind(self, address, interface=None):
                looked.append(address)
                return "plcsim"
        for confirm, times in (("all", 0), ("real", 1)):  # "all" asks whatever it is; "real" has to know, once
            looked.clear()
            service = PlcService(Slow(lambda: SIM), Person(), opener=lambda p, a, o: FakeLink({"x": 1}), confirm=confirm)
            key = service.connect("opcua", "192.168.0.1")["id"]
            self.assertEqual({"values": {"x": 1}, "errors": {}}, service.read(key, ["x"], each=True))
            self.assertEqual([], looked)
            service.write(key, {"x": 2})
            service.write(key, {"x": 3})
            self.assertEqual(times, len(looked))

    def test_script_syntax_errors_say_the_line(self):
        with self.assertRaises(ValueError) as raised:
            parse_script("set a = 1\nexpekt b == 2")
        self.assertIn("line 2", str(raised.exception))


@unittest.skipUnless(HAVE_OPCUA, "asyncua is not installed")
class OpcUaTests(unittest.TestCase):
    """A real OPC UA server on this machine, with tags named the way an S7-1500 names them."""

    @classmethod
    def setUpClass(cls):
        from asyncua import ua
        from asyncua.sync import Server
        from bridge.plc import SIEMENS_URI
        cls.port = free_port()
        cls.server = Server()
        cls.server.set_endpoint(f"opc.tcp://127.0.0.1:{cls.port}/")
        index = cls.server.register_namespace(SIEMENS_URI)
        objects = cls.server.nodes.objects
        for name, value, kind in (('"Data"."speed"', 0, ua.VariantType.Int16), ('"Data"."run"', False, ua.VariantType.Boolean),
                                  ('"Data"."level"', 1.5, ua.VariantType.Float),
                                  ('"Data"."ok"[1]', True, ua.VariantType.Boolean), ('"Data"."my list"[2]."x"', 7, ua.VariantType.Int16)):
            objects.add_variable_with_id(ua.NodeId(name, index), ua.QualifiedName(name, index),
                                         ua.Variant(value, kind)).set_writable()
        cls.server.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()

    def test_read_and_write_by_symbol(self):
        from bridge.plc import OpcUaLink
        link = OpcUaLink("127.0.0.1", port=self.port)
        try:
            self.assertEqual({'"Data".speed': 0, '"Data".run': False}, link.read(['"Data".speed', '"Data".run']))
            values, errors = link.read_each(['"Data".speed', '"Gone".x', "not a name"])
            self.assertEqual({'"Data".speed': 0}, values)
            self.assertIn("BadNodeIdUnknown", errors['"Gone".x'])
            self.assertIn("not a name", errors)
            for name in ('"Data"."ok"[1]', '"Data".ok[1]', "Data.ok[1]"):  # the monitor's list writes the first
                self.assertEqual({name: True}, link.read([name]))
            self.assertEqual({'"Data"."my list"[2].x': 7}, link.read(['"Data"."my list"[2].x']))
            link.write({'"Data".speed': "42", '"Data".run': "true", '"Data".level': 2})
            values = link.read(['"Data".speed', '"Data".run', '"Data".level'])
            self.assertEqual((42, True, 2.0), (values['"Data".speed'], values['"Data".run'], values['"Data".level']))
        finally:
            link.close()


@unittest.skipUnless(HAVE_S7, "python-snap7 is not installed")
class S7Tests(unittest.TestCase):
    """A real S7 server (snap7) on this machine, with a marker area and DB1."""

    @classmethod
    def setUpClass(cls):
        from snap7.server import Server
        from snap7.type import SrvArea
        cls.port = free_port()
        cls.server = Server()
        cls.markers = (ctypes.c_char * 64)()
        cls.db1 = (ctypes.c_char * 64)()
        cls.server.register_area(SrvArea.MK, 0, cls.markers)
        cls.server.register_area(SrvArea.DB, 1, cls.db1)
        cls.server.start(tcp_port=cls.port)

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()
        cls.server.destroy()

    def test_read_and_write_absolute_addresses(self):
        from bridge.plc import S7Link
        link = S7Link("127.0.0.1", port=self.port)
        try:
            link.write({"%MW10": 1234, "%M0.1": True, "%DB1.DBD4:Real": 2.5, "%DB1.DBX0.3": "true"})
            values = link.read(["%MW10", "%M0.1", "%M0.0", "%DB1.DBD4:Real", "%DB1.DBX0.3"])
            self.assertEqual({"%MW10": 1234, "%M0.1": True, "%M0.0": False, "%DB1.DBD4:Real": 2.5, "%DB1.DBX0.3": True},
                             values)
            self.assertEqual({"%MB0": 2}, link.read(["%MB0"]))  # a bit write leaves the other bits of MB0 alone
        finally:
            link.close()


class OverTheBridgeTests(unittest.TestCase):
    def setUp(self):
        self.here = Path(tempfile.mkdtemp())
        self.token = secrets.token_urlsafe(32)
        self.person = Person()
        self.link = FakeLink({'"Rig".speed': 600})
        self.route = "Microsoft KM-TEST Loopback Adapter"  # where Windows sends traffic to the PLC's address
        self.service = PlcService(Targets(lambda: SIM, loopback_isolated=lambda a: True, route=lambda a: self.route),
                                  self.person, opener=lambda p, a, o: self.link, poll=0.001, confirm="real")

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.bridge.close()
        shutil.rmtree(self.here)

    def start(self, downloads=True):
        self.bridge = Bridge(tia_starter(None, str(self.here / "windows"), command=[sys.executable, FAKE],
                                         downloads=downloads), self.token, plc=self.service, downloads=downloads, roots=[self.here / "windows"])
        self.server = make_server(self.bridge, port=0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def test_tags_and_scripts(self):
        with HttpTia(self.start(), token=self.token, poll=1) as tia:
            self.assertEqual(SIM, tia.plc_instances())
            with tia.connect_plc("opcua", "192.168.0.1") as plc:
                self.assertEqual("not checked", plc.kind)
                self.assertEqual({'"Rig".speed': 600}, plc.read('"Rig".speed'))
                plc.write({'"Cmd".start': True})
                self.assertTrue(plc.run('expect "Rig".speed ~ 600 +- 1')["passed"])
            self.person.allow = False
            with tia.connect_plc("opcua", "192.168.0.50") as plc:
                with self.assertRaises(TiaError) as raised:
                    plc.write({'"Cmd".start': True})
                self.assertEqual(3, raised.exception.code)
                self.assertIn("denied", str(raised.exception))

    def two_plcs(self):
        """.21 is off: a connect hangs until off is set, then fails. .20 answers."""
        self.off, self.trying, self.closed, self.order = threading.Event(), threading.Event(), [], []
        test = self

        class Link(FakeLink):
            def __init__(self, address):
                super().__init__({"a": 1})
                self.address = address

            def read(self, tags):
                test.order.append((self.address, *tags))
                return super().read(tags)

            def close(self):
                test.closed.append(self.address)

        def opener(protocol, address, options):
            if address == "192.168.0.21" and not self.off.is_set():
                self.trying.set()
                self.off.wait(20)
                if self.fails:
                    raise TimeoutError("no answer")
            return Link(address)
        self.fails = True
        self.service.opener = opener
        self.addCleanup(self.off.set)

    def data(self, job):
        found = self.bridge.wait(job, 10)
        self.assertEqual("done", found["state"])
        return found["reply"]

    def test_a_plc_that_is_off_does_not_hold_up_another(self):
        self.two_plcs()
        with HttpTia(self.start(), token=self.token, poll=1) as tia:
            dead = self.bridge.call(self.service.connect, "opcua", "192.168.0.21", on="192.168.0.21")
            self.assertTrue(self.trying.wait(5))
            started = time.monotonic()
            with tia.connect_plc("opcua", "192.168.0.20") as plc:
                self.assertEqual({"a": 1}, plc.read("a"))
            self.assertLess(time.monotonic() - started, 5)
            self.assertEqual("running", self.bridge.jobs[dead]["state"])
            self.assertEqual(["192.168.0.20"], self.closed)
            self.off.set()
            self.assertEqual((1, "TimeoutError: no answer"), (self.data(dead)["code"], self.data(dead)["err"]))

    def test_requests_to_one_plc_keep_their_order_and_leave_no_thread(self):
        self.two_plcs()
        self.start()
        key = self.service.connect("opcua", "192.168.0.20")["id"]
        jobs = [self.bridge.call(self.service.read, key, [str(n)], on="192.168.0.20") for n in range(200)]
        self.data(jobs[-1])
        self.assertEqual([("192.168.0.20", str(n)) for n in range(200)], self.order)
        end = time.monotonic() + 5
        while self.bridge._lanes and time.monotonic() < end:
            time.sleep(0.01)
        self.assertEqual({}, self.bridge._lanes)

    def test_the_end_of_a_lease_closes_every_plc_even_one_still_connecting(self):
        self.two_plcs()
        self.fails = False
        self.start()
        lease = self.bridge.take_lease()
        self.service.connect("opcua", "192.168.0.20", leased=True)
        self.bridge.call(self.service.connect, "opcua", "192.168.0.21", leased=True, on="192.168.0.21")
        self.assertTrue(self.trying.wait(5))
        self.assertTrue(self.bridge.release(lease))
        self.off.set()  # it answers only now, after its client has gone
        end = time.monotonic() + 5
        while len(self.closed) < 2 and time.monotonic() < end:
            time.sleep(0.01)
        self.assertEqual((["192.168.0.20", "192.168.0.21"], {}), (sorted(self.closed), self.service.connections))

    def test_download_to_plcsim_goes_ahead(self):
        with HttpTia(self.start(), token=self.token, poll=1) as tia:
            tia.run("project", "use", r"C:\Projects\Line1\Line1.ap21")
            result = tia.download("PLC_1", "PLCSIM", changes=True, allow_stop=True)
            self.assertEqual(["download", "--device", "PLC_1"], result["words"][:3])
            self.assertIn("192.168.0.1 (plcsim)", tia.notes)
            self.assertEqual([], self.person.asked)

    def test_download_to_a_real_plc_waits_for_a_person(self):
        with HttpTia(self.start(), token=self.token, poll=1) as tia:
            self.person.allow = False
            self.route = "Intel(R) Ethernet Connection"  # the address leads out of a physical adapter
            with self.assertRaises(TiaError) as raised:
                tia.download("PLC_1", "Intel(R) Ethernet Connection")
            self.assertEqual(3, raised.exception.code)
            self.assertEqual("download", self.person.asked[0]["action"])
            shown = self.person.asked[0]["command"]
            self.assertIn(r"project:    C:\Projects\Line1\Line1.ap21", shown)
            self.assertIn('tia download --device PLC_1 --mode PN/IE --interface "Intel(R) Ethernet Connection" --yes', shown)
            self.person.allow = True
            result = tia.download("PLC_1", "Intel(R) Ethernet Connection")
            self.assertTrue(result["downloaded"])
            self.assertIn("(real, confirmed)", tia.notes)

    def test_downloads_are_off_unless_the_bridge_was_started_with_them(self):
        with HttpTia(self.start(downloads=False), token=self.token, poll=1) as tia:
            with self.assertRaises(TiaError) as raised:
                tia.download("PLC_1", "PLCSIM")
            self.assertIn("downloads are off", str(raised.exception))

    def test_plcc_deploy_pushes_then_downloads(self):
        import os
        from plcc.__main__ import main
        url = self.start()
        os.environ["PLC_BRIDGE_TOKEN"] = self.token
        os.environ["PLC_CODING_CREDENTIALS"] = str(self.here / "cfg" / "credentials.json")
        try:
            folder = self.here / "line1"
            self.assertEqual(0, main(["pull", str(folder), "--project", r"C:\Projects\Line1\Line1.ap21", "--via", url]))
            source = folder / "tia-source" / "PLC_1" / "blocks" / "Motor.scl"  # the editor's layout
            source.write_text(source.read_text().replace("start : Bool;", "start : Bool;\n      stop : Bool;"))
            self.assertEqual(0, main(["deploy", str(folder), "--device", "PLC_1", "--interface", "PLCSIM", "--changes"]))
            log = (self.here / "windows" / "requests.log").read_text()
            self.assertIn('["source", "import"', log)
            self.assertLess(log.index('["project", "save"'), log.index('["download", "--device", "PLC_1"'))
            self.person.allow = False  # a real PLC, and the person says no: the push is saved, nothing downloaded
            self.route = "Intel(R) Ethernet Connection"
            source.write_text(source.read_text().replace("stop : Bool;", "stop : Bool;\n      reset : Bool;"))
            self.assertEqual(1, main(["deploy", str(folder), "--device", "PLC_1", "--interface", "Intel(R) Ethernet"]))
        finally:
            os.environ.pop("PLC_BRIDGE_TOKEN", None)
            os.environ.pop("PLC_CODING_CREDENTIALS", None)

    def test_an_option_before_the_command_does_not_get_past_the_checks(self):
        with HttpTia(self.start(), token=self.token, poll=1) as tia:
            for words in (("--yes", "download", "--mode", "PN/IE"), ("-p", "x.ap21", "download"),
                          ("--no-start", "file", "get", "bridge.txt")):
                with self.assertRaises(TiaError, msg=words) as raised:
                    tia.run(*words)
                self.assertIn("command comes first", str(raised.exception))

    def test_adapters_and_scans_come_from_the_pc(self):
        from types import SimpleNamespace
        adapter = {"id": "{guid-1}", "name": "Ethernet", "description": "Loopback", "mac": "02:00:00:00:00:01",
                   "addresses": ["192.168.10.11"]}
        device = {"name": "plc1", "ip": "192.168.10.20", "mac": "02:00:00:00:00:02", "type": "S7-1500"}
        fake = SimpleNamespace(interfaces=lambda: [adapter],
                               scan=lambda chosen: {"interface": adapter, "devices": [device]})
        original = PlcService._dcp
        PlcService._dcp = staticmethod(lambda: fake)
        try:
            with HttpTia(self.start(), token=self.token, poll=1) as tia:
                self.assertEqual([adapter], tia.plc_adapters())
                self.assertEqual({"interface": adapter, "devices": [device]}, tia.plc_scan("{guid-1}"))
                self.assertEqual([{"interface": adapter, "devices": [device]}], tia.plc_scan())
        finally:
            PlcService._dcp = original

    def test_the_editor_scans_through_the_bridge_and_says_so_without_one(self):
        import argparse
        import os
        import vscode_bridge
        os.environ.pop("PLC_BRIDGE_URL", None)
        if os.name != "nt":
            with self.assertRaises(ValueError) as raised:
                vscode_bridge.run(argparse.Namespace(command="interfaces"), print)
            self.assertIn("set tiaScl.bridge", str(raised.exception))
        from types import SimpleNamespace
        adapter = {"id": "{guid-1}", "name": "Ethernet", "description": "Loopback", "mac": "m", "addresses": []}
        fake = SimpleNamespace(interfaces=lambda: [adapter], scan=lambda chosen: {"interface": adapter, "devices": []})
        original = PlcService._dcp
        PlcService._dcp = staticmethod(lambda: fake)
        os.environ["PLC_BRIDGE_URL"], os.environ["PLC_BRIDGE_TOKEN"] = self.start(), self.token
        try:
            self.assertEqual({"interfaces": [adapter]}, vscode_bridge.run(argparse.Namespace(command="interfaces"), print))
            self.assertEqual({"interface": adapter, "devices": []},
                             vscode_bridge.run(argparse.Namespace(command="scan", interface="{guid-1}"), print))
        finally:
            PlcService._dcp = original
            os.environ.pop("PLC_BRIDGE_URL", None)
            os.environ.pop("PLC_BRIDGE_TOKEN", None)

    def test_a_raw_download_command_is_still_refused(self):
        with HttpTia(self.start(), token=self.token, poll=1) as tia:
            with self.assertRaises(TiaError) as raised:
                tia.run("download", "--mode", "PN/IE", "--interface", "PLCSIM", "--yes")
            self.assertIn("403", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
