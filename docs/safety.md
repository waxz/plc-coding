# Who may change a PLC

| Target | Read | Write tags | Download |
|---|---|---|---|
| **Real PLC**, a lab PLC included | yes | only after **a person confirms** | only after **a person confirms** |
| **PLCSIM Advanced** instance on the TIA PC | yes | the same as a real PLC (bridge default `--confirm all`); with `--confirm real`, without asking | the same; downloads need the bridge started with `--downloads` |

PLCSIM is treated like a real PLC by default, so tests behave as they would on the machine. A real PLC kept in the lab for testing is simply a real PLC.

Connecting and reading do not check whether an address is a simulator: that took Windows about 5 seconds each time. It is looked up only for a download, and for a write with `--confirm real` or by a user with the role `engineer`.

A person confirms in a window on the Windows PC's own screen. It shows exactly what will run: each tag with its current and new value, every write of a script, or the project, PLC, address and complete tia-cli command of a download. **Allow** or **Deny**: Deny has the focus, and Esc, closing the window, or no answer within 5 minutes all refuse. The confirmation cannot be given over the bridge, so neither a remote client nor an AI assistant can approve its own request. For writes, the person may allow a single write or all writes on that connection for 10 minutes.

**OPC UA or S7 writes without a confirmation each.** A user can switch the confirmations off for the own login, for each of the two by itself (with the bridge's token: for everybody who uses it). Switching it on is confirmed by a person in the same way; it lasts 8 hours, or until it is switched off or the bridge ends. Started with `-OpcUaWrites auto`, the bridge confirms no OPC UA write at all; `-S7Writes auto` is the same for S7.

**S7 writes from the editor's machine, past the bridge.** On a Monitor page, **Direct IP** with **S7** writes to a PLC that this machine reaches by itself. The editor asks before each write, or the person frees them for 8 hours, for that address and that window. No role is checked and nothing is logged, and only PUT/GET access on the PLC allows it at all: leave that off at a real PLC where this must not happen. The AI's tools cannot use this way.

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
4. **In the UI:** the VS Code extension asks before every download; TIA Portal asks its own questions. An AI connected to the extension (its chat, or another program over MCP) has one tool that gets this far, `deploy`. It starts the extension's own Deploy, which asks the person in a dialog of the editor before the TIA project or the PLC is changed; that answer counts for this one download to this one address. The bridge's confirmation at its PC stays as it is. The dialog is no lock against an AI that controls the editor's computer itself: the bridge's window is.

Only the bridge is reachable over HTTPS, through a Cloudflare Tunnel guarded by Cloudflare Access and the bridge's token; see [`deploy.md`](design/deploy.md). The workflow (`python -m plcc pull | verify | status | push | compile | deploy`) and its vendor adapters are described in [`architecture.md`](design/architecture.md) (system design) and [`siemens-adapter.md`](design/siemens-adapter.md) (the Windows side). Safety (F) programs are out of scope.
