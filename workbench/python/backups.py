"""Copies of a TIA project before it is written to, without one for every save.

A backup is reused while it is younger than FRESH and nothing but this tool has saved the project
since; one made for a save that never happened is removed; at most KEEP of those made here stay.
Backups this module did not make are left alone.
"""
import contextlib
import hashlib
import json
import shutil
import time
from pathlib import Path

from webmon.cache import signature

BACKUPS = Path(__file__).resolve().parent.parent / "backups"
KEEP = 2  # a fallback to the last good state: the files under version control are the source
FRESH = 30 * 60


class Guard:
    saving = saved = False  # set "saving" before the save and "saved" after it


def _copy(project, folder, stamp):
    name = f"{project.stem}-{stamp}"
    # past the highest number of this second: a pruned name must not come back
    numbers = []
    for d in folder.glob(name + "*"):
        rest = d.name[len(name):]
        if rest == "":
            numbers.append(1)
        elif rest[0] == "-" and rest[1:].isdigit():
            numbers.append(int(rest[1:]))
    target = folder / (f"{name}-{max(numbers) + 1}" if numbers else name)
    shutil.copytree(project.parent, target, ignore=shutil.ignore_patterns("Logs", "tmp"))
    return target


@contextlib.contextmanager
def on_the_pc(tia, project, say):
    """Through the bridge the project is on the TIA PC: the bridge decides there (a new TIA archive, or the
    last one if the project has not changed since), and keeps at most two per project."""
    say("Backing up the project on the TIA PC…")
    found = tia.backup(project)
    say(f"Backup on the TIA PC: backups\\{found['backup']}" + ("" if found.get("made") else " (still current)")
        + (f"; removed {len(found['removed'])} older" if found.get("removed") else ""))
    yield Guard()


@contextlib.contextmanager
def before(project, say, folder=None):
    """Around a change of the project: makes sure a backup covers it. Yields a Guard."""
    project, folder = Path(project).resolve(), Path(folder or BACKUPS)
    folder.mkdir(parents=True, exist_ok=True)
    record = folder / f"{project.stem}-{hashlib.sha1(str(project).lower().encode()).hexdigest()[:8]}.json"
    try:
        state = json.loads(record.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    made = [m for m in state.get("made", []) if (folder / m).is_dir()]
    covers = (made and time.time() - state.get("time", 0) < FRESH
              and state.get("signature") == json.loads(json.dumps(signature(project))))
    new = None
    if covers:
        say(f"Backup: {folder / made[-1]} (made earlier) still covers this.")
    else:
        say("Backing up the project…")
        new = _copy(project, folder, time.strftime("%Y%m%d-%H%M%S"))
        say(f"Backup: {new}")
    guard = Guard()
    try:
        yield guard
    finally:
        if not guard.saving:
            if new:
                shutil.rmtree(new, ignore_errors=True)
                say("Nothing was saved, so the new backup was removed.")
        else:
            if new:
                made.append(new.name)
                state["time"] = time.time()
            for old in made[:-KEEP]:
                shutil.rmtree(folder / old, ignore_errors=True)
            # a save that broke off leaves no signature: the next change backs up again
            record.write_text(json.dumps({"made": made[-KEEP:], "time": state.get("time", 0),
                                          "signature": signature(project) if guard.saved else None}), encoding="utf-8")
