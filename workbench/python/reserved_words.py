"""Writes docs/reserved-words.md: which reserved words the offline check reports as the name of a variable.

    python reserved_words.py

The last column is what the check says now: each word is declared in a function block and the block is checked.
"""
import json
import re
import sys
import tempfile
from pathlib import Path

from sclang import semantics
from sclang.audit import audit

REPO = Path(__file__).resolve().parents[2]
OUT = REPO / "docs" / "reserved-words.md"
# standard identifiers of the same manual, sections 5.6 to 5.9: one example of each form
IDENTIFIERS = "DB1 FB1 FC1 OB1 SDB1 SFC1 SFB1 UDT1 T1 C1 Z1 I Q M E A MW10 PQW5".split()
# the keywords of section 5.3 of the manual "S7-SCL V5.3 for S7-300/400"
MANUAL_RESERVED = set("""AND ANY ARRAY AT BEGIN BLOCK_DB BLOCK_FB BLOCK_FC BLOCK_SDB BLOCK_SFB BLOCK_SFC BOOL BY BYTE CASE
    CHAR CONST CONTINUE COUNTER DATA_BLOCK DATE DATE_AND_TIME DINT DIV DO DT DWORD ELSE ELSIF EN OR END_CASE END_CONST
    END_DATA_BLOCK END_FOR END_FUNCTION END_FUNCTION_BLOCK END_IF END_LABEL END_TYPE END_ORGANIZATION_BLOCK END_REPEAT
    END_STRUCT END_VAR END_WHILE ENO EXIT FALSE FOR FUNCTION FUNCTION_BLOCK GOTO IF INT LABEL MOD NIL NOT OF OK
    ORGANIZATION_BLOCK POINTER PROGRAM REAL REPEAT RETURN S5TIME STRING STRUCT THEN TIME TIMER TIME_OF_DAY TO TOD TRUE
    TYPE VAR VAR_TEMP UNTIL VAR_INPUT VAR_IN_OUT VAR_OUTPUT VOID WHILE WORD XOR""".split())
# what TIA did with each word as a variable's name (the probe project, workbench/probes/reserved-words)
RESULTS = REPO / "workbench" / "probes" / "reserved-words" / "results.json"
# names of S7-1500 that the manual (for S7-300/400) does not have: chosen here, not from a Siemens list
LATER = ("SINT USINT UINT UDINT LINT ULINT LWORD LREAL LTIME LTOD LDT DTL WCHAR WSTRING VARIANT REF_TO "
         "REGION END_REGION DB_ANY CONSTANT NULL TITLE VERSION NAME").split()


def says(name):
    """"error", "warning" or "" for a variable of this name, and the check's words."""
    with tempfile.TemporaryDirectory() as folder:
        Path(folder, "Probe.scl").write_text(f'FUNCTION_BLOCK "Probe"\nVAR\n    {name} : Int;\nEND_VAR\nBEGIN\n'
                                             f"    #{name} := 1;\nEND_FUNCTION_BLOCK\n", encoding="utf-8")
        found = audit([Path(folder)])["findings"]
    worst = sorted(found, key=lambda f: f["severity"] != "error")
    return (worst[0]["severity"], worst[0]["message"]) if worst else ("", "")


def tia(word, results):
    if word in results["refused"]:
        return "refused"
    if word in results["not_compiled"]:
        return "does not compile"
    return "takes it" if word in results["taken"] else "not tried"


PROBE = REPO / "workbench" / "probes" / "reserved-words"


def probe():
    """A project with a function block for each word, which declares a variable of that name. "Make a TIA Project from
    the Sources" builds it into a new TIA project: each block TIA refuses is reported with its file."""
    words = dict.fromkeys(w.upper() for w in [*sorted(MANUAL_RESERVED), *IDENTIFIERS, *LATER,
                                              *sorted(semantics.REFUSED_DECLARATION)])
    source = PROBE / "src"
    source.mkdir(parents=True, exist_ok=True)
    for old in source.glob("P_*.scl"):
        old.unlink()
    for word in words:
        (source / f"P_{word}.scl").write_text(f'FUNCTION_BLOCK "P_{word}"\nVAR\n    {word} : Int;\nEND_VAR\nBEGIN\n'
                                              f"    #{word} := 1;\nEND_FUNCTION_BLOCK\n", encoding="utf-8", newline="\r\n")
    model = {"version": 1, "sourceFolder": ".", "plcs": [{"name": "probe", "folder": "src", "newProjectOnly": True}]}
    tia_model = {"project": "ReservedWordsProbe", "sources": ".",  # the address is of no PLC: nothing is downloaded
                 "plc": {"name": "probe", "type": "OrderNumber:6ES7 511-1AK02-0AB0/V2.9", "address": "192.168.10.250"}}
    for name, content in (("plc-project.json", model), ("tia-project.json", tia_model)):
        (PROBE / name).write_text(json.dumps(content, indent=2) + "\n", encoding="utf-8", newline="\n")
    (PROBE / "README.md").write_text(
        "# Reserved words probe\n\nMade by `python workbench/python/reserved_words.py --probe`.\n\n"
        "Which words does TIA Portal refuse as a variable name? One function block per word declares such a variable.\n\n"
        "1. Open this folder in the editor.\n2. Run **PLC Proof: Make a TIA Project from the Sources…**. It makes a new "
        "project `ReservedWordsProbe_<time>` and reports each block TIA refuses. No other project is changed.\n"
        "3. Each refused `P_<word>` is a word TIA does not take. The report saying that the project does not compile is "
        "expected.\n\n**Do not use Deploy, Compare, Push or Download here.** They are refused for this folder "
        "(`newProjectOnly` in `plc-project.json`).\n", encoding="utf-8", newline="\n")
    print(f"{len(words)} probes in {PROBE}")


def main():
    if "--probe" in sys.argv:
        return probe()
    groups = [("Keywords of the manual (section 5.3)", sorted(MANUAL_RESERVED)),
              ("Standard identifiers of the manual (sections 5.6 to 5.9)", IDENTIFIERS),
              ("Later names, not in that manual", LATER),
              ("Refused by TIA V21, in neither list", sorted(semantics.REFUSED_DECLARATION - MANUAL_RESERVED - set(LATER) - set(IDENTIFIERS)))]
    lines, totals = [], []
    results = json.loads(RESULTS.read_text(encoding="utf-8"))
    for title, words in groups:
        rows = [(word, tia(word.upper(), results), says(word)) for word in words]
        bad = [r for r in rows if r[1] in ("refused", "does not compile")]
        totals.append(f"| {title} | {len(rows)} | {len(bad)} | {sum(r[2][0] != 'error' for r in bad)} | "
                      f"{sum(r[2][0] == 'error' for r in rows if r not in bad)} |")
        lines += [f"## {title}", "", "| Word | TIA V21 | Offline check | What it says |", "|---|---|---|---|"]
        lines += [f"| `{word}` | {real} | {mark or 'nothing'} | {message.replace('|', '/')} |" for word, real, (mark, message) in rows]
        lines.append("")
    head = ["# Reserved words", "",
            "Made by `python workbench/python/reserved_words.py`: don't edit.", "",
            "Which names TIA Portal refuses for a variable, declared without quotes in a function block and used with `#`, "
            "and what the offline check says about the same.", "",
            f"Measured in {results['tia']} on {results['measured']}, one block per word "
            "([the probe project](../workbench/probes/reserved-words/)). **This is not every word TIA reserves:** only the "
            "words below were tried. They are the keywords and identifiers of Siemens' "
            "[S7-SCL V5.3 manual for S7-300/400](https://cache.industry.siemens.com/dl/files/793/5581793/att_66783/v1/SCL_e.pdf) "
            "and later names chosen here. A word TIA takes can still fail elsewhere: written alone, without `#`, or as a tag.", "",
            "| Group | Words | TIA refuses | of these the check misses | Check reports what TIA takes |", "|---|---|---|---|---|",
            *totals, ""]
    OUT.write_text("\n".join(head + lines), encoding="utf-8", newline="\n")
    print("\n".join(totals))


if __name__ == "__main__":
    main()
