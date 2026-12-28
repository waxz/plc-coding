"""Checksums of projects, and settings that go to one item only; no TIA Portal needed."""
import json
import argparse
import copy
import unittest

import checksum
import tia
import tia_project
import vscode_bridge
import test_multiplc as multi

PROJECT = multi.PROJECT


class ThroughTheBridge(unittest.TestCase):
    setUp = multi.TwoPlcProject.setUp
    requests = multi.TwoPlcProject.requests

    def run_it(self, against=None, device=None):
        return vscode_bridge.run(argparse.Namespace(command="checksum", project=PROJECT, against=against, device=device),
                                 lambda text: None)

    def test_one_plc_alone(self):
        self.assertEqual({"PLC_2"}, set(self.run_it(PROJECT, "PLC_2")["plcs"]))
        with self.assertRaisesRegex(tia.TiaError, "no PLC PLC_9 in this project"):
            self.run_it(device="PLC_9")

    def test_the_pc_computes_it_and_sends_no_source(self):
        found = self.run_it()
        self.assertEqual({"PLC_1", "PLC_2"}, set(found["plcs"]))
        self.assertEqual(64, len(found["checksum"]))
        self.assertIn("block Motor", found["plcs"]["PLC_1"]["objects"])
        self.assertNotIn("FUNCTION_BLOCK", str(found))
        self.assertEqual([], [r for r in self.requests() if r[:2] == ["file", "get"]])
        self.assertEqual([], list((self.here / "windows").glob("checksum-*")))  # nothing is left there
        self.assertEqual([], [r for r in self.requests() if r[:2] == ["project", "save"]])

    def test_the_same_project_has_the_same_checksum(self):
        result = self.run_it(PROJECT)
        self.assertTrue(result["identical"], result)
        self.assertEqual(1, len(set(result["checksums"])))

    def test_many_commands_travel_in_one_request(self):
        with tia.session(PROJECT) as session:
            calls, call = [], session._call
            session._call = lambda method, path, *a, **k: (calls.append(method), call(method, path, *a, **k))[1]
            found = session.run_many([("blocks", "list"), ("types", "list"), ("device", "setting", "no", "such", "x")], check=False)
            self.assertEqual(1, calls.count("POST"))
            self.assertEqual("Motor", found[0][0]["name"])
            self.assertIsInstance(found[2], tia.TiaError)
            before = len(self.requests())
            with self.assertRaisesRegex(tia.TiaError, "403"):  # checked as single ones are, and nothing of it runs
                session.run_many([("blocks", "list"), ("file", "get", "C:/secret"), ("blocks", "list")])
            self.assertEqual(before, len(self.requests()))

    def test_a_setting_goes_to_one_item(self):
        with tia.session(PROJECT) as session:
            rows = [{"item": "DI_1", "name": "Comment", "writable": True}, {"item": "DI_2", "name": "Comment", "writable": True}]
            run, sent = session.run, []
            session.run = lambda *words, **k: (sent.append(words), rows)[1] if words[:2] == ("device", "attribute") else sent.append(words)
            with self.assertRaisesRegex(tia.TiaError, "2 items have it"):
                session.set_setting("Comment", "x", device="PLC_1")
            session.set_setting("Comment", "x", "DI_2", "PLC_1")
            self.assertEqual(("device", "setting", "DI_2", "Comment", "x", "--device", "PLC_1"), sent[-1])
            session.run = run

    def test_an_old_tia_exe_is_named(self):
        with tia.session(PROJECT) as session:
            def old(*words, **options):
                raise tia.TiaError("device add|plug|ip|attribute", 2)
            run, session.run = session.run, old
            with self.assertRaisesRegex(tia.OldTool, "update it"):
                session.set_setting("Comment", "x", "DI_2", "PLC_1")
            session.run = run


class Compare(unittest.TestCase):
    def setUp(self):
        plc = {"checksum": "1", "unread": {}, "objects": {"block A": "a", "block B": "b", "settings CPU": "s"}}
        self.a = {"checksum": "x", "plcs": {"P": plc}}
        self.b = copy.deepcopy(self.a)

    def test_it_names_what_differs(self):
        self.b["plcs"]["P"]["objects"].update({"block B": "other", "block C": "c"})
        result = checksum.compare(self.a, self.b)
        self.assertFalse(result["identical"])
        self.assertEqual((["block B"], ["block C"]), (result["plcs"]["P"]["different"], result["plcs"]["P"]["only_in_second"]))

    def test_what_could_not_be_read_is_never_called_identical(self):
        del self.a["plcs"]["P"]["objects"]["block A"]
        self.a["plcs"]["P"]["unread"]["A"] = "not compiled"
        result = checksum.compare(self.a, self.b)
        self.assertFalse(result["identical"])
        self.assertTrue(result["same_as_far_as_read"])
        self.assertEqual(1, result["unread"])

    def test_a_missing_plc_differs(self):
        self.b["plcs"] = {}
        self.assertFalse(checksum.compare(self.a, self.b)["same_as_far_as_read"])


class Build(unittest.TestCase):
    setUp = multi.TwoPlcProject.setUp
    requests = multi.TwoPlcProject.requests
    pull = multi.TwoPlcProject.pull

    def test_settings_reach_their_own_item_or_are_reported(self):
        import json
        tia_project.capture(PROJECT, self.root)
        self.pull()
        file = self.root / "hardware" / "S1.json"
        hardware = json.loads(file.read_text())
        hardware["settings"]["OPC UA_1"]["OpcUaServer"] = "True"
        hardware["settings"]["Gone_1"] = {"Name": "Gone_1"}
        file.write_text(json.dumps(hardware))
        start = len(self.requests())
        built = tia_project.build(self.root, self.here / "built")
        sent = [r for r in self.requests()[start:] if r[:2] == ["device", "setting"]]
        self.assertEqual({"OPC UA_1"}, {r[2] for r in sent})
        self.assertTrue(any("no Gone_1" in f["message"] for f in built["findings"]), built["findings"])

    def test_a_source_comes_after_what_it_uses(self):
        for name, uses in (("a", "c"), ("b", ""), ("c", "b")):
            (self.root / f"{name}.udt").write_text(f'TYPE "{name}"\nVERSION : 0.1\nSTRUCT\n x : "{uses or "elsewhere"}";\nEND_STRUCT;\nEND_TYPE\n')
        self.assertEqual(["b", "c", "a"], [f.stem for f in tia_project.in_order(sorted(self.root.glob("*.udt")))])

    def test_one_refused_source_does_not_send_the_others_one_by_one(self):
        from vscode_bridge import for_import
        for name in "abcd":
            (self.root / f"{name}.db").write_text(f'DATA_BLOCK "{name}"\nBEGIN\nEND_DATA_BLOCK\n')
        sent = []

        class Plc:
            def import_sources(self, path):
                names = [n for n in "abcd" if f'"{n}"' in path.read_text()]
                sent.append("".join(names))
                if "c" in names:
                    raise tia.TiaError(" ".join(f'Generating block "{n}"...\n' + ("Could not find type." if n == "c" else
                                                "Block was successfully compiled.") for n in names))
        (self.here / "work").mkdir()
        refused = tia_project.generate(Plc(), sorted(self.root.glob("*.db")), lambda t: None, for_import, self.here / "work")
        self.assertEqual(["abcd", "abd", "c"], sent)
        self.assertEqual(["c.db"], [f.name for f, _ in refused])

    def test_an_item_with_a_translated_name_is_found_but_never_guessed(self):
        mine = {"CPU": {"a": 1}, "接口_1": {"ip": 1, "Name": "接口_1"}, "端口_1": {"p": 1}, "端口_2": {"p": 1}, "机架": {"r": 1}}
        new = {"CPU": {"a": 1}, "interface_1": {"ip": 1, "Name": "interface_1"}, "Port_1": {"p": 1}, "Port_2": {"p": 1},
               "x": {"r": 1}, "y": {"r": 1}}
        self.assertEqual({"CPU": "CPU", "接口_1": "interface_1", "端口_1": "Port_1", "端口_2": "Port_2"},
                         tia_project._same_items(mine, new))
        ntp = {"接口_1": dict.fromkeys("abcdefg")}  # f and g are only there once it is set
        self.assertEqual({"接口_1": "interface_1"}, tia_project._same_items(ntp, {"interface_1": dict.fromkeys("abcde"), "z_1": {"q": 1}}))
        self.assertEqual({}, tia_project._same_items(ntp, {"interface_1": dict.fromkeys("abc")}))

    def test_the_default_table_and_timer_blocks_are_not_a_difference(self):
        import checksum
        table = '<?xml version="1.0"?><T><Name>{}</Name><MultilingualTextItem><AttributeList><Text>{}</Text></AttributeList></MultilingualTextItem></T>'
        one, other, more = (checksum._alike({"kind": "tag", "name": n, "text": table.format(n, t)})
                            for n, t in (("默认变量表", ""), ("Default tag table", " "), ("Default tag table", "hello")))
        self.assertEqual(one, other)
        self.assertNotEqual(one, more)
        side = lambda o: {"checksum": "", "plcs": {"P": {"checksum": "", "unread": {}, "objects": o}}}  # noqa: E731
        self.assertTrue(checksum.compare(side({"block T1": "a"}), side({"block T1": "a", "number T1": "b"}))["identical"])
        self.assertFalse(checksum.compare(side({"block T1": "a"}), side({"block T1": "a", "number T2": "b"}))["identical"])

    def test_the_default_table_goes_into_the_one_the_station_has(self):
        from types import SimpleNamespace
        file = self.root / "默认变量表.xml"
        file.write_text("<Name>默认变量表</Name><Name>默认变量表</Name>", encoding="utf-8")
        plc = SimpleNamespace(tags=SimpleNamespace(list=lambda: [{"name": "Default tag table"}]))
        sent, = tia_project._tag_tables(plc, [file], self.here)
        self.assertEqual("<Name>Default tag table</Name><Name>默认变量表</Name>", sent.read_text(encoding="utf-8"))

    def test_sources_come_in_the_order_tia_needs(self):
        for name, text in {"t.udt": 'TYPE "T"', "code.scl": 'FUNCTION_BLOCK "Fb"\nBEGIN\n"plain".a.x2 := 1;', "plain.db": 'DATA_BLOCK "plain"\nSTRUCT',
                           "typed.db": 'DATA_BLOCK "typed"\n"T"\nBEGIN\n"Other"\n', "inst.db": 'DATA_BLOCK "inst"\n"Fb"\n\nBEGIN',
                           "lad.db": 'DATA_BLOCK "lad"\n"LadFb"\n\nBEGIN'}.items():
            (self.root / name).write_text(text)
        self.assertEqual([["t.udt"], ["plain.db", "typed.db"], ["code.scl"], ["inst.db"], ["lad.db"]],
                         [[f.name for f in stage] for stage in tia_project._stages(self.root)])

    def test_a_library_version_tia_no_longer_makes(self):
        from types import SimpleNamespace
        from vscode_bridge import for_import
        file = self.root / "R.db"
        file.write_text("DATA_BLOCK \"R\"\n{InstructionName := 'Receive_P2P';\n LibVersion := '1.5' }\nVERSION : 1.5\n")

        def take(path):
            if "LibVersion := '1.7'" not in path.read_text(encoding="utf-8-sig"):
                raise tia.TiaError("no")
        (self.here / "work").mkdir()
        self.assertEqual(("1.5", "1.7"), tia_project._nearest_version(SimpleNamespace(import_sources=take), file, for_import, self.here / "work"))
        self.assertIn("'1.5'", file.read_text())  # the file stays as it is

    def test_values_tia_writes_in_its_own_way(self):
        import checksum
        text = lambda t: checksum._alike({"kind": "block", "name": "A", "text": t})[1]  # noqa: E731
        self.assertEqual(text("a := true; b := 16#4000_0000; c := T#5ms; d := 16#0000;"), text("a := TRUE; b := 16#40000000; c := T#5MS; d := 16#0;"))
        for one, other in (("a := true;", "a := false;"), ("'true'", "'TRUE'"), ("// 16#0a", "// 16#A"), ("16#10", "16#1"), ('"true"', '"TRUE"')):
            self.assertNotEqual(text(one), text(other))

    def test_addresses_of_the_other_interfaces(self):
        from types import SimpleNamespace
        sent, warned = [], []
        fake = SimpleNamespace(run=lambda *words: sent.append(words))
        modules = [{"name": "DI", "slot": 3}, {"name": "CP", "slot": 2, "addresses": [{"address": "10.0.0.5", "mask": "255.0.0.0"}]}]
        tia_project._addresses(fake, "P", modules, [{"address": "10.0.0.1"}, {"address": "10.0.1.1"}], warned)
        self.assertEqual([("device", "address", "P", "10.0.1.1", "2", "--device", "P"),
                          ("device", "address", "CP", "10.0.0.5", "1", "--mask", "255.0.0.0", "--device", "P")], sent)

        def old(*words):
            raise tia.TiaError("usage: device add|plug|ip|attribute|setting", 2)
        tia_project._addresses(SimpleNamespace(run=old), "P", modules, [], warned)
        self.assertIn("update it", warned[0])

    def test_i_devices_find_their_controller_among_io_systems_of_one_name(self):
        from types import SimpleNamespace
        system = {"name": "IO", "number": "100"}

        def row(plc, controller=None, **more):
            to = {"connected_to": dict(system, **({"controller": controller} if controller else {}))} if more.pop("to", controller) else {}
            return {"plc": plc, "interface": 1, "subnet": "PN", "io_system": dict(system), "areas": [], **to, **more}

        def connected(rows):
            sent, warned = [], []
            tia_project._connect(SimpleNamespace(run=lambda *words: sent.append(words[1:])), rows, {r["plc"] for r in rows}, lambda t: None, warned)
            return [w for w in sent if w[0] == "connect"], sum(w[0] == "iosystem" for w in sent), warned
        rows = [row("Main"), row("Mid", "Main/1", device_number="11"), row("Line", "Mid/1", device_number="4"), row("Last", "Mid/1")]
        self.assertEqual(([("connect", "Mid/1", "IO", "11", "Main/1"), ("connect", "Line/1", "IO", "4", "Mid/1"),
                           ("connect", "Last/1", "IO", "-", "Mid/1")], 4, []), connected(rows))
        sent, _, warned = connected([row("Main"), row("Mid", to=True), row("Line", to=True)])  # read with an older tia.exe
        self.assertEqual([], sent)
        self.assertIn("2 controllers have an IO system named IO", warned[0])

    def test_modules_get_their_addresses_and_a_wrong_one_is_named(self):
        from types import SimpleNamespace
        row = lambda place, start, item="DQ", io="Output": {"place": place, "item": item, "io": io, "start": start, "length": 8}  # noqa: E731
        sent, warned = [], []

        def station(rows, stuck=()):
            def run(*words):
                sent.append(words[3:])
                for place, io, start in (w.split("=") for w in words[3:]):
                    for r in rows:
                        if (r["place"], r["io"]) == (place, io) and place not in stuck:
                            r["start"] = int(start)
                return {"addresses": rows, "refused": [{"address": f"{p}=Output", "why": "in use"} for p in stuck]}
            return SimpleNamespace(run=run)
        wanted = tia_project._io(station([row("0/2", 2), row("0/3", 12)]), "P")[0]
        sent.clear()
        tia_project._set_io(station([row("0/2", 8), row("0/3", 12)]), "P", wanted, warned)
        self.assertEqual(([(), ("0/2=Output=2",)], []), (sent, warned))
        tia_project._set_io(station([row("0/2", 8), row("0/3", 12), row("0/1/32", 1000, "Pulse_1")], ["0/2"]), "P", wanted, warned)
        self.assertIn("WRONG ADDRESS: DQ Output 2 is at 8: in use", warned[0])
        self.assertIn("also uses Pulse_1 Output 1000", warned[1])
        tia_project._set_io(station([row("0/3", 12)]), "P", wanted, warned)
        self.assertIn("DQ Output 2 is not in the new station", warned[2])
        tia_project._set_io(station([]), "P", None, warned)
        self.assertIn("TIA chose them", warned[3])

    def test_axes_and_connections_come_before_the_program(self):
        tia_project.capture(PROJECT, self.root)
        self.pull()
        hardware = json.loads(next((self.root / "hardware").glob("*.json")).read_text(encoding="utf-8"))
        self.assertEqual(2, hardware["io"]["0/2=Output"]["start"])
        self.assertEqual("Axis_1", hardware["technology"][0]["name"])
        start = len(self.requests())
        tia_project.build(self.root, self.here / "built")
        steps = [r[:2] for r in self.requests()[start:]]
        self.assertLess(steps.index(["tags", "import"]), steps.index(["technology", "set"]))
        self.assertLess(steps.index(["technology", "set"]), steps.index(["source", "import"]))

    def test_an_s7_1200_i_device_without_its_transfer_areas_is_named(self):
        from types import SimpleNamespace
        network = [{"plc": "Main", "interface": 1, "subnet": "PN", "io_system": {"name": "IO"}, "areas": []},
                   {"plc": "Line", "interface": 1, "subnet": "PN", "connected_to": {"name": "IO", "controller": "Main/1"}, "areas": []}]
        warned = []
        tia_project._connect(SimpleNamespace(run=lambda *words: None), network, {"Main", "Line"}, lambda t: None, warned,
                             types={"Main": "OrderNumber:6ES7 512-1DK01-0AB0/V2.1", "Line": "OrderNumber:6ES7 214-1AG40-0XB0/V4.2"})
        self.assertEqual(1, len(warned))
        self.assertIn("--copy-of", warned[0])

    def test_only_the_known_i_device_error_is_skipped(self):
        from types import SimpleNamespace
        no_areas = "Error in I-device: There is no IO-controller/device address assignment."

        def station(plc, *errors):
            return [{"state": "Error", "text": "S  ", "depth": 2}, {"state": "Error", "text": f"{plc}  ", "depth": 4},
                    {"state": "Error", "text": "PROFINET interface_1  ", "depth": 5},
                    *({"state": "Error", "text": e, "depth": 6} for e in errors)]

        def compiled(messages, errors):
            clean = {"errors": 0, "messages": []}
            plc = SimpleNamespace(compile=lambda hardware: {"errors": errors, "messages": messages} if hardware else clean)
            result = tia_project._compile_plc(plc, [], lambda t: None, {"Line", "Next"})
            return result["errors"], [f["message"] for f in result["findings"]]
        self.assertEqual((0, []), compiled(station("Line", no_areas) + station("Next", no_areas), 2))
        self.assertEqual((1, ["Another error"]), compiled(station("Line", no_areas, "Another error"), 2))
        self.assertEqual((1, [no_areas]), compiled(station("Line", no_areas) + station("Main", no_areas), 2))  # not a known one

    def test_plcs_are_connected_as_they_were(self):
        from types import SimpleNamespace
        network = [{"plc": "Main", "interface": 1, "subnet": "PN", "io_system": {"name": "IO", "number": "100"}, "areas": []},
                   {"plc": "Line", "interface": 1, "subnet": "PN", "connected_to": {"name": "IO", "number": "100"}, "device_number": "3",
                    "areas": [{"name": "A1", "type": "CD", "direction": "LocalToPartner", "to_partner": "8", "to_local": "0",
                               "local": [{"io": "Output", "start": "500"}], "partner": [{"io": "Input", "start": "350"}]}]}]
        sent, warned = [], []
        fake = SimpleNamespace(run=lambda *words: sent.append(words[1:]))
        tia_project._connect(fake, network, {"Main", "Line"}, lambda t: None, warned)
        self.assertEqual([("subnet", "Main/1", "PN"), ("subnet", "Line/1", "PN"), ("iosystem", "Main/1", "IO", "100"),
                          ("connect", "Line/1", "IO", "3"),
                          ("area", "Line/1", "A1", "CD", "LocalToPartner", "8", "0", "local:Output:500", "partner:Input:350")], sent)
        sent.clear()
        tia_project._connect(fake, network, {"Line"}, lambda t: None, warned)
        self.assertEqual([("subnet", "Line/1", "PN"), ("area", "Line/1", "A1", "CD", "LocalToPartner", "8", "0", "local:Output:500")], sent)
        self.assertIn("its controller Main is not in this build", warned[0])

    def test_a_build_on_a_copy_of_the_original(self):
        tia_project.capture(PROJECT, self.root)
        self.pull()
        same = len(self.requests())
        tia_project.build(self.root, self.here / "built", copy_of=PROJECT)
        self.assertFalse([r for r in self.requests()[same:] if r[:2] in (["tags", "import"], ["source", "import"], ["blocks", "import"])])
        table = next((self.root / "tia-source" / "PLC_1" / "tags").rglob("*.xml"))
        table.write_text("<Document>changed</Document>")
        start = len(self.requests())
        built = tia_project.build(self.root, self.here / "built", copy_of=PROJECT)
        self.assertEqual(0, built["errors"])
        self.assertIn("Line1.ap21", built["project"])
        steps = [r[:2] for r in self.requests()[start:]]
        for made_new in (["project", "new"], ["device", "add"], ["device", "plug"], ["network", "connect"]):
            self.assertNotIn(made_new, steps)
        order = [steps.index(s) for s in (["project", "archive"], ["project", "retrieve"], ["tags", "import"], ["project", "save"])]
        self.assertEqual(sorted(order), order)
        self.assertIn(["file", "delete"], steps[order[-1]:])  # the archive, once the copy is saved

    def test_languages_come_first_and_a_refused_file_does_not_end_the_build(self):
        from unittest import mock
        tia_project.capture(PROJECT, self.root)
        self.pull()
        table = next((self.root / "tia-source" / "PLC_1" / "tags").rglob("*.xml"))
        table.write_text("<Document><Culture>zh-CN</Culture></Document>")
        start, refused = len(self.requests()), tia.TiaError("failed: IO.xml: refused\\n\\nfor a reason")
        with mock.patch("tia._Objects.import_files" if hasattr(tia, "_Objects") else "tia.Objects.import_files", side_effect=refused):
            built = tia_project.build(self.root, self.here / "built")
        steps = [r[:3] for r in self.requests()[start:]]
        self.assertIn(["project", "languages", "zh-CN"], steps)
        self.assertGreater(built["errors"], 0)
        self.assertTrue(any("for a reason" in f["message"] for f in built["findings"]))


if __name__ == "__main__":
    unittest.main()
