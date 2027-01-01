"""Types and calls, offline. The rules for assignments, operators and literals are TIA's own answers
(tia_rules.json, measured); calls follow the interfaces of the project's blocks and a short table
of standard instructions. Whatever is not known for certain is not reported.
"""
import difflib
import json
import re
from pathlib import Path

from . import organization
from .flow import LEAVES, check_flow, literal
from .parser import DATES, ELEMENTARY, Block, parse

ABSOLUTE_MEMBER = re.compile(r"DB[XBWDL]\d+$")
RULES = json.loads(Path(__file__).with_name("tia_rules.json").read_text(encoding="utf-8"))
NOT_ASSIGNABLE = {k: set(v) for k, v in RULES.items()}  # "assign" | "literal" | operator -> {"A|B"}
MEASURED = set(RULES["types"]) if "types" in RULES else set()

INTEGERS = ["SInt", "Int", "DInt", "LInt", "USInt", "UInt", "UDInt", "ULInt"]
REALS = ["Real", "LReal"]
BITS = ["Byte", "Word", "DWord", "LWord"]
SIGNED = ["SInt", "Int", "DInt", "LInt"]
UNSIGNED = ["USInt", "UInt", "UDInt", "ULInt"]

# What TIA V21 does with names, measured by compiling each of them:
# refused as the name of a variable that is declared without quotes
REFUSED_DECLARATION = set("""ANY ARRAY AT BEGIN BLOCK_DB BLOCK_FB BLOCK_FC BLOCK_SDB BLOCK_SFB BLOCK_SFC BOOL BYTE CHAR CONSTANT COUNTER
    DATA_BLOCK DATE DATE_AND_TIME DINT DT DWORD END_CONST END_DATA_BLOCK END_FUNCTION END_FUNCTION_BLOCK
    END_ORGANIZATION_BLOCK END_STRUCT END_TYPE END_VAR FALSE FB1 FUNCTION FUNCTION_BLOCK INT LINT LREAL LWORD NAME
    NULL OF ORGANIZATION_BLOCK POINTER REAL REF_TO S5TIME SINT STRING STRUCT TIME TIME_OF_DAY TIMER TITLE TOD TRUE
    TYPE UDINT UINT ULINT USINT VAR VAR_IN_OUT VAR_INPUT VAR_OUTPUT VAR_TEMP VERSION VOID WCHAR WORD WSTRING""".split())
# Each of these, and the other words of workbench/probes/reserved-words, was tried: results.json there. TIA takes
# many that Siemens' SCL manual reserves (IF, AND, OK, ...), written with # where they are used.
# read as a data type where a variable is meant
TYPE_NAMES = set("COUNTER TIMER INT BOOL BYTE WORD REAL TIME DATE CHAR STRING S5TIME VOID ANY POINTER VARIANT".split())
# written alone, neither a tag nor a local variable of this name compiles (quoted or with # it does)
NOT_ALONE = TYPE_NAMES | set("""TON CTU TP R_TRIG ABS MIN MAX LIMIT SEL MOVE SIN ROUND LEN CONCAT IF THEN REGION
    BEGIN OF TO BY DO MOD AND NOT TRUE FALSE EN NULL RETURN EXIT CONTINUE GOTO""".split())
# refused as the name of a PLC tag
REFUSED_TAG = set("DTL R_TRIG IEC_TIMER IEC_COUNTER".split())

# name -> (inputs, required inputs, outputs {name: type})
TIMER = (("IN", "PT"), ("IN", "PT"), {"Q": "Bool", "ET": "Time"})
TIMER_TYPES = ("TON", "TOF", "TP")
INSTANCES = {
    "TON": TIMER, "TOF": TIMER, "TP": TIMER, "TON_TIME": TIMER, "TOF_TIME": TIMER, "TP_TIME": TIMER,
    "R_TRIG": (("CLK",), ("CLK",), {"Q": "Bool"}), "F_TRIG": (("CLK",), ("CLK",), {"Q": "Bool"}),
    # parameters from the TIA V21 help; which of them must be connected was not measured, so none is required
    "TONR": (("IN", "R", "PT"), (), {"Q": "Bool", "ET": "Time"}),
    "CTU": (("CU", "R", "PV"), (), {"Q": "Bool", "CV": "Int"}),
    "CTD": (("CD", "LD", "PV"), (), {"Q": "Bool", "CV": "Int"}),
    "CTUD": (("CU", "CD", "R", "LD", "PV"), (), {"QU": "Bool", "QD": "Bool", "CV": "Int"}),
}
# open user communication (S7-1500): parameters and outputs as TIA V21 compiled them in library/tcpframe
# (TCON, TSEND, TRCV, TDISCON), the others from the TIA help; none is required, as that was not measured
OUC = {
    "TCON": (("REQ", "ID", "CONNECT"), (), {"DONE": "Bool", "BUSY": "Bool", "ERROR": "Bool", "STATUS": "Word"}),
    "TDISCON": (("REQ", "ID"), (), {"DONE": "Bool", "BUSY": "Bool", "ERROR": "Bool", "STATUS": "Word"}),
    "TSEND": (("REQ", "ID", "LEN", "DATA", "ADDR"), (), {"DONE": "Bool", "BUSY": "Bool", "ERROR": "Bool", "STATUS": "Word"}),
    "TRCV": (("EN_R", "ID", "LEN", "ADHOC", "DATA", "ADDR"), (),
             {"NDR": "Bool", "BUSY": "Bool", "ERROR": "Bool", "STATUS": "Word", "RCVD_LEN": "UDInt"}),
    "TSEND_C": (("REQ", "CONT", "LEN", "CONNECT", "DATA", "ADDR", "COM_RST"), (),
                {"DONE": "Bool", "BUSY": "Bool", "ERROR": "Bool", "STATUS": "Word"}),
    "TRCV_C": (("EN_R", "CONT", "LEN", "ADHOC", "CONNECT", "DATA", "ADDR", "COM_RST"), (),
               {"DONE": "Bool", "BUSY": "Bool", "ERROR": "Bool", "STATUS": "Word", "RCVD_LEN": "UDInt"}),
}
for _name in ("TSEND_C", "TRCV_C"):  # a static a program may read (TIA V21 compiles it): the connection it opened
    OUC[_name][2]["S_CONID"] = "Word"
for _name, _start, _done in (("TUSEND", "REQ", "DONE"), ("TURCV", "EN_R", "NDR")):  # from here on by the TIA help, V20 and V21
    OUC[_name] = ((_start, "ID", "LEN", "DATA", "ADDR"), (), {_done: "Bool", "BUSY": "Bool", "ERROR": "Bool", "STATUS": "Word"})
OUC["TURCV"][2]["RCVD_LEN"] = "UDInt"
INSTANCES.update(OUC)
INSTANCES["SET_TIMEZONE"] = (("REQ", "TIMEZONE"), (), {"DONE": "Bool", "BUSY": "Bool", "ERROR": "Bool", "STATUS": "Word"})
for _name in ("READFROMARRAYDBL", "WRITETOARRAYDBL"):
    INSTANCES[_name] = (("REQ", "DB", "INDEX", "VALUE"), (), {"BUSY": "Bool", "DONE": "Bool", "ERROR": "Int"})
# the data types of the timers' and counters' instance DBs: the call names the instruction, "Timer_DB".TON(...)
INSTANCES["IEC_TIMER"] = (("IN", "PT"), (), {"Q": "Bool", "ET": "Time"})
INSTANCES["IEC_COUNTER"] = (("CU", "CD", "R", "LD", "PV"), (), {"QU": "Bool", "QD": "Bool", "Q": "Bool", "CV": "Int"})
# function blocks of TIA that need an instance, besides the ones above whose parameters are known
INSTANCE_ONLY = set(INSTANCES) | set("""PUT GET MB_CLIENT MB_SERVER MB_MASTER MB_SLAVE RDREC WRREC RALRM
    TMAIL_C PID_COMPACT PID_3STEP PID_TEMP TCONSETTINGS IP_CONF""".split())

# system data types that are structs: members as TIA V21 compiled them in library/tcpframe
SYSTEM_STRUCTS = {
    "IP_V4": {"ADDR": ("array", "Byte", [(1, 4)])},
    "TCON_IP_V4": {"INTERFACEID": "Word", "ID": "Word", "CONNECTIONTYPE": "Byte", "ACTIVEESTABLISHED": "Bool",
                   "REMOTEADDRESS": ("named", "IP_V4", False), "REMOTEPORT": "UInt", "LOCALPORT": "UInt"},
    # by the TIA help, V20 and V21
    "TADDR_PARAM": {"REM_IP_ADDR": ("array", "USInt", [(1, 4)]), "REM_PORT_NR": "UInt", "RESERVED": "Word"},
    "TIMETRANSFORMATIONRULE": {"BIAS": "Int", "DAYLIGHTBIAS": "Int",
                               **{f"{change}START{part}": "USInt" for change in ("DAYLIGHT", "STANDARD")
                                  for part in ("MONTH", "WEEK", "WEEKDAY", "HOUR", "MINUTE")}, "TIMEZONENAME": "String"},
    "CREF": {"BLOCK_TYPE": "Byte", "CB_NUMBER": "UInt", "OFFSET": "UDInt"},
    "NREF": {"AREA": "Byte", "DB_NUMBER": "UInt", "OFFSET": "UDInt"},
    "ERRORSTRUCT": {"ERROR_ID": "Word", "FLAGS": "Byte", "REACTION": "Byte", "CODE_ADDRESS": ("named", "CREF", False), "MODE": "Byte",
                    "OPERAND_NUMBER": "UInt", "POINTER_NUMBER_LOCATION": "UInt", "SLOT_NUMBER_SCOPE": "UInt",
                    "DATA_ADDRESS": ("named", "NREF", False)},
}
SYSTEM_STRUCT_NAMES = {"INTERFACEID": "InterfaceId", "ID": "ID", "CONNECTIONTYPE": "ConnectionType",
                       "ACTIVEESTABLISHED": "ActiveEstablished", "REMOTEADDRESS": "RemoteAddress",
                       "REMOTEPORT": "RemotePort", "LOCALPORT": "LocalPort", "ADDR": "ADDR", "BIAS": "Bias", "DAYLIGHTBIAS": "DaylightBias",
                       "TIMEZONENAME": "TimeZoneName",
                       **{f"{change}START{part}".upper(): f"{change}Start{part}" for change in ("Daylight", "Standard")
                          for part in ("Month", "Week", "Weekday", "Hour", "Minute")}}

# functions with named parameters: name -> (parameters, required, result type); compiled in library/tcpframe
NAMED = {
    "SERIALIZE": (("SRC_VARIABLE", "DEST_ARRAY", "POS"), ("SRC_VARIABLE", "DEST_ARRAY", "POS"), "Int"),
    "DESERIALIZE": (("SRC_ARRAY", "DEST_VARIABLE", "POS"), ("SRC_ARRAY", "DEST_VARIABLE", "POS"), "Int"),
    # by the TIA help, V20
    "ATH": (("IN", "N", "OUT"), ("IN", "N", "OUT"), "Word"),
    "HTA": (("IN", "N", "OUT"), ("IN", "N", "OUT"), "Word"),
    "READFROMARRAYDB": (("DB", "INDEX", "VALUE"), ("DB", "INDEX", "VALUE"), "Int"),
    "WRITETOARRAYDB": (("DB", "INDEX", "VALUE"), ("DB", "INDEX", "VALUE"), "Int"),
}

# other TIA instructions a call may name; a name in none of these tables is reported as a warning only
KNOWN = set("""MOVE MOVE_BLK MOVE_BLK_VARIANT UMOVE_BLK FILL_BLK UFILL_BLK SWAP SCALE_X NORM_X ROUND TRUNC CEIL FLOOR
    CONCAT LEFT RIGHT MID DELETE INSERT REPLACE FIND STRG_VAL VAL_STRG CHARS_TO_STRG STRG_TO_CHARS
    DECO ENCO MUX DEMUX EXPT NEG RD_SYS_T WR_SYS_T RD_LOC_T WR_LOC_T T_ADD T_SUB T_DIFF CONCAT_DATE_TOD CONCAT_DATE_LTOD
    GET_ERROR GET_ERR_ID RUNTIME PEEK POKE PEEK_BOOL POKE_BOOL POKE_BLK READ_DBL WRIT_DBL CREATE_DB DELETE_DB ATTR_DB
    TYPEOF TYPEOFELEMENTS IS_ARRAY COUNTOFELEMENTS LOWER_BOUND UPPER_BOUND VARIANTGET VARIANTPUT REF GEN_DIAG GET_DIAG
    DEVICESTATES MODULESTATES LED GET_IM_DATA DPRD_DAT DPWR_DAT D_ACT_DP LOG2GEO GEO2LOG IO2MOD RD_ADDR GETIO SETIO
    GETIO_PART SETIO_PART SRT_DINT ATTACH DETACH DIS_AIRT EN_AIRT QRY_CINT SET_CINT SRT_DINT CAN_DINT QRY_DINT
    GETSMCINFO RE_TRIGR STP SET_CLKS INIT_RD RD_DPAR RD_DPARA RD_DPARM WR_DPARM GET_NAME GETSTATIONINFO
    TRUNC_DINT TRUNC_SINT TRUNC_INT RESET_TIMER PRESET_TIMER
    PEEK_WORD PEEK_DWORD PEEK_LWORD WAIT UPDAT_PI UPDAT_PO
    DATALOGCREATE DATALOGOPEN DATALOGWRITE DATALOGCLOSE DATALOGCLEAR DATALOGDELETE DATALOGNEWFILE""".split())

# instructions TIA's instruction list names otherwise than SCL does; refused by V21 as "Invalid function"
OTHER_NAMES = {"T_COMBINE": "CONCAT_DATE_TOD(IN1 := a Date, IN2 := a Time_Of_Day)",
               "S_CONV": "the conversion by its data types, such as STRING_TO_INT(#text)",
               # Siemens' S7-1200 manual, V20, has these in T_CONV's SCL column; not tried in TIA
               "T_CONV": "the conversion by its data types, such as TIME_TO_DINT(#time)"}

ONE_NUMBER = ("SIN", "COS", "TAN", "ASIN", "ACOS", "ATAN", "SQRT", "SQR", "LN", "EXP", "FRAC")
FIXED = {**{n: (1, 1) for n in ONE_NUMBER}, "ABS": (1, 1), "LIMIT": (3, 3), "SEL": (3, 3), "SHL": (2, 2),
         "SHR": (2, 2), "ROL": (2, 2), "ROR": (2, 2), "MIN": (2, 32), "MAX": (2, 32), "LEN": (1, 1)}
KNOWN |= set(FIXED) | set(ONE_NUMBER) | set(NAMED)


def check_types(text, symbols):
    from .writes import mark_optimized  # here: writes needs this module while it loads
    """[{line, column, severity, message}] for the blocks in text, knowing what symbols knows."""
    blocks = parse(text)
    checker = Checker(symbols.with_blocks(blocks))
    own = {b.name.upper() for b in blocks}
    checker.folder = bool(set(symbols.blocks) - own) or bool(symbols.types)  # other files are known
    for block in blocks:
        checker.block_of(block)
    check_flow(checker, blocks, text)
    mark_optimized(blocks, text)
    for block in blocks:
        checker.found += organization.findings(block)
    return list({(d["line"], d["column"], d["message"]): d for d in checker.found}.values())


def assigned(nodes):
    """Upper-case names that the statements assign as a whole, at any depth."""
    found = set()
    for node in nodes:
        if node[0] == "assign":
            found |= {t[1][1].upper() for t in node[1] if t[0] == "ref" and not t[2]}
        elif node[0] == "if":
            for _, body in node[1]:
                found |= assigned(body)
            found |= assigned(node[2])
        elif node[0] in ("case", "for", "while"):
            found |= assigned(node[{"case": 2, "for": 3, "while": 2}[node[0]]])
    return found


def names_in(node):
    """Upper-case names of the block's own variables anywhere in an expression."""
    if isinstance(node, tuple) and node and node[0] == "ref":
        return {node[1][1].upper()} | set().union(*(names_in(step) for step in node[2]))
    if isinstance(node, (tuple, list)):
        return set().union(*(names_in(part) for part in node))
    return set()


def given(node):
    """Names that a call somewhere in this gets: an in-out or output may change them."""
    if not isinstance(node, (tuple, list)):
        return set()
    if isinstance(node, tuple) and node and node[0] == "call":
        return names_in(node[1:])
    return set().union(*(given(part) for part in node))


def referred(node):
    """Names of the variables a REF(...) somewhere in this refers to: writing "p^" changes them under another name."""
    if not isinstance(node, (tuple, list)):
        return set()
    if isinstance(node, tuple) and len(node) == 4 and node[0] == "ref" and node[1][1].upper() == "REF" \
            and node[1][0] == "word" and node[2] and node[2][0][0] == "call":
        return {a[2][1][1].upper() for a in node[2][0][1] if a[2][0] == "ref"}
    return set().union(*(referred(part) for part in node))


def dereferenced(node):
    return node[0] == "ref" and any(step[0] == "deref" for step in node[2])


def limited(condition):
    """What an AND of comparisons says of plain variables: ({NAME: [(operator, expression)]}, names it says more of)."""
    if condition[0] == "bin" and condition[1] in ("AND", "&"):
        (a, more_a), (b, more_b) = limited(condition[2]), limited(condition[3])
        return {name: a.get(name, []) + b.get(name, []) for name in {**a, **b}}, more_a | more_b
    if condition[0] == "bin" and condition[1] in TURNED:
        operator, left, right = condition[1:4]
        for name, sign, other in ((left, operator, right), (right, TURNED[operator], left)):
            if name[0] == "ref" and not name[2] and literal(name) is None and name[1][1].upper() not in names_in(other):
                if not names_in(other) or other[0] == "ref":
                    return {name[1][1].upper(): [(sign, other)]}, names_in(other)
    return {}, names_in(condition)


EXAMPLES = {"Date": "D#2027-01-31", "Time_Of_Day": "TOD#23:59:59.999", "LTime_Of_Day": "LTOD#23:59:59.999_999_999",
            "DTL": "DTL#2027-01-31-23:59:59", "Date_And_Time": "DT#2027-01-31-23:59:59", "LDT": "LDT#2027-01-31-23:59:59",
            "Time": "T#1h30m5s20ms", "LTime": "LT#1s20ms5us", "S5Time": "S5T#1m30s (up to 2h46m30s)"}
TURNED = {"<": ">", "<=": ">=", ">": "<", ">=": "<=", "=": "="}


class Checker:
    def __init__(self, symbols):
        self.symbols = symbols
        self.found = []
        self.current = None
        self.loops = 0
        self.ranges = {}  # variables whose values are known here: name -> (low, high, why); None: not known
        self.doubt = set()  # names an earlier IF looked at before it left: a later condition does not say it all
        self.referred = set()  # variables a reference may change: nothing is known of their values
        self.folder = False  # whether blocks of other files are known (a project folder, not one file alone)

    def report(self, pos, message, severity="error"):
        self.found.append({"line": pos[0], "column": pos[1], "severity": severity, "message": message})

    # ---- types ----
    def resolve(self, declared, seen=()):
        """("elem", name) | ("array", e) | ("struct", {NAME: Var}) | ("fb", Block) | ("instance", NAME) |
        ("ref_to", declared, what it refers to where only that is known) | None"""
        if declared is None:
            return None
        if isinstance(declared, str):
            return ("elem", declared)
        if declared[0] == "array":
            return ("array", declared[1], declared[2])
        if declared[0] == "struct":
            return declared
        if declared[0] == "ref_to":
            return ("ref_to", declared[1], None)
        _, name, quoted = declared
        key = name.upper()
        udt = self.symbols.types.get(key)
        if udt is not None and key not in seen:
            return self.resolve(udt.type, seen + (key,))
        block = self.symbols.blocks.get(key)
        if block is not None and block.kind == "FB":
            return ("fb", block)
        if not quoted and key in INSTANCES:
            return ("instance", key)
        if not quoted and key in SYSTEM_STRUCTS:
            from .parser import Var
            return ("struct", {k: Var(SYSTEM_STRUCT_NAMES.get(k, k), t, "MEMBER", (0, 0))
                               for k, t in SYSTEM_STRUCTS[key].items()})
        return None

    def target(self, reference):
        """What a ("ref_to", ...) refers to."""
        return reference[2] or self.resolve(reference[1])

    def declared_types(self, block):
        for (_, name, quoted), pos in block.types:
            key = name.upper()
            if quoted:
                if self.symbols.complete and key not in self.symbols.types and key not in self.symbols.blocks:
                    self.report(pos, f'data type "{name}" is not in the project', "warning")
            else:
                # system types are many; only a near miss of an elementary type is certainly a typo
                close = difflib.get_close_matches(key, ELEMENTARY, 1, 0.75)
                if close and key not in INSTANCES and not key.startswith(("IEC_", "T_", "TCON", "DT", "IP")) and "_" not in key:
                    self.report(pos, f"data type {name} is unknown (did you mean {ELEMENTARY[close[0]]}?)")

    # ---- blocks and statements ----
    def block_of(self, block):
        self.current, self.loops, self.ranges, self.doubt = block, 0, {}, set()
        for name, pos in block.duplicates:
            self.report(pos, f"{name} is declared twice", "warning")
        self.referred = referred(block.body)
        self.declared_types(block)
        for pos, message in getattr(block, "mistakes", []):
            self.report(pos, message)
        if block.kind in ("OB", "FB", "FC"):
            for name, pos in block.unquoted:
                if name.upper() in REFUSED_DECLARATION:
                    self.report(pos, f"{name} is a reserved word: TIA refuses a variable of this name")
                elif name.upper() in ("EN", "ENO"):
                    self.report(pos, f"{name} is the enable of every block: TIA does not find a variable of this name")
        for name, pos in block.members:  # measured for NAME in a data type; the others were tried as variables only
            if name.upper() == "NAME":
                self.report(pos, f'{name} is a reserved word: TIA refuses a member of this name. Write "{name}"')
            elif name.upper() in REFUSED_DECLARATION:
                self.report(pos, f'{name} is a reserved word: TIA refuses a variable of this name, so probably a member too. Write "{name}"', "warning")
        self.statements(block.body)

    def statements(self, nodes):
        for node in nodes:
            kind = node[0]
            if kind in ("if", "case", "while"):  # what they hold runs only sometimes
                outer = self.ranges
                self.compound(node)
                self.ranges = outer
                if any(f"'{word}'" in repr(node) for word in LEAVES):
                    self.ranges = {}
                    self.doubt |= names_in(node[1])
                self.forget(assigned([node]) | given(node))
                continue
            if kind == "assign":
                self.assignment(*node[1:4])
                self.forget(assigned([node]) | given(node))
                value = self.known(node[3]) if node[2] == ":=" and not self.current.jumps else None
                if value and value[0] is not None and value[0] == value[1]:
                    for target in node[1]:
                        if target[0] == "ref" and not target[2] and target[1][0] != "quoted":
                            self.ranges[target[1][1].upper()] = (value[0], value[0], "value")
            elif kind == "expr":
                self.expression(node[1])
                self.forget(given(node))
            elif kind == "label":
                self.ranges = {}
            elif kind == "for":
                counter = self.expression(node[1])
                if counter and counter[0] == "elem" and counter[1] not in INTEGERS:
                    self.report(node[1][3], f"a FOR counter is an integer, not {counter[1]}")
                for limit in node[2]:
                    self.expression(limit)
                changed = assigned([node]) | given(node[3]) | names_in(node[1])
                outer = {name: found for name, found in self.ranges.items() if name not in changed}
                self.count(node, outer)
                self.loop(node[3])
                self.ranges = outer
            elif kind in ("exit", "continue") and not self.loops:
                self.report(node[1], f"{kind.upper()} is allowed only inside a loop")

    def compound(self, node):
        if node[0] == "if":
            before, tested = self.ranges, set()
            for condition, body in node[1]:
                self.ranges = before
                self.condition(condition)
                self.ranges = self.guarded(condition, before, tested)
                tested |= names_in(condition)  # an ELSIF knows more of these than its own condition says
                self.statements(body)
            self.ranges = {}
            self.statements(node[2])
        elif node[0] == "case":
            self.expression(node[1])
            self.ranges = {}
            self.statements(node[2])
        else:
            repeat = getattr(node[3], "repeat", False)
            before = {} if repeat else {n: r for n, r in self.ranges.items() if n not in assigned([node]) | given(node)}
            self.ranges = {}
            self.condition(node[1])
            self.ranges = {} if repeat else self.guarded(node[1], before, set())
            self.loop(node[2])

    def forget(self, names):
        if self.ranges and names:
            self.ranges = {name: found for name, found in self.ranges.items() if name not in names}

    def guarded(self, condition, before, tested):
        """What is known where this condition holds: of the variables it compares with known values. Of the others
        nothing, though before knew it: a condition may be how the program keeps clear of the last value."""
        said, more = limited(condition)
        found = {}
        for name, limits in said.items():
            if name in more or name in tested or name in self.doubt:
                continue
            low, high, _ = before.get(name, (None, None, ""))
            for operator, other in limits:
                value = self.known(other)
                if not value or value[0] is None or value[0] != value[1]:
                    low = high = None
                    break
                value = value[0]
                if operator in (">", ">=", "="):
                    value_low = value + (operator == ">")
                    low = value_low if low is None else max(low, value_low)
                if operator in ("<", "<=", "="):
                    value_high = value - (operator == "<")
                    high = value_high if high is None else min(high, value_high)
            if (low is not None or high is not None) and (None in (low, high) or low <= high):
                found[name] = (low, high, "condition")
        return found

    def known(self, node):
        """The values an integer expression can have, as (low, high) with None for a side not known, or None."""
        value = literal(node)
        if value is not None:
            return (value, value)
        if node[0] == "ref" and not node[2] and node[1][0] != "quoted":
            name = node[1][1].upper()
            if name in self.referred:
                return None
            if name in self.ranges:
                return self.ranges[name][:2]
            constant = self.current.vars.get(name) if self.current else None
            if constant is not None and constant.section == "CONSTANT" and constant.init and literal(constant.init) is not None:
                return (literal(constant.init),) * 2
        if node[0] == "bin" and node[1] in ("+", "-"):
            a, b = self.known(node[2]), self.known(node[3])
            if a and b:
                b = b if node[1] == "+" else tuple(None if side is None else -side for side in b[::-1])
                return tuple(None if None in pair else sum(pair) for pair in zip(a, b))
        return None

    def count(self, node, outer):
        """Notes the range of a FOR counter when its limits are numbers and the body leaves it alone."""
        _, counter, limits, body = node[:4]
        values = [found[0] if found and found[0] == found[1] else None for found in map(self.known, limits)]
        name = counter[1][1].upper()
        self.ranges = dict(outer)
        if counter[2] or None in values or name in assigned(body):
            return
        first, last, step = values[0], values[1], values[2] if len(values) > 2 else 1
        if step and (last - first) * step >= 0:  # it runs at least once
            end = first + (last - first) // step * step
            self.ranges[name] = (min(first, end), max(first, end), "loop")

    def bounds(self, shown, ranges, indices):
        for index, limits in zip(indices, ranges):
            if not limits:
                continue
            low, high = limits
            value, found, severity = literal(index), None, "error"  # TIA refuses it too
            if value is not None and not low <= value <= high:
                found = f"index {value} is outside {shown} [{low}..{high}]"
            elif value is None and self.known(index):
                first, last = self.known(index)
                if first is not None and first < low or last is not None and last > high:
                    severity = "warning"  # TIA compiles it: it fails when it runs
                    why = self.ranges.get(index[1][1].upper(), ("", "", ""))[2] if index[0] == "ref" else "loop"
                    name = index[1][1] if index[0] == "ref" else "the index"
                    worst = last if last is not None and last > high else first
                    found = (f"{name} is {worst} here" if first == last else
                             f"the condition lets {name} be {worst}" if why == "condition" else
                             f"the loop takes {name} from {first} to {last}" if None not in (first, last) else
                             f"{name} can be {worst}") + f", outside {shown} [{low}..{high}]"
            if found:
                self.report(position(index), found, severity)

    def loop(self, body):
        self.loops += 1
        self.statements(body)
        self.loops -= 1

    def condition(self, node):
        found = self.expression(node)
        if found and found[0] == "elem" and found[1] != "Bool":
            self.report(position(node), f"a condition is a Bool, not {found[1]}")

    def assignment(self, targets, operator, value):
        source = self.expression(value)
        for target in targets:
            declared = self.expression(target, writing=True)
            if operator == ":=":
                self.assignable(declared, source, position(value))
            else:  # "a += b" is "a := a + b"
                result = self.binary(("bin", operator[0], target, value, position(value)))
                self.assignable(declared, result, position(value))

    def whole(self, a, b):
        """What to say when one side is a whole structure and the other a single value; else None."""
        for one, other in ((a, b), (b, a)):
            single = other and (other[0] == "lit" or other[0] == "elem" and other[1] in INTEGERS + REALS + BITS + ["Bool"])
            if one and one[0] == "struct" and single:
                fields = [v.name for v in one[1].values()]
                return "a whole structure and a single value do not go together" + \
                    (f": write one of its members (.{', .'.join(fields[:4])}{' …' if len(fields) > 4 else ''})" if fields else "")
        return None

    def reference_mixed(self, a, b):
        """What to say when a reference meets a value, or a reference to another data type; else None."""
        for one, other in ((a, b), (b, a)):
            if one and other and one[0] in ("ref_to", "null") and other[0] not in ("ref_to", "null"):
                return "NULL is for references (REF_TO) only" if one[0] == "null" else \
                    "a reference and a value do not go together: write ^ after the reference for the value it refers to, " \
                    "REF(...) for a reference to a variable"
        if a and b and a[0] == b[0] == "ref_to":
            x, y = self.target(a), self.target(b)
            if x and y and (x[0] == "elem" or y[0] == "elem") and x[:2] != y[:2]:
                return f"a reference to {self.named(x)} and one to {self.named(y)} do not go together"
        return None

    @staticmethod
    def named(found):
        return str(found[1]) if found[0] == "elem" else {"array": "an array", "ref_to": "a reference"}.get(found[0], "a structure")

    def assignable(self, target, source, pos):
        wrong = self.reference_mixed(target, source)
        if not wrong and target and source and target[0] == "ref_to" and source[0] == "null":
            wrong = "TIA does not let NULL be assigned: compare with it only (p = NULL)"  # measured, V21
        if wrong:
            return self.report(pos, wrong)
        wrong = self.whole(target, source)
        if wrong:
            return self.report(pos, wrong)
        if not target or not source or target[0] != "elem":
            return
        wanted = target[1]
        if source[0] == "elem":
            if f"{wanted}|{source[1]}" in NOT_ASSIGNABLE["assign"]:
                self.report(pos, f"{source[1]} cannot be converted implicitly to {wanted}")
            elif source[1] in REALS and wanted in INTEGERS:  # TIA accepts it (measured); the fraction goes
                self.report(pos, f"{source[1]} into {wanted}: TIA converts it implicitly and the fraction is lost; "
                                 f"write ROUND, TRUNC or {source[1].upper()}_TO_{wanted.upper()} to show it is meant", "warning")
            return
        elif source[0] == "lit":
            length = getattr(wanted, "length", None)
            if source[1] == "string" and length is not None and int(source[2]) > length:
                self.report(pos, f"the text has {int(source[2])} characters; {wanted}[{length}] holds {length}", "warning")
                return
            sample = representative(source[1], source[2])
            if wanted == "Bool" and source[1] == "Integer" and source[2] not in (0, 1):  # 0 and 1 are Bool values
                self.report(pos, f"{source[2]} does not fit Bool")
            elif sample and f"{wanted}|{sample}" in NOT_ASSIGNABLE["literal"]:
                shown = {"Integer": "an integer constant", "Decimal": "a floating-point constant",
                         "Bool": "a Bool constant", "string": "a text constant"}.get(source[1], "this constant")
                self.report(pos, f"{shown} does not fit {wanted}")

    # ---- expressions ----
    def expression(self, node, writing=False):
        """The type: ("elem", name), ("lit", kind, value), a composite, or None."""
        if node[0] == "lit":
            kind = node[1]
            if kind is None:
                return None
            if kind == "Null":
                return ("null",)
            if node[2] is None and kind in DATES:
                self.report(node[3], f"this is not a {kind} that exists: {EXAMPLES[kind]} is how one is written")
            if kind == "string" and getattr(node[2], "type", None):
                return ("elem", node[2].type)
            return ("lit", kind, node[2]) if kind in ("Integer", "Decimal", "Based", "Bool", "string") else ("elem", kind)
        if node[0] == "ref":
            return self.reference(node, writing)
        if node[0] == "un":
            found = self.expression(node[2])
            if node[1] == "NOT":
                return found if found and found[0] == "elem" else None
            return found
        if node[0] == "bin":
            return self.binary(node)
        return None

    def binary(self, node):
        _, operator, left, right, pos = node
        a, b = self.expression(left), self.expression(right)
        table = "=" if operator in ("=", "<>") else "<" if operator in ("<", ">", "<=", ">=") else \
            "AND" if operator in ("OR", "XOR") else operator
        compares = table in ("=", "<")
        result = ("elem", "Bool") if compares else None
        if not a or not b:
            return result
        wrong = self.reference_mixed(a, b) or self.whole(a, b)
        if not wrong and a[0] in ("ref_to", "null") and table != "=":
            wrong = f"references are compared with = and <> only, not {operator}"
        if not wrong and a[0] == b[0] == "ref_to":  # measured, V21
            wrong = "TIA does not compare two references, only a reference with NULL"
        if wrong:
            self.report(pos, wrong)
            return result
        if a[0] in ("ref_to", "null"):
            return result
        # a constant takes the type of the other side
        for first, second in ((a, b), (b, a)):
            if first[0] == "lit" and second[0] == "elem":
                if first[1] in ("Integer", "Decimal") and second[1] in ("Bool", "String", "WString", "Char", "WChar"):
                    bool_value = second[1] == "Bool" and first[1] == "Integer" and first[2] in (0, 1)
                    if bool_value and table in ("=", "AND"):
                        return result or second
                    self.report(pos, f"operator {operator} cannot combine {second[1]} and the number {first[2]}")
                    return result
                if first[1] == "Bool" and second[1] in INTEGERS + REALS:
                    self.report(pos, f"operator {operator} cannot combine {second[1]} and a Bool constant")
                    return result
                if compares:
                    return result
                if operator == "**":
                    return ("elem", "Real")
                if operator == "MOD" and second[1] in REALS:
                    self.report(pos, f"operator MOD needs integers, not {second[1]}")
                    return None
                sample = representative(first[1], first[2])
                return second if sample and f"{second[1]}|{sample}" not in NOT_ASSIGNABLE["literal"] else None
        if a[0] != "elem" or b[0] != "elem":
            return result
        x, y = a[1], b[1]
        if f"{x}|{y}" in NOT_ASSIGNABLE.get(table, ()):
            self.report(pos, f"operator {operator} cannot combine {x} and {y}")
            return result
        if compares:
            return result
        if operator == "**":  # the help: the result of a power is a floating-point number
            return ("elem", "LReal" if "LReal" in (x, y) else "Real")
        if x == y and x in INTEGERS + REALS + BITS + ["Bool", "Time", "LTime"]:
            return a
        for group in (REALS, SIGNED, UNSIGNED, BITS):
            if x in group and y in group:
                return ("elem", max(x, y, key=group.index))
        if {x, y} & set(REALS) and {x, y} <= set(INTEGERS + REALS):
            return ("elem", "LReal" if "LReal" in (x, y) else "Real")
        return None

    def reference(self, node, writing):
        _, (kind, name), steps, pos = node
        block, key = self.current, name.upper()
        found, rest, shown = None, steps, name
        writing = writing and not dereferenced(node)  # "p^ := 1" writes what p refers to, not p
        if kind == "word" and key in block.vars:
            broken = key in NOT_ALONE and not steps
            self.report(pos, f"write the local variable as #{block.vars[key].name}"
                        + (f": without # TIA does not read {name} as a variable" if broken else ""),
                        "error" if broken else "warning")
            kind = "local"
        if kind == "local":
            shown = "#" + name
            variable = block.vars.get(key)
            if variable:
                found = self.resolve(variable.type)
                if writing and variable.section == "CONSTANT":
                    self.report(pos, f"#{name} is a constant: it cannot be written")
                elif writing and variable.section == "VAR_INPUT":
                    self.report(pos, f"#{name} is an input: writing it has no effect outside the block", "warning")
            elif key == block.name.upper() and block.result:
                found = self.resolve(block.result)
        elif kind == "quoted":
            shown = f'"{name}"'
            other = self.symbols.blocks.get(key)
            if key.startswith("%DB"):  # %DB1.DBW0: a block by its number; writes.absolute_access judges the access
                found, width = None, ABSOLUTE_MEMBER.match(steps[0][1].upper()) if steps and steps[0][0] == "member" else None
                if not width:
                    self.report(pos, f"{name}: an address in the block is expected, such as {name}.DBW0")
                    return None
                wide, used = width[0][2], 2 if width[0][2] == "X" else 1
                shown = name + "".join(f".{step[1]}" for step in steps[:used])
                found, rest = self.resolve({"X": "Bool", "B": "Byte", "W": "Word", "D": "DWord", "L": "LWord"}[wide]), steps[used:]
            elif key.startswith("%"):  # %MW10: as wide as it says
                shown = name
                found = self.resolve("Bool" if "." in name else {"B": "Byte", "W": "Word", "D": "DWord", "L": "LWord"}[name[2]])
            elif key in self.symbols.tags:
                found = self.resolve(self.symbols.tags[key])
            elif other is not None and other.kind == "DB":
                if other.type is None:
                    found = ("struct", other.vars)
                elif isinstance(other.type, tuple) and other.type[0] == "named" and \
                        getattr(self.symbols.blocks.get(other.type[1].upper()), "kind", None) == "FB":
                    found = ("fb", self.symbols.blocks[other.type[1].upper()])
                else:
                    found = self.resolve(other.type)
            elif other is not None and steps and steps[0][0] == "call":
                if other.kind == "FC":
                    self.call(shown, other, steps[0], required=("VAR_INPUT", "VAR_OUTPUT", "VAR_IN_OUT"))
                    found, rest = self.resolve(other.result), steps[1:]
                else:
                    if other.kind == "FB":
                        self.report(pos, f'{shown} is an FB: call it through an instance, its instance DB '
                                         f'("{name}_DB"(...)) or a multi-instance (#{name.lower()}(...))')
                    self.arguments(steps[0])
                    return None
            elif other is None and not self.symbols.complete and self.folder:
                # without a tag table the structural check says nothing about quoted names; blocks are known
                if steps and steps[0][0] == "call":
                    self.report(pos, f"{shown} is not a block of this folder", "warning")
                    self.arguments(steps[0])
                    return None
                if steps and steps[0][0] == "member":
                    self.report(pos, f"{shown} is not a DB of this folder (and there is no tag table here)", "warning")
                    return None
        elif steps and steps[0][0] == "call":
            found, rest = self.instruction(key, pos, steps[0]), steps[1:]
        else:
            # "Counter := 1;" is not the tag "Counter" to TIA but the data type of that name
            if block.kind in ("OB", "FB", "FC") and not steps and (
                    key in TYPE_NAMES or (key in NOT_ALONE and key in self.symbols.tags)):
                meaning = "is a data type" if key in TYPE_NAMES else "means something else to TIA"
                hint = f'write the tag as "{name}"' if key in self.symbols.tags else "quote a tag, or write # before a local variable"
                self.report(pos, f"{name} without quotes {meaning}, not a variable: {hint}")
            if key not in self.symbols.tags or key in TYPE_NAMES or key in NOT_ALONE:
                return None
            found = self.resolve(self.symbols.tags[key])  # TIA puts the quotes there itself
        for n, step in enumerate(rest):
            if found and found[0] == "instance" and step[0] == "member" and step[1].upper() in INSTANCES \
                    and n + 1 < len(rest) and rest[n + 1][0] == "call":
                found = ("instance", step[1].upper())
                continue  # "#timer.TON(...)" is the same call as "#timer(...)"
            found, shown = self.step(found, step, shown)
        return found

    def step(self, found, step, shown):
        """The type one member, index, bit or call further on."""
        kind = step[0]
        if kind == "deref":
            if found and found[0] != "ref_to":
                self.report(step[1], f"{shown} is not a reference (REF_TO): it has no ^")
            return (self.target(found) if found and found[0] == "ref_to" else None), shown + "^"
        if found and found[0] == "ref_to":
            self.report(step[2], f"{shown} is a reference: write {shown}^ for what it refers to")
            found = None
        if kind == "index":
            for index in step[1]:
                self.expression(index)
            if found and found[0] == "array":
                self.bounds(shown, found[2], step[1])
            shown += "[..]"
            if not found:
                return None, shown
            if found[0] == "array":
                return self.resolve(found[1]), shown
            if found == ("elem", "String"):
                return ("elem", "Char"), shown
            if found[0] == "elem" and found[1] != "WString":
                self.report(step[2], f"{shown[:-4]} is a {found[1]}, not an array")
            return None, shown
        if kind == "slice":
            return (("elem", step[1]) if step[1] else None), shown
        if kind == "call":
            if found and found[0] == "fb":
                self.call(shown, found[1], step, required=("VAR_IN_OUT",))
            elif found and found[0] == "instance":
                self.standard_instance(found[1], step)
            else:
                self.arguments(step)
            return None, shown
        name, key, pos = step[1], step[1].upper(), step[2]
        member = f"{shown}.{name}"
        if not found:
            return None, member
        if ABSOLUTE_MEMBER.match(key):
            return None, member  # "DB".DBX0.0 is absolute access, judged by writes.absolute_access
        if found[0] == "struct":
            if key in found[1]:
                return self.resolve(found[1][key].type), member
            self.report(pos, f"{shown} has no member {name}")
        elif found[0] == "fb":
            variable = found[1].vars.get(key)
            if variable and variable.section not in ("VAR_TEMP", "CONSTANT"):
                return self.resolve(variable.type), member
            self.report(pos, f"{shown} has no member {name}")
        elif found[0] == "instance":
            outputs = INSTANCES[found[1]][2]
            if key in outputs:
                return ("elem", outputs[key]), member
            if key not in INSTANCES[found[1]][0]:
                self.report(pos, f"{shown} has no member {name}")
        elif found[0] == "elem" and found[1] not in ("DTL", "Date_And_Time", "String", "WString", "Void"):
            self.report(pos, f"{shown} is a {found[1]}: it has no member {name}")
        return None, member

    # ---- calls ----
    def arguments(self, step):
        return [self.expression(expression) for _, _, expression, _ in step[1]]

    def call(self, shown, block, step, required):
        """A block of the project, against its interface."""
        parameters = block.of("VAR_INPUT", "VAR_OUTPUT", "VAR_IN_OUT")
        by_name = {v.name.upper(): v for v in parameters}
        given = set()
        for name, operator, expression, pos in step[1]:
            actual = self.expression(expression, writing=operator == "=>")
            if name is None:
                if len(step[1]) == 1 and len(parameters) == 1:
                    given.add(parameters[0].name.upper())
                    self.assignable(self.resolve(parameters[0].type), actual, pos)
                else:
                    self.report(pos, f"name the parameters of the call of {shown}")
                    return
                continue
            variable = by_name.get(name.upper())
            if variable is None:
                self.report(pos, f"{shown} has no parameter {name}")
                continue
            given.add(name.upper())
            declared = self.resolve(variable.type)
            if operator == ":=" and variable.section == "VAR_OUTPUT":
                self.report(pos, f"{name} is an output: use =>")
            elif operator == "=>" and variable.section != "VAR_OUTPUT":
                self.report(pos, f"{name} is not an output: use :=")
            elif operator == ":=" and variable.section == "VAR_INPUT":
                self.assignable(declared, actual, position(expression))
        # an FB keeps an elementary in-out in its instance: TIA V21 compiles a call without it
        missing = [v.name for v in parameters if v.section in required and v.name.upper() not in given
                   and not (block.kind == "FB" and v.section == "VAR_IN_OUT" and isinstance(v.type, str))]
        if missing:
            self.report(step[2], f"the call of {shown} needs {', '.join(missing)}")

    def standard_instance(self, name, step):
        inputs, required, outputs = INSTANCES[name]
        given = set()
        for parameter, operator, expression, pos in step[1]:
            self.expression(expression, writing=operator == "=>")
            if parameter is None:
                continue
            key = parameter.upper()
            given.add(key)
            if key not in inputs and key not in outputs:
                self.report(pos, f"{name} has no parameter {parameter}")
        missing = [p for p in required if p not in given]
        if missing:
            self.report(step[2], f"the call of {name} needs {', '.join(missing)}")

    def instruction(self, key, pos, step):
        """A standard function. One not listed is a warning (TIA has more instructions than these tables);
        a function block called without an instance, or a conversion of no data type, is an error."""
        if key in INSTANCE_ONLY:
            self.arguments(step)
            self.report(pos, f"{key} is a function block: declare an instance (#t : {key if key not in TIMER_TYPES else key + '_TIME'};) "
                             f"and call #t(...)")
            return None
        if key in NAMED:
            parameters, required, result = NAMED[key]
            given = set()
            for name, operator, expression, at in step[1]:
                self.expression(expression, writing=operator == "=>")
                if name is None:
                    self.report(at, f"name the parameters of {key}: {', '.join(parameters)}")
                    return ("elem", result)
                if name.upper() not in parameters:
                    self.report(at, f"{key} has no parameter {name} (it has {', '.join(parameters)})")
                given.add(name.upper())
            missing = [p for p in required if p not in given]
            if missing:
                self.report(pos, f"the call of {key} needs {', '.join(missing)}")
            return ("elem", result)
        actual = self.arguments(step)
        if key == "REF":
            if len(step[1]) != 1 or step[1][0][2][0] != "ref":
                self.report(pos, "REF takes one variable")
                return None
            if dereferenced(step[1][0][2]):  # measured, V21
                self.report(pos, "TIA does not take REF of what another reference leads to: name the variable itself")
            return ("ref_to", None, actual[0])
        if key in OTHER_NAMES:
            self.report(pos, f"SCL has no {key}: write {OTHER_NAMES[key]}")
            return None
        # measured in V21, each with the message TIA gives
        if key in ("LOWER_BOUND", "UPPER_BOUND") and actual and actual[0] and actual[0][0] == "array" and all(actual[0][2] or (None,)):
            self.report(pos, f"{key} takes only an Array[*] parameter; the limits of this array are fixed, so write them (or a constant)")
        if key == "COUNTOFELEMENTS" and actual and actual[0] and actual[0][0] == "array":
            self.report(pos, "CountOfElements takes a Variant parameter, not an array itself")
        if key == "NORM_X" and len(step[1]) == 3 and all(a[2][0] == "lit" and a[2][1] in ("Integer", "Based", "Decimal") for a in step[1]):
            self.report(pos, "NORM_X with nothing but untyped constants: TIA cannot tell the data type, use a variable or a typed constant")
        kinds = [a[1] if a and a[0] == "elem" else None for a in actual]
        if key in FIXED:
            low, high = FIXED[key]
            if not low <= len(actual) <= high:
                self.report(pos, f"{key} takes {low}{'' if low == high else ' or more'} parameter{'s' if low != 1 else ''}, "
                                 f"not {len(actual)}")
                return None
        if key in ONE_NUMBER:
            if kinds[0] in ("Bool", "String", "Char", "Time"):
                self.report(pos, f"{key} needs a number, not {kinds[0]}")
            return ("elem", "LReal" if kinds[0] == "LReal" else "Real") if kinds[0] else None
        if key in ("ABS", "SHL", "SHR", "ROL", "ROR"):
            return actual[0] if kinds[0] else None
        source, _, target = key.partition("_TO_")
        if target and source in ELEMENTARY and target in ELEMENTARY:
            if len(actual) != 1:
                self.report(pos, f"{key} takes 1 parameter, not {len(actual)}")
            return ("elem", ELEMENTARY[target])
        if target and source and not key.startswith(("CHARS_", "STRG_")):
            wrong = [part for part in (source, target) if part not in ELEMENTARY]
            close = difflib.get_close_matches(wrong[0], ELEMENTARY, 1, 0.7) if wrong else []
            self.report(pos, f"{key}: {wrong[0]} is not a data type" + (f" (did you mean {ELEMENTARY[close[0]]}?)" if close else ""))
            return None
        if key not in KNOWN:
            close = difflib.get_close_matches(key, sorted(KNOWN), 1, 0.8)
            self.report(pos, f"{key} is not a block of the project nor an instruction this checker knows"
                             + (f" (did you mean {close[0]}?)" if close else ""), "warning")
        return None


def representative(kind, value):
    """The measured constant that stands for this one."""
    if kind == "Bool":
        return "TRUE"
    if kind == "Decimal":
        return "1.5"
    if kind == "string":
        return "'a'" if value == 1 else "'ab'"
    if kind == "Based":
        return "16#FF" if value is not None and value <= 255 else None
    if kind == "Integer" and value is not None:
        if value < 0:
            return "-1"
        return "1" if value <= 127 else "300" if 256 <= value <= 32767 else \
            "70000" if 65536 <= value <= 2**31 - 1 else "5000000000" if value > 2**32 else None
    return None


def position(node):
    return node[-1]
