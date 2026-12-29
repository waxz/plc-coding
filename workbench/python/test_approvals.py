"""Confirmations for a real PLC answered from the editor: the modes (off, totp, open), the authenticator code,
the race with the PC's window, and the editor's monitor (status and approvals) end to end.

    python -m unittest test_approvals
"""
import json
import os
import queue
import secrets
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from bridge import totp
from bridge.client import HttpTia
from bridge.plc import ApprovalBoard, Denied, PlcService, Targets
from bridge.server import Bridge, make_server, tia_starter
from tia import TiaError

FAKE = str(Path(__file__).with_name("fake_serve.py"))
SIM = [{"name": "sim1", "state": "Run", "addresses": ["192.168.0.1"]}]
REQUEST = {"action": "write", "address": "192.168.0.50", "command": "opcua write: x 0 -> 1"}


def ask_in_background(board, request=REQUEST, timeout=5):
    outcome = {}

    def run():
        try:
            outcome["decision"] = board.ask(request, timeout)
        except Denied as error:
            outcome["denied"] = str(error)
    thread = threading.Thread(target=run)
    thread.start()
    for _ in range(200):
        if board.pending:
            break
        time.sleep(0.01)
    return thread, outcome


class BoardTests(unittest.TestCase):
    def setUp(self):
        self.secret = totp.new_secret()
        self.logged = []

    def board(self, mode, desktop=None):
        return ApprovalBoard(desktop, mode, self.secret if mode == "totp" else None, log=self.logged.append)

    def test_totp_allows_with_the_phones_code_only(self):
        board = self.board("totp")
        thread, outcome = ask_in_background(board)
        key = board.open_requests()[0]["id"]
        self.assertTrue(board.open_requests()[0]["needs_code"])
        with self.assertRaises(PermissionError):
            board.answer(key, True, code="000000" if totp.code(self.secret) != "000000" else "111111")
        with self.assertRaises(PermissionError):
            board.answer(key, True)  # no code at all
        board.answer(key, True, code=totp.code(self.secret))
        thread.join()
        self.assertTrue(outcome["decision"]["allow"])
        self.assertTrue(any("ALLOWED in the editor" in line for line in self.logged))

    def test_a_code_is_used_once(self):
        board = self.board("totp")
        code = totp.code(self.secret)
        thread, _ = ask_in_background(board)
        board.answer(board.open_requests()[0]["id"], True, code=code)
        thread.join()
        thread, outcome = ask_in_background(board)
        with self.assertRaises(PermissionError):
            board.answer(board.open_requests()[0]["id"], True, code=code)
        board.answer(board.open_requests()[0]["id"], False)
        thread.join()
        self.assertIn("denied", outcome)

    def test_wrong_codes_lock_approval_from_the_editor(self):
        board = self.board("totp")
        thread, outcome = ask_in_background(board, timeout=3)
        key = board.open_requests()[0]["id"]
        wrong = "000000" if totp.code(self.secret) != "000000" else "111111"
        for _ in range(ApprovalBoard.MAX_WRONG):
            with self.assertRaises(PermissionError):
                board.answer(key, True, code=wrong)
        with self.assertRaises(PermissionError) as raised:
            board.answer(key, True, code=totp.code(self.secret))  # even the right one, while locked
        self.assertIn("locked", str(raised.exception))
        board.answer(key, False)  # denying always works
        thread.join()
        self.assertIn("denied", outcome)

    def test_open_mode_needs_no_code_and_off_mode_takes_no_answer(self):
        board = self.board("open")
        thread, outcome = ask_in_background(board)
        self.assertFalse(board.open_requests()[0]["needs_code"])
        board.answer(board.open_requests()[0]["id"], True)
        thread.join()
        self.assertTrue(outcome["decision"]["allow"])
        off = self.board("off")
        thread, outcome = ask_in_background(off, timeout=0.3)
        self.assertEqual([], off.open_requests())
        with self.assertRaises(PermissionError):
            off.answer(next(iter(off.pending)), True)
        thread.join()
        self.assertIn("denied", outcome)

    def test_the_editor_answering_closes_the_pcs_window(self):
        closed = threading.Event()

        class Window:  # stands in for DesktopApprover: open until answered elsewhere
            def ask(self, request, timeout, answered):
                while not answered():
                    time.sleep(0.01)
                closed.set()
                raise Denied("closed: answered elsewhere")

        board = self.board("open", desktop=Window())
        thread, outcome = ask_in_background(board)
        board.answer(board.open_requests()[0]["id"], True)
        thread.join()
        self.assertTrue(closed.wait(2))
        self.assertTrue(outcome["decision"]["allow"])  # the window's closing did not undo the answer


class MonitorTests(unittest.TestCase):
    """The editor's monitor process against a bridge whose PLC writes need a person (totp)."""

    def setUp(self):
        self.here = Path(tempfile.mkdtemp())
        self.secret = totp.new_secret()
        self.token = secrets.token_urlsafe(32)
        self.board = ApprovalBoard(None, "totp", self.secret, log=lambda text: None)

        class Link:
            values = {}

            def read(self, tags):
                return {t: self.values.get(t, 0) for t in tags}

            def write(self, values):
                self.values.update(values)

            def close(self):
                pass

        self.link = Link()
        self.service = PlcService(Targets(lambda: SIM, loopback_isolated=lambda a: True, route=lambda a: "Loopback"),
                                  self.board, opener=lambda p, a, o: self.link, confirm="real")
        self.bridge = Bridge(tia_starter(None, str(self.here / "windows"), command=[sys.executable, FAKE]),
                             self.token, plc=self.service)
        self.server = make_server(self.bridge, port=0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.saved = {k: os.environ.get(k) for k in ("PLC_BRIDGE_URL", "PLC_BRIDGE_TOKEN", "PLC_CODING_CREDENTIALS")}
        os.environ.update(PLC_BRIDGE_URL=self.url, PLC_BRIDGE_TOKEN=self.token,
                          PLC_CODING_CREDENTIALS=str(self.here / "cfg" / "credentials.json"))

    def tearDown(self):
        for k, v in self.saved.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v
        self.server.shutdown()
        self.server.server_close()
        self.bridge.close()
        shutil.rmtree(self.here)

    def test_state_and_a_confirmation_from_the_editor(self):
        import vscode_bridge
        lines, messages, stop = queue.Queue(), queue.Queue(), threading.Event()
        monitor = threading.Thread(target=vscode_bridge.monitor, args=("192.168.0.1",),
                                   kwargs={"every": 0.1, "stop": stop, "read": lines.get, "write": messages.put})
        monitor.start()
        try:
            state = self.wait_for(messages, "state")
            self.assertEqual({"address": "192.168.0.1", "kind": "plcsim", "confirm": False, "state": "RUN", "instance": "sim1"}, state)
            # a write to a real PLC, from another process of the editor: it waits for a person
            outcome = {}

            def write():
                with HttpTia(self.url, token=self.token) as tia:
                    with tia.connect_plc("opcua", "192.168.0.50") as plc:
                        try:
                            outcome["written"] = plc.write({'"Cmd".setpoint': 601})
                        except TiaError as error:
                            outcome["error"] = str(error)
            writer = threading.Thread(target=write)
            writer.start()
            approval = self.wait_for(messages, "approval")
            self.assertTrue(approval["needs_code"])
            self.assertIn('"Cmd".setpoint: 0 -> 601', approval["request"]["command"])
            lines.put(json.dumps({"answer": {"id": approval["id"], "allow": True, "code": "12"}}) + "\n")
            self.assertIn("wrong", self.wait_for(messages, "error"))
            lines.put(json.dumps({"answer": {"id": approval["id"], "allow": True, "code": totp.code(self.secret)}}) + "\n")
            self.assertEqual("allowed", self.wait_for(messages, "answered")["decided"])
            writer.join(10)
            self.assertIn("written", outcome)
            self.assertEqual(601, self.link.values['"Cmd".setpoint'])
            self.assertEqual({"id": approval["id"], "allowed": True}, {k: v for k, v in self.wait_for(messages, "gone").items() if k != "by"})
            # one that is answered at the TIA PC: the editor hears that it no longer waits, and how it ended
            waiting = threading.Thread(target=write)
            waiting.start()
            second = self.wait_for(messages, "approval")
            self.board._decide(self.board.pending[second["id"]], None, "the PC")
            self.assertEqual({"id": second["id"], "allowed": False, "by": "the PC"}, self.wait_for(messages, "gone"))
            waiting.join(10)
        finally:
            stop.set()
            lines.put("")
            monitor.join(30)

    @staticmethod
    def wait_for(messages, key, seconds=15):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            try:
                message = messages.get(timeout=0.5)
            except queue.Empty:
                continue
            if key in message:
                return message[key]
        raise AssertionError(f"no {key} within {seconds} s")


class WindowProcessTests(unittest.TestCase):
    """DesktopApprover runs its window in a process of its own: Tk never lives in the bridge's process
    (a Tk object freed in the wrong thread once aborted the whole bridge)."""

    def approver(self, code):
        import sys
        from bridge.plc import DesktopApprover
        return DesktopApprover([sys.executable, "-c", code])

    def test_allow_comes_back_from_the_window(self):
        code = "import json,sys; asked=json.loads(sys.stdin.readline()); print(json.dumps({'allow': asked['request']['address'] == '10.0.0.1'}))"
        self.assertTrue(self.approver(code).ask({"address": "10.0.0.1"}, timeout=10)["allow"])

    def test_deny_and_a_closed_window_deny(self):
        from bridge.plc import Denied
        for code in ("print('{\"allow\": false}')", "pass"):
            with self.assertRaises(Denied):
                self.approver(code).ask({"address": "x"}, timeout=10)

    def test_an_answer_elsewhere_closes_the_window(self):
        import time
        from bridge.plc import Denied
        started = time.monotonic()
        with self.assertRaises(Denied):
            self.approver("import time; time.sleep(30)").ask({"address": "x"}, timeout=60,
                                                              answered=lambda: time.monotonic() - started > 0.5)
        self.assertLess(time.monotonic() - started, 5)

    def test_the_window_closes_itself_when_it_is_answered_elsewhere(self):
        """The real script, with a stand-in for Tk: the end of stdin closes the window, without a kill."""
        import subprocess
        import sys
        import tempfile
        import time
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "tkinter.py").write_text(
                "import time\n"
                "class Any:\n"
                "    def __init__(self, *a, **k): self.todo, self.open = [], True\n"
                "    def __getattr__(self, name): return lambda *a, **k: None\n"
                "    def after(self, ms, run): self.todo.append((time.monotonic() + ms / 1000, run))\n"
                "    def destroy(self): self.open = False\n"
                "    def get(self): return False\n"
                "    def mainloop(self):\n"
                "        while self.open:\n"
                "            due = [t for t in self.todo if t[0] <= time.monotonic()]\n"
                "            self.todo = [t for t in self.todo if t not in due]\n"
                "            [run() for _, run in due]\n"
                "            time.sleep(0.02)\n"
                "Tk = Label = Text = BooleanVar = Checkbutton = Frame = Button = Any\n")
            script = Path(__file__).with_name("bridge") / "approve_window.py"
            child = subprocess.Popen([sys.executable, "-c", f"import sys, runpy; sys.path.insert(0, {folder!r}); runpy.run_path({str(script)!r}, run_name='__main__')"],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            try:
                child.stdin.write('{"request": {"address": "10.0.0.1", "action": "download"}, "timeout": 60}\n')
                child.stdin.flush()
                time.sleep(1)
                self.assertIsNone(child.poll())  # open while nobody answered
                child.stdin.close()
                self.assertEqual(0, child.wait(5))
                self.assertIn('"allow": false', child.stdout.read())
            finally:
                child.kill()
                child.stdout.close()

    def test_a_window_that_cannot_open_is_an_error_not_a_crash(self):
        with self.assertRaises(RuntimeError):
            self.approver("import sys; sys.exit('no display')").ask({"address": "x"}, timeout=10)

    def test_the_real_window_script_reads_its_request(self):
        import ast
        from pathlib import Path
        source = (Path(__file__).with_name("bridge") / "approve_window.py").read_text()
        tree = ast.parse(source)
        imported = {n.names[0].name.split(".")[0] for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) and n.names}
        self.assertLessEqual(imported, {"json", "sys", "threading", "tkinter"})  # standard library only: it runs with -I


if __name__ == "__main__":
    unittest.main()
