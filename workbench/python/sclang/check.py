"""A quick look at SCL text while it is typed: structure and names. Not a compiler.

TIA is the authority on types and calls; what is reported here has to be certain enough not to
get in the way of correct code.
"""
import re

def nested_comment(depth=8):
    """A pattern for "(* ... *)" with comments inside: TIA nests them, so the first "*)" need not be the end."""
    plain = r"[^(*]|\((?!\*)|\*(?!\))"
    pattern = rf"\(\*(?:{plain})*\*\)"
    for _ in range(depth):
        pattern = rf"\(\*(?:{plain}|{pattern})*\*\)"
    return pattern


COMMENT = nested_comment()
# a typed literal ends where its value does: "T#5s-#x" and "INT#1..INT#3" are more than one token
LITERAL = r"""P\#[\w.]+
  | (?:D|DATE)\#\d+-\d+-\d+(?![\w:])
  | (?:L?TOD|L?TIME_OF_DAY)\#\d+:\d+(?::\d+(?:\.\d\w*)?)?
  | (?:DTL|L?DT|DATE_AND_TIME)\#\d+-\d+-\d+-\d+:\d+(?::\d+(?:\.\d\w*)?)?
  | L?REAL\#[+-]?\d[\d_]*(?:\.\d[\d_]*)?(?:[eE][+-]?\d+)?(?![\w\#])
  | [^\W\d]\w*\#[+-]?\w+(?:\#\w+)?(?:\.\d\w*)?"""
TOKEN = re.compile(rf"""
    (?P<space>\s+) | (?P<comment>//[^\n]* | {COMMENT} | /\*.*?\*/) | (?P<open>\(\* | /\*)
  | (?P<attribute>\{{(?:'(?:\$.|[^'$])*'|[^}}'])*\}})
  | (?P<string>(?:(?i:W?STRING|W?CHAR)\#)?'(?:\$.|[^'$\n])*') | (?P<local>\#(?:"[^"\n]*"|\w+)) | (?P<quoted>"[^"\n]*")
  | (?P<badquote>['"]) | (?P<number>\d[\w\#.]*?(?=\.\.) | \d[\w\#.]*) | (?P<word>(?i:{LITERAL}) | [^\W\d]\w*)
  | (?P<symbol>:= | => | <= | >= | <> | \.\. | \*\* | \+= | -= | \*= | /= | .)""", re.VERBOSE | re.DOTALL)

ASSIGNED = re.compile(r"[ \t]*(?::=|=>)")
DECLARATION = re.compile(r"[ \t]*:[^\n;]*;")  # "Name : Int;" declares a variable, it is no header line
BLOCKS = {"FUNCTION_BLOCK", "FUNCTION", "ORGANIZATION_BLOCK", "DATA_BLOCK", "TYPE"}
SECTIONS = {"VAR", "VAR_INPUT", "VAR_OUTPUT", "VAR_IN_OUT", "VAR_TEMP"}
STATEMENTS = {"IF": "THEN", "CASE": "OF", "FOR": "DO", "WHILE": "DO", "REPEAT": None, "STRUCT": None}
REST_OF_LINE = {"REGION", "END_REGION", "TITLE", "AUTHOR", "FAMILY", "NAME"}
ENDS = {"END_" + word for word in (*BLOCKS, *STATEMENTS, "VAR", "REGION")}  # another END_... is a name: a jump label, say
SEPARATORS = {";", "THEN", "DO", "ELSE", "OF", "BEGIN", ":", "REPEAT", "UNTIL"}


def known_names(details):
    """What the loaded project declares, from the project tree: names, and the members of its DBs."""
    names, members = set(), {}
    for detail in details.values():
        kind = (detail.get("edit") or {}).get("kind")
        if kind == "tags":
            names.update(row[0].lower() for row in detail.get("tags", []))
        name = detail["title"].split(" [")[0]
        if kind == "source":
            names.add(name.lower())
            found = {re.split(r"[.\[]", m["path"][len(name) + 1:])[0].lower()
                     for m in detail.get("members", []) if "path" in m and m["path"].startswith(name + ".")}
            if found and "[DB" in detail["title"]:
                members[name.lower()] = found
    return names, members


def tokens(text, report):
    line, start, skip = 1, 0, 0
    for match in TOKEN.finditer(text):
        kind, value = match.lastgroup, match.group()
        column = match.start() - start + 1
        if match.start() >= skip:
            if kind == "open":
                report(line, column, "this comment is not closed")
                return
            if kind == "badquote":
                report(line, column, f"{value} is not closed on this line")
                skip = text.find("\n", match.start()) % (len(text) + 1)
            elif kind == "word" and value.upper() in REST_OF_LINE and not text[start:match.start()].strip() \
                    and not ASSIGNED.match(text, match.end()) \
                    and not DECLARATION.match(text, match.end()):  # "NAME := x" in a call is not a header line
                skip = text.find("\n", match.start()) % (len(text) + 1)
                yield "word", value.upper(), line, column
            elif kind not in ("space", "comment", "attribute"):
                yield kind, value, line, column
        if "\n" in value:
            line += value.count("\n")
            start = match.start() + value.rindex("\n") + 1


def check(text, names=None, members=None):
    """[{line, column, severity, message}], in the order of the text."""
    found = []

    def report(line, column, message, severity="error"):
        found.append({"line": line, "column": column, "severity": severity, "message": message})

    text = text.replace("\r\n", "\n").lstrip("\ufeff")
    stream = list(tokens(text, report))
    opened, brackets, declared, used = [], [], set(), []
    body = outside = False
    since = None  # the tokens at this level after the last ":=" of this statement

    def undeclared():
        """Each block has its own names, so this runs at the end of each."""
        if block in ("FUNCTION_BLOCK", "FUNCTION", "ORGANIZATION_BLOCK"):
            for name, at, col in used:
                if name.lower() not in declared:
                    report(at, col, f"#{name} is not declared")
        used.clear()

    block, waiting = None, None  # waiting: (word, line, column) that still has to come
    for i, (kind, value, line, column) in enumerate(stream):
        word = value.upper() if kind in ("word", "symbol") else ""
        following = stream[i + 1][1] if i + 1 < len(stream) else ""
        previous = stream[i - 1][1] if i else ""
        if kind == "local" and previous != ".":  # TIA takes "DB".#member for "DB".member
            used.append((value[1:].strip('"'), line, column))
        if not body and kind in ("word", "quoted") and (following in (":", ",") or following.upper() == "AT"):
            declared.add(value.strip('"').lower())
            continue
        if previous == "." and kind == "word":
            if word in ENDS and line > stream[i - 1][2]:  # not a member: the name is still to be typed
                report(stream[i - 1][2], stream[i - 1][3], 'a name is missing after "."')
            else:
                word = ""  # a member, whatever it is called
        if waiting and word == waiting[0]:
            waiting = None
        if not opened and word not in BLOCKS and word not in ENDS and word != ";":
            if not outside:  # once for each stretch of it
                report(line, column, "code outside a block: TIA takes it only inside a FUNCTION_BLOCK (FB), a FUNCTION (FC) "
                                     "or an ORGANIZATION_BLOCK (OB)")
            outside = True
        elif word in BLOCKS:
            outside = False

        if word in ("(", "["):
            brackets.append((word, line, column))
        elif word in (")", "]"):
            if brackets and brackets[-1][0] == {")": "(", "]": "["}[word]:
                brackets.pop()
            else:
                report(line, column, f"{word} has no opening bracket")
        elif word == ";" and brackets:
            for bracket, at, col in brackets:
                report(at, col, f"{bracket} is not closed")
            brackets.clear()
        if word == ";" and waiting:
            report(waiting[1], waiting[2], f"{waiting[0]} is missing")
            waiting = None

        if word in BLOCKS and not opened:
            opened.append((word, line, column))
            block, body, declared = word, False, set()
            if i + 1 < len(stream):
                declared.add(following.strip('"').lower())  # a function's return value has its name
        elif word in SECTIONS or word in STATEMENTS:
            opened.append((word, line, column))
            if STATEMENTS.get(word):
                waiting = (STATEMENTS[word], line, column)
        elif word == "ELSIF":
            waiting = ("THEN", line, column)
        elif word == "REGION":
            opened.append((word, line, column))
        elif word in ENDS:
            wanted = SECTIONS if word == "END_VAR" else {word[4:]}
            if opened and opened[-1][0] in wanted:
                opened.pop()
            else:
                match = next((n for n in range(len(opened) - 1, -1, -1) if opened[n][0] in wanted), None)
                if match is None:
                    report(line, column, f"{word} has nothing to close")
                else:
                    for name, at, col in opened[match + 1:]:
                        report(at, col, f"{'END_VAR' if name in SECTIONS else 'END_' + name} is missing for this {name}")
                    del opened[match:]
            if word[4:] in ("IF", "CASE", "FOR", "WHILE", "REPEAT") and following != ";":
                report(line, column, f"';' expected after {word}", "warning")
        elif word == "BEGIN":
            body = True
        if word.startswith("END_") and word[4:] in BLOCKS and not opened:
            undeclared()
            block, body = None, False

        if body and not brackets:
            # two operands in a row, the second on a new line: the statement before was not ended
            if i and not waiting and kind in ("local", "quoted") and line > stream[i - 1][2]:
                last = stream[i - 1]
                if last[0] in ("local", "quoted", "number", "string") or last[1] in (")", "]", "^") or (
                        last[0] == "word" and i > 1 and stream[i - 2][1] == "."):
                    report(last[2], last[3], "';' is missing after this statement")
                    since = None
            if word == ":=":
                # "a := b := 0;" is correct: only something else between two ":=" means a ";" is gone
                if since is not None and not (len(since) % 2 and all(v == "." for v in since[1::2])):
                    report(line, column, "';' is missing before this statement")
                since = []
            elif word in SEPARATORS or word in ENDS or word == "REGION":
                since = None
            elif since is not None and word not in ("]", ")", "[", "^"):
                since.append(value)
        if body and kind == "quoted" and names and previous != ".":
            name = value[1:-1]
            if previous in ("(", ",") and following in (":=", "=>"):
                pass  # a parameter whose name is a keyword too: TIA writes it in quotes ("port" := 2000)
            elif name.lower() not in names:
                if following == "(":  # a call: no tag can be called, so with the whole project known it is no block
                    report(line, column, f'"{name}" is not a block of the project')
                else:
                    report(line, column, f'"{name}" is not in the project', "warning")
            elif (following == "." and i + 2 < len(stream) and (members or {}).get(name.lower())
                  and stream[i + 2][1].strip('"').lower() not in members[name.lower()]):
                report(stream[i + 2][2], stream[i + 2][3], f'"{name}" has no member {stream[i + 2][1]}', "warning")

    for name, at, col in opened:
        report(at, col, f"{'END_VAR' if name in SECTIONS else 'END_' + name} is missing for this {name}")
    for bracket, at, col in brackets:
        report(at, col, f"{bracket} is not closed")
    undeclared()
    return sorted(found, key=lambda d: (d["line"], d["column"]))
