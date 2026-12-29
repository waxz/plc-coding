# plc-coding: system design

Status: 2026-12-29. What has been run, and on what, is listed under [Status](#status); every TIA capability, with how far it was tested, in [tia-coverage.md](tia-coverage.md).

## Purpose

plc-coding lets a programmer, with an AI assistant, work on a PLC project from any machine:
1. **pull** the project's hardware and software into files;
2. **verify** them offline;
3. **push** the changes back into the vendor's engineering tool;
4. **compile** there, and read the messages.

It is generic. Each vendor is an **adapter**. Siemens TIA Portal is the first, with `tia.exe` (tia-cli) as its backend on the Windows PC.

**Rule zero:** a human programmer authors every change; the AI drafts and checks.

**Changing a PLC:**
- **PLCSIM Advanced** simulators may be downloaded to and written by the tools, through the bridge. They are where changes are tested.
- **A real PLC** is changed only after **a person confirms at the TIA PC's screen**, by typing the PLC's address, for every download and for writes. A confirmation cannot be given over the bridge.

## Scope

**plc-coding is for programming the software and verifying it.** People configure and commission the hardware in TIA Portal.

| Task | Who, and with what |
|---|---|
| Blocks, data types, tags, watch tables | **plc-coding**: files under git, checked offline |
| Verification: offline check, softplc, TIA compile, PLCSIM, checksums | **plc-coding** |
| Hardware configuration: stations, networks, I-devices, drives, HMI | **a person in TIA Portal**; plc-coding reads it, to check programs against it and to compare projects |
| Commissioning: device names, topology, firmware, drive tuning, first download | **a person in TIA Portal** |
| Safety (F) programs | **a person**, always |

So the normal way to a project is **a person's TIA project with its hardware, and plc-coding's program in it**: `push` into that
project, or `build --copy-of` it. A build from files alone remains a test that the folder is complete, and a start for simple stations.

## Components

```
 ┌──────────────────────── any machine (Linux, macOS, Windows) ────────────────────────┐
 │                                                                                      │
 │  people · VS Code extension · Claude Code (language-server plugin)                   │
 │         │                                │                                           │
 │         ▼                                ▼                                           │
 │  plcc  (workflow core)              sclang  (offline checker, language server)       │
 │   pull · verify · status · push      SCL, LAD/FBD (SimaticML), tag tables,           │
 │   · compile · logs                   addresses, writes across blocks                 │
 │         │                                                                            │
 │  Adapter interface ── siemens ── session: local Tia | HttpTia | RemoteTia (SSH)      │
 │                   └── (codesys, rockwell: later)                                     │
 └─────────────────────────────────────┬────────────────────────────────────────────────┘
                                       │ HTTPS (Cloudflare Tunnel; Access + bridge token)
 ┌─────────────────────────────────────▼──────── Windows PC with TIA Portal ─────────────┐
 │  cloudflared ─► bridge.server (127.0.0.1:8765) ─► tia.exe serve --remote ─► Openness ─► TIA Portal
 └───────────────────────────────────────────────────────────────────────────────────────┘
```

| Component | Where it runs | Path | Role |
|---|---|---|---|
| `plcc` | anywhere | `python/plcc/` | the workflow, the folder layout, the adapter interface, logs |
| Siemens adapter | anywhere | `python/plcc/siemens.py` | maps the workflow to tia-cli commands; uses `sclang` for verify |
| `sclang` | anywhere | `python/sclang/` | offline checks; language server for Claude Code and VS Code |
| VS Code extension | anywhere | `../vscode/` | the programming GUI: editing, findings, TIA actions |
| Session clients | anywhere | `python/tia/`, `python/bridge/client.py` | one command API: local, over HTTP, over SSH |
| HTTP bridge | Windows PC | `python/bridge/server.py` | token, lease, jobs; in front of tia-cli |
| tia-cli (`tia.exe`) | Windows PC | `src/`, `launcher/` | Openness commands; `serve` protocol; remote mode |
| cloudflared | Windows PC | `remote/cloudflared.example.yml` | outbound tunnel; checks the Cloudflare Access login |

The Windows side is described in [siemens-adapter.md](siemens-adapter.md), and setting it up in [deploy.md](deploy.md).

## The workflow

| Step | Does | Vendor tool needed |
|---|---|---|
| `pull` | writes the project into a folder: hardware (devices, modules, addresses, settings) and software (types, tag tables, blocks, and text sources) | yes |
| `verify` | checks the folder offline, with the vendor's checker; checks hardware changes against their schema | **no** |
| `status` | lists files changed, new or removed since the last pull or push | no |
| `push` | verify → plan → backup (project archive) → only what changed, in order → compile → save. Refused when verify finds errors (`--force` overrides); an import failure or a compile error stops it and nothing is saved | yes |
| `compile` | compiles in the vendor tool; its messages become log entries | yes |
| `deploy` | `push`, then a download through the bridge: to PLCSIM directly, to a real PLC after a person confirms at the PC | yes, and the bridge with `--downloads` |

Testing against the PLC goes through the bridge's tag endpoints (OPC UA by symbol, S7 by address) and test scripts (`python -m bridge test`); see [siemens-adapter.md](siemens-adapter.md#7-plc-access-through-the-bridge).

```bash
python -m plcc pull    line1 --project 'C:\Projects\Line1\Line1.ap21' --via https://tia-pc.example.com
python -m plcc verify  line1
python -m plcc status  line1
python -m plcc push    line1 --dry-run
python -m plcc push    line1
python -m plcc compile line1
```

Every step writes a log, `<time>-<step>.json`, into `.tia-sync/logs/` (kept out of git).

**The intended loop:**
1. The programmer, or Claude, edits `tia-source/<PLC>/blocks/*.scl`; Claude sees the language server's findings after each edit.
2. `verify` checks the whole folder.
3. `push` and `compile` follow, and are repeated until TIA reports no errors.
4. The programmer reviews in TIA Portal, and downloads there (or `deploy` through the bridge, which a person confirms).

## The project folder

One layout for the VS Code extension and for `plcc` (since 2026-12-28; see `project-as-code.md`). One or several PLCs per folder, each with its own part of `tia-source/`.

```
tia-project.json                 project name, PLC (type, name, address, modules), block numbers
hardware/<station>.json          the station: CPU, modules by slot, start addresses, technology objects, every setting TIA lists
commissioning/<PLC>.json         interfaces (IP, mask) and the target: {ip, pcInterface}, written by the editor
tia-source/<PLC>/blocks/         SCL (.scl), DBs (.db), LAD/FBD (.xml, SimaticML)
tia-source/<PLC>/types/          data types (.udt)
tia-source/<PLC>/tags/           tag tables (.xml)
tia-source/<PLC>/watch/          TIA watch tables (.xml) and the web monitor's watch lists (.json)
.tia-sync/                       out of git: base copies from the pull, plcc.json (project path on the PC, via), logs/
```

- **What push sends:** files that differ from their base copy in `.tia-sync/`, in order: types, tag tables, LAD/FBD, SCL, DBs, watch tables.
- **Conflicts:** an object changed in TIA Portal since the pull is not overwritten; push stops and names it.
- **Removed files:** deleting a file in the folder deletes the object at the next push, after the backup.
- **The round-trip test:** `tia_project.round_trip(project, work)` pulls, builds a new project from the files, pulls that, and lists every difference (`vscode_bridge.py roundtrip`).

**The older plcc layout** (`plc-project.json`, `hardware/devices.json`, `software/<plc>/src`) is still read, and written by `pull --layout legacy`; it is the only one that works over SSH. It takes hardware changes as an explicit list, `hardware/changes.json`, applied once by push and then moved to `logs/`:

```json
[
  {"op": "add_device", "type_identifier": "OrderNumber:6ES7 511-1AK02-0AB0/V3.0", "name": "PLC_2"},
  {"op": "plug", "device": "PLC_1", "type_identifier": "OrderNumber:6ES7 521-1BH00-0AB0/V2.1", "name": "DI_1", "slot": 2},
  {"op": "ip", "device": "PLC_1", "address": "192.168.0.10", "mask": "255.255.255.0"},
  {"op": "attribute", "device": "PLC_1", "name": "ProtectionEnablePutGetCommunication", "value": "false"}
]
```

In the editor's layout, settings are changed by editing `hardware/<station>.json` and pushing the settings (the extension's project settings panel): backup, set, hardware compile, save only without errors.

## Adapter interface (`plcc/adapter.py`)

```python
class Adapter:
    vendor: str
    def pull(self, folder, project) -> Report
    def push(self, folder, *, dry_run=False, backup=True) -> Report
    def compile(self, folder) -> Report
    @classmethod
    def verify(cls, folder) -> Report            # offline: no session

@dataclass
class Entry:  step, severity ("error" | "warning" | "info"), text, file, line, object
```

What a new vendor needs:
1. a backend on that vendor's machine that offers export, import, compile and project open/save/archive, reached through a session;
2. an export format for the folder;
3. an offline checker.

The workflow, folder, manifest, logs, bridge pattern and safety rules stay the same.

| Vendor | Backend | Exchange format | Offline checker | State |
|---|---|---|---|---|
| Siemens TIA Portal V21 | `tia.exe` (Openness) | SimaticML XML, SCL sources | `sclang` | built; see Status |
| CODESYS | its scripting engine | PLCopen XML | an IEC core of `sclang` | not started |
| Rockwell Studio 5000 | the Logix Designer SDK | L5X | none yet | not started |

## Safety layers

| Layer | Where | What it stops |
|---|---|---|
| Target classification and confirmation at the PC | `python/bridge/plc.py` | a download or write to a real PLC that no person confirmed on the PC's screen; PLCSIM goes ahead |
| `human_only.py` | `tia.Plc.download`, every S7 write of the web monitor | a download or write from a process an AI agent started (`CLAUDECODE` or `KILO_CLIENT` set) |
| The assistant's tools | `vscode/mcptools.js`, `mcp.js` | a push or a load by the AI: there is no such tool. Files change only after a question (`chat.js`, `filetools.js`; for Kilo Code the rules of `kilo.js`) |
| `tia download` guard | `src/TargetCommands.cs` | the same, in tia-cli |
| Remote mode | `src/Remote.cs` | download unless started with `--allow-download` (only by the bridge with `--downloads`); paths outside the roots; `..`; attaching to a person's TIA Portal |
| Bridge | `python/bridge/server.py` | raw download commands; downloads unless started with `--downloads`; requests without the token; two clients in one project; file access outside `plc-coding/` |
| Users and roles | `python/bridge/users.py`, `roles.py` | changes by a viewer; changes to a real PLC, and confirming one from the editor, by anyone below commissioner. The shared token has its own role (`--token-role`) |
| Activity log | `python/bridge/activity.py` | changes that cannot be logged. Each entry carries the hash of the one before, and clients remember the last one seen, so an edited, cut or rewritten log shows |
| Cloudflare Access | `cloudflared` checks the Access login before passing a request on | anyone without an Access identity or service token |
| Claude Code deny rules | `.claude/settings.json` | direct download commands and the web monitor's write endpoints (the bridge's download is not denied: the person at the PC is its gate) |
| Push | `plcc/siemens.py` | lost work: backup first, nothing saved on failure, nothing deleted |
| Out of scope | everywhere | safety (F) programs: human only |

Most of these layers guard against mistakes, not against an attacker on the PC. The PC itself must be kept as an engineering station should be.

## Status

| Part | Tested how |
|---|---|
| `sclang`: SCL, addresses, writes, 30 planted errors (25 caught, 5 explained) | unit tests, Linux |
| `sclang`: LAD/FBD reader | unit tests on a hand-written SimaticML block; the six LAD blocks exported from the machine projects can be read (2026-12-29) |
| Language server and Claude Code plugin, including `.xml` | stdio test, Linux |
| `plcc` workflow, Siemens adapter | against a stand-in for `tia.exe` (`fake_serve.py`), directly and through the bridge, Linux |
| HTTP bridge, `HttpTia` | against the stand-in, Linux |
| tia-cli commands (existing) | earlier runs against TIA V21 and PLCSIM Advanced V8 (see tia-coverage.md) |
| tia-cli remote mode | **built and run on the Windows PC (2026-12-27):** path outside the roots and `..` refused |
| `build-windows.ps1`, `start-bridge.ps1`, Cloudflare Tunnel | **deployed (2026-12-27):** bridge reachable over HTTPS, token checked, download refused (403), a session in under 2 s |
| Cloudflare Access with a service token, checked in the tunnel | **deployed (2026-12-27):** without the service token Cloudflare answers 403 and the bridge never sees the request |
| Deploy and test through the bridge | **run (2026-12-27) on PLCSIM Advanced V8:** an SCL function block, a LAD function written as SimaticML, DBs and an SCL OB deployed (hardware and software); the OPC UA test script passed, 13 of 13 steps. A real PLC not yet |
| Confirmation in the editor, `--remote-approval totp` | **run (2026-12-28):** a write to a target classified real was allowed in the editor with the authenticator code; Claude Code on the editor's machine, holding every bridge credential, tried to approve a request itself without a code and with a guessed one: both refused (403); a wrong code from the person was refused and Try again with the right one went through; Deny refused |
| Confirmation window at the PC | **run (2026-12-27):** a target classified real (the simulator by a DNS name no instance owns); a write refused with Deny, a test script refused with Esc, a write refused by closing the window, each leaving the value unchanged; a write allowed with Allow went through. The 5-minute timeout and a download window not yet seen live |
| Real TIA Portal behind the bridge | **run (2026-12-27) on ModularDemo (S7-1513, ET 200SP, HMI):** pull 76 s cold (TIA Portal starting), verify, push with backup 12 s, compile 11 s; a broken SCL source refused by verify; with `--force`, TIA's compile error stopped the save, mapped to the same source line verify gave |

| Two machine projects (12 and 9 PLCs) pulled, rebuilt and compared | **run (2026-12-29):** on a copy, everything that could be read is the same and no compile error is new; from files alone, see [Limitations](#limitations-known-issues-and-fallbacks) |

397 workbench tests on Linux, no failures (4 skipped).

## Limitations, known issues and fallbacks

**Limitations of TIA Openness.** Nothing here can change them; each was tried live ([tia-coverage.md](tia-coverage.md)).

| Limitation | What happens | Fallback |
|---|---|---|
| An S7-1200 (not G2) takes no I-device transfer areas from a program | a build from files warns "I-device skipped" and leaves its error out of the count; **the hardware does not compile** | `build --copy-of`; for a new machine make the areas once in TIA Portal and use that project |
| S7-1200 settings are mostly not listed: mode of counters and pulse outputs, many CPU settings | a build from files has the defaults. **Only extra pulse output addresses are warned about** | `build --copy-of`; check the hardware in TIA Portal |
| Protected and inconsistent blocks are not exported | the pull names them | compile the project first; protected blocks stay in the copy |
| Old versions of library instructions are no longer made | a newer one is taken, with a warning | `build --copy-of`; otherwise test that instruction |
| A project open in the TIA window cannot be used | the command is refused | close it there |

**Known issues here.**

| Issue | Effect | Until it is fixed |
|---|---|---|
| **Some pulls have no `Main`:** TIA exports no block that is inconsistent (not compiled) | the rest of the program is there, but nothing calls it in softplc, and a build from files has no main program | compile the project in TIA Portal, then pull again |
| softplc has no axes, no `TSEND_C`/`TRCV_C`, and no SCL networks inside LAD blocks | programs using them stop there, by name | TIA's compile, then PLCSIM |
| The profiler's times are this PC's | they show shares, not a CPU's cycle time | measure on the CPU |
| Drives and remote IO are not in the files | a build from files has none | `build --copy-of` |
| `network devices` names many GSD devices after their interface | the list is hard to read; copies are not affected | tell them by device number |
| Some data blocks lose their folder in a build from files | order only, not function | move them in TIA Portal |
| An unused tag of TIA's own beside an axis | none | delete it |
| The skipped I-device error is recognized by its English text | with TIA Portal in another language it counts as an error | read the warning |
| Start addresses and technology objects are not pushed | edits of them in `hardware/` reach only a build | change them in TIA Portal, then pull |
| Station copies (`station load`) lose the controller's transfer area addresses | wrong addresses **without an error** | never use them for I-devices |
| The extension's build button makes a project from files only | S7-1200 I-devices are skipped | `vscode_bridge.py build --copy-of` on the command line |

**Order of fallbacks** when a build does not give what the machine needs:
1. **`push`** the program into the person's own project: its hardware is not touched.
2. **`build --copy-of`** that project: a new project with its hardware, the original only read.
3. **By hand** in TIA Portal for what the coverage list calls Refused or Not built; then pull again.

"0 errors" of a build with skipped I-devices is about the program. **Before a download to a machine, the hardware must compile in
TIA Portal, and a person checks it.**

## Plan

1. **Software first:**
   - **softplc runs the machine projects:** the offline check accepts what TIA accepts of the 21 pulled PLCs. Next: a pull with every
     `Main` in it, SCL networks in LAD, `TSEND_C`/`TRCV_C`;
   - **a baseline from a real CPU for the profiler:** a generated block measures chosen calls with `RUNTIME`, and its figures scale softplc's.
     PLCSIM won't do: it runs at the PC's speed. A person confirms the download;
   - `--copy-of` as the first choice of the extension's build button;
   - verification as one step: offline check, softplc tests, TIA compile, PLCSIM tests, and a report;
   - `sclang`: rename, box pins (Move, Add, comparators), blocks with the IEC check on;
   - `softplc`: a stand-in for axes and I-device data, so that programs using them can be tested.
2. **Trust in the result:**
   - `compare-online` run live: is this what the PLC runs?
   - the diagnostics buffer through the bridge;
   - a first download to a real lab PLC, confirmed by a person.
3. **TIA side, small:**
   - imports in one transaction, as Siemens' demo application does, so that a failed one leaves nothing behind (to be tried);
   - the names of GSD devices; folders of data blocks.
4. **Only when needed:** PID and S7-1500 technology objects tried live; the S7-1200 rows again with each TIA version.

**Not planned:** creating or commissioning hardware beyond what works today: transfer areas of an S7-1200, topology, device names, drives, HMI.

## Open
- **Bridge on Windows:** whether TIA Portal starts when the bridge runs without a desktop (as a service).
