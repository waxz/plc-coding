"""The states helper of the editor's Runners view (vscode_bridge.py runners)."""
import json
import queue
import threading
import unittest

import vscode_bridge


class Runners(unittest.TestCase):
    def test_states_of_each_address_until_stdin_closes(self):
        lines, said, got = queue.Queue(), [], threading.Event()

        def state_of(address):
            if address == "10.0.0.2":
                raise OSError("no answer")
            return {"address": address, "state": "RUN"}

        def write(message):
            said.append(message)
            got.set()

        worker = threading.Thread(target=vscode_bridge.runners, kwargs={
            "every": 0.05, "read": lines.get, "write": write, "state_of": state_of})
        worker.start()
        lines.put(json.dumps({"addresses": ["10.0.0.1", "10.0.0.2"]}) + "\n")
        self.assertTrue(got.wait(5))
        lines.put("")
        worker.join(5)
        self.assertFalse(worker.is_alive())
        states = said[0]["states"]
        self.assertEqual("RUN", states["10.0.0.1"]["state"])
        self.assertEqual(("?", "no answer"), (states["10.0.0.2"]["state"], states["10.0.0.2"]["error"]))


if __name__ == "__main__":
    unittest.main()
