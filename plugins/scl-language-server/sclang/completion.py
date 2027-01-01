"""Completion and signature help for SCL, UDT and DB sources, the way TIA Portal offers them: locals with "#",
globals in quotes, members after ".", parameters inside a call, data types in declarations, keywords, built-in
functions and snippets.

Lines and columns count from 1, columns in characters. The answers are LSP's shapes, except that a place to
replace is given as "replace": the number of characters before and after the cursor.
"""
import re
import xml.etree.ElementTree as ET

from . import navigate
from .check import COMMENT
from .parser import ELEMENTARY, parse
from .semantics import INSTANCES, NAMED, SIGNED, UNSIGNED, SYSTEM_STRUCTS, Checker

# LSP's CompletionItemKind
FUNCTION, FIELD, VARIABLE, CLASS, MODULE, KEYWORD, SNIPPET, CONSTANT, STRUCT = 3, 5, 6, 7, 9, 14, 15, 21, 22

LEX = re.compile(rf"""(?P<comment>//[^\n]*|{COMMENT}|\(\*.*\Z)|(?P<string>'(?:\$.|[^'$\n])*'?)
    |(?P<local>\#(?:"[^"\n]*"?|\w*))|(?P<quoted>"[^"\n]*"?)|(?P<word>[A-Za-z_]\w*)|(?P<number>\d[\w.#]*)
    |(?P<symbol>:=|=>|\.\.|<=|>=|<>|\S)""", re.X | re.S)

# name -> (parameters, result, what it does). Parameter names as TIA shows them.
BUILTINS = {
    "ABS": (("IN",), "like IN", "Absolute value."),
    "MIN": (("IN1", "IN2"), "like IN", "The smallest of the inputs (IN1, IN2, …)."),
    "MAX": (("IN1", "IN2"), "like IN", "The largest of the inputs (IN1, IN2, …)."),
    "LIMIT": (("MN", "IN", "MX"), "like IN", "IN held between MN and MX."),
    "SEL": (("G", "IN0", "IN1"), "like IN0", "IN0 when G is FALSE, IN1 when TRUE."),
    "MUX": (("K", "IN0", "IN1", "INELSE"), "like IN0", "The input number K, INELSE when K is out of range."),
    "SQR": (("IN",), "Real / LReal", "Square."), "SQRT": (("IN",), "Real / LReal", "Square root."),
    "LN": (("IN",), "Real / LReal", "Natural logarithm."), "EXP": (("IN",), "Real / LReal", "e to the power of IN."),
    "SIN": (("IN",), "Real / LReal", "Sine (radians)."), "COS": (("IN",), "Real / LReal", "Cosine (radians)."),
    "TAN": (("IN",), "Real / LReal", "Tangent (radians)."), "ASIN": (("IN",), "Real / LReal", "Arc sine."),
    "ACOS": (("IN",), "Real / LReal", "Arc cosine."), "ATAN": (("IN",), "Real / LReal", "Arc tangent."),
    "FRAC": (("IN",), "Real / LReal", "Fractional part."),
    "ROUND": (("IN",), "DInt", "Rounds to the nearest integer."), "TRUNC": (("IN",), "DInt", "Drops the fraction."),
    "CEIL": (("IN",), "DInt", "Rounds up."), "FLOOR": (("IN",), "DInt", "Rounds down."),
    "NORM_X": (("MIN", "VALUE", "MAX"), "Real", "VALUE scaled from MIN..MAX to 0.0..1.0."),
    "SCALE_X": (("MIN", "VALUE", "MAX"), "like MIN", "VALUE (0.0..1.0) scaled to MIN..MAX."),
    "SHL": (("IN", "N"), "like IN", "Shifts left by N bits."), "SHR": (("IN", "N"), "like IN", "Shifts right by N bits."),
    "ROL": (("IN", "N"), "like IN", "Rotates left by N bits."), "ROR": (("IN", "N"), "like IN", "Rotates right by N bits."),
    "LEN": (("IN",), "Int", "Current length of a string."),
    "CONCAT": (("IN1", "IN2"), "String", "Joins strings."),
    "LEFT": (("IN", "L"), "String", "The first L characters."), "RIGHT": (("IN", "L"), "String", "The last L characters."),
    "MID": (("IN", "L", "P"), "String", "L characters from position P."),
    "FIND": (("IN1", "IN2"), "Int", "Position of IN2 in IN1, 0 when not found."),
    "REF": (("IN",), "REF_TO", "A reference to the variable: p := REF(#x); then p^ is #x."),
    "MOVE_BLK": (("IN", "COUNT", "OUT"), "Void", "Copies COUNT array elements."),
    "FILL_BLK": (("IN", "COUNT", "OUT"), "Void", "Fills COUNT array elements with IN."),
}
CONVERTIBLE = ["Bool", "Byte", "Word", "DWord", *SIGNED[:3], *UNSIGNED[:3], "Real", "LReal"]
KEYWORDS = ("IF THEN ELSIF ELSE END_IF CASE OF END_CASE FOR TO BY DO END_FOR WHILE END_WHILE REPEAT UNTIL END_REPEAT "
            "EXIT CONTINUE RETURN REGION END_REGION AND OR XOR NOT MOD TRUE FALSE").split()
OPERATORS = "AND OR XOR NOT MOD TRUE FALSE NULL THEN DO OF TO BY".split()
DECLARATION_WORDS = "VAR VAR_INPUT VAR_OUTPUT VAR_IN_OUT VAR_TEMP END_VAR CONSTANT RETAIN STRUCT END_STRUCT Array BEGIN".split()
SYSTEM_TYPES = ["TON_TIME", "TOF_TIME", "TP_TIME", "IEC_TIMER", "R_TRIG", "F_TRIG", "IEC_COUNTER", "CTU", "CTD", "CTUD"]

I = "    "
CODE_SNIPPETS = [  # (label, what it is, body)
    ("IF", "IF … THEN … END_IF", f"IF ${{1:condition}} THEN\n{I}$0\nEND_IF;"),
    ("IFELSE", "IF … THEN … ELSE … END_IF", f"IF ${{1:condition}} THEN\n{I}$2\nELSE\n{I}$0\nEND_IF;"),
    ("IFELSIF", "IF … ELSIF … ELSE … END_IF", f"IF ${{1:condition}} THEN\n{I}$2\nELSIF ${{3:condition}} THEN\n{I}$4\nELSE\n{I}$0\nEND_IF;"),
    ("CASE", "CASE … OF … END_CASE", f"CASE ${{1:#selector}} OF\n{I}${{2:1}}:\n{I}{I}$3\n{I}ELSE\n{I}{I}$0\nEND_CASE;"),
    ("FOR", "FOR … TO … DO … END_FOR", f"FOR ${{1:#i}} := ${{2:0}} TO ${{3:10}} DO\n{I}$0\nEND_FOR;"),
    ("FORBY", "FOR … TO … BY … DO … END_FOR", f"FOR ${{1:#i}} := ${{2:0}} TO ${{3:10}} BY ${{4:2}} DO\n{I}$0\nEND_FOR;"),
    ("WHILE", "WHILE … DO … END_WHILE", f"WHILE ${{1:condition}} DO\n{I}$0\nEND_WHILE;"),
    ("REPEAT", "REPEAT … UNTIL … END_REPEAT", f"REPEAT\n{I}$0\nUNTIL ${{1:condition}}\nEND_REPEAT;"),
    ("REGION", "REGION … END_REGION", f"REGION ${{1:name}}\n{I}$0\nEND_REGION"),
]
DECLARATION_SNIPPETS = [(word, f"{word} … END_VAR", f"{word}\n{I}${{1:name}} : ${{2:Bool}};$0\nEND_VAR")
                        for word in ("VAR", "VAR_INPUT", "VAR_OUTPUT", "VAR_IN_OUT", "VAR_TEMP")] + [
    ("VAR CONSTANT", "VAR CONSTANT … END_VAR", f"VAR CONSTANT\n{I}${{1:NAME}} : ${{2:Int}} := ${{3:0}};$0\nEND_VAR"),
    ("STRUCT", "name : STRUCT … END_STRUCT", f"${{1:name}} : STRUCT\n{I}${{2:member}} : ${{3:Bool}};$0\nEND_STRUCT;"),
    ("REGION", "REGION … END_REGION", f"REGION ${{1:name}}\n{I}$0\nEND_REGION"),
]


def _block(kind, extra, inside):
    head = f'{kind} "${{1:name}}"{extra}\n{{ S7_Optimized_Access := \'TRUE\' }}\nVERSION : 0.1\n'
    return head + inside + f"\nEND_{kind}"


BLOCK_SNIPPETS = [
    ("FUNCTION_BLOCK", "a function block", _block("FUNCTION_BLOCK", "", f"{I}VAR_INPUT\n{I}END_VAR\n{I}VAR_OUTPUT\n{I}END_VAR\n{I}VAR\n{I}END_VAR\n\nBEGIN\n{I}$0")),
    ("FUNCTION", "a function", _block("FUNCTION", " : ${2:Void}", f"{I}VAR_INPUT\n{I}END_VAR\n{I}VAR_TEMP\n{I}END_VAR\n\nBEGIN\n{I}$0")),
    ("ORGANIZATION_BLOCK", "an organization block", _block("ORGANIZATION_BLOCK", "", f"\nBEGIN\n{I}$0")),
    ("DATA_BLOCK", "a global data block", _block("DATA_BLOCK", "", f"{I}VAR\n{I}{I}${{2:name}} : ${{3:Bool}};\n{I}END_VAR\n\nBEGIN")),
    ("TYPE", "a PLC data type", f'TYPE "${{1:name}}"\nVERSION : 0.1\n{I}STRUCT\n{I}{I}${{2:member}} : ${{3:Bool}};$0\n{I}END_STRUCT;\n\nEND_TYPE'),
]


def lex(text):
    """[(kind, value, start)] of the text, comments left out. The last comment or string left open is kept as
    ("open", …): the cursor is inside it."""
    found = []
    for match in LEX.finditer(text):
        kind, value = match.lastgroup, match.group()
        at_end = match.end() == len(text)
        if kind == "comment":
            if at_end and (value.startswith("//") or not value.endswith("*)")):
                found.append(("open", value, match.start()))
            continue
        if kind == "string" and at_end and (len(value) < 2 or not value.endswith("'")):
            kind = "open"
        found.append((kind, value, match.start()))
    return found


def bare(value):
    return value.lstrip("#").strip('"')


def quoted(name):
    return f'"{name}"'


def member(name):
    return name if re.fullmatch(r"[A-Za-z_]\w*", name) else quoted(name)


def escape(text):
    return text.replace("\\", "\\\\").replace("$", "\\$").replace("}", "\\}")


def shown(declared):
    if isinstance(declared, tuple) and declared[0] == "ref_to":
        return f"REF_TO {shown(declared[1])}"
    return navigate.shown(declared) if not isinstance(declared, tuple) or declared[0] != "array" else \
        "Array[" + ", ".join("*" if b is None else f"{b[0]}..{b[1]}" for b in declared[2]) + f"] of {navigate.shown(declared[1])}"


class Context:
    """The document up to the cursor, and everything declared around it."""

    def __init__(self, workspace, path, text, line, column):
        self.workspace, self.path = workspace, path
        lines = text.replace("\r\n", "\n").lstrip("\ufeff").split("\n")
        line = min(max(line, 1), len(lines))
        column = min(max(column, 1), len(lines[line - 1]) + 1)
        self.lines = lines
        self.before = "\n".join(lines[:line - 1] + [lines[line - 1][:column - 1]])
        self.line_before, self.after = lines[line - 1][:column - 1], lines[line - 1][column - 1:]
        self.tokens = lex(self.before)
        self.local = parse("\n".join(lines))
        own = {b.name.upper() for b in self.local}
        self.symbols = workspace.symbols(path).with_blocks(self.local)
        self.checker = Checker(self.symbols)
        inside = [b for b in self.local if b.pos[0] <= line]
        self.block = inside[-1] if inside else None
        self.where = self._where()
        if self.where == "top":
            self.block = None
        self.tags = {t["name"].upper(): t for t in navigate.tags(workspace, near=path)}
        self.own = own

    def _where(self):
        """"top" (outside blocks), "header" (of a block), "declarations" or "code"."""
        where, depth, kind = "top", 0, ""
        for token_kind, value, _ in self.tokens:
            word = value.upper()
            if token_kind != "word":
                continue
            if word in ("FUNCTION_BLOCK", "FUNCTION", "ORGANIZATION_BLOCK", "DATA_BLOCK", "TYPE"):
                where, kind, depth = "header", word, 0
            elif word in ("END_FUNCTION_BLOCK", "END_FUNCTION", "END_ORGANIZATION_BLOCK", "END_DATA_BLOCK", "END_TYPE"):
                where = "top"
            elif word in ("VAR", "VAR_INPUT", "VAR_OUTPUT", "VAR_IN_OUT", "VAR_TEMP", "STRUCT"):
                where, depth = "declarations", depth + 1
            elif word in ("END_VAR", "END_STRUCT"):
                depth -= 1
                where = "declarations" if depth > 0 else "header"
            elif word == "BEGIN":
                where = "code"
        return where

    # ---- names ----
    def locals(self):
        return list(self.block.vars.values()) if self.block else []

    def members(self, declared, depth=0):
        """[(Var, owner's name)] a value of this type has."""
        if depth > 8 or declared is None:
            return []
        found = self.checker.resolve(declared)
        if found is None:
            return []
        if found[0] == "struct":
            return [(v, "") for v in found[1].values()]
        if found[0] == "fb":
            return [(v, found[1].name) for v in found[1].vars.values() if v.section not in ("VAR_TEMP", "CONSTANT")]
        if found[0] == "instance":
            from .parser import Var
            inputs, _, outputs = INSTANCES[found[1]]
            return [(Var(n, instance_type(found[1], n), "VAR_INPUT", (0, 0)), found[1]) for n in inputs] + \
                [(Var(n, t, "VAR_OUTPUT", (0, 0)), found[1]) for n, t in outputs.items()]
        return []

    def block_type(self, block):
        """The type of what a global name of a block stands for."""
        if block.kind == "DB":
            return block.type if block.type is not None else ("struct", block.vars)
        return None

    def type_of(self, chain):
        """The declared type at the end of [(name token, what follows it: "[" an index, "^")], or None."""
        (kind, value), _ = chain[0]
        name = bare(value).upper()
        declared = None
        variable = next((v for v in self.locals() if v.name.upper() == name), None)
        if variable and kind != "quoted":
            declared = variable.type
        elif name in self.symbols.blocks:
            declared = self.block_type(self.symbols.blocks[name])
        elif name in self.symbols.tags:
            declared = self.symbols.tags[name]
        for position, ((_, part), after) in enumerate(chain):
            if position:
                found = next((v for v, _ in self.members(declared) if v.name.upper() == bare(part).upper()), None)
                if found is None:
                    return None
                declared = found.type
            for step in after:
                resolved = self.checker.resolve(declared)
                if not resolved or resolved[0] != ("array" if step == "[" else "ref_to"):
                    return None
                declared = resolved[1]
        return declared

    def chain_before(self, end):
        """The chain "a.b[i].c" that ends just before token number end: [((kind, value), after)], or [].
        after: "" or what stands between the name and the next ".", "[" for an index and "^" for itself."""
        chain, at = [], end - 1
        while at >= 0:
            after = ""
            while at >= 0 and self.tokens[at][1] in ("]", "^"):
                if self.tokens[at][1] == "^":
                    after, at = "^" + after, at - 1
                    continue
                depth = 0
                while at >= 0:
                    depth += {"]": 1, "[": -1}.get(self.tokens[at][1], 0)
                    at -= 1
                    if not depth:
                        break
                after = "[" + after
            if at < 0 or self.tokens[at][0] not in ("word", "local", "quoted"):
                return []
            chain.insert(0, ((self.tokens[at][0], self.tokens[at][1]), after))
            if at >= 1 and self.tokens[at - 1][1] == ".":
                at -= 2
                continue
            return chain
        return []

    def call(self):
        """(index of the "(" the cursor is inside, chain of what is called), or None."""
        depth = 0
        for at in range(len(self.tokens) - 1, -1, -1):
            value = self.tokens[at][1]
            if value == ";" and not depth:
                return None
            if value in (")", "]"):
                depth += 1
            elif value in ("(", "["):
                if depth:
                    depth -= 1
                elif value == "(":
                    chain = self.chain_before(at)
                    if chain and not (len(chain) == 1 and chain[0][0][0] == "word" and chain[0][0][1].upper() in KEYWORDS):
                        return at, chain
                    return None if not chain else None
        return None

    def signature(self, chain):
        """(name, [(parameter, type, section)], result, documentation) of what the chain calls, or None."""
        (kind, value), _ = chain[0]
        name = bare(value)
        if len(chain) == 1 and kind == "word":
            upper = name.upper()
            if upper in BUILTINS:
                parameters, result, doc = BUILTINS[upper]
                return upper, [(p, "", "VAR_INPUT") for p in parameters], result, doc
            if upper in NAMED:
                parameters, _, result = NAMED[upper]
                return upper, [(p, "", "VAR_INPUT") for p in parameters], result, ""
            found = re.fullmatch(r"(\w+?)_TO_(\w+)", upper)
            if found and found[1] in ELEMENTARY and found[2] in ELEMENTARY:
                return upper, [("IN", ELEMENTARY[found[1]], "VAR_INPUT")], ELEMENTARY[found[2]], "Converts the data type."
        block = None
        if len(chain) == 1 and kind != "local" and name.upper() in self.symbols.blocks:
            block = self.symbols.blocks[name.upper()]
            if block.kind == "DB":
                found = self.checker.resolve(block.type) if block.type is not None else None
                if not found:
                    return None
                if found[0] == "instance":
                    return self._instance(name, found[1])
                block = found[1] if found[0] == "fb" else None
        if block is None:
            found = self.checker.resolve(self.type_of(chain))
            if not found:
                return None
            if found[0] == "instance":
                return self._instance(name, found[1])
            if found[0] != "fb":
                return None
            block = found[1]
        parameters = [(v.name, shown(v.type), v.section) for v in block.vars.values()
                      if v.section in ("VAR_INPUT", "VAR_IN_OUT", "VAR_OUTPUT")]
        result = shown(block.result) if block.result else ""
        return block.name, parameters, result, f'{navigate.KIND_NAMES.get(block.kind, "block")} "{block.name}"'

    def _instance(self, name, kind):
        inputs, _, outputs = INSTANCES[kind]
        parameters = [(n, instance_type(kind, n), "VAR_INPUT") for n in inputs] + [(n, t, "VAR_OUTPUT") for n, t in outputs.items()]
        return kind, parameters, "", f"{kind} instance"

    # ---- documentation ----
    def comment(self, block, variable):
        """The // comment on the line that declares the variable."""
        path = self.path
        if block and block.name.upper() not in self.own:
            path = getattr(block, "file", None)
        lines = self.lines if path == self.path else None
        if lines is None or not variable.pos[0]:
            return ""
        found = re.search(r"//\s*(.*)", lines[variable.pos[0] - 1]) if variable.pos[0] <= len(lines) else None
        return found[1].strip() if found else ""


def instance_type(kind, parameter):
    return {"IN": "Bool", "PT": "Time", "CLK": "Bool", "CU": "Bool", "CD": "Bool", "R": "Bool", "LD": "Bool", "PV": "Int",
            "REQ": "Bool"}.get(parameter, "")


SECTION = {"VAR_INPUT": "input", "VAR_OUTPUT": "output", "VAR_IN_OUT": "in/out", "VAR_TEMP": "temporary", "VAR": "static",
           "CONSTANT": "constant", "MEMBER": "member"}


def item(label, kind, detail="", documentation="", insert=None, filter_text=None, sort="5", snippet=False, replace=(0, 0)):
    made = {"label": label, "kind": kind, "insertText": label if insert is None else insert, "sortText": f"{sort}{label.lower()}",
            "replace": replace, "filterText": filter_text or label}
    if detail:
        made["detail"] = detail
    if documentation:
        made["documentation"] = {"kind": "markdown", "value": documentation}
    if snippet:
        made["insertTextFormat"] = 2
    return made


def call_text(context, chain_text, signature):
    """The call as TIA writes it when a block is inserted: every parameter named, a tab stop each."""
    _, parameters, result, _ = signature
    parts = [f"{escape(member(name))} {'=>' if section == 'VAR_OUTPUT' else ':='} ${{{n}:{escape(type_) if type_ else name}}}"
             for n, (name, type_, section) in enumerate(parameters, 1)]
    text = escape(chain_text) + "(" + (",\n" + " " * 4).join(parts) + ")"
    return text + ("" if result and result != "Void" else ";") + "$0"


def signature_doc(signature):
    name, parameters, result, doc = signature
    rows = "\n".join(f"- `{p}`{' : ' + t if t else ''}  *{SECTION.get(s, '')}*" for p, t, s in parameters)
    return f"{doc}\n\n{rows}" + (f"\n\nreturns {result}" if result and result != "Void" else "")


def one_line(name, parameters, result):
    inside = ", ".join(f"{p}{' : ' + t if t else ''}" for p, t, _ in parameters)
    return f"{name}({inside})" + (f" : {result}" if result and result != "Void" else "")


def complete(workspace, path, text, line, column):
    """[CompletionItem] for the place of the cursor."""
    context = Context(workspace, path, text, line, column)
    tokens = context.tokens
    if tokens and tokens[-1][0] == "open":
        return []
    cursor = len(context.before)
    typed_kind, typed = "", ""
    if tokens and tokens[-1][0] in ("word", "local", "quoted", "number") and tokens[-1][2] + len(tokens[-1][1]) == cursor:
        typed_kind, typed = tokens[-1][0], tokens[-1][1]
        if typed_kind == "quoted" and len(typed) > 1 and typed.endswith('"'):
            return []  # just closed: nothing is being typed
    head = len(tokens) - bool(typed)  # tokens before what is being typed
    previous = tokens[head - 1][1] if head else ""
    after_quote = 1 if typed_kind == "quoted" and context.after.startswith('"') else 0
    replace = (len(typed), after_quote)
    if typed_kind == "number":
        return []

    # ---- members ----
    if previous == ".":
        chain = context.chain_before(head - 1)
        if not chain:
            return []
        declared = context.type_of(chain)
        out = []
        for n, (variable, owner) in enumerate(context.members(declared)):
            block = context.symbols.blocks.get(owner.upper())
            note = context.comment(block, variable)
            doc = f"**{variable.name}** : {shown(variable.type)}\n\n{SECTION.get(variable.section, '')}" + \
                (f" of `{owner}`" if owner else "") + (f"\n\n{note}" if note else "")
            out.append(item(variable.name, FIELD, shown(variable.type), doc, insert=member(variable.name),
                            sort=f"1{n:04d}", replace=replace))
        return out

    # ---- data types ----
    statement_start = max((n for n in range(head) if tokens[n][1] in (";",) or tokens[n][1].upper() in ("BEGIN", "THEN", "ELSE", "DO", "REPEAT")
                           or tokens[n][1].upper().startswith(("VAR", "END_", "STRUCT"))), default=-1) + 1
    statement = [t[1] for t in tokens[statement_start:head]]
    declaring = context.where == "declarations" or (context.where == "header" and context.block and context.block.kind == "FC")
    if declaring and (previous == ":" or (previous.upper() == "OF" and ":" in statement)):
        out = [item(name, KEYWORD, "elementary type", sort="1", replace=replace) for name in sorted(set(ELEMENTARY.values()) - {"Void"})]
        out += [item("Array", STRUCT, "Array[a..b] of …", insert="Array[${1:0}..${2:9}] of ${3:Bool}", snippet=True, sort="2", replace=replace),
                item("Struct", STRUCT, "anonymous structure", insert=f"Struct\n{I}${{1:member}} : ${{2:Bool}};\nEND_STRUCT", snippet=True, sort="2", replace=replace)]
        out += [item("REF_TO", KEYWORD, "a reference to a variable of this type", insert="REF_TO ${1:Int}", snippet=True, sort="2", replace=replace)]
        out += [item(name, CLASS, "system data type", sort="3", replace=replace) for name in SYSTEM_TYPES]
        out += [item(name, CLASS, "system data type", sort="4", replace=replace) for name in SYSTEM_STRUCTS]
        named = [(b.name, "PLC data type") for b in context.symbols.types.values()] + \
            [(b.name, "function block (an instance of it)") for b in context.symbols.blocks.values() if b.kind == "FB"]
        for name, what in named:
            out.append(item(quoted(name), STRUCT, what, insert=quoted(name), sort="0", replace=replace,
                            filter_text=quoted(name) if typed_kind == "quoted" else name))
        return out
    if declaring and previous not in (":=",) and context.where == "declarations":
        out = [item(w, KEYWORD, sort="6", replace=replace) for w in DECLARATION_WORDS] if not statement else []
        return out + ([item(label, SNIPPET, what, f"```scl\n{plain(body)}\n```", insert=body, snippet=True, sort="7", replace=replace)
                       for label, what, body in DECLARATION_SNIPPETS] if not statement else [])
    if context.where == "top":
        return [item(label, SNIPPET, what, f"```scl\n{plain(body)}\n```", insert=body, snippet=True, sort="1", replace=replace)
                for label, what, body in BLOCK_SNIPPETS]
    if context.where == "header":
        return [item(label, SNIPPET, what, f"```scl\n{plain(body)}\n```", insert=body, snippet=True, sort="1", replace=replace)
                for label, what, body in DECLARATION_SNIPPETS] + \
            [item(w, KEYWORD, sort="2", replace=replace) for w in ("BEGIN",)]

    # ---- code, and start values ----
    at_start = not statement and typed_kind in ("", "word") and not context.line_before[:len(context.line_before) - len(typed)].strip()
    out = []

    # parameters of the call the cursor is inside
    call = context.call()
    if call and previous in ("(", ",") and typed_kind in ("", "word"):
        signature = context.signature(call[1])
        if signature and signature[0] not in BUILTINS:
            given = {bare(tokens[n - 1][1]).upper() for n in range(call[0] + 1, head) if tokens[n][1] in (":=", "=>")}
            for n, (name, type_, section) in enumerate(signature[1]):
                if name.upper() in given:
                    continue
                arrow = "=>" if section == "VAR_OUTPUT" else ":="
                out.append(item(f"{name} {arrow}", FIELD, f"{type_}  {SECTION.get(section, '')}".strip(),
                                insert=f"{member(name)} {arrow} ", filter_text=name, sort=f"0{n:04d}", replace=replace))

    if typed_kind != "quoted":
        for variable in context.locals():
            type_ = shown(variable.type)
            note = context.comment(context.block, variable)
            doc = f"**#{variable.name}** : {type_}\n\n{SECTION.get(variable.section, '')} of `{context.block.name}`" + (f"\n\n{note}" if note else "")
            name = "#" + member(variable.name)
            out.append(item(name, CONSTANT if variable.section == "CONSTANT" else VARIABLE, type_, doc,
                            filter_text=name if typed_kind == "local" else variable.name, sort="1", replace=replace))
            found = context.checker.resolve(variable.type)
            if at_start and found and found[0] in ("fb", "instance"):
                signature = context.signature([(("local", name), "")])
                if signature:
                    out.append(item(f"{name}(…)", FUNCTION, f"call {signature[0]}", signature_doc(signature),
                                    insert=call_text(context, name, signature), filter_text=variable.name, snippet=True, sort="1", replace=replace))
    if typed_kind == "local":
        return out

    def filtered(name):
        return quoted(name) if typed_kind == "quoted" else name

    for block in context.symbols.blocks.values():
        name = quoted(block.name)
        if block.kind == "DB":
            found = context.checker.resolve(block.type) if block.type is not None else None
            what = f'instance of "{found[1].name}"' if found and found[0] == "fb" else \
                f"{found[1]} instance" if found and found[0] == "instance" else "data block"
            out.append(item(name, MODULE, what, filter_text=filtered(block.name), sort="2", replace=replace))
            if at_start and found and found[0] in ("fb", "instance"):
                signature = context.signature([(("quoted", name), "")])
                if signature:
                    out.append(item(f"{name}(…)", FUNCTION, f"call {signature[0]}", signature_doc(signature),
                                    insert=call_text(context, name, signature), filter_text=filtered(block.name),
                                    snippet=True, sort="2", replace=replace))
        elif block.kind == "FC":
            signature = context.signature([(("quoted", name), "")])
            result = shown(block.result) if block.result else "Void"
            if not at_start and result == "Void":
                continue
            out.append(item(name, FUNCTION, one_line(block.name, signature[1], result), signature_doc(signature),
                            insert=call_text(context, name, signature), filter_text=filtered(block.name), snippet=True,
                            sort="3", replace=replace))
    for tag in context.tags.values():
        address = tag["address"]
        out.append(item(quoted(tag["name"]), VARIABLE if address else CONSTANT, f"{tag['type']}  {address}".strip(),
                        f"**{quoted(tag['name'])}** : {tag['type']}\n\n{'tag at `' + address + '`' if address else 'user constant'}"
                        f" ({tag['path'].name})", filter_text=filtered(tag["name"]), sort="2", replace=replace))
    if typed_kind == "quoted":
        return out

    for name, (parameters, result, doc) in BUILTINS.items():
        if result == "Void" and not at_start:
            continue
        stops = ", ".join(f"${{{n}:{p}}}" for n, p in enumerate(parameters, 1))
        out.append(item(name, FUNCTION, one_line(name, [(p, "", "") for p in parameters], result), doc,
                        insert=f"{name}({stops})$0", snippet=True, sort="6", replace=replace))
    if "_" in typed:  # conversions are many: offered once their shape is being typed
        for source in CONVERTIBLE:
            for target in CONVERTIBLE:
                if source != target:
                    name = f"{source.upper()}_TO_{target.upper()}"
                    out.append(item(name, FUNCTION, f"{source} to {target}", insert=f"{name}($1)$0", snippet=True, sort="7", replace=replace))
    words = KEYWORDS if at_start else OPERATORS
    out += [item(w, KEYWORD, sort="8", replace=replace) for w in words]
    if at_start:
        out += [item(label, SNIPPET, what, f"```scl\n{plain(body)}\n```", insert=body, snippet=True, sort="4", replace=replace)
                for label, what, body in CODE_SNIPPETS]
    return out


def plain(body):
    """A snippet as it reads, for the preview."""
    return re.sub(r"\$\{\d+:([^}]*)\}", r"\1", body).replace("$0", "").replace("\\$", "$").replace("\\}", "}") \
        .replace("$1", "").replace("$2", "").replace("$3", "").replace("$4", "")


def signature_help(workspace, path, text, line, column):
    """SignatureHelp for the call the cursor is inside, or None."""
    context = Context(workspace, path, text, line, column)
    if context.where != "code" or (context.tokens and context.tokens[-1][0] == "open" and context.tokens[-1][1].startswith(("//", "(*"))):
        return None
    call = context.call()
    signature = call and context.signature(call[1])
    if not signature:
        return None
    name, parameters, result, doc = signature
    at, depth, commas, named = call[0], 0, 0, None
    for n in range(at + 1, len(context.tokens)):
        value = context.tokens[n][1]
        depth += {"(": 1, "[": 1, ")": -1, "]": -1}.get(value, 0)
        if not depth and value == ",":
            commas, named = commas + 1, None
        elif not depth and value in (":=", "=>"):
            named = bare(context.tokens[n - 1][1]).upper()
    active = next((n for n, p in enumerate(parameters) if p[0].upper() == named), None) if named else commas
    label = one_line(name, parameters, result)
    parts, at = [], len(name) + 1
    for p, type_, section in parameters:
        length = len(p) + (len(type_) + 3 if type_ else 0)
        parts.append({"label": [at, at + length], "documentation": SECTION.get(section, "")})
        at += length + 2
    return {"signatures": [{"label": label, "documentation": {"kind": "markdown", "value": doc}, "parameters": parts}],
            "activeSignature": 0, "activeParameter": min(active if active is not None else 0, max(0, len(parameters) - 1))}
