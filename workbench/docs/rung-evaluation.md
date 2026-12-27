# rung compared with this tool, and a VS Code extension

[rung](https://github.com/sa1ntsinner/rung) 0.3.9 (2026-12-14). Read from its README, docs,
CHANGELOG, licence and VS Code `package.json`; **it was not installed or run**, and its source code
was not read.

## What it has

- **Files are the project.** One text file per block under `plc/<PLC>/`, synced both ways with TIA,
  three-way merge (SCL by line, LAD by network). Deleting a file never deletes the block.
- **A VS Code extension** (MIT): project tree, changes view, live values beside the code, TIA watch
  tables, trace plots, test view, custom editors for data types and tests, about 130 commands.
- **Tests without TIA:** YAML unit tests on its own simulator, with a debugger that can step back.
- **Agents:** MCP server, plugin that runs the language server after edits, permission modes.
- **Safety:** modify, RUN and STOP need a typed confirmation and a per-PLC opt-in; hardware edits are
  previewed before they are applied; nothing starts in an untrusted folder.

Its pages do not show a live trend chart (its plot is for recorded traces) or a graphical hardware
editor.

## Licence

`editors/`, `grammars/`, `agents/` are MIT. `core`, `sync`, `cli` and the C# `bridge` are BUSL-1.1:
free for individuals, education, non-commercial open source and organisations of up to 3 users. The
licence of the language server package was not confirmed. Take ideas; take code only from the parts
marked MIT.

## Side by side

| | rung | here |
|---|---|---|
| Language server | completion, navigation, outline, diagnostics | definition, hover, outline, diagnostics |
| Project as files with merge | yes | export to a cache; save back with a backup |
| Offline tests | yes | no (PLCSIM Advanced instead) |
| Live values, watch tables | yes | yes |
| Live trend charts | not found | yes |
| Hardware, device scan | preview-and-apply commands | graphical editors in the web UI |

## VS Code extension or web UI

Build the extension as a **second front over the same Python server**, not a replacement. VS Code
gives editing, diff, merge, git and the Problems panel for nothing, which the web editor will never
match. Trends, watch tables, hardware and the device scan already work as web pages and can be shown
in webviews.

| Step | Content |
|---|---|
| 1 | SCL colouring, our language server, "Check with TIA" and "Compile" with errors in Problems |
| 2 | Project tree; blocks, types and tags as files; save back to TIA with a diff first |
| 3 | Watch tables and trends in a webview |
| 4 | Completion; definition and hover are built |

Lessons to keep from the start:

- Never take the path of a program to run from the workspace's settings, and do nothing in an
  untrusted folder. rung needed a security release (0.3.6) because a cloned repository could run
  programs.
- Keep one TIA session open in the background; a compile then takes 0.4 to 1.5 s here.
- Writes to a running PLC need their own confirmation.
