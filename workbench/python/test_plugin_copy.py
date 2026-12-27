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


if __name__ == "__main__":
    unittest.main()
