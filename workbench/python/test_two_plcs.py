"""The language server on examples/two-plcs: two PLCs with the same block names, ladder beside SCL, shared libraries.

    python -m unittest test_two_plcs
"""
import io
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from sclang import online
from sclang.lsp import Server, findings, path_of
from sclang.project import Workspace

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "two-plcs"


class TwoPlcs(unittest.TestCase):
    def setUp(self):
        made = tempfile.TemporaryDirectory()
        self.addCleanup(made.cleanup)
        self.root = Path(made.name).resolve() / "line"
        shutil.copytree(EXAMPLE, self.root, ignore=shutil.ignore_patterns(".softplc", ".tia-sync"))
        self.out = io.BytesIO()
        self.server = Server(io.BytesIO(), self.out)
        self.send("initialize", {"rootUri": self.root.as_uri()})

    def send(self, method, params, asks=True):
        self.out.seek(0)
        self.out.truncate()
        self.server.handle({**({"id": 7} if asks else {}), "method": method, "params": params})
        got = [json.loads(b) for b in re.split(rb"Content-Length: \d+\r\n\r\n", self.out.getvalue()) if b]
        return next((m.get("result") for m in got if m.get("id") == 7), None) if asks else got

    def test_with_other_projects_open_and_through_a_link(self):
        """The whole repository open, by one path, and the file by another: other examples have a tag "Level" and a "Main"."""
        above = self.root.parent
        for name in ("tank", "conveyor", "alarms"):
            shutil.copytree(EXAMPLE.parent / name, above / name, ignore=shutil.ignore_patterns(".softplc"))
        tags = self.root / "north" / "tags" / "IO.xml"
        (above / "tank" / "more.xml").write_text(tags.read_text(encoding="utf-8").replace(">StartButton<", ">Level<").replace(">Bool<", ">Real<"), encoding="utf-8")
        link = above / "link"
        try:
            link.symlink_to(self.root, target_is_directory=True)
        except OSError:
            self.skipTest("no links here")
        for folder in (above, self.root, link):
            workspace = Workspace([folder])
            for near in (self.root, link):
                for name in ("north/Main.scl", "south/Main.scl", "north/Tank_DB.db"):
                    path = near / name
                    self.assertEqual(findings(path.read_text(encoding="utf-8"), workspace.symbols(path), path), [], (folder, path))

    def findings(self, name, change=lambda text: text):
        """What the server says about a file as it is typed."""
        path = self.root / name
        document = {"uri": path.as_uri(), "languageId": "scl", "version": 1, "text": change(path.read_text(encoding="utf-8"))}
        got = self.send("textDocument/didOpen", {"textDocument": document}, asks=False)
        got = [m["params"]["diagnostics"] for m in got if m.get("method") == "textDocument/publishDiagnostics" and m["params"]["uri"] == path.as_uri()]
        self.assertTrue(got, f"nothing said about {name}")
        return [d["message"] for d in got[-1]]

    def at(self, name, needle, offset=0):
        lines = (self.root / name).read_text(encoding="utf-8").splitlines()
        line = next(i for i, text in enumerate(lines) if needle in text)
        return {"textDocument": {"uri": (self.root / name).as_uri()}, "position": {"line": line, "character": lines[line].index(needle) + offset}}

    def places(self, found):
        return sorted({path_of(f["uri"]).resolve().relative_to(self.root.resolve()).as_posix() for f in found})

    def test_nothing_is_wrong_in_it(self):
        files = [p for p in self.root.rglob("*") if p.suffix in (".scl", ".db", ".xml")]
        self.assertGreater(len(files), 18)
        for path in files:
            self.assertEqual([], self.findings(path.relative_to(self.root).as_posix()), path.name)

    def test_mistakes_are_found_in_scl_and_in_ladder(self):
        self.assertIn("speed", " ".join(self.findings("north/Main.scl", lambda t: t.replace('"Level".value,', '"Level".speed,'))))
        self.assertTrue(self.findings("north/Tank.scl", lambda t: t.replace("#sum := 0.0;", "#sum := TRUE;")))
        self.assertIn("full", " ".join(self.findings("north/blocks/PumpControl.xml", lambda t: t.replace('Name="high"', 'Name="full"'))))
        self.assertTrue(self.findings("south/blocks/Relief.xml", lambda t: t.replace('Component Name="ReliefLamp"', 'Component Name="Horn"')))

    def test_one_plc_does_not_see_the_other(self):
        self.assertTrue(self.findings("north/Main.scl", lambda t: t.replace('"Limits"();', '"Relief"();')))  # the south one's
        self.assertTrue(self.findings("north/Main.scl", lambda t: t.replace('"Cmd".auto,', '"Cmd".run,')))  # Cmd is another one there
        labels = [c["label"] for c in self.complete("north/Main.scl", '"Limits"', 1)]
        self.assertTrue(any("Tank_DB" in name for name in labels) and any("ScaleRaw" in name for name in labels), labels)
        self.assertFalse([name for name in labels if "Compressor" in name or "Relief" in name])

    def complete(self, name, needle, offset):
        path = self.root / name
        self.findings(name)
        found = self.send("textDocument/completion", self.at(name, needle, offset))
        self.assertTrue(path.exists())
        return found["items"] if isinstance(found, dict) else found

    def test_members_hover_and_definition(self):
        labels = {c["label"].strip('#"') for c in self.complete("north/Main.scl", '"Pump_DB".run,', len('"Pump_DB".'))}
        self.assertLessEqual({"start", "stop", "run"}, labels)  # the interface of a ladder block
        self.assertIn("Real", json.dumps(self.send("textDocument/hover", self.at("south/Main.scl", '"Level".value', 9))))
        found = self.send("textDocument/definition", self.at("south/Main.scl", '"Level".value', 2))
        self.assertEqual(["south/Level.db"], self.places(found if isinstance(found, list) else [found]))
        found = self.send("textDocument/definition", self.at("north/Main.scl", '"ScaleRaw"', 2))
        self.assertEqual(["shared/scale/ScaleRaw.scl"], self.places(found if isinstance(found, list) else [found]))

    def test_references_go_from_scl_into_ladder_of_the_same_plc(self):
        found = self.send("textDocument/references", {**self.at("north/Status.db", "high", 1), "context": {"includeDeclaration": True}})
        self.assertEqual(["north/Status.db", "north/blocks/Limits.xml", "north/blocks/PumpControl.xml"], self.places(found))
        found = self.send("textDocument/references", {**self.at("north/Level.db", "value", 1), "context": {"includeDeclaration": True}})
        self.assertEqual(["north/Level.db", "north/Main.scl", "north/blocks/Limits.xml"], self.places(found))

    def test_what_the_editors_watch(self):
        workspace = Workspace([self.root])
        for name, wanted in (("north/Tank.scl", '"Tank_DB"."average"'), ("south/Compressor.scl", '"Compressor_DB"."step"')):
            path = self.root / name
            plan = online.monitor_source(workspace, path, path.read_text(encoding="utf-8"), None)
            self.assertIn(wanted, [i["name"] for i in plan["items"]])
        path = self.root / "north/blocks/PumpControl.xml"
        operands = online.monitor_ladder(workspace, path, path.read_bytes())["operands"]
        self.assertEqual({"name": '"Pump_DB"."run"', "type": "Bool"}, operands["#run"])
        self.assertEqual({"name": '"Status"."high"', "type": "Bool"}, operands['"Status".high'])


if __name__ == "__main__":
    unittest.main()
