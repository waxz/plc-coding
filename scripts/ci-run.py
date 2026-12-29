#!/usr/bin/env python3
"""Runs a command, and shows on GitHub's page of the run what failed: python scripts/ci-run.py <command> [arguments]

The whole output stays in the log. Of a Python unittest each failure becomes an annotation of its own (at most 10 are
shown for a step), of anything else the end of the output.
"""
import re
import subprocess
import sys

run = subprocess.Popen(sys.argv[1:], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
said = []
for line in run.stdout:
    text = line.decode("utf-8", "replace").rstrip()
    said.append(text)
    print(text, flush=True)
if run.wait():
    text = "\n".join(said)
    failed = [part for part in re.split(r"\n={60,}\n", text)[1:] if part.startswith(("FAIL:", "ERROR:"))]
    if len(failed) > 9:  # the names of all, and whole the first of each kind
        kinds = {}
        for part in failed:
            kinds.setdefault(re.split(r"\n-{60,}\nRan ", part)[0].strip().rsplit("\n", 1)[-1], part)
        failed = ["\n".join(part.split("\n", 1)[0] for part in failed)] + list(kinds.values())[:8]
    for part in failed or [text[-2500:]]:
        part = part if len(part) < 2600 else part[:600] + "\n…\n" + part[-1900:]
        print("::error title=Failed::" + part.replace("%", "%25").replace("\r", "").replace("\n", "%0A"))
sys.exit(1 if run.returncode else 0)
