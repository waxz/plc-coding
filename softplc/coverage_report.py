"""Writes COVERAGE.md: which SCL instructions and language features run in which backend. Nothing in the table is
filled in by hand: a small program for each row runs in the interpreter and as C++, and the values are compared.

    python coverage_report.py          (with build.py's environment; needs a C++ compiler; about a minute)
"""
import datetime
import hashlib
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from softplc import cpp, program  # noqa: E402
from softplc.cpu import Cpu  # noqa: E402
from softplc.native import NativeCpu  # noqa: E402

TYPES = """TYPE "Rec"
VERSION : 0.1
STRUCT
    a : Byte; b : Bool; n : Int;
END_STRUCT;
END_TYPE
DATA_BLOCK "Std"
{ S7_Optimized_Access := 'FALSE' }
VERSION : 0.1
VAR
    w : Word; d : DWord; bytes : Array[0..7] of Byte;
END_VAR
BEGIN
END_DATA_BLOCK
DATA_BLOCK "Nums"
{ S7_Optimized_Access := 'TRUE' }
VERSION : 0.1
ARRAY[0..3] of Int
BEGIN
END_DATA_BLOCK
FUNCTION "Twice" : Int
VAR_INPUT in : Int; END_VAR
BEGIN
    #Twice := #in * 2;
END_FUNCTION
FUNCTION "Count" : DInt
VAR_INPUT data : Array[*] of Byte; END_VAR
BEGIN
    #Count := UPPER_BOUND(ARR := #data, DIM := 1) - LOWER_BOUND(ARR := #data, DIM := 1) + 1;
END_FUNCTION
FUNCTION "Bounds" : DInt
VAR_INPUT data : Array[*] of Int; END_VAR
BEGIN
    #Bounds := LOWER_BOUND(ARR := #data, DIM := 1) + UPPER_BOUND(ARR := #data, DIM := 1);
END_FUNCTION
FUNCTION "Elements" : UDInt
VAR_INPUT data : Variant; END_VAR
BEGIN
    #Elements := CountOfElements(#data);
END_FUNCTION
FUNCTION "Size" : Int
VAR_INPUT data : Variant; END_VAR
VAR_IN_OUT out : Array[0..31] of Byte; END_VAR
VAR_TEMP pos : DInt; status : Int; END_VAR
BEGIN
    #pos := 0;
    #status := Serialize(SRC_VARIABLE := #data, DEST_ARRAY => #out, POS := #pos);
    #Size := DINT_TO_INT(#pos);
END_FUNCTION
"""

# (group, what, variables, statements, {variable: expected value}); a name alone: one call of it
ROWS = []


def row(group, what, body, variables="", expect=None, note="", language=None):
    ROWS.append({"group": group, "what": what, "body": body, "vars": variables, "expect": expect or {}, "note": note,
                 "language": language})


g = "Bit logic and edges"
row(g, "AND, &, OR, XOR, NOT", "#q := (TRUE & NOT FALSE) XOR (FALSE OR FALSE);", "q : Bool;", {"q": True})
row(g, "R_TRIG, F_TRIG", "#r(CLK := TRUE); IF #r.Q THEN #up += 1; END_IF; #f(CLK := #go); IF #f.Q THEN #down += 1; END_IF; #go := NOT #go;",
    "r : R_TRIG; f : F_TRIG; go : Bool := TRUE; up : Int; down : Int;", {"up": 1, "down": 1})
row(g, "SR, RS", None, language="LAD/FBD box, not SCL (not confirmed in Siemens' SCL reference)")

g = "Timers"
for name in ("TON", "TOF", "TP", "TONR"):
    row(g, name, f"#t(IN := TRUE, PT := T#{'1h' if name == 'TP' else '10ms'}); #q := #t.Q;", f"t : {name}; q : Bool;", {"q": True})
row(g, "RESET_TIMER", "#t(IN := TRUE, PT := T#1s); RESET_TIMER(#t); #e := #t.ET;", "t : TON; e : Time;", {"e": 0})
row(g, "PRESET_TIMER", "PRESET_TIMER(PT := T#2s, TIMER := #t); #e := #t.PT;", "t : TON; e : Time;", {"e": 2000})

g = "Counters"
row(g, "CTU", "#c(CU := TRUE, R := FALSE, PV := 1); #n := #c.CV;", "c : CTU; n : Int;", {"n": 1})
row(g, "CTD", "#c(CD := FALSE, LD := TRUE, PV := 7); #n := #c.CV;", "c : CTD; n : Int;", {"n": 7})
row(g, "CTUD", "#c(CU := TRUE, CD := FALSE, R := FALSE, LD := FALSE, PV := 1); #n := #c.CV;", "c : CTUD; n : Int;", {"n": 1})

g = "Comparison"
row(g, "=, <>, <, <=, >, >=", "#q := (1 = 1) AND (1 <> 2) AND (1 < 2) AND (2 <= 2) AND (3 > 2) AND (3 >= 3);", "q : Bool;", {"q": True})
for name in ("IN_RANGE", "OUT_RANGE", "OK", "NOT_OK"):
    row(g, name, None, language="LAD/FBD box, not SCL (not confirmed in Siemens' SCL reference)")

g = "Math"
row(g, "+, -, *, /, MOD, **", "#n := (7 + 3 - 1) * 2 / 3 MOD 4; #r := 2.0 ** 3;", "n : Int; r : Real;", {"n": 2, "r": 8.0})
for name, call, kind, expected in (("ABS", "ABS(-3)", "Int", 3), ("MIN", "MIN(IN1 := 4, IN2 := 2)", "Int", 2),
        ("MAX", "MAX(IN1 := 4, IN2 := 2)", "Int", 4), ("LIMIT", "LIMIT(MN := 1, IN := 9, MX := 5)", "Int", 5),
        ("SQR", "SQR(3.0)", "Real", 9.0), ("SQRT", "SQRT(9.0)", "Real", 3.0), ("EXP", "EXP(0.0)", "Real", 1.0),
        ("LN", "LN(1.0)", "Real", 0.0), ("SIN", "SIN(0.0)", "Real", 0.0), ("COS", "COS(0.0)", "Real", 1.0),
        ("TAN", "TAN(0.0)", "Real", 0.0), ("ASIN", "ASIN(0.0)", "Real", 0.0), ("ACOS", "ACOS(1.0)", "Real", 0.0),
        ("ATAN", "ATAN(0.0)", "Real", 0.0), ("FRAC", "FRAC(2.5)", "Real", 0.5)):
    row(g, name, f"#v := {call};", f"v : {kind};", {"v": expected})
row(g, "NEG", "#n := -(3);", "n : Int;", {"n": -3}, "written as unary minus in SCL")

g = "Move and arrays"
row(g, ":=, +=, -=, *=, /=", "#n := 6; #n += 2; #n -= 1; #n *= 3; #n /= 7;", "n : Int;", {"n": 3})
for name in ("MOVE_BLK", "UMOVE_BLK"):
    row(g, name, f"#a[0] := 5; {name}(IN := #a[0], COUNT := 2, OUT => #b[1]); #n := #b[1];",
        "a : Array[0..3] of Int; b : Array[0..3] of Int; n : Int;", {"n": 5})
for name in ("FILL_BLK", "UFILL_BLK"):
    row(g, name, f"{name}(IN := 4, COUNT := 3, OUT => #a[0]); #n := #a[2];", "a : Array[0..3] of Int; n : Int;", {"n": 4})
row(g, "MOVE_BLK_VARIANT", "#a[1] := 7; #s := MOVE_BLK_VARIANT(SRC := #a, COUNT := 1, SRC_INDEX := 1, DEST_INDEX := 2, DEST => #b); #n := #b[2] + #s;",
    "a : Array[0..3] of Int; b : Array[0..3] of Int; n : Int; s : Int;", {"n": 7})
row(g, "Start values of arrays", "#n := #a[0] + #a[2];", "a : Array[0..2] of Int := [3, 2(4)]; n : Int;", {"n": 7})
row(g, "SWAP", "#w := SWAP(W#16#1234);", "w : Word;", {"w": 0x3412})
row(g, "Serialize", "#n := \"Size\"(data := #rec, out := #bytes);", "rec : \"Rec\"; bytes : Array[0..31] of Byte; n : Int;", {"n": 4})
row(g, "Deserialize", "#bytes[0] := 9; #p := 0; #s := Deserialize(SRC_ARRAY := #bytes, DEST_VARIABLE => #rec, POS := #p); #n := #rec.a;",
    "rec : \"Rec\"; bytes : Array[0..31] of Byte; p : DInt; s : Int; n : Byte;", {"n": 9})
row(g, "LOWER_BOUND, UPPER_BOUND", "#n := \"Bounds\"(data := #a);", "a : Array[2..5] of Int; n : DInt;", {"n": 7})
row(g, "CountOfElements", "#n := \"Elements\"(data := #a);", "a : Array[2..5] of Int; n : UDInt;", {"n": 4})
row(g, "Array[*] parameter of an FC", "#n := \"Count\"(data := #a);", "a : Array[0..5] of Byte; n : DInt;", {"n": 6})
row(g, "Variant parameter of an FC", "#n := \"Size\"(data := #rec, out := #bytes);", "rec : \"Rec\"; bytes : Array[0..31] of Byte; n : Int;", {"n": 4})
row(g, "ReadFromArrayDB", "#s := ReadFromArrayDB(DB := \"Nums\", INDEX := 1, VALUE => #n); #s := ReadFromArrayDB(DB := \"Nums\", INDEX := 9, VALUE => #n);",
    "n : Int := 3; s : Int;", {"n": 0, "s": 0x8282 - 65536}, "an index outside gives 16#8282")
row(g, "WriteToArrayDB", "#s := WriteToArrayDB(DB := \"Nums\", INDEX := 2, VALUE := #v); #s := ReadFromArrayDB(DB := \"Nums\", INDEX := 2, VALUE => #n);",
    "v : Int := 42; n : Int; s : Int := 1;", {"n": 42, "s": 0})
loads = "REQ starts it, done at the next call; load memory is the same memory here; not in the PLC program"
row(g, "ReadFromArrayDBL", "#i(REQ := TRUE, DB := \"Nums\", INDEX := 1, VALUE := #n); IF #i.DONE THEN #q := TRUE; END_IF;",
    "n : Int := 3; q : Bool; i : ReadFromArrayDBL;", {"n": 0, "q": True}, loads)
row(g, "WriteToArrayDBL", "#i(REQ := TRUE, DB := \"Nums\", INDEX := 3, VALUE := #v); IF #i.DONE THEN #q := TRUE; #n := \"Nums\".THIS[3]; END_IF;",
    "v : Int := 7; n : Int; q : Bool; i : WriteToArrayDBL;", {"n": 7, "q": True}, loads)

g = "Mapped data"
row(g, "Slices .%X .%B .%W .%D", "#d := DW#16#01020304; #x := #d.%X2; #b := #d.%B1; #w := #d.%W1;",
    "d : DWord; x : Bool; b : Byte; w : Word;", {"x": True, "b": 3, "w": 0x0102})
row(g, "AT overlay", "#w := 16#0102; #n := #b[0];", "w : Word; b AT w : Array[0..1] of Byte; n : Byte;", {"n": 1},
    "standard access only", None)
row(g, "\"DB\".%DBX .%DBB .%DBW .%DBD", "\"Std\".%DBD0 := 16#01020304; \"Std\".%DBX4.1 := TRUE; #w := \"Std\".%DBW2; #b := \"Std\".%DBB4;",
    "w : Word; b : Byte;", {"w": 0x0304, "b": 2}, "standard access only")
row(g, "%DB1.DBW0 (by block number)", "%DB1.DBW0 := 16#0102; %DB1.DBB2 := 0; %DB1.DBX2.1 := TRUE; #w := %DB1.DBW0; #b := %DB1.DBB2;", "w : Word; b : Byte;", {"w": 0x0102, "b": 2}, "standard access only")
row(g, "%I, %Q, %M written in SCL", "%MW50 := 16#0102; %M52.1 := TRUE; #w := %MW50; #b := %MB52;", "w : Word; b : Byte;",
    {"w": 0x0102, "b": 2})
for name, call, kind, expected in (("PEEK", "PEEK(area := 16#83, dbNumber := 0, byteOffset := 0)", "Byte", 0x12),
        ("PEEK_BOOL", "PEEK_BOOL(area := 16#83, dbNumber := 0, byteOffset := 0, bitOffset := 1)", "Bool", True),
        ("PEEK_WORD", "PEEK_WORD(area := 16#83, dbNumber := 0, byteOffset := 0)", "Word", 0x1234),
        ("PEEK_DWORD", "PEEK_DWORD(area := 16#83, dbNumber := 0, byteOffset := 0)", "DWord", 0x12340000),
        ("PEEK_LWORD", "PEEK_LWORD(area := 16#83, dbNumber := 0, byteOffset := 0)", "LWord", 0x1234000000000000)):
    row(g, name, f"POKE(area := 16#83, dbNumber := 0, byteOffset := 0, value := W#16#1234); #v := {call};", f"v : {kind};", {"v": expected})
row(g, "POKE", "POKE(area := 16#84, dbNumber := 1, byteOffset := 0, value := W#16#BEEF); #w := \"Std\".%DBW0;", "w : Word;", {"w": 0xBEEF})
row(g, "POKE_BOOL", "POKE_BOOL(area := 16#83, dbNumber := 0, byteOffset := 30, bitOffset := 2, value := TRUE); #v := PEEK(area := 16#83, dbNumber := 0, byteOffset := 30);", "v : Byte;", {"v": 4})
row(g, "POKE_BLK", "POKE(area := 16#83, dbNumber := 0, byteOffset := 40, value := W#16#0102); POKE_BLK(area_src := 16#83, dbNumber_src := 0, byteOffset_src := 40, area_dest := 16#84, dbNumber_dest := 1, byteOffset_dest := 6, count := 2); #w := \"Std\".%DBW6;",
    "w : Word;", {"w": 0x0102})

g = "Conversion and selection"
row(g, "X_TO_Y", "#d := INT_TO_DINT(5); #w := INT_TO_WORD(-1);", "d : DInt; w : Word;", {"d": 5, "w": 65535})
row(g, "ROUND (a half to even), TRUNC, CEIL, FLOOR", "#n := ROUND(10.5) * 1000 + TRUNC(2.9) * 100 + CEIL(2.1) * 10 + FLOOR(2.9);", "n : DInt;", {"n": 10232})
row(g, "NORM_X, SCALE_X", "#part := NORM_X(MIN := #low, VALUE := #v, MAX := #high); #r := SCALE_X(MIN := #zero, VALUE := #part, MAX := #full);",
    "low : Int; v : Int := 5; high : Int := 10; part : Real; zero : Real; full : Real := 100.0; r : Real;", {"r": 50.0})
row(g, "SEL", "#n := SEL(G := TRUE, IN0 := 1, IN1 := 2);", "n : Int;", {"n": 2})
row(g, "MUX", "#n := MUX(K := 1, IN0 := 10, IN1 := 20, INELSE := -1);", "n : Int;", {"n": 20})
row(g, "DEMUX", "DEMUX(K := 1, IN := 7, OUT0 => #a, OUT1 => #b, OUTELSE => #c);", "a : Int; b : Int; c : Int;", {"b": 7})
row(g, "DECO", "#d := DECO(IN := 3);", "d : DWord;", {"d": 8})
row(g, "ENCO", "#n := ENCO(IN := DW#16#0008);", "n : Int;", {"n": 3})
row(g, "STRING_TO_INT (S_CONV)", "#n := STRING_TO_INT(#s);", "s : String := '-42'; n : Int;", {"n": -42}, "text to number; number to text is not modelled")
row(g, "STRG_VAL", "#s := '12.5 kg'; STRG_VAL(IN := #s, FORMAT := W#16#0000, P := 1, OUT => #r);", "s : String; r : Real;", {"r": 12.5})
row(g, "VAL_STRG", "#p := 1; VAL_STRG(IN := 725, SIZE := 6, PREC := 1, FORMAT := W#16#0004, P := #p, OUT => #s);",
    "s : String; p : UInt;", {"s": " +72.5", "p": 1})
row(g, "ATH", "#s := ATH(IN := #t, N := 4, OUT => #w);", "t : String := '0a23'; w : Word; s : Word := 1;", {"w": 0x0A23, "s": 0})
row(g, "HTA", "#s := HTA(IN := #w, N := 2, OUT => #t);", "w : Word := 16#0123; t : String; s : Word := 1;", {"t": "0123", "s": 0})

g = "Strings"
for name, call, expected in (("LEFT", "LEFT(IN := 'hello', L := 2)", "he"), ("RIGHT", "RIGHT(IN := 'hello', L := 2)", "lo"),
        ("MID", "MID(IN := 'hello', L := 2, P := 2)", "el"), ("CONCAT", "CONCAT(IN1 := 'ab', IN2 := 'cd')", "abcd"),
        ("INSERT", "INSERT(IN1 := 'ad', IN2 := 'bc', P := 1)", "abcd"), ("DELETE", "DELETE(IN := 'abcd', L := 2, P := 2)", "ad"),
        ("REPLACE", "REPLACE(IN1 := 'abcd', IN2 := 'x', L := 2, P := 2)", "axd")):
    row(g, name, f"#s := {call};", "s : String;", {"s": expected})
row(g, "LEN, FIND", "#n := LEN('abc') * 10 + FIND(IN1 := 'abc', IN2 := 'c');", "n : Int;", {"n": 33})
row(g, "Chars_TO_Strg, Strg_TO_Chars", "Strg_TO_Chars(Strg := 'hi', pChars := 0, Cnt => #n, Chars := #a); Chars_TO_Strg(Chars := #a, pChars := 0, Cnt := 2, Strg => #s);",
    "a : Array[0..7] of Char; s : String; n : UInt;", {"s": "hi", "n": 2})
row(g, "WString, WChar", "#s := WSTRING#'abc'; #c := WCHAR#'d'; #n := LEN(#s);", "s : WString; c : WChar; n : Int;", {"s": "abc", "c": "d", "n": 3}, "C++: characters that a byte holds")

g = "Words"
for name, expected in (("SHL", 0x2340), ("SHR", 0x0123), ("ROL", 0x2341), ("ROR", 0x4123)):
    row(g, name, f"#v := W#16#1234; #w := {name}(IN := #v, N := 4);", "v : Word; w : Word;", {"w": expected})

g = "Program control"
row(g, "IF, ELSIF, ELSE", "IF FALSE THEN #n := 1; ELSIF TRUE THEN #n := 2; ELSE #n := 3; END_IF;", "n : Int;", {"n": 2})
row(g, "CASE", "CASE 5 OF 1: #n := 1; 4..6: #n := 2; ELSE #n := 3; END_CASE;", "n : Int;", {"n": 2})
row(g, "FOR, EXIT, CONTINUE", "#n := 0; FOR #i := 1 TO 9 DO IF #i = 2 THEN CONTINUE; END_IF; IF #i = 5 THEN EXIT; END_IF; #n += #i; END_FOR;", "i : Int; n : Int;", {"n": 8})
row(g, "WHILE, REPEAT", "#n := 0; WHILE #n < 3 DO #n += 1; END_WHILE; REPEAT #n += 1; UNTIL #n >= 6 END_REPEAT;", "n : Int;", {"n": 6})
row(g, "GOTO, labels", "#n := 0; again: #n += 1; IF #n < 4 THEN GOTO again; END_IF;", "n : Int;", {"n": 4})
row(g, "RETURN, REGION, comments", "REGION r\n (* c *) #n := 1; // c\n END_REGION RETURN; #n := 2;", "n : Int;", {"n": 1})
row(g, "Calls of FCs and FBs", "#n := \"Twice\"(in := 4);", "n : Int;", {"n": 8})
row(g, "STP", "STP();", note="the CPU goes to STOP")
row(g, "RE_TRIGR", "RE_TRIGR(); #n := 1;", "n : Int;", {"n": 1}, "counts only with a CPU type; C++ has no cycle monitoring")
row(g, "WAIT", "WAIT(10); #n := 1;", "n : Int;", {"n": 1}, "takes time only with a CPU type")
row(g, "GET_ERROR", "#a[#i] := 7; GET_ERROR(#e); #n := #e.ERROR_ID;", "a : Array[0..3] of Int; i : DInt := 9; e : ErrorStruct; n : Word;", {"n": 0x2523},
    "the block goes on after a write outside an array")
row(g, "GET_ERR_ID", "#v := #a[#i]; #n := GET_ERR_ID();", "a : Array[0..3] of Int; i : DInt := 9; v : Int := 5; n : Word;", {"v": 0, "n": 0x2522},
    "a read outside an array gives 0, and the block goes on")
row(g, "INIT_RD", "#s := INIT_RD(#no);", "no : Bool; s : Int := 7;", {"s": 0}, "without REQ; with it, 16#80B5 outside a startup OB and in one: tests/test_extended.py")

g = "Communication"
row(g, "TCON, TDISCON", "#c(REQ := FALSE, ID := 1, CONNECT := #p); #d(REQ := FALSE, ID := 1);", "p : TCON_IP_v4; c : TCON; d : TDISCON;",
    note="exchange with a loopback partner: tests/test_cpp.py")
row(g, "TSEND, TRCV", "#s(REQ := FALSE, ID := 1, DATA := #a); #r(EN_R := FALSE, ID := 1, DATA := #a);", "a : Array[0..7] of Byte; s : TSEND; r : TRCV;",
    note="the same")
compact = "exchange with a loopback partner: tests/test_compact_putget.py"
row(g, "TSEND_C", "#s(REQ := FALSE, CONT := FALSE, CONNECT := #p, DATA := #a);",
    "a : Array[0..7] of Byte; p : TCON_IP_v4; s : TSEND_C;", note=compact)
row(g, "TRCV_C", "#r(EN_R := FALSE, CONT := FALSE, CONNECT := #p, DATA := #a);",
    "a : Array[0..7] of Byte; p : TCON_IP_v4; r : TRCV_C;", note=compact)
served = "against snap7's S7 server: tests/test_compact_putget.py"
row(g, "PUT", "#i(REQ := FALSE, ID := W#16#100, ADDR_1 := P#M0.0 BYTE 8, SD_1 := #a);", "a : Array[0..7] of Byte; i : PUT;", note=served)
row(g, "GET", "#i(REQ := FALSE, ID := W#16#100, ADDR_1 := P#M0.0 BYTE 8, RD_1 := #a);", "a : Array[0..7] of Byte; i : GET;", note=served)
modbus = "against pymodbus: verify.py"
row(g, "MB_CLIENT", "#i(REQ := FALSE, DISCONNECT := FALSE, MB_MODE := 0, MB_DATA_ADDR := 40001, MB_DATA_LEN := 4, CONNECT := #p, MB_DATA_PTR := #a);",
    "a : Array[0..3] of Word; p : TCON_IP_v4; i : MB_CLIENT;", note=modbus)
row(g, "MB_SERVER", "#i(DISCONNECT := TRUE, CONNECT := #p, MB_HOLD_REG := #a);",
    "a : Array[0..3] of Word; p : TCON_IP_v4; i : MB_SERVER;", note=modbus)
datagrams = "datagrams from and to a loopback partner: tests/test_extended.py"
row(g, "TUSEND", "#i(REQ := FALSE, ID := 1, LEN := 8, DATA := #a, ADDR := #p);", "a : Array[0..7] of Byte; p : TADDR_Param; i : TUSEND;", note=datagrams)
row(g, "TURCV", "#i(EN_R := FALSE, ID := 1, DATA := #a, ADDR := #p);", "a : Array[0..7] of Byte; p : TADDR_Param; i : TURCV;", note=datagrams)

g = "Date and time"
row(g, "RD_SYS_T, RD_LOC_T, DTL", "#s := RD_SYS_T(#t); #a := #s = 0; #s := RD_LOC_T(#t); #q := #a AND #s = 0 AND #t.YEAR >= 1990;",
    "t : DTL; s : Int; a : Bool; q : Bool;", {"q": True}, "a clock: the time is not compared; the status and a sensible year are checked")
row(g, "T_ADD, T_SUB, T_DIFF", "#t := T_ADD(IN1 := T#1s, IN2 := T#2s);", "t : Time;", {"t": 3000})
row(g, "RUNTIME", "#r := RUNTIME(#m); #q := #r >= 0.0;", "r : LReal; m : LReal; q : Bool;", {"q": True}, "a clock: checked to be not negative")
row(g, "CONCAT_DATE_TOD (T_COMBINE), T_DIFF of two DTL", "#stamp := CONCAT_DATE_TOD(IN1 := #d, IN2 := #clock); #u := T_ADD(IN1 := #stamp, IN2 := T#90s); #ms := T_DIFF(IN1 := #u, IN2 := #stamp); #y := #stamp.YEAR;",
    "d : Date; clock : Time_Of_Day; stamp : DTL; u : DTL; ms : Time; y : UInt;", {"ms": 90000, "y": 1990})
for name in ("WR_SYS_T", "WR_LOC_T"):
    row(g, name, f"#stamp := CONCAT_DATE_TOD(IN1 := #d, IN2 := #clock); #s := {name}(IN := #stamp); #s := RD_SYS_T(#now); #y := #now.YEAR;",
        "d : Date; clock : Time_Of_Day := TOD#12:00:00; stamp : DTL; now : DTL; s : Int; y : UInt;", {"y": 1990}, "sets softplc's clock only; not in the PLC program")
row(g, "T_CONV (TIME_TO_DINT, DINT_TO_TIME)", "#d := TIME_TO_DINT(T#1s); #t := DINT_TO_TIME(5);", "d : DInt; t : Time;", {"d": 1000, "t": 5},
    "SCL writes T_CONV by the data types")
row(g, "SET_TIMEZONE", "#z.Bias := 90; #i(REQ := TRUE, TimeZone := #z); IF #i.DONE THEN #s := RD_SYS_T(#a); #s := RD_LOC_T(#b); #m := T_DIFF(IN1 := #b, IN2 := #a); END_IF;",
    "z : TimeTransformationRule; i : SET_TIMEZONE; a : DTL; b : DTL; s : Int; m : Time;", {"m": 5400000}, "sets softplc's time zone only; the two clocks are not compared; not in the PLC program")

g = "Extended: hardware, files, diagnostics"
for name in ("UPDAT_PI", "UPDAT_PO", "RDREC", "WRREC", "GETIO", "SETIO", "RALRM", "RD_DPAR", "ATTACH", "DETACH",
             "QRY_CINT", "SRT_DINT", "CREATE_DB", "DELETE_DB", "DataLogCreate", "DataLogWrite", "GEN_DIAG",
             "GET_DIAG", "DeviceStates", "ModuleStates", "LED"):
    row(g, name, "#i();", f"i : {name};") if name in ("RDREC", "WRREC", "RALRM") else row(g, name, f"{name}();")


# what to do next, of what is missing: P1 common in programs and needs no hardware, P2 less common, P3 needs hardware
PRIORITY = {"P2": ("ATH", "HTA", "ReadFromArrayDB", "WriteToArrayDB", "ReadFromArrayDBL", "WriteToArrayDBL", "WAIT",
                   "GET_ERROR", "GET_ERR_ID", "INIT_RD", "T_CONV", "SET_TIMEZONE", "TUSEND", "TURCV")}


def priority(found):
    if found["group"].startswith("Extended"):
        return "P3"
    return next((rank for rank, names in PRIORITY.items() if found["what"] in names), "P1")


def files(rows):
    """Each row an FB with its instance DB, all called by one OB."""
    text, calls = TYPES, []
    for n, found in rows:
        declared = f"VAR\n    {found['vars']}\nEND_VAR\n" if found["vars"] else ""
        access = "{ S7_Optimized_Access := 'FALSE' }\n" if " AT " in found["vars"] else ""
        text += (f'FUNCTION_BLOCK "T{n}"\n{access}{declared}BEGIN\n    {found["body"]}\nEND_FUNCTION_BLOCK\n'
                 f'DATA_BLOCK "T{n}_DB" "T{n}" BEGIN END_DATA_BLOCK\n')
        calls.append(f'    "T{n}_DB"();')
    return text + 'ORGANIZATION_BLOCK "Main"\nBEGIN\n' + "\n".join(calls) + "\nEND_ORGANIZATION_BLOCK\n"


def run(kind, rows, cycles=3):
    """({row number: {variable: value}}, the CPU)."""
    with tempfile.TemporaryDirectory() as folder:
        Path(folder, "Main.scl").write_text(files(rows), encoding="utf-8")
        loaded = program.load(folder)
        loaded.numbers["Std"] = 1
        if loaded.problems:
            raise ValueError(loaded.problems[0])
        cpu = kind(loaded).start()
        for _ in range(cycles):
            cpu.cycle()
        if cpu.state != "RUN" and not any("STP" in found["body"] for _, found in rows):
            raise ValueError(cpu.reason)
        values = {n: {} for n, _ in rows}
        for name, get, _, _ in cpu.leaves():
            block, _, variable = name.partition(".")
            if block.strip('"').endswith("_DB"):
                values[int(block.strip('"')[1:-3])][variable.replace('"', "")] = get()
        state = cpu.state
        cpu.close()
    return values, state


def why(error):
    text = str(error).split("\n")[0].replace("|", "/")
    for start in ("not supported in ", "fault in "):
        if text.startswith(start):
            text = text.split(": ", 1)[-1]
    return text if len(text) <= 90 else text[:87] + "..."


def measure():
    python, native = {}, {}
    wanted = [(n, found) for n, found in enumerate(ROWS) if found["body"] is not None]
    for n, found in wanted:  # one by one: what one refuses must not hide the others
        try:
            values, _ = run(Cpu, [(n, found)])
            bad = {k: values[n].get(k) for k, v in found["expect"].items() if values[n].get(k) != v}
            python[n] = (not bad, values[n], f"wrong value: {bad}" if bad else "")
        except Exception as error:  # noqa: BLE001 - what it says is the result
            python[n] = (False, {}, why(error))
    supported = []
    for n, found in wanted:
        try:
            with tempfile.TemporaryDirectory() as folder:
                Path(folder, "Main.scl").write_text(files([(n, found)]), encoding="utf-8")
                loaded = program.load(folder)
                loaded.numbers["Std"] = 1
                if loaded.problems:
                    raise ValueError(loaded.problems[0])
                cpp.translate(Cpu(loaded))
            supported.append((n, found))
        except Exception as error:  # noqa: BLE001
            native[n] = (False, why(error))
    # STP stops the CPU and SET_TIMEZONE changes the local time of the other rows
    by_itself = lambda found: "STP" in found["body"] or "SET_TIMEZONE" in found["what"]  # noqa: E731
    together = [one for one in supported if not by_itself(one[1])]
    alone = [one for one in supported if by_itself(one[1])]
    for group in [together, *[[one] for one in alone]]:
        try:
            values, _ = run(NativeCpu, group)
            results = {n: values[n] for n, _ in group}
        except Exception:  # noqa: BLE001 - find the one that doesn't compile or run
            results = {}
            for n, found in group:
                try:
                    results[n] = run(NativeCpu, [(n, found)])[0][n]
                except Exception as error:  # noqa: BLE001
                    native[n] = (False, why(error))
        for n, got in results.items():
            found = ROWS[n]
            different = [k for k, v in python[n][1].items() if v is not None and got.get(k) != v
                         and "not compared" not in found["note"]
                         # a Variant parameter is a reference: the compiled instance keeps no copy of it
                         and not any(f".{p}" in k for p in ("CONNECT", "DATA", "ADDR", "TIMEZONE"))]
            native[n] = (not different, f"differs from Python: {', '.join(different)}" if different else "")
    return python, native


MEASURED = Path(__file__).resolve().parent / "plcsim.json"  # verify.py --against --record: what a CPU gave


def fingerprint(found):
    """Of a row's program and values: a row that was changed since has to be measured again."""
    return hashlib.sha256(json.dumps([found["body"], found["vars"], found["expect"]]).encode("utf-8")).hexdigest()[:16]


def on_plcsim(found):
    """"yes", "changed since", or "" for a row that was not compared."""
    held = measured().get("rows", {}).get(found["what"])
    return "" if not held else "yes" if held == fingerprint(found) else "changed since"


def measured():
    return json.loads(MEASURED.read_text(encoding="utf-8")) if MEASURED.is_file() else {}


def report(python, native):
    lines = ["# softplc: SCL coverage", "",
             f"Made by `python coverage_report.py` on {datetime.date.today():%Y-%m-%d}; don't edit by hand.", "",
             "Each row is a small program run in the interpreter (Python) and compiled (C++).",
             "**yes** means it ran, the value in the last column (where one is given) came out, and C++ gave the same values as Python.",
             *([f"**PLCSIM**: yes means TIA Portal {measured()['tia']} compiled the row's program and {measured()['cpu']} gave "
                f"the same value (measured {measured()['date']}, `verify.py --against`). Empty means it was **not** compared with a CPU: the "
                "expected value is then our reading of Siemens' documentation. For the communication rows it means that the exchange with a PC came right: `partner.py --against`."] if measured() else
               ["It does **not** mean a CPU does the same: nothing here was compared with PLCSIM or a PLC."]), ""]
    totals = []
    for group in dict.fromkeys(found["group"] for found in ROWS):
        counted = [(n, found) for n, found in enumerate(ROWS) if found["group"] == group and found["body"] is not None]
        totals.append((group, sum(python[n][0] for n, _ in counted), sum(native[n][0] for n, _ in counted),
                       sum(on_plcsim(found) == "yes" for _, found in counted), len(counted)))
    lines += ["## Summary", "", "| Group | Python | C++ | PLCSIM | Rows |", "|---|---|---|---|---|"]
    lines += [f"| {' | '.join(map(str, total))} |" for total in totals]
    lines += [f"| **All** | {' | '.join(f'**{sum(t[i] for t in totals)}**' for i in range(1, 5))} |", ""]
    open_ = [(f"`{found['what']}`".replace("|", "\\|"), "the row was changed since" if on_plcsim(found) else "not in the PLC program yet: it could be" if found["what"].startswith('"DB".%')
              else "the program reaches a data block by its number, which TIA gives"
              if "16#84" in found["body"] or "%DB" in found["body"] else "it would change the CPU: its clock, its time zone or its load memory" if "not in the PLC program" in found["note"]
              else "needs an S7 connection in the TIA project: examples/communication" if found["group"] == "Communication" else "in the PLC program, not measured yet" if found["expect"] else "no value to compare")
             for n, found in enumerate(ROWS) if found["body"] is not None and python[n][0] and on_plcsim(found) != "yes"]
    if measured() and open_:
        why = {}
        for name, reason in open_:
            why.setdefault(reason, []).append(name)
        lines += ["## Runs here, not compared with a CPU", "", "| Why | Rows |", "|---|---|", *(f"| {k} | {', '.join(v)} |" for k, v in why.items()), ""]
    missing = {}
    for n, found in enumerate(ROWS):
        if found["body"] is not None and not (python[n][0] and native[n][0]):
            missing.setdefault(priority(found), []).append(f"`{found['what']}`")
    lines += ["## Missing, by priority", "", "P1: common in programs, needs no hardware. P2: less common. P3: needs hardware.", "",
              "| Priority | Missing |", "|---|---|"]
    lines += [f"| {rank} | {', '.join(missing.get(rank, [])) or 'none'} |" for rank in ("P1", "P2", "P3")]
    lines.append("")
    for group, *_ in totals:
        lines += [f"## {group}", "", "| Instruction or feature | Python | C++ | PLCSIM | Priority | Checked value | Note |", "|---|---|---|---|---|---|---|"]
        for n, found in enumerate(ROWS):
            if found["group"] != group:
                continue
            name = found["what"].replace("|", "\\|")
            if found["body"] is None:
                lines.append(f"| `{name}` | n/a | n/a | | | | {found['language']} |")
                continue
            checked = ", ".join(f"{k} = {v!r}" for k, v in found["expect"].items()) if python[n][0] else ""
            notes = [found["note"]] if found["note"] and python[n][0] else []
            if not python[n][0]:
                notes.append(python[n][2])
            elif not native[n][0]:
                notes.append(f"C++: {native[n][1]}")
            rank = "" if python[n][0] and native[n][0] else priority(found)
            lines.append(f"| `{name}` | {'yes' if python[n][0] else 'no'} | {'yes' if native[n][0] else 'no'} | {on_plcsim(found)} | {rank} | {checked} | {'; '.join(notes)} |")
        lines.append("")
    return "\n".join(lines)


def main():
    python, native = measure()
    target = Path(__file__).parent / "COVERAGE.md"
    target.write_text(report(python, native), encoding="utf-8", newline="\n")
    print(f"wrote {target}")
    for n, found in enumerate(ROWS):
        if n in python and (not python[n][0] or not native[n][0]):
            print(f"  {found['what']}: python {'yes' if python[n][0] else 'no: ' + python[n][2]}; "
                  f"c++ {'yes' if native[n][0] else 'no: ' + native[n][1]}")


if __name__ == "__main__":
    main()
