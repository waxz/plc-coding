"""Compare and merge of the software, object by object: against the project of the folder, and against another one
(an upload from the PLC). With the stand-in for tia.exe; no TIA, no PLC."""
import json
import os
import shutil
import unittest
from pathlib import Path
from unittest import mock

import project_sync
import tia
import vscode_bridge
import test_editor_bridge as editor

PROJECT = r"C:\Projects\Line1\Line1.ap21"
MOTOR = "tia-source/PLC_1/blocks/Motor.scl"
quiet = lambda text: None


class Merge(unittest.TestCase):
    def setUp(self):
        editor.EditorBridgeTests.setUp(self)
        self.addCleanup(editor.EditorBridgeTests.tearDown, self)
        self.root = self.here / "folder"
        self.root.mkdir()
        with tia.session(PROJECT) as session:
            project_sync.pull(session, self.root, None, quiet)
        self.tia = self.text()

    def text(self, name=MOTOR):
        return (self.root / name).read_text(encoding="utf-8")

    def write(self, text, base=None):
        (self.root / MOTOR).write_text(text, encoding="utf-8")
        if base:  # as if TIA had this at the last sync, and was changed since
            (self.root / ".tia-sync/base" / MOTOR).write_text(base, encoding="utf-8")

    def compare(self, other=False, device=None):
        with tia.session(PROJECT) as session:
            rows = project_sync.compare(session, self.root, device, quiet, other=other)["rows"]
        return {r["file"]: r["status"] for r in rows}

    def settle(self, take, **more):
        return project_sync.settle(self.root, MOTOR, take, **more)["status"]

    def changed(self):
        return project_sync.Folder(self.root).changed()

    def conflict(self):
        old = self.tia.replace("start : Bool", "go : Bool")
        self.write(old + "// mine\n", base=old)
        self.assertEqual("both", self.compare()[MOTOR])

    def test_a_compare_keeps_the_block_numbers_for_s7(self):
        """Not those of another project: they need not be this PLC's."""
        import json
        kept = self.root / ".tia-sync" / "numbers.json"
        kept.unlink(missing_ok=True)
        self.compare(other=True)
        self.assertFalse(kept.exists())
        self.compare()
        (found,) = json.loads(kept.read_text(encoding="utf-8")).values()
        self.assertEqual((1, 1), (found["Motor"], found["Motor_DB"]))

    def test_take_what_tia_has(self):
        old = self.tia.replace("start : Bool", "go : Bool")
        self.write(old, base=old)
        self.assertEqual("tia", self.compare()[MOTOR])
        self.assertEqual("same", self.settle("tia"))
        self.assertEqual((self.tia, []), (self.text(), self.changed()))

    def test_a_conflict_keep_mine_and_push_it(self):
        self.conflict()
        self.assertEqual("here", self.settle("mine"))
        self.assertTrue(self.text().endswith("// mine\n"))
        self.assertEqual([MOTOR], self.changed())
        self.assertEqual([], project_sync.Folder(self.root).conflicts())
        self.assertEqual("here", self.compare()[MOTOR])

    def test_a_replaced_file_is_kept(self):
        self.conflict()
        mine = self.text()
        self.assertEqual("same", self.settle("tia"))
        self.assertEqual(mine, self.text(".tia-sync/replaced/" + MOTOR))

    def test_merge_works_on_a_copy(self):
        self.conflict()
        mine = self.text()
        files = project_sync.merge_files(self.root, MOTOR)
        result = self.root / ".tia-sync/merge/result" / MOTOR
        self.assertEqual(result.resolve(), Path(files["result"]).resolve())  # Windows has short names of folders
        self.assertIn("<<<<<<< yours", result.read_text())
        self.assertEqual(mine, self.text())
        with self.assertRaisesRegex(ValueError, "conflict that is not merged"):
            self.settle("merged", merged=result)
        self.assertEqual(mine, self.text())
        result.write_text(self.tia + "// mine\n")
        self.assertEqual("here", self.settle("merged", merged=result))
        self.assertEqual((self.tia + "// mine\n", [MOTOR]), (self.text(), self.changed()))

    def test_a_deleted_file_comes_back(self):
        (self.root / MOTOR).unlink()
        self.assertEqual("deleted", self.compare()[MOTOR])
        self.assertEqual("same", self.settle("tia"))
        self.assertEqual(self.tia, self.text())

    def test_a_new_block_of_tia_is_known_afterwards(self):
        (self.root / MOTOR).unlink()
        (self.root / ".tia-sync/base" / MOTOR).unlink()
        manifest = self.root / ".tia-sync/manifest.json"
        data = json.loads(manifest.read_text())
        del data["objects"][MOTOR]
        manifest.write_text(json.dumps(data))
        self.assertEqual("only-tia", self.compare()[MOTOR])
        self.assertEqual("same", self.settle("tia"))
        self.assertEqual({"name": "Motor", "kind": "block"}, project_sync.Folder(self.root).manifest["objects"][MOTOR])

    def test_another_project_changes_nothing_a_push_relies_on(self):
        old = self.tia.replace("start : Bool", "go : Bool")
        self.write(old, base=old)
        state = lambda: {p: p.read_bytes() for d in ("base", "theirs") for p in (self.root / ".tia-sync" / d).rglob("*") if p.is_file()}
        before = state()
        self.assertEqual("tia", self.compare(other=True)[MOTOR])
        self.assertEqual((old, before), (self.text(), state()))
        self.assertEqual("same", self.settle("tia", other=True))
        self.assertEqual((self.tia, before), (self.text(), state()))
        self.assertEqual([MOTOR], self.changed())  # so a push sends it to the project of the folder

    def test_the_station_of_an_upload_may_have_another_name(self):
        manifest = self.root / ".tia-sync/manifest.json"
        (self.root / "tia-source/PLC_1").rename(self.root / "tia-source/north")
        manifest.write_text(manifest.read_text().replace("PLC_1", "north"))
        found = self.compare(other=True, device="north")
        self.assertEqual("tia-source/north/blocks/Motor.scl", next(f for f in found if f.endswith("Motor.scl")))

    def test_files_that_were_never_synced_are_matched_by_their_block(self):
        import shutil
        shutil.rmtree(self.root / ".tia-sync")
        shutil.rmtree(self.root / "tia-source")
        own = self.root / "tia-source/PLC_1/Machine.scl"  # another name, and not in blocks/
        own.parent.mkdir(parents=True)
        own.write_text(self.tia.replace("start", "go"), encoding="utf-8")
        ladder = own.parent / "blocks/Conveyor.xml"  # TIA has it in a group: blocks/Lines
        ladder.parent.mkdir()
        ladder.write_text('<?xml version="1.0"?><Document><SW.Blocks.FB ID="0"><AttributeList><Name>Conveyor</Name></AttributeList></SW.Blocks.FB></Document>', encoding="utf-8")
        for other in (True, False):
            found = self.compare(other=other, device="PLC_1")
            self.assertEqual("both", found.get("tia-source/PLC_1/Machine.scl"), found)
            self.assertEqual("both", found.get("tia-source/PLC_1/blocks/Conveyor.xml"), found)
            self.assertNotIn(MOTOR, found)
        with tia.session(PROJECT) as session:
            self.assertIn("tia-source/PLC_1/Machine.scl", project_sync.pull(session, self.root, "PLC_1", quiet)["conflicts"])

    def test_ladder_never_goes_into_an_scl_file(self):
        block = next(b for b in self.sources() if b == "tia-source/PLC_1/blocks/Lines/Conveyor.xml")
        manifest = self.root / ".tia-sync/manifest.json"
        scl = "tia-source/PLC_1/blocks/Conveyor.scl"  # it was SCL at the last sync, and is LAD in TIA now
        manifest.write_text(manifest.read_text().replace(block, scl))
        (self.root / block).unlink()
        mine = 'FUNCTION_BLOCK "Conveyor"\nBEGIN\nEND_FUNCTION_BLOCK\n'
        for name in (scl, ".tia-sync/base/" + scl):
            (self.root / name).write_text(mine)
        for other in (True, False):
            with tia.session(PROJECT) as session:
                row = next(r for r in project_sync.compare(session, self.root, None, quiet, other=other)["rows"] if r["file"] == scl)
            self.assertTrue(row["mixed"] and "another language" in row["why"], row)
            with self.assertRaisesRegex(ValueError, "another language"):
                project_sync.merge_files(self.root, scl, other)
        with tia.session(PROJECT) as session:
            self.assertEqual([scl], project_sync.pull(session, self.root, None, quiet)["conflicts"])
        self.assertEqual(mine, self.text(scl))
        ladder = "tia-source/PLC_1/blocks/Conveyor.xml"  # taken: a file of its own, instead of the SCL one
        self.assertEqual({"file": scl, "status": "same", "now": ladder}, project_sync.settle(self.root, scl, "tia"))
        self.assertEqual((False, mine), ((self.root / scl).exists(), self.text(".tia-sync/replaced/" + scl)))
        self.assertIn("Conveyor", self.text(ladder))
        self.assertEqual("same", self.compare()[ladder])
        self.assertEqual([], self.changed())

    def test_an_upload_goes_into_an_existing_project(self):
        into = self.root / ".tia-sync" / project_sync.TRANSFER
        look = lambda **m: vscode_bridge.run(vscode_bridge.parser().parse_args(["upload-into", "--root", str(self.root), "--project", PROJECT,
                                                                          "--address", m.get("address", "192.168.0.1"), *m.get("more", [])]), quiet)
        same = look(more=["--look", "--uploaded", PROJECT])
        self.assertEqual({"same"}, {r["status"] for r in same["plan"].pop("rows")})
        self.assertEqual({"device": "PLC_1", "plan": {"replace": [], "add": [], "delete": [], "left": []}}, same)
        with self.assertRaisesRegex(ValueError, "nothing was chosen"):
            look(more=["--device", "PLC_1"])
        with self.assertRaisesRegex(ValueError, "no PLC has the address 10.0.0.9 in the project; it has: PLC_1"):
            look(address="10.0.0.9", more=["--look", "--uploaded", PROJECT])
        real, calls = project_sync.exported, []

        def other(*given, **named):  # the upload: another Motor, one block more, no Conveyor and no watch table
            name, rows = real(*given, **named)
            calls.append(name)
            if len(calls) == 1:
                return name, rows
            changed = [{**r, "text": r["text"].replace("start : Bool", "go : Bool")} for r in rows if r["name"] not in ("Conveyor", "Motor watch")]
            return name, iter([*changed, {"file": "PLC_1/blocks/New.scl", "name": "New", "kind": "block", "suffix": ".scl",
                                          "text": 'FUNCTION "New" : Void\nBEGIN\nEND_FUNCTION\n'}, {"name": "Secret", "skipped": "protected"}])
        mine = self.text()
        with mock.patch("project_sync.exported", other):
            plan = look(more=["--look", "--uploaded", PROJECT])["plan"]
        self.assertNotIn("Motor watch", [r["name"] for r in plan["rows"]])  # a PLC holds none, so it is not missing there
        self.assertEqual({"PLC_1/blocks/Motor.scl": "tia", "PLC_1/blocks/New.scl": "only-tia", "PLC_1/blocks/Lines/Conveyor.xml": "gone"},
                         {r["file"]: r["status"] for r in plan.pop("rows") if r["status"] not in ("same", "skipped")})
        self.assertEqual({"replace": ["Motor"], "add": ["New"], "delete": ["Conveyor"], "left": ["Secret: protected"]}, plan)
        stands = lambda: (sorted(project_sync.Folder(into).changed()), project_sync.Folder(into).deleted())
        self.assertEqual(([], []), stands())  # a look takes nothing
        with self.assertRaisesRegex(ValueError, "not in the last comparison with the upload: PLC_1/blocks/Other.scl"):
            look(more=["--device", "PLC_1", "--only", "PLC_1/blocks/Other.scl"])
        project_sync.transfer_take(into)
        self.assertEqual((["PLC_1/blocks/Motor.scl", "PLC_1/blocks/New.scl"], ["PLC_1/blocks/Lines/Conveyor.xml"]), stands())
        project_sync.transfer_take(into, ["PLC_1/blocks/New.scl"])  # another choice: the first one is taken back
        self.assertEqual((["PLC_1/blocks/New.scl"], []), stands())
        one = look(more=["--device", "PLC_1", "--only", "PLC_1/blocks/New.scl"])
        self.assertEqual((True, ["PLC_1/blocks/New.scl"]), (one["saved"], one["written"]))
        result = look(more=["--device", "PLC_1"])  # the rest
        self.assertEqual({"PLC_1/blocks/Motor.scl", "PLC_1/blocks/Lines/Conveyor.xml"}, set(result["written"]))
        self.assertEqual((True, []), (result["saved"], result["conflicts"]))
        asked = [r[:2] for r in editor.EditorBridgeTests.requests(self)]
        self.assertLess(asked.index(["source", "import"]), len(asked) - 1 - asked[::-1].index(["project", "save"]))
        self.assertIn(["blocks", "delete"], asked)
        self.assertEqual((mine, []), (self.text(), self.changed()))  # the person's files play no part

    def test_an_upload_as_a_new_station(self):
        result = vscode_bridge.run(vscode_bridge.parser().parse_args(["upload-into", "--root", str(self.root), "--project", PROJECT, "--station",
                                                                     "--address", "192.168.0.5", "--interface", "PLCSIM"]), quiet)
        self.assertEqual((True, "Success", []), (result["saved"], result["state"], result["added"]))

    def sources(self):
        return [p.relative_to(self.root).as_posix() for p in (self.root / "tia-source").rglob("*") if p.is_file()]

    def test_what_the_other_side_lacks_can_go(self):
        mine = "tia-source/PLC_1/blocks/Mine.scl"
        (self.root / mine).write_text('FUNCTION "Mine" : Void\nBEGIN\nEND_FUNCTION\n', encoding="utf-8")
        for other in (True, False):
            self.assertEqual("only-here", self.compare(other)[mine])
        done = project_sync.settle_all(self.root, [mine, MOTOR], "delete")
        self.assertEqual("removed", done[0]["status"])
        self.assertIn("on the other side too", done[1]["error"])  # and it is still there
        self.assertTrue((self.root / MOTOR).is_file())
        self.assertFalse((self.root / mine).exists())
        self.assertIn("Mine", self.text(".tia-sync/replaced/" + mine))

    def test_a_plc_with_another_name_in_tia(self):
        """A folder with "north" against a project with PLC_1 and PLC_2: found by its address, and never a new folder."""
        root = self.here / "named"
        (root / "north").mkdir(parents=True)
        (root / "south").mkdir()
        project = root / "plc-project.json"
        project.write_text(json.dumps({"version": 1, "sourceFolder": ".", "plcs": [
            {"name": "north", "bridge": {"address": "192.168.0.1"}}, {"name": "south", "bridge": {"address": "10.0.0.9"}}]}))
        with mock.patch.dict(os.environ, {"FAKE_PLCS": "2"}):
            with tia.session(PROJECT) as session:
                self.assertIn("north/blocks/Motor.scl", project_sync.pull(session, root, "north", quiet)["added"])
                with self.assertRaisesRegex(ValueError, "no PLC south in the project; it has: PLC_1"):
                    project_sync.pull(session, root, "south", quiet)
        said = json.loads(project.read_text())["plcs"]
        self.assertEqual(["PLC_1", None], [p.get("tia") for p in said])
        self.assertEqual(["north", "south"], sorted(p.name for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")))
        (root / "PLC_9/blocks").mkdir(parents=True)  # a folder that an earlier pull left
        (root / "PLC_9/blocks/X.scl").write_text('FUNCTION "X" : Void\nBEGIN\nEND_FUNCTION\n')
        held = json.loads((root / ".tia-sync/manifest.json").read_text())
        held["objects"]["PLC_9/blocks/X.scl"] = {"kind": "block", "name": "X"}
        (root / ".tia-sync/manifest.json").write_text(json.dumps(held))
        self.assertEqual({"forgotten": 1}, project_sync.forget(root, "PLC_9"))
        shutil.rmtree(root / "PLC_9")
        self.assertEqual(([], "north"), (project_sync.Folder(root).deleted(), project_sync.Folder(root).manifest["device"]))
        with self.assertRaisesRegex(ValueError, "is a PLC"):
            project_sync.forget(root, "north")
        (root / "south" / "New.scl").write_text('FUNCTION "New" : Void\nBEGIN\nEND_FUNCTION\n')
        folder = project_sync.Folder(root)
        self.assertEqual((["south/New.scl"], ["south/New.scl"]), (folder.changed(), folder.fresh()))

    def test_two_plcs_of_the_folder_never_share_one_of_tia(self):
        """The folder's "PLC_1" is not TIA's when "north" is that one: its address decides."""
        root = self.here / "shared"
        root.mkdir()
        write = lambda address: (root / "plc-project.json").write_text(json.dumps({"version": 1, "sourceFolder": ".", "plcs": [
            {"name": "north", "tia": "PLC_1", "bridge": {"address": "192.168.0.1"}}, {"name": "PLC_1", "bridge": {"address": address}}]}))
        session = mock.Mock()
        session.project_info.return_value = {"plcs": [{"name": "PLC_1"}, {"name": "PLC_2"}]}
        session.devices.return_value = [{"items": [{"name": n, "addresses": [{"address": a}]}]} for n, a in (("PLC_1", "192.168.0.1"), ("PLC_2", "192.168.0.2"))]
        write("10.0.0.9")
        with self.assertRaisesRegex(ValueError, "no PLC PLC_1 in the project; it has: PLC_1, PLC_2"):
            project_sync.station(session, root, "PLC_1")
        write("192.168.0.2")
        self.assertEqual(("PLC_2", "PLC_1"), tuple(project_sync.station(session, root, name) for name in ("PLC_1", "north")))

    def test_a_block_that_is_not_compiled_is_compiled_first(self):
        with tia.session(PROJECT) as session:
            real, asked = project_sync.export_text, []

            def refuses(plc, name, suffix, work):
                if name == "Conveyor" and "compiled" not in asked:
                    raise tia.TiaError("The block is inconsistent")
                return real(plc, name, suffix, work)
            kind = type(session.plc("PLC_1"))
            with mock.patch.object(project_sync, "export_text", refuses), \
                    mock.patch.object(kind, "compile", lambda plc, **_: asked.append("compiled")):
                report = project_sync.pull(session, self.root, None, quiet)
        self.assertEqual((["compiled"], []), (asked, report["skipped"]))

    def test_a_push_over_a_block_that_is_not_compiled(self):
        self.write(self.tia + "// mine\n")
        real, asked = project_sync.export_text, []

        def refuses(plc, name, suffix, work):
            if not asked:
                raise tia.TiaError("Inconsistent blocks cannot be exported")
            return real(plc, name, suffix, work)
        with tia.session(PROJECT) as session:
            compile_ = type(session.plc("PLC_1")).compile
            with mock.patch.object(project_sync, "export_text", refuses), \
                    mock.patch.object(type(session.plc("PLC_1")), "compile", lambda plc, **m: (asked.append("compiled"), compile_(plc, **m))[1]):
                import backups
                report = project_sync.push(session, self.root, [], PROJECT, quiet, lambda p, say: (asked.append("backup"), backups.on_the_pc(session, p, say))[1])
        self.assertEqual((True, ["backup", "compiled", "compiled"], []), (report["saved"], asked, report["conflicts"]))

    def test_what_is_not_in_the_comparison_is_refused(self):
        with self.assertRaisesRegex(ValueError, "compare again"):
            self.settle("tia")
        self.compare()
        with self.assertRaisesRegex(ValueError, "outside the folder"):
            project_sync.settle(self.root, "../x.scl", "tia")


if __name__ == "__main__":
    unittest.main()
