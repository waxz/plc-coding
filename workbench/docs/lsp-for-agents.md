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
| Plugin `scl-language-server` | **installable since step 1:** `plugins/scl-language-server` with its own copy of `sclang`, marketplace at the repository root (`/plugin install scl-language-server@plc-coding`). Before that it loaded only with `--plugin-dir`, so Claude got no SCL diagnostics |
| Diagnostics (push) | the edited file, **and since step 1 the files that use what it declares** (when it's opened, and when its interface changes); fixed files are cleared |
| Definition, hover, document symbols | yes |
| References, workspace symbols, call hierarchy | **yes since step 3:** references follow a name to its declaration, across SCL and LAD XML (an output of an SCL FB is found in TIA's LAD export that reads it); locals stay in their block; call hierarchy through instances and instance DBs. 11 ms to 70 ms on 24 files |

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

## Step 2 done (2026-12-28): 35 of 35 as expected

**Two of the "misses" above were wrong.** TIA's measured rules (`tia_rules.json` lists what TIA refuses) **accept**:
- Real assigned to an integer (the IEC check is off): now a **warning**, "the fraction is lost; write ROUND, TRUNC or REAL_TO_…";
- `IF #bool = 1`: 0 and 1 are Bool values to TIA, so no finding is right.

The others now give the severity TIA-like checking should give (`test_agent_probe`, every case and its expected severity):

| Mistake | Now |
|---|---|
| `#a = 1;` | error: "= compares: write := to assign" (the parser records it instead of skipping the statement) |
| unknown conversion (`UDINT_TO_REALX`) | error: "REALX is not a data type (did you mean Real?)" |
| unknown function otherwise | warning: "not a block of the project nor an instruction this checker knows". A warning, because TIA has more instructions than the catalog |
| `TON(...)`, `PUT(...)` and other function blocks without an instance | error, with the declaration to write |
| an FB called by its name | error: "call it through an instance" |
| a call of a block that doesn't exist, in a folder with a tag table | error (was a warning) |
| a string literal longer than `String[n]` | warning |
| TCON, TDISCON, TSEND, TRCV, TSEND_C, TRCV_C | parameters and outputs known: a wrong parameter or member is an error. TCON, TSEND, TRCV and TDISCON were confirmed by the TIA V21 compile of `library/tcpframe` |
| `TCON_IP_v4`, `IP_V4` | members known (confirmed by the same compile) |
| Serialize, Deserialize | parameter names checked, all three required |
| LAD: a UId used twice; a wire to a UId no part has | error |
| unknown block or DB in a folder without a tag table (a library) | warning: "not a block of this folder" (only when other files are known: a lone file stays quiet) |

The real sources (library, demo, TIA's own `Lamp.xml` and `Main.xml`) give no errors. All 299 tests pass. Plugin 0.4.0.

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

1. **Install path and dependent-file diagnostics.** Without these Claude never sees the findings, or sees only some. **Done 2026-12-28** (`test_lsp_dependents`, `test_plugin_copy`).
2. **The 11 misses,** with the probe turned into a test that must catch all 35. The system-instruction catalog is the largest piece. **Done 2026-12-28:** 9 real misses fixed, 2 turned out to be accepted by TIA.
3. **References, workspace symbols, call hierarchy.** **Done 2026-12-28** (`sclang/references.py`, `test_lsp_navigation`).
4. **The verification skill** (the table above), written as a Claude Code skill in the plugin. **Done 2026-12-28:** `plugins/scl-language-server/skills/tia-change-check` (SKILL.md, reference.md of findings and fixes, scripts/check.py for the whole folder); plugin 0.6.0.

## Reuse or build: can another library serve as the language server? (2026-12-28)

Candidates read on 2026-12-28. s7-lsp's source was also read: cloned and inspected, **not run**. Running it was not permitted in this session.

| Project | Stack, licence | Siemens SCL | Reads TIA exports (LAD/FBD XML, tag tables) | Project on disk | Type rules | LSP features | Fit |
|---|---|---|---|---|---|---|---|
| **sclang** (ours) | Python, standard library only | yes: `#`, `"DB".x`, REGION, DBs, UDTs, attributes | **yes**: LAD/FBD SimaticML, tag tables, addresses | **yes**: whole folder from disk | **measured on TIA V21** (576 conversion cells) | diagnostics, definition, hover, symbols | the base |
| **s7-lsp** (Czarnak) | Python, pygls + lark, MIT; alpha, 97 commits, last commit 2026-12-26 | broad grammar (517 lines): REGION, `#`, quoted names, DATA_BLOCK, typed literals, attributes, absolute addresses, AT, REF_TO; STL deferred | no | **no: open documents only** | implicit conversions as *warnings* (TIA: errors); knows system type names (TCON_IP_v4 and others) | diagnostics (push and pull), definition, hover, **references, workspace symbols, completion** | parts worth borrowing (MIT) |
| **truST** | Rust, MIT/Apache-2.0 | partial "siemens" profile: `#` locals, formatting. Implicit-conversion warning **disabled** in that profile | no ("not full TIA project parity"; export *to* TIA only) | yes (its own project file) | IEC, not measured against TIA | very full: references, rename, call hierarchy, semantic tokens, formatting… | strong for IEC ST, weak exactly where TIA differs; not tested (an earlier run of its binary was not permitted) |
| rust-plc | Rust; licence not stated | `.scl` mapped, no Siemens syntax described | no | not described | not described | 16 features | unclear licence; no |
| st-lsp | TypeScript; licence not stated | TwinCAT only | no | with a TwinCAT project | — | completion, hover, definition, symbols | no |
| tree-sitter-iec61131-3-st | grammar (Python/Rust/Node/Go bindings) | IEC base; Siemens "as separate dialect grammars", none published | — | — | none: a parser | none | possible later as an error-tolerant parser, with our own Siemens grammar |
| pygls 2.x | Python LSP framework (with lsprotocol) | — | — | — | — | the protocol: every request and notification | optional: our protocol part is 234 lines |

**Measured earlier** (`docs/scl-tooling.md`, 2026-12-24, s7-lsp commit 433c466): s7-lsp stopped at a syntax error in **35 of 54** real files. It has had newer commits since.

**What decides it.** Claude edits one file at a time, so the server must know the project from disk: the UDTs, FB interfaces, DBs and tag tables in other files. It must also judge like TIA does. sclang is the only candidate that:
- reads TIA's own exports (LAD/FBD and tag tables);
- indexes the folder on disk;
- uses conversion rules measured against TIA.

The others are ahead on LSP features (references, workspace symbols, completion, rename) and on grammar coverage. Those features are the easier part, and they're what the missing list above asks for.

**Recommendation (our view):**
1. **Keep sclang as the engine and the server.** It stays standard-library only, so it runs with `python -I` on the TIA PC and in the editor without installing anything.
2. **Borrow from s7-lsp (MIT, with attribution) where it's ahead:**
   - its references and workspace-symbol logic, as a model for ours;
   - its grammar, as a checklist of constructs our forgiving parser still skips;
   - its list of system data types, as a start for the system-instruction catalog. The members and parameters still have to come from TIA.
3. **pygls: not now.** The three requests to add (references, workspace symbols, call hierarchy) are small in our existing protocol code. Revisit pygls only for incremental sync or semantic tokens.
4. **truST: worth one measured test** (the 35-mistake probe on its Siemens profile) once running it is allowed. With implicit-conversion warnings off in that profile, it can't replace the TIA-measured type rules.

**To measure rather than read:** run s7-lsp and truST on `python/agent_probe.py`'s mistakes in a sandbox (an isolated venv, or a container) and compare the counts with sclang's 24 of 35. That needs permission to install and run their code.

Sources:
- s7-lsp: https://github.com/Czarnak/s7-lsp
- truST: https://johannespettersson80.github.io/trust-platform/migrate/siemens/ and https://johannespettersson80.github.io/trust-platform/reference/specifications/14-lsp/
- rust-plc: https://bartei.github.io/rust-plc/getting-started/vscode-setup.html
- st-lsp: https://pirminbleiker.github.io/st-lsp/installation.html
- tree-sitter-iec61131-3-st: https://heytalepazguato.github.io/tree-sitter-iec61131-3-st/
- pygls: https://pygls.readthedocs.io/en/latest/pygls/howto/migrate-to-v2.html
