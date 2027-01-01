"""Which uses of REF_TO does TIA Portal take? A project with one block for each, like reserved_words.py's probe.

    python workbench/python/references_probe.py

"Make a TIA Project from the Sources" builds it into a new TIA project; each block TIA refuses is reported with its file."""
import json
from pathlib import Path

PROBE = Path(__file__).resolve().parents[1] / "probes" / "references"


def block(kind, name, sections, body, result=""):
    declared = "".join(f"{section}\n    {text}\nEND_VAR\n" for section, text in sections)
    return f'{kind} "{name}"{result}\n{{ S7_Optimized_Access := \'TRUE\' }}\n{declared}BEGIN\n    {body}\nEND_{kind}\n'


def fc(name, temp, body, *more):
    return block("FUNCTION", name, [*more, ("VAR_TEMP", temp)], body, " : Void")


INT, USE = "p : REF_TO Int; n : Int;", '#p := REF("Data".n); #n := #p^;'
CASES = {  # name -> what it asks TIA, block
    "FC_Temp": ("a temporary of an FC", lambda n: fc(n, INT, USE)),
    "FC_Output": ("an output of an FC", lambda n: fc(n, "n : Int;", '#p := REF("Data".n);', ("VAR_OUTPUT", "p : REF_TO Int;"))),
    "FC_InOut": ("an in-out of an FC", lambda n: fc(n, "n : Int;", '#p := REF("Data".n);', ("VAR_IN_OUT", "p : REF_TO Int;"))),
    "FC_Result": ("the value of an FC", lambda n: block("FUNCTION", n, [("VAR_TEMP", "n : Int;")], f'#{n} := REF("Data".n);', " : REF_TO Int")),
    "FB_Temp": ("a temporary of an FB", lambda n: block("FUNCTION_BLOCK", n, [("VAR_TEMP", INT)], USE)),
    "FB_Static": ("a static of an FB", lambda n: block("FUNCTION_BLOCK", n, [("VAR", INT)], USE)),
    "FB_Input": ("an input of an FB", lambda n: block("FUNCTION_BLOCK", n, [("VAR_INPUT", "p : REF_TO Int;"), ("VAR_TEMP", "n : Int;")], "#n := #p^;")),
    "OB_Temp": ("a temporary of an OB", lambda n: block("ORGANIZATION_BLOCK", n, [("VAR_TEMP", INT)], USE)),
    "DB_Member": ("a member of a data block", lambda n: f'DATA_BLOCK "{n}"\n{{ S7_Optimized_Access := \'TRUE\' }}\nVAR\n    p : REF_TO Int;\nEND_VAR\nBEGIN\nEND_DATA_BLOCK\n'),
    "Type_Member": ("a member of a PLC data type", lambda n: f'TYPE "{n}"\nSTRUCT\n    p : REF_TO Int;\nEND_STRUCT;\nEND_TYPE\n'),
    "Type_Itself": ("a data type that refers to itself", lambda n: f'TYPE "{n}"\nSTRUCT\n    v : Int; following : REF_TO "{n}";\nEND_STRUCT;\nEND_TYPE\n'),
    "Array_Of": ("an array of references", lambda n: fc(n, "p : Array[0..1] of REF_TO Int; n : Int;", '#p[0] := REF("Data".n); #n := #p[0]^;')),
    "To_Array": ("a reference to an array", lambda n: fc(n, "p : REF_TO Array[0..3] of Int; n : Int;", '#p := REF("Data".a); #n := #p^[1];')),
    "To_Bool": ("a reference to a Bool", lambda n: fc(n, "p : REF_TO Bool; q : Bool;", '#p := REF("Data".q); #q := #p^;')),
    "To_String": ("a reference to a String", lambda n: fc(n, "p : REF_TO String; t : String;", '#p := REF("Data".t); #t := #p^;')),
    "To_Reference": ("a reference to a reference", lambda n: fc(n, "p : REF_TO Int; pp : REF_TO REF_TO Int; n : Int;", '#p := REF("Data".n); #pp := REF(#p); #n := #pp^^;')),
    "Of_Temp": ("REF of a temporary", lambda n: fc(n, INT, "#n := 1; #p := REF(#n); #p^ := 2;")),
    "Of_Input": ("REF of an input", lambda n: fc(n, "p : REF_TO Int; n : Int;", "#p := REF(#i); #n := #p^;", ("VAR_INPUT", "i : Int;"))),
    "Of_Static": ("REF of a static", lambda n: block("FUNCTION_BLOCK", n, [("VAR", "s : Int;"), ("VAR_TEMP", INT)], "#p := REF(#s); #p^ := 2;")),
    "Of_Standard": ("REF into a data block with standard access", lambda n: fc(n, INT, '#p := REF("Std".n); #n := #p^;')),
    "Of_Tag": ("REF of a memory address", lambda n: fc(n, INT, "#p := REF(%MW10); #n := #p^;")),
    "Write_Through": ("writing through ^", lambda n: fc(n, INT, '#p := REF("Data".n); #p^ := 3; #p^ += 1;')),
    "Null": ("NULL, and a comparison with it", lambda n: fc(n, "p : REF_TO Int; q : Bool;", "#p := NULL; #q := #p = NULL;")),
    "Equal": ("comparing two references", lambda n: fc(n, "p : REF_TO Int; r : REF_TO Int; q : Bool;", '#p := REF("Data".n); #r := #p; #q := #p = #r;')),
    "Wrong_Type": ("a reference to an Int from a Word", lambda n: fc(n, INT, '#p := REF("Data".w); #n := #p^;')),
    "No_Caret": ("a reference as a value, without ^", lambda n: fc(n, INT, '#p := REF("Data".n); #n := #p;')),
    "Attempt": ("?= from a Variant", lambda n: fc(n, "p : REF_TO Int; n : Int;", "#p ?= #v; IF #p <> NULL THEN #n := #p^; END_IF;", ("VAR_INPUT", "v : Variant;"))),
}


def main():
    source = PROBE / "src"
    source.mkdir(parents=True, exist_ok=True)
    for old in source.glob("R_*.*"):
        old.unlink()
    members = "VAR\n    n : Int; w : Word; q : Bool; t : String; a : Array[0..3] of Int;\nEND_VAR\nBEGIN\nEND_DATA_BLOCK\n"
    for name, optimized in (("Data", "TRUE"), ("Std", "FALSE")):
        (source / f"{name}.db").write_text(f'DATA_BLOCK "{name}"\n{{ S7_Optimized_Access := \'{optimized}\' }}\n{members}', encoding="utf-8", newline="\r\n")
    for name, (_, text) in CASES.items():
        text = text(f"R_{name}")
        suffix = ".udt" if text.startswith("TYPE") else ".db" if text.startswith("DATA_BLOCK") else ".scl"
        (source / f"R_{name}{suffix}").write_text(text, encoding="utf-8", newline="\r\n")
    model = {"version": 1, "sourceFolder": ".", "plcs": [{"name": "probe", "folder": "src", "newProjectOnly": True}]}
    tia = {"project": "ReferencesProbe", "sources": ".",  # the address is of no PLC: nothing is downloaded
           "plc": {"name": "probe", "type": "OrderNumber:6ES7 511-1AK02-0AB0/V2.9", "address": "192.168.10.250"}}
    for name, content in (("plc-project.json", model), ("tia-project.json", tia)):
        (PROBE / name).write_text(json.dumps(content, indent=2) + "\n", encoding="utf-8", newline="\n")
    rows = "\n".join(f"| `R_{name}` | {says} |" for name, (says, _) in CASES.items())
    (PROBE / "README.md").write_text(
        "# References probe\n\nMade by `python workbench/python/references_probe.py`: don't edit.\n\n"
        "Which uses of `REF_TO` does TIA Portal take? One block for each.\n\n"
        "1. Open this folder in the editor.\n2. Run **PLC Proof: Make a TIA Project from the Sources…**. It makes a new project "
        "`ReferencesProbe_<time>` and reports each block TIA refuses. No other project is changed, and nothing is downloaded.\n"
        "3. A refused block is an answer, not a fault: the report saying that the project does not compile is expected.\n\n"
        f"| Block | Asks about |\n|---|---|\n{rows}\n", encoding="utf-8", newline="\n")
    print(f"{len(CASES)} cases in {PROBE}")


if __name__ == "__main__":
    main()
