"""What the language server says about a name or a file as it is on the disk: the requests behind the editor's tools
for an AI (vscode/codetools.js).    python -m unittest test_lsp_by_name
"""
import io
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from sclang.lsp import Server

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "two-plcs"


class ByName(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp()).resolve()
        for name in ("north", "south", "shared"):
            shutil.copytree(EXAMPLE / name, self.root / name)
        (self.root / "plc-project.json").write_text(json.dumps({"version": 1, "sourceFolder": ".", "libraries": ["shared/scale"],
                                                                "plcs": [{"name": n, "folder": n} for n in ("north", "south")]}))
        self.server = Server(io.BytesIO(), io.BytesIO())
        self.server.handle({"id": 1, "method": "initialize", "params": {"rootUri": self.root.as_uri()}})

    def tearDown(self):
        shutil.rmtree(self.root)

    def of(self, name):
        return {"textDocument": {"uri": (self.root / name).as_uri()}}

    def places(self, found):
        return [f"{p['uri'].removeprefix(self.root.as_uri() + '/')}:{p['line']}" for p in found]

    def test_a_block_with_its_callers_and_calls(self):
        found = self.server.find({"name": "Tank"})
        self.assertEqual((["Main"], []), (found["callers"], found["calls"]))
        self.assertEqual(["north/Tank.scl:1"], self.places([found["at"]]))
        self.assertIn("north/Tank_DB.db:4", self.places(found["uses"]))
        self.assertIn("Limits", self.server.find({"name": "Main", **self.of("north/Main.scl")})["calls"])  # a LAD block

    def test_a_member_is_found_in_scl_and_lad_and_only_in_its_plc(self):
        self.assertEqual(2, len(self.server.find({"name": '"Level".value'})["several"]))
        found = self.server.find({"name": '"Level".value', **self.of("north/Main.scl")})
        uses = self.places(found["uses"])
        self.assertTrue(any(u.startswith("north/blocks/Limits.xml:") for u in uses), uses)
        self.assertFalse([u for u in uses if u.startswith("south/") or "__probe" in u])
        self.assertEqual("north/tags/IO.xml", self.places([self.server.find({"name": "PumpRun"})["at"]])[0].split(":")[0])

    def test_a_local_name_by_its_line_and_a_wrong_name(self):
        text = [row.split("//")[0] for row in (self.root / "north" / "Tank.scl").read_text().splitlines()]  # code only
        line = next(n for n, row in enumerate(text, 1) if re.search(r"#\w", row))
        name = re.search(r"#(\w+)", text[line - 1]).group(1)
        self.assertTrue(self.places([self.server.find({"name": f"#{name}", "line": line, **self.of("north/Tank.scl")})["at"]])[0].startswith("north/Tank.scl:"))
        self.assertEqual({"none": ["ScaleRaw"]}, self.server.find({"name": "Scale"}))
        self.assertEqual({"none": []}, self.server.find({"name": "???"}))

    def test_a_file_as_it_is_now_and_who_it_breaks(self):
        self.assertEqual(([], []), tuple(self.server.look(self.of("north/Level.db"))[k] for k in ("findings", "others")))
        file = self.root / "north" / "Level.db"
        file.write_text(file.read_text().replace("value", "worth"))  # nobody tells the server
        broken = self.server.look(self.of("north/Level.db"))["others"]
        self.assertIn("north/blocks/Limits.xml", [b["uri"].removeprefix(self.root.as_uri() + "/") for b in broken])
        self.assertTrue(all("value" in f["message"] for b in broken for f in b["findings"]), broken)

    def test_lad_as_scl(self):
        said = self.server.as_scl(self.of("north/blocks/Limits.xml"))
        self.assertIn('// FC "Limits", LAD', said)
        self.assertIn('"Status".high := ("Level".value >= 80.0);', said)


if __name__ == "__main__":
    unittest.main()
