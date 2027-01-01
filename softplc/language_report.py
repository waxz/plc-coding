"""Writes LANGUAGE.md: what of SCL's basic grammar and built-in instructions the offline check (the language server) and
the two SoftPLC compilers take. Nothing in the tables is filled in by hand: each row is a small program that is checked,
run in the interpreter and run as C++.

    python language_report.py          (with build.py's environment; needs a C++ compiler; a few minutes)
"""
import datetime
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "workbench" / "python")]
import coverage_report  # noqa: E402
from sclang.audit import audit  # noqa: E402

GRAMMAR = []  # (group, what, statements, variables, expected)


def g(group, what, body, variables="", expect=None):
    GRAMMAR.append((group, what, body, variables, expect or {}))


S = "Statements"
g(S, "assignment `:=`", "#x := 1;", "x : Int;", {"x": 1})
g(S, "compound assignment `+= -= *= /=`", "#x := 10; #x += 5; #x -= 3; #x *= 4; #x /= 6;", "x : Int;", {"x": 8})
g(S, "IF / ELSIF / ELSE", "IF #x > 0 THEN #y := 1; ELSIF #x = 0 THEN #y := 2; ELSE #y := 3; END_IF;", "x : Int; y : Int;", {"y": 2})
g(S, "CASE with a list and a range", "#x := 5; CASE #x OF 1, 2: #y := 1; 3..6: #y := 2; ELSE #y := 3; END_CASE;", "x : Int; y : Int;", {"y": 2})
g(S, "FOR with BY", "#s := 0; FOR #i := 10 TO 2 BY -2 DO #s += #i; END_FOR;", "i : Int; s : Int;", {"s": 30})
g(S, "WHILE", "#i := 0; WHILE #i < 4 DO #i += 1; END_WHILE;", "i : Int;", {"i": 4})
g(S, "REPEAT / UNTIL", "#i := 0; REPEAT #i += 1; UNTIL #i >= 3 END_REPEAT;", "i : Int;", {"i": 3})
g(S, "EXIT and CONTINUE", "#s := 0; FOR #i := 1 TO 10 DO IF #i = 2 THEN CONTINUE; END_IF; IF #i = 5 THEN EXIT; END_IF; #s += #i; END_FOR;",
  "i : Int; s : Int;", {"s": 8})
g(S, "RETURN", "#x := 1; RETURN; #x := 2;", "x : Int;", {"x": 1})
g(S, "GOTO and a label", "#x := 1; GOTO done; #x := 2; done: ;", "x : Int;", {"x": 1})
g(S, "REGION / END_REGION", "REGION Start up\n    #x := 1;\n    END_REGION", "x : Int;", {"x": 1})
g(S, "comments `//`, `(* *)`, `/* */`", "// line\n    (* block *) /* block */ #x := 1;", "x : Int;", {"x": 1})

E = "Expressions and literals"
g(E, "order of `* / + -`, brackets", "#x := 2 + 3 * 4 - (1 + 1) / 2;", "x : Int;", {"x": 13})
g(E, "`**` power", "#r := 2.0 ** 3;", "r : Real;", {"r": 8.0})
g(E, "MOD", "#x := 17 MOD 5;", "x : Int;", {"x": 2})
g(E, "comparison and `= <>`", "#q := (1 < 2) AND (2 <= 2) AND (3 <> 4) AND (4 = 4);", "q : Bool;", {"q": True})
g(E, "NOT, AND, OR, XOR order", "#q := NOT FALSE AND FALSE OR TRUE XOR FALSE;", "q : Bool;", {"q": True})
g(E, "`16#`, `8#`, `2#` and `_`", "#x := 16#0F + 8#17 + 2#1_0 + 1_000;", "x : Int;", {"x": 1032})
g(E, "typed literals `INT#`, `BYTE#16#`", "#x := INT#5 + BYTE_TO_INT(BYTE#16#02);", "x : Int;", {"x": 7})
g(E, "`T#` and `TIME#`", "#t := T#1h2m3s4ms - TIME#4ms;", "t : Time;", {"t": 3723000})
g(E, "`D#`, `TOD#`, `DTL#`", "#d := D#2024-01-02; #c := TOD#12:00:00; #s := DTL#2024-01-02-12:00:00; #y := #s.YEAR;",
  "d : Date; c : Time_Of_Day; s : DTL; y : UInt;", {"y": 2024})
g(E, "`D#` and `TOD#` as numbers", "#n := DATE_TO_UINT(D#1990-01-11); #m := TOD_TO_UDINT(TOD#00:00:01.5);", "n : UInt; m : UDInt;", {"n": 10, "m": 1500})
g(E, "a `DTL#` start value, DTL_TO_DATE, DTL_TO_TOD", "#n := DATE_TO_UINT(DTL_TO_DATE(#s)); #m := TOD_TO_UDINT(DTL_TO_TOD(#s)); #w := #s.WEEKDAY;",
  "s : DTL := DTL#1990-01-11-00:00:02.25; n : UInt; m : UDInt; w : USInt;", {"n": 10, "m": 2250, "w": 5})
g(E, "`LT#` (nanoseconds)", "#n := LTIME_TO_LINT(LT#1s2ms); #t := LTIME_TO_TIME(LT#3s);", "n : LInt; t : Time;", {"n": 1002000000, "t": 3000})
g(E, "`LT#` below a millisecond", "#n := LTIME_TO_LINT(LT#5us);", "n : LInt;", {"n": 5000})
g(E, "`S5T#`", "#t := S5T#2s; #s := S5T#1m30s;", "t : S5Time; s : S5Time;", {"t": 0x0200, "s": 0x1900})
g(E, "`LTOD#`, `LDT#` (nanoseconds)", "#n := LTOD_TO_LINT(LTOD#00:00:02); #m := LDT_TO_LINT(LDT#1970-01-01-00:00:03);", "n : LInt; m : LInt;", {"n": 2000000000, "m": 3000000000})
g(E, "operators next to a typed literal", "#t := T#5s-T#2s; #x := INT#5-INT#3;", "t : Time; x : Int;", {"t": 3000, "x": 2})
g(E, "typed literals as CASE labels", "#x := 2; CASE #x OF INT#1..INT#3: #y := 1; ELSE #y := 2; END_CASE;", "x : Int; y : Int;", {"y": 1})
g(E, "`WSTRING#'..'`, `STRING#'..'`", "#w := WSTRING#'a$0062'; #s := STRING#'xy'; #n := LEN(#w);", "w : WString; s : String; n : Int;", {"n": 2, "w": "ab", "s": "xy"})
g(E, "strings with `$` escapes", "#s := 'a$'b'; #n := LEN(#s);", "s : String; n : Int;", {"n": 3})
g(E, "constants (VAR CONSTANT)", "#x := #LIMIT_VALUE + 1;", "x : Int;\nEND_VAR\nVAR CONSTANT\n    LIMIT_VALUE : Int := 4;", {"x": 5})

D = "Declarations and data"
# these rows are there because STruC++ (the baseline, see below) lists them and SCL has them too
g(E, "the whole range of a LInt and a ULInt", "#n := -9223372036854775808; #m := 18446744073709551615;", "n : LInt; m : ULInt;", {"n": -2 ** 63, "m": 2 ** 64 - 1})
g(E, "comments inside comments", "(* a (* b *) c *) #x := 1;", "x : Int;", {"x": 1})
g(E, "AND and OR work out both sides", "#q := FALSE AND (\"Twice\"(in := 1) > 0); #x := 1;", "q : Bool; x : Int;", {"q": False, "x": 1})
g(E, "typed literals `REAL#`, `LREAL#`, `BOOL#`", "#r := REAL#1.5e1 + REAL#-5.0; #q := BOOL#1;", "r : Real; q : Bool;", {"r": 10.0, "q": True})
g(E, "sized types `String[n]`, cut off at n", "#w := 'abcdef'; #s := #w;", "w : String; s : String[4];", {"s": "abcd"})
g(D, "ARRAY of 3 dimensions", "#a[1, 2, 3] := 5; #x := #a[1, 2, 3];", "a : Array[0..1, 0..2, 0..3] of Int; x : Int;", {"x": 5})
g(D, "ARRAY of instances", "#t[1](CLK := TRUE); #q := #t[1].Q; #r := #t[0].Q;", "t : Array[0..1] of R_TRIG; q : Bool; r : Bool;", {"r": False})
g(D, "ARRAY of STRUCT", "#a[1].n := 3; #x := #a[1].n;", "a : Array[0..1] of STRUCT n : Int; END_STRUCT; x : Int;", {"x": 3})
g(D, "start values of an ARRAY, `3(7)`", "#x := #a[0] + #a[3];", "a : Array[0..3] of Int := [1, 3(7)]; x : Int;", {"x": 8})
g(D, "REF_TO, REF() and `^`", "#p := REF(#x); #p^ := 5; #y := #p^; #q := #p <> NULL;", "x : Int; y : Int; q : Bool;\nEND_VAR\nVAR_TEMP\n    p : REF_TO Int;", {"x": 5, "y": 5, "q": True})
g(D, "start values with a typed literal", "#y := #x;", "x : Int := INT#16#1F; y : Int;", {"y": 31})
g(D, "start values", "#y := #x;", "x : Int := 7; y : Int;", {"y": 7})
g(D, "VAR_TEMP", "#t := 3; #y := #t;", "y : Int;\nEND_VAR\nVAR_TEMP\n    t : Int;", {"y": 3})
g(D, "VAR RETAIN", "#x += 1;", "x : Int;\nEND_VAR\nVAR RETAIN\n    kept : Int;", {"x": 3})
g(D, "STRUCT", "#p.a := 2; #x := #p.a;", "p : STRUCT a : Int; END_STRUCT; x : Int;", {"x": 2})
g(D, "ARRAY of several dimensions", "#a[1, 2] := 5; #x := #a[1, 2];", "a : Array[0..1, 1..3] of Int; x : Int;", {"x": 5})
g(D, "user data type (UDT)", "#r.n := 4; #x := #r.n;", 'r : "Rec"; x : Int;', {"x": 4})
g(D, "slices `.%X0 .%B1`", "#w := 0; #w.%X0 := TRUE; #w.%B1 := 2; #x := WORD_TO_INT(#w);", "w : Word; x : Int;", {"x": 513})
g(D, "attributes `{ }`", "#x := 1;", "x { S7_SetPoint := 'True' } : Int;", {"x": 1})
g(D, "a function's value", '#x := "Twice"(in := 4);', "x : Int;", {"x": 8})
g(D, "timer in the instance, `=>` output", "#t(IN := TRUE, PT := T#1s, Q => #q);", "t : TON; q : Bool;", {"q": False})


# What STruC++ (https://github.com/Autonomy-Logic/STruCpp, docs/IEC_COMPLIANCE.md, read on 2027-01-01) says it takes, held
# against this project. Its list only: none of its code or tests is used here (it is GPL-3.0), and neither was run on the other's.
BASELINE = [
    ("Elementary types, typed literals, arrays, structures, strings", "yes", "yes, in the rows above"),
    ("LTIME, LTOD, LDT", "yes", "yes, in whole milliseconds; a literal below that is refused"),
    ("DATE_AND_TIME", "yes", "the check reads `DT#`; SoftPLC does not run it. DTL runs"),
    ("LDATE", "yes", "no: not a data type of this project's SCL"),
    ("IF, CASE, FOR, WHILE, REPEAT, EXIT, CONTINUE, RETURN", "yes", "yes, and GOTO"),
    ("AND and OR work out both sides", "yes", "yes"),
    ("TON, TOF, TP, CTU, CTD, CTUD, R_TRIG, F_TRIG", "yes", "yes, and TONR"),
    ("SR, RS", "yes", "LAD/FBD boxes only"),
    ("Located variables `%I %Q %M`", "yes", "yes, and `%DB1.DBW0`"),
    ("Bits and bytes of a variable, `.%X0 .%B1`", "no", "yes"),
    ("REF_TO, REF(), `^`", "yes", "yes: to a variable of a block or a data block, not to a tag (`%M`, `%Q`)"),
    ("POINTER TO, ADR, __NEW, REFERENCE_TO", "yes", "no: CODESYS extensions"),
    ("Methods, properties, interfaces, inheritance", "yes", "no"),
    ("Enumerations, subranges, type aliases", "yes", "no"),
    ("CONFIGURATION, RESOURCE, TASK", "yes", "no: organization blocks (OB) do this in TIA"),
    ("LOG, ATAN2, UPPER, LOWER, TRIM, SIZEOF", "yes", "no"),
    ("Tests", "TEST blocks in ST, with mocks", "scripts (`set`, `wait`, `expect`), without mocks"),
]


def checked(n, found):
    """("error" / "warning" / "", the first such message) of the offline check for one row's program."""
    with tempfile.TemporaryDirectory() as folder:
        text = coverage_report.files([(n, found)]).replace('ORGANIZATION_BLOCK "Main"\n',  # as a project has it
                                                           'ORGANIZATION_BLOCK "Main"\n{ S7_Optimized_Access := \'TRUE\' }\n')
        Path(folder, "Main.scl").write_text(text, encoding="utf-8")
        findings = audit([Path(folder)])["findings"]
    for severity in ("error", "warning"):
        first = next((f["message"] for f in findings if f["severity"] == severity), None)
        if first:
            return severity, first
    return "", ""


def table(rows, python, native, said):
    lines = ["| What | Offline check | SoftPLC Python | SoftPLC C++ | Note |", "|---|---|---|---|---|"]
    for n, what, body in rows:
        if body is None:
            lines.append(f"| {what} | n/a | n/a | n/a | {coverage_report.ROWS[n]['language']} |")
            continue
        severity, message = said[n]
        note = message if severity else python[n][2] if not python[n][0] else native[n][1] if not native[n][0] else ""
        lines.append(f"| {what} | {severity or 'ok'} | {'yes' if python[n][0] else 'no'} | {'yes' if native[n][0] else 'no'} | "
                     f"{note.replace('|', '/')[:160]} |")
    return lines + [""]


def main():
    instructions = len(coverage_report.ROWS)
    for group, what, body, variables, expect in GRAMMAR:
        coverage_report.row(group, what, body, variables, expect)
    python, native = coverage_report.measure()
    said = {n: checked(n, found) for n, found in enumerate(coverage_report.ROWS) if found["body"] is not None}

    def totals(numbers):
        real = [n for n in numbers if n in python]
        return (f"{len(real)} | {sum(said[n][0] == '' for n in real)} | {sum(python[n][0] for n in real)} | "
                f"{sum(native[n][0] for n in real)}")

    every = range(len(coverage_report.ROWS))
    lines = ["# SCL: grammar, reserved words and instructions", "",
             f"Made by `python language_report.py` on {datetime.date.today():%Y-%m-%d}; don't edit by hand.", "",
             "Two things read SCL here, and they are not the same: the **offline check** (the language server, and the check "
             "before a push) and the **SoftPLC compilers** (Python and C++). TIA Portal is a third, and the only proof: what of the "
             "instructions it compiled, and a CPU gave the same value for, is the PLCSIM column of [COVERAGE.md](COVERAGE.md). "
             "**The rows of the basic grammar were not compiled by TIA.**", "",
             "- **Offline check**: `ok` means it reports nothing. An `error` or `warning` on a row that SoftPLC runs is "
             "likely a mistake of the check.",
             "- **SoftPLC**: `yes` means it ran, gave the expected value, and C++ agreed with Python.",
             "- **Reserved words** as variable names: [docs/reserved-words.md](../docs/reserved-words.md), measured in TIA. The "
             "offline check reports them as errors. SoftPLC names them as a problem of the program, and runs it.", "",
             "| Part | Rows | Check: ok | Python | C++ |", "|---|---|---|---|---|",
             f"| Basic grammar | {totals(every[instructions:])} |",
             f"| Built-in instructions and features | {totals(every[:instructions])} |", "", "## Basic grammar", ""]
    for group in dict.fromkeys(row[0] for row in GRAMMAR):
        rows = [(instructions + i, row[1], row[2]) for i, row in enumerate(GRAMMAR) if row[0] == group]
        lines += [f"### {group}", "", *table(rows, python, native, said)]
    lines += ["## Built-in instructions and features", "",
              "The values checked and the priority of what is missing are in [COVERAGE.md](COVERAGE.md).", ""]
    for group in dict.fromkeys(found["group"] for found in coverage_report.ROWS[:instructions]):
        rows = [(n, f"`{found['what']}`".replace("|", "\\|"), found["body"])
                for n, found in enumerate(coverage_report.ROWS[:instructions]) if found["group"] == group]
        lines += [f"### {group}", "", *table(rows, python, native, said)]
    lines += ["## Against STruC++", "",
              "[STruC++](https://github.com/Autonomy-Logic/STruCpp) compiles IEC 61131-3 Structured Text to C++. It is the baseline "
              "for what a compiler of this kind takes. Its column is what its documentation says; it was not run here. It is no "
              "reference for Siemens SCL: what TIA Portal compiles stays the measure.", "",
              "| What | STruC++ says | This project |", "|---|---|---|", *(f"| {' | '.join(row)} |" for row in BASELINE), ""]
    (HERE / "LANGUAGE.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")
    print("\n".join(lines[lines.index("| Part | Rows | Check: ok | Python | C++ |"):][:4]))
    for n, found in enumerate(coverage_report.ROWS):
        if n in python and (said[n][0] or n >= instructions and not (python[n][0] and native[n][0])):
            print(f"  {found['what']}: check {said[n][0] or 'ok'} {said[n][1][:110]}; py {'yes' if python[n][0] else python[n][2]}; "
                  f"c++ {'yes' if native[n][0] else native[n][1]}")


if __name__ == "__main__":
    main()
