# Do we have what rung has?

No. rung is compared from its pages (capabilities, VS Code README and `package.json`, testing,
online); it was not installed, so "rung has it" means its documentation says so.

"Ext" is our VS Code extension, "web" the web UI, "CLI" `tia.exe`.

## Area by area

| rung | here | where |
|---|---|---|
| **Editing** | | |
| Colouring, diagnostics while typing, TIA type rules | yes | ext, web |
| Go to definition, hover, outline | yes | ext |
| Completion | **no** | |
| Find references, call hierarchy, "who writes this" | **no** | |
| Rename, cross-reference | **no** | |
| Format document | **no** | |
| Semantic colouring, CodeLens, declarations table, LAD view | **no** | |
| **Project** | | |
| Pull the project into files, push changes back | yes (no watching; you pull and push) | ext |
| Project tree, hardware, watch and trend inside the editor | yes (the web UI in a tab) | ext |
| Reusable block library | TCP client, MQTT publisher | ext |
| Three-way merge, conflicts, delete protection | conflicts are detected and resolved by hand, no automatic merge; nothing is deleted; backup before save | ext |
| Compile project, errors with file and line | yes (no compile of one block, no compile on save) | ext |
| Background TIA session | **no** (only `tia shell` / `serve`) | CLI |
| Hardware compile, addresses, modules | yes | CLI, web |
| **Online** | | |
| Live values, watch tables, modify values | yes, over S7 (needs PUT/GET) | web |
| Values beside the code, history recorder, CSV | **no** | |
| Download | yes | CLI only |
| Go online, compare with PLC, RUN/STOP, upload from PLC | **no** (CPU state is shown) | |
| **Testing** | | |
| Unit tests in YAML, coverage, debugger, behaviour diff | **no** (click-built test sequences on a live PLC) | web |
| Simulator of their own | **no** (we use PLCSIM Advanced) | |
| **Team and agents** | | |
| Lint in CI, review of changes, GitHub Action | **no** | |
| MCP server, agent setup | **no** (Claude Code gets the language server only) | |
| Permission modes, read-only lock | **no** | |
| **Other** | | |
| CODESYS, TwinCAT, Zed, Neovim, Linux | **no** | |

## What we have that their pages do not show

Live trend charts, a graphical hardware and tag editor, scanning the network for devices, searching
the hardware catalog and adding devices, making, archiving and retrieving projects, a Python API, and
filling in TIA's download questions from the command line.

## What would make it a real programming tool

In this order. Size: S is a day-sized change for a person, M several, L weeks.

| # | Add | Why | Size |
|---|---|---|---|
| 1 | **Pull the project into the folder** (command in the extension), and push a changed file back with a diff first | today the side bar is empty until files are exported by hand | M |
| 2 | **One TIA session kept open** | every check now starts TIA again | M |
| 3 | **Completion** (variables, members, block parameters) and signature help | the most used editor feature | M |
| 4 | **Find references, rename** (in files; TIA's cross-reference for the rest) | changing code safely | M |
| 5 | **Download to PLCSIM from the editor**, with a typed confirmation | closes the edit, compile, run loop | S |
| 6 | **Live values beside the code** and watch and trend views in a webview | see the program run where it is written | M |
| 7 | **Tests as files**, run on PLCSIM Advanced, shown in the Testing view | proof that a change works; no simulator to build | L |
| 8 | Format document, snippets, `lint` command for CI | tidiness and teams | S |

Do not copy their own simulator: PLCSIM Advanced runs the real firmware's behaviour and is already
here. Whether its API can set every value a test needs was not checked.

Their sync, core and CLI are BUSL-1.1 (free only up to 3 users in an organisation), so build these
from the ideas, not from that code.
