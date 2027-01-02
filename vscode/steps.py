"""What the build and install scripts in scripts/ say while they work: on the screen as each step begins, and in a log file. A command
that hangs is seen (it is said every while how long it has run) and ended, with everything it started."""
import os
import signal
import subprocess
import tempfile
import time
from pathlib import Path

LOGS = Path(__file__).resolve().parents[1] / "dist"
log_file = None  # set by log_to()


def log_to(name):
    global log_file
    LOGS.mkdir(exist_ok=True)
    log_file = LOGS / name
    log_file.write_text("", encoding="utf-8")
    return log_file


def note(text):
    """Into the log only."""
    if log_file:
        with open(log_file, "a", encoding="utf-8") as out:
            out.write(f"{time.strftime('%H:%M:%S')}  {text}\n")


def say(text):
    print(text, flush=True)
    note(text)


def _end(child):
    """The command and what it started: on Windows a .cmd's children live on without this."""
    if child.poll() is None:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(child.pid), "/T", "/F"], capture_output=True)
        else:
            os.killpg(child.pid, signal.SIGKILL)
        child.wait(30)


def run(command, what, timeout=600, done_when=None, every=15):
    """(exit code, output). The code is None when it was ended after `timeout` seconds; 0 when the output had
    `done_when` in it and the command did not end by itself soon after."""
    note(f"$ {' '.join(map(str, command))}")
    began, told, seen = time.monotonic(), 0, None
    with tempfile.TemporaryFile() as out:  # a file, not a pipe: waiting never depends on who still holds it
        child = subprocess.Popen([str(c) for c in command], stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                                 start_new_session=os.name != "nt")

        def output():
            where = out.tell()
            out.seek(0)
            text = out.read().decode("utf-8", "replace")
            out.seek(where)
            return text

        try:
            code = None
            while True:
                code = child.poll()
                spent = time.monotonic() - began
                if code is not None:
                    break
                if done_when and seen is None and done_when in output():
                    seen = spent
                if seen is not None and spent - seen > 10:
                    code = 0
                    say(f"  {what}: done; the command stayed, so it is ended")
                    break
                if spent > timeout:
                    say(f"  {what}: still not done after {timeout} s: ended")
                    break
                if spent - told >= every:
                    told = spent
                    say(f"  ... {what}, {spent:.0f} s")
                time.sleep(0.3)
        finally:
            _end(child)  # also on Ctrl+C
        text = output()
    for line in text.splitlines():
        note(f"  | {line}")
    note(f"  exit {code}, {time.monotonic() - began:.1f} s")
    return code, text
