import os
import json
import tempfile
import threading
import unittest
import xml.etree.ElementTree as ET
import json
import struct
import urllib.error
import urllib.request
from pathlib import Path

from webmon import scan
from webmon import game
from webmon.layouts import Layouts
from webmon.model import Variable, load_export
from webmon.monitor import Monitor
from webmon.s7 import S7Link, decode, encode, plan
from webmon.sequence import Runner, parse
from webmon.cache import ProjectCache
from webmon import editing
from sclang import check
from webmon.tree import load_tree
from webmon.server import App, make_server
from webmon.studio import Studio, explain

# Every link in these tests talks to FakeClient, never to a PLC, so the human-only guard of
# S7Link.write is lifted here. test_human_only.py checks that the guard holds for a real link.
_AGENT = {}


def setUpModule():
    if "CLAUDECODE" in os.environ:
        _AGENT["CLAUDECODE"] = os.environ.pop("CLAUDECODE")


def tearDownModule():
    os.environ.update(_AGENT)


def member(name, type_name, offset, inner=""):
    attribute = "" if offset is None else f'<IntegerAttribute Name="Offset">{offset}</IntegerAttribute>'
    sections = f'<Sections><Section Name="None">{inner}</Section></Sections>' if inner else ""
    return f'<Member Name="{name}" Datatype="{type_name}"><AttributeList>{attribute}</AttributeList>{sections}</Member>'


def block(name, number, members):
    return (f'<Document><SW.Blocks.GlobalDB><AttributeList><Name>{name}</Name><Number>{number}</Number><Interface>'
            f'<Sections xmlns="urn:x"><Section Name="Static">{members}</Section></Sections>'
            f'</Interface></AttributeList></SW.Blocks.GlobalDB></Document>')


TAGS = """<Document><SW.Tags.PlcTagTable><AttributeList><Name>IO</Name></AttributeList><ObjectList>
<SW.Tags.PlcTag><AttributeList><DataTypeName>Bool</DataTypeName><LogicalAddress>%Q1.2</LogicalAddress><Name>Lamp</Name></AttributeList></SW.Tags.PlcTag>
<SW.Tags.PlcTag><AttributeList><DataTypeName>Int</DataTypeName><LogicalAddress>%MW2</LogicalAddress><Name>Speed</Name></AttributeList></SW.Tags.PlcTag>
</ObjectList></SW.Tags.PlcTagTable></Document>"""


def export_folder(directory):
    (directory / "blocks").mkdir()
    (directory / "tags").mkdir()
    members = (member("level", "Real", 0) + member("limits", "&quot;Limits&quot;", 32, member("high", "Real", 32))
               + member("history", "Array[0..2] of Int", 96) + member("flag", "Bool", 145)
               + member("odd", "DTL", 160))
    (directory / "blocks" / "Data.xml").write_text(block("Data", 7, members), encoding="utf-8")
    (directory / "blocks" / "Fast.xml").write_text(block("Fast", 8, member("x", "Int", None)), encoding="utf-8")
    (directory / "tags" / "IO.xml").write_text(TAGS, encoding="utf-8")


def var(name, type_name, byte, bit=0, area="DB", db=1):
    return Variable(name, "g", type_name, area, db, byte, bit, "")


class FakeClient:
    def __init__(self):
        self.memory, self.writes = {}, []

    def read_area(self, area, db, start, size):
        return self.memory.setdefault((area, db), bytearray(64))[start:start + size]

    def write_area(self, area, db, start, data, word_len=None):
        self.writes.append((area, db, start, bytes(data), word_len))
        memory = self.memory.setdefault((area, db), bytearray(64))
        if word_len == "bit":
            byte, bit = divmod(start, 8)
            memory[byte] = memory[byte] & ~(1 << bit) | (data[0] << bit)
        else:
            memory[start:start + len(data)] = data

    def disconnect(self):
        pass


def fake_link(*_):
    link = S7Link.__new__(S7Link)
    link.client, link._bit = FakeClient(), "bit"
    link._areas = {"I": "I", "Q": "Q", "M": "M", "DB": "DB"}
    return link


class ModelTests(unittest.TestCase):
    def test_reads_offsets_tags_and_says_what_it_skipped(self):
        with tempfile.TemporaryDirectory() as directory:
            export_folder(Path(directory))
            project = load_export(directory)
        addresses = {name: v.address for name, v in project.variables.items()}
        self.assertEqual({
            "Lamp": "%Q1.2", "Speed": "%MW2", "Data.level": "%DB7.DBD0", "Data.limits.high": "%DB7.DBD8",
            "Data.history[0]": "%DB7.DBW12", "Data.history[1]": "%DB7.DBW14", "Data.history[2]": "%DB7.DBW16",
            "Data.flag": "%DB7.DBX18.1", "Fast.x": ""}, addresses)  # Fast is optimized: no address, a symbol
        self.assertEqual(2, len(project.skipped))
        symbols = {name: v.symbol for name, v in project.variables.items()}
        self.assertEqual(('"Lamp"', '"Data".limits.high', '"Data".history[1]', '"Fast".x'),
                         (symbols["Lamp"], symbols["Data.limits.high"], symbols["Data.history[1]"], symbols["Fast.x"]))
        self.assertFalse(project.variables["Fast.x"].absolute)


class CodecTests(unittest.TestCase):
    def test_values_survive_a_round_trip(self):
        for type_name, text, value in [("Int", "-5", -5), ("UInt", "16#", None), ("Word", "0x1F", 31),
                                       ("DInt", "70000", 70000), ("Real", "1.5", 1.5), ("LReal", "-2", -2.0),
                                       ("Bool", "true", True), ("String[8]", "abc", "abc"), ("Char", "A", "A")]:
            if value is None:
                self.assertRaises(ValueError, encode, var("v", type_name, 0), text)
            else:
                self.assertEqual(value, decode(var("v", type_name, 0), encode(var("v", type_name, 0), text)))

    def test_out_of_range_is_refused(self):
        self.assertRaises(ValueError, encode, var("v", "Int", 0), "40000")
        self.assertRaises(ValueError, encode, var("v", "String[2]", 0), "abc")

    def test_neighbours_are_read_in_one_request(self):
        blocks = plan([var("a", "Real", 0), var("b", "Int", 10), var("c", "Int", 200), var("d", "Bool", 0, area="M", db=0)])
        self.assertEqual([("DB", 1, 0, 12), ("DB", 1, 200, 2), ("M", 0, 0, 1)], [b[:4] for b in blocks])


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.monitor = Monitor(fake_link)
        self.monitor.set_project({"f": var("f", "Bool", 2, 3), "n": var("n", "Int", 4)})
        self.monitor.link = fake_link()
        self.monitor.watch(["f", "n", "gone"])

    def test_bit_write_and_sample(self):
        self.monitor.write("f", "1")
        self.assertEqual(("DB", 1, 19, b"\x01", "bit"), self.monitor.link.client.writes[-1])
        self.monitor.sample()
        self.assertEqual({"f": True, "n": 0}, self.monitor.state(0)["samples"][0][1])

    def test_force_is_written_again_until_released(self):
        self.monitor.force("n", "42")
        self.monitor.link.client.memory[("DB", 1)][4:6] = b"\x00\x00"  # the program overwrites it
        self.monitor.sample()
        self.assertEqual(42, self.monitor.state(0)["samples"][-1][1]["n"])
        self.monitor.force("n", None)
        count = len(self.monitor.link.client.writes)
        self.monitor.sample()
        self.assertEqual(count, len(self.monitor.link.client.writes))

    def test_disconnect_drops_forces(self):
        self.monitor.force("n", "1")
        self.monitor.disconnect()
        self.assertEqual({}, self.monitor.state(0)["forces"])


class LayoutTests(unittest.TestCase):
    def test_save_list_load_delete(self):
        with tempfile.TemporaryDirectory() as directory:
            layouts = Layouts(Path(directory) / "new")
            layouts.save("tank test 1", {"watched": ["a"]})
            self.assertEqual(["tank test 1"], layouts.names())
            self.assertEqual({"watched": ["a"]}, layouts.load("tank test 1"))
            layouts.delete("tank test 1")
            self.assertEqual([], layouts.names())

    def test_names_cannot_leave_the_folder(self):
        layouts = Layouts("unused")
        for name in ("../x", "a/b", "a\\b", ".hidden", "", None):
            self.assertRaises(ValueError, layouts.save, name, {})


class ForceTests(unittest.TestCase):
    def test_forces_end_when_no_page_asks(self):
        monitor = Monitor(fake_link)
        monitor.set_project({"n": var("n", "Int", 2)})
        monitor.link = fake_link()
        monitor.force("n", "5")
        monitor.sample()
        self.assertEqual({"n": "5"}, monitor.state(0)["forces"])
        monitor._seen -= 91
        monitor.sample()
        self.assertEqual({}, monitor.state(0)["forces"])
        self.assertIn("forces ended", monitor.state(0)["message"])


class SequenceTests(unittest.TestCase):
    def setUp(self):
        self.monitor = Monitor(fake_link)
        self.monitor.set_project({"go": var("go", "Bool", 0, 2), "n": var("n", "Int", 2), "x": var("x", "Real", 4)})
        self.monitor.link = fake_link()

    def run_script(self, script):
        runner = Runner(self.monitor)
        runner.start(script).join(10)
        return runner.results

    def test_steps_pass_and_fail_with_what_was_read(self):
        results = self.run_script("""
            set go = true            # a comment
            expect go == true within 1
            set n = 40
            expect n >= 41 within 0.05
            set x = 1.5
            expect x ~ 1.4 +- 0.2
            wait 0.01
        """)
        self.assertEqual([True, True, True, False], [r["ok"] for r in results])  # nothing after the failed expect
        self.assertEqual("read 40", results[3]["detail"])
        self.assertGreaterEqual(results[3]["ms"], 50)
        self.assertEqual(2, len(self.monitor.link.client.writes))  # "set x" was not reached

    def test_a_bad_script_writes_nothing(self):
        for script in ("set go = true\nset nothing = 1", "set go = true\nset n = 99999",
                       "set go = true\njump", "set go = true\nexpect go ~ 1 +- 1", ""):
            self.assertRaises(ValueError, parse, script, self.monitor.variables)
            self.assertRaises(ValueError, Runner(self.monitor).start, script)
        self.assertEqual([], self.monitor.link.client.writes)


class GameTests(unittest.TestCase):
    def setUp(self):
        self.monitor = Monitor(fake_link)
        variables = {name: var(name, "Int", 2 * i) for key in game.GAMES for i, name in enumerate(game.names(key))}
        inputs = [("targetY", "Int"), ("beat", "Int"), ("start", "Bool"), ("boost", "Bool"), ("active", "Int"),
                  ("cell", "Int"), ("jump", "Bool"), ("paused", "Bool")]
        for i, (name, type_name) in enumerate(inputs):
            variables[f"GameIn.{name}"] = var(f"GameIn.{name}", type_name, 2 * i, db=2)
        self.monitor.set_project(variables)
        self.monitor.link = fake_link()

    def test_state_has_every_value_of_each_game(self):
        for key, (_, _, single, arrays) in game.GAMES.items():
            self.monitor.link = fake_link()
            self.monitor.link.client.memory[("DB", 1)] = bytearray(512)
            state = game.state(self.monitor, key)
            self.assertEqual(set(single) | set(arrays) | {"paused"}, set(state), key)
            self.assertEqual(list(arrays.values()), [len(state[n]) for n in arrays], key)
        self.assertRaises(ValueError, game.state, self.monitor, "chess")

    def writes(self):
        return [(w[2], w[3]) for w in self.monitor.link.client.writes]

    def test_control_selects_the_game_limits_values_and_presses_only_what_was_pressed(self):
        game.Seat().control(self.monitor, {"player": "a", "game": "reversi", "beat": 32001, "cell": 99,
                                           "jump": False, "boost": True})
        self.assertEqual([(8, b"\x00\x03"), (2, b"\x00\x01"), (10, b"\x00\x3f"), (12 * 8, b"\x00"),
                          (6 * 8, b"\x01")], self.writes())

    def test_only_the_page_last_touched_steers(self):
        seat = game.Seat()
        seat.control(self.monitor, {"player": "a", "game": "rally", "beat": 1, "targetY": 100})
        count = len(self.writes())
        self.assertEqual({"playing": False}, seat.control(self.monitor, {"player": "idle", "game": "rally", "beat": 7}))
        self.assertEqual(count, len(self.writes()))
        self.assertEqual({"playing": True}, seat.control(self.monitor, {"player": "idle", "game": "rally", "beat": 8, "targetY": 5}))
        self.assertEqual({"playing": False}, seat.control(self.monitor, {"player": "a", "game": "rally", "beat": 2}))

    def test_an_old_page_cannot_write(self):
        self.assertRaises(ValueError, game.Seat().control, self.monitor, {"beat": 1, "targetY": 127})
        self.assertEqual([], self.writes())

    def test_needs_the_game_project(self):
        self.assertRaises(ValueError, game.state, Monitor(fake_link), "rally")


class StudioTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.workspace = Path(directory.name)
        self.built = []

    def studio(self, fail=None):
        def builder(sources, directory, address, interface, trust_plc, download, log):
            self.built.append(([s.read_text(encoding="utf-8-sig") for s in sources], address, download))
            if fail:
                raise ValueError(fail)
            export = Path(directory) / "export"
            export.mkdir()
            export_folder(export)
            return export
        studio = Studio(self.workspace, builder, Monitor(fake_link))
        self.addCleanup(studio.monitor.disconnect)
        return studio

    def test_edits_are_built_and_the_original_is_untouched(self):
        studio = self.studio()
        original = studio.source("Rally.scl")["text"]
        studio.save("Rally.scl", "// mine")
        self.assertEqual((True, "// mine"), (studio.source("Rally.scl")["edited"], studio.source("Rally.scl")["text"]))
        studio.start("192.168.10.20").join(10)
        self.assertIn("// mine", self.built[0][0])
        self.assertEqual({"state": "done", "connected": True, "uploaded": True},
                         {k: v for k, v in studio.status().items() if k != "log"})
        studio.reset("Rally.scl")
        self.assertEqual(original, studio.source("Rally.scl")["text"])

    def test_nothing_is_loaded_until_asked_and_a_check_does_not_connect(self):
        studio = self.studio()
        self.assertEqual({}, studio.monitor.variables)
        self.assertRaises(ValueError, studio.connect, "192.168.10.20")
        studio.start("192.168.10.20", download=False).join(10)
        self.assertEqual((False, False), (studio.status()["connected"], studio.status()["uploaded"]))

    def test_compile_errors_point_at_file_rows(self):
        source = self.workspace / "Rally.scl"
        source.write_text('FUNCTION_BLOCK "BoltRally"\nVERSION : 0.1\n   VAR\n   END_VAR\nBEGIN\n   a\n   b\nEND_FUNCTION_BLOCK\n')
        messages = [{"state": "Error", "text": "PLC_1"}, {"state": "Error", "text": "BoltRally (FB1)"},
                    {"state": "Warning", "text": "1 might not be initialized."}, {"state": "Error", "text": "2 Semicolon missing."}]
        self.assertEqual(["Rally.scl Row 7: Semicolon missing."], explain(messages, [source]))

    def test_errors_are_reported(self):
        studio = self.studio(fail="Row 000003: Syntax error")
        studio.start("192.168.10.20").join(10)
        self.assertEqual(("failed", "Row 000003: Syntax error"), (studio.state, studio.log[-1]))

    def test_only_the_known_files_and_a_real_address(self):
        studio = self.studio()
        self.assertRaises(ValueError, studio.source, "../secret.txt")
        self.assertRaises(ValueError, studio.save, "x.scl", "")
        self.assertRaises(ValueError, studio.start, "not an address")


def answer(xid, blocks, vlan=False):
    body = b"".join(struct.pack(">BBHH", o, s, len(v) + 2, 0) + v + b"\0" * (len(v) % 2) for o, s, v in blocks)
    tag = b"\x81\x00\x00\x00" if vlan else b""
    return (b"\x02" * 6 + bytes.fromhex("001122334455") + tag + struct.pack(">HHBBIHH", 0x8892, 0xFEFF, 5, 1, xid, 0, len(body)) + body)


class ScanTests(unittest.TestCase):
    BLOCKS = [(2, 2, b"plc_1"), (2, 1, b"S7-1500"), (1, 2, bytes([192, 168, 10, 20, 255, 255, 255, 0, 0, 0, 0, 0])),
              (2, 3, bytes([0, 0x2A, 1, 0x0D])), (2, 4, bytes([2, 0]))]

    def test_reads_an_answer_with_or_without_a_vlan_tag(self):
        for vlan in (False, True):
            device = scan.parse(answer(7, self.BLOCKS, vlan), 7)
            self.assertEqual(("00-11-22-33-44-55", "plc_1", "S7-1500", "192.168.10.20", "255.255.255.0", "002A:010D", "IO controller"),
                             tuple(device[k] for k in ("mac", "name", "type", "ip", "mask", "vendor", "role")))

    def test_ignores_other_frames(self):
        self.assertIsNone(scan.parse(answer(8, self.BLOCKS), 7))
        self.assertIsNone(scan.parse(b"\0" * 60, 7))
        self.assertIsNone(scan.parse(b"", 7))

    def test_asks_every_device_and_lists_each_once(self):
        class Port:
            def __init__(port, adapter):
                port.frames = []

            def send(port, frame):
                self.assertEqual((60, scan.MULTICAST), (len(frame), frame[:6]))
                xid = struct.unpack_from(">I", frame, 18)[0]
                port.frames = [answer(xid, self.BLOCKS), answer(xid, self.BLOCKS)]

            def receive(port):
                return port.frames.pop() if port.frames else None

            def close(port):
                pass

        self.assertEqual(["plc_1"], [d["name"] for d in scan.identify("{x}", "02-00-00-00-00-01", 0.05, Port)])


class CacheTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.project = self.root / "P" / "P.ap21"
        (self.project.parent / "System").mkdir(parents=True)
        self.project.write_text("project")
        (self.project.parent / "System" / "PEData.plf").write_text("data")
        self.exports = 0

        def exporter(source, folder, device):
            self.exports += 1
            export_folder(folder)
        self.app = App(Monitor(fake_link), exporter, self.root / "layouts", cache=ProjectCache(self.root / "cache"))

    def load(self, **options):
        self.app.load(str(self.project), **options).join(10)
        self.assertEqual("ready", self.app.project["state"], self.app.project["message"])
        return len(self.app.monitor.variables)

    def test_an_unchanged_project_is_exported_once(self):
        first = self.load()
        self.assertEqual((first, 1), (self.load(), self.exports))
        self.assertIsNotNone(self.app.project["exported"])

    def test_a_save_or_a_request_exports_again(self):
        self.load()
        (self.project.parent / "System" / "PEData.plf").write_text("data, saved again")
        self.load()
        self.load(fresh=True)
        self.assertEqual(3, self.exports)

    def test_recent_list_is_newest_first_without_repeats(self):
        cache = ProjectCache(self.root / "recent")
        for address in ["a", "b", "a"] + [str(n) for n in range(10)]:
            cache.remember("plcs", address)
        self.assertEqual(["9", "8", "7", "6", "5", "4", "3", "2"], cache.recent()["plcs"])
        cache.remember("plcs", "5")
        self.assertEqual(["5", "9"], cache.recent()["plcs"][:2])


class TreeTests(unittest.TestCase):
    def test_blocks_types_tags_and_hardware(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            export_folder(root)
            (root / "sources").mkdir()
            (root / "sources" / "0.scl").write_text("BEGIN", encoding="utf-8")
            (root / "tree.json").write_text(json.dumps({
                "project": {"name": "Demo"}, "plc": "PLC_1", "types": [],
                "devices": [{"name": "Station", "items": [{"name": "PLC_1", "type_identifier": "OrderNumber:X"}]}],
                "blocks": [{"name": "Data", "number": 7, "type": "GlobalDB", "folder": "Sub"},
                           {"name": "Secret", "number": 9, "type": "FB", "folder": ""}],
                "sources": {"Data": "sources/0.scl"}}), encoding="utf-8")
            nodes, details = load_tree(root)
        project = nodes[0]
        self.assertEqual(["Devices & modules", "PLC_1"], [n["label"] for n in project["children"]])
        blocks = project["children"][1]["children"][0]["children"]
        self.assertEqual(["Fast [DB8]", "Sub", "Secret"], sorted([n["label"] for n in blocks], key=["Fast [DB8]", "Sub", "Secret"].index))
        data = details[blocks[[n["label"] for n in blocks].index("Sub")]["children"][0]["id"]]
        self.assertEqual("BEGIN", data["source"])
        self.assertIn("Data.level", [m.get("path") for m in data["members"]])
        self.assertTrue(any(d.get("tags") for d in details.values()))

    def test_an_export_without_a_listing_still_has_a_tree(self):
        with tempfile.TemporaryDirectory() as directory:
            export_folder(Path(directory))
            nodes, details = load_tree(directory)
        self.assertEqual("PLC", nodes[1]["label"])
        self.assertTrue(details)


class EditTests(unittest.TestCase):
    def test_malformed_changes_are_refused(self):
        for change in ({"kind": "source", "suffix": ".exe", "text": "x"}, {"kind": "tags", "table": "IO", "rows": [{"name": "a", "type": "Bool"}, {"name": "A", "type": "Int"}]},
                       {"kind": "hardware", "ip": "300.1.1.1"}, {"kind": "hardware"}, {"kind": "other"}):
            self.assertRaises(ValueError, editing.check, change)
        editing.check({"kind": "hardware", "ip": "192.168.0.1", "mask": "255.255.255.0"})

    def test_the_tag_table_holds_exactly_the_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            export_folder(Path(directory))
            path = Path(directory) / "tags" / "IO.xml"
            names = [t.findtext("./AttributeList/Name") for t in ET.parse(path).getroot().iter("SW.Tags.PlcTag")]
            editing.edit_tags(path, [{"original": names[0], "name": "renamed", "type": "Bool", "address": "%M9.0", "comment": "c"},
                                     {"original": "", "name": "added", "type": "Int", "address": "%MW20", "comment": ""}])
            root = ET.parse(path).getroot()
        self.assertEqual(["renamed", "added"], [t.findtext("./AttributeList/Name") for t in root.iter("SW.Tags.PlcTag")])
        self.assertEqual("c", next(root.iter("Text")).text)
        ids = [e.get("ID") for e in root.iter() if "ID" in e.attrib]
        self.assertEqual(len(ids), len(set(ids)))

    def test_saving_needs_a_project_that_has_not_changed(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "P.ap21"
            project.write_text("p")
            app = App(Monitor(fake_link), lambda source, folder, device: export_folder(folder), Path(directory) / "layouts")
            change = {"kind": "source", "suffix": ".scl", "text": "x"}
            self.assertRaisesRegex(ValueError, "load a", app.save, change)
            app.load(str(project)).join(10)
            project.write_text("saved by somebody else")
            self.assertRaisesRegex(ValueError, "saved since", app.save, change)


class SclCheckTests(unittest.TestCase):
    def test_correct_code_has_no_findings(self):
        code = """FUNCTION "F" : Int
TITLE = odd ( title
VAR_INPUT
  type : Int;
END_VAR
BEGIN
  REGION it's (one
    #F := #type := 0;  // a chain
    "DB".IN := 'a ( $' string';
  END_REGION
END_FUNCTION
"""
        self.assertEqual([], check(code, {"db"}))

    def test_mistakes_are_located(self):
        code = """FUNCTION_BLOCK "A"
VAR
  x : Int;
END_VAR
BEGIN
  #x := 1
  #x := 2;
  #y := "Nothing";
  IF #x > 0
    #x := (1 + 2;
  END_IF;
  FOR #x := 0 TO 3 DO
END_FUNCTION_BLOCK
"""
        self.assertEqual([(6, "';' is missing after this statement"), (8, "#y is not declared"),
                          (8, '"Nothing" is not in the project'), (9, "THEN is missing"), (10, "( is not closed"),
                          (12, "END_FOR is missing for this FOR")],
                         [(d["line"], d["message"]) for d in check(code, {"a"})])


class CpuTests(unittest.TestCase):
    def test_state_and_identity(self):
        link = fake_link()
        link.client.get_cpu_state = lambda: "S7CpuStatusRun"
        link.client.get_cpu_info = lambda: type("I", (), {k: b"x\0" for k in ("ModuleTypeName", "ASName", "ModuleName", "SerialNumber")})()
        monitor = Monitor(lambda *_: link)
        self.assertEqual({"connected": False}, monitor.cpu())
        monitor.link = link
        cpu = monitor.cpu()  # the order code is refused by this one: the rest is kept
        self.assertEqual((True, "RUN", "x"), (cpu["connected"], cpu["state"], cpu["type"]))


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.app = App(Monitor(fake_link))
        self.server = make_server(self.app, 0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]

    def request(self, path, body=None, headers=None):
        if headers is None:
            headers = {"Content-Type": "application/json"} if body is not None else {}
        data = None if body is None else json.dumps(body).encode()
        try:
            with urllib.request.urlopen(urllib.request.Request(self.url + path, data, headers), timeout=5) as reply:
                return reply.status, reply.read()
        except urllib.error.HTTPError as error:
            return error.code, error.read()

    def test_loads_an_export_folder(self):
        with tempfile.TemporaryDirectory() as directory:
            export_folder(Path(directory))
            self.app.load(directory).join(10)
        status, body = self.request("/api/project")
        self.assertEqual((200, "ready", 9), (status, json.loads(body)["state"], len(json.loads(body)["variables"])))
        self.assertIn(b"PLC monitor", self.request("/")[1])

    def test_a_taken_port_is_not_shared(self):
        self.assertRaises(OSError, make_server, self.app, self.server.server_address[1])

    def test_refuses_other_sites(self):
        self.assertEqual(403, self.request("/api/project", headers={"Host": "evil.example"})[0])
        self.assertEqual(403, self.request("/api/write", {"name": "n"}, {"Content-Type": "text/plain"})[0])

    def test_errors_reach_the_page(self):
        status, body = self.request("/api/write", {"name": "nothing", "value": "1"})
        self.assertEqual((400, "unknown variable nothing"), (status, json.loads(body)["error"]))


if __name__ == "__main__":
    unittest.main()
