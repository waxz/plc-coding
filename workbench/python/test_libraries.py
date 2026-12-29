"""Shared library folders and one folder per PLC (sclang/plcs.py): looked up, run, pushed, and never written."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import project_sync
import tia
import tia_project
import test_editor_bridge as editor
from sclang import plcs
from sclang.audit import audit
from sclang.project import Workspace

sys.path.append(str(Path(__file__).resolve().parents[2] / "softplc"))
QUIET = lambda text: None  # noqa: E731


def fc(name, line=""):
    return f'FUNCTION "{name}" : Int\nVAR_INPUT\n    x : Int;\nEND_VAR\nBEGIN\n    #{name} := #x + 1;{line}\nEND_FUNCTION\n'


def main(calls):
    return f'ORGANIZATION_BLOCK "Main" {{ S7_Optimized_Access := \'TRUE\' }}\nVAR_TEMP\n    n : Int;\nEND_VAR\nBEGIN\n    #n := "{calls}"(x := 1);\nEND_ORGANIZATION_BLOCK\n'


class Libraries(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.top = Path(held.name).resolve()
        self.root = self.top / "line"
        self.write("shared/pumps/AddOne.scl", fc("AddOne"))
        self.write("shared/mixer/Stir.scl", fc("Stir"))
        self.write("line/PLC_1/Main.scl", main("AddOne"))
        self.write("line/PLC_2/Main.scl", main("AddOne"))

    def write(self, name, text):
        path = self.top / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def errors(self, *roots):
        return [f["message"] for f in audit(roots or [self.root])["findings"] if f["severity"] == "error"]

    def test_the_file_is_made_from_the_folders(self):
        made = plcs.create(self.root)
        self.assertEqual((".", ["PLC_1", "PLC_2"]), (made["sourceFolder"], [p["name"] for p in made["plcs"]]))
        with self.assertRaisesRegex(ValueError, "there already"):
            plcs.create(self.root)
        plcs.add_plc(self.root, "PLC_3")
        self.assertTrue((self.root / "PLC_3").is_dir())
        for bad in ("a/b", "", "PLC_1"):
            with self.assertRaises(ValueError):
                plcs.add_plc(self.root, bad)
        self.assertEqual(3, len(plcs.read(self.root)["plcs"]))  # a refused change leaves the file as it was

    def test_a_folder_that_is_one_plc(self):
        self.write("cell/src/Main.scl", main("AddOne"))
        made = plcs.create(self.top / "cell")
        self.assertEqual([{"name": "cell", "folder": "."}], made["plcs"])
        plcs.add_library(self.top / "cell", self.top / "shared" / "pumps")
        from softplc import instance
        self.assertEqual(2, instance.deploy(self.top / "cell")["files"])
        with self.assertRaisesRegex(ValueError, "uses the whole folder"):
            plcs.add_plc(self.top / "cell", "PLC_2")

    def test_an_empty_folder(self):
        (self.top / "new").mkdir()
        made = plcs.create(self.top / "new", ["Line_A", "Line_B"])
        self.assertEqual("tia-source", made["sourceFolder"])
        self.assertTrue((self.top / "new" / "tia-source" / "Line_B").is_dir())

    def test_names_are_found_only_where_the_library_is_listed(self):
        plcs.create(self.root)
        found = plcs.add_library(self.root, self.top / "shared" / "pumps", "PLC_1")
        self.assertEqual(["../shared/pumps"], found["plcs"][0]["libraries"])  # relative: it works on another PC too
        self.assertIn("ADDONE", Workspace([self.root]).symbols(self.root / "PLC_1" / "Main.scl").blocks)
        self.assertNotIn("ADDONE", Workspace([self.root]).symbols(self.root / "PLC_2" / "Main.scl").blocks)
        plcs.remove_library(self.root, "../shared/pumps", "PLC_1")
        plcs.add_library(self.root, self.top / "shared" / "pumps")
        self.assertEqual([], self.errors())
        for wrong, why in ((self.top / "shared" / "pumps", "listed already"), (self.top / "shared", "listed already"),
                           (self.root / "PLC_1", "inside each other"), (self.top / "none", "not a folder")):
            with self.assertRaisesRegex(ValueError, why):
                plcs.add_library(self.root, wrong)

    def test_our_own_library_by_name(self):
        plcs.create(self.root)
        own = plcs.own_library() / "tcpstd"
        self.assertEqual(["library:tcpstd"], plcs.add_library(self.root, own)["libraries"])
        self.assertEqual(own, plcs.libraries(self.root)[0]["path"])

    def test_the_simulation_gets_the_library_and_knows_where_it_is_from(self):
        from softplc import compile as compiler, instance, program
        from softplc.values import Unsupported
        plcs.create(self.root)
        plcs.add_library(self.root, self.top / "shared" / "pumps", "PLC_1")
        self.assertEqual([], compiler.errors_of(compiler.check(self.root / "PLC_1")))
        self.assertEqual({"MAIN"}, set(program.load(self.root / "PLC_2").blocks))
        self.assertEqual({"MAIN", "ADDONE"}, set(program.load(self.root / "PLC_1").blocks))
        instance.deploy(self.root, "PLC_1")
        loaded = Path(instance.load(self.root, "PLC_1")["path"])
        self.assertEqual({"files/Main.scl", "files/@library/pumps/AddOne.scl"},
                         {p.relative_to(loaded).as_posix() for p in loaded.rglob("*.scl")})
        one = instance.status(self.root)["plcs"][0]
        self.assertEqual({"@library/pumps": str(self.top / "shared" / "pumps")}, one["origins"])
        self.assertFalse(one["changed"])
        self.write("shared/pumps/AddOne.scl", fc("AddOne", " // new"))
        self.assertTrue(instance.status(self.root)["plcs"][0]["changed"])
        os.rename(self.top / "shared" / "pumps", self.top / "shared" / "gone")
        with self.assertRaisesRegex(Unsupported, "library ../shared/pumps is not there"):
            instance.deploy(self.root, "PLC_1")

    def test_one_plc_may_have_a_block_or_the_library_but_not_both(self):
        from softplc import instance
        from softplc.values import Unsupported
        plcs.create(self.root)
        plcs.add_library(self.root, self.top / "shared" / "pumps")
        self.write("line/PLC_1/AddOne.scl", fc("AddOne"))
        with self.assertRaisesRegex(Unsupported, "is in the library pumps too"):
            instance.deploy(self.root, "PLC_1")
        self.assertEqual(1, len(self.errors()))
        instance.deploy(self.root, "PLC_2")

    def test_the_example(self):
        from softplc import instance, program, script
        from softplc.cpu import Cpu
        root = Path(__file__).resolve().parents[2] / "examples" / "two-plcs"
        self.assertEqual([], self.errors(root))
        for plc in instance.plcs(root):
            cpu = Cpu(program.load(plc["folder"]), sanitize=True)
            cpu.start()
            self.assertTrue(script.run(cpu, (root / "tests" / plc["name"] / "level.txt").read_text())["passed"], plc["name"])
            relative = os.path.relpath(plc["folder"])  # as typed in a terminal
            self.assertEqual(set(program.load(plc["folder"]).blocks), set(program.load(relative).blocks))
            Cpu(program.load(relative)).start()
            self.assertEqual(plc["name"] == "south", "TCP_PARSER" in program.load(plc["folder"]).blocks)

    def test_only_the_chosen_blocks(self):
        """A PLC gets the blocks chosen for it and what they need; the rest of the library is not there for anybody."""
        from project_sync import Folder
        from softplc import instance, program
        self.write("shared/pumps/Twice.scl", fc("Twice", '\n    #Twice := "AddOne"(x := #x); // "Broken"'))
        self.write("shared/pumps/Broken.scl", fc("Broken", "\n    #nothing := 1;"))
        self.write("line/PLC_1/Main.scl", main("Twice"))
        plcs.create(self.root)
        pumps = "../shared/pumps"
        found = plcs.add_library(self.root, self.top / "shared" / "pumps", known=True)
        self.assertEqual([{"path": pumps, "blocks": []}], found["libraries"])
        self.assertEqual([], plcs.libraries_of(self.root / "PLC_1"))
        self.assertEqual({"MAIN"}, set(program.load(self.root / "PLC_1").blocks))
        self.assertEqual(['"Twice" is not imported: it is in the library pumps. Choose it for PLC_1 under Shared libraries',
                          '"AddOne" is not imported: it is in the library pumps. Choose it for PLC_2 under Shared libraries'],
                         [f["message"] for f in audit([self.root])["findings"]])  # Broken, which no PLC has, is not looked at
        found = plcs.set_library(self.root, pumps, {"PLC_1": ["twice"], "PLC_2": ["AddOne"]})
        self.assertEqual([[{"path": pumps, "blocks": [n]}] for n in ("Twice", "AddOne")], [p["libraries"] for p in found["plcs"]])
        self.assertEqual([], self.errors())
        self.assertEqual({"MAIN", "TWICE", "ADDONE"}, set(program.load(self.root / "PLC_1").blocks))
        self.assertEqual({"MAIN", "ADDONE"}, set(program.load(self.root / "PLC_2").blocks))
        self.assertEqual(["PLC_1/@library/pumps/AddOne.scl", "PLC_1/@library/pumps/Twice.scl", "PLC_2/@library/pumps/AddOne.scl"], sorted(Folder(self.root).linked))
        self.assertEqual(3, instance.deploy(self.root, "PLC_1")["files"])
        seen = Workspace([self.root]).symbols(self.root / "PLC_2" / "Main.scl").blocks
        self.assertTrue("ADDONE" in seen and "TWICE" not in seen)
        shown = plcs.overview(self.root)["libraries"]
        self.assertEqual([{"PLC_1": ["Twice"], "PLC_2": ["AddOne"]}], [library["picks"] for library in shown])
        self.assertEqual([("AddOne", "FC", []), ("Broken", "FC", []), ("Twice", "FC", ["AddOne"])], [(b["name"], b["kind"], b["needs"]) for b in shown[0]["blocks"]])
        with self.assertRaisesRegex(ValueError, "has no Nothing"):
            plcs.set_library(self.root, pumps, {"PLC_1": ["Nothing"]})
        (self.top / "shared/pumps/Twice.scl").rename(self.top / "gone.txt")
        self.assertIn('PLC_1 imports "Twice", and the library pumps has no such block', [f["message"] for f in audit([self.root])["findings"]])
        plcs.set_library(self.root, pumps, {"PLC_1": [], "PLC_2": []})
        self.assertEqual([("../shared/pumps", None)], [(f["reference"], f["plc"]) for f in plcs.libraries(self.root)])  # still known
        self.assertNotIn("libraries", plcs.remove_library(self.root, pumps, everywhere=True))
        (self.top / "gone.txt").rename(self.top / "shared/pumps/Twice.scl")
        # what every PLC had whole is chosen for each of them
        plcs.add_library(self.root, self.top / "shared" / "pumps")
        with self.assertRaisesRegex(ValueError, "say what PLC_2 gets"):
            plcs.set_library(self.root, pumps, {"PLC_1": ["Twice"]})
        found = plcs.set_library(self.root, pumps, {"PLC_1": ["Twice"], "PLC_2": []})
        self.assertNotIn("libraries", found)
        self.assertNotIn("libraries", found["plcs"][1])

    def test_the_editor_counts_the_same_files(self):  # vscode/test/project.js has the same
        folder = plcs.library_path(self.root, "library:tcpstd")
        found = plcs.files_of({"path": folder, "blocks": ["Tcp_GetDWord"]})
        self.assertEqual(["Tcp_GetDWord.scl", "Tcp_typeBuffer.udt"], [f.name for f in found])

    def test_address(self):
        plcs.create(self.root)
        plcs.set_address(self.root, "PLC_2", "192.168.0.2")
        self.assertEqual({"address": "192.168.0.2"}, json.loads((self.root / plcs.PROJECT).read_text())["plcs"][1]["bridge"])

    def test_port_of_a_simulation(self):
        from softplc import instance
        plcs.create(self.root)
        plcs.set_port(self.root, "PLC_2", 4900)
        self.assertEqual([4841, 4900], [p["port"] for p in instance.plcs(self.root)])
        for name, port, why in (("PLC_1", 4900, "the one of PLC_2"), ("PLC_1", 80, "1024 to 65535"), ("PLC_9", 4901, "no PLC PLC_9")):
            with self.assertRaisesRegex(ValueError, why):
                plcs.set_port(self.root, name, port)

    def test_what_is_wrong_in_the_file_is_said(self):
        for text, why in (('{"plcs": [{"name": "A", "folder": "."}, {"name": "B"}]}', "only PLC"),
                          ('{"plcs": [{"name": "A"}], "libraries": "x"}', "list of folders")):
            self.write("line/plc-project.json", text)
            with self.assertRaisesRegex(ValueError, why):
                plcs.read(self.root)


class WithTia(unittest.TestCase):
    """Against the stand-in for tia.exe, through the bridge."""
    PROJECT = r"C:\Projects\Line1\Line1.ap21"

    def setUp(self):
        editor.EditorBridgeTests.setUp(self)
        self.addCleanup(editor.EditorBridgeTests.tearDown, self)
        self.root, self.library = self.here / "folder", self.here / "shared" / "pumps"
        self.root.mkdir()
        self.library.mkdir(parents=True)
        self.file = self.library / "AddOne.scl"
        self.file.write_text(fc("AddOne"), encoding="utf-8")
        with tia.session(self.PROJECT) as session:
            project_sync.pull(session, self.root, None, QUIET)
        self.device = project_sync.Folder(self.root).devices()[0]
        plcs.create(self.root)
        plcs.add_library(self.root, self.library)
        self.relative = f"tia-source/{self.device}/@library/pumps/AddOne.scl"

    requests = editor.EditorBridgeTests.requests

    def push(self, **more):
        from contextlib import nullcontext
        from types import SimpleNamespace
        with tia.session(self.PROJECT) as session:
            return project_sync.push(session, self.root, [], self.PROJECT, QUIET, lambda *_: nullcontext(SimpleNamespace()), **more)

    def test_a_library_is_pushed_and_its_file_is_never_written(self):
        folder = project_sync.Folder(self.root)
        self.assertEqual([self.relative], folder.changed())
        before = self.file.read_bytes()
        # what TIA makes of a source is not what was sent: it formats it
        made = fc("AddOne").replace("    ", "\t")
        real, kinds = project_sync.current, project_sync.present
        with mock.patch.object(project_sync, "current", lambda plc, known, relative, work: made if known["name"] == "AddOne"
                               else real(plc, known, relative, work)), \
                mock.patch.object(project_sync, "present", lambda plc: {**kinds(plc), **({("block", "addone"): ".scl"} if self.sent() else {})}):
            done = self.push()
        self.assertTrue(done["saved"], done)
        self.assertEqual(before, self.file.read_bytes())
        self.assertEqual([], project_sync.Folder(self.root).changed())
        self.file.write_text(fc("AddOne", " // new"), encoding="utf-8")
        self.assertEqual([self.relative], project_sync.Folder(self.root).changed())
        self.file.write_text(fc("AddOne"), encoding="utf-8")

        report = {key: [] for key in ("added", "updated", "kept", "conflicts")}
        project_sync.merge(project_sync.Folder(self.root), self.relative, made, report)
        self.assertEqual({"added": [], "updated": [], "kept": [], "conflicts": []}, report)
        project_sync.merge(project_sync.Folder(self.root), self.relative, made + "// changed in TIA\n", report)
        self.assertEqual([self.relative], report["conflicts"])
        with self.assertRaisesRegex(ValueError, "other programs may use"):
            project_sync.Folder(self.root).resolve(self.root / self.relative, True)
        self.assertEqual(before, self.file.read_bytes())
        # off the list: the block is no longer part of the PLC, and the next push says it deletes it
        plcs.remove_library(self.root, "../shared/pumps")
        self.assertEqual([self.relative], project_sync.Folder(self.root).deleted())

    def test_a_library_takes_over_a_block_the_plc_had_itself(self):
        folder = project_sync.Folder(self.root)
        own = next(r for r, o in folder.manifest["objects"].items() if r.endswith(".scl"))
        name = folder.manifest["objects"][own]["name"]
        (self.library / f"{name}.scl").write_text((self.root / own).read_text(encoding="utf-8"), encoding="utf-8")
        (self.root / own).unlink()
        library = f"tia-source/{self.device}/@library/pumps/{name}.scl"
        seen = []
        with mock.patch.object(project_sync, "_send", lambda tia, plc, folder, wanted, removed, *rest: seen.append((wanted, removed, rest[-1]))):
            self.assertEqual([], self.push()["conflicts"])
        self.assertIn(library, seen[0][0])
        self.assertEqual(([own], {own}), seen[0][1:])  # replaced in its place, not deleted
        start = len(self.requests())
        self.assertTrue(self.push()["saved"])
        self.assertNotIn("delete", [word for r in self.requests()[start:] for word in r if name in r])
        self.assertNotIn(own, project_sync.Folder(self.root).manifest["objects"])

    def sent(self):
        return any(r[:2] == ["source", "import"] or "AddOne" in json.dumps(r) for r in self.requests())

    def test_a_build_takes_the_library_in(self):
        tia_project.capture(self.PROJECT, self.root)
        start = len(self.requests())
        built = tia_project.build(self.root, self.here / "built")
        self.assertEqual(0, built["errors"], built["findings"])
        self.assertTrue(self.requests()[start:])
        folder = project_sync.Folder(self.root)
        self.assertEqual(self.file.read_text(), project_sync.read(folder.state / "sent" / self.relative))

    def test_folders_named_otherwise(self):
        source = self.root / "tia-source"
        source.rename(self.root / "plc")
        (self.root / "plc" / self.device).rename(self.root / "plc" / "north")
        (self.root / plcs.PROJECT).write_text(json.dumps({"version": 1, "sourceFolder": "plc", "plcs": [{"name": self.device, "folder": "north"}]}))
        folder = project_sync.Folder(self.root)
        self.assertEqual("plc/north/", folder.of(self.device))
        self.assertEqual(self.device, folder.plc_of("plc/north/blocks/Motor.scl"))
        with tia.session(self.PROJECT) as session:
            rows = project_sync.compare(session, self.root, None, QUIET)["rows"]
        self.assertTrue(all(r["file"].startswith("plc/north/") for r in rows if r["file"]))
        self.assertIn("same", {r["status"] for r in rows})


if __name__ == "__main__":
    unittest.main()
