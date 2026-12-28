# plc-coding: system design

Status: 2026-12-27. What has been run, and on what, is listed under [Status](#status).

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

One layout for the VS Code extension and for `plcc` (since 2026-12-28; see `project-as-code.md`). One PLC per folder.

```
tia-project.json                 project name, PLC (type, name, address, modules), block numbers
hardware/<station>.json          the station: CPU, modules by slot, every writable setting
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
| `human_only.py` | `tia.Plc.download`, every S7 write of the web monitor | a download or write from a process an AI agent started (`CLAUDECODE` set) |
| `tia download` guard | `src/TargetCommands.cs` | the same, in tia-cli |
| Remote mode | `src/Remote.cs` | download unless started with `--allow-download` (only by the bridge with `--downloads`); paths outside the roots; `..`; attaching to a person's TIA Portal |
| Bridge | `python/bridge/server.py` | raw download commands; downloads unless started with `--downloads`; requests without the token; two clients in one project; file access outside `plc-coding/` |
| Cloudflare Access | `cloudflared` checks the Access login before passing a request on | anyone without an Access identity or service token |
| Claude Code deny rules | `.claude/settings.json` | direct download commands and the web monitor's write endpoints (the bridge's download is not denied: the person at the PC is its gate) |
| Push | `plcc/siemens.py` | lost work: backup first, nothing saved on failure, nothing deleted |
| Out of scope | everywhere | safety (F) programs: human only |

Most of these layers guard against mistakes, not against an attacker on the PC. The PC itself must be kept as an engineering station should be.

## Status

| Part | Tested how |
|---|---|
| `sclang`: SCL, addresses, writes, 30 planted errors (25 caught, 5 explained) | unit tests, Linux |
| `sclang`: LAD/FBD reader | unit tests on a hand-written SimaticML block; **no real V21 export yet** |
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

160 Python tests pass on Linux (2 skipped).

## Open
- **Hardware:** the pull reads devices, modules, addresses and settings. A full configuration (AML through Openness CAx export) is next for tia-cli.
- **VS Code:** pull, verify, push and compile as commands in the extension, and a view of the logs.
- **`sclang`:** real V21 LAD/FBD exports as tests; blocks with the IEC check on; checks of box pins (Move, Add, comparators).
- **Bridge on Windows:** whether TIA Portal starts when the bridge runs without a desktop (as a service).
