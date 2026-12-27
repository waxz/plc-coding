"""LAD and FBD blocks from TIA's SimaticML export: read, check, and show as text.

    python -m sclang.ladder <block.xml> [...]      prints each network as statements (read only)

What is read: a block's interface (Sections/Member) and its networks (CompileUnit/FlgNet: Parts with
Access, Part and Call, joined by Wires). Names are matched without XML namespaces, so the export
versions of V17 to V21 read alike. The format follows the Openness documentation; it has not yet
been checked against real V21 exports of every instruction, so an element it does not know is
skipped and nothing is said about it.

The text view is for reading. It is never meant to be imported: ladder goes back to TIA as SimaticML.
"""
import sys
from dataclasses import dataclass, field

from . import xmltree
from .parser import Block, Var
from .semantics import INSTANCES, Checker
from .symbols import declared_type

BLOCK_TAGS = {"SW.Blocks.FB": "FB", "SW.Blocks.FC": "FC", "SW.Blocks.OB": "OB",
              "SW.Blocks.GlobalDB": "DB", "SW.Blocks.InstanceDB": "DB", "SW.Blocks.ArrayDB": "DB"}
SECTIONS = {"Input": "VAR_INPUT", "Output": "VAR_OUTPUT", "InOut": "VAR_IN_OUT", "Static": "VAR",
            "Temp": "VAR_TEMP", "Constant": "CONSTANT"}
BIT_PARTS = {"Contact", "PContact", "NContact", "Coil", "SCoil", "RCoil", "PCoil", "NCoil"}
COILS = {"Coil": ":=", "SCoil": "S", "RCoil": "R", "PCoil": "P", "NCoil": "N"}
LOGIC = {"O": "OR", "A": "AND", "X": "XOR"}


@dataclass
class Operand:
    uid: str
    scope: str  # LocalVariable, GlobalVariable, LiteralConstant, TypedConstant, Address, ...
    path: list  # names of the components, [] for a constant
    text: str  # as shown: #a.b, "Tag".x, T#2s
    line: int
    column: int


@dataclass
class Part:
    uid: str
    name: str  # Contact, Coil, O, TON, a called block's name, ...
    line: int
    column: int
    negated: set = field(default_factory=set)  # pins
    call: dict = None  # {"name", "type": FC|FB, "parameters": {NAME: (section, type)}}
    instance: Operand = None
    cardinality: int = 0


@dataclass
class Network:
    number: int
    title: str
    line: int
    language: str
    operands: dict = field(default_factory=dict)  # uid -> Operand
    parts: dict = field(default_factory=dict)  # uid -> Part
    inputs: dict = field(default_factory=dict)  # (part uid, pin) -> source: ("rail",) | ("operand", uid) | ("pin", uid, pin) | ("open",)
    outputs: dict = field(default_factory=dict)  # (part uid, pin) -> [operand uid] it writes
    structure: list = field(default_factory=list)  # (line, column, message): UIds used twice, wires to nothing


def _members(section, owner):
    found = {}
    for member in section.all("Member"):
        name = member.attrs.get("Name", "")
        datatype = member.attrs.get("Datatype", "")
        nested = member.all("Member")
        if nested:
            kind = ("struct", _members(member, owner))
        elif datatype.upper().startswith("ARRAY"):
            element = datatype.rsplit(" of ", 1)[-1] if " of " in datatype.lower() else ""
            kind = ("array", declared_type(element.strip()), None) if element else None
        else:
            kind = declared_type(datatype) or (("named", datatype, False) if datatype and datatype[0] != '"' else None)
        found[name.upper()] = Var(name, kind, owner, (member.line, member.column))
    return found


def _operand(access):
    scope = access.attrs.get("Scope", "")
    path, text = [], ""
    symbol = access.find("Symbol")
    holder = symbol if symbol is not None else access if access.all("Component") else None
    if holder is not None:
        for component in holder.all("Component"):
            path.append(component.attrs.get("Name", ""))
        if scope == "LocalVariable":
            text = "#" + ".".join(path)
        else:
            text = f'"{path[0]}"' + "".join(f".{p}" for p in path[1:]) if path else ""
    constant = access.find("Constant")
    if constant is not None:
        text = constant.findtext("ConstantValue") or ""
    address = access.find("Address")
    if address is not None:
        text = "%" + ",".join(f"{k}={v}" for k, v in address.attrs.items())
    return Operand(access.attrs.get("UId", ""), scope, path, text, access.line, access.column)


def _network(unit, number):
    flg = next(unit.iter("FlgNet"), None)
    title = ""
    for text in unit.iter("MultilingualText"):
        if text.attrs.get("CompositionName") == "Title":
            title = next((t.findtext("AttributeList", "Text") for t in text.iter("MultilingualTextItem")
                          if t.findtext("AttributeList", "Text")), "") or ""
            break
    language = next((n.text.strip() for n in unit.iter("ProgrammingLanguage")), "")
    network = Network(number, title, unit.line, language)
    if flg is None:
        return network
    parts = flg.find("Parts")
    for node in (parts.children if parts is not None else []):
        uid = node.attrs.get("UId", "")
        if node.tag == "Access":
            network.operands[uid] = _operand(node)
        elif node.tag == "Part":
            part = Part(uid, node.attrs.get("Name", ""), node.line, node.column,
                        {n.attrs.get("Name") for n in node.all("Negated")})
            card = next((t for t in node.all("TemplateValue") if t.attrs.get("Name") == "Card"), None)
            part.cardinality = int(card.text) if card is not None and card.text.strip().isdigit() else 0
            instance = node.find("Instance")
            if instance is not None:
                part.instance = _operand(instance)
            network.parts[uid] = part
        elif node.tag == "Call":
            info = node.find("CallInfo")
            if info is None:
                continue
            part = Part(uid, info.attrs.get("Name", ""), node.line, node.column)
            part.call = {"name": part.name, "type": info.attrs.get("BlockType", ""),
                         "parameters": {p.attrs.get("Name", "").upper(): (p.attrs.get("Section", ""), p.attrs.get("Type", ""))
                                        for p in info.all("Parameter")}}
            instance = info.find("Instance")
            if instance is not None:
                part.instance = _operand(instance)
            network.parts[uid] = part
    # SimaticML: every UId is unique in the network, and a wire connects UIds that exist (TIA refuses the import)
    first_seen = {}
    for node in (parts.children if parts is not None else []):
        uid = node.attrs.get("UId", "")
        if uid in first_seen:
            network.structure.append((node.line, node.column, f"UId {uid} is used twice (first on line {first_seen[uid]})"))
        first_seen.setdefault(uid, node.line)
    known = set(first_seen)
    wires_node = flg.find("Wires")
    for wire in (wires_node.children if wires_node is not None else []):
        uid = wire.attrs.get("UId", "")
        if uid in first_seen:
            network.structure.append((wire.line, wire.column, f"UId {uid} is used twice (first on line {first_seen[uid]})"))
        first_seen.setdefault(uid, wire.line)
        for end in wire.children:
            if end.tag in ("IdentCon", "NameCon") and end.attrs.get("UId") not in known:
                network.structure.append((end.line, end.column, f"wire {uid} goes to UId {end.attrs.get('UId')}, "
                                                                f"which no part or operand of this network has"))
            elif end.tag == "OpenCon":
                open_uid = end.attrs.get("UId", "")
                if open_uid in first_seen:
                    network.structure.append((end.line, end.column, f"UId {open_uid} is used twice"))
                first_seen.setdefault(open_uid, end.line)
    wires = flg.find("Wires")
    for wire in (wires.children if wires is not None else []):
        ends = [c for c in wire.children if c.tag in ("Powerrail", "IdentCon", "NameCon", "OpenCon")]
        if not ends:
            continue
        source, sinks = ends[0], ends[1:]  # TIA writes the source first
        if source.tag == "Powerrail":
            origin = ("rail",)
        elif source.tag == "IdentCon":
            origin = ("operand", source.attrs.get("UId"))
        elif source.tag == "OpenCon":
            origin = ("open",)
        else:
            origin = ("pin", source.attrs.get("UId"), source.attrs.get("Name"))
        for sink in sinks:
            if sink.tag == "NameCon":
                network.inputs[(sink.attrs.get("UId"), sink.attrs.get("Name"))] = origin
            elif sink.tag == "IdentCon" and origin[0] == "pin":  # a box output written to an operand
                network.outputs.setdefault((origin[1], origin[2]), []).append(sink.attrs.get("UId"))
            elif sink.tag == "OpenCon" and origin[0] == "pin":
                network.outputs.setdefault((origin[1], origin[2]), [])
    return network


def read(data):
    """The blocks of a SimaticML document: [Block] with .language, .number, .optimized, .networks.
    An XML file that holds no block gives []."""
    root = xmltree.parse(data)
    found = []
    for node in root.children:
        kind = BLOCK_TAGS.get(node.tag)
        if not kind:
            continue
        attributes = node.find("AttributeList") or xmltree.Node("AttributeList", {}, node.line, 1)
        name_node = attributes.find("Name")
        block = Block(kind, (name_node.text.strip() if name_node is not None else ""),
                      (name_node.line, name_node.column) if name_node is not None else (node.line, node.column))
        block.language = attributes.findtext("ProgrammingLanguage") or ""
        number = attributes.findtext("Number")
        block.number = int(number) if number and number.isdigit() else None
        layout = attributes.findtext("MemoryLayout")
        block.optimized = None if layout is None else layout == "Optimized"
        block.iec_check = (attributes.findtext("IsIECCheckEnabled") or "").lower() == "true"
        sections = next(node.iter("Sections"), None)
        for section in (sections.all("Section") if sections is not None else []):
            name = section.attrs.get("Name", "")
            if name == "Return":
                ret = section.find("Member")
                if ret is not None:
                    block.result = declared_type(ret.attrs.get("Datatype", ""))
            elif name in SECTIONS:
                block.vars.update(_members(section, SECTIONS[name]))
        if node.tag == "SW.Blocks.InstanceDB":
            of = attributes.findtext("InstanceOfName")
            if of:
                block.type = ("named", of, True)
        block.networks = []
        units = [u for u in node.iter("SW.Blocks.CompileUnit")]
        for number, unit in enumerate(units, 1):
            block.networks.append(_network(unit, number))
        found.append(block)
    return found


# ---- checks ----

class LadderChecker:
    def __init__(self, symbols):
        self.symbols = symbols
        self.types = Checker(symbols)
        self.found = []

    def report(self, network, line, column, message, severity="error"):
        self.found.append({"line": line, "column": column, "severity": severity,
                           "message": f"network {network.number}{f' ({network.title})' if network.title else ''}: {message}"})

    def type_of(self, block, operand):
        """What the operand resolves to (semantics' kinds), False when a name in it does not exist,
        None when it cannot be said."""
        if operand.scope == "LocalVariable":
            if not operand.path:
                return None
            variable = block.vars.get(operand.path[0].upper())
            if variable is None:
                if block.kind == "FC" and operand.path[0].upper() == block.name.upper():
                    return self.types.resolve(block.result)
                return False
            found = self.types.resolve(variable.type)
        elif operand.scope == "GlobalVariable":
            if not operand.path:
                return None
            key = operand.path[0].upper()
            other = self.symbols.blocks.get(key)
            if key in self.symbols.tags:
                found = self.types.resolve(self.symbols.tags[key])
            elif other is not None and other.kind == "DB":
                found = ("struct", other.vars) if other.type is None else self.types.resolve(other.type)
            else:
                return False if self.symbols.complete else None
        else:
            return None
        for name in operand.path[1:]:
            if found is None:
                return None
            kind = found[0]
            if kind == "array":
                found = self.types.resolve(found[1])
                continue
            members = found[1] if kind == "struct" else found[1].vars if kind == "fb" else None
            if kind == "instance":
                outputs = INSTANCES[found[1]][2]
                if name.upper() in outputs:
                    found = ("elem", outputs[name.upper()])
                    continue
                return None if name.upper() in INSTANCES[found[1]][0] else False
            if members is None:
                return None
            member = members.get(name.upper())
            if member is None:
                return False
            found = self.types.resolve(member.type)
        return found

    def check_block(self, block):
        for network in block.networks:
            self.check_network(block, network)
        return self.found

    def check_network(self, block, network):
        for line, column, message in network.structure:
            self.report(network, line, column, message)
        wired_operands = set()
        for (uid, pin), origin in network.inputs.items():
            if origin[0] == "operand":
                wired_operands.add(origin[1])
        for outs in network.outputs.values():
            wired_operands.update(outs)
        for uid, operand in network.operands.items():
            found = self.type_of(block, operand)
            if found is False:
                where = "in the block's interface" if operand.scope == "LocalVariable" else "in the project"
                self.report(network, operand.line, operand.column,
                            f"{operand.text} is not {where}",
                            "error" if operand.scope == "LocalVariable" else "warning")
            elif operand.scope == "LocalVariable" and operand.path and \
                    getattr(block.vars.get(operand.path[0].upper()), "section", "") == "VAR_INPUT" and \
                    any(uid in outs for outs in network.outputs.values()):
                self.report(network, operand.line, operand.column,
                            f"{operand.text} is an input: writing it has no effect outside the block", "warning")
        for uid, part in network.parts.items():
            self.check_part(block, network, part)

    def source(self, network, uid, pin):
        return network.inputs.get((uid, pin))

    def check_part(self, block, network, part):
        name = part.name
        if name in BIT_PARTS:
            operand_source = self.source(network, part.uid, "operand")
            if operand_source is None:
                self.report(network, part.line, part.column, f"the {name.lower()} has no operand")
            elif operand_source[0] == "operand":
                operand = network.operands.get(operand_source[1])
                found = operand and self.type_of(block, operand)
                if found and found[0] == "elem" and found[1] != "Bool":
                    self.report(network, operand.line, operand.column,
                                f"{operand.text} is {found[1]}: a {name.lower()} needs a Bool")
                if name in COILS and operand and operand.scope == "LocalVariable" and operand.path and \
                        getattr(block.vars.get(operand.path[0].upper()), "section", "") == "VAR_INPUT":
                    self.report(network, operand.line, operand.column,
                                f"{operand.text} is an input: writing it has no effect outside the block", "warning")
            if self.source(network, part.uid, "in") is None:
                self.report(network, part.line, part.column, f"the {name.lower()} is not connected on its left")
        elif name in LOGIC:
            count = part.cardinality or 2
            for n in range(1, count + 1):
                if self.source(network, part.uid, f"in{n}") is None:
                    self.report(network, part.line, part.column, f"input in{n} of {LOGIC[name]} is not connected")
        elif name.upper() in INSTANCES and part.call is None:
            inputs, required, _ = INSTANCES[name.upper()]
            for pin in required:
                if self.source(network, part.uid, pin) is None and self.source(network, part.uid, pin.lower()) is None:
                    self.report(network, part.line, part.column, f"{name} needs {pin}")
            if part.instance is not None and self.type_of(block, part.instance) is False:
                self.report(network, part.instance.line, part.instance.column,
                            f"the instance {part.instance.text} of {name} is not declared")
        elif part.call is not None:
            self.check_call(block, network, part)

    def check_call(self, block, network, part):
        callee = self.symbols.blocks.get(part.name.upper())
        if callee is None:
            if self.symbols.complete:
                self.report(network, part.line, part.column, f'"{part.name}" is not in the project', "warning")
            return
        declared = {k: v for k, v in callee.vars.items() if v.section in ("VAR_INPUT", "VAR_OUTPUT", "VAR_IN_OUT")}
        for key in part.call["parameters"]:
            if key not in declared and key not in ("EN", "ENO", "RET_VAL"):
                self.report(network, part.line, part.column, f'"{part.name}" has no parameter {key.lower()}')
        connected = {pin.upper() for (uid, pin) in network.inputs if uid == part.uid} | \
                    {pin.upper() for (uid, pin) in network.outputs if uid == part.uid}
        sections = ("VAR_INPUT", "VAR_IN_OUT") if callee.kind == "FC" else ("VAR_IN_OUT",)
        for key, variable in declared.items():
            if variable.section in sections and key not in connected:
                self.report(network, part.line, part.column, f'the call of "{part.name}" needs {variable.name}')


def check(data, symbols):
    """Findings for a SimaticML document: [{line, column, severity, message}]; [] for other XML."""
    try:
        blocks = read(data)
    except ValueError as error:
        return [{"line": 1, "column": 1, "severity": "error", "message": f"the XML cannot be read: {error}"}]
    found = []
    for block in blocks:
        if not block.networks:
            continue
        found += LadderChecker(symbols.with_blocks([block])).check_block(block)
    return sorted(found, key=lambda d: (d["line"], d["column"]))


# ---- what a network writes, and the text view ----

def writes(block):
    """[(path text, how, network number, line)] of what the block's networks write: coils and box outputs."""
    found = []
    for network in block.networks:
        for uid, part in network.parts.items():
            if part.name in COILS:
                source = network.inputs.get((uid, "operand"))
                if source and source[0] == "operand" and source[1] in network.operands:
                    operand = network.operands[source[1]]
                    found.append((operand, COILS[part.name], network.number, operand.line))
        for (uid, pin), targets in network.outputs.items():
            for target in targets:
                if target in network.operands:
                    operand = network.operands[target]
                    found.append((operand, ":=", network.number, operand.line))
    return found


class Text:
    def __init__(self, network):
        self.network = network
        self.boxes = []  # statements for boxes, in the order they are met

    def pin(self, uid, pin, depth=0):
        source = self.network.inputs.get((uid, pin))
        part = self.network.parts.get(uid)
        value = self.value(source, depth)
        if part and pin in part.negated:
            value = f"NOT {value}" if " " not in value else f"NOT ({value})"
        return value

    def value(self, source, depth=0):
        if source is None:
            return "?"
        if depth > 50:
            return "..."
        if source[0] == "rail":
            return "TRUE"
        if source[0] == "open":
            return "?"
        if source[0] == "operand":
            operand = self.network.operands.get(source[1])
            return operand.text if operand else "?"
        _, uid, pin = source
        part = self.network.parts.get(uid)
        if part is None:
            return "?"
        name = part.name
        if name in ("Contact", "PContact", "NContact"):
            operand = self.pin(uid, "operand", depth + 1)
            if name == "PContact":
                operand = f"P({operand})"
            elif name == "NContact":
                operand = f"N({operand})"
            return self.join("AND", [self.pin(uid, "in", depth + 1), operand])
        if name in COILS:
            return self.pin(uid, "in", depth + 1)
        if name in LOGIC:
            return self.join(LOGIC[name], [self.pin(uid, f"in{n}", depth + 1) for n in range(1, (part.cardinality or 2) + 1)])
        if name == "Not":
            return f"NOT ({self.pin(uid, 'in', depth + 1)})"
        owner = part.instance.text if part.instance else name
        return f"{owner}.{pin}" if pin not in ("out", "eno") else f"{owner}.{pin}"

    @staticmethod
    def join(operator, values):
        values = [v for v in values if v != "TRUE"] or ["TRUE"]
        if len(values) == 1:
            return values[0]
        wrap = [f"({v})" if " OR " in v or " XOR " in v else v for v in values]
        return f" {operator} ".join(wrap) if operator != "AND" else " AND ".join(wrap)

    def statements(self):
        lines = []
        for uid, part in self.network.parts.items():
            if part.name in COILS:
                target = self.pin(uid, "operand")
                condition = self.pin(uid, "in")
                how = COILS[part.name]
                if how == ":=":
                    lines.append(f"{target} := {condition};")
                elif how == "S":
                    lines.append(f"IF {condition} THEN {target} := TRUE; END_IF;")
                elif how == "R":
                    lines.append(f"IF {condition} THEN {target} := FALSE; END_IF;")
                else:
                    lines.append(f"{target} := {how}({condition});  // edge coil")
            elif part.name not in BIT_PARTS and part.name not in LOGIC and part.name != "Not":
                pins = sorted({pin for (u, pin) in self.network.inputs if u == uid and pin not in ("en",)})
                args = ", ".join(f"{pin} := {self.pin(uid, pin)}" for pin in pins)
                outs = [(pin, [self.network.operands[t].text for t in targets if t in self.network.operands])
                        for (u, pin), targets in self.network.outputs.items() if u == uid]
                result = next((targets[0] for pin, targets in outs if pin.upper() == "RET_VAL" and targets), None)
                args += "".join(f", {pin} => {target}" for pin, targets in outs for target in targets
                                if pin.upper() != "RET_VAL")
                enable = self.network.inputs.get((uid, "en"))
                owner = part.instance.text if part.instance else (f'"{part.name}"' if part.call else part.name)
                call = f"{owner}({args.lstrip(', ')});"
                if result:
                    call = f"{result} := {call}"
                if enable is not None and self.value(enable) != "TRUE":
                    call = f"IF {self.pin(uid, 'en')} THEN {call} END_IF;"
                lines.append(call)
        return lines


def show(data):
    """The networks of a SimaticML document as text, one statement per coil or box."""
    out = []
    for block in read(data):
        out.append(f"{block.kind} \"{block.name}\" ({block.language or 'mixed'}), {len(block.networks)} networks")
        for network in block.networks:
            out.append(f"  network {network.number}{': ' + network.title if network.title else ''}"
                       f"{' [' + network.language + ']' if network.language else ''}")
            for line in Text(network).statements() or ["(nothing that writes)"]:
                out.append(f"    {line}")
    out.append("// read only: for reading, not for import into TIA")
    return "\n".join(out)


def main(argv):
    for name in argv:
        with open(name, "rb") as file:
            print(show(file.read()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
