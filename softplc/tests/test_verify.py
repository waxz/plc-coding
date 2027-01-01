"""verify.py as a test: the instruction and communication programs, served, watched over OPC UA and S7 and driven by
Python's snap7, pymodbus and socket partners."""
import re
import tempfile
import unittest
from pathlib import Path

from softplc import cpp
from softplc.values import Unsupported

try:
    import verify
except ImportError:
    verify = None
try:
    cpp.compiler()
    BACKENDS = ("python", "cpp")
except Unsupported:
    BACKENDS = ("python",)


@unittest.skipUnless(verify, "asyncua, python-snap7 or pymodbus is not installed")
class FromOutside(unittest.TestCase):
    def test_every_instruction_value_over_opc_ua_and_s7(self):
        for backend in BACKENDS:
            with self.subTest(backend):
                found = verify.verify_instructions(backend)
                self.assertTrue(found)
                self.assertEqual([], [v for v in found if not all(v[3:])])

    def test_the_example_project_is_the_program_as_it_is_now(self):
        """examples/instructions is made by verify.py --export: a changed row needs it made again."""
        def program(file):  # a sync brings them back as TIA writes them: laid out, TON as TON_TIME, a DB's VAR as STRUCT,
            # NON_RETAIN and a semicolon in an ARRAY DB, its own case for keywords and parameters
            text = re.sub(r"^VERSION : .*$|\{[^{}]*\}|\b(END_)?(VAR|STRUCT)\b;?", "", file.read_text(encoding="utf-8"), flags=re.M)
            text = re.sub(r"^NON_RETAIN$|;(?=\s*BEGIN\b)", "", text, flags=re.M)
            text = re.sub(r"'[^'\n]*'|[^']+", lambda m: m[0] if m[0][0] == "'" else m[0].lower(), text)
            return "".join(re.sub(r"\b(ton|tof|tp|tonr)_time\b|\b(ctu|ctd|ctud)_int\b", lambda m: m[1] or m[2], text).split())
        with tempfile.TemporaryDirectory() as folder:
            made = Path(folder, "src")
            verify.export(made, together=None)
            for part, fresh in (("src", made), ("tests/instructions", Path(folder, "tests", "instructions"))):
                held = verify.EXAMPLE / part
                self.assertEqual(sorted(p.name for p in fresh.iterdir() if p.is_file()), sorted(p.name for p in held.iterdir() if p.is_file()))
                for file in fresh.iterdir():
                    self.assertEqual(program(file), program(held / file.name), file.name)

    def test_a_file_holds_the_one_block_it_is_named_after(self):  # a push takes no other
        for file in (verify.EXAMPLE / "src").iterdir():
            if file.is_file():
                declared = re.findall(r'^(?:TYPE|DATA_BLOCK|FUNCTION_BLOCK|FUNCTION|ORGANIZATION_BLOCK) "(\w+)"',
                                      file.read_text(encoding="utf-8"), re.M)
                self.assertEqual([file.stem], declared, file.name)

    def test_communication_with_library_partners(self):
        for backend in BACKENDS:
            with self.subTest(backend):
                found = verify.verify_communication(backend)
                self.assertTrue(found)
                self.assertEqual([], [c for c in found if not c[2]])


if __name__ == "__main__":
    unittest.main()
