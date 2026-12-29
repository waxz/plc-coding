# What the web UI could cover

The web UI is quick because it skips TIA Portal for everything that happens after a project has
been exported. The aim is not to copy TIA, but to move the everyday jobs to that fast side.

## Measured (small S7-1511 project, this PC, PLCSIM Advanced)

| Step | Time |
|---|---|
| Start TIA headless, open the project, export the data blocks | 31 s |
| Export the tag tables, close | under 1 s |
| Read the exported files (343 variables) | under 0.1 s |
| Connect to the PLC (S7) | 23 ms |

So the wait is TIA itself. It cannot be made faster from outside, only paid less often.

## Today

Monitor, modify and force values; trend panels and CSV; saved layouts; scripted tests; device
scan; SCL editing, compile and download (for the games only); progress and error panel.

## Candidates

Effort: S small, M medium, L large.

### Without TIA (instant)

| Feature | Why | Effort | Note |
|---|---|---|---|
| Export cache: reopen a project from its last export, re-export only if the project changed | removes the 31 s on most loads | S | compare file times; offer "reload from TIA" |
| Recent projects and PLCs | one click back to work | S | |
| CPU status in the title bar: RUN/STOP, CPU type, serial, name | what TIA shows when online | S | works on the test CPU |
| Snapshot, compare and restore data block values | recipes, commissioning, "what changed" | M | writing back needs a preview and a confirmation |
| Trigger recording: keep samples before and after a condition | fault hunting | M | sampling is about 200 ms today, not a scan-accurate trace |
| Watch tables by name, import and export | as TIA watch tables | S | layouts already hold most of it |

Not available over classic S7 on the test CPU: block list, CPU clock, protection level and the
diagnostic buffer (all four answered "not implemented" or "unavailable"). The S7-1500 web server
API may offer the diagnostic buffer and operating mode; it was not tried, and depends on firmware.

### With TIA in the background

| Feature | Why | Effort | Note |
|---|---|---|---|
| Keep one TIA session open (`tia serve`) | pay the start-up once | M | holds the project open; TIA itself cannot open it meanwhile |
| Block tree and SCL editor for any project (the game editor, generalised) | the main daily job | M | SCL only; LAD and FBD stay in TIA |
| Compile with clickable errors, then download with a preview of what it does | closes the edit loop | S after the editor | download stops the CPU |
| Compare project with the PLC (online/offline) | "is this what runs?" | M | listed as a gap in `api-coverage.md` |
| Cross references: where a tag or block is used | navigation | M | text search over exported SCL is a cheap first version |
| Tag table editor | routine change | M | |
| Version history of exported sources with diffs (git) | TIA projects do not diff | S | exports are plain text and XML |

### Leave to TIA

Ladder and FBD editing, HMI screens, graphical hardware configuration, safety programs, libraries,
drive commissioning. Large to build, and TIA does them well.

## Suggested order

1. Export cache and recent projects.
2. CPU status in the title bar.
3. Data block snapshot, compare and restore.
4. One long-lived TIA session, then the SCL editor and compile for any project.
5. Online/offline compare.

## Limits that stay

- Values need PUT/GET enabled and non-optimized data blocks. That is access without a login:
  acceptable on a test bench, a decision to take for a real machine.
- The server listens on this PC only and has no user accounts. Sharing it would need both.
- Writes and downloads have been run against PLCSIM Advanced only, never a real PLC.
- Timing was measured once, on a small project; a large one will take longer.
