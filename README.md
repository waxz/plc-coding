# plc-coding: a safety-first AI assistant for PLC programming

One repository for the research (survey, competitor analysis, business plan) and the working prototype (`workbench/`). In the plan, a human programmer authors every change. The AI drafts and checks, and never downloads to a PLC.

The research material is from public vendor documentation and public forums, read in December 2026. No competitor product was installed or tested, and no vendor was contacted. Vendor claims are marked as claims. The prototype in `workbench/` is our own and was run against TIA Portal V21 and PLCSIM Advanced V8.

## Build and install

Get the repository, then run what you need from its root. Each part works on its own.

```bash
git clone https://github.com/waxz/plc-coding.git
```

**VS Code extension** (needs Python 3.9 or newer; [details](vscode/README.md#install-it)). On Ubuntu:

```bash
./scripts/install-extension.sh
```

On Windows:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install-extension.ps1
```

**Users and licenses:** the [login server](login-server/README.md), for Cloudflare Workers or Pages, with an admin page, decides who may use the extension and until when. It is optional.

**Log in to the bridge** (once, when the extension uses one): add yourself on the TIA PC with `.\scripts\bridge-user.ps1 add <name> engineer` ([what each role may do](vscode/README.md#who-may-do-what), and [who did what](vscode/README.md#who-did-what)), then click the **Login** row under **TIA PC** in the extension's side bar and type the name and password. Or use the bridge's token: `Get-Content $env:LOCALAPPDATA\plc-coding\bridge.token | Set-Clipboard` copies it on the TIA PC. [Login settings](vscode/README.md#log-in-to-the-bridge-the-token).

**`tia.exe` and the HTTP bridge** (on the Windows PC with TIA Portal V21; [requirements and options](workbench/README.md#build)):

```powershell
powershell -ExecutionPolicy Bypass -File workbench\build-windows.ps1
```

**Claude Code plugin** (language server for SCL and LAD; [details](plugins/scl-language-server/README.md#install)). In Claude Code:

```
/plugin marketplace add waxz/plc-coding
/plugin install scl-language-server@plc-coding
```

**softplc** needs no build: run it from its folder ([usage](softplc/README.md#use)). **Slides:** see [`slides/README.md`](slides/README.md#build).

## Update and run (TIA PC)

From the repository root, in PowerShell: pull, build `tia.exe`, start the bridge. It stops if the pull or the build fails; stop a running bridge (Ctrl+C) first.

```powershell
.\scripts\update.ps1
```

The same by hand (with `;`, later commands run even if an earlier one fails):

```powershell
git pull; cd workbench; .\build-windows.ps1 -SkipTests; .\remote\start-bridge.ps1 -Downloads -RemoteApproval totp -Confirm all
```

| Bridge option | Does |
|---|---|
| `-Downloads` | allows downloads; each one to a PLC or PLCSIM still waits for a person |
| `-RemoteApproval totp` | that person may also allow from the editor, with the code from an authenticator app |
| `-Confirm all` | PLCSIM is confirmed like a real PLC (the default) |
| `-OpcUaWrites auto` | no OPC UA write is confirmed by anybody, at real PLCs either. Without it each user can switch that for the own login, in the editor, confirmed once |

| Script in [`scripts/`](scripts/) | Does |
|---|---|
| `update.ps1` | the steps above; `-Extension` also reinstalls the VS Code extension, `-NoBridge` only pulls and builds |
| `update.sh` | Ubuntu: `git pull`, then reinstall the extension |
| `start-bridge.ps1` | starts the bridge with the three options above; any option you give replaces all three |
| `install-extension.ps1`, `.sh` | installs the VS Code extension |

## Contents

| Folder | What is in it |
|---|---|
| [`workbench/`](workbench/) | **The prototype** (merged from `tia-dev`, history kept): `tia.exe`, a command line over TIA Portal V21 Openness (C#), its Python API, the offline SCL checker and language server `sclang`, and a web monitor. See [`workbench/README.md`](workbench/README.md) |
| [`vscode/`](vscode/) | **The VS Code extension** for the prototype (any VS Code-family editor, also over SSH). Install with `./vscode/install.sh` on Ubuntu or `vscode\install.ps1` on Windows. See [`vscode/README.md`](vscode/README.md) |
| [`softplc/`](softplc/) | **PLC Proof: run, sanitize and profile a TIA program without TIA or a PLC**, kept apart so it can be released on its own: it runs a project folder's SCL, and LAD translated to SCL, on any machine. Test scripts run in simulated time, tags are served over OPC UA as PLCSIM names them, and extensions add plant models, devices and technology objects. A first check before TIA and PLCSIM. See [`softplc/README.md`](softplc/README.md) |
| [`examples/`](examples/) | **Example projects**: small PLC programs to open, verify and simulate. Start with [`motor`](examples/motor/README.md) |
| [`docs/`](docs/) | **The GitHub Pages site**: every report as a web page (start at [`docs/index.md`](docs/index.md)) |
| [`slides/`](slides/) | **Slide source**: `deck.md` (Markdown) and `deck.typ` (Typst), built into [`docs/slides/`](docs/slides/) (HTML viewer and PDF) by `build.py` |
| [`docs/reports/`](docs/reports/) | Technical due-diligence reports on TIA MCP (Beneš Automation), T-IA Connect, AnyAutomation Studio and Coilmind (each compared with TIA MCP), plus a cross-product note on workflow, roles and assurance |
| [`deck/`](deck/) | The competitor analysis and business plan slide deck (69 slides, including a 9-slide "Voice of the market" section). The readable version with speaker notes is [`docs/deck-outline.md`](docs/deck-outline.md); `slides/*.html` is the source |
| [`market_survey/`](market_survey/) | How PLC engineers talk about AI: 1,326 posts and comments from 31 r/PLC threads (2023–2025). It holds a hand-labelled validation sample of 151 comments, pain weights with bootstrap ranges, a pain-weighted re-rating of each product, with the scripts and data. The report is [`docs/market-survey.md`](docs/market-survey.md) |
| [`docs/business-plan-guidance.md`](docs/business-plan-guidance.md) | Business-plan and competitive-analysis guidance (CMU Swartz Center and others), with a check of the deck against it |

## Reports
- [Coding with an AI assistant in PLC Proof: workflow, verification, permission boundary](docs/reports/ai_coding_workflow_and_permission_boundary.md)
- [TIA MCP technical due diligence](docs/reports/tia_mcp_benesl_automation_technical_due_diligence_report.md)
- [T-IA Connect vs TIA MCP](docs/reports/t_ia_connect_vs_tia_mcp_technical_due_diligence_comparison.md)
- [AnyAutomation Studio vs TIA MCP](docs/reports/anyautomation_studio_vs_tia_mcp_technical_due_diligence_comparison.md)
- [Coilmind vs TIA MCP](docs/reports/coilmind_vs_tia_mcp_technical_due_diligence_comparison.md). This one rests on weaker evidence, because the vendor site blocks automated access.
- [AI in TIA Portal: workflow, roles and assurance across four products](docs/reports/ai_in_tia_portal_workflow_roles_and_assurance_across_four_products.md)

The reports were exported from editable documents. Diagrams are kept as text, and links between reports point to the original claude.ai documents.

## Safety boundary: who may change a PLC

| Target | Read | Write tags | Download |
|---|---|---|---|
| **Real PLC**, a lab PLC included | yes | only after **a person confirms** | only after **a person confirms** |
| **PLCSIM Advanced** instance on the TIA PC | yes | the same as a real PLC (bridge default `--confirm all`); with `--confirm real`, without asking | the same; downloads need the bridge started with `--downloads` |

PLCSIM is treated like a real PLC by default, so tests behave as they would on the machine. A real PLC kept in the lab for testing is simply a real PLC.

Connecting and reading do not check whether an address is a simulator: that took Windows about 5 seconds each time. It is looked up only for a download, and for a write with `--confirm real` or by a user with the role `engineer`.

A person confirms in a window on the Windows PC's own screen. It shows exactly what will run: each tag with its current and new value, every write of a script, or the project, PLC, address and complete tia-cli command of a download. **Allow** or **Deny**: Deny has the focus, and Esc, closing the window, or no answer within 5 minutes all refuse. The confirmation cannot be given over the bridge, so neither a remote client nor an AI assistant can approve its own request. For writes, the person may allow a single write or all writes on that connection for 10 minutes.

**Confirming from the editor** (the PC's bridge started with `-RemoteApproval`). The window on the PC still appears; the first answer decides:

| Mode | Who can allow from the editor |
|---|---|
| `off` (default) | nobody: only the window on the PC |
| `totp` (recommended) | a person with the 6-digit code from the authenticator app on their phone. The secret stays on the PC and is never sent out, so an AI agent on the editor's machine, which can read everything the editor can, still cannot allow. Each code works once; 5 wrong codes lock remote approval for 5 minutes; denying needs no code |
| `open` | anyone holding the bridge's tokens, an AI agent on the editor's machine included |

Which PLC counts as which:
- **PLCSIM:** a running PLCSIM Advanced instance on the PC owns the address, **and** Windows routes that address to the PLCSIM virtual adapter or to an unbridged loopback adapter (`Find-NetRoute`). Windows' routing decides where IP traffic goes, not the interface a request names: on the first deployment, TIA reached the simulator through all four adapters, Wi-Fi and VPN included.
- **Download through the softbus:** the `PLCSIM` interface isn't IP and reaches only simulators.
- **Real:** everything else, and anything that can't be determined.

**The layers:**
1. **The bridge** (`workbench/python/bridge/plc.py`, `server.py`):
   - classifies the target and asks the person;
   - refuses raw `download` commands;
   - offers downloads only when started with `--downloads`.
2. **tia-cli remote mode** (`src/Remote.cs`): refuses download unless the bridge started it with `--allow-download`.
3. **Outside the bridge**, as before:
   - `tia download`, `Plc.download()` and the web monitor's S7 writes refuse to run when an AI agent started the process (`CLAUDECODE`; in Python also Kilo Code's `KILO_CLIENT`; `human_only.py`);
   - `.claude/settings.json` denies those commands to Claude Code.

   The bridge's own `download` is deliberately not denied, because the person at the PC is its gate.
4. **In the UI:** the VS Code extension asks before every download; TIA Portal asks its own questions.

Only the bridge is reachable over HTTPS, through a Cloudflare Tunnel guarded by Cloudflare Access and the bridge's token; see [`workbench/docs/deploy.md`](workbench/docs/deploy.md). The workflow (`python -m plcc pull | verify | status | push | compile | deploy`) and its vendor adapters are described in [`workbench/docs/architecture.md`](workbench/docs/architecture.md) (system design) and [`workbench/docs/siemens-adapter.md`](workbench/docs/siemens-adapter.md) (the Windows side). Safety (F) programs are out of scope.

## Not included
- **Vendor screenshots and copies of vendor websites.** These are third-party material. The deck slides reference them as `/_blob/...` images, which do not resolve here; see each slide's source line for the vendor page.
- **The raw text of the Reddit comments.** `market_survey/threads_index.csv` lists the threads and `extract.py` rebuilds the dataset from Internet Archive copies.

## Rendering the deck
The slides are 1920×1080 HTML sections styled by `deck/deck.css`, ordered by `deck/deck.json`. The robot_studio simulator screenshots in `deck/images/` are our own. Survey charts are referenced as `/_blob/...` in the slides; the same PNGs are in `market_survey/figures/`.
