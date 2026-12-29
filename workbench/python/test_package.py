"""The extension's package holds every file its scripts load: one that is missing keeps it from starting at all.

    python -m unittest test_package
"""
import re
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

VSCODE = Path(__file__).resolve().parents[2] / "vscode"


class PackageTests(unittest.TestCase):
    def test_what_the_scripts_load_is_in_the_package(self):
        sys.path.insert(0, str(VSCODE))
        try:
            import package
        finally:
            sys.path.remove(str(VSCODE))
        with tempfile.TemporaryDirectory() as folder, zipfile.ZipFile(package.build(folder)) as made:
            there = set(made.namelist())
            loads = 0
            for name in (n for n in there if re.fullmatch(r"extension/[\w-]+\.js", n)):
                for wanted in re.findall(r"""require\(["']\./([^"']+)["']\)""", made.read(name).decode("utf-8")):
                    loads += 1
                    self.assertTrue({f"extension/{wanted}", f"extension/{wanted}.js"} & there, f"{name} loads {wanted}")
            self.assertGreater(loads, 30)
            self.assertFalse([n for n in there if "/test/" in n or n.endswith(".vsix")])


if __name__ == "__main__":
    unittest.main()
