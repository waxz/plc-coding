# The PLC project as code: design

Status: step 1 done, 2026-12-28; hardware scope decided, 2026-12-29 (see [Decided](#decided)). Live round trip on BridgeTest1511v26 through the bridge: **no differences**, TIA watch tables included (a table imported into a built copy, then pull → build → pull: identical). Agreed so far:
- **the VS Code folder, under git, is the source;**
- **the TIA project is built from it;**
- **TIA backups are only a fallback** to the last good version: two per project, kept by the bridge (done).

## Goal

One folder holds everything needed to build the same PLC project again, as text files that git can diff and merge:
- hardware;
- software: SCL, LAD/FBD, data types, tags;
- commissioning data;
- watch tables;
- tests.

The editor shows and checks each kind of file: SCL with the language server, ladder rendered, tags and settings as tables. TIA Portal compiles and downloads what the folder describes.

```
 folder (git)  ──build──►  TIA project  ──compile / download (confirmed)──►  PLC
     ▲                          │
     └──────── pull ────────────┘   (to take in what someone changed in TIA Portal)
```

## What exists today

| Kind | File(s) today | Pull | Build from files | Editor |
|---|---|---|---|---|
| CPU, modules in its rack, IP | `tia-project.json` (`plc`: type, name, address, modules) | ✓ (Import) | ✓ | JSON |
| PLC settings | `tia-project.json` (changed ones only); `tia-settings.json` (all writable ones, new) | ✓ | changed ones only | JSON |
| SCL, DBs, data types | `tia-source/<PLC>/blocks/*.scl, *.db`, `types/*.udt` | ✓ | ✓ | text + language server |
| LAD/FBD blocks | `tia-source/<PLC>/blocks/*.xml` (SimaticML) | ✓ (new) | ✓ (new) | XML + language server; text view on the command line only |
| Tag tables | `tia-source/<PLC>/tags/*.xml` | ✓ | ✓ | XML + language server |
| Block numbers | `tia-project.json` (`blocks`) | ✓ | ✓ | JSON |
| Watch lists | the web monitor's `layouts/*.json`, **outside the folder** | — | — | web monitor |
| Test scripts | anywhere (`*.txt`) | — | — | text |
| IO devices on PROFINET (ET 200SP), networks, HMI | **not described** | partly (`devices`) | **no** | — |
| TIA watch tables | **not described** | — | — | — |
| Commissioning (device names, download interface, PLCSIM instance) | **not described** (the target PLC's IP is in the editor's workspace state) | — | — | — |

There were also **two folder layouts**: the extension's (`tia-project.json` + `tia-source/`) and `plcc`'s (`plc-project.json`, `hardware/`, `software/<plc>/src`). **Now one:** `plcc pull` writes the extension's layout by default, through the same engine (`tia_project`, `project_sync`); the old one stays readable and is written only by `--layout legacy` (needed over SSH).

**After step 1:**

| Kind | File | Pull | Build | Push |
|---|---|---|---|---|
| Station: CPU, modules, all writable settings | `hardware/<station>.json` | ✓ | ✓ (only where they differ from a new CPU) | settings panel |
| I/O addresses of the modules; axes and PID controllers with their parameters | `hardware/<station>.json` (`io`, `technology`) | ✓ | ✓ (what TIA refuses is named in a warning) | — |
| An S7-1200's I-device transfer areas, the mode of its pulse outputs | — (TIA gives programs no access) | — | only with `build --copy-of <original project>` | — |
| Interfaces, target PLC and PC interface | `commissioning/<PLC>.json` | ✓ (keeps `target`) | ✓ (IP) | the editor writes `target` when it is set |
| TIA watch tables | `tia-source/<PLC>/watch/*.xml` | ✓ | ✓ (last) | ✓ (live, 2026-12-28) |
| Web monitor watch lists | `tia-source/<PLC>/watch/*.json` | — (made in the monitor) | — | saved by the monitor into the folder |
| Round trip | `tia_project.round_trip` | | | no differences: stand-in and BridgeTest1511v26 (live, 2026-12-28) |

## Proposed layout (one for the extension and `plcc`)

It builds on the extension's layout, which already has pull, push, build, conflict handling and git in use:

```
tia-project.json                 project: name, TIA version, PLCs, sources folder, block numbers
hardware/<station>.json          a station: CPU or head module, modules by slot, all writable settings,
                                 its network interfaces (subnet, IO system, PROFINET device name)
tia-source/<PLC>/blocks/         SCL (.scl), DBs (.db), LAD/FBD (.xml, SimaticML)
tia-source/<PLC>/types/          data types (.udt)
tia-source/<PLC>/tags/           tag tables (.xml)
tia-source/<PLC>/watch/          watch tables (.xml from TIA, or .json for the web monitor)
commissioning/<PLC>.json         IP and device name per interface, download interface, PLCSIM instance, target
tests/*.plctest                  test scripts (set / expect / wait)
.tia-sync/                       pull and push state (base copies): kept out of git
```

**Rules:**
- **What a build uses:** everything outside `.tia-sync/`. A build from a clean checkout gives the same project; the round-trip test below checks it.
- **Settings:** stored in full, not only those that differ from a new CPU. A new TIA version changing its defaults must not change our PLC.
- **Commissioning is kept apart from the design:** two plants with the same program differ only in `commissioning/`.
- **Secrets never go in the folder:** PLC passwords, certificates' private keys.

## The round-trip test

pull → build into a new project → pull that again → **no difference** (git diff empty).

Run automatically on the test projects, it is the proof that the folder really is the source. It shows any kind that is missing, so the gaps above become a test list.

## Tooling needed

| Piece | Where | Size |
|---|---|---|
| Unify the layouts (`plcc` on `tia-project.json` + `tia-source/`), move settings to `hardware/` | Python | small |
| Full settings in build (from `hardware/*.json`) | Python | small |
| Commissioning file: written by pull, used by deploy and the status panel | Python, extension | small |
| Web monitor watch lists stored in `tia-source/<PLC>/watch/*.json` | Python, extension | small |
| TIA watch tables: export and import (Openness `PlcWatchAndForceTable`) | tia-cli (C#) | medium |
| IO devices, subnets, IO systems: read into `hardware/`, create on build (Openness network API) | tia-cli (C#) | large |
| Round-trip test | Python | small, once the above exist |

## Viewers and editors in the extension

| File | View | Edit | Checks |
|---|---|---|---|
| SCL, DB, UDT | text | text | language server (exists) |
| LAD/FBD `.xml` | **rendered ladder** (done 2026-12-28: Show Ladder; FBD as text for now), next to the XML | first: read only, with "open in TIA Portal" for changes; later: editing simple networks | language server (exists), shown on the rendered network |
| Tag tables `.xml` | table: name, type, address, comment, HMI flags (done 2026-12-28) | table editing that writes the XML as TIA exports it; import from CSV/Excel (done) | addresses, overlaps, type and width, names across the PLC's tables (done) |
| `hardware/*.json` | stations, modules, settings as a form | form; unknown settings refused | the setting names TIA listed |
| Watch tables | table with live values (through the bridge) | add, remove rows | names against the project |
| `tests/*.plctest` | text, with ▶ per file | text | syntax; live results inline |

**Ladder rendering:**
- It draws from the same parsed network as `sclang/ladder.py` (parts, wires, operands), so the picture and the checker always agree.
- Editing ladder graphically is the largest piece. Proposed: show first, then add editing of simple networks (contacts in series and parallel, coils, timers, calls), writing SimaticML of the shape TIA accepted on 2026-12-28 (`Lamp.xml`).

## Order of work (proposal)

1. **Layout and round trip:**
   - unify the layouts;
   - full settings in `hardware/`;
   - commissioning file;
   - watch lists in the folder;
   - the round-trip test on `BridgeTest1511v26`.
2. **Viewers:** ladder rendered (read only), the tag table editor, the hardware/settings form, watch tables with live values.
3. **tia-cli:** TIA watch tables; IO devices and networks.
4. **Ladder editing** of simple networks.

## Decided
- **Watch tables:** both, TIA's own (SimaticML) and the web monitor's JSON lists, side by side in `watch/`.
- **One or several PLCs per folder** (since 2026-12-28), each with its own part of `tia-source/`.
- **Hardware stays a person's work in TIA Portal** (2026-12-29). The files hold what Openness lists of it, to check programs and compare projects; a machine's project is built with `--copy-of` its original. Limits and fallbacks: [architecture.md](architecture.md#limitations-known-issues-and-fallbacks).

## Open questions
None. HMI and drives are out of scope; S7-1200 axes are saved and rebuilt, PID and S7-1500 motion are untested ([tia-coverage.md](tia-coverage.md#technology-objects)).
