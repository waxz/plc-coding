"""A push against a stand-in that refuses what TIA V21 refused (seen on a real project): the source of a LAD block, the
instance data block of an FB that is not there yet, and deleting the default tag table.

    python -m unittest test_push
"""
import contextlib
import re
import tempfile
import unittest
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

    def test_the_default_tag_table_is_emptied(self):  # where its deletion was asked for otherwise, as by an upload
        (self.own / "tags" / "Default tag table.xml").unlink()
        self.assertTrue(self.push()["saved"])
        self.assertNotIn("SW.Tags.PlcTag ", self.plc.tags.held["Default tag table"][1])
        self.assertNotIn("Default tag table", self.compare())
        self.assertEqual([], project_sync.Folder(self.root).deleted())

    def test_the_order_is_known_before_tia_is_asked(self):
        (self.own / "blocks" / "Pump_DB.db").write_text(INSTANCE, encoding="utf-8")
        (self.own / "blocks" / "Pump.xml").write_text(LAD.format(kind="FB", name="Pump"), encoding="utf-8")
        self.assertTrue(self.push()["saved"])
        self.assertIn("Upload order: Pump.xml, Pump_DB.db", self.said)
        self.assertFalse([s for s in self.said if "once more" in s])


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
