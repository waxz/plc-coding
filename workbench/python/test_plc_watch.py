"""The monitor's reads: a name the PLC refuses must not slow the others down."""
import io
import json
import unittest
from unittest import mock

import plc_watch


class Plc:
    """Counts the reads; a read with a name it does not have fails as a whole, as OPC UA through the bridge does."""
    period, what, writable = 0.01, "a PLC", False

    def __init__(self, have):
        self.have, self.reads, self.gone = set(have), 0, False

    def read(self, names):
        self.reads += 1
        if self.gone:
            raise OSError("connection lost")
        for name in names:
            if name not in self.have:
                raise ValueError("BadNodeIdUnknown")
        return {n: 1 for n in names}

    def ping(self):
        if self.gone:
            raise OSError("connection lost")

    def browse(self):
        return None

    def close(self):
        pass


class Explain(unittest.TestCase):
    def test_nothing_answers(self):
        refused = OSError(111, "Connect call failed ('127.0.0.1', 4841)")
        self.assertIn("start the simulation", plc_watch.explain(refused, "opc.tcp://127.0.0.1:4841"))
        self.assertIn("choose Bridge", plc_watch.explain(ConnectionRefusedError(), "opc.tcp://192.168.0.1:4840"))
        self.assertIn("scripts/update.ps1", plc_watch.explain(ValueError("bridge: HTTP 409 another client holds the lease: x"), "bridge:192.168.0.1"))
        self.assertIn("no free OPC UA session", plc_watch.explain(ValueError("The server has reached (BadTooManySessions)"), "bridge:192.168.0.1"))
        for text in ("TimeoutError: ", "ConnectionRefusedError: [WinError 1225] The remote computer refused the network connection"):
            self.assertIn("192.168.0.2 doesn't answer", plc_watch.explain(ValueError(text), "bridge:192.168.0.2"))
        self.assertEqual("no route", plc_watch.explain(OSError("no route"), "opc.tcp://192.168.0.1:4840"))


class ArrayElements(unittest.TestCase):
    """The index behind a quoted name, which a bridge that runs since before the fix would lose."""

    def test_the_bridge_is_asked_in_a_way_that_it_knows(self):
        asked = []

        class Remote:
            def read(self, *names):
                asked.extend(names)
                return {n: 1 for n in names}

            def read_each(self, *names):
                asked.extend(names)
                return {names[0]: True}, {n: "BadNodeIdUnknown" for n in names[1:]}

        source = plc_watch.Bridged.__new__(plc_watch.Bridged)
        source.plc, source.writer, source.old = Remote(), None, False
        names = ['"Results"."ok"[1]', '"Gone"."a"[2]."b"']
        self.assertEqual(({names[0]: True}, {names[1]: "BadNodeIdUnknown"}), source.read_all(names))  # under the page's own names
        self.assertEqual(['"Results".ok[1]', '"Gone".a[2]."b"'], asked)
        self.assertEqual({names[0]: 1}, source.read(names[:1]))


class ReadEach(unittest.TestCase):
    def setUp(self):
        self.names = [f"n{i}" for i in range(144)]
        self.plc = Plc(self.names)

    def settle(self, names):
        for _ in range(3):
            found = plc_watch.read_each(self.plc, names)
        self.plc.reads = 0
        return found

    def test_all_good_is_one_read(self):
        self.assertEqual(144, len(plc_watch.read_each(self.plc, self.names)[0]))
        self.assertEqual(1, self.plc.reads)

    def test_a_wrong_name_is_found_and_then_costs_nothing(self):
        self.plc.have -= {"n70"}
        values, errors = plc_watch.read_each(self.plc, self.names)
        self.assertEqual((143, ["n70"]), (len(values), list(errors)))
        self.assertLess(self.plc.reads, 20)
        self.plc.reads = 0
        values, errors = plc_watch.read_each(self.plc, self.names)
        self.assertEqual((143, ["n70"], 1), (len(values), list(errors), self.plc.reads))

    def test_a_name_added_later(self):
        self.settle(self.names[:100])
        self.assertEqual(144, len(plc_watch.read_each(self.plc, self.names)[0]))
        self.assertEqual(1, self.plc.reads)
        values, errors = plc_watch.read_each(self.plc, [*self.names, "typo"])
        self.assertEqual((144, ["typo"]), (len(values), list(errors)))

    def test_only_wrong_names_is_not_a_lost_connection(self):
        self.assertEqual({}, plc_watch.read_each(self.plc, ["a", "b"])[0])
        self.assertEqual(["a", "b"], sorted(plc_watch.read_each(self.plc, ["a", "b"])[1]))

    def test_a_lost_connection_is_one(self):
        self.settle(self.names)
        self.plc.gone = True
        with self.assertRaisesRegex(OSError, "connection lost"):
            plc_watch.read_each(self.plc, self.names)

    def test_a_download_changes_the_names(self):
        self.plc.have -= {"n70"}
        self.settle(self.names)
        self.plc.have = set(self.names) - {"n3"}
        with mock.patch("time.monotonic", lambda: 1e9):
            values, errors = plc_watch.read_each(self.plc, self.names)
        self.assertEqual((143, ["n3"]), (len(values), list(errors)))

    def test_a_round_ends_when_many_are_wrong(self):
        self.plc.have = {"n0"}
        clock = iter(x / 4 for x in range(10 ** 6))  # each look at the clock is 0.25 s later
        with mock.patch("time.monotonic", lambda: next(clock)):
            for rounds in range(1, 400):
                values, errors = plc_watch.read_each(self.plc, self.names)
                if len(values) + len(errors) == 144:
                    break
                self.assertLess(self.plc.reads, rounds * 12)
        self.assertEqual({"n0": 1}, values)

    def test_the_note_about_names_only_without_a_folder(self):
        def said(names):
            out = io.StringIO()
            with mock.patch.object(plc_watch, "names_of", lambda root: names):
                plc_watch.run("x", "folder", iter(['{"browse": true}\n']), out, lambda url: Plc([]))
            return [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertTrue(any("by name only" in m.get("message", "") for m in said([])))
        self.assertFalse(any("message" in m or "browse" in m for m in said([{"name": "a"}])))


if __name__ == "__main__":
    unittest.main()
