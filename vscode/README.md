# TIA SCL for VS Code

Works in editors built on VS Code; tried in AX Code (1.101) and Antigravity IDE (1.107).

## Install it

The script builds the package and installs it into a VS Code-family editor on the machine. When it finds more than one, it asks which. Run it from the repository root. It needs Python 3.9 or newer; nothing is downloaded, and npm and vsce are not needed.

Ubuntu (and other Linux, macOS):

```bash
./vscode/install.sh
```

Windows (PowerShell or Command Prompt):

```powershell
powershell -ExecutionPolicy Bypass -File vscode\install.ps1
```

Then reload the editor window: **Developer: Reload Window**. Both scripts find Python and run `vscode/install.py` with the same options:

| Option | Does |
|---|---|
| `--list` | only shows the editors found |
| `--all` | installs into every editor found, without asking |
| `--only <name>` | installs into that one (a name from `--list`) |

**What it finds:**
- **editor servers that a remote (SSH) window started on this machine:** `~/.antigravity-ide-server`, `~/.antigravity-server`, `~/.vscode-server`, `~/.cursor-server`, `~/.windsurf-server`. It uses the newest build's server binary of each;
- **editor commands on the PATH:** `code`, `antigravity`, `antigravity-ide`, `cursor`, `windsurf`, `axcode`;
- **on Windows,** also the usual install folders under `%LOCALAPPDATA%\Programs`.

**Remote windows (Antigravity or VS Code over SSH):**
- Run the script **on the remote machine**, in the remote window's terminal. The extension runs there, next to the Python tools.
- Open a remote window once before running it, so the editor server exists.
- Antigravity's server exits with an error about an analytics service even after a successful install; the script goes by the "successfully installed" line.

**Again after any change:**
- **Run it again after changing the extension, or after moving the repository.** The package records where the tools are (`installed.json`), so the installed extension needs no settings.
- **By hand,** for any editor: `python3 vscode/package.py` writes `vscode/tia-scl-<version>.vsix`, then `<editor command> --install-extension vscode/tia-scl-<version>.vsix --force`.

## Log in to the bridge (the token)

Only when `tiaScl.bridge` is set ([which to use](#where-tia-portal-runs-on-this-machine-or-through-the-bridge)); with it empty, no token is needed. Log in once for each bridge URL, on the machine where the editor's extension runs.

1. **Set the URL:** **TIA SCL: Set Bridge URL…**, for example `http://localhost:8765` on the TIA PC itself.
2. **Get the token.** `build-windows.ps1` showed it once. On the TIA PC, this copies it to the clipboard:

   ```powershell
   Get-Content $env:LOCALAPPDATA\plc-coding\bridge.token | Set-Clipboard
   ```

3. **Log in:** click the **Token** row in the **Bridge** section at the top of the side bar. A terminal asks for the token; paste it (the input stays hidden; right-click if Ctrl+V does nothing) and press Enter. At the two **CF Access** prompts press Enter, unless the bridge is behind Cloudflare Access.
4. **Developer: Reload Window.**

The same from a terminal, in `workbench/python` (`py` on Windows, `python3` elsewhere):

```
python -m bridge login  http://localhost:8765     # store or replace the secrets
python -m bridge check  http://localhost:8765     # test them
python -m bridge forget http://localhost:8765     # remove them
```

| Where the token is | |
|---|---|
| On the TIA PC, the bridge's own | `%LOCALAPPDATA%\plc-coding\bridge.token` |
| Stored by the login, Windows | `%APPDATA%\plc-coding\credentials.json` |
| Stored by the login, Linux and macOS | `~/.config/plc-coding/credentials.json` (mode 600) |
| Instead of the file | the environment variable `PLC_BRIDGE_TOKEN` (it wins over the file) |

- `localhost` and `127.0.0.1` count as two bridges: log in with the URL the setting has.
- **A new token** (the old one stops working when the bridge restarts): `.\workbench\build-windows.ps1 -SkipTests -RotateToken`, restart the bridge, log in again.
- Keep the token out of the repository, chats and shared shell histories.

## What it does

| | Needs TIA Portal |
|---|---|
| SCL colouring, brackets and comments | no |
| Go to definition (Ctrl+click or F12), hover, file outline | no |
| Completion, parameter hints and code snippets for SCL, UDT and DB files | no |
| **TIA SCL** side bar: blocks, data types and tags of the open folder | no |
| Findings while you type (`sclang`, in Problems) | no |
| **TIA SCL: Check File with TIA Portal** | yes: imports the file into the project and compiles |
| **TIA SCL: Compile TIA Project** | yes: compiles the project as it is |

Neither of these two saves the project, and nothing here downloads to a PLC. Errors appear in Problems, on the line
TIA names, when the block's source is in the open folder; otherwise on the project file.

Each command starts TIA Portal and opens the project anew, so it takes a while.

## Completion, parameter hints and snippets

Suggestions come as you type (or with Ctrl+Space); **Tab** or **Enter** takes one, and Tab then moves between a snippet's fields.

| Type | You get |
|---|---|
| `#` | the block's parameters, static, temporary and constant variables |
| `"` | data blocks, instance DBs, functions and tags |
| `.` after a DB, a variable or an array element | the members of its UDT, struct or function block; `IN`, `PT`, `Q`, `ET` of a timer |
| a new statement | keywords, calls with every parameter filled in (`"Motor_DB"(…)`, `#timer(…)`) and the snippets below |
| `(` or `,` in a call | the parameters not yet given, and a hint showing all of them with the current one marked |
| `:` in a declaration | elementary types, PLC data types, function blocks, system types |

- **Snippets:** `IF`, `IFELSE`, `IFELSIF`, `CASE`, `FOR`, `FORBY`, `WHILE`, `REPEAT`, `REGION` in code; `VAR`, `VAR_INPUT`, `VAR_OUTPUT`, `VAR_IN_OUT`, `VAR_TEMP`, `VAR CONSTANT`, `STRUCT` in a block's declarations; `FUNCTION_BLOCK`, `FUNCTION`, `ORGANIZATION_BLOCK`, `DATA_BLOCK`, `TYPE` between blocks.
- The preview shows the type and section of a name and the `//` comment on its declaration (for names of the open file), a block's parameters, or a tag's address.
- Built-in functions cover the common ones (math, `LIMIT`, `SEL`, shifts, strings, `X_TO_Y` conversions once you type the `_`), not every TIA instruction.
- Names come from the files of the open folder. LAD and tag table XML have no completion.

## The side bar

One tree:

| Section | What it holds |
|---|---|
| **Bridge** (top) | where TIA Portal is; through a bridge, whether the token is set and the connection works, and the login |
| **Online** | the target PLC, scan, download, upload, start / stop / restart |
| **TIA Project** | the chosen project; viewer, tags, watch table, trends, compile |
| **TIA Source** | what was pulled, under `tia-source/`, marked *changed* or *conflict*; pull and push on its row |
| **Library** | reusable blocks (`library/` of the tools: TCP client, MQTT publisher) |
| **Workspace Files** | the other SCL files of the open folder |

**Only the TIA source and the library are pushed.** A workspace file is first sent to the TIA source
(arrow button); if the block there differs you compare and merge, or overwrite. A library entry has
both buttons: send to the TIA source, or push.

## Runners

The top section of the side bar lists what can run a program, with each PLC's live state:

- **softplc:** one instance per PLC (see below).
- **TIA Bridge** (or **TIA Portal** on this machine): PLCSIM Advanced instances, the addresses in `plc-project.json` (`"bridge": {"address": "…"}` per PLC), the chosen target PLC and devices found on the network.
- **Scan** (the button on the Runners header) lists PLCSIM's instances, scans the network and looks for OPC UA servers on known hosts.
- **Start, STOP, Restart** are on each row. For a PLCSIM instance they ask first. A real CPU has none: it cannot be started or stopped from here.
- The **active runner** is the project's runner (see below).

States are read every few seconds without taking the bridge's lease. A scan, a Start or a Stop does take it.

## A TIA project with several PLCs

**Import a TIA project** reads every PLC: each gets `tia-source/<PLC>/`, its hardware and commissioning files, and an entry under `plcs` in `tia-project.json`; `plc-project.json` is written beside it. **Make a TIA project from these files** builds them all into one project and compiles each. A folder with one PLC keeps the format it had.

Compile, Check, Compare, Push, the project settings and the target work on one PLC at a time: name it in the setting `tiaScl.device`. Without it they stop and ask for it; nothing picks a PLC for you. Pull takes all of them.

Not covered: PLC-to-PLC connections and subnets are not rebuilt, and Deploy and Download have not been tried with several PLCs.

## The project's runner and source folder

At the top of the **TIA Project** section:

- **Source folder:** where the PLC sources are, `tia-source` unless you change it. The button on the row opens it in the Explorer. A click changes it: an existing folder is **moved** there together with the pull record, and a folder that already exists is used as it is.
- **Runner:** softplc or the TIA Bridge (TIA Portal on this machine). It is saved as `"runner"` in `plc-project.json`, so it goes with the project.
- **Deploy** and **Download** go to that runner:

| | softplc | TIA Bridge / TIA Portal |
|---|---|---|
| Deploy | compiles and keeps the program | compares, pushes into the project, then downloads after you confirm |
| Download | runs what was deployed; memory is lost | downloads the changes to the PLC, after you confirm |

With several PLCs you are asked which one. For TIA this also sets `tiaScl.device` and the target address from `plc-project.json` (`"bridge": {"address": "…"}`).

**Monitoring in the editors** follows the file: softplc's instance for the file's PLC, or that PLC's address through TIA. With several PLCs a file is never monitored against another PLC's address. With one PLC, a Monitor page pointed at another machine still decides, as before.

## One way to change things

| What | Where you change it | Then |
|---|---|---|
| SCL, STL, data blocks, data types | the files under `tia-source/` | **Push** |
| Tags, hardware | the project viewer (**Save to project**) | the files are pulled for you |

**Each thing has one place.** Code is shown only in its file: a block clicked in the viewer's tree
opens that file (the cloud-up button above the editor pushes it). The project and the PLC address are
the extension's: the viewer shows them, and a click on either changes them in VS Code. (Run as a web page on its own, `webmon` still
has its own editor and settings.)

## One TIA Portal

The extension and the viewer share one TIA Portal, run by a local server. It starts with the first
job, stays for the next ones, and closes after 3 idle minutes (`TIA_IDLE_SECONDS`) or with **Release
project**. While it runs, the project cannot be opened in the TIA Portal window.

## The project viewer

**Open project viewer** shows the web UI of these tools in an editor tab: device scan, project tree,
hardware, block, type and tag editors, watch tables and trends. It does
not have everything TIA Portal has: no LAD or FBD editing, no download of your project, no library or
project settings beyond the CPU and interface.

## Tag tables: edit them, or make them from CSV or Excel

- **Edit Tag Table** (in the title bar of a tag table's `.xml` under `tags/`, or on right-click) opens it as a table: name, data type, address or value (for constants), comment, and the HMI flags (visible, accessible, writable). It's checked as you type:
  - the address and its width against the data type (`DInt` at `%MW10`, `%M0.8`);
  - names unique in the PLC, not case-sensitive, together with the other tag tables in the same folder;
  - addresses sharing memory;
  - names TIA reserves.

  **Save** (or Ctrl+S) writes the XML in exactly the shape TIA exports, so a pull afterwards shows no difference. **Add from CSV/Excel…** appends rows; **Export CSV…** writes TIA's Excel columns.
- **Data types:** the list under the field offers the elementary types a tag can have (bit strings, integers, Real and LReal, characters, time and date types) and the PLC data types (`.udt`) of the folder. `String`, `WString`, `DTL` and `Date_And_Time` are warned about: use them in a data block.
- **Addresses follow the type:** changing the type keeps the byte and changes the width (`%MD10` to Bool is `%M10.0`). Type just `I`, `Q` or `M` in the address for the next free place; **Add tag** proposes one. 64-bit types and PLC data types are written `%M10.0`.
- **Overlaps:** every tag that shares memory is warned about, naming the others, across the tables of the folder.
- **PLC data type tags:** ▸ beside the row number shows the members and where each lies (standard access layout).
- **Assignment list:** below the table, like TIA's: each used byte of inputs, outputs and bit memory, with its bits and B, W, DWORD, LWORD columns; this table, the other tables, and shared memory in red. Timers and counters are not listed.
- **Make Tag Tables from CSV/Excel…** (command palette, or right-click a `.csv`/`.xlsx`) makes one tag table per `Path` column value, in `tia-source/<PLC>/tags/`. It understands the columns of TIA's own Excel export (Name, Path, Data Type, Logical Address, Comment, Hmi Visible, Hmi Accessible, Hmi Writeable) and simpler ones (Tag, Type, Address, Description). A row with a Value and no address becomes a user constant; `I0.0` without the `%` is accepted.
- **New Tag Table…** makes an empty one.
- **Without the editor:** `python -m tagtable import tags.xlsx -o tia-source/PLC_1/tags`, `python -m tagtable export tags/IO.xml -o io.csv`, `python -m tagtable check tags/*.xml`.
- **Tested against TIA V21** (2026-12-28): a written table (comments, flags, a constant) imported into a project and exported again came back identical, and TIA's export is written back byte for byte.

## Several PLCs in one folder

Each folder of `tia-source` is one PLC: `tia-source/PLC_1/`, `tia-source/PLC_2/`. Both may have a `Main` or a `Motor_DB`: checking, completion, go to definition, references and monitoring use only the PLC the file belongs to. Files outside the PLC folders (a library) are shared.

- **Pull** and **Compare** work on one PLC, set by `tiaScl.device`; the sync record keeps all of them.
- **Push** takes one PLC's changes at a time.
- **softplc** runs one instance per PLC: see below.
- Other folder names go in `plc-project.json`, kept in git: `{"version": 1, "sourceFolder": "tia-source", "plcs": [{"name": "PLC_1", "folder": "PLC_1"}]}`.

Not yet: **Import**, **Make a TIA project** and `tia-project.json` still take one PLC.

## Monitoring in the editor

As TIA's monitor on/off, in both editors. It reads the data source chosen on the Monitor page (softplc until another is chosen) and never writes.

- **SCL:** the eye button in the editor's title bar (**TIA SCL: Monitor On/Off**). Each line shows the values of what it reads and writes; a line with `IF`, `ELSIF`, `WHILE` or `UNTIL` starts with whether the condition is met.
- **Ladder:** **Show Ladder**, then **Monitor** at the top. Green is power flow, dashed blue is none; a plain line means not known.
- A function block is read through its instance data block; with several, you are asked which.
- The status bar shows the data source, or why there are no values. Click it to stop.

Not as in TIA: the values are those at the end of a cycle (a poll), not at the moment the line runs. Temporary variables, a function's parameters and indexes that are not numbers have no value to read. Power after an edge contact or a box output that cannot be read is not known.

## The ladder view

Open a LAD block's `.xml` (under `blocks/`) and press **Show Ladder** in the editor's title bar, or right-click the file in the Explorer. The networks are drawn beside the XML: contacts, coils, OR branches, timers and calls with their parameters.
- **Read only.** Change the block in TIA Portal and pull, or edit the XML.
- **The same parse as the checker** (`sclang/ladder_draw.py` on `sclang/ladder.py`): an element with a finding is drawn in red, and the network lists its findings.
- **Click** an element or a finding to go to its line in the XML.
- Redrawn when the file is saved. FBD networks are shown as text only for now.

## softplc: run the program on this machine

The side bar's **softplc (this machine)** section runs one project folder's program with [softplc](../softplc/README.md): SCL as written, and LAD translated to SCL. No TIA, no PLC.

**The workflow:**
1. **Folder:** the first row of the section. It is the open folder until you click it and choose another, for example `softplc/examples/bridge-test`. It holds one project: `.scl`, `.udt`, `.db`, LAD `.xml` blocks and tag tables, in any subfolders.
2. **Edit:** SCL, UDT and DB files as text, tag tables with **TIA SCL: Edit Tag Table**. LAD is edited as XML; the ladder view only shows it. Findings appear in Problems as you type.
3. **Check program**, then **Run all tests** (both read the saved files), or run the program on an instance.

- **Check program:** compiles offline first (types, members, tags, addresses; errors go to Problems and nothing runs), then what loads, the OB order, and one cycle.
- **LAD blocks:** every LAD/FBD block of the folder; a click opens its ladder view.
- **Run all tests,** or ▶ on one script (`tests/*.txt`, `*_test.txt`, `*.plctest` in that folder; the same `set / expect / wait` scripts the bridge runs on PLCSIM). They run in simulated time, so a 10 s script takes milliseconds. A failing step is marked on its line.
**Instances** (under **Runners**): one row per PLC (`tia-source/<PLC>/`; a folder without it is one PLC). Each runs in real time with its own OPC UA port, from `tiaScl.softplcPort` (4841) upwards, tags named as on PLCSIM. As with a PLC, it runs what was downloaded to it, not the files you are editing:

| Button on the row | What it does |
|---|---|
| Start | Powers the instance, or takes it from STOP to RUN with its values kept. The first time it deploys and downloads first |
| STOP | The program no longer runs, outputs are off, values can still be read |
| Restart | Off and on with the downloaded program: every value starts afresh |
| Deploy | Compiles the PLC's folder and keeps a snapshot (in `.softplc/`, not for git) |
| Download | Gives the instance the deployed snapshot, and restarts it if it runs |
| Shut Down Instance (right-click) | Ends it |

The row says `files changed` or `deployed, not downloaded` when the instance is behind. Monitoring in an editor uses the instance of that file's PLC.

A pass here is a first check. The TIA compile and PLCSIM are still the checks before a real PLC.

## Monitor: watch tables and trends from softplc or a PLC

**Monitor** in the softplc section, or **TIA SCL: Open Monitor**.

**Top bar:** the connection status (green, amber while connecting, red), the data source, **Scan**, **Connect** / **Disconnect**, **Load…** and **Save…**.

| Data source URL | Reads from | Writing |
|---|---|---|
| `opc.tcp://127.0.0.1:4841` | softplc (start it first) | yes |
| `opc.tcp://<PLC address>:4840` | a PLC or PLCSIM's OPC UA server, reached from this machine | no |
| `bridge:<PLC address>` | the same PLC, read through the bridge | no |

- **Scan** looks for OPC UA servers (ports 4840 to 4842) on this machine, the chosen PLC, running PLCSIM instances and the host typed in the URL. It does not sweep the network.
- **Variables** (left): everything the OPC UA server offers, grouped by data block. Search, tick, then **→ Watch table** or **→ Trend** (the trend that is shown). Through the bridge the list is the softplc folder's variables only; other names can be typed.
- **Layout:** watch tables above, trends below, each with its own tabs, so both are seen at once; drag the bar between them.
- **Display formats** depend on the data type: `Real`/`LReal`, `DEC`, `DEC unsigned`, `HEX`, `BIN`, `OCT`, `Char`, `Time`, `Scientific`. On a 32-bit or 64-bit integer, `Real` or `LReal` reads its bits as a floating point number.
- **Modify value** is checked against the type before writing (`66.4` is not an `Int`; `16#FF`, `T#1s500ms` and `TRUE` are accepted), and what is wrong is said on that row.
- **Watch tables:** several, each with name, address (tags of the softplc folder), data type, display format, monitor value, modify value, comment. Type a new name in the empty last line. Enter in **Modify value** writes it; **Modify selected now** writes every ticked line.
- **Trends:** several Plotly charts, one shown at a time, each with any number of variables (**add variable**, ✕ to remove), over 30 s to 15 min. **Pause** freezes the charts while values keep arriving.
- **Config:** data source, watch tables and trends are kept with the workspace. **Save…** writes them to a `.monitor.json` file (by default in `monitor/` of the softplc folder), **Load…** brings one back and connects.
- A PLC needs its OPC UA server on (**Enable OPC UA server**). S7 PUT/GET isn't used here.
- To write to a PLC, use the project viewer's watch table below: there a person confirms.
- It needs the `asyncua` package in the Python the extension runs: `python -m pip install asyncua` (Windows; `python3` elsewhere). The same is needed to **Start softplc**.
- Plotly is shipped in `vendor/` (plotly.js-basic-dist-min 4.4.0, MIT), so the page needs no internet.

## Tags, watch table and trends

They are pages of the project viewer: open them from **TIA Project** in the side bar, or from the
viewer's top bar. **PLC tags** lists every tag, to filter, watch, or open its table and edit it.
**Watch table** and **Trends** have a page each; **Online & monitor** shows both together.

## Online

| Section | What it does |
|---|---|
| **Online** | scan for devices, pick the target PLC, download, upload, start / stop / restart |

- **Download** compiles the saved project and replaces what the PLC runs; it asks first. The address
  used is the one configured in the project.
- **Upload** reads the station into a *new* project in a folder you choose. The PLC is only read.
- **Start / stop / restart** work on **PLCSIM Advanced instances only**, not on a real PLC.
- **Watch and modify** need PUT/GET enabled on the CPU and reach tags and data blocks with standard
  (non-optimized) access.

What TIA Portal does that this does not: [TIA workflow coverage](../workbench/docs/tia-coverage.md).

## The folder is the source

Keep the folder in git; a TIA project is made from it.

    tia-project.json        the PLC: type, name, IP, modules, changed settings, simulation
    tia-source/<PLC>/       blocks, data types, tag tables
    .tia-sync/, tia-project/   local, ignored by git

- **Import a TIA project into this folder** reads an existing project once: hardware and sources.
- **Make a TIA project from these files** creates a new one in `tia-project/` and works on it from then on.
- A push sends changed blocks, types and **tag tables**, and **deletes** in TIA what you deleted here (it asks).
- Backups: one is reused for 30 minutes unless something else saved the project; a failed save leaves
  none; five per project are kept.

Not held in the files: LAD/FBD/GRAPH and protected blocks, block folders when a project is made,
HMI devices, technology objects, watch tables, more than one PLC.

## One chain: your files -> TIA project -> PLC

**Deploy to PLC** (top of the side bar, and the rocket button) pushes your changed files into the
project, downloads the changes to the PLC and compares again. It asks once, before the PLC is touched;
the project is saved (after a backup) by then. It stops if the TIA project holds changes your files do
not have, or if the PLC cannot be compared. Its row shows where the chain stands: files to push, PLC
differs, or in sync.

**Compare** is one table: each object with *your file*, the *TIA project* and the *PLC*. TIA says only
whether an object differs from the PLC, not how.

**Compare PLC \u2194 project** (side bar, and the first button of TIA Source) lists the objects that differ,
and lets you pick a side: *Download* the project to the PLC, or *Upload* the PLC into a new project
(`<project folder>_from_plc`) that you then work on. Once they agree it goes on to your files.

Push, compile, check, download, upload and Deploy report on a **TIA Result** page: the steps while they
run, then every error and warning (click one with a file to go there) and everything TIA said.

**Scan accessible devices** opens a page: choose the interface, scan, press *Connect* on a device.

The PLC can be compared only at the address the project holds for it: TIA ignores any other.

## Going online needs the same version

**Connect** first compares: the files under TIA Source are pushed to the project, and TIA compares the
project with the program in the PLC at the address typed. Only when both match does the viewer go
online. The top bar shows the result; click it to check again. The first check takes about a minute
while TIA Portal starts, later ones about a second. It compares the PLC program, not the hardware
configuration, and is made when connecting: a change made in TIA Portal or a download from elsewhere
is noticed at the next connect.

## Tag conflicts

The tag editor marks names used twice (not case-sensitive, also across tables and block names) and
addresses that share memory, while you type. **Save** offers to overwrite where that is possible: a
later row replaces an earlier one of the same name, and a shared address is kept.

## Offline checks

Open files are checked as you type. **Check all files** (under TIA Project, or
`python -m sclang.audit <folder>` from `workbench/python/`) checks every source in the folder without TIA, and
also what only shows across files.

Beyond names and types:

| Check | Where | TIA V21 itself |
|---|---|---|
| constant array index outside the bounds (error) | as you type | refuses it |
| `FOR` loop that runs past an array's bounds | as you type | compiles it |
| temporary read before anything writes it | as you type | compiles it |
| unused temporary, constant, input or in-out | as you type | — |
| tags sharing memory (`%MW10` and `%M11.0`) | Check all files | accepts it |

They stay quiet where they cannot be sure: a guarded loop, a temporary passed to a call, a block with a
statement that could not be read. Deliberate overlays (a word and its bits) are reported too.

Names, as measured with TIA V21:

- a tag or local named like a type or an instruction (`Counter`, `Int`, `Max`, `MOVE`) only works as
  `"Counter"` or `#Max`;
- reserved words (`Name`, `Type`, `Timer`, `Version`, …) are refused as variable names without quotes;
- `DTL`, `R_TRIG`, `IEC_TIMER` and `IEC_COUNTER` are refused as tag names;
- names are not case-sensitive: two blocks or tags of one PLC cannot differ by case only.

## Compare, then pull or push

**Compare** (and Pull and Push, which open it first) lists every object against the TIA project:
*changed here*, *changed in TIA*, *changed on both sides*, *only here*, *only in TIA*. Click a row for
the two versions side by side, then press **Pull from TIA** or **Push checked to TIA**. It compares
with the project, not with what the PLC runs. Changed files are highlighted under TIA Source.

## Pull and push

Open a folder and pull. Blocks (SCL, STL, data blocks), data types and tag tables arrive under
`tia-source/<PLC>/`. **Push** shows each difference, asks, backs the project up, and saves only if the
result compiles.

- Pull never overwrites a file you changed and never deletes one. Changed on both sides: your file
  stays and the two are opened side by side. Copy over what you want, then run **TIA SCL: Resolve Sync
  Conflict…**. Push refuses such a file unless you choose **Overwrite TIA**.
- Not pushed: tag tables, and deleted files (delete the block in TIA). LAD, FBD, GRAPH and protected
  blocks are not pulled.
- Keep `.tia-sync/` with the folder: without it, pull and push cannot tell who changed what.
- A project that is open in the TIA Portal window cannot be opened a second time.
- Folders pulled with version 0.3 used `plc/`: pull again.

## Where TIA Portal runs: on this machine, or through the bridge

The extension and the editor can run on the Windows PC with TIA Portal, or on another machine (Linux or macOS, locally or over SSH). The machine setting **`tiaScl.bridge`** decides:

| `tiaScl.bridge` | TIA Portal, PLCSIM, network scan | Projects |
|---|---|---|
| empty | on this machine (Windows) | local `.ap21` files |
| `https://tia-pc.example.com` | on the bridge's PC, through Cloudflare | paths on that PC, listed by the bridge |
| `http://127.0.0.1:8765` | the same, from an editor on the PC itself | as above |

The **Bridge** section at the top of the side bar shows which applies; click its first row to change it. With a bridge set, it also shows, asked every 10 seconds:

| Row | Green | Red | Yellow |
|---|---|---|---|
| **Token** | stored and accepted | not set, or refused by the bridge | stored, but the bridge can't be asked |
| **Connection** | the bridge answers | it doesn't (not running, tunnel down) | still checking |

Click **Token** to log in, **Connection** to check. Or run these from the command palette:
- **TIA SCL: Set Bridge URL…:** empty means TIA Portal on this machine. A window reload applies the change.
- **TIA SCL: Log In to Bridge…:** opens a terminal running `python -m bridge login <url>`, closing the one an earlier click opened (so don't start the bridge in it). The secrets are typed there, not in the editor, and kept in a credentials file ([where](#log-in-to-the-bridge-the-token)).
- **TIA SCL: Check Bridge Connection:** a message says whether the bridge answers and takes the token. `python -m bridge check <url>` in a terminal says more, about Cloudflare Access and the tunnel.

Through the bridge, every button works on the PC:

| Feature | How it works through the bridge |
|---|---|
| Compile, Check file with TIA, Pull, Push, Compare | the files go back and forth by themselves; LAD/FBD blocks come and go as SimaticML (`tia-source/<PLC>/blocks/*.xml`), pushed after the code they call, and read by the offline checker |
| Download, Deploy | PLCSIM goes ahead; a real PLC waits until a person confirms in the window at the PC |
| Start / Stop / Restart CPU | PLCSIM Advanced on the PC |
| Scan accessible devices | the PC's adapters |
| Upload from PLC | makes the project on the PC (`uploads\` in the bridge's work folder) |
| Make a TIA project from these files | makes the project on the PC (`builds\`) |
| Select project, Import a TIA project | pick from the projects under the bridge's folders, or type a path on the PC |
| PLC tags, Watch table, Trends | each variable goes the way it can: **S7** where it has an absolute address (tags in %I/%Q/%M, DBs without optimized access; needs PUT/GET), **OPC UA by symbol** for members of optimized DBs, and for all of them when the PLC refuses S7 |

**The sidebar, through the bridge:**
- **PLC Status:** RUN or STOP, read every few seconds without disturbing anything; whether the target is a simulator or a real PLC; the bridge; how confirmations work; the last download.
- **Projects on TIA PC:** the projects under the bridge's folders. A click opens one, and the current one is marked.
- **Confirmations:** when a download or write to a real PLC waits for a person, and the bridge allows answers from the editor (`-RemoteApproval totp` or `open`), the extension shows the same details as the PC's window, in a modal dialog. In `totp` mode, Allow then asks for the 6-digit code from your authenticator app.

**PLC settings in the project** (TIA Project section):
- **Enable PUT/GET** and **Enable OPC UA server:** one click each, after a dialog that says what it means. PUT/GET lets anyone on the network read and write the PLC over S7 without a login. OPC UA also chooses the runtime licence the hardware compile asks for.
- **Pull project settings:** writes every writable setting of the PLC's station to `hardware/<station>.json`.
- **Push project settings:** applies only what you changed there.

All of these change the **project**:
1. a backup of the saved project;
2. the settings;
3. a hardware compile;
4. a save, only without errors (otherwise the changes are dropped).

The PLC uses the new settings after a hardware download, which the extension offers next, with the usual confirmation.

The editor's processes share one bridge lease, so they don't block each other. The lease is stored beside the credentials and taken again when it expires.

**First seen working,** on 2026-12-27: Antigravity IDE 2.0.3 over SSH on Linux. The language server (findings, definition, hover, outline) works there. The TIA commands still need TIA Portal on the same machine, until the extension can use the HTTP bridge.

## Run it without installing

It then shows only in the new window that opens. No build and no `npm install`. From the `openness` folder, with a copy of the tools ready
(`bin\Release\net48\tia.exe` built, `.venv` or `python` on the path):

```powershell
& "$env:LOCALAPPDATA\Programs\AX Code\bin\axcode.cmd" --extensionDevelopmentPath="$PWD\vscode" <folder with your .scl files>
```

```powershell
& "$env:LOCALAPPDATA\Programs\Antigravity IDE\bin\antigravity-ide.cmd" --extensionDevelopmentPath="$PWD\vscode" <folder with your .scl files>
```

The first TIA command asks for the project (`.ap21`); **TIA SCL: Select TIA Project…** changes it.
Settings: `tiaScl.project`, `tiaScl.device`, and, machine-wide only, `tiaScl.toolsPath` and
`tiaScl.python`.

It stays off in an untrusted folder, and a workspace cannot choose the programs it runs.

## What go to definition follows

Variables, members of structures, data blocks and instances, block and data type names, call
parameters and tags. Open the folder that holds the exported sources and tag tables: it looks only
there. Standard instructions such as `TON` or `SIN` have no source to jump to.

## Test

`test/run.js` runs inside the editor on a folder that holds a `probe.scl` with an undeclared
`#nothing`:

```powershell
& "<editor>.exe" --user-data-dir=<temp> --extensions-dir=<temp> --disable-workspace-trust --extensionDevelopmentPath="$PWD\vscode" --extensionTestsPath="$PWD\vscode\test\run.js" <folder>
```

`SCL_TEST_PROJECT` (a copy of a project) adds the TIA commands, `SCL_TEST_REPORT` names a file for
the result.
