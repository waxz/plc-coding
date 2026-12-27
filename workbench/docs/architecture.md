# plc-coding: architecture

plc-coding works on PLC projects from any machine: it pulls a project's hardware and software into files, checks them offline, pushes changes back into the vendor's engineering tool, and reports that tool's compile messages. It is generic. Each vendor is an adapter. Siemens TIA Portal, through `tia.exe`, is the first.

```
                       plc-coding (any machine)                                  vendor side
 ┌───────────────────────────────────────────────────────────────┐
 │ people · VS Code extension · Claude Code (LSP plugin)          │
 │        │                                                       │
 │   plcc: pull · verify · status · push · compile · logs         │
 │        │                     │                                 │
 │   Adapter (plcc/adapter.py)  offline checkers                  │
 │   ├─ siemens ───────────┐    └─ sclang: SCL, LAD/FBD, tags     │
 │   └─ (codesys, ...)     │                                      │
 │        session: local · HTTP bridge · SSH                      │     Windows PC
 └────────────────────────┼───────────────────────────────────────┘     ┌─────────────────────────┐
                          └────── HTTPS (Cloudflare Tunnel + Access) ──►│ bridge.server           │
                                                                         │ tia.exe serve --remote  │
                                                                         │ TIA Portal (Openness)   │
                                                                         └─────────────────────────┘
```

## The workflow

| Step | Does | Needs the vendor tool |
|---|---|---|
| `pull` | the project into a folder: hardware (devices, modules, addresses, settings) and software (data types, tag tables, blocks, and text sources) | yes |
| `verify` | the folder, offline, with the vendor's checker; hardware changes checked against their schema | **no** |
| `status` | what changed since the pull | no |
| `push` | what changed, back into the project. A plan comes first (`--dry-run`), then a backup (project archive), then the changes in order, then a save. A failure stops the push and nothing is saved | yes |
| `compile` | the vendor tool's messages, as log entries | yes |

Download to a PLC is **not** a step. A person does it in the vendor's tool, after reviewing.

## The folder

```
plc-project.json                 vendor, project path, how it is reached (via), PLCs and their objects, file hashes
hardware/devices.json            stations, modules, slots, addresses
hardware/<plc>.settings.json     settings of the PLC's station
hardware/changes.json            hardware changes to push (see below)
software/<plc>/types|tags|blocks the vendor's export of each object (Siemens: SimaticML XML)
software/<plc>/src               text sources: the form people, Claude and the checker read and edit
logs/<time>-<step>.json          what each step reported, one shape for every vendor
```

- **What push sends:** only files whose hash differs from the manifest, in a safe order. For Siemens:
  1. hardware changes;
  2. data types (as sources when there are any);
  3. tag tables;
  4. sources, with `.udt` before `.scl` before `.db`;
  5. LAD/FBD blocks as XML.

  A block that has a text source goes back as that source, never as its XML.
- **Removed files:** a file deleted in the folder is **not** deleted in the project; push says so.
- **Hardware changes** are written explicitly, not derived from a diff. Push applies them once and moves the file to `logs/`:

```json
[
  {"op": "add_device", "type_identifier": "OrderNumber:6ES7 511-1AK02-0AB0/V3.0", "name": "PLC_2"},
  {"op": "plug", "device": "PLC_1", "type_identifier": "OrderNumber:6ES7 521-1BH00-0AB0/V2.1", "name": "DI_1", "slot": 2},
  {"op": "ip", "device": "PLC_1", "address": "192.168.0.10", "mask": "255.255.255.0"},
  {"op": "attribute", "device": "PLC_1", "name": "ProtectionEnablePutGetCommunication", "value": "false"}
]
```

## Adapter interface (`plcc/adapter.py`)

```python
class Adapter:
    vendor: str
    def pull(self, folder, project) -> Report
    def push(self, folder, *, dry_run=False, backup=True) -> Report
    def compile(self, folder) -> Report
    @classmethod
    def verify(cls, folder) -> Report         # offline: no session
```

A `Report` holds `Entry(step, severity, text, file, line, object)` items and what was done. The CLI prints them and saves them to `logs/`.

**Siemens** (`plcc/siemens.py`):
- `tia.exe` does the work through a session with one command set. The session can be local (`tia.Tia`, on the PC), the HTTP bridge (`bridge.client.HttpTia`) or SSH (`tia.remote.RemoteTia`).
- `sclang` verifies: SCL, LAD/FBD from SimaticML, tag tables, addresses, and writes across blocks.

**Next adapters:**
- **CODESYS:** PLCopen XML; its scripting engine as the backend.
- **Rockwell:** L5X; the Studio 5000 SDK.

Each needs a backend on its own vendor's machine, reached the same way, and its own offline checker. The workflow, folder, manifest, logs, bridge and safety rules stay the same.

## Where each part lives

| Part | Path |
|---|---|
| Workflow core, adapters | `python/plcc/` |
| HTTP bridge (server on the PC, client anywhere) | `python/bridge/` |
| Siemens backend | `src/` (`tia.exe`), `python/tia/` |
| Offline checker and language server | `python/sclang/` |
| VS Code extension | `vscode/` |
| Safety guards | `python/human_only.py`, `src/Remote.cs`, `src/TargetCommands.cs`, `.claude/settings.json` |

## Still open
- **Hardware pull:** today it is devices, modules, addresses and settings. A full hardware configuration (AML through Openness CAx export) is the next step for `tia.exe`.
- **SCL compile messages:** TIA names the block and gives a line counted from `BEGIN`. These lines are not yet mapped to the line in `src/`.
- **VS Code:** `plcc` is not yet a set of commands in the extension. Pull, verify, push and compile are next there.
- **Real systems:** none of the remote path has met a real TIA Portal or Cloudflare yet (see remote.md).
