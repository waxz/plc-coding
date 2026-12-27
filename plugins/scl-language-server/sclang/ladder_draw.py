"""LAD networks as a drawing: the tree the editor's ladder view draws, made from the same parsed network
(sclang/ladder.py) that the checker reads, so the picture and the findings always agree.

    python -m sclang.ladder_draw <block.xml>        prints the drawing as JSON

A network becomes one tree of
    {"t": "series", "items": [...]}      left to right, the power flows through each
    {"t": "parallel", "branches": [...]} branches between two vertical links (OR, or a fork to several coils)
    {"t": "contact", "kind": "NO|NC|P|N", "operand", "bit"?}
    {"t": "coil", "kind": "=|/|S|R|P|N", "operand", "bit"?}
    {"t": "not"}                         the NOT contact
    {"t": "box", "name", "instance"?, "inputs": [[pin, text]], "outputs": [[pin, text]], "en", "eno"}
    {"t": "open"}                        a pin wired to nothing
Every element has "uid" and "line" (in the XML), so the view can jump there and mark findings.

How a network is built: from every element whose power goes nowhere (a coil, a box at the end), back to
the rail; then the paths are merged where they share their start, which gives the forks. An OR (part "O")
is a parallel of the paths into its inputs. FBD networks get no drawing here (the text view shows them).
"""
import json
import sys

from .ladder import BIT_PARTS, COILS, Text, read

CONTACTS = {"Contact": "NO", "PContact": "P", "NContact": "N"}
COIL_KIND = {"Coil": "=", "SCoil": "S", "RCoil": "R", "PCoil": "P", "NCoil": "N"}
JOINS = {"O"}
DEPTH = 60


class Drawing:
    def __init__(self, network):
        self.network = network
        self.consumers = {}  # source -> [(uid, pin)] that take it as power
        self.flow_in, self.flow_out = {}, {}  # uid -> pin
        for uid, part in network.parts.items():
            self.flow_in[uid] = self._power_pin_in(uid, part)
        for (uid, pin), source in network.inputs.items():
            if self._is_power_input(uid, pin):
                self.consumers.setdefault(source, []).append((uid, pin))
        for uid, part in network.parts.items():
            self.flow_out[uid] = self._power_pin_out(uid, part)

    # ---- which pins carry the power ----
    def _power_pin_in(self, uid, part):
        if part.name in BIT_PARTS or part.name == "Not":
            return "in"
        if part.name in JOINS:
            return None  # several: in1..inN
        pins = [pin for (u, pin) in self.network.inputs if u == uid]
        if "en" in pins:
            return "en"
        for pin in pins:  # a timer: IN from contacts
            source = self.network.inputs[(uid, pin)]
            if source[0] == "rail" or (source[0] == "pin" and self._is_flow_part(source[1])):
                return pin
        return None

    def _is_flow_part(self, uid):
        part = self.network.parts.get(uid)
        return bool(part) and (part.name in BIT_PARTS or part.name in JOINS or part.name == "Not")

    def _is_power_input(self, uid, pin):
        part = self.network.parts.get(uid)
        if part is None:
            return False
        if part.name in JOINS:
            return pin.startswith("in")
        return pin == self.flow_in.get(uid)

    def _power_pin_out(self, uid, part):
        if part.name in BIT_PARTS or part.name in JOINS or part.name == "Not":
            return "out"
        used = [pin for (u, pin) in [s[1:] for s in self.consumers if s[0] == "pin"] if u == uid]
        return "eno" if "eno" in used else used[0] if used else "eno"

    # ---- the paths ----
    def path(self, source, depth=0):
        """[element] from the rail to this source, the last one being the source's part."""
        if depth > DEPTH:
            return [{"t": "open", "uid": "", "line": 0}]
        if source is None or source[0] == "open":
            return [{"t": "open", "uid": "", "line": 0}]
        if source[0] == "rail":
            return []
        if source[0] == "operand":  # an operand wired as power (FBD style): shown as a contact
            operand = self.network.operands.get(source[1])
            return [{"t": "contact", "kind": "NO", "operand": operand.text if operand else "?",
                     "uid": source[1], "line": operand.line if operand else 0}]
        uid = source[1]
        part = self.network.parts.get(uid)
        if part is None:
            return [{"t": "open", "uid": uid, "line": 0}]
        if part.name in JOINS:
            branches = [self.path(self.network.inputs.get((uid, f"in{n}")), depth + 1)
                        for n in range(1, (part.cardinality or 2) + 1)]
            return merge(branches, joined=uid, line=part.line)
        before = self.path(self.network.inputs.get((uid, self.flow_in.get(uid))), depth + 1) \
            if self.flow_in.get(uid) else []
        return before + [self.element(uid, part)]

    def operand(self, uid, pin):
        source = self.network.inputs.get((uid, pin))
        if source is None:
            return ""
        if source[0] == "operand":
            found = self.network.operands.get(source[1])
            return found.text if found else "?"
        if source[0] == "pin":
            other = self.network.parts.get(source[1])
            owner = (other.instance.text if other and other.instance else other.name if other else "?")
            return f"{owner}.{source[2]}"
        return "TRUE" if source[0] == "rail" else ""

    def element(self, uid, part):
        line = part.line
        if part.name in CONTACTS:
            kind = "NC" if part.name == "Contact" and "operand" in part.negated else CONTACTS[part.name]
            found = {"t": "contact", "kind": kind, "operand": self.operand(uid, "operand"), "uid": uid, "line": line}
            if part.name != "Contact":
                found["bit"] = self.operand(uid, "bit")
            return found
        if part.name in COIL_KIND:
            kind = "/" if part.name == "Coil" and "in" in part.negated else COIL_KIND[part.name]
            found = {"t": "coil", "kind": kind, "operand": self.operand(uid, "operand"), "uid": uid, "line": line}
            if part.name in ("PCoil", "NCoil"):
                found["bit"] = self.operand(uid, "bit")
            return found
        if part.name == "Not":
            return {"t": "not", "uid": uid, "line": line}
        flow_in, flow_out = self.flow_in.get(uid), self.flow_out.get(uid)
        declared = list((part.call or {}).get("parameters", {}))
        wired_in = [pin for (u, pin) in self.network.inputs if u == uid and pin != flow_in]
        outs = {pin: [self.network.operands[t].text for t in targets if t in self.network.operands]
                for (u, pin), targets in self.network.outputs.items() if u == uid}
        inputs, outputs = [], []
        for pin in wired_in:
            text = self.operand(uid, pin)
            inputs.append([pin, ("NOT " if pin in part.negated else "") + text])
        for pin, targets in outs.items():
            if pin != flow_out:
                outputs.append([pin, ", ".join(targets)])
        if part.call:  # declared parameters that are not wired: shown empty, in the declared order
            order = {name: n for n, name in enumerate(declared)}
            parameters = part.call["parameters"]
            for name, (section, _) in parameters.items():
                shown = {p.upper() for p, _ in inputs + outputs}
                if name not in shown and name not in ("EN", "ENO"):
                    (outputs if section in ("Output", "Return") else inputs).append([name.title() if name == "RET_VAL" else name, ""])
            inputs.sort(key=lambda p: order.get(p[0].upper(), 99))
            outputs.sort(key=lambda p: order.get(p[0].upper(), 99))
        found = {"t": "box", "name": part.name, "inputs": inputs, "outputs": outputs,
                 "en": flow_in or "", "eno": flow_out or "", "uid": uid, "line": line}
        if part.instance is not None:
            found["instance"] = part.instance.text
        if part.call:
            found["call"] = part.call.get("type", "")
        return found

    def tree(self):
        """The network: the paths of every element whose power goes nowhere, merged."""
        ends = []
        for uid, part in self.network.parts.items():
            if part.name in JOINS:
                continue
            if part.name not in BIT_PARTS and part.name != "Not" and not self.flow_in.get(uid) \
                    and not any(u == uid for (u, _) in self.network.inputs):
                continue
            out = ("pin", uid, self.flow_out.get(uid))
            if not self.consumers.get(out):
                ends.append(self.path(out))
        if not ends:
            return None
        return as_tree(merge(ends))


def merge(paths, joined=None, line=0):
    """Paths that start alike share their start; where they part, a parallel. A join ("O") always ends
    in a parallel element, even when one branch is empty (a branch straight from the rail)."""
    if len(paths) == 1 and joined is None:
        return paths[0]
    common = []
    while all(paths) and len({key(p[0]) for p in paths}) == 1 and len(paths) > 1:
        common.append(paths[0][0])
        paths = [p[1:] for p in paths]
    groups = {}
    for p in paths:
        groups.setdefault(key(p[0]) if p else "", []).append(p)
    branches = [as_tree(merge(group) if len(group) > 1 else group[0]) for group in groups.values()]
    if len(branches) == 1:
        return common + (branches[0]["items"] if branches[0]["t"] == "series" else [branches[0]])
    return common + [{"t": "parallel", "branches": branches, "uid": joined or "", "line": line}]


def key(element):
    return (element.get("t"), element.get("uid")) if element.get("uid") else id(element)


def as_tree(items):
    return {"t": "series", "items": items}


def drawing(data):
    """{"blocks": [{name, kind, language, networks: [{number, title, language, line, tree, text}]}]}"""
    found = []
    for block in read(data):
        networks = []
        for network in block.networks:
            language = network.language or block.language
            tree = Drawing(network).tree() if language.upper() in ("LAD", "") and network.parts else None
            networks.append({"number": network.number, "title": network.title, "language": language,
                             "line": network.line, "tree": tree, "text": Text(network).statements()})
        found.append({"name": block.name, "kind": block.kind, "language": block.language, "number": block.number,
                      "networks": networks})
    return {"blocks": found}


def main(argv):
    for name in argv:
        with open(name, "rb") as file:
            print(json.dumps(drawing(file.read()), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
