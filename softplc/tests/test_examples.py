"""Every folder in ../examples is a program that compiles, runs and passes its own tests, with the sanitizer watching.

A new folder is tested without a change here: it needs a README, a line in examples/README.md, and a test script.
"""
import re
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from softplc import instance

SOFTPLC = Path(__file__).resolve().parents[1]
EXAMPLES = SOFTPLC.parent / "examples"
FOLDERS = sorted(p for p in EXAMPLES.iterdir() if p.is_dir() and not p.name.startswith((".", "__")))
BROKEN = {  # on purpose: script -> what has to be said about it
    "find-the-bug": {"1_looks_fine.txt": None, "2_heavy_parts.txt": "Int + Int gives 36000",
                     "3_eleventh_part.txt": "index 10 (#next) is outside #weights [0..9] (line 25)",
                     "4_taken_back.txt": "integer division by zero"}}

KNOWN = ['the tag "Counter" works only in quotes']  # examples/monitor: a table with one finding, which other tests use


def run(command, folder, *scripts):
    done = subprocess.run([sys.executable, "-B", "-m", "softplc", command, str(folder), *map(str, scripts), "--sanitize"],
                          cwd=SOFTPLC, capture_output=True, text=True, timeout=120)
    return done.returncode, done.stdout + done.stderr


def plcs(folder):
    """[(name, folder of the PLC, its scripts)]: one for each PLC of the project."""
    if not (folder / "plc-project.json").is_file():
        return [(folder.name, folder, sorted((folder / "tests").glob("*.txt")))]
    return [(f"{folder.name}/{plc['name']}", Path(plc["folder"]), sorted((folder / "tests" / plc["name"]).glob("*.txt")))
            for plc in instance.plcs(folder)]


class Examples(unittest.TestCase):
    def test_they_compile_and_pass_their_tests(self):
        every = [(name, plc, scripts) for folder in FOLDERS for name, plc, scripts in plcs(folder)]
        jobs = [(name, "check", plc) for name, plc, _ in every]
        jobs += [(name, "test", plc, script) for name, plc, scripts in every for script in scripts]
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(lambda job: run(*job[1:]), jobs))
        for (name, command, _, *script), (code, text) in zip(jobs, results):
            script = script[0].name if script else ""
            with self.subTest(example=name, command=command, script=script):
                fault = BROKEN.get(name, {}).get(script)
                if fault:
                    self.assertEqual(1, code, text)
                    self.assertIn(fault, text)
                    continue
                self.assertEqual(0, code, text)
                text = "\n".join(line for line in text.splitlines() if not any(k in line for k in KNOWN))
                self.assertNotRegex(text, r": (error|warning): |refused: |nothing runs each cycle")
        self.assertEqual(set(), {n for n, _, scripts in every if not scripts}, "an example without a test script")

    def test_every_one_is_described(self):
        listed = set(re.findall(r"^\| \[`([^`]+)`\]\(\1/README\.md\)", (EXAMPLES / "README.md").read_text(encoding="utf-8"), re.M))
        self.assertEqual({p.name for p in FOLDERS}, listed)
        for folder in FOLDERS:
            text = (folder / "README.md").read_text(encoding="utf-8")
            for target in re.findall(r"\]\(([^)#:]+)[^)]*\)", text):
                self.assertTrue((folder / target).exists(), f"{folder.name}/README.md: {target}")

    def test_the_answers_of_find_the_bug_are_right(self):
        import shutil
        import tempfile
        with tempfile.TemporaryDirectory() as made:
            copy = Path(made) / "copy"
            shutil.copytree(EXAMPLES / "find-the-bug", copy)
            block = copy / "src" / "Statistics.scl"
            text = block.read_text(encoding="utf-8")
            for old, new, times in (("      sum : Int;", "      sum : DInt;", 1), ("#next > 10", "#next > 9", 1),
                                    ("#sum + #weights[#i]", "#sum + INT_TO_DINT(#weights[#i])", 1),
                                    ("#mean := #sum / #taken;", "IF #taken > 0 THEN #mean := DINT_TO_INT(#sum / #taken); END_IF;", 2)):
                self.assertEqual(times, text.count(old), old)
                text = text.replace(old, new)
            block.write_text(text, encoding="utf-8")
            code, said = run("test", copy, *sorted((copy / "tests").glob("*.txt")))
            self.assertEqual(0, code, said)


if __name__ == "__main__":
    unittest.main()
