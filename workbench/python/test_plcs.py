"""One project, several PLCs: the project file, what each PLC's files see, and one sync record for all."""
import json
import sys
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest import mock

import project_sync
from sclang import completion, navigate, plcs, references
from sclang.audit import audit
from sclang.lsp import diagnostics
from sclang.project import Workspace


def block(extra, body):
    return (f'DATA_BLOCK "Data"\nVAR\n  {extra} : Int;\nEND_VAR\nBEGIN\nEND_DATA_BLOCK\n',
            f'ORGANIZATION_BLOCK "Main" {{ S7_Optimized_Access := \'TRUE\' }}\nBEGIN\n  "Data".{body} := 1;\nEND_ORGANIZATION_BLOCK\n')


class TwoPlcs(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        for plc, member in (("PLC_1", "speed"), ("PLC_2", "level")):
            folder = self.root / "tia-source" / plc / "blocks"
            folder.mkdir(parents=True)
            db, main = block(member, member)
            (folder / "Data.db").write_text(db, encoding="utf-8")
            (folder / "Main.scl").write_text(main, encoding="utf-8")
        self.first, self.second = (self.root / "tia-source" / p / "blocks" / "Main.scl" for p in ("PLC_1", "PLC_2"))
        self.workspace = Workspace([self.root])

    def test_the_same_names_in_two_plcs_are_no_clash(self):
        self.assertEqual([], audit([self.root])["findings"])
        for path in (self.first, self.second):
            self.assertEqual([], diagnostics(path.read_text(), self.workspace.symbols(path), path))

    def test_a_plc_does_not_see_the_other_ones_members(self):
        wrong = self.first.read_text().replace('"Data".speed', '"Data".level')
        self.assertTrue(diagnostics(wrong, self.workspace.symbols(self.first), self.first))
        offered = completion.complete(self.workspace, self.first, wrong.replace('"Data".level := 1;', '"Data".'), 3, 10)
        self.assertEqual(["speed"], [i["label"] for i in (offered["items"] if isinstance(offered, dict) else offered)])

    def test_references_and_the_outline(self):
        found = references.references(self.workspace, self.first, self.first.read_text(), 3, 11)
        self.assertEqual({"PLC_1"}, {p.path.parts[-3] for p in found})
        self.assertEqual(2, sum(b["name"] == "Main" for b in navigate.project(self.workspace)["blocks"]))

    def test_shared_files_are_seen_by_both(self):
        (self.root / "library").mkdir()
        shared = self.root / "library" / "Common.udt"
        shared.write_text('TYPE "Common"\nSTRUCT\n  a : Int;\nEND_STRUCT;\nEND_TYPE\n', encoding="utf-8")
        for path in (self.first, self.second):
            self.assertIn("COMMON", self.workspace.symbols(path).types)
        self.assertNotIn("DATA", self.workspace.symbols(shared).blocks)

    def test_the_project_file(self):
        found, written = plcs.write(self.root)
        self.assertTrue(written)
        self.assertEqual(["PLC_1", "PLC_2"], [p["name"] for p in found["plcs"]])
        self.assertFalse(plcs.write(self.root)[1])
        # other folder names, as the file says them
        (self.root / "tia-source").rename(self.root / "plant")
        (self.root / plcs.PROJECT).write_text(json.dumps({"sourceFolder": "plant", "plcs": [
            {"name": "A", "folder": "PLC_1"}, {"name": "B", "folder": "PLC_2"}]}), encoding="utf-8")
        self.assertEqual([], audit([self.root])["findings"])
        for bad in ([{"name": "A"}, {"name": "a"}], [{"name": "A", "folder": "../x"}], [{}]):
            (self.root / plcs.PROJECT).write_text(json.dumps({"plcs": bad}), encoding="utf-8")
            with self.assertRaises(ValueError):
                plcs.read(self.root)

    def test_softplc_asks_for_one_plc(self):
        sys.path.append(str(Path(__file__).resolve().parents[2] / "softplc"))
        from softplc import program
        from softplc.values import Unsupported
        plcs.write(self.root)
        with self.assertRaisesRegex(Unsupported, "choose one of tia-source/PLC_1, tia-source/PLC_2"):
            program.load(self.root)
        self.assertEqual([], program.load(self.root / "tia-source" / "PLC_2").problems)


class Tia:
    """Two PLCs that each have a block "Motor"."""
    def project_info(self):
        return {"plcs": [{"name": "PLC_1"}, {"name": "PLC_2"}]}

    def plc(self, name):
        tables = mock.Mock(export=lambda *a, **k: [])
        return mock.Mock(blocks=mock.Mock(list=lambda: [{"name": "Motor", "language": "SCL"}]),
                         types=mock.Mock(list=lambda: []), tags=tables, watch=tables, name_=name)


def text_of(plc, name, suffix, work):
    return f'FUNCTION "{name}" : Void\nBEGIN\n  // {plc.name_}\nEND_FUNCTION\n'


class SyncRecord(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        patch = mock.patch.object(project_sync, "export_text", text_of)
        patch.start()
        self.addCleanup(patch.stop)
        for plc in ("PLC_1", "PLC_2"):
            project_sync.pull(Tia(), self.root, plc, lambda text: None)
        self.files = [f"tia-source/{p}/blocks/Motor.scl" for p in ("PLC_1", "PLC_2")]

    def test_the_second_pull_keeps_the_first_one(self):
        folder = project_sync.Folder(self.root)
        self.assertEqual(self.files, sorted(folder.manifest["objects"]))
        self.assertEqual(["PLC_1", "PLC_2"], folder.devices())
        for relative in self.files:
            self.assertIn(folder.plc_of(relative), (self.root / relative).read_text())
        again = project_sync.pull(Tia(), self.root, "PLC_1", lambda text: None)
        self.assertEqual(([], []), (again["gone"], again["added"]))

    def test_compare_looks_at_one_plc(self):
        (self.root / self.files[1]).write_text("changed\n", encoding="utf-8")
        rows = project_sync.compare(Tia(), self.root, "PLC_1", lambda text: None)["rows"]
        self.assertEqual([(self.files[0], "same")], [(r["file"], r["status"]) for r in rows])

    def test_push_takes_one_plc_at_a_time(self):
        for relative in self.files:
            (self.root / relative).write_text((self.root / relative).read_text() + "// x\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "one PLC at a time"):
            project_sync.push(Tia(), self.root, [], "p", lambda text: None, lambda *a: nullcontext())
        with self.assertRaisesRegex(ValueError, "belong to PLC_1, not to PLC_2"):
            project_sync.push(Tia(), self.root, [self.root / self.files[0]], "p", lambda text: None, lambda *a: nullcontext(), device="PLC_2")
        sent = []
        with mock.patch.object(project_sync, "_send", lambda tia, plc, folder, wanted, *rest: sent.extend(wanted)), \
                mock.patch.object(project_sync, "present", lambda plc: {("block", "motor"): ".scl"}):
            project_sync.push(Tia(), self.root, [], "p", lambda text: None, lambda *a: nullcontext(), device="PLC_2")
        self.assertEqual([self.files[1]], sent)

    def test_staging_says_which_plc(self):
        source = self.root / "new.scl"
        source.write_text('FUNCTION "Pump" : Void\nBEGIN\nEND_FUNCTION\n', encoding="utf-8")
        folder = project_sync.Folder(self.root)
        with self.assertRaisesRegex(ValueError, "several PLCs"):
            folder.stage(source)
        self.assertEqual(["tia-source/PLC_1/blocks/Pump.scl"], folder.stage(source, device="PLC_1")["staged"])


if __name__ == "__main__":
    unittest.main()
