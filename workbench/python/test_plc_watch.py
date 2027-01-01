"""The monitor's reads: a name the PLC refuses must not slow the others down."""
import io
import json
import unittest
from unittest import mock

import plc_watch
import s7_names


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


TAGS = """<?xml version="1.0" encoding="utf-8"?>
<Document><SW.Tags.PlcTagTable ID="0"><AttributeList><Name>IO</Name></AttributeList><ObjectList>
<SW.Tags.PlcTag ID="1" CompositionName="Tags"><AttributeList><DataTypeName>Int</DataTypeName><LogicalAddress>%MW10</LogicalAddress><Name>Level</Name></AttributeList></SW.Tags.PlcTag>
<SW.Tags.PlcTag ID="2" CompositionName="Tags"><AttributeList><DataTypeName>Bool</DataTypeName><LogicalAddress>%M0.3</LogicalAddress><Name>Lamp</Name></AttributeList></SW.Tags.PlcTag>
</ObjectList></SW.Tags.PlcTagTable></Document>"""
PLAIN = """DATA_BLOCK "Plain"
{ S7_Optimized_Access := 'FALSE' }
VERSION : 0.1
   STRUCT
      on : Bool;
      n : Array[1..3] of Int;
      text : String[5];
      pause : LTime;
      part : "Part";
   END_STRUCT;
BEGIN
END_DATA_BLOCK
"""
PART = """TYPE "Part"
VERSION : 0.1
   STRUCT
      c : Char;
      x : Real;
   END_STRUCT;
END_TYPE
"""
FAST = PLAIN.replace("Plain", "Fast").replace("{ S7_Optimized_Access := 'FALSE' }\n", "")


class OverS7(unittest.TestCase):
    """Names become addresses, from the folder's files and TIA's block numbers; what has none says why."""

    def setUp(self):
        import tempfile
        from pathlib import Path
        import vscode_bridge
        vscode_bridge.softplc_package()
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.root = Path(held.name)
        self.files = {"src/Plain.db": PLAIN, "src/Fast.db": FAST, "src/Part.udt": PART, "src/tags/IO.xml": TAGS}
        for name, text in self.files.items():
            for path in (self.root / name, self.root / ".tia-sync" / "base" / name):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
        (self.root / "plc-project.json").write_text(json.dumps({"version": 1, "sourceFolder": ".", "plcs": [{"name": "one", "folder": "src"}]}))
        (self.root / ".tia-sync" / "manifest.json").write_text(json.dumps({"device": "one", "objects": {
            n: {"name": n.split("/")[-1].split(".")[0], "kind": "tag" if "tags" in n else "type" if n.endswith("udt") else "block"} for n in self.files}}))
        self.number(7)

    def number(self, n):
        s7_names.keep_numbers(self.root / ".tia-sync", "one", {"Plain": n, "Fast": 8})

    def names(self):
        return s7_names.Names(self.root / "src")

    def test_addresses(self):
        found = {v["name"]: v["address"] for v in self.names().listed}
        self.assertEqual({'"Plain"."on"': "%DB7.DBX0.0", '"Plain"."n"[0]': "%DB7.DBW2", '"Plain"."n"[1]': "%DB7.DBW4", '"Plain"."n"[2]': "%DB7.DBW6", '"Plain"."text"': "%DB7.DBB8",
                          '"Plain"."pause"': "%DB7.DBL16", '"Plain"."part"."c"': "%DB7.DBB24", '"Plain"."part"."x"': "%DB7.DBD26",
                          '"Level"': "%MW10", '"Lamp"': "%M0.3"}, {k: v for k, v in found.items() if not k.startswith('"Fast"')})
        self.assertEqual({""}, {v for k, v in found.items() if k.startswith('"Fast"')})
        self.assertEqual("%DB7.DBW4", self.names().find("plain.N[1]").address)

    def test_no_address_says_why(self):
        def why(name):
            with self.assertRaises(ValueError) as caught:
                self.names().find(name)
            self.assertTrue(str(caught.exception).startswith(s7_names.NONE))
            return str(caught.exception)
        self.assertIn("optimized", why('"Fast".on'))
        self.assertIn("no such variable", why('"Plain".gone'))
        self.assertIn("this type", why("%MW10:Banana"))
        (self.root / ".tia-sync" / "numbers.json").unlink()
        self.assertIn("compare with TIA", why('"Plain".on'))

    def test_what_was_edited_and_not_deployed_is_not_read_at_its_new_address(self):
        part = self.root / "src" / "Part.udt"
        part.write_text(PART.replace("c : Char;", "before : Int;\n      c : Char;"))  # Plain uses it
        tags = self.root / "src" / "tags" / "IO.xml"
        tags.write_text(TAGS.replace("%MW10", "%MW12"))
        names = self.names()
        for name in ('"Plain".on', '"Level"'):
            with self.assertRaisesRegex(ValueError, "deploy it"):
                names.find(name)
        self.assertEqual("%M0.3", names.find('"Lamp"').address)

    def serve(self):
        """An S7 server with DB7 and the bit memory: (its port, DB7's bytes)"""
        import socket
        import struct
        from snap7.server import Server
        from snap7.type import SrvArea
        data, memory = bytearray(30), bytearray(20)
        data[0], memory[0] = 1, 8
        struct.pack_into(">3h", data, 2, 11, -12, 13)
        data[8:13] = b"\x05\x03abc"
        struct.pack_into(">q", data, 16, 1_500_000_000)
        data[24:25] = b"k"
        struct.pack_into(">f", data, 26, 2.5)
        struct.pack_into(">h", memory, 10, 600)
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        server = Server()
        server.register_area(SrvArea.DB, 7, data)
        server.register_area(SrvArea.MK, 0, memory)
        server.start_to("127.0.0.1", port)
        self.addCleanup(server.stop)
        return port

    def test_values_from_a_server(self):
        source = plc_watch.open_source(f"s7://127.0.0.1:{self.serve()}", names=self.names())
        self.addCleanup(source.close)
        self.assertFalse(source.writable)
        with self.assertRaisesRegex(ValueError, "read only"):
            source.write('"Level"', "1")
        wanted = {'"Plain".on': True, '"Plain"."n"[1]': -12, '"Plain".text': "abc", '"Plain".pause': 1500, '"Plain".part.c': ord("k"),
                  '"Plain".part.x': 2.5, '"Level"': 600, '"Lamp"': True, "%DB7.DBW2": 11}
        values, errors = source.read_all([*wanted, '"Fast".on', "%DB9.DBW0"])
        self.assertEqual(wanted, values)
        self.assertEqual(['"Fast".on', "%DB9.DBW0"], sorted(errors))
        self.assertIn("%DB9.DBW0", errors["%DB9.DBW0"])
        self.assertIn('"Lamp"', [v["name"] for v in source.browse()])
        self.assertNotIn('"Fast"."on"', [v["name"] for v in source.browse()])

    def test_writes_to_a_server(self):
        """Only with write, which the Monitor page gives after the person was asked."""
        source = plc_watch.open_source(f"s7://127.0.0.1:{self.serve()}", write=True, names=self.names())
        self.addCleanup(source.close)
        self.assertTrue(source.writable)
        given = {'"Level"': ("-7", -7), '"Lamp"': ("false", False), '"Plain".n[1]': ("33", 33), '"Plain".part.x': ("1.5", 1.5), '"Plain".part.c': ("Z", ord("Z")), '"Plain".pause': ("250", 250)}
        for name, (value, _) in given.items():
            source.write(name, value)
        self.assertEqual(({n: v for n, (_, v) in given.items()}, {}), source.read_all(list(given)))
        self.assertEqual({'"Plain".n[0]': 11, '"Plain".n[2]': 13, '"Plain".on': True}, source.read_all(['"Plain".n[0]', '"Plain".n[2]', '"Plain".on'])[0])  # the neighbours stay
        with self.assertRaisesRegex(ValueError, "no S7 address"):
            source.write('"Fast".on', "true")

    def test_numbers_that_come_while_it_runs(self):
        import time
        port, out = self.serve(), io.StringIO()
        self.number(9)

        def lines():
            yield '{"watch": ["\\"Plain\\".n[0]"]}\n'
            time.sleep(1)
            self.number(7)  # a compare
            time.sleep(1.5)
        plc_watch.run(f"s7://127.0.0.1:{port}", self.root / "src", lines(), out)
        said = [m for m in map(json.loads, out.getvalue().splitlines()) if "values" in m]
        self.assertEqual({}, said[0]["values"])
        self.assertEqual({'"Plain".n[0]': 11}, said[-1]["values"])

    def test_writes_are_tags(self):
        names = self.names()
        self.assertEqual({"%DB7.DBL16:LInt": 2_000_000}, names.find('"Plain".pause').write("2"))
        self.assertEqual({"%DB7.DBB24:USInt": 65}, names.find('"Plain".part.c').write("A"))
        with self.assertRaisesRegex(ValueError, "choose OPC UA"):
            names.find('"Plain".text').write("x")

    def test_what_went_wrong(self):
        self.assertIn("PUT/GET", plc_watch.explain(ValueError("Read operation failed: Accessing the object not allowed (0x03)"), "s7://192.168.0.1"))
        self.assertIn("doesn't answer over S7 (port 102)", plc_watch.explain(ValueError("TCP connection failed: timed out"), "s7://192.168.0.1"))
        self.assertIn("192.168.0.1 doesn't answer the bridge's PC", plc_watch.explain(ValueError("bridge: HTTP 502 TCP connection failed: timed out"), "bridge+s7:192.168.0.1"))
        self.assertIn("pip install python-snap7", plc_watch.explain(ModuleNotFoundError("x", name="snap7"), "s7://192.168.0.1"))


if __name__ == "__main__":
    unittest.main()
