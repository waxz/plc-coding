"""LAD networks into SCL statements that do the same, network by network, in TIA's order: one language
for the runner (softplc), and an exact text view of what a network does.

    python -m sclang.lad2scl <block.xml>       prints the SCL body

Every part's power output is computed once, in the order the parts depend on each other; a value used
by more than one part is kept in a temp (#_n<network>_<uid>), one used once is written inline:

    network 1:  #run := (#start OR #run) AND NOT #stop;

Edges use the memory bit the LAD part names (P contact: "M" bit), as TIA does. A part this module does
not know raises Untranslatable with its name and line; nothing is guessed.
"""
import sys

from .ladder import read

CONTACTS = {"Contact", "PContact", "NContact"}
COILS = {"Coil", "SCoil", "RCoil", "PCoil", "NCoil"}
COMPARE = {"Eq": "=", "Ne": "<>", "Gt": ">", "Ge": ">=", "Lt": "<", "Le": "<="}
MATH = {"Add": "+", "Sub": "-", "Mul": "*", "Div": "/", "Mod": "MOD"}
TIMERS = {"TON", "TOF", "TP", "CTU", "CTD", "CTUD", "R_TRIG", "F_TRIG"}


class Untranslatable(Exception):
    pass


class Network:
    def __init__(self, network, prefix):
        self.n, self.prefix = network, prefix
        self.lines, self.temps = [], []
        self.done = {}  # (uid, pin) -> expression of that output
        self.uses = {}
        for source in network.inputs.values():
            if source[0] == "pin":
                self.uses[(source[1], source[2])] = self.uses.get((source[1], source[2]), 0) + 1

    # ---- values ----
    def operand(self, uid):
        found = self.n.operands.get(uid)
        if found is None:
            raise Untranslatable(f"network {self.n.number}: operand {uid} not found")
        if not found.text:
            raise Untranslatable(f"network {self.n.number}, line {found.line}: an operand of scope {found.scope} is not read yet")
        return found.text

    def value(self, source):
        if source is None or source[0] == "open":
            return "FALSE"
        if source[0] == "rail":
            return "TRUE"
        if source[0] == "operand":
            return self.operand(source[1])
        return self.output(source[1], source[2])

    def pin(self, uid, pin):
        value = self.value(self.n.inputs.get((uid, pin)))
        part = self.n.parts.get(uid)
        return f"NOT {wrap(value)}" if part and pin in part.negated else value

    def keep(self, uid, pin, expression):
        """An output used more than once goes into a temp, so it is computed once."""
        if self.uses.get((uid, pin), 0) > 1 and not simple(expression):
            name = f"#{self.prefix}_{uid}_{pin}"
            self.temps.append(name[1:])
            self.lines.append(f"{name} := {expression};")
            expression = name
        self.done[(uid, pin)] = expression
        return expression

    def output(self, uid, pin):
        if (uid, pin) in self.done:
            return self.done[(uid, pin)]
        part = self.n.parts.get(uid)
        if part is None:
            raise Untranslatable(f"network {self.n.number}: part {uid} not found")
        name = part.name
        where = f"network {self.n.number}, line {part.line}"
        if name in CONTACTS:
            power = self.pin(uid, "in")
            operand = self.operand_of(uid, "operand")
            if name == "Contact":
                test = f"NOT {wrap(operand)}" if "operand" in part.negated else operand
            else:
                memory = self.operand_of(uid, "bit")
                edge = self.temp(uid, "edge")
                rising = name == "PContact"
                self.lines.append(f"{edge} := {operand if rising else 'NOT ' + wrap(operand)} AND "
                                  f"{'NOT ' + wrap(memory) if rising else memory};")
                self.lines.append(f"{memory} := {operand};")
                test = edge
            return self.keep(uid, "out", join("AND", [power, test]))
        if name in COILS:
            self.coil(uid, part)
            return self.done[(uid, "out")]
        if name in ("O", "A", "X"):
            count = part.cardinality or 2
            values = [self.pin(uid, f"in{i}") for i in range(1, count + 1)]
            return self.keep(uid, "out", join({"O": "OR", "A": "AND", "X": "XOR"}[name], values))
        if name == "Not":
            return self.keep(uid, "out", f"NOT {wrap(self.pin(uid, 'in'))}")
        if name in COMPARE:
            power = self.pin(uid, "pre")
            test = f"{wrap(self.pin(uid, 'in1'))} {COMPARE[name]} {wrap(self.pin(uid, 'in2'))}"
            return self.keep(uid, "out", join("AND", [power, f"({test})"]))
        self.box(uid, part, where)
        if (uid, pin) not in self.done:
            raise Untranslatable(f"{where}: output {pin} of {name} is not known")
        return self.done[(uid, pin)]

    def operand_of(self, uid, pin):
        source = self.n.inputs.get((uid, pin))
        if source is None or source[0] != "operand":
            raise Untranslatable(f"network {self.n.number}: {pin} of part {uid} is not an operand")
        return self.operand(source[1])

    def temp(self, uid, what):
        name = f"{self.prefix}_{uid}_{what}"
        self.temps.append(name)
        return f"#{name}"

    # ---- parts with an effect ----
    def coil(self, uid, part):
        if (uid, "out") in self.done:
            return
        power = self.pin(uid, "in")
        if self.uses.get((uid, "out"), 0) and not simple(power):  # the power goes on: compute it once
            name = self.temp(uid, "in")
            self.lines.append(f"{name} := {power};")
            power = name
        operand = self.operand_of(uid, "operand")
        kind = part.name
        if kind == "Coil":
            self.lines.append(f"{operand} := {'NOT ' + wrap(power) if 'in' in part.negated else power};")
        elif kind == "SCoil":
            self.lines.append(f"IF {power} THEN {operand} := TRUE; END_IF;")
        elif kind == "RCoil":
            self.lines.append(f"IF {power} THEN {operand} := FALSE; END_IF;")
        else:
            memory = self.operand_of(uid, "bit")
            rising = kind == "PCoil"
            self.lines.append(f"{operand} := {power if rising else 'NOT ' + wrap(power)} AND "
                              f"{'NOT ' + wrap(memory) if rising else memory};")
            self.lines.append(f"{memory} := {power};")
        self.done[(uid, "out")] = power

    def box(self, uid, part, where):
        if (uid, "eno") in self.done or any(k[0] == uid for k in self.done):
            return
        pins = [pin for (u, pin) in self.n.inputs if u == uid]
        enable = self.pin(uid, "en") if "en" in pins else "TRUE"
        outputs = {pin: [self.operand(t) for t in targets if t in self.n.operands]
                   for (u, pin), targets in self.n.outputs.items() if u == uid}
        body = []
        if part.name == "Move":
            value = self.pin(uid, "in")
            body = [f"{target} := {value};" for pin, targets in outputs.items() for target in targets]
        elif part.name in MATH:
            count = part.cardinality or 2
            value = f" {MATH[part.name]} ".join(wrap(self.pin(uid, f"in{i}")) for i in range(1, count + 1))
            body = [f"{target} := {value};" for targets in outputs.values() for target in targets]
        elif part.call or part.name.upper() in TIMERS or part.instance is not None:
            arguments = [f"{pin} := {self.pin(uid, pin)}" for pin in pins if pin not in ("en",)]
            result = None
            for pin, targets in outputs.items():
                if pin.lower() == "eno":
                    continue
                if pin.upper() == "RET_VAL":
                    result = targets[0] if targets else None
                    continue
                arguments += [f"{pin} => {target}" for target in targets]
            if part.instance is not None:
                owner = part.instance.text
                if part.instance.scope != "LocalVariable" and part.name.upper() in TIMERS:
                    owner = f"{owner}.{part.name}"  # a single-instance IEC_TIMER DB: "DB".TON(...)
            elif part.call:
                owner = f'"{part.name}"'
            else:
                raise Untranslatable(f"{where}: {part.name} has no instance")
            call = f"{owner}({', '.join(arguments)})"
            body = [f"{result} := {call};" if result else f"{call};"]
            # outputs that feed other parts' pins: read from the instance after the call
            instance = part.instance.text if part.instance is not None else None
            for (u, pin) in [k for k in self.uses if k[0] == uid]:
                if pin.lower() != "eno" and instance:
                    self.done[(uid, pin)] = f"{instance}.{pin}"
        else:
            raise Untranslatable(f"{where}: the instruction {part.name} is not translated yet")
        if enable == "TRUE":
            self.lines += body
        else:
            self.lines.append(f"IF {enable} THEN")
            self.lines += [f"   {line}" for line in body]
            self.lines.append("END_IF;")
        self.done[(uid, "eno")] = enable
        self.done.setdefault((uid, "out"), enable)

    def statements(self):
        """Coils and boxes in the order of the XML; each pulls what it needs first."""
        for uid, part in self.n.parts.items():
            where = f"network {self.n.number}, line {part.line}"
            if part.name in COILS:
                self.coil(uid, part)
            elif part.name in CONTACTS or part.name in ("O", "A", "X", "Not") or part.name in COMPARE:
                continue
            else:
                self.box(uid, part, where)
        return self.lines


def simple(expression):
    return " " not in expression.strip() or expression in ("TRUE", "FALSE")


def wrap(value):
    return value if simple(value) or (value.startswith("(") and value.endswith(")") and value.count("(") == 1) \
        else f"({value})"


def join(operator, values):
    values = [v for v in values if v != "TRUE"] if operator == "AND" else values
    if not values:
        return "TRUE"
    if len(values) == 1:
        return values[0]
    return f" {operator} ".join(wrap(v) for v in values)


def translate(block):
    """(SCL body text, [temp names]) for a LAD block from ladder.read."""
    lines, temps = [], []
    for network in block.networks:
        language = (network.language or block.language or "").upper()
        if language not in ("LAD", "FBD", ""):
            raise Untranslatable(f"network {network.number}: {language} is not translated")
        if not network.parts:
            continue
        found = Network(network, f"_n{network.number}")
        body = found.statements()
        lines.append(f"// network {network.number}{': ' + network.title if network.title else ''}")
        lines += body
        temps += found.temps
    return "\n".join(lines), temps


def executable(block):
    """The LAD block with .body parsed from its translation, and the temps declared: ready for softplc."""
    from .parser import Var, parse
    text, temps = translate(block)
    kind = {"FB": "FUNCTION_BLOCK", "FC": "FUNCTION", "OB": "ORGANIZATION_BLOCK"}.get(block.kind)
    if kind is None:
        return block
    head = f'{kind} "{block.name}"' + (" : Void" if block.kind == "FC" else "")
    parsed = parse(f"{head}\nBEGIN\n{text}\nEND_{kind}\n")[0]
    if parsed.partial:
        raise Untranslatable(f"{block.name}: the translation did not parse:\n{text}")
    block.body = parsed.body
    for name in temps:
        block.vars.setdefault(name.upper(), Var(name, "Bool", "VAR_TEMP", (0, 0)))
    block.scl = text
    return block


def main(argv):
    for name in argv:
        with open(name, "rb") as file:
            for block in read(file.read()):
                text, _ = translate(block)
                print(f"// {block.kind} \"{block.name}\" translated from LAD\n{text}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
