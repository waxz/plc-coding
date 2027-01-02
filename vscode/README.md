# PLC Proof for VS Code

Works in editors built on VS Code; tried in AX Code (1.101) and Antigravity IDE (1.107).

![The side bar, a block with live values from the simulation, and the assistant](https://raw.githubusercontent.com/waxz/plc-coding/main/docs/assets/plc-proof-overview.png)

## Install it

**From a [release](https://github.com/waxz/plc-coding/releases):** take `plc-proof-<version>-linux-x64.vsix` or `-win32-x64.vsix` and run **Extensions: Install from VSIX…**. It has the Python tools inside and needs only Python 3.9 or newer, no repository. In a remote window, take the file for the remote machine.

**From the repository:** the script builds the package and installs it into a VS Code-family editor on the machine. When it finds more than one, it asks which. Run it from the repository root. It needs Python 3.9 or newer; nothing is downloaded, and npm and vsce are not needed.

Ubuntu (and other Linux, macOS):

```bash
python3 scripts/install-extension.py
```

Windows (PowerShell or Command Prompt):

```powershell
py scripts\install-extension.py
```

Then reload the editor window: **Developer: Reload Window**. The options:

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
- **Run it again after changing the extension or the tools.** The package has the Python tools and softplc inside, so the installed extension needs neither this repository nor a setting. `--linked` makes it use this repository's tools instead (for work on them).
- **If it seems to hang:** each step is printed as it starts and logged to `dist/install-extension.log`. On Windows an editor can't replace a version of the extension while processes run from it: close its windows and run the script again.
- **Python libraries:** where the Python the extension runs lacks `asyncua` or `python-snap7`, the script installs them into `~/.plc-proof/venv`, which the extension then uses. `--no-libraries` only says so. On Ubuntu this needs `sudo apt install python3-venv`.
- **To build only:** `python3 scripts/build-extension.py` builds `dist/plc-proof-<version>.vsix` and tries the softplc inside it.
- **By hand,** for any editor: `python3 vscode/package.py` writes `vscode/tia-scl-<version>.vsix`, then `<editor command> --install-extension vscode/tia-scl-<version>.vsix --force`.

## Activation

An extension that was built with a [login server](../login-server/README.md) needs a login before anything works. Type your user name and password in the **User** panel of the side bar; they come from your administrator.

- **Until you log in there is only the User panel.** The other panels and the AI chat are hidden, monitors close, and no confirmation is shown.
- **You can be logged in in one editor at a time.** In a second one you get a warning that says where you are logged in. Choose **Log out** there first. Windows of the same editor on one machine count as one.
- **The license has a last day,** shown in the **User** panel, in yellow for its last 30 days. It works without a connection until then.
- **It is kept encrypted** on this machine, and works in this editor on this machine only. The password is not kept.
- **Not working?** The panel says why. After your administrator changed something, choose **Check again**. If the other machine is lost, the administrator can release your login.

A build without a login server needs none of this, and says **No login needed**.

## The bridge's token

The bridge asks for its token, and for nothing else: it has no user names or passwords. The name in its log and in its confirmations is that of your PLC Proof account ([Activation](#activation)).

Only when `tiaScl.bridge` is set ([which to use](#where-tia-portal-runs-on-this-machine-or-through-the-bridge)); with it empty, no token is needed. Enter it once for each bridge URL, on the machine where the editor's extension runs.

1. **Get the token:** on the TIA PC, start `install.exe` of the bridge package and click **Copy** beside the token. Or copy it to the clipboard with:

   ```powershell
   Get-Content $env:LOCALAPPDATA\plc-coding\bridge.token | Set-Clipboard
   ```

2. **Enter it:** open **TIA PC** in the **TIA Portal** stage of the side bar, and fill in the bridge's address (`http://localhost:8765` on the TIA PC itself) and the token. Without a project folder open, click **Enter the Bridge's Token** on the side bar's start page.

**Behind Cloudflare Access,** fill in the client ID and secret of its service token in the same form. An empty field keeps what is stored. All of it stays on this machine.

The same from a terminal, in `workbench/python` (`py` on Windows, `python3` elsewhere):

```
python -m bridge login  http://localhost:8765                 # store or replace the token and the keys
python -m bridge check  http://localhost:8765                 # test them, and see who has the turn
python -m bridge forget http://localhost:8765                 # remove them
```

| Where the token is | |
|---|---|
| On the TIA PC, the bridge's own | `%LOCALAPPDATA%\plc-coding\bridge.token` |
| Stored for the editor, Windows | `%APPDATA%\plc-coding\credentials.json` |
| Stored for the editor, Linux and macOS | `~/.config/plc-coding/credentials.json` (mode 600) |
| Instead of the file | the environment variable `PLC_BRIDGE_TOKEN` (it wins over the file) |

- **On the TIA PC itself** use the local address, not the tunnel's: it is the faster one. With versions before 0.60, write `127.0.0.1`: at `localhost` Windows waited two seconds for each request.
- `localhost` and `127.0.0.1` count as two bridges: enter the token for the URL the setting has.
- **A new token** (the old one stops working when the bridge restarts): `.\workbench\build-windows.ps1 -SkipTests -RotateToken`, or **New** in `install.exe`; then restart the bridge and enter the new one in every editor.
- Keep the token out of the repository, chats and shared shell histories.

### Who may do what

The bridge's token has one role, for everybody who uses it: commissioner, or what `-TokenRole` says when the bridge starts. The bridge checks it for every request, whatever the editor, a script or an AI assistant sends:

| | viewer | engineer | commissioner |
|---|---|---|---|
| Read projects, sources, simulators, a PLC's state and values; pull; compare files | yes | yes | yes |
| Change, compile, save, back up or make TIA projects; upload from a PLC; compare with a PLC | no | yes | yes |
| Load and write simulators (PLCSIM), start and stop them; scan a simulator's network | no | yes | yes |
| Load and write **real** PLCs; scan a real network | no | no | yes |
| Confirm from the editor, where the bridge allows that | no | for simulators | yes |
| See the activity log | no | yes | yes |

- A role is what may be asked for. The confirmation by a person comes after it and stays as it is; the window on the TIA PC now says who asks.
- The name of your PLC Proof account beside it says who asked. The bridge can't check that name: whoever has the token can do what its role allows.
- Whoever sits at the TIA PC with that Windows account can change the users and the log's files: the roles are for what comes over the bridge.

### Who did what

**Jobs: progress, log and stop.** Click **Jobs** under **TIA PC** (or **PLC Proof: Show Jobs**, or the button on a result page while it works).

- **This window:** each compare, push, compile, download and so on that runs or ran, with its last message, its time and its whole log. A deploy is one row, with its jobs below it.
- **On the bridge:** what TIA Portal is doing for everybody, what waits its turn, and what ended in the last hour. It needs the bridge of this version: update it on the TIA PC and restart it. An older one is named as such, and the rest of the panel works.
- **Stop** ends a job before its next request to TIA Portal; what it had not saved is dropped, and no further step of a deploy begins. While it saves the project or loads a PLC it goes on to its end, because stopping there could leave it half done. A single long step of TIA Portal (a large compile) can't be broken off either: the job ends after it.
- **Cancel** takes a job that waits on the bridge out of its queue, and ends a test script before its next step. Your own jobs; those of others only as a commissioner, after a question.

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

### Changes take effect at once

A data type, tag, FB, FC, OB or DB that is made, changed or deleted counts everywhere about half a second later, with nothing to reopen:

- **Typed, not saved yet:** what is in the editor counts for the other sources, for completion and hints, and for open tag tables. Closing without saving takes it back.
- **On the disk:** the same for files written by a pull, a merge, a new block or data type, or another program, and for whole folders.
- **What follows:** the findings of every file that uses the change, open tag tables (types, sizes, members), the ladder view, the values shown in SCL, and the Monitor's list of variables.
- **What waits:** a simulation runs the program it was started with (its row says when files changed), and TIA and the PLC get your files only when you push or download.

## The side bar

Five panels, each with a colour of its own, in the order the work goes. Each says on its header where it stands, also when it is closed. Under a button you see what it is doing (its steps, what it waits for, how long it has taken) and how it ended, with the reason and what helps when it failed. **Details** opens the result page. Rows work with the mouse and the keyboard; a right-click, or **…** on the row, has the rest.

| Stage | What you do there | Its header shows |
|---|---|---|
| **User** | [activation](#activation): log in and out, until when the license lasts | the user, or "log in" |
| **1. Project** | set up the project file; edit the sources and **monitor** each PLC: one node per PLC; shared libraries; the PLC Proof library | how many PLCs |
| **2. Verify with PLC Proof** | check, test, simulate and profile on this machine, without TIA Portal or a PLC | not run, passed, failed, files changed since |
| **3. TIA Portal** | connect, choose the project, compare and sync, compile, project viewer | not connected, no project, files to push |
| **4. PLC** | choose the target, download and upload software, compile and download the hardware, compare and merge, deploy, scan; start / STOP / restart (PLCSIM) | RUN or STOP, and the address |

**The bar at the top** opens [the assistant](#the-assistant-ai). It is there once you are logged in.

**Verify** (the button on the stage) checks every source file, lets each PLC's program run one cycle, then runs the test scripts. It stops at the first step that fails. When a source changes afterwards, the result is marked `files changed since`.

**Working folder:** the first row. It is the folder open in the editor, unless you choose another; everything works on it. Right-click it for the **source folder** (`tia-source` unless changed): changing it **moves** an existing folder with its pull record.

**A PLC's node** (Project) is where you say which sources go to which PLC. Its first row is **Monitor**: this PLC's watch tables and trends, with its ladder blocks below. A right-click has Deploy, **Download to device** (software changes, all software, hardware and software, or a **First load** that erases a new or empty PLC before it loads everything), Pull, Compile, settings, PUT/GET, an S7 connection, OPC UA and **Set as Online Target**. Every download asks first.

**Make, rename and delete** (right-click a row):

| Row | What its menu has |
|---|---|
| **Tests**, or a PLC under it | **New Test…**, **Create the Test Folder** when it has none (`tests/<PLC>/`), **Delete…** to pick which tests |
| a test | **Rename…**, **Delete…** |
| a source, or a folder of them | **Rename…**, **Delete…** |
| a watch table or trend under **Monitor** | **Rename…**, **Delete…** |

- **Renaming a block or data type** changes its name, its file's name and every use of it in the PLC's sources, tests and monitor; for one of a shared library, in every PLC that uses the library. Comments and texts stay. The next push deletes the old block in the TIA project and adds the new one. An OB's number comes from its name, so another name makes it another OB.
- **Deleting** names the files that still use the block. Files go to the trash, or to `.tia-sync/deleted` on a computer without one, such as the far end of a remote window.
- **The default tag table** can be neither renamed nor deleted, as in TIA. Several blocks in one file: only the file is renamed.

**Several PLCs:** a job for one PLC (compare, pull, compile, settings) asks which one when none is chosen yet, and remembers it.

**When something fails,** it stays in the side bar, under its button, or at the top of the panel when it has none: what failed, why in plain words, what helps (such as **First load…** for an empty simulator, or **Log in to the bridge…**), **Show the log**, and **Dismiss**. The whole error is in the row's tooltip. It goes by itself when the same action works.

**Less used:** import or make a TIA project, release TIA Portal, the bridge's address and login are in the "…" menu at the top.

**Only the TIA source and the library are pushed.** Another `.scl` file is first sent to the TIA source (right-click it in the Explorer); if the block there differs you compare and merge, or overwrite.

**Monitoring** is per PLC: its Monitor page, its SCL files and its ladder blocks all read the same source, its simulation or the PLC through the bridge. Switching one switches them all.

## The assistant (AI)

**Ask the AI Assistant** (the bar at the top of the side bar) opens a chat that can read the project, check, test, simulate and profile it, and propose changes. It is at the right in VS Code 1.106 or newer, otherwise in the Explorer. It is laid out like the editor's own chat: Enter sends, Shift+Enter starts a new line, the up arrow brings back what you asked before, and each line about a tool opens to show what it said. The first time, press **Set up an AI…**: the settings open in the side bar itself, and you add one or more of these:

| | What it needs |
|---|---|
| **OpenAI, Anthropic, Google Gemini, OpenRouter, DeepSeek, Mistral** | your API key there; use is billed by them |
| **Ollama, LM Studio** | the program running with a model that can call tools, on the computer the extension runs on (with a remote window, the remote one) |
| **Another address** | any server that takes OpenAI chat completions with tools |
| **ChatGPT** | OpenAI's Codex program (OpenAI's own extension brings it, or its command line, or set `tiaScl.codexPath`) and your ChatGPT login |
| **Claude Code** | its program (its own extension brings it, or set `tiaScl.claudePath`) and your Claude login |
| **Kilo Code** | an open-source extension by another publisher, with its own side bar |

- **Several providers:** the gear at the top of the chat opens **AI settings**. Add as many as you like, one key for each address; each is asked for its models before it is saved, so a wrong key shows at once (with a server that gives its list to anyone, only at the first message). There you also replace a key, check again or remove a provider with its key.
- **Switch:** click the model at the bottom left of the message box. One list holds the models of every provider and of Claude Code; type to search it, or type the name of a model that a server does not list. Another AI starts without knowing what was said before, and the chat says so; another model of Claude Code goes on with the conversation.
- **The key** is kept in the editor's secret storage, not in the settings, and sent only to that provider's address. The page never gets a saved key back.
- **Connection refused in a remote window:** the editor hands on the proxy of the computer you sit at. If that is `127.0.0.1:…` and nothing answers there on the remote computer, the bridge, the providers and Claude Code in this chat go without it, and the **PLC Proof** output says so. For other extensions, set `"http.useLocalProxyConfiguration": false` in the remote settings.
- **Context:** the open file or selection goes along unless you click its chip in the message box; **Add Context…** points the assistant to more files, and so does **Add to the AI Chat** (the speech bubble on a source in the side bar, or a right-click on a source, a PLC, a group or a test there, and on files in the Explorer); it finds and reads the rest itself.
- **Changes to files** are shown and wait for **Allow** or **Decline**. **Allow all in this chat** covers plain project files. With an API, dot folders and `.env` files can't be read or changed at all.
- **Deploying for you:** ask for it, and the tool `deploy` does the whole way: check and tests, comparison, push, compile, save, download, and a comparison of your files, the TIA project and the PLC at the end. **You answer once in the editor, before anything is changed**: the dialog names the objects, what will be deleted, the TIA project and the PLC's address. The bridge then asks at its PC as for every download (see [Who may change a PLC](../docs/safety.md)). Only when it applies, two more questions come: an unknown certificate, and data blocks whose values would be reset. It stops, with the reason, when a check or test fails or the TIA project was changed too. Another AI program (MCP) has the same tool, with the same question.
- **Does the PLC run these files?** Ask it: `check_source_version` compares the checksum in the PLC with that of your files, and its guide `tia` holds the whole workflow.
- **What it can't do:** push or load in any other way, erase a PLC (first load) or load its hardware, write a PLC's values, run shell commands, open web pages, answer a confirmation. Compiling in TIA Portal asks first.
- **Kilo Code:** the button installs it (after asking; about 140 MB) and writes `.kilo/kilo.jsonc` into the open folder: our tools and an agent **plc** with the limits. In its chat, choose a provider and that agent. Settings already in the file stay; a file with comments is left alone. It holds paths of your computer: keep it out of version control. Turning on Kilo's auto-approve, or using another agent, is your decision and removes the questions.
- **ChatGPT:** **Log In** opens OpenAI's page in your browser. OpenAI's Codex program does the login and keeps it; this chat never sees it. If the browser can't reach the computer the extension runs on, use **Log In with a Code** (ChatGPT's security settings have to allow that). This Codex has its own folder and login, apart from a Codex you use yourself, and gets only the tools of this chat: no terminal, no web, and its own edits are declined, so every change is shown to you first. `tiaScl.codexModel` holds the model. Made for and tested with Codex 0.180.0.
- **Claude Code:** **Log In** opens a terminal; if it asks for a code, open its link, log in and paste the code there. `tiaScl.aiModel` chooses the model.
- **System prompt:** **AI settings › System prompt** takes your own instructions for every project and every AI in this chat (`tiaScl.aiInstructions`). They are added to the built-in ones, which you can read there, and count from your next message.
- **AGENTS.md:** the project's own rules for AI agents. The chat follows the file in the project folder unless you switch it off (`tiaScl.aiAgentsFile`); there you also open it, or create one from our template. Neither text can widen what the AI may do: the tools decide that.
- **Language server:** the AI looks up declarations, uses (also in LAD), callers and outlines with `find_symbol`, `code_outline` and `read_ladder`, and is told to do so before it changes a declaration. After each change to a source, the findings for that file and for the files that use it go back to the AI by themselves. Another AI program, connected over MCP, has the same tools but has to call `check_file` itself.
- **Your data:** the request and the files it reads go to the AI provider you chose.
- **Another AI program:** **PLC Proof: Copy the MCP Configuration** gives the entry for its MCP settings (server `plc-proof`; an entry `tia-scl` from before 0.61 goes on working). It gets the same tools while this editor is open; its limits on files and shell are its own. `tiaScl.mcpServer` switches this off.
- **Rules for AI agents in your project:** **PLC Proof: Add AGENTS.md** puts a page into the project folder that many AI programs read first: what they must never do, and the way to work. It is yours to change, and one that is there already is left alone.
- **Unsaved files:** the AI's checks read the saved files and save nothing for you. The AI is told which of your files have unsaved changes.

The workflow, the three decisions that stay with you and how strong each limit is: [report](../docs/reports/ai_coding_workflow_and_permission_boundary.md).

## A TIA project with several PLCs

**Import a TIA project** reads every PLC: each gets `tia-source/<PLC>/`, its hardware and commissioning files, and an entry under `plcs` in `tia-project.json`; `plc-project.json` is written beside it. **Make a TIA project from these files** builds them all into one project and compiles each. A folder with one PLC keeps the format it had.

Deploy, Download, Compile, Compare, Pull and the settings work on one PLC at a time: use its node under **Project**. Run from the Command Palette they ask which PLC; nothing picks one for you. The setting `tiaScl.device` holds the current one.

Not covered: HMI devices, device groups, PLC-to-PLC connections and subnets are not rebuilt. Deploy was tried with a folder of two PLCs, one at a time.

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
- **A new PLC data type** is in the list as soon as its `.udt` exists. Type its name with or without quotes: the table writes the quotes TIA needs. One written without them before the type was there gets them then; **Save** keeps it.
- **A table changed by a pull** while it is open is shown again. With unsaved edits in it, yours stay and the status line says that the file has changed.
- **Addresses follow the type:** changing the type keeps the byte and changes the width (`%MD10` to Bool is `%M10.0`). Type just `I`, `Q` or `M` in the address for the next free place; **Add tag** proposes one. 64-bit types are written `%M10.0`, PLC data types `%I10.0` or `%Q10.0`.
- **PLC data types only in `%I` and `%Q`:** TIA stores such a tag in `%M`, but then compiles no block that uses it ("The entered address does not match the data type Bool"). The table and the checks mark it as an error. The row then offers **Move to %I**, **Move to %Q** and **Make it a data block**. The last one saves the table and makes `<tag>.db`; your code stays as it is.
- **Overlaps:** every tag that shares memory is warned about, naming the others, across the tables of the folder.
- **PLC data type tags:** ▸ beside the row number shows the members and where each lies (standard access layout).
- **Assignment list:** below the table, like TIA's: each used byte of inputs, outputs and bit memory, with its bits and B, W, DWORD, LWORD columns; this table, the other tables, and shared memory in red. Timers and counters are not listed.
- **Make Tag Tables from CSV/Excel…** (command palette, or right-click a `.csv`/`.xlsx`) makes one tag table per `Path` column value, in `tia-source/<PLC>/tags/`. It understands the columns of TIA's own Excel export (Name, Path, Data Type, Logical Address, Comment, Hmi Visible, Hmi Accessible, Hmi Writeable) and simpler ones (Tag, Type, Address, Description). A row with a Value and no address becomes a user constant; `I0.0` without the `%` is accepted.
- **New Tag Table…** makes an empty one.
- **Without the editor:** `python -m tagtable import tags.xlsx -o tia-source/PLC_1/tags`, `python -m tagtable export tags/IO.xml -o io.csv`, `python -m tagtable check tags/*.xml`.
- **Tested against TIA V21** (2026-12-28): a written table (comments, flags, a constant) imported into a project and exported again came back identical, and TIA's export is written back byte for byte.

## Blocks: OB, FB and FC

SCL and LAD are only the language. The program is made of blocks, and each source file says which kind it holds:

| Kind | In SCL | In LAD (XML) | For |
|---|---|---|---|
| OB | `ORGANIZATION_BLOCK "Main"` | `<SW.Blocks.OB>` | what the CPU itself calls: OB1 every cycle, OB100 at startup, OB30 at an interval |
| FB | `FUNCTION_BLOCK "Pump"` | `<SW.Blocks.FB>` | code with a memory of its own, in a data block for each use |
| FC | `FUNCTION "Limits" : Void` | `<SW.Blocks.FC>` | code without memory |

- **OB1 belongs in the source.** The CPU calls only OBs, so a program starts with `Main`. A PLC that has code but no such OB shows **No OB1** on its node; click it to make `Main`.
- **New blocks:** the four buttons on **Program blocks** make an **OB**, an **FB**, an **FC** or a **DB** (a data block of its own values, or the instance data block of an FB, also of one from a library). The button on a PLC's row (**New Block**) asks for the kind first. Then you say when it runs (an OB), the language and the name. The file goes into the PLC's `blocks/` folder. A new LAD block is empty: draw its networks in TIA Portal and pull.
- **The side bar** says the kind and language of each file, for example `OB1 · SCL`. **Program blocks** on a PLC's node holds them all, OBs first, also those kept outside `blocks/`.
- **An SCL source can't give an OB's number.** TIA Portal V21 takes it from the name: `Main` is OB1, `Startup` OB100, `Cyclic interrupt` OB30 (every 100 ms). Any other name is one more program cycle OB, from OB123 on.
- **The check reports** code outside a block, an OB that TIA refuses (without optimized access it needs 20 bytes of temporary variables), and, when you check the whole program, a PLC without OB1.

## The project file: PLCs and shared libraries

`plc-project.json`, kept in git, says which subfolder holds the source code of which PLC, and which library folders they share:

```json
{
  "version": 1,
  "sourceFolder": ".",
  "libraries": ["../shared/pumps", {"path": "../shared/valves", "blocks": []}],
  "plcs": [
    {"name": "PLC_1", "folder": "PLC_1", "bridge": {"address": "192.168.0.1"}},
    {"name": "PLC_2", "folder": "PLC_2", "libraries": [{"path": "library:tcpstd", "blocks": ["Tcp_Parser"]}]}
  ]
}
```

**Set up the project file…** in the Project stage writes it: it looks at the folders and proposes the PLCs; no file is moved. Example: [`examples/two-plcs`](../examples/two-plcs/README.md).

- **`sourceFolder`**: the folder with the PLC folders, `tia-source` when left out, `.` when they lie beside the file. A folder that is one PLC has `"folder": "."`.
- **`libraries`**: a path from the project folder, or `library:<name>` for a library that comes with PLC Proof. Written as `{"path", "blocks"}` only the named blocks are imported; a path alone means all of it, inside a PLC for that one, at the top for every PLC. With `"blocks": []` at the top the project knows the library and no PLC has anything of it. You don't write this by hand: the **Shared Libraries** page does.
- **The Shared Libraries page** opens from **Libraries** under each PLC, or from **Shared libraries** under Project. **Import a library…** adds a folder; then tick the blocks each PLC gets and press **Apply**. What a ticked block needs of the same library comes along, marked *needed*. **+ DB** makes an instance data block of an imported FB. **Remove** takes the library out of the project; its files stay.
- **A library's files stay where they are.** What a PLC imports is checked, completed, simulated, compared and pushed as part of it; the other blocks of the library are left out everywhere, also when they have errors. Using a block that is not imported is an error of the check, which names the library. A pull never writes them: a library block that was changed in TIA is reported as a conflict.
- **One block per file** in a library that is pushed; its LAD blocks and tag tables lie in subfolders `blocks/` and `tags/`.
- A block that a PLC and its library both have is an error: keep one. **Send to TIA Source** makes a copy instead of sharing; do one or the other.
- **To swap a PLC's own copy for a library**: delete the PLC's files of those blocks, add the library, push. TIA replaces the blocks in place and keeps their numbers. The other way round works the same.
- **New blocks:** right-click **Libraries** or **Program blocks** under a PLC for a new FB, FC or DB there; right-click a library of your own under **Shared libraries** for a new FB, FC or data type in the library itself.
- **Projects from before 0.65** keep working: their PLCs have whole libraries until you untick something on the page.
- No longer imported, a library's blocks are deleted from the TIA project with the next push, which asks first.

Each PLC is on its own: both may have a `Main` or a `Motor_DB`. The buttons on its row:

| Button | What it does, for this PLC only |
|---|---|
| Verify | check, then its tests: scripts in its folder or in `tests/<PLC>/` |
| Compile | in TIA Portal; nothing is saved |
| Compare | its files with the TIA project |
| Deploy | push, then download; you confirm before the PLC is touched |

**Other names in TIA.** `north` in your folder may be `PLC1` in the TIA project. It is found by its IP address, or asked once, and kept as `"tia": "PLC1"` in `plc-project.json`. A folder with code that `plc-project.json` does not list shows with a warning: click it to add it as a PLC or to remove it.

**New data type (UDT):** the + on **PLC data types** makes `types/<name>.udt`.

**New PLC with IP Address…** (the + on the project folder's row) asks for a name and an address. The pencil on a PLC's row changes its address; a PLC that has the same address as another is marked, because both would show and load one PLC.

Right-click for the kinds of download, its address, its settings, its libraries. Compiling and comparing need no address; downloading asks for one that is missing. **Push** takes one PLC's changes at a time, and the simulation runs one instance per PLC.

## Monitoring in the editor

As TIA's monitor on/off, in both editors. It never writes.

**Which PLC:** the one whose subfolder the file lies in, as `plc-project.json` says. **From where** is chosen for each PLC and remembered:

- **Simulation:** that PLC's instance in PLC Proof.
- **Bridge:** the PLC or PLCSIM at that PLC's address, read through the bridge. The address is `"bridge": {"address": "192.168.0.1"}` of that PLC in the project file; a missing one is asked for and kept there. With one PLC and no address, the online target is used. The CPU needs its OPC UA server on.

- **Simulation and PLC side by side:** both at once, for SCL. Where they agree, one value is shown; where they differ, the line is pink and says `#n = 5 ≠ PLC 7`. The status bar counts the differing variables, and its tooltip names them. Also: **PLC Proof: Monitor the Simulation and the PLC Side by Side**. Each side is read at its own moment, so a running timer or counter differs for that alone. If one side is lost, the status bar says which. The ladder view shows one source only.

The first time you monitor a PLC that has an address, you are asked. Change it with the switch at the top of the ladder view or of the PLC's Monitor page, or with a click on the status bar: all views of that PLC follow. Files of several PLCs can be monitored side by side. A shared library's file belongs to none: you are asked in which PLC.


- **SCL:** the eye button in the editor's title bar (**PLC Proof: Monitor On/Off**). Each line shows the values of what it reads and writes; a line with `IF`, `ELSIF`, `WHILE` or `UNTIL` starts with whether the condition is met.
- **From the side bar or the Explorer:** the eye on an SCL source or ladder block, or right-click and **Monitor Values On/Off**: the source or the ladder view opens with its values.
- **Ladder:** **Open Ladder View**, then **Monitor** at the top; **Simulation | Bridge** beside it. Green is power flow, dashed blue is none; a plain line means not known.
- A function block is read through its instance data block; with several, you are asked which.
- The status bar shows the PLC and where its values come from, or why there are none. Click it to change that, or to stop. Closing the file stops it too.

Not as in TIA: the values are those at the end of a cycle (a poll), not at the moment the line runs. Temporary variables, a function's parameters and indexes that are not numbers have no value to read. Power after an edge contact or a box output that cannot be read is not known.

## The ladder view

Click a ladder block in the side bar, or right-click its `.xml` in the Explorer and choose **Open Ladder View**. **Open as XML** in the side bar's menu shows the file itself. The networks are drawn with contacts, coils, OR branches, timers and calls with their parameters.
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
- **Tests:** grouped by PLC when there are several. ▶ runs them all, or those of one PLC; a click runs one script, a right-click has **Run**, **Edit**, the heat map and **Add to the AI Chat** (`tests/*.txt`, `*_test.txt`, `*.plctest` in that folder; the same `set / expect / wait` scripts the bridge runs on PLCSIM). They run in simulated time, so a 10 s script takes milliseconds. A failing step is marked on its line. The simulation runs the steps after a failed `expect` too; the bridge stops there.
- **Sanitizer:** a check, a test run and a running instance also report index errors, overflows, cut strings and values nothing wrote, in Problems on the line where they happened (source `PLC Proof sanitizer`). Setting `tiaScl.softplcSanitizer` turns it off for instances.
- **Performance** (the flame, also on a test script): colours each SCL line by its share of the cycle, with how often it ran; blocks, variables and TCP connections go to the output. **PLC Proof: Clear the Heat Map** removes the colours, and so does an edit. The shares count, not the milliseconds: they are this PC's.

**Backend:** the list under **Tests** chooses what runs the program in the simulations and the test runs (`tiaScl.softplcBackend`): **Python** (the default), or **C++**, which compiles the program and is much faster for long or heavy work. A running simulation changes at its next restart. C++ needs a compiler (Windows: Visual Studio's C++ tools; Ubuntu: `sudo apt install g++`), checks only what stops the CPU (array index, division by zero, endless loop), and refuses strings, TCP, extensions and CPU types by name. The check, the profile, **Verify** and the assistant's test runs stay on Python. `scripts/install-extension.py` says whether C++ works on this machine.

With the C++ backend, a PLC whose program C++ can't run (TCP, strings, extensions, a CPU type) runs on Python instead; its row and **Exceptions** say so.

**Exceptions:** what went wrong while the program ran, in a simulation or a test: array indices, divisions, overflows, STOP, missing transfer partners, each with a short name. A click opens the **Exceptions** page: the whole message, the source around the line as it ran, the blocks that called it, what to do, and buttons for that (open the line, compare with TIA, load changes and restart, run the test again, copy). When a simulation stops, a message has **Show why**. The page follows while the program runs; a new start clears what the last run of that simulation said, a new test run what that script said.

**A running PLC's row** unfolds to its status: cycle time, data block size, I/Q/M, program size and memory on this machine.

**I/O exchange** (with several PLCs): a table of `softplc-io.json`, which makes outputs of one simulated PLC the inputs of another. A simulation takes it over when it starts.

**Simulation:** one row per PLC (`tia-source/<PLC>/`; a folder without it is one PLC). Each runs in real time with its own OPC UA port, from `tiaScl.softplcPort` (4841) upwards, tags named as on PLCSIM. **Port of the Simulation…** (the plug on the row) gives a PLC another one, kept in `plc-project.json` as `softplc.port`; when a port is in use by another program, the simulation does not start, says so and offers that. As with a PLC, it runs what was downloaded to it, not the files you are editing:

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

**Top bar:** the connection status (green, amber while connecting, red), the source (**Direct IP** or **Over Bridge**), how a PLC is read (**OPC UA** or **S7**), its address, **▾** with what the last scan found, **Scan**, **Connect** / **Disconnect**, **Load…** and **Save…**.

| Choose | Address | Reads from | Writing |
|---|---|---|---|
| **Direct IP** | an address this machine reaches by itself; empty: this PLC's simulation | this PLC's instance in PLC Proof (start it first), or the PLC at that address | the simulation: yes; a PLC: over S7 after you confirm, over OPC UA no |
| **Over Bridge** | the PLC's address, kept in `plc-project.json` | the PLC or PLCSIM at that address, read through the bridge | yes, after a person confirms, or automatically (below) |

The choice is the one the SCL editors and the ladder view have for this PLC: change it anywhere and all of them follow, the open pages too. An address typed here is written to the project file. A folder that names no PLC uses the online target instead. Without a bridge, the second choice is called **PLC** and reads its OPC UA server directly.

**OPC UA or S7.** This is kept for each PLC too, and the editors and the ladder view share it (click the status bar in an editor, or the buttons above the ladder). The simulation is always read over OPC UA.

| | OPC UA | S7 |
|---|---|---|
| Needs on the PLC | the OPC UA server (**Enable OPC UA server**) | PUT/GET access (**PLC Settings**), port 102 |
| Reads | every variable, by its name | tags (`%I`, `%Q`, `%M`), and the members of data blocks that are not optimized; the line of another one says "not over S7", and a message offers OPC UA, or to turn the optimized access of the block off |
| Writing over the bridge | confirmed, or freed for 8 hours | the same, freed by itself; no `String` |
| Writing with **Direct IP** | no, read only | confirmed in the editor, or freed for 8 hours |

**Optimized access of a data block.** Right-click a data block under **Project** in the side bar: **Turn Off Optimized Access…**, or **Turn On…** when it is off. It lists what it changes and asks first. An instance data block has this setting from its function block, so the function block and all its instance data blocks change together. Only your files change: the PLC has it after the next deploy, which rebuilds these data blocks, so their values start again from the start values. Off, any S7 client can read and write them where PUT/GET is enabled.

The row of a data block says which it is: a green icon and **optimized**, or a purple one and **not optimized**. **New Data Block** asks for it; an instance data block gets the setting of its function block.

S7 knows addresses, not names. The addresses come from your files, and the data blocks' numbers from TIA: each **Compare**, pull or push keeps them (`.tia-sync/numbers.json`). So the PLC must run the program of your files. A block, data type or tag that you changed and did not deploy is not read, because its addresses may have moved. A variable without an address says so, with the reason, and is never guessed. In the watch table an address can be typed as well: `%MW10`, `%DB1.DBD4:Real`.

**🔒 Writes are confirmed / 🔓 Writes are free** in the top bar shows who lets a value through, and a click changes it. Locked, a person confirms each write. Free, a value goes to the PLC at once; freeing is confirmed once and ends after 8 hours.

- **Over Bridge**: the bridge's own lock, one for OPC UA and one for S7, also under **TIA PC** in the side bar. It holds for everybody who uses the bridge's token.
- **Direct IP with S7**: a lock of this window, for that address. It is locked again after a reload. These writes don't pass the bridge, so no role is checked and nothing is logged: on a real machine, use the bridge.

- **Scan** fills the list under the address; a click on an entry connects to it. With **Direct IP** it lists the simulations that run, and the OPC UA servers in this machine's own networks: one connection attempt to port 4840 of each address (with **S7**: to port 102, and what answers there). With **Over Bridge** it lists the PLCSIM instances and the PROFINET devices that the TIA PC sees; the devices need Npcap there.
- **Variables** (left): everything the OPC UA server offers, grouped by data block. Search, tick, then **→ Watch table** or **→ Trend** (the trend that is shown). Through the bridge the list is the project folder's variables only; other names can be typed. A name the PLC does not know shows `?` and is asked for again every 15 s; the others go on.
- **Layout:** watch tables above, trends below, each with its own tabs, so both are seen at once; drag the bar between them.
- **Display formats** depend on the data type: `Real`/`LReal`, `DEC`, `DEC unsigned`, `HEX`, `BIN`, `OCT`, `Char`, `Time`, `Scientific`. On a 32-bit or 64-bit integer, `Real` or `LReal` reads its bits as a floating point number.
- **Modify value** is checked against the type before writing (`66.4` is not an `Int`; `16#FF`, `T#1s500ms` and `TRUE` are accepted), and what is wrong is said on that row.
- **Watch tables:** several, each with name, address (tags, and data blocks that are not optimized), data type, display format, monitor value, modify value, comment. Type a new name in the empty last line. Enter in **Modify value** writes it; **Modify selected now** writes every ticked line.
- **Trends:** several Plotly charts, one shown at a time, each with any number of variables (**add variable**, ✕ to remove), over 30 s to 15 min. **Pause** freezes the charts while values keep arriving.
- **Kept with the PLC:** watch tables and trends are saved as you change them, in the PLC's own folder: `monitor/watch.monitor.json`. Commit it to share them. **Save…** writes a copy, **Load…** replaces them with another file's. The source isn't in the file: it is your choice, in your workspace. What the single monitor of version 0.44 and earlier held goes to the first PLC whose page you open.
- A PLC needs its OPC UA server on, or PUT/GET access for S7 (see **OPC UA or S7** above).
- **A PLC has only a few OPC UA sessions.** Each open Monitor page takes one, and so do the editors of a PLC together; closing or switching gives it back. If the PLC says none is free, close other clients.
- **Variables that are not in the PLC** are named above the table with the reason: the last download failed, or the files are newer. **Deploy…** loads them.
- **Writing to a PLC** works through the bridge as on the simulation: type a **Modify value** and press Enter, or tick several and choose **Modify selected now**, which is one request with one confirmation. The row says that it waits; the values go on meanwhile. The role decides who may (an engineer for PLCSIM, a commissioner for a real PLC), and it is in the activity log. **Allow writes for 10 minutes** on the confirmation covers this page. A viewer's inputs stay locked, as do those of an OPC UA server read directly. The AI assistant can write to the simulation only.
- **Writes without a confirmation:** **TIA PC** → **OPC UA writes**, or **S7 writes**, in the side bar frees them for the bridge's token, so for everybody who uses it. Switching it on is confirmed once, at the TIA PC or, where the bridge allows it, in the editor; after that nobody is asked for a write. Switching it off needs no confirmation, and it switches itself off after 8 hours. It lasts until you switch it off or the bridge ends; `-OpcUaWrites auto` or `-S7Writes auto` at the bridge does it for everybody, for good. That includes scripts and AI agents that can use the token. The role still decides which PLCs, each write is in the activity log, and downloads are confirmed as before. Reading never asks.
- **⇄ 45 ms** in the top bar is the round trip: from asking for the values to having them, over the bridge too. Green is under 0.2 s, yellow under 1 s; the tooltip has the range of the last 20.
- **Trends** have the time of day below, and the y axis fits what is visible. Zoom or drag to look at a part: it stays there until **Back to live** or a double-click. **Clear** forgets what was recorded for this trend.
- It needs the `asyncua` package, and `python-snap7` for S7, in the Python the extension runs: `python -m pip install asyncua python-snap7` (Windows; `python3` elsewhere). The same is needed to start a simulation.
- Plotly is shipped in `vendor/` (plotly.js-basic-dist-min 4.4.0, MIT), so the page needs no internet.

## Tags, watch table and trends

Tag tables are the files under each PLC's **PLC tags** node. A PLC's watch tables and trends are listed under its **Monitor** row: click one to open it, and use the buttons on the row for a new one. The watch tables of the TIA project are there too, under **TIA's watch tables**. The project viewer (**Open project viewer**) has its own tag, watch and trend pages.

## Online

| Section | What it does |
|---|---|
| **PLC** (side bar) | scan for devices, pick the target PLC, download and upload software, compare and merge, deploy, start / stop / restart |

| Row (and button on the **PLC** heading) | From → to | What it changes |
|---|---|---|
| **Send to the PLC** | | |
| **Deploy…** | opens the Deploy panel | nothing yet. Everything that goes to the PLC is done in that panel (below) |
| **Hardware** | | |
| **Compile the hardware** | in TIA Portal | nothing is saved. TIA compiles it only when something in it changed: "nothing to do" means that it is ready |
| **Deploy hardware from files…** | files → TIA project → PLC | not available yet: it says so and changes nothing. Change the hardware in TIA Portal |
| **Read from the PLC** | | |
| **Upload the PLC into TIA…** | PLC → TIA project | you choose: into the project you work on, into another one, or into a new one. The PLC is only read (see below) |
| **Get the code from TIA** | TIA project → files; the PLC is not read | files you did not change. A file changed on both sides is shown for a merge. A PLC whose code never came from this TIA project is compared first, and nothing is copied until you choose |
| **Compare and merge…** | files, TIA project, PLC | nothing until you decide, object by object |

**The Deploy panel** is the one place for everything that goes to a PLC. **Deploy…** in the side bar, on a PLC's node and in the monitor all open it. Its first line says where things go: your PLC → its name in the TIA project → the address. Below it, what differs, object by object.

| Button | From → to | What it changes |
|---|---|---|
| **Compare** | files, TIA project, PLC | nothing |
| **Deploy** | files → TIA project → PLC | the usual way: the project, then the PLC after you confirm. It stops if the TIA project was changed, or no longer has some of your objects |
| **More > Download only…** | TIA project → PLC | only the second half: the PLC gets the project's changed blocks. It compares first, and you confirm |
| **More > Other downloads…** | TIA project → PLC | all blocks; the hardware and the program (the CPU stops: needed after a change of a module, an address or a CPU setting such as OPC UA); or a first load, which erases the PLC |
| **Synchronize** | files ↔ TIA project | what you chose in each row, after you confirm. Nothing goes to a PLC |

Every deploy and download ends with a comparison: your files against the TIA project, and the TIA project against the PLC. The result says whether all three agree, and names what does not. A PLC runs one program: deploying another folder to the same address replaces it.

Above them a line shows where a change stands: files → TIA project → PLC, with what is still to push and whether the last download worked.

- **Upload into a project that exists** replaces the program of one PLC in it: the one with this address, or the one you pick. The PLC is first uploaded into a scratch project, and the compare window shows it beside the project's PLC: the project on the left, the PLC on the right. Choose for each object: **Take the PLC's**, **Add** or **Delete**, or **Keep** what the project has. **Write all** or **Write selected** asks once; then the project is backed up, written, compiled, and saved only without errors. Its hardware and watch tables stay. If the project does not have the PLC, it can be added as a new station, with its hardware.
- **Download only…** in the compare window overwrites what the PLC runs with what the TIA project holds, after the same compare and question as every download.
- **Download** first compares your files with the TIA project, however you start it. When they differ, the download waits in the compare window, with a bar above it: resolve the rows and **Synchronize**, then **Continue download** (or **Download anyway**, or **Cancel download**). Without a comparison nothing is downloaded; the side bar says why and offers **Try the download again**.
- **Download** compiles the saved project and replaces what the PLC runs; it asks first. TIA
  sends it to the address in the project, so nothing is sent when that is not the PLC you chose.
- **Changed data blocks:** when the structure of a data block changed, TIA can only load it by setting all its values back to their start values. The download then stops before anything is loaded, says so, and asks whether it may. Counters, setpoints and recipes in that block are lost if you allow it.
- **First load** is for a new or empty PLC, which TIA wants to clear first: it deletes everything on the PLC,
  then loads hardware and software. An unknown certificate is asked about separately. A new PLCSIM Advanced instance
  needs it once: until then it cannot go to RUN. With several PLCs in the TIA project, the one with the chosen address is loaded.
- **First hardware download** (side bar, **PLC** stage) lists the steps for a new or empty PLC: choose it, switch it on, select
  the TIA project, compile, then **First load**. It opens by itself when the PLC is in STOP, marks what is done and
  points at the next step. Each PLC needs it once; after that, software changes are enough.
- **Upload** reads the station into a *new* project in a folder you choose. The PLC is only read.
- **Start / stop / restart** work on **PLCSIM Advanced instances only**, not on a real PLC.
- **Watch and modify** need PUT/GET enabled on the CPU and reach tags and data blocks with standard
  (non-optimized) access.

What TIA Portal does that this does not: [TIA workflow coverage](../docs/design/tia-coverage.md).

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

The workflow, from a change to a PLC that is known to run it:

1. **Change** the files, and **Verify**: the check and the tests, without TIA Portal.
2. **Deploy…** opens the Deploy panel, which compares your files, the TIA project and the PLC.
3. **Resolve** what was changed in TIA Portal too. A deploy stops as long as the project holds changes your files don't have, or no longer has some of your objects.
4. **Deploy** pushes the changed files, compiles, saves (after a backup) and downloads the changes. A project that doesn't compile isn't saved. You confirm before the PLC is touched; the bridge asks at its PC as well.
5. **It compares again**, and reads the [source version](#the-plc-says-which-sources-it-runs) from the PLC if the program has one. Only when all agree is it a success; otherwise the result names what differs.
6. **Later**, **Source version…** tells in a second whether the PLC still runs your files. **Compare and merge…** names the objects, and finds changes made in TIA Portal.

An AI can do all of it but the decisions: with the tools `check_source_version`, `compare_with_tia`, `deploy` and `deploy_status`, in the chat or over MCP. You answer the confirmations and merge.

Good to know:

- **Software only.** CPU settings (OPC UA, PUT/GET, S7 connections) are in **PLC Settings** and need a hardware download.
- **Values stay:** a download in RUN leaves the values of data blocks as they are, so a new start value shows only after a restart.
- **The address:** the PLC can be compared only at the address the project holds for it. TIA ignores any other.
- **TIA's layout:** after a push your files hold the source as TIA writes it. It is the same program.

Push, compile, check, download, upload and Deploy report on a **TIA Result** page: the steps while they run, then every error and warning (click one with a file to go there) and everything TIA said.

More of what we learned: [lessons](../docs/design/lessons.md).

## The PLC says which sources it runs

**Source version…** at the top of **Project** (also in the menu of the PLC's row) compares the checksum of your files with the one that the PLC's program holds. It reads one value, so it takes a second, where comparing with TIA takes minutes.

- **The first time** it offers to add two small blocks to the PLC's files: the data block `"SourceVersion"` with `checksum`, and `"WriteSourceVersion"`, one more cyclic OB that writes it. Your own blocks aren't changed.
- **Each push** puts the checksum of the sources into that OB. It covers every block, data type and tag table, libraries and comments included, but not watch tables. Where a file lies and its line ends don't matter.
- **After a download** the checksum is read from the PLC and said with the result. Another one there means that the PLC doesn't run these files.
- It is read as the Monitor reads that PLC: over OPC UA or S7, through the bridge when one is set. You can add `"SourceVersion".checksum` to a watch table, too.
- It tells what was pushed from this folder. A block that somebody changed in TIA Portal and downloaded there doesn't change it: **Compare** finds that.

## Which version of PLC Proof runs

Each build has a version of its own. **Version**, under **TIA PC** in the side bar, shows the one this window runs, and warns when a newer one is installed (**Reload Window** starts it) or when the bridge has other code. The installer checks that the editor has the version it just built.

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

## Compare and merge the software

**Compare and merge…** (**PLC** stage) asks what to compare:

| Compare | What you see |
|---|---|
| your files ↔ TIA project | every block, data type and tag table, and whether the PLC runs the project's version |
| your files ↔ PLC | the PLC's own code, line by line. TIA says only which objects differ from a PLC, so its code is first uploaded into a new TIA project |
| your files ↔ last upload | the same, without a new upload |
| TIA project ↔ PLC | which objects differ |
| your files ↔ another TIA project | a colleague's copy or a backup |

The page is three steps, and the one to press now is filled:

1. **Compare** looks again. It changes nothing.
2. **Synchronize** does what the rows say, after one question that lists everything. Under its name stands what that is: how many go into TIA, into your files, or are deleted. Nothing goes to a PLC. The TIA project is backed up first, and **Undo** puts your files back.
3. **Deploy** sends your files into TIA, compiles, downloads and compares at the end. It is grey until it can work.

Below them one sentence says what is going on and what to do, with a button where one press is enough: **Write all back to TIA** when the project lost objects of yours, **Show the conflict** when both sides changed one.

The list shows only the objects that need you, each with what is different in words. **Only the PLC differs** and **The same** show the others; **Find an object** looks through all of them, by name or type (`FB`).

- **What to do**: **Take TIA's** or **Keep mine** in each row; for an object that only one side has, **Add** or **Delete**. The filled button is what will be done; press it again for nothing. A conflict starts with nothing. With several rows selected (**Shift** or **Ctrl**), a button changes them all, so does **Space**, and **Synchronize selected** (**Enter**) does only those.
- **Set every row** appears with three or more objects: **← TIA's**, **Nothing** or **Mine →**.
- **More** holds what is needed less often, each with a line that explains it: compare with something else, download only, other downloads. **? Help** explains the signs and keys.
- When the two sides look like different programs, nothing is proposed: set all to one side, or keep yours.
- After each choice the PLC's code is checked offline, and the errors are shown. Blocks that belong together must come from the same side: a data block from the PLC with your own `Main` can miss members that `Main` uses.

Click a row for its lines, below the list. **«** takes the other side's lines into your file, **»** keeps yours, **+** takes both; press it again to take it back. **F7** and **Shift+F7** go to the next and previous difference. When the last synced version is known, a part that only one side changed is chosen already.

- **Save to my file** works once every difference is decided. **More > ✎ Edit** lets you type in the text first. If the file was changed in the meantime, it is not replaced.
- **More > Merge editor** opens the same in the editor's own three-way merge, on a copy: complete it, then **Use Merged Text**.
- A block that is ladder on one side and SCL on the other can't be merged line by line. Taking theirs replaces your `Main.scl` with a `blocks/Main.xml`.
- TIA exports a ladder block only when it is compiled. If one is not, the project is compiled in memory first, and nothing is saved. What still can't be read is listed with the reason.
- A LAD or FBD block shows as its networks in text and a tag table as its tags. They can't be merged line by line: take a side, or redo the change in TIA Portal.

Point at the other side's name at the top for what it holds, data types (UDT) and tag tables included. The page warns when the other side looks like another program.

Only **Keep mine →**, **Add to TIA** and **Delete in TIA** write to the TIA project; the rest changes your files. When you compare with an upload or another project, that project is never changed, and a later push goes to the project you work on.

## Pull and push

Open a folder and pull. Blocks (SCL, STL, data blocks), data types and tag tables arrive under
`tia-source/<PLC>/`. **Push** shows each difference, asks, backs the project up, and saves only if the
result compiles.

- Pull never overwrites a file you changed and never deletes one. Changed on both sides: your file
  stays; merge it or take a side in **Compare and merge…**. Push refuses such a file unless you choose **Overwrite TIA**.
- GRAPH and protected blocks are not pulled.
- Keep `.tia-sync/` with the folder: without it, pull and push cannot tell who changed what.
- A project that is open in the TIA Portal window cannot be opened a second time.
- **A block in another language:** an SCL file can replace a LAD block of the same name in TIA, and the other way round. Decide it in the compare window; the push then sends yours.
- **Checked before TIA is opened:** a push or deploy first runs the offline check on what it sends and on what that uses. It stops with the list when TIA would refuse something: a PLC data type tag in `%M`, a block that neither your files nor TIA have, a changed file that is needed and was not chosen. **Send Anyway** skips it.
- **Upload order:** worked out from the sources before anything is sent: data types, then each block after what it uses, for example a ladder FB before its instance data block. The push shows the order. `python -m sclang.order <PLC folder>`, run in `workbench/python`, prints it with the reasons. Blocks that use each other are sent again once the others are in.
- **The default tag table:** every PLC folder has `tags/Default tag table.xml`, as in TIA. It cannot be deleted or renamed: it comes back with what it held. Its tags can be changed and removed. A TIA in another language brings its own name for it.
- **Addresses without a tag:** for `%MW50` in a source, TIA makes a tag `Tag__<number>` in its default table and writes that name into the block. A compare, pull or push puts the address back into the source, and leaves such tags out of the comparison.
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
| **Connection** | the bridge answers | it doesn't (not running, tunnel down) | still checking |
| **TIA turn** | | | another program has it |

**Bridge token** is green with its role when the bridge accepts it; red when it is missing or refused; yellow when the bridge can't be asked. **Change the token or the keys…** opens the form again; a field left empty keeps what is stored. **One token for this machine:** every editor and program of yours here uses the same one, so changing it in one editor changes it in the others within 10 seconds.

**TIA turn** says who has the turn at TIA Portal, which serves one program at a time: *free*, *this window*, or the program, such as `PLC Proof 0.46.0 #3fa1c2 on TIA-PC (bridge-test), user anna` or `python plcc push #81b0aa on LAPTOP`. The number after `#` is one editor window, or one run of a Python program. While another has it, the **TIA PC** row says "in use by …"; compile, push and the like then fail with the same words. The projects, the simulators, the network scan and the PLC's state and values can still be read.

**When the turn is free again:**
- **A job in the editor** keeps the project open for the next one, and gives the turn back after 3 minutes without a job (`TIA_IDLE_SECONDS`), when the window closes, or at once with **Release TIA Portal** in the "…" menu.
- **A script or a terminal command** gives it back when it ends.
- **Reading values** has nothing to do with TIA Portal: the watch table, the trends and the values in the SCL and ladder editors read over OPC UA through the bridge. They block nobody, and go on while another program compiles or has the turn.
- **Writing a value** (in the Monitor's watch table, or the TIA project viewer's) doesn't either: it goes over OPC UA or S7. The role, the confirmation by a person and the activity log apply as before. Two who write to the same PLC take turns, value by value or script by script.
- **A program that crashed** loses it after 10 minutes without use (`--idle` of the bridge).

Click **Connection** or **TIA turn** to check, and to see when an unused turn ends. Or run these from the command palette:
- **PLC Proof: Set Bridge URL…:** empty means TIA Portal on this machine. A window reload applies the change.
- **PLC Proof: Enter the Bridge's Token…:** asks for the token alone. It goes to a credentials file ([where](#the-bridges-token)).
- **PLC Proof: Check Bridge Connection:** a message says whether the bridge answers, whether it accepts the token, and who has the turn. `python -m bridge check <url>` in a terminal says more, about Cloudflare Access and the tunnel.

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
- **Confirmations:** when a download or write to a real PLC waits for a person, and the bridge allows answers from the editor (`-RemoteApproval totp` or `open`), the extension shows the same details as the PC's window, on a page. In `totp` mode it has a field for the 6-digit code from your authenticator app. The bridge sends it only to the editor window that asked. Other windows don't get it, nor do older versions of the extension; a script's is shown in all windows that use the token. The TIA PC's screen always shows it. An editor where nobody is logged in to PLC Proof asks nothing. It names your PLC Proof account and the role of the bridge's token.

**PLC settings in the project** (right-click the PLC's node, or the project under **TIA Portal**):
- **PLC Settings** (the button in the TIA Portal panel, or the gear at a PLC under Project): one page with PUT/GET, the OPC UA server, the S7 connections, and every other setting TIA lists for the PLC's station, with a search. Change what you need, then **Save to the TIA project…**: it shows the list and asks, makes a backup, and saves all of it only when the hardware compiles. It shows the project's settings, not the running PLC's; that one has them after a hardware download.
- **Enable PUT/GET** and **Enable OPC UA server:** one click each, after a dialog that says what it means. PUT/GET lets anyone on the network read and write the PLC over S7 without a login. OPC UA also chooses the runtime licence the hardware compile asks for.
- **Add S7 connection for PUT/GET:** for `PUT` and `GET` in the PLC's **own** program, which **Enable PUT/GET** doesn't help: that one lets others access this PLC. It asks for the partner's IP address and the connection's ID (`100` is `W#16#100`, as at `ID` of the instructions), makes a connection to an unspecified partner (rack 0, slot 1), puts the PLC's interface into a subnet of its own if it is in none (TIA needs one for the connection), compiles the hardware and saves only without errors. TIA Portal V21 and a current `tia.exe` are needed. The PLC has it after a hardware download.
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

`test/codex.js` drives the chat with OpenAI's real Codex (`SCL_TEST_CODEX`) and a stand-in for its API: the login up to the browser, changes, what each model can reach, stopping. `test/mcp.js` calls the tools as another AI program would.

`node test/kilo.js` checks the rules written for Kilo Code (Kilo itself is not run). `test/assistant.js` drives the chat with the real Claude Code (`SCL_TEST_CLAUDE`) and a stand-in for its API.

`test/activation.js` checks the User panel with the real login server's code, `test/login.js` the login at the bridge. `test/side.js` checks the side bar's panels: the status under a button, the questions before a download, and confirmations answered elsewhere.

`test/workflow.js` (the stages and **Verify**) and `test/sanitizer.js` need only an empty folder: no TIA, no PLC. So does `test/live.js`: changes that must show in the other files at once.

`test/run.js` runs inside the editor on a folder that holds a `probe.scl` with an undeclared
`#nothing`:

```powershell
& "<editor>.exe" --user-data-dir=<temp> --extensions-dir=<temp> --disable-workspace-trust --extensionDevelopmentPath="$PWD\vscode" --extensionTestsPath="$PWD\vscode\test\run.js" <folder>
```

`SCL_TEST_PROJECT` (a copy of a project) adds the TIA commands, `SCL_TEST_REPORT` names a file for
the result.
