# An offline checker and language server for PLC code (SCL, LAD, FBD): survey and design

Status: survey and design, 2026-12-27. Lines marked **(our view)** are our judgement, not documented facts.

> **Update (2026-12-27): build on `tia-dev`'s `sclang`.** [waxz/tia-dev](https://github.com/waxz/tia-dev) already has an offline SCL checker and stdio language server (`python/sclang`, about 2,000 lines of Python using only the standard library), with a Claude Code plugin. Its type rules come from TIA V21 itself: every pair of 25 types was compiled, and the results match the 576 cells of the TIA help tables. It reads `.scl`, `.udt` and `.db` sources and the XML of tag tables, and it checks name clashes and overlapping addresses across files.
>
> We seeded 30 single faults into a small project.
> - **It caught 22**, with no false errors on the clean copy.
> - **Missed:** a missing `;` before `END_FOR`, a DInt tag at a word address, the invalid bit `%M0.8`, and absolute access to an optimized DB, plus three checks no compiler makes (two writes to one output, writing an input tag, `PT := 5`).
> - **Not covered:** LAD and FBD, and blocks compiled with TIA's IEC check on.
>
> The design below therefore becomes a plan for extending `sclang`: IEC core, adapters, LAD/FBD, and the measured comparison. Its sections on truST and s7-lsp still serve as references.

## Goal

The AI drafts and the human programmer authors. Before anything goes into TIA Portal or CODESYS, our own offline tool checks:
- syntax errors in SCL/ST;
- definition conflicts: duplicate names, overlapping addresses, a tag type that does not fit its address;
- type and interface errors, the kind the vendor compiler would report;
- ladder and FBD rules, such as an output written in two places.

The same checks run as a **language server**, so Claude sees the diagnostics after each edit, and as a **command-line tool** for CI.

The checker never replaces the vendor compile. TIA Portal (through Openness) stays the final gate. We measure how often our checker agrees with it.

## 1. How Claude uses a language server

- Claude Code connects to language servers through **plugins**. A plugin's `.lsp.json` names the server command and the file extensions it handles:
  ```json
  { "plc": { "command": "plc-lsp", "args": ["--stdio"],
             "extensionToLanguage": { ".scl": "scl", ".st": "st", ".udt": "scl", ".db": "scl" } } }
  ```
- After Claude edits a matching file, it receives the server's diagnostics, and it gets a read-only `LSP` tool for definitions and references.
- Limits:
  - Only one server handles each extension.
  - Logs go to stderr; stdout carries protocol messages only.
  - Plugin language servers do not run in cloud sessions.
- A plugin can also ship command-line tools in `bin/`. That is the place for a batch `plc-check` that Claude or CI can run on a whole project.
- One open-source project already ships a Claude Code plugin for its ST language server (truST, `trust-claude-plugins`).

## 2. What exists already

| Project | Licence | State | What it gives us |
|---|---|---|---|
| **truST** (johannesPettersson80/trust-platform) | Apache-2.0 | Very active; v0.49.0, 24 Dec 2026; Rust | Full ST language server: diagnostics, completion, navigation, rename and formatting. Built on rowan (lossless syntax trees), salsa (incremental) and tower-lsp. **Vendor profiles**, including `siemens`: `#` locals, Siemens formatting and warning defaults. A ladder spec with required diagnostics, PLCopen XML import and export, and SCL export for TIA. A Claude Code plugin exists |
| RuSTy (PLC-lang/rusty) | LGPL-3.0 | v1.0.9, Nov 2026 | Compiler-grade ST front end (LLVM). Strong type checking, but no Siemens dialect |
| MatIEC (beremiz/matiec) | GPL-3.0 | Active | IEC to C compiler; useful as a second opinion on standard ST |
| blark | GPL-2.0 | 2025 | Python (Lark) parser for TwinCAT ST |
| tree-sitter grammars for ST | MIT | Small, partly unmaintained | Highlighting and quick parsing |
| vscode-st (Serhioromano) | MIT | Active | Highlighting and snippets only |
| PLCopen XML (IEC 61131-10:2019) | Standard, with an XSD | The 2019 version is not compatible with TC6 v2.01 | The **neutral exchange format** for LD, FBD, SFC, ST and IL. Rust crate `plcopen` (MIT) parses TC6 v2.01 |

truST's documented limits for Siemens:
- It "is language/tooling compatibility, not full TIA project parity".
- Siemens project metadata and hardware configuration are out of scope.
- Siemens attributes are kept but not interpreted.
- Its `trust-tia` crate previews a migration **into** TIA. It does not read TIA exports.

So nothing open covers **TIA tag tables, addresses, UDT and DB layouts, or LAD/FBD from SimaticML**. That is the gap our adapter fills.

## 3. Design: an IEC core with vendor adapters

```
 vendor files ──► Adapter.import ──► Core model (IEC 61131-3 Ed.3) ──► Checks ──► Diagnostics
 (TIA export,      dialect profile      types · POUs · variables          │          │
  CODESYS PLCopen) library stubs        tags + addresses · networks       │    LSP · CLI (JSON) · CI
                   address model        instances · tasks                 │
                                                                          └─► Adapter.export (optional)
 Ground truth: vendor compile (TIA via Openness) ──► compare with our diagnostics (agreement rate)
```

### 3.1 Core model (vendor-neutral)
- **Types:**
  - elementary types, with sizes;
  - STRUCT, ARRAY, enumerations, subranges;
  - user types (UDTs), with a computed memory layout per vendor rule.
- **POUs:** FUNCTION, FUNCTION_BLOCK and PROGRAM, with interface sections: INPUT, OUTPUT, IN_OUT, STATIC, TEMP and CONSTANT.
- **Global data:** global variable lists or DBs, each with an access mode (symbolic only, or absolute).
- **Tags:** name, type, **address**, comment and source location. An address is normalized to an area (I, Q, M, DB n), a byte offset, a bit and a size.
- **Bodies:**
  - ST as a syntax tree;
  - LD and FBD as a **network graph** of contacts, coils, boxes, wires and variable accesses. This follows the IEC 61131-10 model, so PLCopen XML maps onto it directly.
- **Instances:** which FB instance lives in which DB or variable, and who calls it.

### 3.2 Checks, with stable codes

| Group | Examples |
|---|---|
| Syntax | Parse errors with recovery, unbalanced `REGION`/`END_REGION`, a missing `;` |
| Names | Undeclared, duplicate in one scope, duplicate across tag tables, shadowing a global, unused |
| Types | Assignment mismatch, implicit conversion (vendor rules), wrong FB or FC parameter name or type, a missing required IN_OUT, writing an INPUT |
| **Addresses** | Two tags overlapping (for Siemens, `%MW10` = bytes 10–11 overlaps `%MD8` = bytes 8–11 and `%M11.3`). A type that does not fit its address (an INT at `%M0.0`). An address outside the configured I/O. Absolute access into an optimized DB |
| Definitions | A UDT changed while a DB still uses the old layout, an instance DB that does not match its FB interface, a constant redefined |
| LD and FBD | A coil without a rung condition, **the same bit set by two coils** (double coil), an unconnected required pin, a box pin of the wrong type, a jump to a missing label |
| Safety guard | Any F-block (fail-safe) or safety program: report it as **out of scope, human only**. Never offer an edit |

### 3.3 The adapter interface (one per vendor)

| Part | What it supplies |
|---|---|
| `import` | Vendor files → core model, keeping file and line (or XML element) for every item |
| Dialect profile | Keywords, literals, quoting (`"Global"` and `#local` for Siemens), attributes and pragmas, the implicit-conversion table |
| Library stubs | Signatures of system instructions and FBs (TON, CTU, MOVE, SCALE_X and others), and the vendor's timer and counter types |
| Address model | Siemens `%I0.0`/`%MW10`/`DB5.DBX2.1` (big-endian bytes); CODESYS `%IX0.0`/`%MW5` (word-indexed); sizes and alignment |
| Layout rules | How a STRUCT or UDT is laid out in a non-optimized DB, used for absolute-address checks |
| `export` (later) | Back to the vendor import format, for files the programmer then imports themselves |
| `ground_truth` | How to get the vendor's compile result for the same input, to measure our agreement |

## 4. The first adapter: Siemens TIA Portal

All inputs come from an **export the programmer runs**: through Openness, an Add-In, or the TIA menu "Generate source". Our tool only reads files and never connects to a PLC.

| TIA item | Export format | Core mapping |
|---|---|---|
| SCL blocks (FB, FC, OB) | External source `.scl`, or SimaticML XML (structured-text tokens) | POU plus ST syntax tree |
| Global and instance DBs | `.db` source or SimaticML | Global data, access mode and start values |
| PLC data types (UDT) | `.udt` source or SimaticML | User types and layout |
| **PLC tag tables and user constants** | Tag-table XML (name, data type, logical address, comment) | Tags with addresses, constants |
| LAD and FBD blocks | SimaticML XML: networks with parts, wires and accesses | Network graph |
| Hardware I/O ranges (later) | Device configuration export | Valid address ranges |

**(our view)**
- **Start with SCL plus tag tables plus UDTs.** These are text or simple XML, they cover most definition conflicts, and the address-overlap check is simple and exact.
- **LAD and FBD come second.** The SimaticML structure has to be confirmed against real exports from V19, V20 and V21, because the Openness API changed in V21.
- **Measure, don't claim.** Build a corpus of SCL blocks with known faults, compile each one with TIA (through Openness, on the Windows host), and report how often our diagnostics agree. This uses the same precision and recall method as our market survey.

## 5. Build or reuse

| Option | For | Against |
|---|---|---|
| **A. Build on truST** (recommended, to be confirmed by test) | Apache-2.0. The language server, parser, type checker, Siemens `#` syntax, ladder spec and Claude plugin already exist. Incremental and fast | A large Rust code base, still pre-1.0. Its SCL coverage needs testing. Tags, addresses and SimaticML are still missing |
| B. Own Python tool (Lark or tree-sitter, plus pygls) | Quick to prototype; the TIA XML import and address checks are easy in Python | We would rewrite a type checker and language server that already exist |
| C. Mix | Python for the **TIA importer and address/tag checks** (vendor files → PLCopen XML or truST project, plus its own diagnostics); truST for ST/SCL syntax, types and the language server | Two tools, kept consistent through one diagnostic format |

**(our view)** Start with **C**: it gets results fastest and does not lock us in. If the truST test goes well, move the address and tag checks into a truST-side adapter later and offer them upstream.

## 6. Plan

1. **Test truST (1–2 days).** Run its language server on a set of real-world SCL blocks: Siemens syntax, `#` locals, quoted globals, `REGION`, TON, system instructions, and seeded faults. Record what parses and what is caught.
2. **TIA importer and address checks (1 week).** Read tag tables, UDTs, DBs and `.scl` sources, then report duplicates, overlapping addresses, type and address mismatches, and absolute access into optimized DBs. The output is one JSON diagnostic format, with stable codes.
3. **Language server and Claude plugin (1 week).** Add `.lsp.json` for `.scl`/`.udt`/`.db`, plus `bin/plc-check` for whole projects and CI.
4. **LAD and FBD from SimaticML (2 weeks).** Build the network graph; check double coils, unconnected pins and pin types; render a read-only text view so Claude can read a ladder network. Ladder is never written as text for import.
5. **Ground truth (ongoing).** Measure agreement with the TIA compile on the fault corpus, and publish the numbers.
6. **Second adapter: CODESYS.** It uses PLCopen XML natively, which tests whether the core really is vendor-neutral.

## Open questions
- How much of real project SCL truST parses: Siemens instructions, `AT` overlays, `VARIANT`, `DB_ANY`, `REF_TO`.
- What the exact SimaticML schema is for LAD and FBD in V20 and V21, needing real exports from the Windows host.
- Whether our diagnostics should use TIA's own message wording (familiar to programmers) or neutral codes (vendor-independent). We suggest both: a neutral code plus the vendor's wording where it is known.

## Sources
- Claude Code code-intelligence plugins: https://code.claude.com/docs/en/plugins/code-intelligence
- LSP servers in plugins (`.lsp.json`): https://code.claude.com/docs/en/plugins/components.md
- truST: https://github.com/johannesPettersson80/trust-platform; Siemens profile: https://johannespettersson80.github.io/trust-platform/migrate/siemens/; LSP spec: https://johannespettersson80.github.io/trust-platform/reference/specifications/14-lsp/; ladder spec: https://johannespettersson80.github.io/trust-platform/reference/specifications/15-ladder-diagram/; config: https://johannespettersson80.github.io/trust-platform/reference/config/trust-lsp-toml/
- RuSTy: https://github.com/PLC-lang/rusty
- blark: https://github.com/klauer/blark
- tree-sitter ST grammar: https://github.com/tmatijevich/tree-sitter-structured-text
- vscode-st: https://github.com/Serhioromano/vscode-st
- PLCopen XML / IEC 61131-10: https://www.plcopen.org/sites/default/files/downloads/plcopen_xml_exchange.pdf and https://webstore.iec.ch/en/publication/33034
- Rust `plcopen` crate: https://docs.rs/crate/plcopen/0.3.1
- awesome-structured-text list: https://github.com/myutzy/awesome-structured-text
