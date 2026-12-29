# PLC Proof for VS Code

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

Only when `tiaScl.bridge` is set ([which to use](#where-tia-portal-runs-on-this-machine-or-through-the-bridge)); with it empty, no login is needed. Log in once for each bridge URL, on the machine where the editor's extension runs.

1. **Set the URL:** **PLC Proof: Set Bridge URL…**, for example `http://localhost:8765` on the TIA PC itself.
2. **Add yourself as a user,** once, on the TIA PC, from the repository root. It asks for a password of at least 10 characters; the bridge needs no restart:

   ```powershell
   .\scripts\bridge-user.ps1 add anna engineer
   ```

3. **Log in:** without a project folder open, click **Log In to the Bridge** on the side bar's start page. With one, click the **Login** row under **TIA PC** in the **TIA Portal** stage of the side bar, choose **User name and password**, and type both. The password is not stored: this machine keeps a login, which ends after 30 days without use, with a new password, or when you log out (the same row).

**Behind Cloudflare Access,** log in with the token once first: its two secrets are asked for there.

**With the bridge's token instead** (for programs, or without users): `build-windows.ps1` showed it once. On the TIA PC, this copies it to the clipboard:

```powershell
Get-Content $env:LOCALAPPDATA\plc-coding\bridge.token | Set-Clipboard
```

Click **Login**, choose **Bridge token…**, and paste it in the terminal (the input stays hidden; right-click if Ctrl+V does nothing). At the two **CF Access** prompts press Enter, unless the bridge is behind Cloudflare Access.

The same from a terminal, in `workbench/python` (`py` on Windows, `python3` elsewhere):

```
python -m bridge login  http://localhost:8765 --user anna     # asks for the password
python -m bridge logout http://localhost:8765
python -m bridge login  http://localhost:8765                 # the token: store or replace the secrets
python -m bridge check  http://localhost:8765                 # test them, and see who has the turn
python -m bridge forget http://localhost:8765                 # remove them
```

| Where the token is | |
|---|---|
| On the TIA PC, the bridge's own | `%LOCALAPPDATA%\plc-coding\bridge.token` |
| Stored by the login, Windows | `%APPDATA%\plc-coding\credentials.json` |
| Stored by the login, Linux and macOS | `~/.config/plc-coding/credentials.json` (mode 600) |
| Instead of the file | the environment variable `PLC_BRIDGE_TOKEN` (it wins over the file) |

- `localhost` and `127.0.0.1` count as two bridges: log in with the URL the setting has.
- **Who may log in,** on the TIA PC: `.\scripts\bridge-user.ps1 list`, `… role <name> <role>`, `… add <name>` again for a new password, `… remove <name>`. A new role counts from the next request on; a new password or a removal ends that user's logins. After 5 wrong passwords the bridge refuses that name for 30 s, then longer each time.
- **A new token** (the old one stops working when the bridge restarts): `.\workbench\build-windows.ps1 -SkipTests -RotateToken`, restart the bridge, log in again.
- Keep the token out of the repository, chats and shared shell histories.

### Who may do what

The bridge checks this for every request, whatever the editor, a script or an AI assistant sends:

| | viewer | engineer | commissioner |
|---|---|---|---|
| Read projects, sources, simulators, a PLC's state and values; pull; compare files | yes | yes | yes |
| Change, compile, save, back up or make TIA projects; upload from a PLC; compare with a PLC | no | yes | yes |
| Load and write simulators (PLCSIM), start and stop them; scan a simulator's network | no | yes | yes |
| Load and write **real** PLCs; scan a real network | no | no | yes |
| Confirm from the editor, where the bridge allows that | no | for simulators | yes |
| See the activity log | no | yes | yes |

- A role is what a user may ask for. The confirmation by a person comes after it and stays as it is; the window on the TIA PC now says who asks.
- **The bridge's token** names no person and has the role commissioner, so that existing scripts go on. To make everybody who changes something log in, start the bridge with `-TokenRole viewer`.
- Whoever sits at the TIA PC with that Windows account can change the users and the log's files: the roles are for what comes over the bridge.

### Who did what

Click **Activity** under **TIA PC** (or **PLC Proof: Show Bridge Activity**, or `python -m bridge activity <url>`). The bridge logs each login, each change with its result, each confirmation and by whom, each refusal, and which projects were read. A file that was sent is logged as its SHA-256; passwords, tokens and codes are not logged. What cannot be logged is not done.

**Checking the log:** each entry carries the SHA-256 of the one before, so a changed or removed entry shows. This machine also keeps the last entry it saw, and looks for it the next time: a log that was cut or written anew on the TIA PC shows here, from the first look on. On the TIA PC, in `workbench\python`: `py -m bridge.activity verify`. The files are `%LOCALAPPDATA%\plc-coding\activity\activity-<month>.jsonl`; they are not deleted by themselves.

## What it does

| | Needs TIA Portal |
|---|---|
| SCL colouring, brackets and comments | no |
| Go to definition (Ctrl+click or F12), hover, file outline | no |
| Completion, parameter hints and code snippets for SCL, UDT and DB files | no |
| **PLC Proof** side bar: blocks, data types and tags of the open folder | no |
| **PLC Proof: Verify on This Machine**: check, tests, sanitizer | no |
| Findings while you type (`sclang`, in Problems) | no |
| **PLC Proof: Check File with TIA Portal** | yes: imports the file into the project and compiles |
| **PLC Proof: Compile TIA Project** | yes: compiles the project as it is |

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

One tree, in the order the work goes. Each stage says on its header where it stands, also when it is closed.

| Stage | What you do there | Its header shows |
|---|---|---|
| **1. Project** | set up the project file; edit the sources and **monitor** each PLC: one node per PLC; shared libraries; the PLC Proof library | how many PLCs |
| **2. Verify with PLC Proof** | check, test, simulate and profile on this machine, without TIA Portal or a PLC | not run, passed, failed, files changed since |
| **3. TIA Portal** | connect, choose the project, compare and sync, compile, project viewer | not connected, no project, files to push |
| **4. PLC** | choose the target, deploy, compare, upload, scan; start / STOP / restart (PLCSIM) | RUN or STOP, and the address |

**Verify** (the button on the stage and at the top) checks every source file, lets each PLC's program run one cycle, then runs the test scripts. It stops at the first step that fails. When a source changes afterwards, the result is marked `files changed since`.

**Working folder:** the first row. It is the folder open in the editor, unless you choose another; everything works on it. Right-click it for the **source folder** (`tia-source` unless changed): changing it **moves** an existing folder with its pull record.

**A PLC's node** (Project) is where you say which sources go to which PLC. Its first row is **Monitor**: this PLC's watch tables and trends, with its ladder blocks below. A right-click has Deploy, **Download to device** (software changes, all software, hardware and software, or a **First load** that erases a new or empty PLC before it loads everything), Pull, Compile, settings, PUT/GET, OPC UA and **Set as Online Target**. Every download asks first.

**Less used:** import or make a TIA project, release TIA Portal, the bridge's address and login are in the "…" menu at the top.

**Only the TIA source and the library are pushed.** Another `.scl` file is first sent to the TIA source (right-click it in the Explorer); if the block there differs you compare and merge, or overwrite.

**Monitoring** is per PLC: its Monitor page, its SCL files and its ladder blocks all read the same source, its simulation or the PLC through the bridge. Switching one switches them all.

## The assistant (AI)

**Ask the Assistant** (the speech bubble at the top of the side bar) opens a chat that can read the project, check, test, simulate and profile it, and propose changes. It is at the right in VS Code 1.106 or newer, otherwise in the Explorer. It is laid out like the editor's own chat: Enter sends, Shift+Enter starts a new line, the up arrow brings back what you asked before, and each line about a tool opens to show what it said. The first time, press **Set up an AI…**: the settings open in the side bar itself, and you add one or more of these:

| | What it needs |
|---|---|
| **OpenAI, Anthropic, Google Gemini, OpenRouter, DeepSeek, Mistral** | your API key there; use is billed by them |
| **Ollama, LM Studio** | the program running with a model that can call tools, on the computer the extension runs on (with a remote window, the remote one) |
| **Another address** | any server that takes OpenAI chat completions with tools |
| **Claude Code** | its program (its own extension brings it, or set `tiaScl.claudePath`) and your Claude login |
| **Kilo Code** | an open-source extension by another publisher, with its own side bar |

- **Several providers:** the gear at the top of the chat opens **AI settings**. Add as many as you like, one key for each address; each is asked for its models before it is saved, so a wrong key shows at once (with a server that gives its list to anyone, only at the first message). There you also replace a key, check again or remove a provider with its key.
- **Switch:** click the model at the bottom left of the message box. One list holds the models of every provider and of Claude Code; type to search it, or type the name of a model that a server does not list. Another AI starts without knowing what was said before, and the chat says so; another model of Claude Code goes on with the conversation.
- **The key** is kept in the editor's secret storage, not in the settings, and sent only to that provider's address. The page never gets a saved key back.
- **Connection refused in a remote window:** the editor hands on the proxy of the computer you sit at. If that is `127.0.0.1:…` and nothing answers there on the remote computer, the bridge, the providers and Claude Code in this chat go without it, and the **PLC Proof** output says so. For other extensions, set `"http.useLocalProxyConfiguration": false` in the remote settings.
- **Context:** the open file or selection goes along unless you click its chip in the message box; **Add Context…** points the assistant to more files; it finds and reads the rest itself.
- **Changes to files** are shown and wait for **Allow** or **Decline**. **Allow all in this chat** covers plain project files. With an API, dot folders and `.env` files can't be read or changed at all.
- **What it can't do:** push to TIA Portal, load or write to a PLC, run shell commands, open web pages. Compiling in TIA Portal asks first. It can open the comparison page; the push is yours.
- **Kilo Code:** the button installs it (after asking; about 140 MB) and writes `.kilo/kilo.jsonc` into the open folder: our tools and an agent **plc** with the limits. In its chat, choose a provider and that agent. Settings already in the file stay; a file with comments is left alone. It holds paths of your computer: keep it out of version control. Turning on Kilo's auto-approve, or using another agent, is your decision and removes the questions.
- **Claude Code:** **Log In** opens a terminal; if it asks for a code, open its link, log in and paste the code there. `tiaScl.aiModel` chooses the model.
- **Your data:** the request and the files it reads go to the AI provider you chose.
- **Another AI program:** **PLC Proof: Copy the MCP Configuration** gives the entry for its MCP settings. It gets the same tools while this editor is open; its limits on files and shell are its own. `tiaScl.mcpServer` switches this off.

The workflow, the three decisions that stay with you and how strong each limit is: [report](../docs/reports/ai_coding_workflow_and_permission_boundary.md).

## A TIA project with several PLCs

**Import a TIA project** reads every PLC: each gets `tia-source/<PLC>/`, its hardware and commissioning files, and an entry under `plcs` in `tia-project.json`; `plc-project.json` is written beside it. **Make a TIA project from these files** builds them all into one project and compiles each. A folder with one PLC keeps the format it had.

Deploy, Download, Compile, Compare, Pull and the settings work on one PLC at a time: use its node under **Project**. Run from the Command Palette they ask which PLC; nothing picks one for you. The setting `tiaScl.device` holds the current one.

Not covered: HMI devices, device groups, PLC-to-PLC connections and subnets are not rebuilt, and Deploy and Download have not been tried with several PLCs.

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

## The project file: PLCs and shared libraries

`plc-project.json`, kept in git, says which subfolder holds the source code of which PLC, and which library folders they share:

```json
{
  "version": 1,
  "sourceFolder": ".",
  "libraries": ["../shared/pumps", "library:tcpstd"],
  "plcs": [
    {"name": "PLC_1", "folder": "PLC_1", "bridge": {"address": "192.168.0.1"}},
    {"name": "PLC_2", "folder": "PLC_2", "libraries": ["library:mqtt"]}
  ]
}
```

**Set up the project file…** in the Project stage writes it: it looks at the folders and proposes the PLCs; no file is moved. Example: [`examples/two-plcs`](../examples/two-plcs/README.md).

- **`sourceFolder`**: the folder with the PLC folders, `tia-source` when left out, `.` when they lie beside the file. A folder that is one PLC has `"folder": "."`.
- **`libraries`**: at the top for every PLC, inside a PLC for that one. A path from the project folder, or `library:<name>` for a library that comes with PLC Proof. **+** on **Shared libraries**, on a PLC (right-click) or on a folder of the PLC Proof library adds one.
- **A library's files stay where they are.** They are checked, completed, simulated, compared and pushed as part of each PLC that lists them. All blocks of the folder go along, used or not. A pull never writes them: a library block that was changed in TIA is reported as a conflict.
- **One block per file** in a library that is pushed; its LAD blocks and tag tables lie in subfolders `blocks/` and `tags/`.
- A block that a PLC and its library both have is an error: keep one. **Send to TIA Source** makes a copy instead of sharing; do one or the other.
- **To swap a PLC's own copy for a library**: delete the PLC's files of those blocks, add the library, push. TIA replaces the blocks in place and keeps their numbers. The other way round works the same.
- Taken off the list, a library's blocks are deleted from the TIA project with the next push, which asks first.

Each PLC is on its own: both may have a `Main` or a `Motor_DB`. The buttons on its row:

| Button | What it does, for this PLC only |
|---|---|
| Verify | check, then its tests: scripts in its folder or in `tests/<PLC>/` |
| Compile | in TIA Portal; nothing is saved |
| Compare | its files with the TIA project |
| Deploy | push, then download; you confirm before the PLC is touched |

Right-click for the kinds of download, its address, its settings, its libraries. Compiling and comparing need no address; downloading asks for one that is missing. **Push** takes one PLC's changes at a time, and the simulation runs one instance per PLC.

## Monitoring in the editor

As TIA's monitor on/off, in both editors. It never writes.

**Which PLC:** the one whose subfolder the file lies in, as `plc-project.json` says. **From where** is chosen for each PLC and remembered:

- **Simulation:** that PLC's instance in PLC Proof.
- **Bridge:** the PLC or PLCSIM at that PLC's address, read through the bridge. The address is `"bridge": {"address": "192.168.0.1"}` of that PLC in the project file; a missing one is asked for and kept there. With one PLC and no address, the online target is used. The CPU needs its OPC UA server on.

The first time you monitor a PLC that has an address, you are asked. Change it with the switch at the top of the ladder view or of the PLC's Monitor page, or with a click on the status bar: all views of that PLC follow. Files of several PLCs can be monitored side by side. A shared library's file belongs to none: you are asked in which PLC.


- **SCL:** the eye button in the editor's title bar (**PLC Proof: Monitor On/Off**). Each line shows the values of what it reads and writes; a line with `IF`, `ELSIF`, `WHILE` or `UNTIL` starts with whether the condition is met.
- **Ladder:** **Show Ladder**, then **Monitor** at the top; **Simulation | Bridge** beside it. Green is power flow, dashed blue is none; a plain line means not known.
- A function block is read through its instance data block; with several, you are asked which.
- The status bar shows the PLC and where its values come from, or why there are none. Click it to change that, or to stop. Closing the file stops it too.

Not as in TIA: the values are those at the end of a cycle (a poll), not at the moment the line runs. Temporary variables, a function's parameters and indexes that are not numbers have no value to read. Power after an edge contact or a box output that cannot be read is not known.

## The ladder view

Open a LAD block's `.xml` (under `blocks/`) and press **Show Ladder** in the editor's title bar, or right-click the file in the Explorer. The networks are drawn beside the XML: contacts, coils, OR branches, timers and calls with their parameters.
- **Read only.** Change the block in TIA Portal and pull, or edit the XML.
- **The same parse as the checker** (`sclang/ladder_draw.py` on `sclang/ladder.py`): an element with a finding is drawn in red, and the network lists its findings.
- **Click** an element or a finding to go to its line in the XML.
- Redrawn when the file is saved. FBD networks are shown as text only for now.

## PLC Proof: run, sanitize and profile the program on this machine

**PLC Proof** is the name of the extension and of the engine that runs your program here. The engine's folder, command line and settings are still called [`softplc`](../softplc/README.md). It runs SCL as written, and LAD translated to SCL. No TIA, no PLC. What it adds to a compile: it runs the program, reports runtime mistakes on their line, and shows where the cycle time goes.

**The workflow:**
1. **Folder:** the first row of **Project**, for example `examples/motor`. It holds one project: `.scl`, `.udt`, `.db`, LAD `.xml` blocks and tag tables, in any subfolders.
2. **Edit:** SCL, UDT and DB files as text, tag tables with **PLC Proof: Edit Tag Table**. LAD is edited as XML; the ladder view only shows it. Findings appear in Problems as you type.
3. **Verify**, or its steps one by one, or run the program in a simulation.

- **Check the program:** every file offline first (types, members, tags, addresses; errors go to Problems and nothing runs), then each PLC's program is loaded and runs one cycle.
- **Tests:** ▶ runs them all, a click runs one script (`tests/*.txt`, `*_test.txt`, `*.plctest` in that folder; the same `set / expect / wait` scripts the bridge runs on PLCSIM). They run in simulated time, so a 10 s script takes milliseconds. A failing step is marked on its line.
- **Sanitizer:** a check, a test run and a running instance also report index errors, overflows, cut strings and values nothing wrote, in Problems on the line where they happened (source `PLC Proof sanitizer`). Setting `tiaScl.softplcSanitizer` turns it off for instances.
- **Performance** (the flame, also on a test script): colours each SCL line by its share of the cycle, with how often it ran; blocks, variables and TCP connections go to the output. **PLC Proof: Clear the Heat Map** removes the colours, and so does an edit. The shares count, not the milliseconds: they are this PC's.

**Simulation:** one row per PLC (`tia-source/<PLC>/`; a folder without it is one PLC). Each runs in real time with its own OPC UA port, from `tiaScl.softplcPort` (4841) upwards, tags named as on PLCSIM. As with a PLC, it runs what was downloaded to it, not the files you are editing:

| Button on the row | What it does |
|---|---|
| Start | Powers the instance, or takes it from STOP to RUN with its values kept. The first time it deploys and downloads first |
| STOP | The program no longer runs, outputs are off, values can still be read |
| Restart | Off and on with the downloaded program: every value starts afresh |
| Load Changes (shown when it is behind) | The next two in one step |
| Compile the Files (right-click) | Compiles the PLC's folder and keeps a snapshot (in `.softplc/`, not for git) |
| Download the Compiled Files (right-click) | Gives the instance that snapshot, and restarts it if it runs |
| Shut Down Instance (right-click) | Ends it |

The row says `files changed` or `deployed, not downloaded` when the instance is behind. Monitoring in an editor uses the instance of that file's PLC.

A pass here is a first check. The TIA compile and PLCSIM are still the checks before a real PLC.

## Monitor: a PLC's watch tables and trends

**Monitor** is the first row of each PLC in the **Project** stage (also the graph button on the PLC's row, and **PLC Proof: Monitor: Watch Tables and Trends**). Each PLC has a page of its own; several can be open.

**Top bar:** the connection status (green, amber while connecting, red), the source (**Simulation** or **Bridge**) and its address, **Find** (Bridge only), **Connect** / **Disconnect**, **Load…** and **Save…**.

| Choose | Address | Reads from | Writing |
|---|---|---|---|
| **Simulation** | shown, not typed | this PLC's instance in PLC Proof (start it first) | yes |
| **Bridge** | the PLC's address, kept in `plc-project.json` | the PLC or PLCSIM at that address, read through the bridge | no |

The choice is the one the SCL editors and the ladder view have for this PLC: change it anywhere and all of them follow, the open pages too. An address typed here is written to the project file. A folder that names no PLC uses the online target instead. Without a bridge, the second choice is called **PLC** and reads its OPC UA server directly.

- **Find** lists the PLCSIM instances that run on the bridge's PC; clicking one makes it this PLC's address and connects.
- **Variables** (left): everything the OPC UA server offers, grouped by data block. Search, tick, then **→ Watch table** or **→ Trend** (the trend that is shown). Through the bridge the list is the project folder's variables only; other names can be typed. A name the PLC does not know shows `?` and is asked for again every 15 s; the others go on.
- **Layout:** watch tables above, trends below, each with its own tabs, so both are seen at once; drag the bar between them.
- **Display formats** depend on the data type: `Real`/`LReal`, `DEC`, `DEC unsigned`, `HEX`, `BIN`, `OCT`, `Char`, `Time`, `Scientific`. On a 32-bit or 64-bit integer, `Real` or `LReal` reads its bits as a floating point number.
- **Modify value** is checked against the type before writing (`66.4` is not an `Int`; `16#FF`, `T#1s500ms` and `TRUE` are accepted), and what is wrong is said on that row.
- **Watch tables:** several, each with name, address (tags of the project folder), data type, display format, monitor value, modify value, comment. Type a new name in the empty last line. Enter in **Modify value** writes it; **Modify selected now** writes every ticked line.
- **Trends:** several Plotly charts, one shown at a time, each with any number of variables (**add variable**, ✕ to remove), over 30 s to 15 min. **Pause** freezes the charts while values keep arriving.
- **Kept with the PLC:** watch tables and trends are saved as you change them, in the PLC's own folder: `monitor/watch.monitor.json`. Commit it to share them. **Save…** writes a copy, **Load…** replaces them with another file's. The source isn't in the file: it is your choice, in your workspace. What the single monitor of version 0.44 and earlier held goes to the first PLC whose page you open.
- A PLC needs its OPC UA server on (**Enable OPC UA server**). S7 PUT/GET isn't used here.
- **A PLC has only a few OPC UA sessions.** Each open Monitor page takes one, and so do the editors of a PLC together; closing or switching gives it back. If the PLC says none is free, close other clients.
- To write to a PLC, use the project viewer's watch table below: there a person confirms.
- It needs the `asyncua` package in the Python the extension runs: `python -m pip install asyncua` (Windows; `python3` elsewhere). The same is needed to start a simulation.
- Plotly is shipped in `vendor/` (plotly.js-basic-dist-min 4.4.0, MIT), so the page needs no internet.

## Tags, watch table and trends

Tag tables are the files under each PLC's **PLC tags** node. A PLC's own watch tables and trends are on its **Monitor** row. The project viewer (**Open project viewer**) has its own tag, watch and trend pages.

## Online

| Section | What it does |
|---|---|
| **PLC** (side bar) | scan for devices, pick the target PLC, deploy, compare, upload, start / stop / restart |

- **Download** compiles the saved project and replaces what the PLC runs; it asks first. TIA
  sends it to the address in the project, so nothing is sent when that is not the PLC you chose.
- **First load** is for a new or empty PLC, which TIA wants to clear first: it deletes everything on the PLC,
  then loads hardware and software. An unknown certificate is asked about separately.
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

**Deploy** (the rocket on a PLC's node) pushes your changed files into the
project, downloads the changes to the PLC and compares again. It asks once, before the PLC is touched;
the project is saved (after a backup) by then. It stops if the TIA project holds changes your files do
not have, or if the PLC cannot be compared. Its row shows where the chain stands: files to push, PLC
differs, or in sync.

**Compare** is one table: each object with *your file*, the *TIA project* and the *PLC*. TIA says only
whether an object differs from the PLC, not how.

**Compare PLC \u2194 project** (side bar, and a button on the PLC's node) lists the objects that differ,
and lets you pick a side: *Download* the project to the PLC, or *Upload* the PLC into a new project
(`<project folder>_from_plc`) that you then work on. Once they agree it goes on to your files.

Push, compile, check, download, upload and Deploy report on a **TIA Result** page: the steps while they
run, then every error and warning (click one with a file to go there) and everything TIA said.

**Scan accessible devices** opens a page: choose the interface, scan, press *Connect* on a device.

The PLC can be compared only at the address the project holds for it: TIA ignores any other.

## Going online needs the same version

**Connect** first compares: the files under the PLC's node in **Project** are pushed to the project, and TIA compares the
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

Open files are checked as you type. **Check the program** (under **Verify**, or
`python -m sclang.audit <folder>` from `workbench/python/`) checks every source in the folder without TIA, and
also what only shows across files.

Beyond names and types:

| Check | Where | TIA V21 itself |
|---|---|---|
| constant array index outside the bounds (error) | as you type | refuses it |
| `FOR` loop that runs past an array's bounds, also with `#i + 1` or a constant as limit | as you type | compiles it |
| index a condition lets through (`IF #n <= 10 THEN #a[#n]` with 0..9), or just set to a value outside | as you type | compiles it |
| temporary read before anything writes it | as you type | compiles it |
| unused temporary, constant, input or in-out | as you type | — |
| tags sharing memory (`%MW10` and `%M11.0`) | Check the program | accepts it |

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
with the project, not with what the PLC runs. Changed files are highlighted under the PLC's node in **Project**.

## Pull and push

Open a folder and pull. Blocks (SCL, STL, data blocks), data types and tag tables arrive under
`tia-source/<PLC>/`. **Push** shows each difference, asks, backs the project up, and saves only if the
result compiles.

- Pull never overwrites a file you changed and never deletes one. Changed on both sides: your file
  stays and the two are opened side by side. Copy over what you want, then run **PLC Proof: Resolve Sync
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

The **TIA PC** row of the **TIA Portal** stage shows which applies; open it and click its first row to change it. With a bridge set, it also shows, asked every 10 seconds:

| Row | Green | Red | Yellow |
|---|---|---|---|
| **Login** | who is logged in and the role, or "with the bridge's token" | not logged in, or refused by the bridge | stored, but the bridge can't be asked |
| **Connection** | the bridge answers | it doesn't (not running, tunnel down) | still checking |
| **TIA turn** | | | another program has it |

**TIA turn** says who has the turn at TIA Portal, which serves one program at a time: *free*, *this window*, or the program, such as `PLC Proof 0.46.0 #3fa1c2 on TIA-PC (bridge-test), user anna` or `python plcc push #81b0aa on LAPTOP`. The number after `#` is one editor window, or one run of a Python program. While another has it, the **TIA PC** row says "in use by …"; compile, push and the like then fail with the same words. The projects, the simulators, the network scan and the PLC's state and values can still be read.

**When the turn is free again:**
- **A job in the editor** keeps the project open for the next one, and gives the turn back after 3 minutes without a job (`TIA_IDLE_SECONDS`), when the window closes, or at once with **Release TIA Portal** in the "…" menu.
- **A script or a terminal command** gives it back when it ends.
- **Reading values** has nothing to do with TIA Portal: the watch table, the trends and the values in the SCL and ladder editors read over OPC UA through the bridge. They block nobody, and go on while another program compiles or has the turn.
- **Writing a value** (in the TIA project viewer's watch table) doesn't either: it goes over OPC UA or S7. The role, the confirmation by a person and the activity log apply as before. Two who write to the same PLC take turns, value by value or script by script.
- **A program that crashed** loses it after 10 minutes without use (`--idle` of the bridge).

Click **Login** to log in or out, **Connection** or **TIA turn** to check, and to see when an unused turn ends. Or run these from the command palette:
- **PLC Proof: Set Bridge URL…:** empty means TIA Portal on this machine. A window reload applies the change.
- **PLC Proof: Log In to Bridge…:** with a user name and password, or with the token. For the token it opens a terminal running `python -m bridge login <url>`, closing the one an earlier click opened (so don't start the bridge in it). What is kept goes to a credentials file ([where](#log-in-to-the-bridge-the-token)).
- **PLC Proof: Check Bridge Connection:** a message says whether the bridge answers, who is logged in, and who has the turn. `python -m bridge check <url>` in a terminal says more, about Cloudflare Access and the tunnel.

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
- **Online:** RUN or STOP, read every few seconds without disturbing anything; whether the target is a simulator or a real PLC; the last download. **Bridge** says how confirmations work.
- **Projects on TIA PC:** the projects under the bridge's folders. A click opens one, and the current one is marked.
- **Confirmations:** when a download or write to a real PLC waits for a person, and the bridge allows answers from the editor (`-RemoteApproval totp` or `open`), the extension shows the same details as the PC's window, in a modal dialog. In `totp` mode, Allow then asks for the 6-digit code from your authenticator app.

**PLC settings in the project** (right-click the PLC's node, or the project under **TIA Portal**):
- **Enable PUT/GET** and **Enable OPC UA server:** one click each, after a dialog that says what it means. PUT/GET lets anyone on the network read and write the PLC over S7 without a login. OPC UA also chooses the runtime licence the hardware compile asks for.
- **Pull project settings:** writes every writable setting of the PLC's station to `hardware/<station>.json`.
- **Push project settings:** applies only what you changed there.

All of these change the **project**:
1. a backup of the saved project;
2. the settings;
3. a hardware compile;
4. a save, only without errors (otherwise the changes are dropped).

The PLC uses the new settings after a hardware download, which the extension offers next, with the usual confirmation.

The editor's processes, and all windows of one user on one machine, share one bridge lease: their jobs wait for each other instead of failing. The lease is stored beside the credentials, given back when no job needs it, and taken again for the next one.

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

The first TIA command asks for the project (`.ap21`); **PLC Proof: Select TIA Project…** changes it.
Settings: `tiaScl.project`, `tiaScl.device`, and, machine-wide only, `tiaScl.toolsPath` and
`tiaScl.python`.

It stays off in an untrusted folder, and a workspace cannot choose the programs it runs.

## What go to definition follows

Variables, members of structures, data blocks and instances, block and data type names, call
parameters and tags. Open the folder that holds the exported sources and tag tables: it looks only
there. Standard instructions such as `TON` or `SIN` have no source to jump to.

## Test

`test/buttons.js` presses every button of the side bar against a stand-in for the TIA PC (`workbench/python/fake_bridge.py`) and fails on any error; `SCL_TEST_PYTHON` names a Python with asyncua.

`node test/api.js` checks the conversation with each kind of API and the file tools; `test/apichat.js` the same in the editor. The providers are stand-ins (`test/fake-ai.js`).

`node test/kilo.js` checks the rules written for Kilo Code (Kilo itself is not run). `test/assistant.js` drives the chat with the real Claude Code (`SCL_TEST_CLAUDE`) and a stand-in for its API.

`test/workflow.js` (the stages and **Verify**) and `test/sanitizer.js` need only an empty folder: no TIA, no PLC.

`test/run.js` runs inside the editor on a folder that holds a `probe.scl` with an undeclared
`#nothing`:

```powershell
& "<editor>.exe" --user-data-dir=<temp> --extensions-dir=<temp> --disable-workspace-trust --extensionDevelopmentPath="$PWD\vscode" --extensionTestsPath="$PWD\vscode\test\run.js" <folder>
```

`SCL_TEST_PROJECT` (a copy of a project) adds the TIA commands, `SCL_TEST_REPORT` names a file for
the result.
