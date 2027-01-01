"""The VS Code extension's tools for any AI program: an MCP server on stdin and stdout that passes each message to
the extension in the open editor window (vscode/mcp.js), over HTTP on 127.0.0.1. Standard library only.

    python editor_mcp.py [--folder PROJECT]

The editor writes its address and token to ~/.config/plc-coding/editors/<process>.json, readable by this user only.
With several windows open, --folder (or the folder this is started in) says which one. The window is looked up
for every message, so the editor may be restarted in between.
"""
import argparse
import json
import os
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path


def notes_folder():
    """Where the editor leaves its notes: as noted() in vscode/mcp.js, also when PLC_CODING_CREDENTIALS puts the bridge's
    token elsewhere."""
    base = os.environ.get("XDG_CONFIG_HOME") or (os.environ.get("APPDATA") if os.name == "nt" else None) or Path.home() / ".config"
    return Path(base) / "plc-coding" / "editors"


def windows(folder=None):
    """[{url, token, folder}] of the editor windows that left a note."""
    found = []
    for file in sorted(Path(folder or notes_folder()).glob("*.json")):
        try:
            said = json.loads(file.read_text(encoding="utf-8"))
            if str(said["url"]).startswith("http://127.0.0.1:"):
                found.append({"url": said["url"], "token": str(said["token"]), "folder": said.get("folder") or ""})
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return found


def choose(found, folder, exact):
    """The windows to try, the best first. A folder that was asked for is the only one that will do."""
    def fits(window):
        if not window["folder"]:
            return 0
        mine, its = (os.path.normcase(os.path.realpath(p)) for p in (folder, window["folder"]))
        if mine == its:
            return 3
        try:
            common = os.path.commonpath([mine, its])
        except ValueError:  # other drives
            return 0
        return 2 if common == its else 1 if common == mine else 0

    fitting = [w for w in sorted(found, key=fits, reverse=True) if fits(w)]
    if exact or fitting:
        return fitting
    return found if len(found) == 1 else []


def ask(window, message):
    """The answer to one message, or None for a notification."""
    request = urllib.request.Request(window["url"], json.dumps(message).encode("utf-8"), {
        "Content-Type": "application/json", "Accept": "application/json, text/event-stream",
        "Authorization": f"Bearer {window['token']}"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never through a proxy
    with opener.open(request, timeout=120) as response:  # a working tool is heard from every 15 s
        if response.status == 202:
            return None
        if "event-stream" not in response.headers.get("Content-Type", ""):
            return json.loads(response.read())
        for line in response:
            if line.startswith(b"data: "):
                return json.loads(line[6:])
    raise OSError("the editor ended the answer")


def relay(message, folder, exact, notes=None):
    found = choose(windows(notes), folder, exact)
    why = "no editor window with the PLC Proof extension has this project open"
    for window in found:
        try:
            return ask(window, message)
        except urllib.error.HTTPError as error:
            why = f"the editor refused the request ({error.code})"
        except urllib.error.URLError as error:  # not sent: a window that is gone, so the next may do
            why = f"the editor window does not answer: {error.reason}"
        except (OSError, ValueError) as error:  # it was sent, so a tool may have run: not again elsewhere
            why = f"the connection to the editor was lost: {error}"
            break
    if "id" not in message:
        return None
    return {"jsonrpc": "2.0", "id": message["id"], "error": {"code": -32000, "message": f"{why}. Open the project in VS Code first."}}


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--folder", help="the project folder the editor has open")
    arguments = parser.parse_args(argv)
    folder = arguments.folder or os.getcwd()
    writing = threading.Lock()

    def one(message):
        reply = relay(message, folder, bool(arguments.folder))
        if reply is not None:
            with writing:
                sys.stdout.buffer.write(json.dumps(reply).encode("utf-8") + b"\n")  # ASCII, one line
                sys.stdout.buffer.flush()

    jobs = []
    for line in sys.stdin.buffer:
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if isinstance(message, dict):
            jobs = [job for job in jobs if job.is_alive()]
            jobs.append(threading.Thread(target=one, args=(message,), daemon=True))
            jobs[-1].start()
    for job in jobs:
        job.join()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
