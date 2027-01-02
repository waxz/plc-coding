"""Web server of the monitor. Run from the python/ folder:

    ..\\.venv\\Scripts\\python -m webmon.server [--project <file.ap21>]

It listens on this PC only, because whoever can reach it can write to the PLC.
"""
import argparse
import json
import os
import socket
import tempfile
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import sclang

from . import editing, game, version
from .cache import ProjectCache, signature
from .layouts import Layouts
from .model import load_export
from .monitor import Monitor
from .scan import interfaces, scan
from .sequence import Runner
from .studio import INTERFACE, Studio
from .tree import export_extras, load_tree

STATIC = Path(__file__).with_name("static")
FILES = {"/": ("index.html", "text/html"), "/style.css": ("style.css", "text/css"),
         "/app.js": ("app.js", "text/javascript"), "/charts.js": ("charts.js", "text/javascript"),
         "/test.js": ("test.js", "text/javascript"), "/game.html": ("game.html", "text/html"),
         "/game.js": ("game.js", "text/javascript"),
         "/editor.js": ("editor.js", "text/javascript"), "/dialogs.js": ("dialogs.js", "text/javascript"),
         "/games.js": ("games.js", "text/javascript"),
         "/sprites.js": ("sprites.js", "text/javascript"),
         "/statuspanel.js": ("statuspanel.js", "text/javascript"),
         "/statuspanel.css": ("statuspanel.css", "text/css"),
         "/devicescanner.js": ("devicescanner.js", "text/javascript"),
         "/devicescanner.css": ("devicescanner.css", "text/css"),
         "/theme.css": ("theme.css", "text/css"),
         "/cpustatus.js": ("cpustatus.js", "text/javascript"),
         "/treeview.js": ("treeview.js", "text/javascript"),
         "/workbench.js": ("workbench.js", "text/javascript"),
         "/quick.js": ("quick.js", "text/javascript"),
         "/scl.js": ("scl.js", "text/javascript"), "/watch.js": ("watch.js", "text/javascript")}
# watch lists (layouts): in the project folder when the editor names one (TIA_WATCH_DIR: its
# tia-source/<PLC>/watch), so they are under version control with the rest; else beside the tools
LAYOUTS = Path(os.environ.get("TIA_WATCH_DIR") or Path(__file__).resolve().parents[2] / "layouts")
CACHE = Path(__file__).resolve().parents[2] / "project_cache"


def export_project(project_file, directory, device=None):
    """Exports data blocks and tag tables of a project with TIA Portal."""
    from tia import session
    with session(project_file) as tia:
        export_open(tia, tia.plc(device), directory)


def project_symbols(details):
    """What the loaded project declares, for the editor's live check."""
    symbols = sclang.Symbols()
    for detail in details.values():
        if detail.get("source") and (detail.get("edit") or {}).get("suffix") != ".awl":
            symbols.add_source(detail["source"])
        for row in detail.get("tags", []):
            symbols.tags[row[0].upper()] = sclang.declared_type(row[1])
            symbols.complete = True
    return symbols


def export_open(tia, plc, directory):
    """The same, for a project that is open already."""
    # check=False: a block that cannot be exported (know-how protected) leaves the others.
    plc.blocks.export(directory / "blocks", with_offsets=True, check=False)
    plc.tags.export(directory / "tags")
    plc.types.export(directory / "types", check=False)
    export_extras(tia, plc, directory)


# Set by the VS Code extension's server: runs its TIA jobs here, on the session the viewer uses.
job_runner, JOB_TOKEN = None, ""


class Jobs:
    def __init__(self, finished=lambda words, result: None):
        self.jobs, self.last, self.finished = {}, 0, finished
        self.stops = {}  # number -> tia.Stop, while it runs

    def start(self, words):
        self.last += 1
        from tia import Stop, Stopped, stoppable
        number = self.last
        job, stop = {"log": [], "done": False}, Stop()
        self.jobs[number], self.stops[number] = job, stop

        def work():
            try:
                with stoppable(stop):
                    result = job_runner(words, job["log"].append)
                if result is None:
                    raise ValueError(f"not a job: {words[0]}")
                job["result"] = result
                self.finished(words, result)
            except Exception as error:
                job["error"] = str(error)
            except Stopped as stopped:
                job["error"], job["stopped"] = str(stopped), True
            self.stops.pop(number, None)
            job["done"] = True

        threading.Thread(target=work, daemon=True).start()
        return {"id": number}

    def stop(self, number):
        """{"stopping": whether it ends before it is through}: not once it saves the project or loads a PLC."""
        stop = self.stops.get(number)
        return {"stopping": bool(stop and stop.ask())}


class App:
    studio_interface = INTERFACE

    def __init__(self, monitor=None, exporter=export_project, layouts=LAYOUTS, studio=None, cache=None):
        self.cache = cache  # None: always export, remember nothing
        self.revision = 0  # goes up with every load, so a page notices even an instant one
        self.studio = studio or Studio()
        self.monitor = monitor or Monitor()
        self.layouts = Layouts(layouts)
        self.runner = Runner(self.monitor)
        self.seat = game.Seat()
        self.exporter = exporter
        self.jobs = Jobs(self.job_finished)
        self.unpushed = (0.0, 0)  # when the files were last looked at, and how many were not pushed
        # verify(project, address) -> report; None: going online is not tied to a version
        self.verify, self.version, self.attempt = None, {"state": "unknown"}, 0
        self.project = {"state": "none", "path": "", "message": "", "skipped": []}
        self.tree = ([], {})
        self.job = editing.Job()
        self.loaded = None  # (project file, device, signature) of what is shown, if it can be saved to
        self.saver = editing.save_into_project

    def job_finished(self, words, result):
        """A job of the extension that changed the project or the PLC ends what was verified."""
        if words[0] == "download" or (words[0] == "push" and result.get("saved")):
            self.stale()

    def version_state(self):
        if self.verify is None:
            return None
        if time.monotonic() - self.unpushed[0] > 3:
            try:
                count = len(version.unpushed(os.environ.get("TIA_ROOT")))
            except (OSError, ValueError):
                count = 0
            self.unpushed = (time.monotonic(), count)
        return {**self.version, "waiting": self.unpushed[1]}

    def connect(self, address, rack, slot, interval):
        self.monitor.connect(address, rack, slot, interval)
        if self.cache:
            self.cache.remember("plcs", address)

    def check_version(self, address, then=None):
        """Compares files, project and PLC in the background; "then" runs only if they are the same."""
        if self.loaded is None or self.project["state"] != "ready":
            raise ValueError("load the .ap2x project first: going online needs it to compare with the PLC")
        source = self.loaded[0]
        self.attempt += 1
        attempt = self.attempt
        self.version = {"state": "checking", "address": address}

        def work():
            try:
                report = self.verify(source, address)
                if report["state"] == "match" and then and attempt == self.attempt:
                    then()
            except Exception as error:
                report = {"state": "error", "address": address, "message": str(error)}
            if attempt == self.attempt:
                self.version = report

        threading.Thread(target=work, daemon=True).start()

    def stale(self):
        """The project or the PLC changed: what was verified holds no longer."""
        self.attempt += 1
        self.version = {"state": "unknown"}
        if self.verify is not None:
            self.monitor.disconnect()

    def tag_conflicts(self, table, rows):
        others, blocks = [], []
        for detail in self.tree[1].values():
            edit = detail.get("edit") or {}
            if edit.get("kind") == "tags" and edit.get("table") != table:
                others += [(edit.get("table"), row[0], row[2]) for row in detail.get("tags", [])]
            elif edit.get("kind") == "source":
                blocks.append(detail["title"].split(" [")[0])
        return editing.tag_conflicts(rows, table, others, blocks)

    def save(self, change):
        """Starts writing an edit into the loaded project."""
        if change.get("kind") == "tags" and change.get("force"):  # a later row of a name replaces the earlier
            change = {**change, "rows": editing.replaced(change.get("rows") or [])}
        editing.check(change)
        if change.get("kind") == "tags":
            found = self.tag_conflicts(change.get("table"), change["rows"])
            stop = [f for f in found if f["severity"] == "error" and not (f["overwrite"] and change.get("force"))]
            if stop:
                raise ValueError("\n".join(f"Row {f['row'] + 1}: {f['message']}" for f in stop))
        if self.loaded is None or self.project["state"] != "ready":
            raise ValueError("load a .ap2x project first: an export folder cannot be saved to")
        source, device, seen = self.loaded
        if change.get("dry"):  # only asking TIA: nothing to protect, nothing to read again
            return self.job.start(lambda log: self.saver(source, device, change, None, log, None))
        if signature(source) != seen:
            raise ValueError("the project was saved since it was loaded: load it again first, so that nothing is overwritten")

        def work(log):
            with tempfile.TemporaryDirectory() as directory:
                self.saver(source, device, change, Path(directory), log, export_open)
                self.stale()
                if self.cache:
                    self.cache.store(source, device, directory, signature(source))
                self._show(source, device, load_export(directory), load_tree(directory), None)

        return self.job.start(work)

    def _show(self, source, device, loaded, tree, exported):
        self.monitor.set_project(loaded.variables)
        self.tree = tree
        self.loaded = None if source.is_dir() else (source, device, signature(source))
        self.revision += 1
        self.project.update(state="ready", path=str(source), skipped=loaded.skipped, exported=exported, message="")

    def load(self, path, device=None, fresh=False):
        """Starts loading a .ap2x project, or a folder holding an earlier export."""
        source = Path(path.strip().strip('"'))
        remote = bool(os.environ.get("PLC_BRIDGE_URL", "").strip())  # then a path on the bridge's PC
        if not remote and not source.exists():
            raise ValueError(f"{source} does not exist")
        if self.project["state"] == "loading":
            raise ValueError("a project is already loading")
        self.project = {"state": "loading", "path": str(source), "message": "", "skipped": []}
        self.revision += 1
        thread = threading.Thread(target=self._load, args=(source, device, fresh), daemon=True)
        thread.start()
        return thread

    def _load(self, source, device, fresh):
        try:
            exported = None  # when the export used was made, if it is an earlier one
            # through the bridge the project file is not here, so its saves cannot be seen: no cache then
            remote = bool(os.environ.get("PLC_BRIDGE_URL", "").strip())
            found = self.cache.lookup(source, device) if self.cache and not (fresh or remote or source.is_dir()) else None
            if source.is_dir():
                loaded, tree = load_export(source), load_tree(source)
            elif found:
                loaded, tree, exported = load_export(found[0]), load_tree(found[0]), found[1]
            else:
                before = signature(source)
                with tempfile.TemporaryDirectory() as directory:
                    self.exporter(source, Path(directory), device)
                    loaded, tree = load_export(directory), load_tree(directory)
                    if self.cache:
                        self.cache.store(source, device, directory, before)
            if self.cache:
                self.cache.remember("projects", str(source))
            self._show(source, device, loaded, tree, exported)
        except Exception as error:
            self.project.update(state="failed", message=str(error))

    def get(self, path, query):
        if path == "/api/job":
            return self.jobs.jobs.get(int(query.get("id", ["0"])[0]))
        if path == "/api/session":
            import tia
            return {"held": tia.shared.held if tia.shared else None}
        if path == "/api/project":
            return dict(self.project, variables=[v.as_dict() for v in self.monitor.variables.values()])
        if path == "/api/state":
            self.monitor.seen()
            return dict(self.monitor.state(int(query.get("since", ["0"])[0])), project=self.project["state"],
                        revision=self.revision, version=self.version_state(),
                        test=self.runner.state())
        if path == "/api/edit/status":
            return self.job.status()
        if path == "/api/tree":
            return {"nodes": self.tree[0]}
        if path == "/api/object":
            found = self.tree[1].get(query.get("id", [""])[0])
            if found is None:
                raise ValueError("that object is not in the loaded project")
            return dict(found, editable=self.loaded is not None)
        if path == "/api/cpu":
            return (self.studio.monitor if query.get("who", [""])[0] == "game" else self.monitor).cpu()
        if path == "/api/recent":
            return self.cache.recent() if self.cache else {"projects": [], "plcs": []}
        if path == "/api/interfaces":
            return interfaces()
        if path == "/api/game":
            return game.state(self.studio.monitor, query.get("game", ["rally"])[0])
        if path == "/api/game/status":
            return self.studio.status()
        if path == "/api/game/code":
            return self.studio.source(query.get("file", ["Rally.scl"])[0])
        if path == "/api/layouts":
            return {"names": self.layouts.names()}
        if path == "/api/layout":
            return self.layouts.load(query.get("name", [""])[0])
        return None

    def post(self, path, body):
        monitor = self.monitor
        if path == "/api/load":
            self.load(body["path"], body.get("device") or None, bool(body.get("fresh")))
        elif path == "/api/release":
            import tia
            if tia.shared:
                tia.shared.release()  # waits for the job that is running
        elif path == "/api/edit":
            self.save(body)
        elif path == "/api/check":
            text = body.get("text")
            if not isinstance(text, str) or len(text) > editing.MAX_SOURCE:
                raise ValueError("no text to check")
            return {"diagnostics": sclang.analyse(text, project_symbols(self.tree[1]))}
        elif path == "/api/scan":
            return scan(body["interface"])
        elif path == "/api/connect":
            where = (body["address"], int(body.get("rack", 0)), int(body.get("slot", 1)), float(body.get("interval", 0.2)))
            if self.verify is None:
                self.connect(*where)
            else:
                self.check_version(body["address"], lambda: self.connect(*where))
        elif path == "/api/version":
            if self.verify is None:
                raise ValueError("this monitor does not check versions")
            self.check_version(body["address"])
        elif path == "/api/check-tags":
            return {"conflicts": self.tag_conflicts(body.get("table"), body.get("rows") or [])}
        elif path == "/api/disconnect":
            self.attempt += 1  # a check still running must not connect afterwards
            monitor.disconnect()
        elif path == "/api/watch":
            monitor.watch(body["names"])
        elif path == "/api/write":
            return monitor.write(body["name"], body["value"])
        elif path == "/api/game":
            return self.seat.control(self.studio.monitor, body)
        elif path == "/api/game/code":
            self.studio.save(body["file"], body["text"])
        elif path == "/api/game/reset":
            self.studio.reset(body["file"])
        elif path == "/api/game/load":
            self.studio.start(body["address"], body.get("interface") or self.studio_interface,
                              body.get("trust_plc", False), body.get("download", True))
        elif path == "/api/game/connect":
            self.studio.connect(body["address"])
        elif path == "/api/force":
            monitor.force(body["name"], body.get("value"))
        elif path == "/api/layout":
            self.layouts.save(body["name"], body["layout"])
        elif path == "/api/layout/delete":
            self.layouts.delete(body["name"])
        elif path == "/api/test/run":
            self.runner.start(body["script"])
        elif path == "/api/test/stop":
            self.runner.stop()
        else:
            return None
        return {}


class Server(ThreadingHTTPServer):
    # On Windows "reuse address" lets a second server share a port that is in use, and the older
    # one keeps answering: a stale server with another project loaded. Ask for the port alone.
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def make_server(app, port):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, status, body, content_type="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _local(self):
            # A page of another site must not reach the PLC through the browser (DNS rebinding).
            port = self.server.server_address[1]
            return self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")

        def do_GET(self):
            url = urlsplit(self.path)
            if not self._local():
                return self._send(403, {"error": "forbidden"})
            if url.path in FILES:
                name, content_type = FILES[url.path]
                return self._send(200, (STATIC / name).read_bytes(), content_type + "; charset=utf-8")
            try:
                reply = app.get(url.path, parse_qs(url.query))
            except Exception as error:
                return self._send(400, {"error": str(error)})
            self._send(404 if reply is None else 200, {"error": "not found"} if reply is None else reply)

        def do_POST(self):
            # Requiring JSON means another site's page needs a CORS preflight, which is never granted.
            if not self._local() or self.headers.get("Content-Type") != "application/json":
                return self._send(403, {"error": "forbidden"})
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                if self.path in ("/api/job", "/api/job/stop"):  # only whoever started this server knows the token
                    if not (job_runner and JOB_TOKEN and self.headers.get("X-Job-Token") == JOB_TOKEN):
                        return self._send(403, {"error": "forbidden"})
                    if self.path == "/api/job/stop":
                        return self._send(200, app.jobs.stop(int(body["id"])))
                    return self._send(200, app.jobs.start([str(word) for word in body["args"]]))
                reply = app.post(self.path, body)
            except Exception as error:
                return self._send(400, {"error": str(error)})
            self._send(404 if reply is None else 200, {"error": "not found"} if reply is None else reply)

    return Server(("127.0.0.1", port), Handler)


def main():
    parser = argparse.ArgumentParser(description="S7 monitor in the browser")
    parser.add_argument("--project", help=".ap21 file or export folder to load at the start")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true", help="open the page in the default browser")
    args = parser.parse_args()
    app = App(cache=ProjectCache(CACHE))
    app.verify = version.verify  # going online only with a PLC that runs what the files say
    if args.project:
        app.load(args.project)
    try:
        server = make_server(app, args.port)
    except OSError:
        raise SystemExit(f"Port {args.port} is in use, probably by a monitor that is still running. "
                         "Stop it, or choose another with --port.")
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print("Monitor on", url, flush=True)
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.monitor.disconnect()
        app.studio.monitor.disconnect()


if __name__ == "__main__":
    main()
