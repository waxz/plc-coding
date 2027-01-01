"""bridge.kept: connections that stay open to a bridge behind a tunnel, and answers compressed for the way.

    python -m unittest test_kept
"""
import json
import secrets
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from bridge import kept
from bridge.client import HttpTia
from bridge.server import Bridge, make_server
from tia import TiaError


class Edge(BaseHTTPRequestHandler):
    """Answers as Cloudflare does: the connection stays open."""
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True

    def setup(self):
        super().setup()
        self.server.connections.append(self)

    def log_message(self, *_):
        pass

    def do(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.server.asked.append((self.command, self.path))
        if self.server.lose:  # the connection ends without an answer
            self.server.lose -= 1
            self.close_connection = True
            return
        status, body = self.server.answer
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = do


class KeptTests(unittest.TestCase):
    def setUp(self):
        self.edge = ThreadingHTTPServer(("127.0.0.1", 0), Edge)
        self.edge.connections, self.edge.asked, self.edge.lose = [], [], 0
        self.edge.answer = (200, json.dumps({"id": "1", "state": "done", "reply": {"data": {"values": {"a": 1}, "errors": {}}}}).encode())
        threading.Thread(target=self.edge.serve_forever, daemon=True).start()
        with mock.patch("bridge.kept.possible", return_value=True):
            self.tia = HttpTia(f"http://127.0.0.1:{self.edge.server_address[1]}", token="t", lease=False)

    def tearDown(self):
        self.tia.close()
        self.edge.shutdown()
        self.edge.server_close()

    def read(self):
        return self.tia._job("/v1/plc/read", {"id": "1", "tags": ["a"]})

    def test_values_are_read_over_one_connection(self):
        for _ in range(5):
            self.assertEqual({"a": 1}, self.read()["values"])
        self.assertEqual((1, 5), (len(self.edge.connections), len(self.edge.asked)))

    def test_requests_at_the_same_time_have_a_connection_each(self):
        threads = [threading.Thread(target=self.read) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(8, len(self.edge.asked))

    def test_a_read_that_was_lost_is_asked_again(self):
        self.read()
        self.edge.lose = 1
        self.assertEqual({"a": 1}, self.read()["values"])
        self.assertEqual((2, 3), (len(self.edge.connections), len(self.edge.asked)))

    def test_a_write_is_sent_once_on_a_connection_of_its_own(self):
        self.read()
        self.edge.lose = 1
        with self.assertRaises(TiaError) as raised:
            self.tia._job("/v1/plc/write", {"id": "1", "values": {"a": 2}})
        self.assertIn("not reachable", str(raised.exception))
        self.assertEqual(1, self.edge.asked.count(("POST", "/v1/plc/write")))
        self.assertEqual(2, len(self.edge.connections))

    def test_an_old_connection_is_not_used(self):
        self.read()
        with mock.patch("bridge.kept.IDLE", 0):
            self.read()
        self.assertEqual(2, len(self.edge.connections))

    def test_what_is_not_the_bridge_is_said(self):
        for answer, code, said in (((302, b"<html>"), 1, "Cloudflare Access"), ((200, b"<html>"), 1, "Cloudflare Access"),
                                   ((403, b"<html>"), 2, "HTTP 403"), ((409, b'{"error": "take the lease first"}'), 2, "take the lease first")):
            self.edge.answer = answer
            with self.assertRaises(TiaError) as raised:
                self.tia._call("GET", "/v1/projects")
            self.assertIn(said, str(raised.exception))
            self.assertEqual(code, raised.exception.code)

    def test_where_connections_are_kept(self):
        with mock.patch("urllib.request.getproxies", return_value={}):
            self.assertTrue(kept.possible("https://tia-pc.example.com"))
            for here in ("http://127.0.0.1:8765", "http://localhost:8765"):
                self.assertFalse(kept.possible(here))
        with mock.patch("urllib.request.getproxies", return_value={"https": "http://proxy:3128"}), \
                mock.patch("urllib.request.proxy_bypass", return_value=False):
            self.assertFalse(kept.possible("https://tia-pc.example.com"))


class CompressedTests(unittest.TestCase):
    def test_a_large_answer_is_compressed_for_who_asks_for_it(self):
        token = secrets.token_urlsafe(32)
        bridge = Bridge(lambda: None, token)
        bridge.projects = lambda: ["a project"] * many
        server = make_server(bridge, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            for many, packed in ((1, False), (5000, True)):
                with mock.patch("bridge.kept.plain", side_effect=lambda body, headers: seen.append((body, headers)) or plain(body, headers)), \
                        mock.patch("bridge.kept.possible", return_value=True):
                    seen, plain = [], unpatched
                    tia = HttpTia(url, token=token, lease=False)
                    self.assertEqual(["a project"] * many, tia.projects())
                body, headers = seen[0]
                self.assertEqual("gzip" if packed else None, headers.get("Content-Encoding"))
                self.assertEqual(packed, len(body) < 1000 and many > 1)
                near = HttpTia(url, token=token, lease=False)  # on this machine: as it is
                self.assertIsNone(near._kept)
                self.assertEqual(["a project"] * many, near.projects())
        finally:
            server.shutdown()
            server.server_close()
            bridge.close()


unpatched = kept.plain

if __name__ == "__main__":
    unittest.main()
