"""softplc (plc-coding/softplc) as the editor runs it: through vscode_bridge.py, and with the same test
script format as the bridge.

    python -m unittest test_softplc_link
"""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import vscode_bridge
from bridge.plc import parse_script

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "motor"


def helper(*words):
    out = io.StringIO()
    with redirect_stdout(out):
        code = vscode_bridge.main(list(words))
    last = json.loads(out.getvalue().strip().splitlines()[-1])
    return code, last


@unittest.skipUnless(EXAMPLE.is_dir(), "plc-coding/softplc is not beside the workbench")
class SoftPlcThroughTheHelper(unittest.TestCase):
    def test_check(self):
        code, said = helper("softplc", "check", "--root", str(EXAMPLE))
        self.assertEqual(0, code, said)
        self.assertEqual(("RUN", []), (said["result"]["state"], said["result"]["problems"]))
        self.assertIn("Lamp", said["result"]["blocks"])

    def test_scripts_in_simulated_time(self):
        good = EXAMPLE / "tests" / "motor.txt"
        code, said = helper("softplc", "test", "--root", str(EXAMPLE), str(good))
        found = said["result"]["scripts"][0]
        self.assertEqual((True, 13), (found["passed"], len(found["results"])))

    def test_the_cpp_backend_gives_what_python_gives(self):
        vscode_bridge.softplc_package()
        from softplc import cpp
        from softplc.values import Unsupported
        try:
            cpp.compiler()
        except Unsupported as error:
            self.skipTest(str(error))
        with tempfile.TemporaryDirectory() as folder:
            wrong = Path(folder) / "wrong.txt"  # a value that is not there, and a time limit
            wrong.write_text('set "Cmd".start = true\nexpect "Motor_DB".speed == 12345 within 0.1\nexpect "Cmd".stop == false\n',
                             encoding="utf-8")
            scripts = [str(EXAMPLE / "tests" / "motor.txt"), str(wrong)]
            said = [helper("softplc", "test", "--root", str(EXAMPLE), *backend, *scripts)[1] for backend in ([], ["--backend", "cpp"])]
        python, compiled = ([(s["passed"], [(r["line"], r["text"], r["ok"]) for r in s["results"]]) for s in one["result"]["scripts"]]
                            for one in said)
        self.assertEqual(python, compiled)
        self.assertEqual([True, False], [passed for passed, _ in compiled])
        self.assertIn("read", said[1]["result"]["scripts"][1]["results"][1])

    def test_what_cpp_cannot_run_is_run_by_python_and_said(self):
        monitor = EXAMPLE.parent / "monitor"
        code, said = helper("softplc", "test", "--root", str(monitor), "--backend", "cpp", str(EXAMPLE / "tests" / "motor.txt"))
        self.assertEqual(0, code, said)
        self.assertIn("C++ can't run this program", said["result"]["fallback"])
        self.assertEqual(1, len(said["result"]["scripts"]))

    def test_the_script_format_is_the_bridges(self):
        vscode_bridge.softplc_package()
        from softplc.scripts import parse_script as softplc_parse
        text = (EXAMPLE / "tests" / "motor.txt").read_text(encoding="utf-8")
        self.assertEqual(parse_script(text), softplc_parse(text))


if __name__ == "__main__":
    unittest.main()
