# PLC Proof: write, verify and load Siemens PLC programs from VS Code

Edit SCL and LAD as files under git, check and test them on your own machine without TIA Portal or a PLC, then push them to TIA Portal V21. An AI assistant can help you write and verify. Nothing reaches TIA Portal or a PLC without a person's yes.

![PLC Proof: the project and its checks at the left, a block with live values from the simulation, and the AI assistant](docs/assets/plc-proof-overview.png)

**Scope:** programming the software and verifying it. People configure and commission the hardware in TIA Portal. This is a prototype, tried with TIA Portal V21 and PLCSIM Advanced V8, and not a Siemens product.

## Features

| | What it does | Needs |
|---|---|---|
| **Language server** for SCL and LAD | errors as you type, completion, go to definition, uses and callers across blocks, data types and tags | – |
| **Program check** | the whole project offline: unknown names, types, tags, addresses | – |
| **Tests** | scripts that set inputs and expect outputs, in simulated time, grouped by PLC | – |
| **Simulation** | each PLC runs in real time with its own OPC UA port | `asyncua` |
| **Sanitizer and profiler** | index errors, overflows and divisions by zero, on the line where they happen; a heat map of the cycle | – |
| **Ladder view** | draws LAD blocks, with live power flow | – |
| **Monitor** | watch tables, trends and live values in the code: from the simulation, or a PLC directly or through the bridge | `asyncua` |
| **AI assistant** | a chat with your ChatGPT or Claude subscription, an API key or a local model; the same tools for other AI programs over MCP | an AI |
| **TIA Portal** | import a project, compare block by block, merge, push, compile | TIA Portal V21, here or through the bridge |
| **PLC** | upload, compare, and load after a person confirms | the same |
| **Several PLCs** in one project | shared libraries, and blocks to reuse (TCP, MQTT) | – |

`asyncua` is a Python package: `python3 -m pip install asyncua` (Windows: `python`).

What works in TIA Portal, and how far it was tested: [coverage](docs/design/tia-coverage.md). Limits, known issues and plan: [system design](docs/design/architecture.md).

| Ladder with live power flow | Watch table and trend |
|---|---|
| ![A ladder block with its power flow](docs/assets/plc-proof-ladder.png) | ![A watch table and the trend of a tank's level](docs/assets/plc-proof-monitor.png) |

## Install

There are three products. Most people need only the extension.

| Product | For |
|---|---|
| [The extension](#the-extension), with softplc and the language server inside | writing, checking and testing in VS Code and editors like it |
| [softplc and the language server](#softplc-and-the-language-server-alone) alone | a terminal, CI or another editor |
| [The bridge](#the-bridge), with `tia.exe` | the PC with TIA Portal |

### The extension

On the machine where you program. It needs Python 3.9 or newer.

**From a release:** take the file for your system from [Releases](https://github.com/waxz/plc-coding/releases), then run **Extensions: Install from VSIX…** in the editor. The Python tools are inside.

| System | File |
|---|---|
| Ubuntu | `plc-proof-<version>-linux-x64.vsix` |
| Windows | `plc-proof-<version>-win32-x64.vsix` |

**From the repository** ([options, other editors, remote windows](vscode/README.md#install-it)):

```bash
git clone https://github.com/waxz/plc-coding.git
```

Then from its root, on Ubuntu:

```bash
python3 scripts/install-extension.py
```

On Windows:

```powershell
py scripts\install-extension.py
```

Both ways give an extension for our [login server](login-server/README.md): log in with the user name and password from your administrator. For one without a login, build it with `python3 scripts/build-extension.py --no-login-server`.

To build without installing, run `scripts/build-extension.py`. [All scripts](docs/design/tia-pc.md#scripts).

### softplc and the language server alone

It needs Python 3.10 or newer and no editor. From the repository, on Ubuntu (Windows: `py scripts\install-softplc.py`):

```bash
python3 scripts/install-softplc.py
```

This makes `~/.plc-proof/softplc` with two commands, and prints where they are: `softplc` checks, tests and runs a project folder ([manual](softplc/README.md#use)), and `scl-lsp` is the language server over stdio, for an editor to start.

### The bridge

Only for TIA Portal and PLCs, on the Windows PC with TIA Portal V21.

**Get it:**

1. Download `plc-proof-bridge-<version>-windows.zip` from [Releases](https://github.com/waxz/plc-coding/releases).
2. **Unblock it before you unpack it:** right-click the zip, **Properties**, tick **Unblock**, **OK**. The files are not signed, and Windows holds back unsigned files that are marked as coming from the internet. In PowerShell, the same is:

   ```powershell
   Unblock-File "$HOME\Downloads\plc-proof-bridge-*-windows.zip"
   ```

3. Unpack it into a folder that stays, and start `install.exe` in it.

Already unpacked without that? Unblock `install.exe` itself in the same way; installing then unblocks the rest. If there is no **Unblock** in the properties, the zip has no such mark.

**In its window:**

1. **This PC** shows which TIA Portal versions it found, and what is missing (Openness group, Python, .NET SDK).
2. **Port** is where the bridge listens, on this PC only: `127.0.0.1`.
3. **Access token** is for the extension's field **Bridge token**, under **TIA Portal**. It is the bridge's only login.
4. **Authenticator:** scan the QR code with an authenticator app on your phone, and try its code. With such a code you can confirm changes to a PLC from the editor.
5. Click **Install**. Then, in the tab **Bridge**, click **Start**.

**The tab Bridge** starts and stops the bridge and shows its log; the window has to stay open while you use the bridge. It says which version runs, and when that isn't the one in this package. Before a start you choose whether downloads are allowed, whether the editor may confirm with the authenticator's code, and what needs no confirmation. Start `install.exe` again at any time: it opens on this tab once the bridge is installed.

Run it again to change the port, or to see the token or the QR code. Without a window, `install-bridge.cmd` does the same (`.\install-bridge.cmd -Port 8765`). Windows says that `install-bridge.ps1` "is not digitally signed" when you run that file itself; the `.cmd` files start the scripts without changing any setting of Windows.

If the package has no `tia.exe`, this compiles it, which needs the .NET SDK ([why](docs/design/releases.md#tiaexe)). In the repository, run `scripts\install-bridge.ps1` instead.

To start it without this window, in PowerShell:

```powershell
.\start-bridge.cmd
```

(In the repository this is `scripts\start-bridge.ps1`.)

More: [update and options](docs/design/tia-pc.md), [access from another network](docs/design/deploy.md), [roles](vscode/README.md#who-may-do-what).

## Use it

1. **Open** a project folder, for example [`examples/two-plcs`](examples/two-plcs/README.md), and click the PLC Proof icon at the left. For your own project, import it from TIA Portal or create a PLC under **Project**.
2. **Write** blocks, data types and tags. Right-click a file under **Project** for the ladder view, live values, or **Add to the AI Chat**.
3. **Verify:** check the program, run its tests, start the simulation. Right-click a test to run or edit it. If the port of a simulation is taken, choose another with **Port of the Simulation…**.
4. **Ask** the assistant with the bar at the top. You allow each change it makes to a file.
5. **TIA Portal:** connect to the bridge, then compare, merge, push and compile.
6. **PLC:** deploy. You see what will be loaded, a person confirms, and files, TIA project and PLC are compared at the end. **Source version…** then says at any time, in a second, whether the PLC runs your files.
7. **Monitor** the PLC with watch tables, trends and live values in the code.

In detail: [the extension's manual](vscode/README.md).

## Who may change a PLC

Loading a PLC or writing a value waits for a person, for PLCSIM as for a real one. The exception is OPC UA or S7 writes, when a person has freed them. AI tools can change only the simulation. [The rules, and what enforces them](docs/safety.md).

## In this repository

| Folder | What is in it |
|---|---|
| [`vscode/`](vscode/README.md) | the VS Code extension |
| [`softplc/`](softplc/README.md) | the engine that runs, sanitizes and profiles a program; it also works on its own |
| [`workbench/`](workbench/README.md) | `tia.exe` (TIA Portal on the command line), the bridge, and `sclang`, the checker and language server |
| [`plugins/`](plugins/scl-language-server/README.md) | the language server as a Claude Code plugin |
| [`login-server/`](login-server/README.md) | users and licenses, on Cloudflare |
| [`examples/`](examples/README.md) | small PLC projects to try |
| [`scripts/`](scripts/) | [build, install, update, start the bridge, pack a release](docs/design/tia-pc.md#scripts) |
| [`docs/design/`](docs/design/README.md) | design documents, and [how releases are built](docs/design/releases.md) |
| [`docs/`](docs/index.md) | [the research](docs/research.md): market survey, competitor analyses, business plan; also as [web pages](https://waxz.github.io/plc-coding/) |
