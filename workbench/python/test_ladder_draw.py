"""The ladder view's drawing tree (sclang/ladder_draw.py): series, OR branches, forks, boxes.

    python -m unittest test_ladder_draw
"""
import unittest
from pathlib import Path

from sclang.ladder_draw import drawing

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


def block(parts, wires, language="LAD"):
    """A one-network FC in the shape of a TIA export. parts: XML of Access/Part; wires: [(source, sinks)]
    with "rail", "@uid" (an operand), "uid.pin" (a part's pin), "open"."""
    def end(text):
        if text == "rail":
            return "<Powerrail />"
        if text == "open":
            return '<OpenCon UId="999" />'
        if text.startswith("@"):
            return f'<IdentCon UId="{text[1:]}" />'
        uid, pin = text.split(".")
        return f'<NameCon UId="{uid}" Name="{pin}" />'
    body = "".join(f'<Wire UId="{500 + n}">{end(source)}{"".join(end(s) for s in sinks)}</Wire>'
                   for n, (source, sinks) in enumerate(wires))
    return f"""<?xml version="1.0" encoding="utf-8"?>
<Document><SW.Blocks.FC ID="0"><AttributeList><Name>T</Name><ProgrammingLanguage>{language}</ProgrammingLanguage></AttributeList>
<ObjectList><SW.Blocks.CompileUnit ID="1" CompositionName="CompileUnits"><AttributeList><NetworkSource>
<FlgNet><Parts>{parts}</Parts><Wires>{body}</Wires></FlgNet></NetworkSource>
<ProgrammingLanguage>{language}</ProgrammingLanguage></AttributeList></SW.Blocks.CompileUnit></ObjectList>
</SW.Blocks.FC></Document>""".encode()


def tag(uid, name):
    return f'<Access Scope="GlobalVariable" UId="{uid}"><Symbol><Component Name="{name}" /></Symbol></Access>'


def short(tree):
    """A compact form to compare: lists for series, {"||": [...]} for parallel, "kind operand" for the rest."""
    if tree is None:
        return None
    kind = tree["t"]
    if kind == "series":
        return [short(item) for item in tree["items"]]
    if kind == "parallel":
        return {"||": [short(b) for b in tree["branches"]]}
    if kind == "box":
        return f"box {tree['name']}"
    if kind in ("contact", "coil"):
        return f"{tree['kind']} {tree['operand']}"
    return kind


def network(data, n=0):
    return drawing(data)["blocks"][0]["networks"][n]


class DrawingTests(unittest.TestCase):
    def test_the_example_conveyor(self):
        found = drawing((EXAMPLES / "conveyor" / "blocks" / "Conveyor.xml").read_bytes())["blocks"][0]["networks"]
        self.assertEqual([{"||": [["NO #start"], ["NO #run"]]}, "NC #stop", "= #run"], short(found[0]["tree"]))
        self.assertEqual(["NO #run", "box TON", '= "Lamp"'], short(found[1]["tree"]))
        timer = found[1]["tree"]["items"][1]
        self.assertEqual(("IN", "Q", "#delay"), (timer["en"], timer["eno"], timer["instance"]))
        self.assertEqual([["PT", "T#2s"]], timer["inputs"])
        call = found[2]["tree"]["items"][0]
        self.assertEqual(("Scale", "FC"), (call["name"], call["call"]))
        self.assertIn(["Ret_Val", "#speed"], call["outputs"])

    def test_a_fork_to_two_coils_shares_the_contact(self):
        data = block(tag(1, "a") + tag(2, "x") + tag(3, "y") +
                     '<Part Name="Contact" UId="10" /><Part Name="Coil" UId="11" /><Part Name="SCoil" UId="12" />',
                     [("rail", ["10.in"]), ("@1", ["10.operand"]), ("10.out", ["11.in", "12.in"]),
                      ("@2", ["11.operand"]), ("@3", ["12.operand"])])
        self.assertEqual(['NO "a"', {"||": [['= "x"'], ['S "y"']]}], short(network(data)["tree"]))

    def test_an_or_after_a_common_contact(self):
        # a -- ( b | c ) -- coil: both branches of the OR start after "a"
        data = block(tag(1, "a") + tag(2, "b") + tag(3, "c") + tag(4, "q") +
                     '<Part Name="Contact" UId="10" /><Part Name="Contact" UId="11" /><Part Name="Contact" UId="12">'
                     '<Negated Name="operand" /></Part><Part Name="O" UId="13"><TemplateValue Name="Card">2</TemplateValue>'
                     '</Part><Part Name="Coil" UId="14" />',
                     [("rail", ["10.in"]), ("@1", ["10.operand"]), ("10.out", ["11.in", "12.in"]),
                      ("@2", ["11.operand"]), ("@3", ["12.operand"]), ("11.out", ["13.in1"]), ("12.out", ["13.in2"]),
                      ("13.out", ["14.in"]), ("@4", ["14.operand"])])
        self.assertEqual(['NO "a"', {"||": [['NO "b"'], ['NC "c"']]}, '= "q"'], short(network(data)["tree"]))

    def test_an_or_with_a_branch_straight_from_the_rail(self):
        data = block(tag(1, "a") + tag(2, "q") +
                     '<Part Name="Contact" UId="10" /><Part Name="O" UId="13"><TemplateValue Name="Card">2</TemplateValue>'
                     '</Part><Part Name="Coil" UId="14" />',
                     [("rail", ["10.in", "13.in2"]), ("@1", ["10.operand"]), ("10.out", ["13.in1"]),
                      ("13.out", ["14.in"]), ("@2", ["14.operand"])])
        self.assertEqual([{"||": [['NO "a"'], []]}, '= "q"'], short(network(data)["tree"]))

    def test_an_unwired_pin_shows_as_open(self):
        data = block(tag(2, "q") + '<Part Name="Coil" UId="14" />', [("@2", ["14.operand"])])
        self.assertEqual(["open", '= "q"'], short(network(data)["tree"]))

    def test_every_element_says_where_it_is_in_the_xml(self):
        found = drawing((EXAMPLES / "conveyor" / "blocks" / "Conveyor.xml").read_bytes())["blocks"][0]["networks"][0]["tree"]
        coil = found["items"][-1]
        self.assertTrue(coil["line"] > 0 and coil["uid"] == "29")

    def test_fbd_gets_text_only(self):
        data = block(tag(1, "a") + tag(2, "q") + '<Part Name="Coil" UId="14" />',
                     [("@1", ["14.in"]), ("@2", ["14.operand"])], language="FBD")
        found = network(data)
        self.assertIsNone(found["tree"])
        self.assertEqual(['"q" := "a";'], found["text"])

    def test_an_empty_network(self):
        data = block("", [])
        self.assertIsNone(network(data)["tree"])


if __name__ == "__main__":
    unittest.main()
