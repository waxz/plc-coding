"""The extension's package holds every file its scripts load: one that is missing keeps it from starting at all.

    python -m unittest test_package
"""
import json
import os
import re
import sys
import tempfile
import unittest
import unittest.mock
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

    def test_activation_reaches_the_package(self):
        """Both scripts that build it: package.py and install.py."""
        sys.path.insert(0, str(VSCODE))
        try:
            import install
            import package
        finally:
            sys.path.remove(str(VSCODE))
        self.assertIs(package.needed, install.needed)
        with tempfile.TemporaryDirectory() as folder, unittest.mock.patch.dict(os.environ, {"PLC_LOGIN_SERVER": ""}):
            keys, none, shipped = Path(folder), Path(folder) / "none.json", Path(folder) / "shipped.json"
            shipped.write_text(json.dumps({"server": "https://ours.example", "key": "B" * 43}), encoding="utf-8")
            new = keys / "new"  # a machine that has nothing but the repository
            self.assertEqual({"server": "https://ours.example", "key": "B" * 43}, package.needed(keys=new, shipped=shipped))
            with self.assertRaises(SystemExit):  # another server has another key
                package.needed("https://login.example", keys=new, shipped=shipped)
            self.assertEqual(43, len(json.loads(package.SHIPPED.read_text(encoding="utf-8"))["key"]))
            self.assertIsNone(package.needed(keys=keys, shipped=none))
            with self.assertRaises(SystemExit):  # no key yet
                package.needed("https://login.example", keys=keys, shipped=none)
            (keys / "license-public.txt").write_text("A" * 43, encoding="ascii")
            os.environ["PLC_LOGIN_SERVER"] = "https://login.example/"
            wanted = {"server": "https://login.example", "key": "A" * 43}
            self.assertEqual(wanted, package.needed(keys=keys, shipped=none))
            os.environ["PLC_LOGIN_SERVER"] = ""
            self.assertEqual(wanted, package.needed(keys=keys, shipped=none))  # remembered
            made = []
            with unittest.mock.patch.multiple(install, needed=lambda: package.needed(keys=keys, shipped=none), editors=lambda: [("one", "x")], install=lambda *_: (True, ""),
                                              libraries=lambda *_: "", cpp_backend=lambda: "",  # a test installs and compiles nothing
                                              build=lambda needs, **inside: made.append(package.build(folder, needs=needs, **inside)) or made[-1]), unittest.mock.patch.object(sys, "argv", ["install.py", "--all"]):
                install.main()
            with zipfile.ZipFile(made[0]) as package_file:
                self.assertIn(f"const BUILD = {json.dumps(wanted)};", package_file.read("extension/license.js").decode("utf-8"))
                there = set(package_file.namelist())  # softplc and the tools are inside, where the extension looks
                self.assertEqual("tools/workbench", json.loads(package_file.read("extension/installed.json"))["tools"])
                for name in ("workbench/python/vscode_bridge.py", "softplc/softplc/native.py", "softplc/softplc/cpp_runtime.hpp"):
                    self.assertIn(f"extension/tools/{name}", there)
                self.assertFalse([n for n in there if "__pycache__" in n or "/tests/" in n])
            self.assertIsNone(package.needed(none=True, keys=keys, shipped=none))
            self.assertIsNone(package.needed(keys=keys, shipped=none))


if __name__ == "__main__":
    unittest.main()
