"""The remote session's client, against a stand-in for 'tia serve --remote'. No ssh, no TIA.

    python -m unittest test_remote
"""
import base64
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from tia import TiaError
from tia.remote import RemoteTia

# Stands in for 'tia.exe serve --remote --root <dir>': files inside the root, exports write a file,
# download is refused, paths outside the root or with ".." are refused, as in src/Remote.cs.
FAKE = r'''
import base64, json, os, sys
argv = sys.argv[1:]
root = os.path.abspath(argv[argv.index("--root") + 1])
os.makedirs(root, exist_ok=True)
log = open(os.path.join(root, "requests.log"), "a")
def inside(word):
    if ".." in word.replace("\\", "/").split("/"):
        raise ValueError(f"'{word}': '..' is not allowed in a remote session")
    full = os.path.abspath(os.path.join(root, word))
    if not (full + os.sep).startswith(root + os.sep):
        raise ValueError(f"'{word}' is outside the folders this remote session may use")
    return full
for line in sys.stdin:
    words = json.loads(line)
    log.write(json.dumps(words[:3]) + "\n"); log.flush()
    code, data, err = 0, None, ""
    try:
        if words[0] == "download":
            raise ValueError("download is not available in a remote session: a person downloads at this machine")
        for w in words:
            if w.startswith("/") or ".." in w.replace("\\", "/").split("/"):
                inside(w)
        if words[0] == "file":
            path = inside(words[2])
            if words[1] == "put":
                os.makedirs(os.path.dirname(path), exist_ok=True)
                open(path, "wb").write(base64.b64decode(words[3]))
                data = {"path": path, "bytes": os.path.getsize(path)}
            elif words[1] == "get":
                data = {"path": path, "base64": base64.b64encode(open(path, "rb").read()).decode()}
            elif words[1] == "list":
                data = [os.path.relpath(os.path.join(d, f), path) for d, _, fs in os.walk(path) for f in fs] if os.path.isdir(path) else []
            elif words[1] == "delete":
                import shutil
                shutil.rmtree(path) if os.path.isdir(path) else os.path.exists(path) and os.remove(path)
        elif words[:2] == ["blocks", "export"]:
            folder = inside(words[2]); os.makedirs(folder, exist_ok=True)
            out = os.path.join(folder, "Motor.xml"); open(out, "w").write("<Document/>")
            data = [out]
        elif words[:2] == ["source", "export"]:
            out = inside(words[2]); os.makedirs(os.path.dirname(out), exist_ok=True)
            open(out, "w").write('FUNCTION_BLOCK "Motor"\nEND_FUNCTION_BLOCK\n')
        elif words[:2] == ["source", "import"]:
            data = {"read": [open(inside(w)).read() for w in words[2:] if not w.startswith("--")]}
        elif words[0] == "compile":
            data = {"state": "Success", "errors": 0, "warnings": 0, "messages": []}
    except (ValueError, OSError) as error:
        code, err = 2, str(error)
    print("\x1e" + json.dumps({"code": code, "out": "", "err": err, "data": data}), flush=True)
'''


class RemoteTests(unittest.TestCase):
    def setUp(self):
        self.here = Path(tempfile.mkdtemp())
        self.there = self.here / "windows"
        script = self.here / "fake_serve.py"
        script.write_text(FAKE)
        self.tia = RemoteTia(root=str(self.there), command=[sys.executable, str(script)])

    def tearDown(self):
        self.tia.close()
        shutil.rmtree(self.here)

    def requests(self):
        return [json.loads(line) for line in (self.there / "requests.log").read_text().splitlines()]

    def test_sources_are_sent_first(self):
        source = self.here / "Motor.scl"
        source.write_text("FUNCTION_BLOCK \"Motor\"\nEND_FUNCTION_BLOCK\n")
        self.tia.plc().import_sources(source)
        put, imported = self.requests()[-2:]
        self.assertEqual(["file", "put"], put[:2])
        self.assertTrue(put[2].startswith("plc-coding/") and put[2].endswith("/Motor.scl"))
        self.assertEqual(["source", "import", put[2]], imported)

    def test_folders_are_sent_whole(self):
        folder = self.here / "types"
        (folder / "sub").mkdir(parents=True)
        (folder / "A.udt").write_text("a")
        (folder / "sub" / "B.udt").write_text("b")
        self.tia.plc().types.import_files(folder)
        puts = [r[2] for r in self.requests() if r[:2] == ["file", "put"]]
        self.assertEqual(2, len(puts))
        self.assertTrue(any(p.endswith("/types/sub/B.udt") for p in puts))

    def test_exports_are_fetched_and_their_paths_made_local(self):
        written = self.tia.plc().blocks.export(self.here / "out" / "blocks")
        local = self.here / "out" / "blocks" / "Motor.xml"
        self.assertEqual([str(local)], written)
        self.assertEqual("<Document/>", local.read_text())
        self.assertFalse(any((self.there / "plc-coding").rglob("Motor.xml")))  # cleaned up there

    def test_a_source_export_is_fetched(self):
        target = self.here / "Motor.scl"
        self.assertEqual(str(target), self.tia.plc().export_source(target, "Motor"))
        self.assertIn("FUNCTION_BLOCK", target.read_text())

    def test_project_paths_stay_as_written_there(self):
        self.tia.create_project(r"C:\Projects", "Line1")
        self.assertEqual(["project", "new", r"C:\Projects"], self.requests()[-1])

    def test_download_is_refused_there(self):
        with self.assertRaises(TiaError) as raised:
            self.tia.run("download", "--mode", "PN/IE", "--interface", "PLCSIM", "--yes")
        self.assertIn("not available in a remote session", str(raised.exception))

    def test_paths_outside_the_root_are_refused(self):
        with self.assertRaises(TiaError):
            self.tia.run("file", "get", "../secret.txt")

    def test_close_removes_what_the_session_sent(self):
        source = self.here / "Motor.scl"
        source.write_text("x")
        self.tia.plc().import_sources(source)
        self.assertTrue(any((self.there / "plc-coding").rglob("Motor.scl")))
        self.tia.close()
        self.assertFalse(any((self.there / "plc-coding").rglob("*.scl")))
        self.tia = RemoteTia(root=str(self.there), command=[sys.executable, str(self.here / "fake_serve.py")])

    def test_compile_command_line(self):
        from tia import remote
        source = self.here / "Motor.scl"
        source.write_text("x")
        original = remote.RemoteTia
        script = self.here / "fake_serve.py"
        remote.RemoteTia = lambda host, **k: original(root=str(self.there), command=[sys.executable, str(script)])
        try:
            self.assertEqual(0, remote.main(["--host", "x", "compile", r"C:\Projects\L.ap21", str(source)]))
        finally:
            remote.RemoteTia = original
        steps = [" ".join(r[:2]) for r in self.requests() if r[0] != "file"]
        self.assertEqual(["project use", "source import", "compile", "project close"], steps)


if __name__ == "__main__":
    unittest.main()
