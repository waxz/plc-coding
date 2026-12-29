# A runtime on w1 before the push to TIA: OpenPLC or awlsim?

Date: 2026-12-28. Question: can OpenPLC or awlsim serve as the **editor** and as a **runtime on w1** (Linux), so a change is run and tested before it is pushed to the TIA project?

## Answer in short

| | As the editor | As a runtime on w1 |
|---|---|---|
| **awlsim** | **No** | **No**: it runs STL and FBD for S7-300/400 only. It has no SCL and no LAD, and it does not model S7-1500 optimized blocks |
| **OpenPLC v4** | **No**: it would be a second source of truth beside the folder | **Possible, through a translator** that we would write (SCL → IEC ST, SimaticML LAD → OpenPLC). A run there says nothing certain about the Siemens program |
| **Our own SCL runner** (sclang, alternative) | the editor stays VS Code | **Proposed for a proof of concept**: it runs the folder's SCL and LAD as written, and serves tags over OPC UA as PLCSIM does |

**PLCSIM Advanced stays the gate before a real PLC in every case.** A run on w1 is only a faster first loop.

## What the two products are (from their pages, 2026-12-28)

**OpenPLC (Autonomy Logic)**
- **v3 is discontinued**, and the v3 repository was archived on 2026-04-04.
- **Editor v4.3.2:** an Electron desktop app.
  - Languages: LD, FBD, ST and IL. SFC is not listed.
  - Compiler: STruC++.
  - Project format: not documented; projects go to the runtime as `program.zip`.
  - No command-line build is described.
- **Runtime v4:** headless, on Linux natively or in Docker (amd64, arm64, armv7).
  - Programs are uploaded over a REST API with JWT: `/api/upload-file`, `/api/start-plc`, `/api/stop-plc`, plus a debug WebSocket.
  - Plugins serve Modbus TCP, OPC UA and S7comm.
- **Licence:** GPL-3.0, or a commercial licence for the runtime.
- **Siemens SCL:** not mentioned anywhere.

**awlsim (Michael Büsch)**
- **Languages:** AWL/STL and FUP/FBD. Its page says: "There is no LAD/KOP editor and compiler … There is no ST/SCL editor and compiler."
- **CPUs:** S7-300 and S7-400 (accumulator models). S7-1200 and S7-1500 are not mentioned.
- **Release:** 0.78.1. The site was updated 2026-12-26.
- **Tools:** headless use through `awlsim-cli` and `awlsim-server`; projects are `.awlpro` files.
- **Licence:** GPL-2.0 or later.
- **TIA Portal import:** not mentioned.

## Why not as the editor

The agreed design is that **the VS Code folder, under git, is the source** (`docs/design/project-as-code.md`). That folder holds Siemens SCL, SimaticML LAD, tag tables and hardware JSON.

OpenPLC's editor keeps its own project, in IEC languages. Using it would mean:
- either keeping two sources in step by hand;
- or converting both ways, Siemens to IEC and back. The way back (IEC → Siemens) loses Siemens features and cannot be checked by anything but TIA.

Our extension already has what the editor role needs: the language server, the ladder view (step 2), and pull and push with conflict checks.

## OpenPLC as the runtime: what a translator must cover

The test blocks in `examples/bridge-test` (now [`examples/motor`](https://github.com/waxz/plc-coding/blob/main/examples/motor/README.md)) are small, but they already use Siemens forms:

| Siemens | IEC / OpenPLC | Work |
|---|---|---|
| `#local`, `"DB".member` | plain names; global DBs become global `VAR` structs | small, from sclang's parse |
| Instance DB (`"Motor_DB"(...)`) | an FB instance declared globally | small |
| OB `"Cycle"` | a `PROGRAM` and a cyclic `TASK` | small |
| `MIN(IN1 := a, IN2 := b)` | `MIN(a, b)` | small, per instruction |
| `REGION`, `{ S7_Optimized_Access }`, `VERSION`, `TITLE` | dropped | small |
| LAD in SimaticML | OpenPLC's LD format (not documented) | **medium to large** |
| Siemens instructions: `T_CONV`, `MOVE_BLK`, `PEEK`, `RD_SYS_T`, GET/PUT, TCON… | missing, or different | **large, and never complete** |
| Siemens semantics: overflow, time types, retain, start-up OBs, optimized access | close but not the same | can't be removed |
| Tag addresses (`%I`, `%Q`, `%M`) and HMI names | located variables; the S7comm plugin's mapping is not documented | medium |

**Where it leaves us:**
- Once translated, the runtime runs in Docker on w1.
- Our test scripts (`set` / `expect` / `wait`) could reach it over OPC UA. But the symbol names would be the translator's, not TIA's.
- Two translators (SCL and LAD), a GPL runtime, and a result that is only a hint about the Siemens program.

## The alternative: run the folder's SCL in sclang

sclang already parses SCL and LAD and checks their types (`sclang/parser.py`, `semantics.py`, `ladder.py`). It already knows the Siemens forms: `#` locals, DBs, instances, `REGION`, LAD networks. An interpreter on top would add:

1. **A cycle:** OB1-like blocks run in order; FBs keep their instance data; DBs are global; timers come from a simulated clock.
2. **Tags over OPC UA:** names in the PLCSIM style (`"Cmd".start`), served with asyncua, which is already a dependency. Then `bridge-test/motor_test.txt` and the web monitor run **unchanged** against w1, PLCSIM or a real PLC.
3. **Clear refusals:** a Siemens instruction that is not modelled stops the run and names the instruction. Nothing is guessed.

**What we gain:**
- No translation step.
- The names stay the same.
- It runs in CI with no licence and no Windows.
- It's fast enough for unit tests of single FBs.

**What it costs:**
- We write and maintain the interpreter.
- It covers a subset of SCL and LAD. The subset can be measured on real projects.
- It is still not evidence about the Siemens program.

## Proposal: a proof of concept before any decision

Following the research workflow (audit, survey, plan, proof of concept), run the same test both ways on `examples/bridge-test` (FB Motor, FC Lamp, OB Cycle, three DBs, `motor_test.txt`, 13 checks):

| | A: OpenPLC runtime v4 in Docker | B: sclang runner |
|---|---|---|
| Build | translate SCL → ST by hand-written rules; upload through the REST API | interpret the folder as it is |
| Test | `motor_test.txt` over OPC UA (symbols mapped) | `motor_test.txt` over OPC UA (same symbols as PLCSIM) |
| Measure | time per run, lines of translator, differences from PLCSIM | time per run, lines of interpreter, differences from PLCSIM |
| Effort | 1–2 days | 1–2 days |

**Decide on:**
- 13/13 checks pass on both, with the same results as PLCSIM;
- the effort to cover the next real block;
- what each one refuses.

**My expectation (not yet measured):** B wins for our layout, because it keeps one set of names and needs no translation. A becomes worth it only if we want IEC portability for its own sake.

## Result of proof of concept B (2026-12-28)

Built as `softplc` (`softplc/README.md`). LAD is translated to SCL (`sclang/lad2scl.py`), so one interpreter runs both. plcforge was checked for that step and not used: it reads only PLCopen XML, not SimaticML, and its licence is PolyForm Noncommercial.

| Check | Result |
|---|---|
| `motor_test.txt` (13 checks), simulated time | **13/13**, 1.5 s simulated in 9 ms |
| the same over OPC UA, real time, the bridge's own test runner and OPC UA client | **13/13**, 1.7 s |
| the folder pulled from `BridgeTest1511v26` (TIA's own exports, OB numbers) | **13/13**; OB1 `Main` runs before OB123 `Cycle` |
| PLCSIM, earlier the same day | 13/13 |
| size | about 1,850 lines (runner, LAD → SCL, instructions) and 16 tests |

Proof of concept A (OpenPLC) was not run. B already keeps one set of names and needs no translator outside our own parse.

## Sources
- OpenPLC product page: https://autonomylogic.com/products/openplc
- OpenPLC docs: https://edge.autonomylogic.com/docs/openplc-editor/overview
- OpenPLC editor: https://github.com/Autonomy-Logic/openplc-editor
- OpenPLC runtime: https://github.com/Autonomy-Logic/openplc-runtime
- OpenPLC v3 (archived): https://github.com/thiagoralves/OpenPLC_v3
- awlsim: https://github.com/mbuesch/awlsim and https://bues.ch/a/awlsim
- Earlier survey (MatIEC, Beremiz, RuSTy): `docs/reports/software_stack.md`
