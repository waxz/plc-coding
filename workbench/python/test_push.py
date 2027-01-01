"""A push against a stand-in that refuses what TIA V21 refused (seen on a real project): the source of a LAD block, the
instance data block of an FB that is not there yet, and deleting the default tag table.

    python -m unittest test_push
"""
import contextlib
import re
import tempfile
import unittest
from unittest import mock
import json
from pathlib import Path

import project_sync
import tagtable
from sclang import order, plcs
from tia import TiaError

LAD = '<?xml version="1.0" encoding="utf-8"?>\n<Document>\n<SW.Blocks.{kind} ID="0"><AttributeList><Name>{name}</Name></AttributeList></SW.Blocks.{kind}>\n</Document>\n'
SCL = 'ORGANIZATION_BLOCK "Main"\nVERSION : 0.1\nBEGIN\n   ;\nEND_ORGANIZATION_BLOCK\n'
INSTANCE = 'DATA_BLOCK "Pump_DB"\nVERSION : 0.1\n"Pump"\nBEGIN\nEND_DATA_BLOCK\n'
CALL = "error: Error when calling method '{}' of type 'Siemens.Engineering.SW'.\n\n"


class Kind:
    def __init__(self, plc, held):
        self.plc, self.held = plc, held

    def list(self):
        return [{"name": n, **({"language": v[0]} if self is self.plc.blocks else {})} for n, v in self.held.items()]

    def export(self, folder, name=None, check=True):
        Path(folder).mkdir(parents=True, exist_ok=True)
        made = []
        for n, (_, text) in self.held.items():
            if name in (None, n):
                made.append(Path(folder) / f"{n}.xml")
                made[-1].write_text(text, encoding="utf-8")
        return made

    def import_files(self, path):
        text = Path(path).read_text(encoding="utf-8-sig")
        self.held[re.search("<Name>(.*?)<", text)[1]] = ("LAD", text)

    def delete(self, name):
        if self is self.plc.tags:
            raise TiaError(CALL.format("Delete") + "The operation is not valid because of the current status of object.")
        del self.held[name]


class Plc:
    def __init__(self):
        self.blocks = Kind(self, {"Main": ("LAD", LAD.format(kind="OB", name="Main"))})
        self.types, self.watch = Kind(self, {}), Kind(self, {})
        self.tags = Kind(self, {"Default tag table": ("", tagtable.write("Default tag table", [{"name": "a", "type": "Bool", "address": "%M0.0"}]))})
        self.saved = False

    def export_source(self, file, *names):
        if any(self.blocks.held[n][0] == "LAD" for n in names):
            raise TiaError(CALL.format("GenerateSource") + "Select a block that only includes SCL or STL.")
        Path(file).write_text("".join(self.blocks.held[n][1] for n in names), encoding="utf-8")

    def import_sources(self, path):
        text = Path(path).read_text(encoding="utf-8-sig")
        word, name, _ = project_sync.split(text)[0]
        if '"Pump"\n' in text and "Pump" not in self.blocks.held:
            raise TiaError(CALL.format("GenerateBlocksFromSource") + 'Could not find type "Pump".')
        self.blocks.held[name] = ("DB" if word == "DATA_BLOCK" else "SCL", text)

    def compile(self):
        return {"errors": 0, "warnings": 0, "messages": []}

    # the session
    def plc(self, name=None):
        return self

    def project_info(self):
        return {"plcs": [{"name": "PLC_1"}]}

    def save_project(self):
        self.saved = True


class Push(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root, self.plc, self.said = Path(folder.name).resolve(), Plc(), []
        project_sync.pull(self.plc, self.root, None, self.said.append)
        self.own = self.root / "tia-source" / "PLC_1"

    def compare(self):
        return {r["name"]: r["status"] for r in project_sync.compare(self.plc, self.root, None, self.said.append)["rows"]}

    def push(self):
        guard = contextlib.nullcontext(type("Guard", (), {})())
        return project_sync.push(self.plc, self.root, [], "p.ap21", self.said.append, lambda *_: guard)

    def test_the_ladder_main_is_replaced_by_a_text_one(self):
        # as after "Keep mine" for a block of two languages: the file Main.scl, TIA's ladder text as its base
        (self.own / "blocks" / "Main.xml").unlink()
        folder = project_sync.Folder(self.root)
        old = next(r for r in folder.manifest["objects"] if r.endswith("Main.xml"))
        new = old.replace(".xml", ".scl")
        project_sync.write(folder.base(new), self.plc.blocks.held["Main"][1])
        folder.manifest["objects"][new] = folder.manifest["objects"].pop(old)
        folder.save()
        (self.own / "blocks" / "Main.scl").write_text(SCL, encoding="utf-8")
        self.assertEqual("here", self.compare()["Main"])
        done = self.push()
        self.assertTrue(done["saved"], done)
        self.assertEqual("SCL", self.plc.blocks.held["Main"][0])
        self.assertEqual("same", self.compare()["Main"])
        # and changed there meanwhile, it is a conflict as any other
        (self.own / "blocks" / "Main.scl").write_text(SCL.replace(";", "; ;"), encoding="utf-8")
        self.plc.blocks.held["Main"] = ("LAD", LAD.format(kind="OB", name="Main"))
        self.assertEqual([new], self.push()["conflicts"])

    def test_an_instance_waits_for_its_ladder_block(self):
        (self.own / "blocks" / "Pump_DB.db").write_text(INSTANCE, encoding="utf-8")
        (self.own / "blocks" / "Pump.xml").write_text(LAD.format(kind="FB", name="Pump"), encoding="utf-8")
        self.assertTrue(self.push()["saved"])
        self.assertLessEqual({"Pump", "Pump_DB"}, set(self.plc.blocks.held))

    def test_what_stays_refused_is_said_and_nothing_is_saved(self):
        (self.own / "blocks" / "Pump_DB.db").write_text(INSTANCE, encoding="utf-8")
        done = self.push()
        self.assertEqual((False, 1, False), (done["saved"], done["errors"], self.plc.saved))
        self.assertIn('Could not find type "Pump"', done["findings"][0]["message"])

    def test_what_was_deleted_in_tia_is_sent_again(self):
        (self.own / "blocks" / "Pump_DB.db").write_text(INSTANCE, encoding="utf-8")
        (self.own / "blocks" / "Pump.xml").write_text(LAD.format(kind="FB", name="Pump"), encoding="utf-8")
        self.assertTrue(self.push()["saved"])
        self.compare()
        self.assertEqual([], project_sync.Folder(self.root).changed())
        self.plc.blocks.held.clear()  # emptied behind the folder's back
        statuses = self.compare()
        self.assertEqual(("gone", "gone", "gone"), (statuses["Main"], statuses["Pump"], statuses["Pump_DB"]))
        self.assertEqual("gone", self.compare()["Main"])  # still said the second time
        done = self.push()
        self.assertTrue(done["saved"], done)
        self.assertEqual({"Main", "Pump", "Pump_DB"}, set(self.plc.blocks.held))
        self.assertEqual("same", self.compare()["Main"])

    def test_the_default_tag_table_is_emptied(self):  # where its deletion was asked for otherwise, as by an upload
        (self.own / "tags" / "Default tag table.xml").unlink()
        self.assertTrue(self.push()["saved"])
        self.assertNotIn("SW.Tags.PlcTag ", self.plc.tags.held["Default tag table"][1])
        self.assertNotIn("Default tag table", self.compare())
        self.assertEqual([], project_sync.Folder(self.root).deleted())

    def test_the_source_version_is_pushed_with_the_sources(self):
        import source_version
        (self.own / "blocks" / "Main.xml").unlink()
        (self.own / "blocks" / "Main.scl").write_text(SCL, encoding="utf-8")
        taken = self.plc.import_sources

        def formats(path):  # TIA writes a source in its own way
            text = Path(path).read_text(encoding="utf-8-sig")
            Path(path).write_text(text.replace("   ;", "\t  ;"), encoding="utf-8")
            taken(path)
        self.plc.import_sources = formats
        added = source_version.add(self.root)
        self.assertEqual(["SourceVersion.db", "WriteSourceVersion.scl"], [Path(f).name for f in added])
        with self.assertRaisesRegex(ValueError, "already"):
            source_version.add(self.root)

        def states():
            """(of the files, in the OB's file, in TIA's OB)"""
            said = source_version.check(self.root)
            return said["files"], said["pushed"], source_version.WRITTEN.search(self.plc.blocks.held["WriteSourceVersion"][1])[2]
        self.assertTrue(self.push()["saved"])
        first = states()
        self.assertEqual(1, len(set(first)), first)
        self.assertEqual({"same"}, set(self.compare().values()))
        # one changed file: the OB goes along
        main = self.own / "blocks" / "Main.scl"
        main.write_text(SCL.replace("   ;", "   ; ;"), encoding="utf-8")
        self.assertNotEqual(states()[0], states()[1])
        self.assertTrue(self.push()["saved"])
        second = states()
        self.assertEqual(1, len(set(second)), second)
        self.assertNotEqual(first, second)
        self.assertEqual({"same"}, set(self.compare().values()))
        # a changed file that is not sent counts as TIA has it
        (self.own / "blocks" / "Other.scl").write_text('FUNCTION "Other" : Void\nVERSION : 0.1\nBEGIN\n   ;\nEND_FUNCTION\n', encoding="utf-8")
        self.assertTrue(self.push()["saved"])
        third = states()
        main.write_text(SCL.replace("   ;", "   ; ; ;"), encoding="utf-8")
        other = self.own / "blocks" / "Other.scl"
        other.write_text(other.read_text(encoding="utf-8").replace(";\nEND", "; ;\nEND"), encoding="utf-8")
        guard = contextlib.nullcontext(type("Guard", (), {})())
        self.assertTrue(project_sync.push(self.plc, self.root, [str(other)], "p.ap21", self.said.append, lambda *_: guard)["saved"])
        files, held, there = states()
        self.assertEqual(held, there)
        self.assertNotIn(held, (files, third[0]))
        self.assertTrue(self.push()["saved"])  # the rest
        self.assertEqual(1, len(set(states())), states())
        # without the blocks nothing is added to a push
        for name in added:
            (self.root / name).unlink()
        self.assertTrue(self.push()["saved"])
        self.assertFalse(source_version.check(self.root)["there"])
        self.assertNotIn("WriteSourceVersion", self.plc.blocks.held)

    def test_what_the_checksum_is_over(self):
        import source_version
        one = {"a/Main.scl": SCL, "a/watch/W.xml": "<?xml?>"}
        self.assertEqual(source_version.checksum(one), source_version.checksum({"b/Main.scl": "\ufeff" + SCL.replace("\n", "\r\n"), **source_version.FILES}))
        self.assertNotEqual(source_version.checksum(one), source_version.checksum({"a/Main.scl": SCL.replace(";", "; // x")}))

    def test_the_blocks_run(self):
        import source_version
        import vscode_bridge
        vscode_bridge.softplc_package()
        from softplc import program
        from softplc.cpu import Cpu
        (self.own / "blocks" / "Main.xml").unlink()
        (self.own / "blocks" / "Main.scl").write_text(SCL, encoding="utf-8")
        source_version.add(self.root)
        cpu = Cpu(program.load(self.own))
        cpu.start()
        cpu.cycle()
        self.assertEqual("RUN", cpu.state, cpu.reason)
        self.assertEqual(source_version.check(self.root)["files"], cpu.read(source_version.NAME))

    def test_what_the_plc_says(self):
        import source_version
        source_version.add(self.root)
        own = source_version.check(self.root)["files"]

        class Source:
            period, says = 1, [OSError("starting"), "old", own]

            def read(self, names):
                said = self.says.pop(0)
                if isinstance(said, Exception):
                    raise said
                return {names[0]: said}

            def ping(self):
                raise OSError("starting")

            def close(self):
                pass
        with mock.patch("time.sleep"):
            said = source_version.check(self.root, url="x", wait=5, opener=Source)
            self.assertEqual((own, True), (said["plc"], said["same"]))
        Source.says = ["old"]
        said = source_version.check(self.root, url="x", opener=Source)
        self.assertEqual(("old", False), (said["plc"], said["same"]))
        Source.says = [OSError("starting")]
        said = source_version.check(self.root, url="x", opener=Source)
        self.assertEqual((None, None, "starting"), (said["plc"], said["same"], said["why"]))

    def test_the_order_is_known_before_tia_is_asked(self):
        (self.own / "blocks" / "Pump_DB.db").write_text(INSTANCE, encoding="utf-8")
        (self.own / "blocks" / "Pump.xml").write_text(LAD.format(kind="FB", name="Pump"), encoding="utf-8")
        self.assertTrue(self.push()["saved"])
        self.assertIn("Upload order: Pump.xml, Pump_DB.db", self.said)
        self.assertFalse([s for s in self.said if "once more" in s])


class OwnLayout(unittest.TestCase):
    """Sources written here and kept beside each other, not in blocks/ as a pull lays them out."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root, self.plc = Path(folder.name).resolve(), Plc()
        self.plc.blocks.held = {"Main": ("SCL", SCL)}
        self.own = self.root / "tia-source" / "PLC_1"
        self.own.mkdir(parents=True)
        (self.own / "Main.scl").write_text(SCL, encoding="utf-8")

    def compare(self):
        rows = project_sync.compare(self.plc, self.root, "PLC_1", lambda text: None)["rows"]
        return {r["file"].removeprefix("tia-source/PLC_1/"): r["status"] for r in rows if r["kind"] == "block"}

    def sources(self):
        return sorted(p.relative_to(self.own).as_posix() for p in self.own.rglob("*.scl"))

    def test_a_block_that_was_the_same_stays_in_its_file(self):
        self.assertEqual({"Main.scl": "same"}, self.compare())
        self.assertEqual({"Main.scl": "same"}, self.compare())
        project_sync.pull(self.plc, self.root, "PLC_1", lambda text: None)
        self.assertEqual(["Main.scl"], self.sources())

    def test_a_record_of_a_copy_that_is_gone_is_dropped(self):
        folder, copy = project_sync.Folder(self.root), "tia-source/PLC_1/blocks/Main.scl"
        project_sync.write(folder.base(copy), SCL)
        folder.manifest = {"device": "PLC_1", "objects": {copy: {"name": "Main", "kind": "block"}}}
        folder.save()
        self.assertEqual([], project_sync.Folder(self.root).deleted())  # not a block to delete in TIA
        self.assertEqual({"Main.scl": "same"}, self.compare())
        self.assertEqual(["tia-source/PLC_1/Main.scl"],
                         [r for r in project_sync.Folder(self.root).manifest["objects"] if r.endswith(".scl")])


class Station(unittest.TestCase):
    def test_the_only_plc_is_not_taken_when_the_address_says_another(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root, tia = Path(folder.name), Plc()
        tia.devices = lambda: [{"items": [{"name": "PLC_1", "addresses": ["192.168.0.1"]}]}]
        def station(address):
            (root / "plc-project.json").write_text(json.dumps({"version": 1, "sourceFolder": ".", "plcs": [
                {"name": "spare", "folder": "src", "bridge": {"address": address}}]}), encoding="utf-8")
            with mock.patch.object(project_sync, "addresses", lambda _: {"PLC_1": ["192.168.0.1"]}):
                return project_sync.station(tia, root, "spare")
        self.assertEqual("PLC_1", station("192.168.0.1"))
        with self.assertRaisesRegex(ValueError, "no PLC spare in the project"):
            station("192.168.0.9")


class NewProjectOnly(unittest.TestCase):
    def test_a_probe_is_never_taken_for_a_plc_of_another_project(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root, tia = Path(folder.name), Plc()
        (root / "src").mkdir()
        (root / "src" / "Main.scl").write_text(SCL, encoding="utf-8")
        (root / "plc-project.json").write_text(json.dumps({"version": 1, "sourceFolder": ".",
            "plcs": [{"name": "probe", "folder": "src", "newProjectOnly": True}]}), encoding="utf-8")
        for device in (None, "probe", "PLC_1"):
            with self.assertRaisesRegex(ValueError, "only for a TIA project of its own"):
                project_sync.compare(tia, root, device, lambda text: None)
        self.assertEqual({"Main"}, set(tia.blocks.held))


class NoHardwareFile(unittest.TestCase):
    def test_a_one_plc_project_without_a_hardware_file_can_be_built(self):  # entries() says "hardware": None
        import tia_project
        config = {"project": "p", "sources": ".", "plc": {"name": "probe", "type": "t", "address": "1"}}
        entry = tia_project.entries(config)[0]
        self.assertIsNone(tia_project.hardware_of(".", entry))
        self.assertEqual({}, tia_project.commissioning_of(".", entry))


class OnlyPlc(unittest.TestCase):
    def test_the_tia_name_given_for_the_folders_only_plc_still_finds_its_files(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root, tia = Path(folder.name), Plc()
        tia.devices = lambda: []
        tia.blocks.held = {"Main": ("SCL", SCL)}
        (root / "src").mkdir()
        (root / "src" / "Main.scl").write_text(SCL, encoding="utf-8")
        (root / "plc-project.json").write_text(json.dumps({"version": 1, "sourceFolder": ".",
                                                           "plcs": [{"name": "spare", "folder": "src"}]}), encoding="utf-8")
        rows = project_sync.compare(tia, root, "PLC_1", lambda text: None)["rows"]
        self.assertEqual("same", next(r["status"] for r in rows if r["name"] == "Main"))
        self.assertEqual(["src/Main.scl"], [r["file"] for r in rows if r["kind"] == "block"])
        self.assertEqual(["spare"], project_sync.Folder(root).devices())


class TagsTiaMakes(unittest.TestCase):
    """%MW50 in a source: TIA puts a tag "Tag__<time stamp>" into the default table for it. That is nobody's change."""

    def test_they_are_no_difference(self):
        made = {"name": "Tag__639343998384033017", "type": "Word", "address": "%MW50"}
        own = {"name": "Lamp", "type": "Bool", "address": "%Q0.0"}
        table = lambda *tags: tagtable.write("Default tag table", list(tags))  # noqa: E731
        self.assertTrue(project_sync.blank(table(made)))
        self.assertFalse(project_sync.blank(table(made, own)))
        self.assertFalse(project_sync.blank(table({**made, "name": "Tag_1"})))  # one that a person made in TIA's editor
        self.assertTrue(project_sync.alike(table(), table(made)))
        self.assertTrue(project_sync.alike(table(own), table(made, own)))
        self.assertFalse(project_sync.alike(table(), table(own)))


    def test_sources_keep_the_address(self):
        """TIA gives the source out with the tag's name: no other project, and no simulation, knows it."""
        mine = SCL.replace("   ;", "   %MW50 := 16#1; %M52.1 := %MW50 = 2;")
        names = {"%MW50": "Tag__639343998384033017", "%M52.1": "Tag__639343998384083025"}

        class Tia(Plc):
            def import_sources(self, path):  # as TIA does
                super().import_sources(path)
                kind, text = self.blocks.held["Main"]
                for address, name in names.items():
                    text = text.replace(address, f'"{name}"')
                self.blocks.held["Main"] = (kind, text)
                self.tags.held["Default tag table"] = ("", tagtable.write("Default tag table", [
                    {"name": name, "type": "Word", "address": address} for address, name in names.items()]))
        with tempfile.TemporaryDirectory() as folder:
            root, plc = Path(folder).resolve(), Tia()
            plc.blocks.held["Main"] = ("SCL", SCL)
            project_sync.pull(plc, root, None, print)
            main = root / "tia-source" / "PLC_1" / "blocks" / "Main.scl"
            status = lambda: {r["name"]: r["status"] for r in project_sync.compare(plc, root, None, print)["rows"]}["Main"]  # noqa: E731
            push = lambda: project_sync.push(plc, root, [], "p.ap21", print, lambda *_: contextlib.nullcontext(type("Guard", (), {})()))  # noqa: E731
            for text in (mine, mine.replace("= 2", "= 3")):  # and the next push finds no conflict
                main.write_text(text, encoding="utf-8")
                done = push()
                self.assertEqual(([], True), (done["conflicts"], done["saved"]))
                self.assertIn('"Tag__', plc.blocks.held["Main"][1])
                self.assertNotIn("Tag__", main.read_text(encoding="utf-8"))
                self.assertIn("%MW50 := 16#1", main.read_text(encoding="utf-8"))
                self.assertEqual("same", status())
            # a folder that an earlier version left with TIA's names: TIA's version puts the addresses back
            held = plc.blocks.held["Main"][1]
            main.write_text(held, encoding="utf-8")
            project_sync.write(project_sync.Folder(root).base("tia-source/PLC_1/blocks/Main.scl"), held)
            self.assertEqual("tia", status())
            # a name that is no tag of the project stays as it is
            self.assertEqual('"Tag__111111111111111"', project_sync.addresses_back(plc)('"Tag__111111111111111"', root))


class DefaultTable(unittest.TestCase):
    """Every PLC has its default tag table: it cannot be deleted or renamed."""
    NAME = "Default tag table.xml"

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root, self.plc = Path(folder.name).resolve(), Plc()
        plcs.create(self.root, ["PLC_1", "PLC_2"])
        self.tags = self.root / "tia-source" / "PLC_1" / "tags"

    def statuses(self):
        return {r["name"]: r["status"] for r in project_sync.compare(self.plc, self.root, "PLC_1", print)["rows"]}

    def test_each_plc_gets_one_and_tias_takes_its_place(self):
        self.assertEqual([f"tia-source/PLC_{n}/tags/{self.NAME}" for n in (1, 2)], project_sync.keep_default(self.root))
        self.assertEqual([], project_sync.keep_default(self.root))
        self.assertEqual([], project_sync.Folder(self.root).changed())  # nothing of the person's
        self.assertEqual("only-tia", self.statuses()["Default tag table"])
        project_sync.pull(self.plc, self.root, "PLC_1", print)
        self.assertEqual("a", tagtable.read(self.tags / self.NAME)[1][0]["name"])

    def test_deleted_or_renamed_it_comes_back(self):
        project_sync.pull(self.plc, self.root, "PLC_1", print)
        text = (self.tags / self.NAME).read_text(encoding="utf-8")
        (self.tags / self.NAME).unlink()
        project_sync.keep_default(self.root)
        self.assertEqual(text, (self.tags / self.NAME).read_text(encoding="utf-8"))
        (self.tags / self.NAME).rename(self.tags / "Mine.xml")
        project_sync.keep_default(self.root)
        self.assertEqual([self.NAME], [f.name for f in self.tags.iterdir()])
        (self.tags / self.NAME).write_text(text.replace("<Name>Default tag table<", "<Name>Other<"), encoding="utf-8")
        project_sync.keep_default(self.root)
        self.assertEqual("Default tag table", tagtable.read(self.tags / self.NAME)[0])

    def test_tags_added_before_the_first_sync_are_ours_alone(self):
        self.plc.tags.held["Default tag table"] = ("", tagtable.write("Default tag table", []))
        project_sync.keep_default(self.root)
        (self.tags / self.NAME).write_text(tagtable.write("Default tag table", [{"name": "b", "type": "Bool", "address": "%M1.0"}]), encoding="utf-8")
        self.assertEqual("here", self.statuses()["Default tag table"])

    def test_a_tia_in_another_language(self):
        self.plc.tags.held = {"Standard-Variablentabelle": ("", tagtable.write("Standard-Variablentabelle", []))}
        project_sync.keep_default(self.root)
        project_sync.pull(self.plc, self.root, "PLC_1", print)
        self.assertEqual(["Standard-Variablentabelle.xml"], [f.name for f in self.tags.iterdir()])


class Order(unittest.TestCase):
    def sorted(self, **texts):
        texts = {name.replace("__", "/").replace("_x", ".xml").replace("_s", ".scl").replace("_d", ".db").replace("_u", ".udt"): t for name, t in texts.items()}
        return order.order({name: order.read(name, text) for name, text in texts.items()})

    def test_what_is_used_comes_first(self):
        fb = 'FUNCTION_BLOCK "{}"\nVAR\n   x : {};\nEND_VAR\nBEGIN\n   {}\nEND_FUNCTION_BLOCK\n'
        listed, circles = self.sorted(
            a_s=fb.format("A", '"B"', '"Data".x := 1;  // not "Z"'), b_s=fb.format("B", '"T2"', ";"), z_s=fb.format("Z", "Int", '"A_DB"();'),
            data_d='DATA_BLOCK "Data"\nSTRUCT\n x : "T1";\nEND_STRUCT;\nBEGIN\nEND_DATA_BLOCK\n', adb_d='DATA_BLOCK "A_DB"\n"A"\nBEGIN\nEND_DATA_BLOCK\n',
            t1_u='TYPE "T1"\nSTRUCT\n a : "T2";\nEND_STRUCT;\nEND_TYPE\n', t2_u='TYPE "T2"\nSTRUCT\n a : Int;\nEND_STRUCT;\nEND_TYPE\n')
        self.assertEqual(["t2.udt", "t1.udt", "b.scl", "data.db", "a.scl", "adb.db", "z.scl"], listed)
        self.assertEqual([], circles)

    def test_a_circle_gives_way_where_it_is_loose(self):
        listed, circles = self.sorted(a_s='FUNCTION_BLOCK "A"\nBEGIN\n   "A_DB".x := 1;\nEND_FUNCTION_BLOCK\n', a_d='DATA_BLOCK "A_DB"\n"A"\nBEGIN\nEND_DATA_BLOCK\n')
        self.assertEqual((["a.scl", "a.db"], ["a.scl"]), (listed, circles))

    def test_the_ladder_calls(self):
        call = '<Document><SW.Blocks.OB><AttributeList><Name>Main</Name></AttributeList><x><CallInfo Name="Pump" BlockType="FB"><Instance Scope="GlobalVariable"><Component Name="Pump_DB"/></Instance></CallInfo></x></SW.Blocks.OB></Document>'
        listed, _ = self.sorted(blocks__Main_x=call, blocks__Pump_x=LAD.format(kind="FB", name="Pump"), z_d=INSTANCE)
        self.assertEqual(["blocks/Pump.xml", "z.db", "blocks/Main.xml"], listed)


class Preflight(unittest.TestCase):
    """The same workflow, refused offline: TIA is not opened for what it would refuse."""
    setUp = Push.setUp

    def found(self, *files):
        return [f["message"] for f in project_sync.preflight(self.root, files)]

    def test_an_error_in_what_is_sent_or_used(self):
        (self.own / "types").mkdir(exist_ok=True)
        (self.own / "types" / "T.udt").write_text('TYPE "T"\nVERSION : 0.1\n   STRUCT\n      on : Bool;\n   END_STRUCT;\n\nEND_TYPE\n', encoding="utf-8")
        (self.own / "tags" / "IO.xml").write_text(tagtable.write("IO", [{"name": "m", "type": '"T"', "address": "%M10.0"}]), encoding="utf-8")
        self.assertIn("only in %I or %Q", self.found()[0])
        (self.own / "tags" / "IO.xml").write_text(tagtable.write("IO", [{"name": "m", "type": '"T"', "address": "%I10.0"}]), encoding="utf-8")
        self.assertEqual([], self.found())
        (self.own / "blocks" / "Use.scl").write_text('FUNCTION "Use" : Void\nVERSION : 0.1\nBEGIN\n   "Graph"();\nEND_FUNCTION\n', encoding="utf-8")
        doubts = project_sync.preflight(self.root, [])
        self.assertEqual(["Graph"], [f["unknown"] for f in doubts])  # no file has it: only TIA can say
        go = lambda: project_sync.push(self.plc, self.root, [], "p.ap21", self.said.append,  # noqa: E731
                                       lambda *_: contextlib.nullcontext(type("Guard", (), {})()), doubts=doubts)
        self.assertEqual((True, False), (go()["refused"], self.plc.saved))
        self.plc.blocks.held["Graph"] = ("GRAPH", "")
        self.assertTrue(go()["saved"])
        (self.own / "types" / "T.udt").write_text((self.own / "types" / "T.udt").read_text().replace('"T"', '"T3"'), encoding="utf-8")
        (self.own / "tags" / "IO.xml").write_text(tagtable.write("IO", [{"name": "m", "type": '"T3"', "address": "%I10.0"}]), encoding="utf-8")
        self.assertIn('needs "t3", which TIA does not have yet', self.found(self.own / "tags" / "IO.xml")[0])


if __name__ == "__main__":
    unittest.main()
