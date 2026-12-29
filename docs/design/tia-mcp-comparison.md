# Target features, technical stack and plan, compared with TIA-MCP

Updated 2026-12-25. Ours is extension 0.17.0. **TIA-MCP (Benešl Automation) was not installed or run**:
what is said about it comes from the vendor's site and PDF guide (version 2.22.0; the site is at 2.28.1).

Contents: [1 Target](#1-target) · [2 Features, stack, priority, phase](#2-features-stack-priority-phase) ·
[3 Technical stack](#3-technical-stack-coverage) · [4 Phase plan](#4-phase-plan) ·
[5 Comparison by workflow](#5-comparison-by-engineering-workflow) · [6 Notes](#6-notes-on-particular-features) ·
[7 Open points](#7-open-points-and-sources)

## 1. Target

An engineering workbench where **the folder in git is the project**, TIA Portal is the tool that builds and
downloads it, and a person or an AI agent can take a machine from hardware configuration to commissioning
and diagnosis, testing against a physics simulator before any hardware exists.

- TIA-MCP puts an agent *into* TIA Portal; the TIA project stays the source.
- We put the source *outside* TIA. That is our difference and should stay.

## 2. Features, stack, priority, phase

Today: **Done** / **Part** / **None**. Priority: **P1** needed for the target, **P2** high value,
**P3** later. Phase: see section 4 (0 = exists).

| ID | Target feature | Technical stack | Today | Priority | Phase |
|---|---|---|---|---|---|
| F1 | Project and hardware described in the folder; build a TIA project from it | Openness, `tia-project.json` | Part: one PLC, modules, IP, settings | P1 | 0, 1 |
| F2 | All program objects as files, both directions (SCL, DB, UDT, tags, LAD, FBD) | Openness source, XML, SIMATIC SD documents | Part: SCL, STL, DB, UDT, tags | P1 | 1 |
| F3 | Offline checks while typing, navigation | `sclang` parser, LSP | Done for SCL; no completion, rename, references | P2 | 2 |
| F4 | Compare and sync: files, project, PLC | Openness compare, content compare | Done | - | 0 |
| F5 | Agent access with safety rules | MCP server over the Python package | None (only the LSP plugin) | P1 | 1 |
| F6 | Read any value on a real or simulated CPU, including optimised DBs | S7, web API, PLCSIM API, OPC UA | Part: S7 only | P1 | 2 |
| F7 | Diagnostics buffer, CPU state, messages | web API, PLCSIM API | Part: state for PLCSIM | P1 | 2 |
| F8 | "Why is this off": logic traced with live values | `sclang` + F6 | None | P2 | 2 |
| F9 | Values beside the code (online monitoring) | VS Code decorations + F6 | None | P2 | 2 |
| F10 | Watch tables, modify, force, trends, saved in the folder | web UI, S7 | Part: not stored as TIA watch tables; force = repeated write | P2 | 2 |
| F11 | Simulator drives PLCSIM in lockstep | PLCSIM Advanced API, plant interface | None | P1 | 3 |
| F12 | Test scenarios in the folder, run from VS Code and CI, PDF and Excel report | Python runner, report libraries | Part: interactive web test scripts | P1 | 3 |
| F13 | Plant models: conveyor, then contacts and robots, then 3D sensors | Pymunk (exists), MuJoCo, Isaac Sim | Part: separate Pymunk simulator | P2 | 3, 5 |
| F14 | I/O list from Excel; I/O test sheet and checklists | openpyxl, tag XML, web page | None | P2 | 4 |
| F15 | Find devices, assign IP and PROFINET name, flash LED | DCP over Npcap | Part: scan only | P2 | 4 |
| F16 | TIA Add-In: send selection to VS Code, sync while TIA has the project open | Add-In API (.NET) | None | P2 | 4 |
| F17 | Screen **viewer**: machine picture bound to tags | web UI, SVG, F6 | None (game pages only) | P2 | 5 |
| F18 | Screen **editor** for F17 | web UI, screens as JSON in the folder | None | P3 | 5 |
| F19 | Find device and terminal in the EPLAN PDF | PDF text index + F8 | None | P3 | 5 |
| F20 | Real-CPU actions: start/stop, download gating by role | web API, existing download | Part: PLCSIM only for start/stop | P3 | 4 |
| F21 | Documentation and handover (block docs, I/O, call tree) | from the folder | None | P3 | 5 |
| F22 | WinCC Unified, safety (F), drives, technology objects, several PLCs, several TIA versions | Openness | None | P3 | later |

## 3. Technical stack coverage

"Seen" says how a fact was established: **used** (our code runs it), **files** (API files installed on this
PC), **docs** (a public source, section 7), **vendor** (TIA-MCP's claim), **unchecked**.

| Stack | What it gives us | Have it | Limits and conditions | Seen |
|---|---|---|---|---|
| **TIA Openness** | project, hardware, blocks, tags, compile, download, upload, compare, scan | yes | one TIA version per process; project must not be open in the TIA window | used |
| **Block XML export/import** | any block, LAD/FBD included, as XML | CLI only | XML is poor to read and merge; protected blocks excluded | used (tags), unchecked for LAD |
| **SIMATIC SD documents** (`ExportAsDocuments`, `ImportFromDocuments`) | blocks and types as text documents; the best route to readable LAD in git | no | exists in the V21 API; which languages and how faithful: to be tried | files |
| **TIA Version Control Interface** (`Siemens.Engineering.VersionControl`) | TIA's own project-to-folder mapping with compare state | no | evaluate before building more of our own sync | files |
| **TIA Add-In API** | menu entries on project tree, devices and networks, libraries, version-control views; CAx and safety-compile workflows; message and progress boxes | no | runs inside TIA, so it works while the project is open; must be published and enabled by the user; per TIA version | files |
| **Classic S7 (snap7), PUT/GET** | I, Q, M, non-optimised DBs, read and write | yes | PUT/GET must be permitted; no optimised DBs; no TLS or S7CommPlus in python-snap7 | used, docs |
| **CPU web API** (JSON-RPC, `https://<ip>/api/jsonrpc`) | symbolic read/write/browse, optimised DBs | no | firmware V2.8 or newer; web server and a user with rights. CPU state read/change is reported from **V2.9**; our CPU is configured as **V2.8** | docs |
| **OPC UA server** of the CPU | symbolic read/write, subscriptions | no | server must be enabled; Siemens sells a runtime licence per CPU | docs |
| **PLCSIM Advanced API** 8.0 | read/write signals by name, single-step and time-synchronised modes, sync-point events, virtual time scale, power and memory reset, storage archive | list, start, stop only | simulation only; speed of single-step unknown | files |
| **DCP (Npcap)** | scan, set IP and name, flash LED | scan | needs the adapter on the machine network | used (scan) |
| **`sclang` parser and LSP** | offline checks, outline, go to definition | yes | SCL, DB, UDT only; TIA's compiler has the last word | used |
| **MCP** | agents call our functions | yes since 0.41.0: 10 tools (check, test, simulate, profile, read, compile), none that pushes or loads | needs write rules first | - |
| **Web UI** (webmon) | project viewer, editors, watch, trends, progress | yes | local use, no user accounts | used |
| **Simulator** (`conveyor-flow-simulator`) | 2D physics, 3D view, mock PLC, TCP/MQTT, its own MCP server | separate project | Pymunk, not MuJoCo; not connected to TIA projects | used (with AX) |
| **MuJoCo / Isaac Sim** | contacts and joints / rendering, cameras, robots | MuJoCo not installed; Isaac Sim 5.1 on disk, unused | Isaac is heavy to start and to script | - |
| **Excel, PDF** | I/O lists, reports, EPLAN text | no libraries installed | scanned (image) PDFs would need OCR | - |

## 4. Phase plan

Sizes are rough judgements (S, M, L), not estimates from a design. Each phase ends with something usable.

| Phase | Goal | Features | Size | Done when | Needed from you |
|---|---|---|---|---|---|
| **0** (exists) | folder as source for SCL; build, compare, download | F1, F4 | - | verified on a copy of MonitorDemo | commit it |
| **1** | the folder is complete and an agent can use it | F2, F5, rest of F1; trial of SD documents and the version-control interface | M | a LAD block survives folder -> new project -> folder unchanged; an agent can check, compare and pull, and cannot write without a confirm | a LAD sample project |
| **2** | see inside the CPU | F6, F7, F8, F9, F10, F3 extras | M | diagnostics buffer and an optimised DB read on PLCSIM; "why off" names the blocking condition on a sample | web server user; a sample machine |
| **3** | test without hardware | F11, F12, F13 (conveyor) | M-L | the same scenario gives the same result in ten runs; report produced | OK to load PLCSIM |
| **4** | commission | F14, F15, F16, F20 | M | I/O list in, tags made, I/O test sheet out; "send to VS Code" works in TIA | sample I/O list; real hardware if any |
| **5** | show and hand over | F17, F18, F19, F21, MuJoCo/Isaac | L | a machine screen bound to live tags from the folder | EPLAN PDF; which machine |
| later | breadth | F22 | L | | F-CPU, HMI, second TIA version |

Order inside phase 3 matters: first a two-day-sized trial that steps PLCSIM and Pymunk together. If single-step
is too slow or unstable, use the time-synchronised mode; if neither repeats, F11 changes.

## 5. Comparison by engineering workflow

**Yes** / **Part** / **No**. "Theirs" is the vendor's claim.

### 5.1 Set up the project and hardware

| Function | What it does | Why it is useful | Theirs | Ours |
|---|---|---|---|---|
| Open, create, archive, upgrade | manage TIA projects without the window | scripting and CI | Yes | Yes (CLI) |
| Import an existing project to files | hardware and sources into the folder | move an old project to git | Part (export) | Yes |
| Make a project from files | new TIA project from the folder | reproducible, reviewable | Part (from a specification) | Yes, one PLC |
| Add devices and modules | configure the rack | no clicking in the catalogue | Yes | Part: CLI and viewer |
| Set IP, names, CPU settings | parameters by script | consistent machines | Yes | Part: IP and named settings |
| Network topology, AML/EPLAN exchange | draw and exchange with electrical CAD | no double entry | Yes | No |

### 5.2 Write the program

| Function | What it does | Why it is useful | Theirs | Ours |
|---|---|---|---|---|
| Read and write SCL, DB, UDT | program as text | diff, review, AI editing | Yes | Yes |
| LAD/FBD generate and read | graphical logic | most plants and maintenance staff use it | Yes (F-LAD/FBD experimental) | Part: XML in the CLI, not in the folder |
| Tag tables and I/O names | symbolic addresses | readable code; conflicts cause faults | Yes | Yes, with name and address checks |
| Offline checking as you type | errors before TIA | seconds instead of a compile | Part (lint, review) | **Yes** |
| Compile with messages | TIA's verdict | the real check | Yes; rolls back a write that adds errors | Yes |
| Reusable blocks | shared library | less rewriting | Yes (Modbus blocks, libraries) | Part: a folder of SCL (TCP) |
| Code review and documentation | rules, comments, block help | quality and handover | Yes | No |

### 5.3 Manage versions and changes

| Function | What it does | Why it is useful | Theirs | Ours |
|---|---|---|---|---|
| Git on text | history and branches | team work | Part (export, commit, push) | **Yes**, files are primary |
| Three-way compare and conflicts | files against project | nothing overwritten silently | Not stated | **Yes** |
| Backup and restore | undo a write | safety net | Yes, per object, one call | Part: whole project, restored by hand |
| Plans and approval | see a multi-step change first | control over an agent | Yes | Part: confirmations in the UI |
| Write log, read-only lock | who changed what; block writes | audit | Yes | No |

### 5.4 Test before hardware

| Function | What it does | Why it is useful | Theirs | Ours |
|---|---|---|---|---|
| Drive the simulated CPU | set inputs, read outputs, step cycles | test without wiring | Yes | No (start/stop only) |
| Unit tests of blocks | inputs and expected outputs | catch regressions | Yes (PLCSIM; also an SCL interpreter) | No |
| Scenario tests | timed sequences | prove sequences and time limits | Yes (Excel sheets) | Part: web test scripts |
| Plant models | the machine reacts to outputs | test behaviour, not only logic | Part: simple (valve, motor, tank, conveyor) | Part: strong 2D conveyor physics, **not connected** |
| Virtual FAT report | PDF/Excel evidence | acceptance with the customer | Yes | No |

### 5.5 Go online

| Function | What it does | Why it is useful | Theirs | Ours |
|---|---|---|---|---|
| Scan and address devices | find, name, set IP | first step on a new machine | Yes (PNscope) | Part: scan |
| Download | load the CPU | | Yes, off until a person enables it | Yes, asks first |
| Upload | get a station from a CPU | recover a missing project | Yes | Yes |
| Compare with the CPU | what differs | know what really runs | Yes | Yes |
| Block online when versions differ | refuse to monitor the wrong program | avoids wrong conclusions | Not stated | **Yes** |
| Start, stop, restart | CPU mode | commissioning | Yes | Part: PLCSIM |

### 5.6 Commission

| Function | What it does | Why it is useful | Theirs | Ours |
|---|---|---|---|---|
| I/O list import | Excel/CSV to tags | the electrical list is the starting point | Yes (tags, not modules) | No |
| Point-by-point I/O test | show inputs, set outputs after confirm, record OK/NOK | finds wiring faults, leaves evidence | Yes | No (watch table by hand) |
| FAT/SAT and installation checklists | pre-filled sheets | handover | Yes; a person fills results | No |
| Channel settings report | flags configuration mistakes | before power-up | Yes (not a field-wiring check) | No |
| Watch, modify, trends | live values over time | tuning, fault finding | Yes | Yes |
| Drives and axes | commission motion | | Yes | No |

### 5.7 Operate and diagnose

| Function | What it does | Why it is useful | Theirs | Ours |
|---|---|---|---|---|
| Diagnostics buffer and alarms | what the CPU recorded | first look at a stop | Yes | No |
| "Why is the machine stopped" | trace logic to the blocking condition | maintenance without TIA skills | Yes (vendor example on PLCSIM) | No |
| Schematic lookup | device, terminal, page from EPLAN PDF | go straight to the part | Yes | No |
| Fault recorder | values before a trigger | intermittent faults | Yes | Part: trends while watching |
| HMI / SCADA | operator screens | running the machine | WinCC Unified tools; web SCADA is their separate product BAVIS | No |

### 5.8 Use an AI agent

| Function | What it does | Why it is useful | Theirs | Ours |
|---|---|---|---|---|
| MCP server | agent calls the tools | agent does the work, person approves | Yes (607 tools; another page says 433) | Yes: 10 tools; none pushes or loads (0.41.0) |
| In-TIA menu | hand the selected object to the AI | no retyping names | Yes (Add-In) | No |
| Masking names and IPs | hide them from the model | customer confidentiality | Yes | No |
| Local models | no cloud | data stays in the plant | Yes | - (any MCP client) |

### 5.9 Not covered by us at all

Safety (F-program review, signatures, validation), WinCC screens, migration from other vendors, texts and
translation, Multiuser, software units beyond the CLI, user management and protection, drives, technology
objects. TIA-MCP claims all of these.

**Their strengths:** safety rules for an agent, breadth, diagnosis, testing with reports, one installer.
**Ours:** folder as source, offline checking, visible three-way compare and version gate, own code, no
data sent to a vendor, a much stronger physics simulator to connect.

### The side bar compared (0.40.0)

From the vendors' screenshots and descriptions; none of their products was tried.

| Product | How its screen is ordered | What we took |
|---|---|---|
| TIA MCP | a control centre: connection, write permission, plans waiting for approval | the state of each stage is on its header |
| T-IA Connect | workplans whose phases are implemented, verified or blocked | verification as steps with a visible result |
| AnyAutomation Studio | project tree beside editor and test bench; tests before Git | the project first, checks and tests before TIA |
| TIA Portal | project tree, online actions on the PLC | one node per PLC, its actions on a right-click |

Ours was ordered by technology (Folder, softplc, TIA Project, Online, Monitor, Bridge, Library). It now follows the
work: **Project, Verify with PLC Proof, TIA Portal, PLC, Monitor**. A result is marked old once a source changes.

## 6. Notes on particular features

**Add-In and "Copilot inside TIA".** Theirs is a right-click menu that hands the selection to their web
copilot or to Claude; the site and guide show no copilot panel inside TIA and no screen automation. The
Add-In API gives the same Openness-style objects with the user's selection, plus running while TIA has the
project open. That last point is what we want it for (F16). Whether an add-in may import and compile as
freely as an external program is to be tried.

**S7, web API, OPC UA.** Use one "PLC connection" interface with three back ends and pick per CPU: web API
first for a real S7-1500 (symbolic, no PUT/GET), PLCSIM API for simulation, S7 as fallback. OPC UA only when
a customer already runs it, because of the licence.

**Diagnosis (F8).** For an output: find every write in the parsed SCL, evaluate each condition with live
values, follow the false ones. SCL first; LAD needs F2. Their EPLAN step is a lookup in a text PDF, which we
can add once a sample exists.

**SCADA viewer and editor (F17, F18).** Build the viewer first (SVG picture, items bound to tags, screens as
JSON in the folder); it also shows the simulator's state. The editor follows. Alarms, users, history and
recipes make a SCADA product and are not planned.

**Virtual FAT and simulator (F11-F13).** A plant interface `set actuators -> step(dt) -> read sensors` with
Pymunk first. PLCSIM's signals are written directly, so the PLC program needs no test code. MuJoCo for
contacts and grippers, Isaac Sim only where rendering or robot fidelity matters.

**Agent safety (F5).** Copy their rules: read-only by default; preview then confirm; snapshot before a write;
undo a write that adds compile errors; log every write; download and real-CPU writes only by a person.

**Hardware commissioning (F14, F15).** Their reports are, by their own note, not yet tried on real equipment.
Start small: I/O list in, live test page, person marks the result, Excel out.

## 7. Open points and sources

**Questions that change the plan**
1. Is there a real PLC, and its firmware? (V2.9 or newer opens CPU mode over the web API.)
2. Which machine first: the conveyor line or a robot cell?
3. A sample EPLAN PDF, I/O list and LAD project?
4. Any F-CPU, HMI panel or second TIA version?

**Not verified:** all TIA-MCP behaviour; SD document and LAD round trips; Add-In write rights; PLCSIM
stepping speed; web API method names beyond read/write/browse; OPC UA licensing for simulation.

**Sources**
- TIA-MCP: <https://benesl-automation.cz/en/tia-mcp/> and its tools, diagnostics, installation, news and
  data pages; PLCSIM testing, PNscope and BAVIS pages on the same site; PDF guide 2.22.0.
- Web API: <https://cache.industry.siemens.com/dl/files/246/109977246/att_1307003/v2/s71500_webserver_function_manual_en-US_en-US.pdf>,
  <https://docs.tia.siemens.cloud/r/en-us/v20/configuring-automation-systems/configuring-the-web-server-s7-300-s7-400-s7-1500/information-about-the-web-server-s7-300-s7-400-s7-1500>
  (found by search; the manual itself was not read)
- OPC UA licence: <https://mall.industry.siemens.com/mall/en/us/Catalog/Product/6ES7823-0BA00-1BA0> (search result)
- PUT/GET: <https://python-snap7.readthedocs.io/en/latest/plc-support.html>
- PLCSIM: `SimulationRuntimeApi.h` of API 8.0 on this PC; Siemens co-simulation slides
  <https://assets.new.siemens.com/siemens/assets/api/uuid:3d8be3e0-00bf-49dc-b2c9-ed3c53f993ae/plcsimadvanced.pdf> (search result)
- Add-In, SD documents, version control: `PublicAPI/V21/net48/*.xml` on this PC
