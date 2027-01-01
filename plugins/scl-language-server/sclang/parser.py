"""SCL into declarations and statement trees, each node with its position.

Forgiving on purpose: a statement it cannot read is skipped, so that nothing is said about
code it did not understand. Structure (END_IF, brackets, ";") is check.py's business.

Types: "Int" (an elementary name) | ("array", element) | ("struct", {name: Var}) |
       ("string",) is written "String" | ("named", name, quoted) | ("ref_to", type, False) | None (not known)
Expressions: ("lit", kind, value, pos) | ("ref", base, steps, pos) | ("bin", op, a, b, pos) |
             ("un", op, a, pos) | ("?",)
  base: (kind, name) with kind "local" | "quoted" | "word"
  steps: ("member", name, pos) | ("index", [expr], pos) | ("call", [(name, ":=" | "=>" | None, expr, pos)], pos) | ("slice", type, pos, number) |
         ("deref", pos): the "^" after a reference
"""
import re
from dataclasses import dataclass, field
from datetime import date

from .check import tokens

ELEMENTARY = {name.upper(): name for name in (
    "Bool Byte Word DWord LWord SInt Int DInt LInt USInt UInt UDInt ULInt Real LReal Char WChar String WString "
    "Time LTime Date Time_Of_Day LTime_Of_Day DTL Date_And_Time LDT S5Time Void").split()}
ELEMENTARY.update({"TOD": "Time_Of_Day", "LTOD": "LTime_Of_Day", "DT": "Date_And_Time"})
SECTIONS = {"VAR", "VAR_INPUT", "VAR_OUTPUT", "VAR_IN_OUT", "VAR_TEMP"}
BLOCK_WORDS = {"FUNCTION_BLOCK": "FB", "FUNCTION": "FC", "ORGANIZATION_BLOCK": "OB", "DATA_BLOCK": "DB", "TYPE": "UDT"}
BINARY = [("OR",), ("XOR",), ("AND", "&"), ("=", "<>"), ("<", ">", "<=", ">="), ("+", "-"), ("*", "/", "MOD")]
ASSIGN = (":=", "+=", "-=", "*=", "/=")
PREFIXES = {"T": "Time", "TIME": "Time", "LT": "LTime", "LTIME": "LTime", "D": "Date", "DATE": "Date",
            "TOD": "Time_Of_Day", "TIME_OF_DAY": "Time_Of_Day", "LTOD": "LTime_Of_Day", "DTL": "DTL",
            "LDT": "LDT", "DT": "Date_And_Time", "S5T": "S5Time", "S5TIME": "S5Time", "B": "Byte", "W": "Word", "DW": "DWord",
            "LW": "LWord"}


HEADER_WORDS = {"RETAIN", "NON_RETAIN", "AUTHOR", "FAMILY", "NAME", "TITLE", "VERSION", "KNOW_HOW_PROTECT", "READ_ONLY",
                "UNLINKED"}


@dataclass
class Var:
    name: str
    type: object
    section: str
    pos: tuple
    init: object = None  # the start value's expression, if one is written
    overlay: str = ""  # b AT w : ... declares w's memory a second time, as b


class Text(int):
    """A string literal: its length as an int (what the checks compare), its text in .text (what a run uses)."""

    def __new__(cls, length, text, type_=None):
        made = super().__new__(cls, length)
        made.text, made.type = text, type_  # type: of WSTRING#'...' and the like, None without one
        return made


@dataclass
class Block:
    kind: str
    name: str
    pos: tuple
    vars: dict = field(default_factory=dict)  # upper-case name -> Var
    duplicates: list = field(default_factory=list)
    unquoted: list = field(default_factory=list)  # (name, pos) of the variables declared without quotes
    members: list = field(default_factory=list)  # the same of the members of its structures
    types: list = field(default_factory=list)  # (type, pos) for every name of a type that is written
    body: list = field(default_factory=list)
    partial: bool = False  # a statement of the body could not be read
    result: object = None  # of a function
    type: object = None  # of a data block or data type
    jumps: bool = False  # the body has a GOTO: its statements need not run in the order written
    start: list = field(default_factory=list)  # a data block's start values: assignments after BEGIN
    mistakes: list = field(default_factory=list)  # (pos, message) the parser recognised: "#a = 1;" for ":="

    def of(self, *sections):
        return [v for v in self.vars.values() if v.section in sections]


class Sized(str):
    """An elementary type with a length: String[10] is "String" with .length 10 (the checks see "String")."""

    def __new__(cls, name, length):
        made = super().__new__(cls, name)
        made.length = length
        return made


class Pos(tuple):
    """(line, column), with what a run needs and the checks ignore: .arms of a CASE [(labels | None, [stmt])],
    labels [(low expr, high expr)]; .repeat for a REPEAT (its condition ends the loop)."""

    def __new__(cls, pos, **more):
        made = super().__new__(cls, pos)
        made.__dict__.update(more)
        return made


class Skip(Exception):
    """This statement is not understood."""


class Parser:
    def __init__(self, text):
        self.stream = list(tokens(text.replace("\r\n", "\n").lstrip("\ufeff"), lambda *a, **k: None))
        self.i = 0
        self.partial = False  # set when a statement was skipped
        self.jumps = False

    # ---- tokens ----
    def peek(self, ahead=0):
        return self.stream[self.i + ahead] if self.i + ahead < len(self.stream) else ("end", "", 0, 0)

    def word(self, ahead=0):
        kind, value = self.peek(ahead)[:2]
        return value.upper() if kind in ("word", "symbol") else ""

    def pos(self):
        return tuple(self.peek()[2:])

    def take(self):
        token = self.peek()
        self.i += 1
        return token

    def accept(self, *words):
        if self.word() in words:
            return self.take()
        return None

    def expect(self, *words):
        if not self.accept(*words):
            raise Skip

    def done(self):
        return self.i >= len(self.stream)

    def skip_past(self, *words):
        depth = 0
        while not self.done():
            word = self.take()[1].upper()
            depth += word in ("(", "[")
            depth -= word in (")", "]")
            if depth <= 0 and word in words:
                return

    # ---- blocks and declarations ----
    def blocks(self):
        found = []
        while not self.done():
            kind = BLOCK_WORDS.get(self.word())
            if not kind:
                self.i += 1
                continue
            end = "END_" + self.word()
            self.take()
            pos = self.pos()
            block = Block(kind, self.take()[1].strip('"'), pos)
            found.append(block)
            try:
                if kind == "FC" and self.accept(":"):
                    block.result = self.type(block)
                self.header(block, end)
                constant_bounds(block)
                if self.accept("BEGIN"):
                    if kind != "DB":
                        self.partial = self.jumps = False
                        self.mistakes = []
                        block.body = self.statements({end})
                        block.partial, block.jumps = self.partial, self.jumps
                        block.mistakes = self.mistakes
                    else:  # a data block's body only sets start values
                        block.start = self.statements({end})
                    while not self.done() and self.word() != end:
                        self.i += 1
                self.accept(end)
            except (Skip, RecursionError):
                pass
        return found

    def header(self, block, end):
        while not self.done() and self.word() not in ("BEGIN", end):
            word = self.word()
            if word in SECTIONS:
                self.take()
                # "CONSTANT : Int;" is a variable of that name, which is then reported
                constant = self.word(1) not in (":", ",") and bool(self.accept("CONSTANT"))
                self.accept("RETAIN", "NON_RETAIN", "DB_SPECIFIC")
                self.declarations(block, block.vars, "CONSTANT" if constant else word, "END_VAR")
            elif word == "VERSION":
                self.i += 3
            elif block.kind in ("DB", "UDT") and (word == "STRUCT" or word == "ARRAY" or self.peek()[0] == "quoted"):
                block.type = self.type(block)
                self.accept(";")
            elif block.kind == "DB" and self.peek()[0] == "word" and word not in HEADER_WORDS \
                    and self.word(1) in ("BEGIN", ";", end):
                block.type = self.type(block)  # an instance of an instruction: IEC_TIMER, TSEND, R_TRIG
            else:
                self.i += 1

    def declarations(self, block, into, section, end):
        while not self.done() and (self.word() == end and self.word(1) in (":", ",") or not self.accept(end)):
            names = []
            try:
                while True:
                    kind, value, line, column = self.take()
                    if kind not in ("word", "quoted"):
                        raise Skip
                    names.append((value.strip('"'), (line, column)))
                    if kind == "word" and into is block.vars:
                        block.unquoted.append((value, (line, column)))
                    elif kind == "word":
                        block.members.append((value, (line, column)))
                    if not self.accept(","):
                        break
                overlay = ""
                if self.accept("AT"):
                    overlay = self.take()[1].lstrip("#").strip('"')
                self.expect(":")
                declared = self.type(block)
                init = None
                if self.word() == ":=":
                    self.take()
                    start = self.i
                    try:
                        init = self.start_values() if self.word() == "[" else self.expression()
                    except (Skip, ValueError):
                        init = None
                        self.i = start
                    if self.word() != ";":
                        init = None  # a form that is not read
                self.skip_past(";")
            except Skip:
                self.skip_past(";", end)
                if self.stream[self.i - 1][1].upper() == end:
                    return
                continue
            for name, pos in names:
                if name.upper() in into:
                    block.duplicates.append((name, pos))
                else:
                    into[name.upper()] = Var(name, declared, section, pos, init, overlay)

    def start_values(self):
        """[1, 2, 3(0)], an array's start values: ("list", [(how often, expression)])."""
        self.expect("[")
        values = []
        while True:
            count = 1
            if self.peek()[0] == "number" and self.peek(1)[1] == "(":
                count = int(self.take()[1])
                self.take()
                values.append((count, self.expression()))
                self.expect(")")
            else:
                values.append((count, self.expression()))
            if not self.accept(","):
                self.expect("]")
                return ("list", values)

    def type(self, block):
        kind, value, line, column = self.peek()
        word = value.upper()
        if word == "ARRAY":
            self.take()
            bounds = self.bounds()
            self.expect("OF")
            return ("array", self.type(block), bounds)
        if word == "STRUCT":
            self.take()
            members = {}
            self.declarations(block, members, "MEMBER", "END_STRUCT")
            return ("struct", members)
        if word == "REF_TO":
            self.take()
            return ("ref_to", self.type(block), False)
        if kind not in ("word", "quoted"):
            raise Skip
        self.take()
        if kind == "word" and word in ELEMENTARY:
            length = None
            if self.word() == "[":
                self.take()
                size = self.peek()
                length = int(size[1]) if size[0] == "number" and size[1].isdigit() else None
                self.skip_past("]")
            if length is not None:
                return Sized(ELEMENTARY[word], length)
            return ELEMENTARY[word]
        named = ("named", value.strip('"'), kind == "quoted")
        block.types.append((named, (line, column)))
        return named

    def bounds(self):
        """[(low, high)] of "[0..9, -1..1]", with None for a range that is not written in numbers."""
        if not self.accept("["):
            return []
        found, part = Bounds(), []
        while not self.done():
            value = self.take()[1]
            if value in (",", "]"):
                text = "".join(part).split("..")
                try:
                    found.append((int(text[0]), int(text[1])) if len(text) == 2 else None)
                except ValueError:
                    found.append(None)
                    found.written[len(found) - 1] = text
                part = []
                if value == "]":
                    break
            else:
                part.append(value)
        return found

    # ---- statements ----
    def statements(self, ends):
        found = []
        while not self.done() and self.word() not in ends:
            start = self.i
            try:
                node = self.statement(ends)
                if node:
                    found.append(node)
            except Skip:
                self.partial = True
                self.i = max(self.i, start + 1)
                while not self.done() and self.word() not in ends and self.stream[self.i - 1][1] != ";":
                    self.i += 1
        return found

    def statement(self, ends):
        word, pos = self.word(), self.pos()
        if self.accept(";"):
            return None
        if word in ("REGION", "END_REGION"):
            self.take()
            return None
        if word == "IF":
            self.take()
            branches = []
            while True:
                condition = self.expression()
                self.expect("THEN")
                branches.append((condition, self.statements({"ELSIF", "ELSE", "END_IF"})))
                if not self.accept("ELSIF"):
                    break
            other = self.statements({"END_IF"}) if self.accept("ELSE") else []
            self.expect("END_IF")
            return ("if", branches, other, pos)
        if word == "CASE":
            self.take()
            selector = self.expression()
            self.expect("OF")
            body, arms, current = [], [], None
            while not self.done() and self.word() != "END_CASE":
                if self.accept("ELSE"):
                    current = (None, [])
                    arms.append(current)
                    continue
                labels = self.labels()
                if labels is not None:
                    current = (labels, [])
                    arms.append(current)
                    continue
                before = self.i
                found = self.case_statement()
                body += found
                if current is not None:
                    current[1].extend(found)
                if self.i == before:
                    self.i += 1
            self.expect("END_CASE")
            return ("case", selector, body, Pos(pos, arms=arms))
        if word == "FOR":
            self.take()
            counter = self.reference()
            self.expect(":=")
            limits = [self.expression()]
            self.expect("TO")
            limits.append(self.expression())
            if self.accept("BY"):
                limits.append(self.expression())
            self.expect("DO")
            body = self.statements({"END_FOR"})
            self.expect("END_FOR")
            return ("for", counter, limits, body, pos)
        if word == "WHILE":
            self.take()
            condition = self.expression()
            self.expect("DO")
            body = self.statements({"END_WHILE"})
            self.expect("END_WHILE")
            return ("while", condition, body, pos)
        if word == "REPEAT":
            self.take()
            body = self.statements({"UNTIL"})
            self.expect("UNTIL")
            condition = self.expression()
            self.expect("END_REPEAT")
            return ("while", condition, body, Pos(pos, repeat=True))
        if word in ("EXIT", "CONTINUE", "RETURN"):
            self.take()
            self.expect(";")
            return (word.lower(), pos)
        if word == "GOTO":
            self.take()
            name = self.take()[1]
            self.expect(";")
            self.jumps = True
            return ("goto", name.upper(), pos)
        if self.peek()[0] == "word" and self.peek(1)[1] == ":" and "#" not in word:  # a jump label
            self.i += 2
            return ("label", word, pos)
        target = self.reference()
        operator = self.word()
        if operator == "=":  # "#a = 1;": a comparison that does nothing, where ":=" was meant
            getattr(self, "mistakes", []).append((pos, "= compares: write := to assign"))
            self.skip_past(";")
            return None
        if operator in ASSIGN:
            targets = [target]
            self.take()
            value = self.expression()
            while self.accept(":="):
                targets.append(value)
                value = self.expression()
            self.expect(";")
            return ("assign", targets, operator, value, pos)
        self.expect(";")
        return ("expr", target, pos)

    def label(self):
        """Steps over "1, 3..5:" at the start of a part of a CASE; False if there is none here."""
        for ahead in range(len(self.stream) - self.i):
            value = self.peek(ahead)[1]
            if value == ":":
                self.i += ahead + 1
                return True
            if value in (";", ":=", "(") or value.upper() in ("IF", "CASE", "FOR", "WHILE", "REPEAT", "END_CASE"):
                return False
        return False

    def labels(self):
        """[(low, high)] of "1, 3..5:" at the start of a part of a CASE, or None if there is none here."""
        start = self.i
        if not self.label():
            return None
        end, self.i = self.i, start
        found = []
        try:
            while True:
                low = self.expression()
                high = self.expression() if self.accept("..") else low
                found.append((low, high))
                if not self.accept(","):
                    break
            self.expect(":")
        except Skip:
            found = []
        self.i = end
        return found

    def case_statement(self):
        start = self.i
        try:
            node = self.statement({"END_CASE"})
            return [node] if node else []
        except Skip:
            self.i = start + 1
            self.skip_past(";")
            return []

    # ---- expressions ----
    def expression(self, level=0):
        if level == len(BINARY):
            return self.power()
        left = self.expression(level + 1)
        while self.word() in BINARY[level]:
            pos = self.pos()
            operator = self.take()[1].upper()
            left = ("bin", "AND" if operator == "&" else operator, left, self.expression(level + 1), pos)
        return left

    def power(self):
        """"**" binds less tightly than a sign, and like the other operators goes left to right."""
        left = self.unary()
        while self.word() == "**":
            pos = self.pos()
            self.take()
            left = ("bin", "**", left, self.unary(), pos)
        return left

    def unary(self):
        pos = self.pos()
        if self.word() in ("NOT", "-", "+"):
            operator = self.take()[1].upper()
            operand = self.unary()
            if operand[0] == "lit" and operator == "-" and isinstance(operand[2], (int, float)):
                return ("lit", operand[1], -operand[2], pos)
            return ("un", operator, operand, pos)
        return self.primary()

    def primary(self):
        kind, value, line, column = self.peek()
        pos = (line, column)
        if value == "(":
            self.take()
            inner = self.expression()
            self.expect(")")
            return inner
        if kind == "string":
            self.take()
            prefix, value = value[:value.index("'")].rstrip("#"), value[value.index("'"):]
            code = r"\$([0-9A-Fa-f]{4}|.)" if prefix.upper() in ("WSTRING", "WCHAR") else r"\$([0-9A-Fa-f]{2}|.)"
            text = re.sub(code, lambda m: chr(int(m[1], 16)) if len(m[1]) > 1 else
                          {"L": "\n", "N": "\n", "R": "\r", "T": "\t", "P": "\f"}.get(m[1].upper(), m[1]), value[1:-1])
            return ("lit", "string", Text(len(text), text, ELEMENTARY.get(prefix.upper())), pos)
        if kind == "number":
            self.take()
            return ("lit",) + number(value) + (pos,)
        if kind == "word" and value.upper() in ("TRUE", "FALSE"):
            self.take()
            return ("lit", "Bool", value.upper() == "TRUE", pos)
        if kind == "word" and value.upper() == "NULL":
            self.take()
            return ("lit", "Null", None, pos)
        if kind == "word" and "#" in value:
            self.take()
            prefix, _, rest = value.partition("#")
            prefix = prefix.upper()
            if prefix == "P" and self.peek()[1].upper() in Pointer.WIDTHS and self.peek(1)[0] == "number":
                kind, count = self.take()[1], self.take()[1]
                try:
                    return ("lit", "Pointer", Pointer(rest, kind, int(count)), pos)
                except ValueError:
                    return ("?",)
            declared = ELEMENTARY.get(prefix) or PREFIXES.get(prefix)
            return ("lit", declared, typed_value(declared, rest), pos) if declared else ("?",)
        if kind in ("local", "quoted", "word") or value == "%":
            return self.reference()
        raise Skip

    def absolute(self):
        """%MW10, %Q0.1 after the "%": the name the variable is then known by."""
        found = re.fullmatch(r"([IQMEA])X?([BWDL]?)(\d+)", self.take()[1].upper())
        if not found:
            raise Skip
        area = {"E": "I", "A": "Q"}.get(found[1], found[1])
        if found[2]:
            return f"%{area}{found[2]}{found[3]}"
        if not self.accept("."):
            raise Skip
        bit = self.take()[1]
        if bit not in tuple("01234567"):
            raise Skip
        return f"%{area}{found[3]}.{bit}"

    def reference(self):
        kind, value, line, column = self.peek()
        if value == "%":  # an absolute address stands like a tag, named as it is written
            self.take()
            if re.fullmatch(r"DB\d+", self.peek()[1], re.I) and self.peek(1)[1] == ".":  # %DB1.DBW0: a block by its number
                base = ("quoted", "%" + self.take()[1].upper())
            else:
                base = ("quoted", self.absolute())
        elif kind in ("local", "quoted", "word"):
            self.take()
            base = (kind, value.lstrip("#").strip('"'))
        else:
            raise Skip
        steps = []
        while True:
            pos = self.pos()
            if self.accept("."):
                if self.accept("%"):
                    part = self.take()[1].upper()
                    if part[:2] == "DB" and part[2:3] in ("X", "B", "W", "D", "L"):  # "DB".%DBW0 is "DB".DBW0
                        steps.append(("member", part, pos))
                        continue
                    kind = {"X": "Bool", "B": "Byte", "W": "Word", "D": "DWord"}.get(part[:1])
                    steps.append(("slice", kind, pos, int(part[1:]) if part[1:].isdigit() else -1))
                    continue
                pos = self.pos()
                steps.append(("member", self.take()[1].lstrip("#").strip('"'), pos))
            elif self.accept("["):
                indices = [self.expression()]
                while self.accept(","):
                    indices.append(self.expression())
                self.expect("]")
                steps.append(("index", indices, pos))
            elif self.accept("("):
                arguments = []
                while not self.accept(")"):
                    name, operator, at = None, None, self.pos()
                    if self.peek(1)[1] in (":=", "=>"):
                        name = self.take()[1].lstrip("#").strip('"')
                        operator = self.take()[1]
                    arguments.append((name, operator, self.expression(), at))
                    if not self.accept(","):
                        self.expect(")")
                        break
                steps.append(("call", arguments, pos))
            elif self.accept("^"):
                steps.append(("deref", pos))
            else:
                return ("ref", base, steps, (line, column))


class Bounds(list):
    """[(low, high) | None]; .written keeps what a None was written as, for constant_bounds."""

    def __init__(self):
        super().__init__()
        self.written = {}  # index -> [low, high]


def constant_bounds(block):
    """Array[1..#SIZE]: the block's constants stand after its variables, so their values are put in at the end."""
    def value(text, seen=()):
        text = text.strip()
        if re.fullmatch(r"[+-]?\d+", text):
            return int(text)
        name = text.lstrip("#").strip('"').upper()
        constant = block.vars.get(name)
        init = constant.init if constant is not None and constant.section == "CONSTANT" and name not in seen else None
        if init and init[0] == "lit" and isinstance(init[2], int):
            return int(init[2])
        if init and init[0] == "ref" and not init[2]:
            return value(init[1][1], seen + (name,))
        return None

    def visit(type_):
        if not isinstance(type_, tuple):
            return
        if type_[0] == "array":
            for at, written in list(getattr(type_[2], "written", {}).items()):
                limits = [value(part) for part in written] if len(written) == 2 else [None]
                if None not in limits:
                    type_[2][at] = tuple(limits)
            visit(type_[1])
        elif type_[0] == "ref_to":
            visit(type_[1])
        elif type_[0] == "struct":
            for member in type_[1].values():
                visit(member.type)

    for variable in block.vars.values():
        visit(variable.type)


def number(text):
    """(type, value): "Integer" and "Decimal" are untyped literals."""
    text = text.replace("_", "")
    if "#" in text:
        base, _, digits = text.partition("#")
        try:
            return "Based", int(digits, int(base))
        except ValueError:
            return None, None
    try:
        return ("Decimal", float(text)) if re.search(r"[.eE]", text) else ("Integer", int(text))
    except ValueError:
        return None, None


class Moment(tuple):
    """The value of a DTL# literal: (year, month, day, weekday (1 is Sunday), hour, minute, second, nanosecond)."""


CLOCK_TIME = re.compile(r"(\d+):(\d+)(?::(\d+)(?:\.(\d{1,9}))?)?")
DAY = re.compile(r"(\d+)-(\d+)-(\d+)")
DATES = ("Date", "Time_Of_Day", "LTime_Of_Day", "DTL", "Date_And_Time", "LDT", "Time", "LTime", "S5Time")
YEARS = {"Date": (1990, 2169), "DTL": (1970, 2262), "LDT": (1970, 2262), "Date_And_Time": (1990, 2089)}


def date_value(declared, text):
    """Date: days since 1990-01-01; Time_Of_Day: ms, LTime_Of_Day: ns since midnight; LDT: ns since 1970;
    DTL and Date_And_Time: a Moment. ValueError for a day or a time that does not exist."""
    day, clock = None, text
    if declared not in ("Time_Of_Day", "LTime_Of_Day"):
        found = DAY.match(text)
        if not found:
            raise ValueError(text)
        day, clock = date(*map(int, found.groups())), text[found.end():].lstrip("-")
        low, high = YEARS[declared]
        if not low <= day.year <= high:
            raise ValueError(text)
        if declared == "Date":
            if clock or day > date(2169, 6, 6):
                raise ValueError(text)
            return (day - date(1990, 1, 1)).days
    found = CLOCK_TIME.fullmatch(clock)
    if not found:
        raise ValueError(text)
    hour, minute, second = int(found[1]), int(found[2]), int(found[3] or 0)
    if hour > 23 or minute > 59 or second > 59:
        raise ValueError(text)
    nano = int((found[4] or "").ljust(9, "0"))
    passed = (hour * 3600 + minute * 60 + second) * 10 ** 9 + nano
    if declared == "Time_Of_Day":
        return passed // 10 ** 6
    if declared == "LTime_Of_Day":
        return passed
    if declared == "LDT":
        return (day - date(1970, 1, 1)).days * 86400 * 10 ** 9 + passed
    return Moment((day.year, day.month, day.day, day.isoweekday() % 7 + 1, hour, minute, second, nano))


def s5time(ms):
    """A S5Time as its word holds it: a BCD number 0..999 and its unit (10 ms, 100 ms, 1 s, 10 s), rounded down."""
    for code, unit in enumerate((10, 100, 1000, 10000)):
        count = int(ms) // unit
        if 0 <= count <= 999:
            return code << 12 | int(str(count), 16)
    raise ValueError(ms)


DURATION = re.compile(r"(\d+(?:\.\d+)?)(D|H|MS|M|S|US|NS)", re.I)
SCALE_MS = {"D": 86400000, "H": 3600000, "M": 60000, "S": 1000, "MS": 1, "US": 0.001, "NS": 0.000001}


class Pointer(str):
    """P#DB10.DBX0.0 BYTE 8, P#M2.0 WORD 4: as written, with .area (16#81 I, 16#82 Q, 16#83 M, 16#84 DB), .db,
    .byte, .bit, .kind, .count and .size (bytes)."""
    WIDTHS = {"BOOL": 1, "BYTE": 1, "CHAR": 1, "WORD": 2, "INT": 2, "DWORD": 4, "DINT": 4, "REAL": 4}

    def __new__(cls, start, kind, count):
        found = re.fullmatch(r"(?:DB(\d+)\.DBX|([IQM]))(\d+)\.([0-7])", start, re.I)
        if not found or kind.upper() not in cls.WIDTHS or count < 1 or kind.upper() == "BOOL" and count != 1:
            raise ValueError(start)
        made = super().__new__(cls, f"P#{start.upper()} {kind.upper()} {count}")
        made.db = int(found[1] or 0)
        made.area = 0x84 if found[1] else {"I": 0x81, "Q": 0x82, "M": 0x83}[found[2].upper()]
        made.byte, made.bit, made.kind, made.count = int(found[3]), int(found[4]), kind.upper(), count
        made.size = cls.WIDTHS[made.kind] * count
        return made


def typed_value(declared, rest):
    """The value of a typed literal (T#2s -> 2000 ms, INT#5 -> 5), or None where the runner does not read it."""
    text = rest.replace("_", "")
    try:
        if declared in ("Time", "LTime", "S5Time"):
            negative, text = text.startswith("-"), text.lstrip("+-")
            if not re.fullmatch(f"(?:{DURATION.pattern})+", text, re.I):
                return None
            total = round(sum(float(n) * SCALE_MS[u.upper()] for n, u in DURATION.findall(text)), 6)
            total = int(total) if total == int(total) else total
            if declared == "S5Time":
                return None if negative else s5time(total)
            if declared == "Time" and total > 2147483647 + negative:
                return None
            return -total if negative else total
        if declared in DATES:
            return date_value(declared, rest.replace("_", ""))
        if declared in ("String", "WString", "Char", "WChar"):
            return None
        if declared == "Bool":
            return text.upper() in ("TRUE", "1")
        if declared in ("Real", "LReal"):
            return float(text)
        if "#" in text:  # INT#16#FF
            base, _, digits = text.partition("#")
            return int(digits, int(base))
        return int(text, 0) if text[:2].lower() in ("0x",) else int(text)
    except (ValueError, KeyError):
        return None


def parse(text):
    return Parser(text).blocks()
