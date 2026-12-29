"""The language server against the mistakes a coding agent makes (agent_probe.py): each is made once in
real code and must give the severity TIA-like checking gives: an error where TIA refuses, a warning where
TIA accepts something risky, nothing where TIA accepts it (docs/design/lsp-for-agents.md).

    python -m unittest test_agent_probe
"""
import unittest

import agent_probe


class AgentMistakes(unittest.TestCase):
    def test_every_mistake_in_a_project_folder(self):
        for case in agent_probe.M:
            with self.subTest(case[1]):
                found = agent_probe.new_findings(case)
                self.assertEqual(case[4], agent_probe.strongest(found),
                                 "; ".join(f"{f['severity']} {f['line']}: {f['message']}" for f in found))

    def test_unknown_names_in_a_folder_without_a_tag_table(self):
        for case in agent_probe.M:
            if case[1] in agent_probe.WITHOUT_TAGS:
                with self.subTest(case[1]):
                    found = agent_probe.new_findings(case, tags=False)
                    self.assertEqual(agent_probe.WITHOUT_TAGS[case[1]], agent_probe.strongest(found), found)

    def test_the_real_sources_are_clean(self):
        """With no mistake made: no error in any file of the library, the demo, and TIA's own Lamp.xml."""
        import shutil
        import tempfile
        from pathlib import Path
        from sclang import lsp
        from sclang.project import Workspace
        folder = Path(tempfile.mkdtemp())
        try:
            for source in agent_probe.SOURCES:
                for f in source.iterdir():
                    if f.is_file():
                        shutil.copy(f, folder / f.name)
            (folder / "Default tag table.xml").write_text(agent_probe.TAGS, encoding="utf-8")
            workspace = Workspace([folder])
            for path in sorted(folder.iterdir()):
                if path.suffix.lower() in (".scl", ".udt", ".db", ".xml"):
                    with self.subTest(path.name):
                        found = lsp.findings(path.read_text(encoding="utf-8"), workspace.symbols(near=path), path)
                        self.assertEqual([], [f["message"] for f in found if f["severity"] == "error"])
        finally:
            shutil.rmtree(folder)

if __name__ == "__main__":
    unittest.main()
