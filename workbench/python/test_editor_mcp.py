"""The relay between other AI programs and the editor's MCP server (editor_mcp.py), against a stand-in for the editor."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import editor_mcp


class Editor(BaseHTTPRequestHandler):
    def do_POST(self):
        message = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.heard.append(message)
        if self.headers["Authorization"] != "Bearer right":
            self.send_response(401)
            return self.end_headers()
        if "id" not in message:
            self.send_response(202)
            return self.end_headers()
        reply = json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": {"from": self.server.server_port}})
        stream = message["method"] == "tools/call"
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream" if stream else "application/json")
        self.end_headers()
        self.wfile.write((f": working\n\nevent: message\ndata: {reply}\n\n" if stream else reply).encode())

    def log_message(self, *_):
        pass


class RelayTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.notes = self.base / "plc-coding" / "editors"
        self.notes.mkdir(parents=True)
        self.count = 0

    def editor(self, project, token="right"):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Editor)
        server.heard = []
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.note(server.server_port, project, token)
        return server

    def note(self, port, project, token="right"):
        (self.base / project).mkdir(parents=True, exist_ok=True)
        self.count += 1
        (self.notes / f"{self.count}.json").write_text(json.dumps(
            {"url": f"http://127.0.0.1:{port}/tia", "token": token, "folder": str(self.base / project)}))

    def ask(self, project, exact=False, **message):
        return editor_mcp.relay({"jsonrpc": "2.0", "id": 1, "method": "ping", **message}, str(self.base / project), exact, self.notes)

    def test_the_window_with_the_project_answers(self):
        one, two = self.editor("one"), self.editor("two")
        self.assertEqual(self.ask("one")["result"]["from"], one.server_port)
        self.assertEqual(self.ask("two/src")["result"]["from"], two.server_port)
        self.assertIn("error", self.ask("three"))  # two windows, neither fits: no guess

    def test_an_only_window_answers_unless_a_folder_was_asked_for(self):
        self.editor("one")
        self.assertIn("result", self.ask("elsewhere"))
        self.assertIn("error", self.ask("elsewhere", exact=True))

    def test_a_window_that_is_gone_is_passed_over(self):
        gone = ThreadingHTTPServer(("127.0.0.1", 0), Editor)
        port = gone.server_port
        gone.server_close()
        self.note(port, "one")
        there = self.editor("one")
        self.assertEqual(self.ask("one")["result"]["from"], there.server_port)

    def test_refused_and_absent_are_said(self):
        self.assertIn("no editor window", self.ask("one")["error"]["message"])
        self.editor("one", token="wrong")
        self.assertIn("401", self.ask("one")["error"]["message"])

    def test_notes_that_are_not_ours_are_ignored(self):
        (self.notes / "8.json").write_text("{broken")
        (self.notes / "9.json").write_text(json.dumps({"url": "http://example.com/tia", "token": "x", "folder": "/"}))
        self.assertEqual(editor_mcp.windows(self.notes), [])

    def test_lines_in_and_out(self):
        self.editor("one")
        lines = [{"jsonrpc": "2.0", "method": "notifications/initialized"}, {"jsonrpc": "2.0", "id": 7, "method": "tools/call"}]
        done = subprocess.run([sys.executable, editor_mcp.__file__, "--folder", str(self.base / "one")], capture_output=True, timeout=30,
                              input="".join(json.dumps(line) + "\n" for line in lines).encode(),
                              env=dict(os.environ) | {"PLC_CODING_CREDENTIALS": str(self.base / "elsewhere" / "credentials.json"), "XDG_CONFIG_HOME": str(self.base)})
        self.assertEqual([json.loads(line)["id"] for line in done.stdout.splitlines()], [7])


if __name__ == "__main__":
    unittest.main()
