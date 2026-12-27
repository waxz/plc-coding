"""softplc (plc-coding/softplc) as the editor runs it: through vscode_bridge.py, and with the same test
script format as the bridge.

    python -m unittest test_softplc_link
"""
import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import vscode_bridge
from bridge.plc import parse_script

EXAMPLE = Path(__file__).resolve().parents[2] / "softplc" / "examples" / "bridge-test"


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
        good = EXAMPLE / "motor_test.txt"
        code, said = helper("softplc", "test", "--root", str(EXAMPLE), str(good))
        found = said["result"]["scripts"][0]
        self.assertEqual((True, 13), (found["passed"], len(found["results"])))

    def test_the_script_format_is_the_bridges(self):
        vscode_bridge.softplc_package()
        from softplc.scripts import parse_script as softplc_parse
        text = (EXAMPLE / "motor_test.txt").read_text(encoding="utf-8")
        self.assertEqual(parse_script(text), softplc_parse(text))


if __name__ == "__main__":
    unittest.main()
