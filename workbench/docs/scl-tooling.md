# SCL language server, parser and compile check: evaluation

Assessed 2026-12-24. `s7-lsp` was installed and run; for the other projects only their pages were read.

## Short answer

- **No SCL language server is ready.** `s7-lsp`, the one candidate, rejects real TIA exports (trial below).
- **Do not write a compiler.** TIA Portal is the compiler, and `tia` already drives it.
- **`SCLV4_e.pdf` is not the right grammar reference** for S7-1500 SCL.
- **Recommended:** our own small server with TIA as the check: see *A real language server* below.

## Existing language servers

| Project | Usable from Claude Code | License | State by its own account |
|---|---|---|---|
| [Czarnak/s7-lsp](https://github.com/Czarnak/s7-lsp) | Yes in principle: a Python server over stdio | MIT | "Still in development"; 4 stars |
| [BjAlvestad/vscode-simatic-scl](https://github.com/BjAlvestad/vscode-simatic-scl) | No: a VS Code extension | none shown | "not ready for use" |
| [tia-forge/tialink](https://github.com/tia-forge/tialink) | Not a language server: a paid MCP gateway to TIA | closed | commercial |
| [Svyatogor3757/vscode-scl](https://github.com/Svyatogor3757/vscode-scl) | No: highlighting and snippets | unclear | editor assistance |

`s7-lsp` lists syntax and semantic diagnostics (undeclared variables, unknown types, duplicate
declarations, invalid assignments), symbols, go to definition, references, hover and completion
for `.scl`, `.udt`, `.db` and `.s7dcl`. Its README leaves open whether the PyPI package is
published and does not give a start command.

Siemens' own AX language server, used by the AX projects beside this one, is for AX Structured
Text. It was not tried on TIA SCL; the dialects differ (quoted block names, `#` locals,
`BEGIN`, `DATA_BLOCK`, attributes), so do not expect it to work.

## Trial of `s7-lsp` (commit 433c466)

Installed in a virtual environment and driven over stdio. The corpus was seven SCL, DB and UDT
files (3,397 lines) exported from Siemens' LMQTT client example, which TIA compiles with no errors.

**As exported: six of the seven files get a syntax error in their header**, so nothing below is
checked. Removing the `TITLE`, `AUTHOR`, `FAMILY` and `NAME` lines gets further, then:

| File | Then stops at or reports (all false) |
|---|---|
| `LMQTT_Client.scl` (3,068 lines) | syntax error at `Array[*] of Byte` |
| `LMQTT_ConvertToUtf8.scl` | syntax error at `WCHAR#' '` |
| `MqttDb.db` | syntax error at its `VAR` section |
| `IsIPAddress.scl` | `#IsIPAddress := ...` (the return value) as undeclared; system type `IP_V4` unknown |

On a small block with one mistake introduced at a time:

| Caught | Missed |
|---|---|
| missing `;` and `END_IF` (message names only a character) | `Bool` or `String` assigned to an `Int` |
| undeclared `#variable`, unknown type, duplicate declaration | call of a block that does not exist |
| assignment to a `VAR_INPUT` | wrong parameter name of a timer |
| | undeclared name written without `#` |

`TON_TIME` was reported as an unknown type in correct code. Hover, go to definition,
references and completion of locals worked; the outline lists only the `VAR` sections.

**Verdict:** not ready for TIA exports, and not worth wiring into Claude Code yet, as false
errors would mislead. The header lines, `Array[*]`, typed character literals, the return value
and the system types are each small, well-defined fixes to offer upstream (MIT license).
After those, try the corpus again: the parser may stop at further constructs.

### Wiring a server into Claude Code

A plugin declares it in `.claude-plugin/plugin.json` ([reference](https://code.claude.com/docs/en/plugins-reference)):

```json
{
  "name": "scl-lsp",
  "lspServers": {
    "scl": {
      "command": "s7-lsp",
      "extensionToLanguage": { ".scl": "scl", ".udt": "scl", ".db": "scl" }
    }
  }
}
```

This is untested, and the `command` is assumed from the package's entry point.

## The manual

`SCLV4_e.pdf` is *Structured Control Language (SCL) for S7-300/S7-400*, Siemens 1998.

| Good for | Not good for |
|---|---|
| block structure (chapter 8) | S7-1500 types: `LREAL`, `LINT`, `VARIANT` never appear |
| lexical rules (appendix B) | `REGION` never appears |
| operator precedence, control statements (13, 15) | symbolic names, optimised blocks and system instructions as TIA uses them today |
| source order: called blocks before callers (8.1) | a machine-readable grammar: appendix C is syntax diagrams, lost in text extraction |

Use the TIA Portal help of the installed version as the reference, and real exports as the test corpus.

## Parser

| Level | Gives | Effort | Status |
|---|---|---|---|
| 1. Blocks, sections, declarations | safe text edits: add blocks, variables, statements | small | done: `python/scl.py` |
| 2. Statements and expressions to a syntax tree | refactoring, call graph, unused variables | weeks | not started |
| 3. Names and types across files | semantic diagnostics | months: every instruction and library signature is needed | not started |

For level 2: a hand-written recursive descent parser over the tokens of `scl.py`, or a `lark`
grammar as `s7-lsp` uses. It needs error recovery, so that one mistake does not hide the rest
of a file, and positions on every node. Start from exports of real projects: the manual's
grammar would reject current code.

`scl.py` does not check anything inside a body. A file it accepts can still fail in TIA.

## Compile check

TIA is the only authority. What exists today:

```python
with Tia(r"C:\Temp\check\Check.ap21") as tia:
    plc = tia.plc()
    plc.import_sources("Types.udt", "Motor.scl")
    for message in plc.compile()["messages"]:
        print(message["state"], message["text"])
```

- Use a scratch copy of the project: importing overwrites blocks of the same name.
- Keep one session open; starting TIA Portal is the slow part.
- An import that fails reports an error message rather than per-line diagnostics. Compile
  messages name the block, with the line number in the text when TIA gives one.

A compiler of our own would have to reproduce TIA's type rules and instruction set, and its
"no errors" would still need TIA to confirm it. Not worth building.

## A real language server: what is missing

Assessed 2026-12-24 for two users: Claude Code, and the web UI's SCL editor.

### What exists

`python/webmon/sclcheck.py`: a token scan that reports structure and unknown names, called over
HTTP by the web editor, which also colours the text. It speaks no LSP, reads one text at a time,
and takes the project's names from the web UI's export.

### What Claude Code needs

From the [plugin reference](https://code.claude.com/docs/en/plugins-reference) (not yet tried here):

- A plugin with an `lspServers` entry: `command` (found on `PATH`), `extensionToLanguage`, and
  optionally `args`. Stdio only; logs must go to stderr. Load it with `--plugin-dir` or a marketplace.
- Diagnostics: after Claude edits a matching file, the server's errors and warnings reach Claude.
- Navigation, through the `LSP` tool: go to definition, find references, hover, document and
  workspace symbols, implementations, call hierarchy. It has no completion or rename.
- Files on disk. The sources must be exported from TIA into a folder (`.scl`, `.udt`, `.db`, and
  the tag tables), and edits must go back with an import.

### Measured: our check against TIA

Sixteen single mistakes in one function block, each imported and compiled in a TIA session that
stayed open:

| | Mistakes |
|---|---|
| Both report (4) | missing `;`, undeclared `#name`, unknown global name, unknown DB member |
| Only TIA reports (9) | type mismatch (both directions), unknown FB parameter, unknown data type, unknown function, wrong argument count, operator on a wrong type, `EXIT` outside a loop, member of a non-structure |
| Neither reports (3) | local written without `#`, assignment to an input, a variable declared twice |

**An open session answers in 0.4 to 1.5 s** (8 s for the first compile). The 30 to 40 s of the web
UI's "Check with TIA" is mostly starting TIA Portal. TIA gives a line counted from `BEGIN` and no
column.

### Measured: s7-lsp on the same code

On 54 SCL, DB and UDT files (our exports, examples and the LMQTT client), driven over LSP:
**35 stop at a syntax error**, so nothing after it is checked. Our scan reports nothing on them,
though that mostly shows it is permissive: it does not parse statements.

### The gaps

| Part | Today | Needed | Size |
|---|---|---|---|
| Protocol: stdio, open/change/save, published diagnostics | none | a server around the checker | small |
| Claude Code plugin | none | manifest and `lspServers` entry | small |
| Workspace: all files and tag tables of an export, kept current | one text, names from the web export | an index of blocks, types, tags, members | small to medium |
| Declarations and references with positions | names only, discarded after each check | a symbol table; gives definition, references, hover, symbols, call hierarchy, and completion for the web UI. No expression parser needed | medium |
| Types, signatures of instructions and blocks | none | offline: see *Offline, without TIA* | large |
| TIA diagnostics | on request, starts TIA each time, nothing kept open | a worker with an open session on a scratch copy of the project | medium |
| Checks TIA does not make | none | local without `#`, duplicate declaration, assignment to an input | small |

### Design

One analysis package, two fronts:

```
sclang  (scan, symbol table, quick checks)
  |-- stdio LSP server   -> Claude Code, other editors
  |-- webmon (in process) -> the web editor
  '-- TIA worker          -> real diagnostics, about 1 s when warm
```

The web UI imports the package directly; it has no need to speak LSP over HTTP. The TIA worker
should be one process that both fronts call, so that only one TIA Portal is started.

Build our own rather than fork `s7-lsp`: it has the protocol and navigation, but its grammar
rejects most of our files, and its MIT code remains usable as a reference.

### Step 1 is built

`python/sclang/` (checker and stdio server) and the plugin, now `plugins/scl-language-server/` (installable since 2026-12-28). Tried with
Claude Code 2.1.337 in short headless runs:

| Question | Result |
|---|---|
| Do diagnostics reach Claude? | Yes, after an edit, loaded with `--plugin-dir` |
| Late ones (server answer delayed 3 s) | Yes, with a later step. Delayed 1.5 s or 8 s in a run that ended right after: not seen |
| First edit of a session | The server starts then; a run that ended at once missed the answer |
| Files in Claude's own scratch folders | Claude Code starts no language server for them |
| Loading from `.claude/skills` without a flag | Not loaded in `openness`, a folder never trusted in the CLI. The same layout loads in the trusted `ax_dev`; trust as the cause is not confirmed |

### Offline, without TIA

The server already is offline: 2,151 lines in 18 ms, first answer 0.22 s including the scan of this
folder. The `st-lsp` plugin of `ax_dev` is a router in front of Siemens' own `st-ls.exe`; Siemens
ships no such program for TIA SCL, so the analysis has to be ours. `ax_dev/tools` shows it can be
done in Python: `st_sim.py` has its own tokenizer and parser for AX ST, and `st_check.py` reports
names and type mismatches offline. The dialects differ, so this is precedent more than shared code.

To catch offline what only TIA caught above:

| Needs | Catches | Size |
|---|---|---|
| Statement and expression parser | `EXIT` outside a loop, syntax | medium |
| Declared types from the workspace | unknown type, member of a non-structure, assignment and operator types | medium |
| Interfaces of the project's blocks | wrong parameter and argument count for own blocks | small once types exist |
| A hand-written table of standard instructions | the same for `TON`, conversions, math | grows with use; anything not listed must stay silent |

TIA then stays the final compile at save or download, not the source of editor diagnostics.

### Parser and types are built

`sclang/parser.py`, `symbols.py` and `semantics.py`. The assignment, operator and constant rules are
TIA's own answers: one block with every pair of 25 types was compiled and the failing lines recorded
(`sclang/tia_rules.json`; TIA V21, IEC check off).

| Compared with TIA on 46 single changes to one block | |
|---|---|
| TIA reports an error | 30 |
| Also caught offline | 27 before the last two fixes, 29 expected after them (covered by unit tests, not re-compared) |
| Left to TIA | a call of a function that does not exist: the list of instructions is incomplete |
| Reported offline on lines TIA accepts, as errors | 0 |

No findings on 51 real files; 3,068 lines checked in 50 ms. Not covered: most standard
instructions, multi-dimensional index counts, `VARIANT` and references, the IEC check setting.

### Sources the rules are checked against

| Source | Used for | Result |
|---|---|---|
| TIA V21 help, `Help\en-US\ProgDatentypenenUS.zip`, "Implicit conversion of ..." | assignment rules | all 576 cells of the 24 tables match `tia_rules.json` (IEC check off) |
| TIA V21 help, `ProgBlockSCLenUS.zip`, "Operators and operator precedence", "Arithmetic expressions" | parser and result types | fixed: a sign binds tighter than `**`, `**` runs left to right and gives a floating-point number, `+=` is now type-checked |
| TIA V21 help, `ProgSCL2MenUS.zip`, instruction pages | parameters of timers, counters, edge triggers | `TONR`, `CTU`, `CTD`, `CTUD` added |
| [Siemens: IEC 61131-3 compliance, 3rd edition, 2015](https://cache.industry.siemens.com/dl/files/748/109476748/att_845621/v1/IEC_61131_compliance_en_US.pdf) | which parts of the standard STEP 7 supports | not used for rules: it is for V13 SP1 |

The IEC 61131-3 standard itself is a paid document and was not consulted; where SCL and the standard
differ, TIA is what compiles.

Not yet applied: the same tables say that **with the IEC check on** (TIA's default for new blocks) 221
of those conversions are refused. The checker uses the permissive column, so on such blocks it stays
quiet where TIA reports an error. SimaticML exports carry the setting (`IsIECCheckEnabled`).

Other projects: [rung](https://github.com/sa1ntsinner/rung) (language server with its own type
rules, and TIA compile errors through Openness; core under BUSL-1.1, grammar MIT),
[s7-lsp](https://github.com/Czarnak/s7-lsp) (offline, MIT; stopped at a syntax error in 35 of 54 files here).

### Tried on outside code

Two MIT projects (20 `.scl` files, 5,090 lines):
[OpenPID-TIA-SCL](https://github.com/LCC-Automation/OpenPID-TIA-SCL) and
[Siemens-SCL-Source-Files](https://github.com/lopez-dev/Siemens-SCL-Source-Files). The first run gave
212 findings. 66 were our faults, now fixed: `NAME := x` at the start of a line was read as a header
line; `0` and `1` are Bool values (measured with TIA on 23 lines; `2` is refused, as are
`Int = TRUE` and `Char = 1`); `LDT` was missing; `#timer.TON(...)` is a call. The 146 left are
warnings for local names written without `#`.

### Order of work

1. ~~Stdio server and plugin.~~ Done.
2. ~~Parser and types, offline.~~ Done.
3. Navigation and hover from the symbol table, in both fronts.
4. Completion in the web editor; more instructions.
5. Optional: TIA worker with an open session, for what no offline rule covers.

### Risks

- **Late diagnostics** reach Claude only if it is still working when they are published.
- **TIA tier limits:** Windows with a TIA licence; an Openness approval for a new program; about
  30 s to start; memory; the scratch copy drifts if the project changes elsewhere.
- **Import order:** a changed UDT or interface must be imported before its users.
- **A clean result is not proof.** TIA reported nothing for a duplicate declaration here; whether
  it dropped or merged the line was not examined.

## Running without "Yes to all"

TIA approves an exact file. Its entry under
`HKLM\SOFTWARE\Siemens\Automation\Openness\AllowList\tia.exe` holds the path, the file's
last-write time (UTC) and its SHA-256 hash in Base64. On this machine the newest entry matches
the current build exactly, and there is one entry for each build that was approved. Normal
users can only read the key; writing it needs administrator rights.

**Done: a stable launcher.** TIA checks the exe only, so `tia.exe` now just loads `tia.core.dll`.
Tested: after a change to the DLL a command ran against TIA with no new approval entry. The cost
is that the approval covers whatever DLL lies beside the exe.

| Way | Clicks | Verdict |
|---|---|---|
| Stable launcher, installed with `install.ps1` | once | **in use** |
| An administrator script that writes the entry after each build | none, after elevation is set up | possible, but removes the protection for whatever that script signs |
| Give your user write rights on the `tia.exe` key | none | any program running as you can approve itself under that name; not advised |
| Click the dialog by UI automation | none | the elevation prompt that follows is on the secure desktop, so it does not work unattended |

The dialog exists so that a person decides which programs may change engineering projects and
reach PLCs. No script for writing the approval entry is included here; the launcher keeps that
first decision with a person.

## LAD, FBD, addresses and writes (2026-12-27)

### What is new

| Module | Does |
|---|---|
| `sclang/ladder.py` | Reads LAD and FBD blocks from SimaticML: the interface, and each network's parts (contacts, coils, `O`/`A`/`X`, timers, calls) and wires. Checks them, and prints each network as statements (`python -m sclang.ladder Block.xml`), which is for reading only |
| `sclang/addresses.py` | Reads `%I0.0`, `%MW10`, `%IW256:P` and `%DB5.DBX2.1`; reports a malformed address, a data type that does not fit its address, and overlapping tags |
| `sclang/writes.py` | What every block writes, SCL and LAD alike: a program that writes an input tag; one output written in more than one place; absolute access (`%DBn.DBX..`, `"DB".DBX..`) into a DB with optimized access |
| `sclang/xmltree.py` | XML with line numbers, so that findings point at the line in the export |

- **Language server:** it now also takes `.xml` files. A LAD/FBD block or a tag table gets findings; other XML gets none.
- **Plugin and extension:** the Claude Code plugin (0.2.0) lists `.xml`. The VS Code extension sends exported blocks and tag tables to the server; it still starts on SCL files, so an XML file alone does not start it.
- **Workspace:** it reads SimaticML blocks, so SCL code knows the interfaces of LAD blocks and the numbers of DBs exported as XML.

### Checks on LAD and FBD

| Check | Severity |
|---|---|
| Local operand not in the interface; instance of a timer not declared | error |
| Global operand not in the project (with a tag table present) | warning |
| Contact or coil on an operand that is not Bool | error |
| Contact or coil without operand, or not connected on its left; open input of `O`/`A`/`X` | error |
| Timer without `IN` or `PT` | error |
| Call: parameter the block does not have; an FC input or IN_OUT not connected (an FB's IN_OUT likewise) | error |
| Coil or output on an input of the block | warning |

Across the project, through `python -m sclang.audit`:
- **Coil or assignment on an `%I` tag** (warning).
- **The same output written in two places** (warning). That means two blocks, or two networks of one LAD block, each with a coil or an assignment that computes a value. Set and reset coils, and `:= TRUE` or `:= FALSE` in SCL, are a handshake, so they are not counted. Several assignments within one SCL block count as one place.

### Tests

- `test_checker.py` (28 tests): addresses, tag tables, one change at a time to the example LAD block (`examples/conveyor/blocks/Conveyor.xml`), the checks across files, and the server on XML.
- `test_faults.py`: the 30 single mistakes, of which 25 are caught. It records why each of the other five is not caught:
  - three are deliberate: `Int := Real` is allowed with the IEC check off; a reset in the same block; a DB number that is not in the source;
  - two need TIA's answer first: `PT := 5`, and a missing `;` before `END_FOR`.
- Both run on Linux, without TIA.

### Not yet known, and open
- **The LAD/FBD reader has not seen a real V21 export yet.** `Conveyor.xml` was written by hand in the shape the Openness documentation gives. Next step: export a few LAD and FBD blocks from TIA V21 (`tia blocks export`) and add them as test cases; any element the reader does not know is skipped silently.
- **Instructions the reader knows:**
  - contacts and coils (including edge and set/reset);
  - `O`, `A`, `X` and `Not`;
  - the timers and counters in `INSTANCES`;
  - calls.

  Boxes such as `Move`, `Add` or comparators are read and shown, but their pins are not checked.
- **The tag rules have not been compared with TIA yet:** address widths and bits are taken from the help's data type pages.
- **SCL inside SimaticML** (structured-text tokens) is not read; use the `.scl` export for SCL blocks.
- **IEC check on:** still the permissive rules only (see above).
