# The language server for a coding agent: what is missing

Date: 2026-12-28. Question: when Claude edits SCL or LAD, can it rely on the language server (`sclang`) to tell it what is wrong before the code goes to TIA Portal?

## How Claude Code uses a language server

From the Claude Code docs (plugins reference, code intelligence):
- **Diagnostics after each edit.** After Claude edits a file the server handles, Claude receives the errors and warnings, reported as "Found N new diagnostic issues in M files". Claude doesn't have to ask for them.
- **An `LSP` tool** that Claude calls itself (read only):
  - definition;
  - references;
  - hover;
  - symbols in a file;
  - symbol search across the workspace;
  - implementations;
  - call hierarchy.
- **Loading:** the server is declared by a plugin (`lspServers`), started by name from the PATH the first time Claude edits a matching file, and not started in cloud sessions.

## Where we are

| Piece | State |
|---|---|
| Plugin `scl-language-server` (`workbench/.claude/skills/scl-lsp`) | declares the server for `.scl .udt .db .xml`. **Not installed in the user's Claude Code:** loadable only with `--plugin-dir`, so in today's sessions Claude gets **no** SCL diagnostics after its edits |
| Diagnostics (push) | yes, for the edited file only |
| Definition, hover, document symbols | yes |
| References, workspace symbols, call hierarchy | **no** |

## What the checker catches: a probe of 35 agent mistakes

Each mistake was made once in real code: the TcpFrame library, its demo, and the bridge-test example with TIA's own `Lamp.xml`. The script is `python/agent_probe.py` (33 of the 35; the two LAD structure checks were run by hand). It should become a regression test.

**Caught: 24.**
- Structure:
  - missing `END_IF`, `;`, `END_REGION`;
  - an unclosed comment (reported at the block's end).
- Names:
  - undeclared locals;
  - a local without `#`;
  - unknown UDT and FB members;
  - an unknown FC or DB (only with a tag table in the folder).
- Calls:
  - wrong parameter names;
  - a missing FC parameter;
  - an output written with `:=` instead of `=>`;
  - a wrong TON parameter.
- Types:
  - Bool or Time into an Int;
  - a constant array index out of bounds;
  - writing an input (warning).
- LAD:
  - an unknown operand;
  - a non-Bool operand on a contact;
  - a coil or contact not wired;
  - malformed XML.

**Missed: 11.** TIA refuses most of these.

| Mistake | TIA | Fix |
|---|---|---|
| `#a = 1;` as a statement (`=` for `:=`) | error | a statement that is only an expression, not a call, is an error |
| Real into Int without a conversion | error | implicit-conversion table: Real → integer is not implicit |
| unknown function (`UDINT_TO_REALX`), `TON(...)` without an instance, an FB called without an instance | error | a call must resolve to a block, an instruction or an instance |
| `IF #bool = 1` | error | comparing Bool with an integer |
| a string literal longer than `String[n]` | error or truncation | check literal length (the parser now keeps n) |
| wrong parameter or member of TCON, TSEND, TRCV, `TCON_IP_v4`, an instance's `STATUS` | error | **a catalog of system instructions and types.** Today only timers and counters are known. Start from softplc's definitions and the TIA help |
| a duplicate `UId` in a LAD block | import error | SimaticML structure: unique UIds, wires to existing UIds |
| any unknown name, when the folder has no tag table | — | name checks are switched off without a tag table. Block and DB names don't need one; only bare tag names do |

## What else an agent needs

1. **Diagnostics for the files an edit breaks.** When Claude renames a UDT member or an FB parameter, the files that use it break. Today the server re-checks only the edited file, so Claude doesn't hear about the others. After a declaration changes, the server should re-check the files that reference it and publish their diagnostics too. Claude Code reports diagnostics across files.
2. **The LSP features Claude's tool asks for:**
   - `textDocument/references` (who uses this tag, member or block?);
   - `workspace/symbol` (where is `TcpFrame_Receiver`?);
   - call hierarchy (who calls this FB, what does it call?).

   The index in `navigate.py` already resolves names; references are its reverse.
3. **Installation:**
   - a marketplace entry in the repository, so `/plugin marketplace add` and `/plugin install scl-language-server` work;
   - a check that the server starts with the Python on the PATH (`python` exists on w1; on Windows it may be `py`).
4. **The rest of the loop, as one documented path (a skill):**

   | Step | Tool | Checks |
   |---|---|---|
   | after each edit | language server (automatic) | syntax, names, types, calls, LAD wiring |
   | before pushing | `python -m plcc verify <folder>` | the whole folder, cross-file |
   | behaviour | `python -m softplc test <folder> tests/*.txt` | the test scripts, in seconds |
   | the truth | TIA compile through the bridge (`plcc compile`, or the editor's Check) | what TIA accepts |
   | to the PLC | a person, after review | — |

   TIA has the last word. The offline checks only make its compile errors rarer.

## Proposed order

1. **Install path and dependent-file diagnostics.** Without these Claude never sees the findings, or sees only some.
2. **The 11 misses,** with the probe turned into a test that must catch all 35. The system-instruction catalog is the largest piece.
3. **References, workspace symbols, call hierarchy.**
4. **The verification skill** (the table above), written as a Claude Code skill in the plugin.
