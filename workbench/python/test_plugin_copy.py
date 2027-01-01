"""The Claude Code plugin (plugins/scl-language-server) carries its own copy of sclang: Claude Code copies a
plugin into its cache and nothing outside it. The copy must be the same as workbench/python/sclang.

    python -m unittest test_plugin_copy        (after changing sclang: python plugins/scl-language-server/sync.py)
"""
import json
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SOURCE = REPO / "workbench" / "python" / "sclang"
PLUGIN = REPO / "plugins" / "scl-language-server"


def files(folder):
    return {p.relative_to(folder): p.read_bytes() for p in folder.rglob("*")
            if p.is_file() and "__pycache__" not in p.parts and p.suffix in (".py", ".json")}


class PluginCopy(unittest.TestCase):
    def test_the_copy_is_the_source(self):
        source, copy = files(SOURCE), files(PLUGIN / "sclang")
        self.assertEqual(sorted(source), sorted(copy), "run python plugins/scl-language-server/sync.py")
        different = [str(p) for p in source if source[p] != copy[p]]
        self.assertEqual([], different, "run python plugins/scl-language-server/sync.py")

    def test_the_marketplace_names_the_plugin(self):
        market = json.loads((REPO / ".claude-plugin" / "marketplace.json").read_text())
        plugin = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text())
        entry = next(p for p in market["plugins"] if p["name"] == plugin["name"])
        self.assertEqual("./plugins/scl-language-server", entry["source"])
        self.assertEqual(plugin["version"], entry["version"])
        self.assertTrue((PLUGIN / "server.py").is_file())
        self.assertIn("${CLAUDE_PLUGIN_ROOT}/server.py", plugin["lspServers"]["scl"]["args"])


class Skill(unittest.TestCase):
    """The skill tia-change-check: its description, and its bundled whole-folder check run from a copy of the
    plugin alone (as Claude Code's cache holds it), with python -I."""

    SKILL = PLUGIN / "skills" / "tia-change-check"

    def test_the_skill_names_itself_and_says_when(self):
        text = (self.SKILL / "SKILL.md").read_text()
        head = text.split("---")[1]
        self.assertIn("name: tia-change-check", head)
        self.assertIn("description:", head)
        self.assertLess(len(head), 1536)  # description and when_to_use are cut at 1,536 characters
        for must in ("Never** download", "${CLAUDE_SKILL_DIR}/scripts/check.py", "softplc", "tia_project.py build"):
            self.assertIn(must, text)
        self.assertIn("freed OPC UA writes", text)  # a write may be asked of nobody: the rule has to stand by itself
        for name in ("tests.md", "blocks.md", "fixes.md", "tia.md"):
            self.assertIn(f"({name})", text)
            self.assertEqual((REPO / "vscode" / "guide" / name).read_bytes(), (self.SKILL / name).read_bytes(), "run python plugins/scl-language-server/sync.py")

    def test_the_check_runs_from_the_plugin_alone(self):
        import shutil
        import subprocess
        import sys
        import tempfile
        cache = Path(tempfile.mkdtemp())
        try:
            shutil.copytree(PLUGIN, cache / "plugin", ignore=shutil.ignore_patterns("__pycache__"))
            project = cache / "project"
            shutil.copytree(REPO / "workbench" / "library" / "tcpframe", project)
            script = cache / "plugin" / "skills" / "tia-change-check" / "scripts" / "check.py"
            clean = subprocess.run([sys.executable, "-I", str(script), str(project)], capture_output=True, text=True,
                                   cwd=str(cache), timeout=60)
            self.assertEqual(0, clean.returncode, clean.stdout + clean.stderr)
            self.assertIn("0 errors", clean.stdout)
            receiver = project / "TcpFrame_Receiver.scl"
            receiver.write_text(receiver.read_text().replace("#frameReady := FALSE;", "#frameReady = FALSE;"))
            broken = subprocess.run([sys.executable, "-I", str(script), str(project), "--json"], capture_output=True,
                                    text=True, cwd=str(cache), timeout=60)
            self.assertEqual(1, broken.returncode)
            found = json.loads(broken.stdout)
            self.assertTrue(any("write := to assign" in f["message"] for f in found["findings"]), found)
        finally:
            shutil.rmtree(cache)


if __name__ == "__main__":
    unittest.main()
