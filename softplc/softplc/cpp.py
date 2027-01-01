"""The C++ backend: the program as one C++ file, compiled to a native executable. Many times faster than the
interpreter, for long test runs and for code that does much each cycle.

    python -m softplc native <folder> [script.txt ...] [--cycles 100000] [--keep-cpp out.cpp]

An FC with a Variant or an Array[*] parameter is translated once for each data type it is given. AT overlays, "DB".DBW0
and PEEK/POKE work on a variable's bytes in S7's standard layout (memory.py), made for each access and put back.
The front end is the interpreter's (sclang), the run-time is cpp_runtime.hpp. What it cannot translate is refused by
name, never guessed: characters of a WString above 255,
Variant in an FB, tags of a PLC data type, extensions, CPU types, the sanitizer. Those need the interpreter. Test scripts are compiled
into the program. Communication (TCON ... TRCV_C, PUT, GET, Modbus) is in cpp_comm.hpp.

Needs a C++20 compiler: the one in the CXX variable, else g++ or clang++ on the path, else Visual Studio's.
"""
import ctypes
import hashlib
import os
import time
import re
import shutil
import subprocess
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from sclang.parser import Parser

from .instructions import Function
from .instructions.remote import partners
from .instructions.arraydb import NOT_ARRAY, same_type
from .instructions.control import KINDS, asks_for_error, handles_errors
from .instructions.convert import ATH_IN, ATH_OUT, HTA_IN, HTA_OUT, StringTo, usable
from .instructions.standard import Convert, Memory
from .layout import _Cursor
from .memory import Layout
from .scripts import parse_script
from .values import ALIASES, INTEGERS, MILLISECONDS, NANOSECONDS, REALS, REFERENCES, Array, Struct, Unsupported, default

HEADER = Path(__file__).with_name("cpp_runtime.hpp")
COMM = Path(__file__).with_name("cpp_comm.hpp")
TYPES = {"Bool": "bool", "SInt": "std::int8_t", "Int": "std::int16_t", "DInt": "std::int32_t", "LInt": "std::int64_t",
         "USInt": "std::uint8_t", "UInt": "std::uint16_t", "UDInt": "std::uint32_t", "ULInt": "std::uint64_t",
         "Byte": "std::uint8_t", "Word": "std::uint16_t", "DWord": "std::uint32_t", "LWord": "std::uint64_t",
         "Real": "float", "LReal": "double", "Time": "std::int32_t", "LTime": "std::int64_t", "Date": "std::uint16_t",
         "Time_Of_Day": "std::uint32_t", "LTime_Of_Day": "std::uint64_t", "LDT": "std::int64_t", "S5Time": "std::uint16_t", "Char": "Chr"}
BYTES = ("std::uint8_t", "std::int8_t", "Chr")
TEXTS = ("LEN", "LEFT", "RIGHT", "MID", "FIND", "CONCAT", "DELETE", "INSERT", "REPLACE")
CHARS = ("CHARS_TO_STRG", "STRG_TO_CHARS")
CLOCKS = {"RD_SYS_T": ("OUT",), "RD_LOC_T": ("OUT",), "WR_SYS_T": ("IN",), "WR_LOC_T": ("IN",),
          "T_ADD": ("IN1", "IN2"), "T_SUB": ("IN1", "IN2"), "T_DIFF": ("IN1", "IN2"), "CONCAT_DATE_TOD": ("IN1", "IN2"),
          "RUNTIME": ("MEM",), "DTL_TO_DATE": ("IN",), "DTL_TO_TOD": ("IN",), "DTL_TO_TIME_OF_DAY": ("IN",)}
CONVERSIONS = {"STRG_VAL": ("IN", "FORMAT", "P", "OUT"), "VAL_STRG": ("IN", "SIZE", "PREC", "FORMAT", "P", "OUT"),
               "S_CONV": ("IN", "OUT"), "MOVE_BLK_VARIANT": ("SRC", "COUNT", "SRC_INDEX", "DEST_INDEX", "DEST"),
               "RE_TRIGR": (), "ATH": ("IN", "N", "OUT"), "HTA": ("IN", "N", "OUT"), "WAIT": ("WT",), "INIT_RD": ("REQ",),
               "READFROMARRAYDB": ("DB", "INDEX", "VALUE"), "WRITETOARRAYDB": ("DB", "INDEX", "VALUE")}
ARRAY_DBL = ("ReadFromArrayDBL", "WriteToArrayDBL")
PEEKS = {"PEEK": "Byte", "PEEK_BOOL": "Bool", "PEEK_WORD": "Word", "PEEK_DWORD": "DWord", "PEEK_LWORD": "LWord"}
ON_VARIABLES = ("DEMUX", "RESET_TIMER", "PRESET_TIMER", "LOWER_BOUND", "UPPER_BOUND", "COUNTOFELEMENTS", "STP")
TCP = ("TCON", "TSEND", "TRCV", "TUSEND", "TURCV", "TDISCON", "TSEND_C", "TRCV_C", "PUT", "GET", "MB_SERVER", "MB_CLIENT")
SYSTEM = ("TON", "TOF", "TP", "TONR", "CTU", "CTD", "CTUD", "R_TRIG", "F_TRIG", "SET_TIMEZONE", *ARRAY_DBL, *TCP)
BITS = {"bool": 1, "std::int8_t": 8, "std::uint8_t": 8, "std::int16_t": 16, "std::uint16_t": 16, "std::int32_t": 32,
        "std::uint32_t": 32, "std::int64_t": 64, "std::uint64_t": 64}
WIDTHS = {"Bool": 1, "Byte": 8, "Word": 16, "DWord": 32}  # of a slice
SHIFTS = ("SHL", "SHR", "ROL", "ROR")
ABSOLUTE = re.compile(r"DB([XBWDL])(\d+)", re.I)
BLOCKS = ("MOVE_BLK", "UMOVE_BLK", "FILL_BLK", "UFILL_BLK")
ONE = {"ABS": "std::abs({})", "SQRT": "std::sqrt(double({}))", "EXP": "std::exp(double({}))", "LN": "std::log(double({}))",
       "SIN": "std::sin(double({}))", "COS": "std::cos(double({}))", "TAN": "std::tan(double({}))",
       "TRUNC": "conv<std::int64_t>(std::trunc(double({})))", "ROUND": "conv<std::int64_t>(double({}))",
       "CEIL": "conv<std::int64_t>(std::ceil(double({})))", "FLOOR": "conv<std::int64_t>(std::floor(double({})))", "MOVE": "{}",
       "ASIN": "std::asin(double({}))", "ACOS": "std::acos(double({}))", "ATAN": "std::atan(double({}))",
       "FRAC": "frac_(double({}))", "DECO": "deco_({})", "ENCO": "enco_({})"}
COMPARE = {"=": "==", "<>": "!=", "<": "<", ">": ">", "<=": "<=", ">=": ">="}


def mangle(name):
    return "m_" + re.sub(r"\W", lambda m: f"_{ord(m[0]):x}_", name.upper(), flags=re.ASCII)


def quoted(text):
    """A C++ string literal."""
    return '"' + "".join(c if " " <= c <= "~" and c not in '"\\?' else "".join(f"\\{b:03o}" for b in c.encode("utf-8"))
                         for c in text) + '"'


def text_literal(text):
    try:
        raw = text.encode("latin-1")
    except UnicodeEncodeError:
        raise Unsupported(f"the text {text!r}: a String holds one byte for a character") from None
    return f'std::string("{"".join(chr(b) if 32 <= b <= 126 and chr(b) not in chr(34) + chr(92) + "?" else f"{chr(92)}{b:03o}" for b in raw)}", {len(raw)})'


def literal(value):
    if isinstance(value, str):
        return text_literal(value)
    if isinstance(value, Struct):  # a DTL# literal
        us, rest = divmod(value.get("NANOSECOND"), 1000)
        if rest:
            raise Unsupported("a DTL with less than a microsecond in the C++ program")
        at = datetime(*(value.get(m) for m in ("YEAR", "MONTH", "DAY", "HOUR", "MINUTE", "SECOND")), us)
        return f"Moment{{{(at - datetime(1970, 1, 1)) // timedelta(microseconds=1)}LL}}"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return "std::numeric_limits<std::int64_t>::min()" if value == -(1 << 63) else f"std::int64_t({value}LL)"
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            raise Unsupported("an infinite or undefined constant")
        return repr(value)
    raise Unsupported(f"a constant {value!r} in C++")


class _Code:
    """A variable or a value in C++, with a sample of it from the interpreter: it says what has members, what is an
    instance and of which block."""

    def __init__(self, code, sample=None, type_=None):
        self.refers = type_[1] if isinstance(type_, tuple) and type_[0] == "ref_to" else None  # the type of what it refers to
        self.declared = type_
        if isinstance(type_, tuple) and type_[0] == "named":
            type_ = ALIASES.get(type_[1].upper())
        self.code, self.sample, self.type = code, sample, type_ if isinstance(type_, str) else None


class Translator:
    def __init__(self, cpu):
        """cpu: a softplc Cpu whose DBs are built (cpu.start() is not needed: nothing runs here)."""
        self.cpu, self.structs, self.declarations, self.count = cpu, {}, [], 0
        self.sites, self.block = ["?:0"], None  # "Block:line" of each statement: where a fault happened
        self.comm = False  # the program talks over TCP
        self.special, self.made = [], {}  # the FCs translated for the types they are given: (head, text); by key
        self.depth = 0
        self.addresses = {}  # %MW10 and the like, written in SCL
        self.views, self.used_dbs, self.peeks = {}, {}, False  # AT overlays; data blocks reached by the byte
        self.referring = []  # the data types a reference is being translated through
        self.refers_to_temp = self.lasting = ""  # REF of a call's own variable; a reference that outlives a call
        self.writing = False  # the reference being translated is only written to
        self.labels, self.jumps = [], False  # the labels a GOTO here can reach; does this block jump?
        if cpu.extensions:
            raise Unsupported("extensions in the C++ program")

    # ---- types ----
    def type_of(self, value, declared):
        if isinstance(value, Struct):
            if value.kind == "system":
                if value.block.name not in SYSTEM:
                    raise Unsupported(f"{value.block.name} in the C++ program")
                self.comm = self.comm or value.block.name in TCP
                return value.block.name + "_"
            if value.kind not in ("struct", "udt", "fb"):
                raise Unsupported(f"a {value.kind} data type in the C++ program")
            return self.struct(value)
        if isinstance(value, Array):
            if not value.items:
                raise Unsupported("an empty array")
            return f"Arr<{self.type_of(value.items[0], value.element)}, {value.low}, {len(value.items)}>"
        name = declared
        if isinstance(declared, tuple) and declared[0] == "ref_to":
            if str(declared[1]) in self.referring:
                raise Unsupported("a data type with a reference to itself in the C++ program")
            self.referring.append(str(declared[1]))
            found = f"Ref<{self.type_of(self.cpu.make(declared[1]), declared[1])}>"
            self.referring.pop()
            return found
        if isinstance(declared, tuple) and declared[0] == "named":
            name = ALIASES.get(declared[1].upper())
        if name == "WChar":  # the characters a byte holds: another one is Unsupported where it is written
            return "Chr"
        if name in ("String", "WString"):
            return f"Str<{min(getattr(declared, 'length', None) or 254, 254)}>"
        if not isinstance(name, str) or name not in TYPES:
            raise Unsupported(f"the data type {declared if isinstance(declared, str) else declared and declared[1]} in the C++ program")
        return TYPES[name]

    def struct(self, value):
        members = tuple((mangle(key), self.type_of(item, value.types[key])) for key, item in value.values.items())
        key = (getattr(value, "block", None) and value.block.name, members)
        if key not in self.structs:
            name = self.structs[key] = f"S{len(self.structs)}"
            self.declarations.append(f"struct {name} {{ {' '.join(f'{t} {m};' for m, t in members)} }};")
        return self.structs[key]

    def initial(self, path, value):
        """The assignments that give a zeroed variable its start values."""
        if isinstance(value, Struct):
            if value.kind == "system":
                return [f"{path} = {{}};"]  # its own start values: F_TRIG's memory is TRUE, a timer is not started
            return [line for key, item in value.values.items() for line in self.initial(f"{path}.{mangle(key)}", item)]
        if isinstance(value, Array):
            return [line for n, item in enumerate(value.items) for line in self.initial(f"{path}.v[{n}]", item)]
        return [f"store({path}, {literal(value)});"] if value else []

    # ---- names ----
    def target(self, node, scope):
        """A reference that is only written to, which GET_ERR_ID tells from reading."""
        self.writing = True
        try:
            return self.reference(node, scope)
        finally:
            self.writing = False

    def reference(self, node, scope):
        _, (kind, name), steps, pos = node
        writing, self.writing = self.writing, False  # not the indexes in it
        # in a block that asks for its errors, they are noted instead of thrown
        noted = f", errors, {'true' if writing else 'false'}" if self.block is not None and handles_errors(self.block) else ""
        if kind == "quoted" and name.upper().startswith("%DB"):
            name = self.cpu.numbered(int(name[3:]))
        cpu, key, steps = self.cpu, name.upper(), list(steps)
        if kind == "local":
            block, temps, instance = scope
            if block and key in block.vars and block.vars[key].overlay:
                found = self.overlay(block, block.vars[key], scope, pos)
            elif temps is not None and temps.has(name):
                found = _Code(f"t.{mangle(name)}", temps.values[key], temps.types[key])
            elif instance is not None and instance.has(name):
                found = _Code(f"self.{mangle(name)}", instance.values[key], instance.types[key])
            else:
                constant = block.vars.get(key) if block else None
                if constant is None or constant.section != "CONSTANT" or constant.init is None:
                    raise Unsupported(f"#{name} (line {pos[0]})")
                found = _Code(literal(cpu.interpreter.value(constant.init, _frame(block))), type_=constant.type)
        elif kind == "quoted" and key in cpu.dbs:
            found = _Code(f"db_{mangle(name)}", cpu.dbs[key])
        elif kind == "quoted" and key in cpu.program.tags:
            found = _Code(f"tag_{mangle(name)}", type_=cpu.program.tags[key].type)
            if key.startswith("%"):
                self.addresses[key] = cpu.program.tags[key]
        elif steps and steps[0][0] == "call":
            call = steps.pop(0)
            fc = cpu.program.block(name, ("FC",)) if kind == "quoted" else None
            found = self.call_fc(fc, call[1], scope) if fc else self.function(name, call[1], scope, pos)
        else:
            raise Unsupported(f"{name} (line {pos[0]})")
        if kind == "quoted" and key in cpu.dbs and steps and steps[0][0] == "member":
            width = ABSOLUTE.fullmatch(steps[0][1])
            if width and not cpu.dbs[key].has(steps[0][1]):
                found, steps = self.absolute(key, width, steps, pos)
        for n, step in enumerate(steps):
            if step[0] == "member":
                sample = found.sample
                if n == 0 and isinstance(sample, Array) and step[1].upper() == "THIS":
                    continue  # "DB".THIS[2] of an ARRAY data block
                if not isinstance(sample, Struct):
                    raise Unsupported(f"{name}.{step[1]} (line {pos[0]})")
                if step[1].upper() in sample.overlays:
                    raise Unsupported(f"the overlay {name}.{step[1]} from outside its block (line {pos[0]})")
                if sample.kind == "system" and n + 1 < len(steps) and steps[n + 1][0] == "call":
                    continue  # "IEC_Timer_DB".TON(...)
                found = _Code(f"{found.code}.{mangle(step[1])}", sample.get(step[1]), sample.types[step[1].upper()])
            elif step[0] == "index":
                for index in step[1]:
                    if not isinstance(found.sample, Array):
                        raise Unsupported(f"{name}: an index on a value that is not an array")
                    found = _Code(f"{found.code}.at({self.value(index, scope)}{noted})", found.sample.items[0], found.sample.element)
            elif step[0] == "call":
                found = self.call_instance(found, step[1], scope, pos)
            elif step[0] == "deref":
                if found.refers is None:
                    raise Unsupported(f"{name}: ^ on something that is not a reference (line {pos[0]})")
                found = _Code(f"deref({found.code}{noted})", cpu.make(found.refers), found.refers)
            elif step[0] == "slice":
                width, number = WIDTHS.get(step[1]), step[3]
                whole = BITS.get(TYPES.get(found.type))
                if not width or not whole or not 0 <= number < whole // width or found.code.startswith("part<"):
                    raise Unsupported(f"{name}: a slice its data type does not have (line {pos[0]})")
                found = _Code(f"part<{width}>({found.code}, {number * width})", type_=step[1])
            else:
                raise Unsupported(f"{step[0]} access (line {pos[0]})")
        return found

    def refer(self, arguments, scope, pos):
        """REF(x): the address of x, where x is a variable itself and not bytes that are put together for each access."""
        if len(arguments) != 1 or arguments[0][2][0] != "ref":
            raise Unsupported(f"REF without a variable (line {pos[0]})")
        found = self.reference(arguments[0][2], scope)
        if not found.code.startswith(("t.", "self.", "db_", "deref(")) or found.declared is None:
            raise Unsupported(f"REF (line {pos[0]}) of something else than a variable of a block or of a data block")
        if found.code.startswith("t."):
            self.refers_to_temp = self.refers_to_temp or f"{self.block.name}, line {pos[0]}"
        return _Code(f"refer({found.code})", type_=("ref_to", found.declared, False))

    def keeps(self, where, value, type_):
        """Notes a reference in a variable that lasts longer than the call that set it."""
        if isinstance(value, Struct):
            for key, item in value.values.items():
                self.keeps(where, item, value.types.get(key))
        elif isinstance(value, Array):
            self.keeps(where, value.items[0] if value.items else None, value.element)
        elif isinstance(type_, tuple) and type_[0] == "ref_to":
            self.lasting = self.lasting or where

    def overlay(self, block, var, scope, pos):
        """var AT target: the target's bytes read into a value of var's type for this statement, and written back
        when the statement changed it."""
        target = self.reference(("ref", ("local", var.overlay), [], pos), scope)
        key = (block.name, var.name, target.code.split(".")[0])
        if key not in self.views:
            sample = self.cpu.make(var.type)
            seen, whole = self.type_of(sample, var.type), self.type_of(target.sample, target.type)
            name = self.views[key] = f"View{len(self.views)}"
            write_whole = " ".join(self.layout(True, "target", target.sample, target.type, 0, pos))
            read_whole = " ".join(self.layout(False, "target", target.sample, target.type, 0, pos))
            write = " ".join(self.layout(True, "v", sample, var.type, 0, pos))
            read = " ".join(self.layout(False, "v", sample, var.type, 0, pos))
            self.declarations.append(
                f"struct {name} {{ {whole}& target; {seen} v{{}}; Bytes held, before;\n"
                f"  explicit {name}({whole}& t) : target(t) {{\n"
                f"    {{ Writer w(0); {write_whole} w.flat(held); }}\n"
                f"    {{ Reader r(held, 0); {read} }}\n"
                f"    {{ Writer w(0); w.load(held); {write} w.flat(before); }} }}\n"
                f"  {seen}& ref() {{ return v; }}\n"
                f"  ~{name}() {{\n"
                f"    Bytes after; {{ Writer w(0); w.load(held); {write} w.flat(after); }}\n"
                f"    if (after.v != before.v) {{ Reader r(after, 0); {read_whole} }} }} }};")
        sample = self.cpu.make(var.type)
        return _Code(f"{self.views[key]}({target.code}).ref()", sample, var.type)

    def absolute(self, key, width, steps, pos):
        """"DB".DBX2.3, .DBB0, .DBW2, .DBD4 and the steps after it."""
        number = self.db_number(key)
        letter, byte, used = width[1].upper(), int(width[2]), 1
        if letter == "X":
            bit = steps[1][1] if len(steps) > 1 and steps[1][0] == "member" else ""
            if not (bit.isdigit() and int(bit) < 8):
                raise Unsupported(f"{key}.{steps[0][1]} without a bit 0..7 (line {pos[0]})")
            return _Code(f"absolute<1>({number}, {byte}, {int(bit)})", type_="Bool"), steps[2:]
        bits, type_ = {"B": (8, "Byte"), "W": (16, "Word"), "D": (32, "DWord"), "L": (64, "LWord")}[letter]
        return _Code(f"absolute<{bits}>({number}, {byte})", type_=type_), steps[used:]

    def db_number(self, key):
        """The number PEEK and the generated code know a data block with standard access by; below 0 without one."""
        if key not in self.used_dbs:
            block = self.cpu.program.block(key, ("DB",))
            self.cpu.need_standard_access(block, f'the bytes of "{block.name}"')
            self.used_dbs[key] = int(self.cpu.program.number(block) or -(len(self.used_dbs) + 1))
        return self.used_dbs[key]

    def db_areas(self):
        """The functions that make a data block's bytes and read them back, for those the program reaches."""
        if self.peeks:  # any block with a number may be asked for
            for key in self.cpu.dbs:
                block = self.cpu.program.block(key, ("DB",))
                if block is None or not self.cpu.program.number(block):
                    continue
                try:
                    self.db_number(key)
                    Layout(self.cpu.dbs[key])
                except Unsupported:
                    self.used_dbs.pop(key, None)  # optimized, or with a timer in it: it has no addresses
        functions, init = [], ["db_areas.clear();"] if self.used_dbs else []
        for key, number in self.used_dbs.items():
            db, name = self.cpu.dbs[key], mangle(key)
            Layout(db)  # says what has no place in the layout
            write = " ".join(self.layout(True, f"db_{name}", db, None, 0, (0, 0)))
            read = " ".join(self.layout(False, f"db_{name}", db, None, 0, (0, 0)))
            functions.append(f"static void load_{name}(Bytes& b) {{ Writer w(0); {write} w.flat(b); }}\n"
                             f"static void save_{name}(Bytes& b) {{ Reader r(b, 0); {read} }}")
            init.append(f"db_areas[{number}] = {{load_{name}, save_{name}}};")
        return functions, init

    def peek(self, name, arguments, scope, pos):
        wanted = Memory.PARAMETERS[name]
        given = {(a[0] or "").upper(): a[2] for a in arguments if a[0]}
        nodes = [a[2] for a in arguments if not a[0]] or [given[n] for n in wanted if n in given]
        if len(nodes) != len(wanted):
            raise Unsupported(f"{name} needs {', '.join(wanted)} (line {pos[0]})")
        self.peeks = True
        values = [self.value(node, scope) for node in nodes]
        if name == "POKE_BLK":
            return _Code(f"poke_blk({', '.join(values)})")
        if name in Memory.WIDTH:
            return _Code(f"peek({', '.join(values)}, {Memory.WIDTH[name]})")
        if name == "PEEK_BOOL":
            return _Code(f"peek_bit({', '.join(values)})")
        if name == "POKE_BOOL":
            return _Code(f"poke_bit({', '.join(values)})")
        bits = INTEGERS.get(self.type_name(nodes[3], scope), (0,))[0]
        if not bits:
            raise Unsupported(f"POKE of a VALUE without a data type (line {pos[0]})")
        return _Code(f"poke({values[0]}, {values[1]}, {values[2]}, {bits // 8}, {values[3]})")

    def type_name(self, node, scope):
        """The elementary data type of an expression, or None: what SHL shifts within."""
        kind = node[0]
        if kind == "lit":
            return node[1] if node[1] in INTEGERS or node[1] in REALS or node[1] == "Bool" else None
        if kind == "un":
            return self.type_name(node[2], scope)
        if kind == "bin":
            if node[1] in COMPARE:
                return "Bool"
            found = [self.type_name(part, scope) for part in node[2:4]]
            if None in found:  # a number without a type takes the other side's
                plain = any(part[0] == "lit" and found[n] is None for n, part in enumerate(node[2:4]))
                return next((t for t in found if t), None) if plain else None
            return max(found, key=lambda t: (t in REALS, 64 if t == "LReal" else INTEGERS.get(t, (1,))[0]))
        if kind != "ref":
            return None
        _, (_, name), steps, _ = node
        if len(steps) == 1 and steps[0][0] == "call":
            block = self.cpu.program.block(name, ("FC",))
            if block is not None:
                return block.result if isinstance(block.result, str) else None
            found = self.cpu.registry.function(name)
            if isinstance(found, (Convert, StringTo)):
                return found.target
            if name.upper() in PEEKS:
                return PEEKS[name.upper()]
            if name.upper() in (*SHIFTS, "SWAP", "ABS"):
                given = next((a for a in steps[0][1] if a[0] is None or a[0].upper() == "IN"), None)
                return self.type_name(given[2], scope) if given else None
            return None
        return self.reference(node, scope).type

    # ---- calls ----
    def call_instance(self, instance, arguments, scope, pos):
        sample = instance.sample
        if not isinstance(sample, Struct) or sample.kind not in ("fb", "system"):
            raise Unsupported(f"a call of something that is not an instance (line {pos[0]})")
        if sample.kind == "system" and sample.block.name in ("PUT", "GET"):
            return self.transfer(instance, arguments, scope, pos)
        if sample.kind == "system" and sample.block.name in ARRAY_DBL:
            return self.array_dbl(instance, arguments, scope, pos)
        sections = {}
        if sample.kind == "fb":
            arguments = self.cpu.interpreter._named(sample.block, arguments)
            sections = self.cpu.instance(sample.block).sections
        lines, after = [f"auto& s = {instance.code};"], []
        data = {}  # the Variant parameters of TCON, TSEND and TRCV: handed to the call as they are
        members = sample.block.members if sample.kind == "system" else {}
        variants = [key for key, (type_, _) in members.items() if type_ == "Variant"]
        places = getattr(sample.block, "places", ()) if sample.kind == "system" else ()
        held = []  # MB_HOLD_REG, MB_DATA_PTR: the variable's bytes
        for name, operator, expression, _ in arguments:
            if name is None:
                raise Unsupported("a block call without parameter names")
            if name.upper() in places:
                _, most, get, put = self.held_bytes(expression, scope, pos)
                held.append(f"MB_Held{{{most}, {get(most)}, {put}}}")
                continue
            if name.upper() in variants:
                data[name.upper()] = self.variant(sample.block.name, name.upper(), expression, scope, pos)
                continue
            if members and name.upper() not in members:
                raise Unsupported(f"{sample.block.name}'s {name} (line {pos[0]}) in the C++ program")
            member = f"s.{mangle(name)}"
            if operator == "=>":
                after.append(f"store({self.target(expression, scope).code}, val({member}));")
                continue
            lines.append(f"store({member}, {self.value(expression, scope)});")
            if sections.get(name.upper()) == "VAR_IN_OUT":
                after.append(f"store({self.reference(expression, scope).code}, val({member}));")
        if len(held) != len(places):
            raise Unsupported(f"{sample.block.name} without {' and '.join(places)} (line {pos[0]}) in the C++ program")
        if len(data) != len(variants):
            raise Unsupported(f"{sample.block.name} without {' and '.join(variants)} (line {pos[0]}) in the C++ program")
        return _Code(f"([&]{{ {' '.join(lines)} run(s{''.join(', ' + data[key] for key in variants)}{''.join(', ' + one for one in held)}); {' '.join(after)} }}())")

    def array_db(self, name, given, scope, pos):
        """C++ for one element of an ARRAY data block into or out of a variable; an Int with why not."""
        write = name.startswith("Write")
        if any(key not in given or given[key][0] != "ref" for key in ("DB", "VALUE")):
            raise Unsupported(f"{name} needs DB, INDEX and VALUE, a variable (line {pos[0]})")
        array = self.reference(given["DB"], scope)
        if not any(array.sample is db for db in self.cpu.dbs.values()):
            raise Unsupported(f"{name}: a DB that the program chooses while it runs (line {pos[0]}) in the C++ program")
        if not isinstance(array.sample, Array):
            return f"std::int64_t({(0x8235 if name in ARRAY_DBL else NOT_ARRAY[name]) - 65536})"
        value = self.reference(given["VALUE"], scope)
        if not same_type(value.declared, array.sample.element):
            return f"std::int64_t({0x80B4 - 65536})"
        index = f"s.m_INDEX" if name in ARRAY_DBL else self.value(given["INDEX"], scope)
        return f"array_db<{'true' if write else 'false'}>({array.code}, {index}, {value.code})"

    def array_dbl(self, instance, arguments, scope, pos):
        name, members = instance.sample.block.name, instance.sample.block.members
        given = {(a[0] or "").upper(): a[2] for a in arguments}
        lines, after = [f"auto& s = {instance.code};"], []
        for key, operator, expression, _ in arguments:
            if (key or "").upper() in ("DB", "VALUE"):
                continue
            if not key or key.upper() not in members:
                raise Unsupported(f"{name}'s {key} (line {pos[0]}) in the C++ program")
            if operator == "=>":
                after.append(f"store({self.target(expression, scope).code}, val(s.{mangle(key)}));")
            else:
                lines.append(f"store(s.{mangle(key)}, {self.value(expression, scope)});")
        job = self.array_db(name, given, scope, pos)
        return _Code(f"([&]{{ {' '.join(lines)} array_dbl(s, [&]() -> std::int64_t {{ return {job}; }}); {' '.join(after)} }}())")

    def transfer(self, instance, arguments, scope, pos):
        """A call of PUT or GET: its parameters, and an S7Item for each ADDR_i with its SD_i or RD_i."""
        block = instance.sample.block
        write = block.name == "PUT"
        local = "SD" if write else "RD"
        given = {name.upper(): expression for name, _, expression, _ in arguments if name}
        lines, after = [f"auto& s = {instance.code};"], []
        for name, operator, expression, _ in arguments:
            if name is None:
                raise Unsupported("a block call without parameter names")
            if name.upper() in block.places:
                continue
            if name.upper() not in block.members:
                raise Unsupported(f"{block.name}'s {name} (line {pos[0]}) in the C++ program")
            member = f"s.{mangle(name)}"
            if operator == "=>":
                after.append(f"store({self.target(expression, scope).code}, val({member}));")
            else:
                lines.append(f"store({member}, {self.value(expression, scope)});")
        items = []
        for n in range(1, 5):
            address, held = given.get(f"ADDR_{n}"), given.get(f"{local}_{n}")
            if address is None and held is None:
                continue
            if address is None or held is None or address[0] != "lit" or address[1] != "Pointer" \
                    or address[2].area not in (0x81, 0x82, 0x83, 0x84):
                raise Unsupported(f"{block.name}: ADDR_{n} has to be a P# pointer into I, Q, M or a data block, "
                                  f"with {local}_{n} (line {pos[0]})")
            pointer = address[2]
            fits, get, put = self.local_bytes(held, pointer.size, scope, pos)
            items.append(f"{{{{{pointer.area}, {pointer.db}, {pointer.byte}, {pointer.bit}, {'true' if pointer.kind == 'BOOL' else 'false'}, "
                         f"{pointer.size}}}, {'true' if fits else 'false'}, {get}, {put}}}")
        if not items:
            raise Unsupported(f"{block.name} without ADDR_1 and {local}_1 (line {pos[0]})")
        return _Code(f"([&]{{ {' '.join(lines)} run(s, std::vector<S7Item>{{{', '.join(items)}}}); {' '.join(after)} }}())")

    def local_bytes(self, expression, count, scope, pos):
        """(do `count` bytes fit, C++ that gives them, C++ that takes them) for SD_i or RD_i."""
        fewest, most, get, put = self.held_bytes(expression, scope, pos)
        if not fewest <= count <= most:
            return False, "[]() -> S7Data { return {}; }", "[](const S7Data&) {}"
        return True, get(count), put

    def held_bytes(self, expression, scope, pos):
        """(fewest bytes, most, count -> C++ that gives them, C++ that takes them) of a variable in S7's standard
        layout, or of a P# pointer."""
        if expression[0] == "lit" and expression[1] == "Pointer":
            p = expression[2]
            self.peeks = True
            at = f"Memory m({p.area}, {p.db}); std::uint8_t* at = m.at({p.byte}, {p.size});"
            if p.kind == "BOOL":
                get = f"[&]() -> S7Data {{ {at} return {{std::uint8_t(*at >> {p.bit} & 1)}}; }}"
                put = (f"[&](const S7Data& in) {{ {at} *at = std::uint8_t((*at & ~(1 << {p.bit})) | ((in[0] & 1) << {p.bit})); "
                       "m.done(); }")
            else:
                get = f"[&]() -> S7Data {{ {at} return S7Data(at, at + {p.size}); }}"
                put = f"[&](const S7Data& in) {{ {at} std::copy(in.begin(), in.end(), at); m.done(); }}"
            return p.size, p.size, lambda count: get, put
        if expression[0] != "ref":
            raise Unsupported(f"data other than a variable or a P# pointer (line {pos[0]}) in the C++ program")
        found = self.reference(expression, scope)
        sample = found.sample
        value = sample if isinstance(sample, (Struct, Array)) else default(found.type or "")
        if value is None:
            raise Unsupported(f"the bytes of this variable (line {pos[0]}) in the C++ program")
        layout = Layout(value, None if isinstance(value, (Struct, Array)) else found.type)
        fewest = max((byte + (length if bit is None else 1) for byte, bit, _, length, _ in layout.fields), default=0)
        out = " ".join(self.layout(True, found.code, sample, found.type, 0, pos))
        back = " ".join(self.layout(False, found.code, sample, found.type, 0, pos))

        def get(count):
            return f"[&]() -> S7Data {{ Writer w(0); {out} Bytes b; w.flat(b); b.v.resize({count}); return b.v; }}"
        put = f"[&](const S7Data& in) {{ Bytes b; b.v = in; b.v.resize({layout.size}); Reader r(b, 0); {back} }}"
        return fewest, layout.size, get, put

    def variant(self, block, name, expression, scope, pos):
        if expression[0] == "ref":
            found = self.reference(expression, scope)
            sample = found.sample
            if name == "CONNECT" and isinstance(sample, Struct) and sample.has("RemoteAddress") and sample.has("ConnectionType"):
                return found.code
            if name == "DATA" and isinstance(sample, Array) and TYPES.get(found.sample.element) in BYTES:
                return found.code
            if isinstance(sample, Struct) and (name == "ADDR" and sample.has("REM_IP_ADDR") or name == "TIMEZONE" and sample.has("DaylightBias")):
                return found.code
        wanted = {"CONNECT": "a TCON_IP_v4", "ADDR": "a TADDR_Param", "TIMEZONE": "a TimeTransformationRule"}.get(name, "an Array of Byte or Char")
        raise Unsupported(f"{block}'s {name} other than {wanted} "
                          f"(line {pos[0]}) in the C++ program")

    def fc_frame(self, block):
        """The FC's parameters, temporaries and result, as the interpreter's call makes them."""
        local = self.cpu.temps(block, parameters=True)
        if isinstance(block.result, str) and block.result != "Void":
            local.add(block.name, block.result, default(block.result))
            local.sections[block.name.upper()] = "VAR_OUTPUT"
        elif isinstance(block.result, tuple) and block.result[0] == "ref_to":
            local.add(block.name, block.result, None)
            local.sections[block.name.upper()] = "VAR_OUTPUT"
        elif block.result is not None and block.result != "Void":
            raise Unsupported(f'"{block.name}" returns a {block.result}')
        for key, section in local.sections.items():
            if section in ("VAR_OUTPUT", "VAR_IN_OUT"):
                self.keeps(block.name, local.values.get(key), local.types.get(key))
        return local

    def open_parameters(self, block):
        """The parameters whose data type is the caller's: Variant and Array[*]."""
        def is_open(type_):
            return (isinstance(type_, tuple) and (type_[0] == "named" and type_[1].upper() in REFERENCES
                                                  or type_[0] == "array" and None in (type_[2] or [None])))
        return [key for key, var in block.vars.items() if var.section in ("VAR_INPUT", "VAR_IN_OUT") and is_open(var.type)]

    def call_fc(self, block, arguments, scope):
        arguments = self.cpu.interpreter._named(block, arguments)
        local = self.fc_frame(block)
        open_ = self.open_parameters(block)
        for key in open_:  # the data type is what this call gives
            actual = next((a[2] for a in arguments if a[0] and a[0].upper() == key), None)
            if actual is None or actual[0] != "ref":
                raise Unsupported(f'"{block.name}" without a variable for {key}')
            found = self.reference(actual, scope)
            if found.sample is None:
                raise Unsupported(f'"{block.name}": the data type of {key} is not known here')
            local.values[key], local.types[key] = found.sample, found.type or ("named", key, False)
        function = self.specialized(block, local) if open_ else f"fc_{mangle(block.name)}"
        lines, after = [f"{self.struct(local)} p{{}};", *self.initial("p", local)], []
        for name, operator, expression, _ in arguments:
            if name is None or name.upper() not in local.sections:
                raise Unsupported(f'a parameter of "{block.name}" that it does not have')
            member = f"p.{mangle(name)}"
            if operator != "=>":
                lines.append(f"store({member}, {self.value(expression, scope)});")
            if operator == "=>" or local.sections[name.upper()] == "VAR_IN_OUT" or name.upper() in open_:
                place = (self.target if operator == "=>" else self.reference)(expression, scope)
                after.append(f"store({place.code}, val({member}));")
        result = f"return p.{mangle(block.name)};" if local.has(block.name) else ""
        return _Code(f"([&]{{ {' '.join(lines)} {function}(p); {' '.join(after)} {result} }}())",
                     local.values.get(block.name.upper()), block.result)

    def specialized(self, block, local):
        """The FC translated for the data types of this call, once each."""
        struct = self.struct(local)
        bounds = tuple((key, value.low) for key, value in local.values.items() if isinstance(value, Array))
        key = (block.name, struct, bounds)
        if key in self.made:
            return self.made[key]
        self.depth += 1
        if self.depth > 16:
            raise Unsupported(f'"{block.name}" calls itself with new data types each time')
        name = self.made[key] = f"fc_{mangle(block.name)}_{len(self.made)}"
        kept = self.block, self.labels, self.jumps
        self.block, self.labels, self.jumps = block, [], False
        body = self.statements(block.body, (block, local, None))
        jumps = ("long jumps = 0;\n" if self.jumps else "") + ("LocalErrors errors;\n" if handles_errors(block) else "")
        self.block, self.labels, self.jumps = kept
        self.depth -= 1
        head = f"static void {name}({struct}& t)"
        self.special.append((head, f"{head} {{\n{jumps}{body}\n}}"))
        return name

    def function(self, name, arguments, scope, pos):
        upper = name.upper()
        if upper == "REF":
            return self.refer(arguments, scope, pos)
        found = self.cpu.registry.function(name)
        if upper in ("GET_ERR_ID", "GET_ERROR"):
            return self.local_error(upper, arguments, scope, pos)
        if upper in BLOCKS:
            return self.block_move(upper, arguments, scope, pos)
        if upper in Memory.PARAMETERS:
            return self.peek(upper, arguments, scope, pos)
        if upper in ("SERIALIZE", "DESERIALIZE"):
            return self.serialize(upper == "SERIALIZE", arguments, scope, pos)
        if upper in ON_VARIABLES:
            return self.on_variables(upper, arguments, scope, pos)
        if upper in CHARS:
            return self.characters(upper, arguments, scope, pos)
        if upper in CLOCKS or upper in CONVERSIONS:
            return self.system_function(upper, arguments, scope, pos)
        given = {(a[0] or "").upper(): self.value(a[2], scope) for a in arguments if a[0]}
        plain = [self.value(a[2], scope) for a in arguments if not a[0]]
        numbered = plain + [given[k] for k in sorted((k for k in given if re.fullmatch(r"IN\d+", k)), key=lambda k: int(k[2:]))]
        written = [a for a in arguments if not a[0] or a[0].upper() == "IN"]
        if isinstance(found, StringTo):
            return _Code(f"string_to<{TYPES[found.target]}>({(plain or [given.get('IN')])[0]})")
        if isinstance(found, Convert):
            if found.source not in TYPES and found.source != "WChar" or found.target not in TYPES and (
                    found.target, found.source) != ("WChar", "Char"):
                raise Unsupported(f"{found.name} in the C++ program")
            operand = (plain or [given.get("IN")])[0]
            if {found.source, found.target} <= {"Char", "WChar"}:
                return _Code(operand)
            if found.source in ("Char", "WChar"):
                operand = f"ord_({operand})"
            if found.source in NANOSECONDS and found.target not in MILLISECONDS:  # as instructions/standard.py
                operand = f"(static_cast<std::int64_t>({operand}) * 1000000LL)"
            elif found.target in NANOSECONDS and found.source not in MILLISECONDS:
                operand = f"(static_cast<std::int64_t>({operand}) / 1000000LL)"
            if found.target == "Char":
                return _Code(operand if found.source == "Char" and operand.startswith("chr_") else f"chr_({operand})")
            if {found.source, found.target} in ({"DWord", "Real"}, {"LWord", "LReal"}):  # the bits are copied
                return _Code(f"val(std::bit_cast<{TYPES[found.target]}>(static_cast<{TYPES[found.source]}>({operand})))")
            return _Code(f"val(conv<{TYPES[found.target]}>({operand}))")
        if isinstance(found, Function):
            if upper in SHIFTS:
                value = given.get("IN", plain[0] if plain else None)
                count = given.get("N", plain[1] if len(plain) > 1 else None)
                if value is None or count is None:
                    raise Unsupported(f"{upper} without IN and N (line {pos[0]})")
                kind = TYPES.get(self.type_name(written[0][2], scope)) if written else None
                if kind in ("bool", "float", "double"):
                    raise Unsupported(f"{upper} of a number that is not an integer or a bit string (line {pos[0]})")
                return _Code(f"shift<{kind or 'std::uint32_t'}, {upper}_>({value}, {count})")
            if upper == "SWAP" and written:
                kind = TYPES.get(self.type_name(written[0][2], scope))
                if BITS.get(kind, 0) < 16:
                    raise Unsupported(f"SWAP of something else than a Word, DWord or LWord (line {pos[0]})")
                return _Code(f"swap_<{kind}>({(plain or [given.get('IN')])[0]})")
            if upper == "MUX" and {"K", "INELSE"} <= given.keys():
                code = given["INELSE"]
                for n in reversed(range(sum(1 for k in given if re.fullmatch(r"IN\d+", k)))):
                    if f"IN{n}" not in given:
                        raise Unsupported(f"MUX: IN0, IN1, ... without a gap (line {pos[0]})")
                    code = f"(({given['K']}) == {n} ? ({given[f'IN{n}']}) : ({code}))"
                return _Code(code)
            if upper in ("MIN", "MAX") and len(numbered) >= 2:
                code = numbered[0]
                for other in numbered[1:]:
                    code = f"{upper.lower()}_({code}, {other})"
                return _Code(code)
            if upper in ONE and len(plain or [given.get("IN")]) == 1:
                return _Code(ONE[upper].format((plain or [given.get("IN")])[0]))
            if upper == "SQR":
                x = (plain or [given.get("IN")])[0]
                return _Code(f"(({x}) * ({x}))")
            if upper in TEXTS:
                return _Code(self.text(upper, given, plain, numbered, pos))
            names = {"LIMIT": ("MN", "IN", "MX"), "SEL": ("G", "IN0", "IN1"), "NORM_X": ("MIN", "VALUE", "MAX"),
                     "SCALE_X": ("MIN", "VALUE", "MAX")}.get(upper)
            if names:
                a, b, c = plain if len(plain) == 3 else [given[n] for n in names]
                return _Code({"LIMIT": f"max_({a}, min_({b}, {c}))", "SEL": f"(({a}) ? ({c}) : ({b}))",
                              "NORM_X": f"(({c}) != ({a}) ? double(({b}) - ({a})) / double(({c}) - ({a})) : 0.0)",
                              "SCALE_X": f"double(({b}) * (({c}) - ({a})) + ({a}))"}[upper])
        raise Unsupported(f"{name} (line {pos[0]}) in the C++ program")

    def local_error(self, name, arguments, scope, pos):
        if name == "GET_ERR_ID":
            return _Code("std::exchange(errors.id, 0)")
        found = self.reference(arguments[0][2], scope) if len(arguments) == 1 and arguments[0][2][0] == "ref" else None
        if found is None or not (isinstance(found.sample, Struct) and found.sample.has("ERROR_ID") and found.sample.has("CODE_ADDRESS")):
            raise Unsupported(f"GET_ERROR of something other than an ErrorStruct (line {pos[0]})")
        return _Code(f"get_error(errors, {found.code}, {KINDS.get(self.block.kind, 0)}, {self.cpu.program.number(self.block) or 0})")

    def hexadecimal(self, name, given, variable, count, scope, pos):
        """ATH and HTA: the variables as they are; a tag or a slice, which has no memory of its type, over a copy."""
        allowed = (ATH_IN, ATH_OUT) if name == "ATH" else (HTA_IN, HTA_OUT)

        def checked(key, kinds):
            node = given[key]
            if key == "IN" and node[0] == "lit":
                type_ = "String" if node[1] == "string" else node[1]
                if not usable(type_, None, kinds):
                    raise Unsupported(f"{name}: IN needs a data type (line {pos[0]})")
                value = self.value(node, scope)
                return value if type_ == "String" else f"static_cast<{TYPES[type_]}>({value})", type_
            found = variable(key)
            if not usable(found.type, found.sample.element if isinstance(found.sample, Array) else None, kinds):
                raise Unsupported(f"{name}: the data type of {key} (line {pos[0]})")
            return found.code, found.type
        (source, source_type), (target, type_) = checked("IN", allowed[0]), checked("OUT", allowed[1])
        if source.startswith(("tag_", "part<", "absolute<")):
            source = f"static_cast<{TYPES[source_type]}>(val({source}))"
        if target.startswith(("tag_", "part<", "absolute<")):
            return _Code(f"([&] {{ auto held = static_cast<{TYPES[type_]}>(val({target})); const auto status = {name.lower()}({source}, {count}, held); "
                         f"store({target}, held); return status; }}())")
        return _Code(f"{name.lower()}({source}, {count}, {target})")

    def address_tags(self):
        """The variables of the absolute addresses the program names: known once everything is translated."""
        for key, tag in self.addresses.items():
            byte, bit = divmod(tag.address.first, 8)
            yield f"static Tag<{TYPES[tag.type]}> tag_{mangle(key)}{{{tag.address.area}_area, {byte}, {bit}}};"

    def system_function(self, name, arguments, scope, pos):
        """The clock's functions and the string conversions: their parameters in the order of CLOCKS / CONVERSIONS."""
        wanted = CLOCKS.get(name, CONVERSIONS.get(name))
        given = {(a[0] or "").upper(): a[2] for a in arguments if a[0]}
        plain = [a[2] for a in arguments if not a[0]]
        if plain and not given:
            given = dict(zip(wanted, plain))
        if set(given) != set(wanted):
            raise Unsupported(f"{name} needs {', '.join(wanted) or 'no parameters'} (line {pos[0]}) in the C++ program")

        def variable(key):
            if given[key][0] != "ref":
                raise Unsupported(f"{name}: {key} has to be a variable (line {pos[0]})")
            return self.reference(given[key], scope)

        def value(key):  # a structure (a DTL) is handed on as it is
            if given[key][0] == "ref":
                found = self.reference(given[key], scope)
                return found.code if isinstance(found.sample, Struct) else f"val({found.code})"
            return self.value(given[key], scope)

        if name == "RE_TRIGR":
            return _Code("((void)0)")  # the C++ program has no cycle monitoring
        if name == "WAIT":
            return _Code(f"((void)({value('WT')}))")  # as without a CPU type: the clock moves between cycles
        if name == "INIT_RD":
            return _Code(f"init_rd({value('REQ')})")
        if name.endswith("ARRAYDB"):
            return _Code(self.array_db({"READFROMARRAYDB": "ReadFromArrayDB", "WRITETOARRAYDB": "WriteToArrayDB"}[name], given, scope, pos))
        if name in ("ATH", "HTA"):
            return self.hexadecimal(name, given, variable, value("N"), scope, pos)
        if name == "RUNTIME":
            return _Code(f"runtime_({variable('MEM').code})")
        if name in ("RD_SYS_T", "RD_LOC_T"):
            return _Code(f"read_clock({variable('OUT').code}, {'true' if name == 'RD_LOC_T' else 'false'})")
        if name in ("WR_SYS_T", "WR_LOC_T"):
            return _Code(f"write_clock({value('IN')}, {'true' if name == 'WR_LOC_T' else 'false'})")
        if name in ("T_ADD", "T_SUB"):
            return _Code(f"t_shift({value('IN1')}, {value('IN2')}, {1 if name == 'T_ADD' else -1})")
        if name == "T_DIFF":
            return _Code(f"t_diff({value('IN1')}, {value('IN2')})")
        if name.startswith("DTL_TO_"):
            return _Code(f"dtl_{'date' if name == 'DTL_TO_DATE' else 'tod'}({value('IN')})")
        if name == "CONCAT_DATE_TOD":
            return _Code(f"t_combine({value('IN1')}, {value('IN2')})")
        if name == "MOVE_BLK_VARIANT":
            source, target = variable("SRC"), variable("DEST")
            if not (isinstance(source.sample, Array) and isinstance(target.sample, Array)
                    and str(source.sample.element) == str(target.sample.element)):
                raise Unsupported(f"MOVE_BLK_VARIANT: two arrays of one data type (line {pos[0]})")
            return _Code(f"move_variant({source.code}, {value('COUNT')}, {value('SRC_INDEX')}, {value('DEST_INDEX')}, {target.code})")
        out = variable("OUT")
        kind = self.type_name(given["OUT"], scope) if out.type is None else out.type
        if name == "STRG_VAL":
            if kind not in TYPES or kind in ("Bool", "Char"):
                raise Unsupported(f"STRG_VAL into this variable (line {pos[0]}) in the C++ program")
            return _Code(f"strg_val({value('IN')}, {value('FORMAT')}, {value('P')}, {out.code})")
        if name == "VAL_STRG":
            position = variable("P").code
            number = value("IN")  # read as a signed 64-bit number: an unsigned one of that width is turned back
            if given["IN"][0] == "ref" and self.type_name(given["IN"], scope) in ("ULInt", "LWord"):
                number = f"static_cast<std::uint64_t>({number})"
            return _Code(f"val_strg({number}, {value('SIZE')}, {value('PREC')}, {value('FORMAT')}, {position}, {out.code})")
        source = given["IN"]
        text = source[0] == "lit" and source[1] == "string" or source[0] == "ref" and (
            isinstance(self.reference(source, scope).sample, str) or self.type_name(source, scope) in ("String", "Char"))
        if not text:
            raise Unsupported(f"S_CONV of a number to a string (line {pos[0]}): use VAL_STRG")
        return _Code(f"s_conv({value('IN')}, {out.code})")

    def serialize(self, writing, arguments, scope, pos):
        given = {(a[0] or "").upper(): a[2] for a in arguments}
        name = "Serialize" if writing else "Deserialize"
        wanted = ("SRC_VARIABLE", "DEST_ARRAY", "POS") if writing else ("SRC_ARRAY", "DEST_VARIABLE", "POS")
        if any(key not in given or given[key][0] != "ref" for key in wanted):
            raise Unsupported(f"{name} needs {', '.join(wanted)} (line {pos[0]})")
        first, second, position = (self.reference(given[key], scope) for key in wanted)
        variable, array = (first, second) if writing else (second, first)
        if not isinstance(array.sample, Array) or TYPES.get(array.sample.element) not in BYTES:
            raise Unsupported(f"{name}: an Array of Byte or Char is expected (line {pos[0]})")
        lines = self.layout(writing, variable.code, variable.sample, variable.type, 0, pos)
        if writing:
            return _Code(f"([&]() -> std::int64_t {{ Writer w(val({position.code})); {' '.join(lines)} "
                         f"if (!w.into({array.code})) return -32588; store({position.code}, w.byte); return 0; }}())")
        return _Code(f"([&]() -> std::int64_t {{ Reader r({array.code}, val({position.code})); "
                     f"try {{ {' '.join(lines)} }} catch (const Short&) {{ return -32588; }} "
                     f"r.to_byte(); store({position.code}, r.byte); return 0; }}())")

    def layout(self, writing, code, sample, type_, depth, pos):
        """The statements that write (w) or read (r) a variable of this shape."""
        side = "w" if writing else "r"
        if isinstance(sample, Struct) and sample.kind in ("struct", "udt", "fb"):
            if code.startswith("View"):
                raise Unsupported(f"Serialize or Deserialize of an AT overlay (line {pos[0]})")
            members = [line for key, item in sample.values.items() if not key.startswith("_")
                       for line in self.layout(writing, f"{code}.{mangle(key)}", item, sample.types[key], depth, pos)]
            return [f"{side}.to_word();", *members, f"{side}.to_word();"]
        if isinstance(sample, Array):
            if code.startswith("View"):
                raise Unsupported(f"Serialize or Deserialize of an AT overlay (line {pos[0]})")
            inner = self.layout(writing, f"e{depth}", sample.items[0], sample.element, depth + 1, pos)
            return [f"{side}.to_word();", f"for (auto& e{depth} : {code}.v) {{ {' '.join(inner)} }}", f"{side}.to_word();"]
        if isinstance(type_, tuple) and type_[0] == "named":
            type_ = ALIASES.get(type_[1].upper())
        cpp_type = TYPES.get(type_) if isinstance(type_, str) else None
        if code.startswith(("tag_", "part<", "absolute<")) or not (cpp_type or type_ in ("String", "WString", "WChar")):
            raise Unsupported(f"Serialize or Deserialize of this variable (line {pos[0]})")
        if type_ == "Bool":
            return [f"w.flag({code});" if writing else f"{code} = r.flag();"]
        if cpp_type in BYTES:
            return [f"w.one(static_cast<std::uint8_t>({code}));" if writing else f"{code} = static_cast<{cpp_type}>(r.one());"]
        how = "text" if type_ == "String" else "wide" if type_ in ("WString", "WChar") else "nano" if type_ in NANOSECONDS else "num"
        return [f"{side}.{how}({code});"]

    def on_variables(self, name, arguments, scope, pos):
        """The instructions that take a variable itself, not its value."""
        given = {(a[0] or "").upper(): a[2] for a in arguments if a[0]}
        plain = [a[2] for a in arguments if not a[0]]
        refused = Unsupported(f"{name} as it is called (line {pos[0]}) in the C++ program")
        if name == "STP":
            return _Code('([]{ throw Fault{"STP: the program put the CPU in STOP"}; }())')
        if name == "DEMUX":
            if not {"K", "IN"} <= given.keys():
                raise refused
            code = f"const auto k = {self.value(given['K'], scope)}; const auto in = {self.value(given['IN'], scope)};"
            outputs = sorted((int(k[3:]), v) for k, v in given.items() if re.fullmatch(r"OUT\d+", k))
            chain = [f"if (k == {n}) {{ store({self.reference(v, scope).code}, in); }}" for n, v in outputs]
            if "OUTELSE" in given:
                chain.append(f"{{ store({self.reference(given['OUTELSE'], scope).code}, in); }}")
            return _Code(f"([&]{{ {code} {' else '.join(chain)} }}())")
        if name.endswith("TIMER"):
            node = given.get("TIMER", plain[-1] if plain else None)
            timer = self.reference(node, scope) if node and node[0] == "ref" else None
            if not timer or not isinstance(timer.sample, Struct) or not timer.sample.has("PT"):
                raise refused
            if name == "RESET_TIMER":
                return _Code(f"reset_timer({timer.code})")
            preset = given.get("PT", plain[0] if len(plain) > 1 else None)
            if preset is None:
                raise refused
            return _Code(f"store({timer.code}.m_PT, {self.value(preset, scope)})")
        values = [*(given[k] for k in ("ARR", "DIM") if k in given), *plain]
        array = self.reference(values[0], scope).sample if values and values[0][0] == "ref" else None
        if not isinstance(array, Array):
            raise refused
        if name == "COUNTOFELEMENTS":
            count = 1
            while isinstance(array, Array):
                count, array = count * len(array.items), array.items[0]
            return _Code(f"std::int64_t({count})")
        if len(values) > 1:  # the dimension, a constant
            if values[1][0] != "lit" or not isinstance(values[1][2], int):
                raise refused
            for _ in range(values[1][2] - 1):
                array = array.items[0]
        return _Code(f"std::int64_t({array.low if name == 'LOWER_BOUND' else array.low + len(array.items) - 1})")

    @staticmethod
    def text(name, given, plain, numbered, pos):
        if name == "CONCAT":
            return f"({' + '.join(numbered)})"
        wanted = {"LEN": ("IN",), "LEFT": ("IN", "L"), "RIGHT": ("IN", "L"), "MID": ("IN", "L", "P"), "FIND": ("IN1", "IN2"),
                  "DELETE": ("IN", "L", "P"), "INSERT": ("IN1", "IN2", "P"), "REPLACE": ("IN1", "IN2", "L", "P")}[name]
        values = plain if len(plain) == len(wanted) else [given[n] for n in wanted if n in given]
        if len(values) != len(wanted):
            raise Unsupported(f"{name} needs {', '.join(wanted)} (line {pos[0]})")
        return f"{name.lower()}_({', '.join(values)})"

    def characters(self, name, arguments, scope, pos):
        given = {(a[0] or "").upper(): a[2] for a in arguments}
        if not {"PCHARS", "CHARS", "STRG"} <= given.keys() or (name == "CHARS_TO_STRG" and "CNT" not in given):
            raise Unsupported(f"{name} needs its parameters by name (line {pos[0]})")
        array = self.reference(given["CHARS"], scope) if given["CHARS"][0] == "ref" else None
        if array is None or not isinstance(array.sample, Array) or TYPES.get(array.sample.element) not in BYTES:
            raise Unsupported(f"{name}: Chars other than an Array of Char or Byte (line {pos[0]})")
        first = self.value(given["PCHARS"], scope)
        if name == "CHARS_TO_STRG":
            return _Code(f"chars_to_strg({array.code}, {first}, {self.value(given['CNT'], scope)}, {self.reference(given['STRG'], scope).code})")
        call = f"strg_to_chars({self.value(given['STRG'], scope)}, {array.code}, {first})"
        return _Code(f"store({self.reference(given['CNT'], scope).code}, {call})" if "CNT" in given else call)

    def block_move(self, name, arguments, scope, pos):
        given = {(a[0] or "").upper(): a[2] for a in arguments}

        def element(key):  # "D".a[i] as the array and the index
            node = given.get(key)
            if not node or node[0] != "ref" or not node[2] or node[2][-1][0] != "index":
                raise Unsupported(f"{name}: {key} has to be an element of an array (line {pos[0]})")
            last = node[2][-1]
            steps = list(node[2][:-1]) + ([("index", last[1][:-1], last[2])] if len(last[1]) > 1 else [])
            array = self.reference((node[0], node[1], steps, node[3]), scope)
            return array.code, self.value(last[1][-1], scope)

        if not {"IN", "COUNT", "OUT"} <= given.keys():
            raise Unsupported(f"{name} needs IN, COUNT and OUT (line {pos[0]})")
        count, (to, j) = self.value(given["COUNT"], scope), element("OUT")
        if "FILL" in name:
            return _Code(f"fill_blk({self.value(given['IN'], scope)}, {count}, {to}, {j})")
        source, i = element("IN")
        return _Code(f"move_blk({source}, {i}, {count}, {to}, {j})")

    # ---- expressions ----
    def value(self, node, scope):
        kind = node[0]
        if kind == "lit":
            if node[1] == "string":
                return text_literal(node[2].text)
            if node[1] == "Null":
                return "nullptr"
            if node[2] is None or node[1] == "Pointer":
                raise Unsupported(f"a {node[1]} literal (line {node[3][0]}) in the C++ program")
            return literal(self.cpu.interpreter.value(node, None))
        if kind == "ref":
            return f"val({self.reference(node, scope).code})"
        if kind == "un":
            operand = self.value(node[2], scope)
            return f"not_({operand})" if node[1] == "NOT" else f"(-({operand}))" if node[1] == "-" else operand
        if kind == "bin":
            operator, a, b = node[1], self.value(node[2], scope), self.value(node[3], scope)
            return self.binary(operator, a, b)
        raise Unsupported("an expression the parser did not read")

    @staticmethod
    def binary(operator, a, b):
        if operator in ("+", "-", "*"):
            return f"(({a}) {operator} ({b}))"
        if operator in COMPARE:
            return f"(({a}) {COMPARE[operator]} ({b}))"
        if operator == "**":
            return f"std::pow(double({a}), double({b}))"
        name = {"/": "div_", "MOD": "mod_", "AND": "and_", "OR": "or_", "XOR": "xor_"}.get(operator)
        if not name:
            raise Unsupported(f"operator {operator}")
        return f"{name}({a}, {b})"

    # ---- statements ----
    def statements(self, nodes, scope):
        # a GOTO reaches the labels of its own statements and of those around it, as in the interpreter
        self.labels.append({node[1].upper() for node in nodes if node[0] == "label"})
        try:
            return "\n".join(filter(None, (self.statement(node, scope) for node in nodes)))
        finally:
            self.labels.pop()

    def statement(self, node, scope):
        if node[0] == "label":
            return f"L{mangle(node[1])}: ;"
        if node[0] == "goto":
            if not any(node[1].upper() in found for found in self.labels):
                raise Unsupported(f"GOTO {node[1]}: no such label here or around it")
            self.jumps = True
            self.sites.append(f"{self.block.name}:{node[2][0]}")
            return f"at = {len(self.sites) - 1}; guard(jumps); goto L{mangle(node[1])};"
        code, position = self._statement(node, scope), node[-1]
        if code and isinstance(position, tuple) and len(position) == 2 and isinstance(position[0], int):
            self.sites.append(f"{self.block.name}:{position[0]}")
            return f"at = {len(self.sites) - 1}; {code}"
        return code

    def _statement(self, node, scope):
        kind = node[0]
        if kind == "assign":
            _, targets, operator, value, _ = node
            lines = [f"auto r = {self.value(value, scope)};"]
            for target in targets:
                place = self.target(target, scope).code
                said = "r" if operator == ":=" else self.binary(operator[0], f"val({place})", "r")
                lines.append(f"store({place}, {said});")
            return ("if (errors.id) " if asks_for_error(value) else "") + "{ " + " ".join(lines) + " }"
        if kind == "expr":
            return self.value(node[1], scope)[4:-1] + ";"  # a call: without val() around it
        if kind == "if":
            out = " else ".join(f"if ({self.value(c, scope)}) {{\n{self.statements(body, scope)}\n}}" for c, body in node[1])
            return out + f" else {{\n{self.statements(node[2], scope)}\n}}"
        if kind == "case":
            arms = getattr(node[3], "arms", None)
            if arms is None:
                raise Unsupported("a CASE without its labels")
            out = []
            for labels, body in arms:
                test = "true" if labels is None else " || ".join(
                    f"(sel >= {self.value(low, scope)} && sel <= {self.value(high, scope)})" for low, high in labels)
                out.append(f"if ({test}) {{\n{self.statements(body, scope)}\n}}")
            return f"{{ auto sel = {self.value(node[1], scope)};\n{' else '.join(out)} }}"
        if kind == "for":
            _, counter, limits, body, _ = node
            place = self.target(counter, scope).code
            start, end = self.value(limits[0], scope), self.value(limits[1], scope)
            step = self.value(limits[2], scope) if len(limits) > 2 else "std::int64_t(1)"
            return (f"{{ auto first = {start}; auto end = {end}; auto step = {step};\n"
                    f'if (step == 0) throw Fault{{"a FOR loop with step 0"}};\nstore({place}, first);\n'
                    f"for (long n = 0; step > 0 ? val({place}) <= end : val({place}) >= end; store({place}, val({place}) + step)) {{\n"
                    f"guard(n);\n{self.statements(body, scope)}\n}} }}")
        if kind == "while":
            condition, body = self.value(node[1], scope), self.statements(node[2], scope)
            if getattr(node[3], "repeat", False):
                return f"{{ long n = 0; do {{ guard(n);\n{body}\n}} while (!({condition})); }}"
            return f"{{ long n = 0; while ({condition}) {{ guard(n);\n{body}\n}} }}"
        if kind == "exit":
            return "break;"
        if kind == "continue":
            return "continue;"
        if kind == "return":
            return "return;"
        raise Unsupported(f"{kind.upper()} in the C++ program")

    # ---- the program ----
    def source(self, scripts=(), library=False):
        """The C++ file. scripts: [(name, text)]. library: the functions native.NativeCpu calls instead of main()."""
        cpu = self.cpu
        schedule = cpu.obs()
        prototypes, functions, variables, init = [], [], [], []
        for key, db in cpu.dbs.items():
            variables.append(f"static {self.type_of(db, None)} db_{mangle(key)};")
            self.keeps(key, db, None)
            init.append(f"std::memset(static_cast<void*>(&db_{mangle(key)}), 0, sizeof db_{mangle(key)});")
            if isinstance(db, Struct) and db.kind == "system":
                init[-1] = f"db_{mangle(key)} = {{}};"
            init += self.initial(f"db_{mangle(key)}", db)
        for key, tag in cpu.program.tags.items():
            if not isinstance(tag.type, str) or tag.type not in TYPES or tag.address.area not in "IQM":
                raise Unsupported(f'the tag "{tag.name}" of type {tag.type if isinstance(tag.type, str) else tag.type[1]}')
            byte, bit = divmod(tag.address.first, 8)
            variables.append(f"static Tag<{TYPES[tag.type]}> tag_{mangle(key)}{{{tag.address.area}_area, {byte}, {bit}}};")
        for block in cpu.program.blocks.values():
            if block.kind == "DB" or (block.kind == "FC" and self.open_parameters(block)):
                continue  # (those with a Variant: translated where they are called)
            if getattr(block, "untranslatable", None) or block.partial:
                raise Unsupported(f"{block.name} has parts that were not read")
            name = mangle(block.name)
            if block.kind == "FB":
                instance, temps = cpu.instance(block), cpu.temps(block)
                self.keeps(block.name, instance, None)
                head = f"static void run({self.struct(instance)}& self)"
            elif block.kind == "FC":
                instance, temps = None, self.fc_frame(block)
                head = f"static void fc_{name}({self.struct(temps)}& t)"
            else:
                instance, temps = None, cpu.temps(block)
                head = f"static void ob_{name}()"
            declare = [] if block.kind == "FC" else [f"{self.struct(temps)} t{{}};", *self.initial("t", temps)]
            self.block = block
            self.jumps = False
            body = self.statements(block.body, (block, temps, instance))
            if self.jumps:
                declare = [*declare, "long jumps = 0;"]
            if handles_errors(block):
                declare = [*declare, "LocalErrors errors;"]
            prototypes.append(head + ";")
            functions.append(f"{head} {{\n" + "\n".join(declare) + f"\n{body}\n}}")
        values = init
        init = []
        cyclic = [f"static double next_{n};" for n in range(len(schedule["cyclic"]))]
        init += [f"next_{n} = {every};" for n, (_, every) in enumerate(schedule["cyclic"])]
        startup = " ".join(f"ob_{mangle(block.name)}();" for block in schedule["startup"])
        if startup:
            startup = f"starting = true; try {{ {startup} }} catch (const Fault& fault) {{ stopped = fault.why; }} starting = false;"
            init.append(startup)
        cycle = [f"ob_{mangle(block.name)}();" for block in schedule["cycle"]]
        cycle += [f"while (next_{n} <= now_ms + {cpu.cycle_ms}) {{ ob_{mangle(block.name)}(); next_{n} += {every}; }}"
                  for n, (block, every) in enumerate(schedule["cyclic"])]
        if self.refers_to_temp and self.lasting:  # an address that is no longer there: the C++ program would not notice
            raise Unsupported(f"a reference to a variable of a call ({self.refers_to_temp}) beside one that is kept "
                              f"after it ({self.lasting}) in the C++ program")
        self.block = None  # a script's names are in no block
        tests = [self.script(n, name, text) for n, (name, text) in enumerate(scripts)]
        prototypes += [head + ";" for head, _ in self.special]
        functions += [text for _, text in self.special]
        if library:
            table = [f"leaf({path})" for path, *_ in leaves_of(cpu.dbs)]
            again = [f"next_{n} = now + {every};" for n, (_, every) in enumerate(schedule["cyclic"])]
            end = _LIBRARY % (", ".join(table or ["Leaf{}"]), " ".join(again), startup, "comm_close();" if self.comm else "")
        else:
            end = _MAIN % (len(scripts), "".join(f"test_{n}, " for n in range(len(scripts))) or "nullptr")
        cpu.sites = self.sites
        areas, registered = self.db_areas()
        init += registered
        if self.comm:
            where_to = [f"s7_partners[{number}] = {{{quoted(host)}, {port}, {rack}, {slot}}};"
                        for number, (host, port, rack, slot) in sorted(partners(cpu.program).items())]
            init = ["comm_close();", "s7_partners.clear();", *where_to, *init]
        where = f"static const char* SITES[] = {{ {', '.join(quoted(s) for s in self.sites)} }};"
        return "\n".join([
            f'#include "{HEADER.name}"', *([f'#include "{COMM.name}"'] if self.comm else []), where, *self.declarations, *variables, *self.address_tags(), *cyclic, *areas, *prototypes, *functions,
            "static void start_values() {", "std::memset(M_area, 0, sizeof M_area);", *values, "}",
            "static void init() {", "now_ms = 0;", "clock_start();", "zone = Zone{};", "realtime = walled = false;", "stopped.clear();", "std::memset(I_area, 0, sizeof I_area);",
            "std::memset(Q_area, 0, sizeof Q_area);", "start_values();", *init, "}",
            # a fault puts the CPU in STOP: time goes on, the program does not
            "static void cycle() {", "if (stopped.empty()) try {", *cycle, "} catch (const Fault& fault) { stopped = fault.why; stopped_at = at; }",
            f"now_ms += {cpu.cycle_ms};", "pace();", "}",
            *tests, end])

    def script(self, number, name, text):
        lines = [f"static bool test_{number}() {{", "bool passed = true; int line = 0;", "try {", "init();"]
        for step in parse_script(text):
            said = f'{step["line"]:>3}  {step["text"]}'
            lines.append(f"line = {step['line']};")
            lines.append('if (!stopped.empty()) throw Fault{"the CPU is in STOP: " + stopped};')
            if step["kind"] == "wait":
                lines.append(f"for (double end = now_ms + {step['seconds']!r} * 1000; now_ms < end;) cycle();")
                lines.append(f"std::puts({quoted('ok   ' + said)});")
                continue
            parser = Parser(step["name"])
            node = parser.reference()
            if not parser.done():
                raise Unsupported(f"{name}: {step['name']}: not one variable")
            place = self.reference(node, (None, None, None)).code
            if step["kind"] == "set":
                lines.append(f"store({place}, {literal(step['value'])});")
                lines.append(f"std::puts({quoted('ok   ' + said)});")
                continue
            if step["kind"] == "near":
                test = f"std::fabs(double(actual) - {step['value']!r}) <= {step['tolerance']!r}"
            else:
                expected = step["value"]
                operator = step["operator"]
                test = f"actual {operator} {literal(expected)}"
            lines.append(f"{{ const double end = now_ms + {step['seconds']!r} * 1000; bool ok; auto actual = val({place});\n"
                         f"for (;;) {{ actual = val({place}); ok = {test}; if (ok || now_ms >= end || !stopped.empty()) break; cycle(); }}\n"
                         f'std::printf("%s%s%s\\n", ok ? "ok   " : "FAIL ", {quoted(said)}, '
                         f'ok ? "" : ("  (read " + show(actual) + ")").c_str());\npassed = passed && ok; }}')
        lines += ['} catch (const Fault& fault) { std::printf("FAIL %3d  %s\\n", line, fault.why.c_str()); return false; }',
                  "return passed;", "}"]
        return "\n".join(lines)


_MAIN = """
int main(int argc, char** argv) {
    const int count = %d;
    bool (*tests[])() = { %s };
    int failed = 0;
    for (int n = 0; n < count; n++) {
        const bool passed = tests[n]();
        if (!stopped.empty()) std::printf("     at %%s\\n", SITES[stopped_at]);
        std::printf("script %%d: %%s, %%.2f s simulated\\n", n, passed ? "passed" : "FAILED", now_ms / 1000);
        failed += !passed;
    }
    const long cycles = argc > 1 ? std::atol(argv[1]) : 0;
    if (cycles > 0) {
        try {
            paced = false;
            init();
            const auto began = std::chrono::steady_clock::now();
            for (long n = 0; n < cycles; n++) cycle();
            if (!stopped.empty()) throw Fault{stopped};
            const double us = std::chrono::duration<double, std::micro>(std::chrono::steady_clock::now() - began).count();
            std::printf("%%ld cycles, %%.3f us per cycle\\n", cycles, us / cycles);
        } catch (const Fault& fault) { std::printf("STOP: %%s\\n", fault.why.c_str()); return 1; }
    }
    return failed ? 1 : 0;
}
"""


_LIBRARY = """
// ---- what native.NativeCpu calls. A value crosses as 64 bits: an integer itself, a Real as a double's bits ----
#ifdef _WIN32
#define SP extern "C" __declspec(dllexport)
#else
#define SP extern "C"
#endif
struct Leaf { void* at; std::int64_t (*get)(const void*); void (*set)(void*, std::int64_t);
              std::string (*read)(const void*); void (*write)(void*, const std::string&); };
template <class T> struct is_text : std::false_type {};
template <int N> struct is_text<Str<N>> : std::true_type {};
template <> struct is_text<Chr> : std::true_type {};
template <class T> Leaf leaf(T& value) {
    if constexpr (is_text<T>::value)
        return {&value, nullptr, nullptr, [](const void* at) { return val(*static_cast<const T*>(at)); },
                [](void* at, const std::string& text) { store(*static_cast<T*>(at), text); }};
    else return {&value,
            [](const void* at) -> std::int64_t {
                if constexpr (std::is_floating_point_v<T>) { const double d = *static_cast<const T*>(at); std::int64_t raw; std::memcpy(&raw, &d, 8); return raw; }
                else return static_cast<std::int64_t>(*static_cast<const T*>(at));
            },
            [](void* at, std::int64_t raw) {
                if constexpr (std::is_floating_point_v<T>) { double d; std::memcpy(&d, &raw, 8); *static_cast<T*>(at) = static_cast<T>(d); }
                else *static_cast<T*>(at) = static_cast<T>(raw);
            }, nullptr, nullptr};
}
static Leaf leaves[] = { %s };
SP void sp_init() { paced = false; init(); }
SP void sp_cycle(double now) { now_ms = now; cycle(); }
SP void sp_resume(double now) { now_ms = now; stopped.clear(); %s %s }
SP int sp_realtime() { return realtime; }
SP void sp_close() { %s }
SP const char* sp_stopped() { return stopped.c_str(); }
SP const char* sp_where() { return SITES[stopped_at]; }
SP std::uint8_t* sp_area(int n) { return n == 0 ? I_area : n == 1 ? Q_area : M_area; }
SP void sp_get(std::int64_t* out) { int n = 0; for (const Leaf& l : leaves) out[n++] = l.get ? l.get(l.at) : 0; }
SP void sp_set(int n, std::int64_t raw) { leaves[n].set(leaves[n].at, raw); }
SP const char* sp_read(int n, int* length) { static std::string held; held = leaves[n].read(leaves[n].at); *length = static_cast<int>(held.size()); return held.data(); }
SP void sp_write(int n, const char* data, int length) { leaves[n].write(leaves[n].at, std::string(data, length)); }
"""


def fault_report(cpu, block, line, why, cycle=0):
    """A fault of the compiled program, shaped as the sanitizer's reports are."""
    found = next((b for b in cpu.program.blocks.values() if b.name == block), None)
    kind = "index" if "index" in why else "division" if "by zero" in why else "fault"
    return {"file": str(getattr(found, "file", "")), "line": line or 1, "column": 1, "severity": "error", "kind": kind,
            "message": why, "block": block, "calls": [], "cycle": cycle, "count": 1, "stop": True}


def leaves_of(dbs):
    """[(C++ path, holder, key, type)] of every value in the data blocks, as Cpu.leaves() walks them."""
    found = []

    def walk(path, value, holder, key, type_):
        if isinstance(value, Struct):
            for name, member in value.items():
                if not name.startswith("_") and value.types[name.upper()] != "Variant":
                    walk(f"{path}.{mangle(name)}", member, value, name, value.types[name.upper()])
        elif isinstance(value, Array):
            for n, item in enumerate(value.items):
                walk(f"{path}.v[{n}]", item, value, value.low + n, value.element)
        elif holder is not None and not (isinstance(type_, tuple) and type_[0] == "ref_to"):
            if isinstance(type_, tuple) and type_[0] == "named":
                type_ = ALIASES.get(type_[1].upper())
            found.append((path, holder, key, str(type_)))

    for key, db in dbs.items():
        walk(f"db_{mangle(key)}", db, None, None, None)
    return found


def library_source(cpu):
    cpu._build_dbs()
    translator = Translator(cpu)
    return translator.source(library=True), translator


def load(source):
    """The source compiled into a library and loaded. A library of the same source is built once and kept."""
    name = "program.dll" if os.name == "nt" else "program.so"
    key = hashlib.sha256((source + HEADER.read_text(encoding="utf-8") + COMM.read_text(encoding="utf-8") + str(compiler()[1])).encode("utf-8")).hexdigest()[:20]
    kept = Path.home() / ".cache" / "softplc" / key
    if not (kept / name).is_file():
        kept.parent.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="build-", dir=kept.parent))
        try:
            build(source, work, library=True)
            try:
                work.rename(kept)
            except OSError:  # another simulation built the same one in the meantime
                if not (kept / name).is_file():
                    raise
        finally:
            shutil.rmtree(work, ignore_errors=True)
    library = ctypes.CDLL(str(kept / name))
    library.sp_cycle.argtypes = library.sp_resume.argtypes = [ctypes.c_double]
    library.sp_stopped.restype = library.sp_where.restype = ctypes.c_char_p
    library.sp_area.restype = ctypes.c_void_p
    library.sp_set.argtypes = [ctypes.c_int, ctypes.c_int64]
    library.sp_read.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_int)]
    library.sp_read.restype = ctypes.c_void_p
    library.sp_write.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
    return library


def _frame(block):
    from .interpreter import Frame
    return Frame(block)


def translate(cpu, scripts=()):
    cpu._build_dbs()
    return Translator(cpu).source(scripts)


def _visual_studio():
    where = Path(os.environ.get("ProgramFiles(x86)", "")) / "Microsoft Visual Studio/Installer/vswhere.exe"
    if not where.is_file():
        return None
    found = subprocess.run([str(where), "-latest", "-products", "*", "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                            "-property", "installationPath"], capture_output=True, text=True).stdout.strip()
    batch = Path(found) / "VC/Auxiliary/Build/vcvars64.bat" if found else None
    return batch if batch and batch.is_file() else None


def compiler():
    """("gnu", path) or ("msvc", vcvars64.bat)."""
    chosen = os.environ.get("CXX") or shutil.which("g++") or shutil.which("clang++")
    if chosen:
        return "gnu", chosen
    batch = _visual_studio()
    if batch:
        return "msvc", batch
    raise Unsupported("no C++ compiler: set CXX, or install g++, clang++ or Visual Studio's C++ tools")


def build(source, folder, library=False):
    """Compiles the source in this folder; returns the executable, or the library to load."""
    kind, tool = compiler()
    folder = Path(folder)
    (folder / "program.cpp").write_text(source, encoding="utf-8")
    for header in (HEADER, COMM):
        shutil.copyfile(header, folder / header.name)
    program = folder / (("program.dll" if os.name == "nt" else "program.so") if library else "program.exe" if os.name == "nt" else "program")
    if kind == "gnu":
        command = [str(tool), "-std=c++20", "-O2", "-fwrapv", "-o", program.name, "program.cpp"]
        if library:
            command[1:1] = ["-shared", "-fPIC"]
        if os.name == "nt":
            command.insert(1, "-static")  # MinGW: the program runs without its DLLs
            command.append("-lws2_32")  # sockets, for a program that uses TCON
        else:
            command.insert(1, "-pthread")  # PUT and GET run beside the cycle
    else:  # only fixed names go into the batch file, and the path of Visual Studio itself
        (folder / "build.bat").write_text(f'@call "{tool}" >nul\n@cl /nologo /utf-8 /std:c++20 /O2 /EHsc /fp:precise /Fe:{program.name} {"/LD " if library else ""}program.cpp\n',
                                          encoding="mbcs")
        command = ["cmd", "/c", ".\\build.bat"]
    done = subprocess.run(command, cwd=folder, capture_output=True, text=True, errors="replace", timeout=600)
    if done.returncode or not program.is_file():
        raise Unsupported("the C++ compiler refused the program:\n" + "\n".join((done.stdout + done.stderr).splitlines()[:20]))
    return program


RUN_SECONDS = 600  # a program that loops for ever doesn't hang whoever asked


def run(cpu, scripts=(), cycles=0, keep=None):
    """Translates, compiles and runs. Returns (exit code, what the program printed)."""
    source = translate(cpu, scripts)
    if keep:
        Path(keep).write_text(source, encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="softplc-cpp-") as folder:
        program = build(source, folder)
        try:
            done = subprocess.run([str(program), str(int(cycles))], cwd=folder, capture_output=True, encoding="utf-8",
                                  errors="replace", timeout=RUN_SECONDS)
        except subprocess.TimeoutExpired:
            raise Unsupported(f"the C++ program ran for more than {RUN_SECONDS} s and was ended") from None
    return done.returncode, done.stdout


def test(cpu, scripts):
    """Runs test scripts [(name, text)] compiled: for each, the result script.run gives."""
    began = time.monotonic()
    code, said = run(cpu, scripts)
    found, steps = [], []
    lines = iter(said.splitlines())
    for number, (_, text) in enumerate(scripts):
        written = {step["line"]: step["text"] for step in parse_script(text)}
        steps, simulated, reports = [], None, []
        for line in lines:
            end = re.fullmatch(rf"script {number}: (passed|FAILED), ([\d.]+) s simulated", line)
            if end:
                simulated = float(end[2])
                break
            where = re.fullmatch(r"     at (.+):(\d+)", line)
            if where:
                why = next((s["error"] for s in steps if "STOP: " in s.get("error", "")), "")
                reports.append(fault_report(cpu, where[1], int(where[2]), why.partition("STOP: ")[2] or "the CPU went to STOP"))
                continue
            step = re.fullmatch(r"(ok  |FAIL) +(\d+)  (.*)", line)
            if not step:
                continue
            at, rest = int(step[2]), step[3]
            result = {"line": at, "text": written.get(at, ""), "ok": step[1] == "ok  "}
            if result["text"] and rest.startswith(result["text"] + "  (read "):
                result["read"] = rest[len(result["text"]) + 8:-1]
            elif rest != result["text"]:
                result["error"] = rest  # a fault: what it said instead of the step
            steps.append(result)
        if simulated is None:
            raise Unsupported(f"the C++ program ended early (exit code {code})")
        found.append({"passed": all(s["ok"] for s in steps) and len(steps) == len(written), "results": steps,
                      "simulated_s": simulated, "wall_s": round(time.monotonic() - began, 3), "reports": reports})
    return found
