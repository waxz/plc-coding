# Deploy guide: TIA PC, Cloudflare Tunnel, and the machines that use them

This guide sets up the Windows PC with TIA Portal as plc-coding's Siemens backend, reachable over HTTPS through a Cloudflare Tunnel. How the parts work is in [siemens-adapter.md](siemens-adapter.md), and the system around them in [architecture.md](architecture.md).

> **Before anything else: get approval.** This makes an engineering station that can reach PLCs reachable from the internet, behind Cloudflare Access and two tokens. The plant's IT/OT owner must agree to it, and it must fit the site's remote-access policy (for example IEC 62443 zones and conduits). Where the site requires its own VPN or jump host, skip part C and reach the bridge through that.

> **Not yet run end to end.** The scripts and this guide were written and tested on Linux against a stand-in for `tia.exe`. The first deployment is also the first real test: work through [Acceptance](#e-acceptance) and note in [Status](architecture.md#status) what happened.

## Overview

| Part | Where | Once or each time | Takes |
|---|---|---|---|
| A. Build and install tia-cli, prepare the bridge | Windows PC | once, and after each update | 10 min |
| B. Start the bridge | Windows PC | after each sign-in | 1 min |
| C. Cloudflare Tunnel and Access | PC and Cloudflare dashboard | once | 30 min |
| D. Client machine | Linux, macOS or Windows | once per machine | 5 min |
| E. Acceptance | both | once, and after changes | 20 min |
| F. PLC tests: deploy, tags, scripts | both | per test | — |

## A. Windows PC: build and install

**Needs:**
- Windows 10/11 with TIA Portal V21, Openness included;
- the .NET SDK (not only the runtime);
- Python 3.9 or newer;
- git;
- your user in the local group **Siemens TIA Openness**. After adding it, sign out and in.

```powershell
git clone git@github.com:waxz/plc-coding.git
cd plc-coding\workbench
Set-ExecutionPolicy -Scope Process Bypass        # if PowerShell refuses to run scripts
.\build-windows.ps1
```

`build-windows.ps1` stops at the first missing prerequisite and says what to install. It then:
1. builds `tia.exe` and `tia.core.dll` (Release) and runs the C# tests;
2. runs the Python tests, against a stand-in, without TIA Portal;
3. installs to `C:\Tools\tia`, keeping an identical `tia.exe`, so TIA's approval stays;
4. runs `tia.exe info`. **The first time, TIA Portal asks whether to allow `tia.exe`: answer "Yes to all".** It cannot be answered remotely;
5. creates `C:\tia-remote` and `C:\Projects`;
6. creates the bridge token once, readable by you only, in `%LOCALAPPDATA%\plc-coding\bridge.token`, and **prints it once.** Keep it in a password manager, and never paste it into a chat, ticket or log;
7. writes the bridge settings to `%LOCALAPPDATA%\plc-coding\bridge.json`.

Both stay **outside the roots**. The remote side may write inside the roots, and `bridge.json` names the program `start-bridge.ps1` runs. A token or settings file left in `C:\tia-remote` by an earlier version is moved or removed.

**Options:**

| Option | Default | Use |
|---|---|---|
| `-Destination` | `C:\Tools\tia` | where `tia.exe` is installed: a folder only you or administrators can write to |
| `-Root` | `C:\tia-remote;C:\Projects` | the folders the remote side may use; the first is the work folder |
| `-TiaVersion` | `21` | another installed TIA version (the Openness API differs between versions) |
| `-SkipTests`, `-SkipPythonTests` | off | faster rebuilds |

**Projects:** projects that plc-coding should reach must lie under a root, for example `C:\Projects\Line1\Line1.ap21`. Use **a copy** for the first runs (see Acceptance).

## B. Windows PC: start the bridge

```powershell
.\remote\start-bridge.ps1                 # Ctrl+C stops it
```

- **Run it at the desktop** of the user who approved `tia.exe`. TIA Portal may need a desktop session; running the bridge as a Windows service has not been tried.
- **It listens on `127.0.0.1:8765` only.** It starts TIA Portal at the first request, without a window, and keeps it running.
- **To start it at each sign-in, optionally,** register a task that runs in your session:
  ```powershell
  $action = New-ScheduledTaskAction -Execute powershell.exe -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$PWD\remote\start-bridge.ps1`""
  Register-ScheduledTask -TaskName 'plc-coding bridge' -Action $action -Trigger (New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME)
  ```
  Remove it with `Unregister-ScheduledTask 'plc-coding bridge'`.

**Check it on the PC itself:**
```powershell
$token = (Get-Content "$env:LOCALAPPDATA\plc-coding\bridge.token").Trim()
Invoke-RestMethod http://127.0.0.1:8765/v1/health -Headers @{ Authorization = "Bearer $token" }   # ok, tia, lease
Invoke-RestMethod http://127.0.0.1:8765/v1/health                                                 # must fail: 401
```

## C. Cloudflare Tunnel and Access

**Needs:** a Cloudflare account with a domain (zone), and Zero Trust enabled.

1. **Create the tunnel** on the PC:
   ```powershell
   winget install --id Cloudflare.cloudflared
   cloudflared tunnel login                         # browser: pick the zone
   cloudflared tunnel create tia-pc                 # prints the tunnel id, writes %USERPROFILE%\.cloudflared\<id>.json
   cloudflared tunnel route dns tia-pc tia-pc.example.com
   ```
2. **Create the Access application** (dashboard → Zero Trust → Access → Applications → Add → Self-hosted):
   - **Hostname:** `tia-pc.example.com`, with a short session duration, for example 8 hours.
   - **Policy for programs:** action **Service Auth**, include the service token from step 3.
   - **Policy for people, only if wanted:** action Allow, include named email addresses only.
   - **AUD tag:** note it (the application's overview), and your **team name** (Zero Trust → Settings).
3. **Create the service token** (Access → Service credentials → Service tokens → Create). Keep the **Client ID** and **Client Secret**; the secret is shown once. Set its duration and a renewal date.
4. **Configure the tunnel.** Copy `workbench\remote\cloudflared.example.yml`, and fill in the tunnel id, hostname, team name and AUD tag. It publishes the bridge only, and has cloudflared check the Access login before any request reaches it:
   ```powershell
   $dir = 'C:\Windows\System32\config\systemprofile\.cloudflared'
   New-Item -ItemType Directory -Force $dir
   Copy-Item .\remote\cloudflared.example.yml "$dir\config.yml"          # then edit it
   Copy-Item "$env:USERPROFILE\.cloudflared\<id>.json" $dir
   cloudflared tunnel --config "$dir\config.yml" ingress validate
   ```
5. **Install it as a service,** from an administrator prompt: `cloudflared service install`. In the dashboard, the tunnel shows as Healthy.

**Never publish more than the bridge:**
- not `tia.exe serve` as raw TCP, which has no login;
- not the web monitor, which writes to PLCs over PUT/GET and has no login;
- not remote desktop.

## D. Client machine (Linux, macOS, Windows)

```bash
git clone git@github.com:waxz/plc-coding.git
cd plc-coding/workbench/python            # Python 3.9+, standard library only
python -m bridge login https://tia-pc.example.com     # asks for the three secrets, input not shown; then checks
python -m plcc pull ~/plc/line1 --project 'C:\Projects\Line1\Line1.ap21' --via https://tia-pc.example.com
```

- **`login`** asks for:
  - the bridge token (from A, step 6);
  - the Access service token's client id (ending in `.access`) and secret (from C, step 3).

  It saves them to `~/.config/plc-coding/credentials.json` with mode 600, one entry per bridge, and then runs the health check. Run it in a terminal of your own: it refuses to run without one, so the secrets do not pass through an AI assistant or a log.
- **Users instead of the shared token:** `.\scripts\bridge-user.ps1 add <name> <role>` on the PC, then `python -m bridge login <url> --user <name>` on the client, after the login above has stored the Access secrets. The PC keeps a scrypt hash of the password (`%LOCALAPPDATA%\plc-coding\bridge.users.json`); the client keeps a login that ends after 30 days without use. The bridge checks the user's role for every request ([roles](https://github.com/waxz/plc-coding/blob/main/vscode/README.md#who-may-do-what)) and logs who did what ([activity](https://github.com/waxz/plc-coding/blob/main/vscode/README.md#who-did-what)). `-TokenRole viewer` keeps the shared token from changing anything.
- **`python -m bridge check <url>`** repeats the check, and names what fails: bridge token, Access service token, or tunnel/bridge down. **`python -m bridge forget <url>`** removes the entry.
- **The client reads the file** whenever `PLC_BRIDGE_TOKEN`, `CF_ACCESS_CLIENT_ID` and `CF_ACCESS_CLIENT_SECRET` are not set; those variables win when they are. A credentials file that others can read is refused.
- **Never in the repository** or a shared shell history; keep a copy in a password manager.
- **For Claude Code,** install the language-server plugin: `/plugin marketplace add waxz/plc-coding`, then `/plugin install scl-language-server@plc-coding` (see `plugins/scl-language-server/README.md`). It needs only the files and no connection.
- **VS Code, Antigravity, Cursor** (locally, or over SSH on this machine): run `./vscode/install.sh` (Windows: `.\vscode\install.ps1`) from the repository root, then **Developer: Reload Window**. It builds the extension and installs it into an editor it finds, the editor server of a remote window included, asking which when there are several; see `vscode/README.md`. Open a pulled project folder: SCL, LAD/FBD XML and tag tables get the offline checker's findings as you type. To use TIA from that editor, run **TIA SCL: Set Bridge URL…** (`https://tia-pc.example.com`), then **Log In to Bridge…**. Leave the URL empty when the editor runs on the TIA PC itself. See `../vscode/README.md`, "Where TIA Portal runs".

## E. Acceptance

Use **a copy** of a project under `C:\Projects` for this. Stop at the first step that fails, and note what happened.

| # | Where | Do | Expect |
|---|---|---|---|
| 1 | PC | `.\build-windows.ps1` | ends with "Done." and no problems listed |
| 2 | PC | `C:\Tools\tia\tia.exe info` | API V21, your user in the group, no question from TIA |
| 3 | PC | the two health checks of part B | the first answers, the second gives 401 |
| 3a | client | `file get bridge.token` and `file put backups/x` through `HttpTia` | both 403: the file channel reaches `plc-coding/` session folders only |
| 4 | client | `curl -s https://tia-pc.example.com/v1/health -H "Authorization: Bearer $PLC_BRIDGE_TOKEN"` (no Access headers) | refused by Access: a login page or 403, never the bridge's answer |
| 5 | client | the same, with `-H "CF-Access-Client-Id: $CF_ACCESS_CLIENT_ID" -H "CF-Access-Client-Secret: $CF_ACCESS_CLIENT_SECRET"` | `{"ok": true, ...}` |
| 6 | client | `python -m plcc pull ~/plc/copy --project 'C:\Projects\Copy\Copy.ap21' --via https://tia-pc.example.com` | hardware and software files, a manifest; the first pull waits about 30 s for TIA Portal |
| 7 | client | `python -m plcc verify ~/plc/copy` | findings, if any, name files under `software/`; no crash |
| 8 | client | change one line of an SCL source, `plcc status`, then `plcc push --dry-run` | exactly that file is listed |
| 9 | client | `python -m plcc push ~/plc/copy` | a backup under `C:\tia-remote\backups`, then import and save; in TIA Portal the block shows the change |
| 10 | client | `python -m plcc compile ~/plc/copy` | TIA's messages, the same as compiling in TIA Portal |
| 11 | client | break the SCL source on purpose, then push; then push `--force` | the plain push is refused by verify (nothing sent); with `--force`, TIA's compile error stops the push and nothing is saved |
| 12 | client | `python -c "from bridge.client import HttpTia; t=HttpTia('https://tia-pc.example.com'); t.run('download','--mode','PN/IE','--interface','PLCSIM','--yes')"` | `HTTP 403 download is not available over the bridge` |
| 13 | PC | stop the bridge, run 5 again | an error from Cloudflare (502), not a hang |

**First run, 2026-12-27 (ModularDemo):** steps 3 to 13 passed after the fixes they led to: Cloudflare's bot check (error 1010) refusing the Python client; the file channel reaching the token; the token moved instead of rotated; and push saving code that did not compile. The first pull took 76 s with TIA Portal starting; push 12 s; compile 11 s.

Things to watch and record:
- the time of the first pull;
- whether TIA Portal starts without a desktop;
- any SimaticML element in a real LAD/FBD export that `sclang` does not know. Add those exports to `workbench/samples/` as tests.

## F. PLC tests: deploy code, then interact with the PLC

**On the PC:**
1. **Start the bridge with downloads on:** `.\remote\start-bridge.ps1 -Downloads`.
   - Downloads to PLCSIM go ahead.
   - **For a real PLC, a window appears on this screen.** Type the PLC's address and press Allow, or Deny. Nothing real changes without that.
2. **Start a PLCSIM Advanced instance** for the test PLC, in **TCP/IP** mode for OPC UA.
3. **Enable the server you'll use** in the PLC's properties in TIA Portal: OPC UA server, or "Permit access with PUT/GET communication" for S7. Then download once.

**On your machine:**
```bash
B=https://tia-pc.example.com
python -m bridge instances $B                                            # PLCSIM instances and their addresses
python -m plcc deploy ~/plc/copy --device PLC1 --interface PLCSIM --changes --allow-stop   # push, compile, download
python -m bridge read  $B --address 192.168.0.130 '"Data".speed' '"Data".run'              # OPC UA, by symbol
python -m bridge read  $B --protocol s7 --address 192.168.0.130 %MW10 %M0.0                # S7, by address
python -m bridge write $B --address 192.168.0.130 '"Cmd".start=true'
python -m bridge test  $B --address 192.168.0.130 tests/start_stop.txt                     # set / expect / wait
```

**First run, 2026-12-27:** [examples/motor](https://github.com/waxz/plc-coding/blob/main/examples/motor/PLCSIM.md) was deployed to PLCSIM Advanced V8, and its OPC UA test passed, 13 of 13 steps. What it took:
- **Interface:** PLCSIM in "TCP/IP Single Adapter" mode on **Loopback** is reached through **"Microsoft KM-TEST Loopback Adapter"**, not the PLCSIM virtual adapter. `python -m bridge reach` tries every interface.
- **CPU:** the project's CPU must match the instance's, type and firmware. A 1513 project was refused by a 1511 instance. A 1511 at **V2.9** needs a password for confidential configuration data before OPC UA or certificates compile, so **V2.6** was used.
- **OPC UA array elements** are numbered from 0 by the CPU's server, whatever the declared bounds: `"DB".a[0]` is the first element of an `Array[1..4]`.
- **OPC UA licence:** enabling the OPC UA server also needs a runtime licence choice (`OpcUaPurchasedLicense`), or the hardware compile fails. `plcc compile --hardware` shows that.
- **First download to an instance that ran something else:** `--answer ResetModule=DeleteAll --answer OverwriteSystemData=Overwrite --trust-plc`.
- **Ladder as SimaticML:** V21 refuses a block without `<Namespace />` in its attributes.

**Confirming from the editor, optionally:**
1. **Start the bridge** with `.\remote\start-bridge.ps1 -Downloads -RemoteApproval totp`. The first start writes an authenticator secret to `%LOCALAPPDATA%\plc-coding\approval.totp`, readable by you only and outside the bridge's folders, and prints the key.
2. **Add the key to an authenticator app on your phone:** Google Authenticator, Microsoft Authenticator or Authy, time-based, 6 digits.
3. **In the editor,** a real-PLC request then appears as a dialog. Allow asks for the code. The PC's window still appears too, and the first answer decides.

`-RemoteApproval open` takes answers without a code. Anyone with the bridge's tokens can then allow, an AI agent on the editor's machine included.

**Who is asked:** by default (`-Confirm all`) every download and write needs a person, PLCSIM included. Start the bridge with `-Confirm real` to let PLCSIM go ahead for fast simulator runs; real PLCs, a lab PLC included, are always confirmed.

**Check the safety:**
- a write or download to an address that **no** PLCSIM instance owns must bring up the window on the PC;
- **Deny** must give `denied: ...` here, with nothing changed.

The web monitor shows trends while tests run.

## Operations

| Task | How |
|---|---|
| Update | `git pull`, then `.\build-windows.ps1`; restart the bridge. `tia.exe` stays identical, so no new approval |
| Rotate the bridge token | `.\build-windows.ps1 -SkipTests -RotateToken` (prints the new token once), restart the bridge, then on each client `python -m bridge login <url>` with the new token. An upgrade from an older version **moves** the old token rather than replacing it: rotate after upgrading if the old one may have leaked |
| Who may log in with a password | `.\scripts\bridge-user.ps1 list`, `role <name> <role>`, `add <name>` (again for a new password), `remove <name>`; the last two end that user's logins. No restart |
| Rotate the Access service token | dashboard: create a new one, update the policy and the clients, then revoke the old one |
| See who did what | `python -m bridge activity <url>`, or **Activity** in the editor; on the PC `py -m bridge.activity verify` |
| See who connected | Cloudflare dashboard → Zero Trust → Logs → Access; the bridge's console shows each request |
| Stop remote access now | stop the bridge (Ctrl+C), or `cloudflared service uninstall`, or delete the tunnel in the dashboard |
| Backups made by push | `C:\tia-remote\backups\<project>-before-push-<time>`; retrieve one with `tia.exe project retrieve` |
| Disk | `C:\tia-remote\plc-coding\` holds files of open sessions; they are removed when a session closes, and leftovers can be deleted while the bridge is stopped |

## Troubleshooting

| Symptom | Likely cause | What to do |
|---|---|---|
| `build-windows.ps1`: "no Openness API" | Openness not installed with TIA Portal | add it in the TIA Portal setup |
| `tia.exe info`: user not in group | sign-in older than the group change | sign out and in |
| Commands hang the first time | TIA's approval dialog is waiting at the desktop | answer it at the PC; then `tia.exe` stays approved |
| `the TIA session failed` | TIA Portal ended or could not start (licence, no desktop session) | run the bridge at the desktop; check licences in the Automation License Manager |
| HTTP 401 | wrong or missing bridge token, or the login has ended | log in again; `PLC_BRIDGE_TOKEN`, if set, must match `bridge.token` |
| HTTP 409 on lease | another client holds the lease; the message names its program, machine and user | let it finish, choose **Release TIA Portal** in that editor, or close that program; a crashed one loses it after 10 min. A monitor from before 0.46.3 holds it as long as it runs |
| `denied: ...` on a write or download | the target is real, and nobody confirmed at the PC (or the bridge has no desktop) | confirm in the window on the PC; check that `instances` lists the simulator's address |
| `downloads are off on this bridge` | the bridge was not started with `-Downloads` | restart it with `.\remote\start-bridge.ps1 -Downloads` |
| The network is slow, connections drop, or devices are missing | packet loss, a duplex mismatch, a broadcast storm or loop, a duplicate IP, a PLC answering slowly, PROFINET frames delayed | `python -m bridge capture <url> --adapter NAME --seconds 60` (passive), `python -m bridge netscan <url> SUBNET` (a person confirms on a real network); see `docs/design/netdiag.md` |
| A PLC's TCP client (TCON) gets 16#80C6, 16#80C4 or 16#80C5 | 80C6: no path to that address. 80C4: wrong IP or a firewall. 80C5: nothing listens there. On PLCSIM Advanced: the server address must be the PC's PLCSIM Virtual Ethernet Adapter address, not the loopback adapter's | `python -m bridge diagnose <url> --plc IP --client '"DB".client'` (a TcpFrame client), or `--server IP --port N [--status 16#80C6]`: reads only, and names the likely cause |
| OPC UA: connection refused, or `BadNodeIdUnknown` | OPC UA server not enabled, PLCSIM not in TCP/IP mode, or a wrong symbol | enable the server and download; symbols are written `"DB".member` |
| S7: `function refused` or wrong values | PUT/GET off, or an optimized DB | enable PUT/GET; turn optimized access off for that DB, or use OPC UA |
| A login page or 403 from Cloudflare | Access service token missing or not in the policy | `CF_ACCESS_CLIENT_ID/SECRET`; policy action must be Service Auth |
| HTTP 502 or 530 | bridge not running, or tunnel down | start the bridge; check the tunnel's health in the dashboard |
| "outside the folders this remote session may use" | the project or path is not under a root | move the project under `C:\Projects`, or add a root with `-Root` |
| Push stops, "nothing saved" | an import failed (shown above it) | fix the file; `plcc status` still lists it; push again |

## Alternative: SSH instead of HTTPS

Where SSH is the site's standard, the same `tia.exe serve --remote` runs over SSH, and the bridge is not used.
- **On the PC:** install the OpenSSH server, and pin the client's key to that one command in `authorized_keys`:
  ```text
  restrict,command="C:\Tools\tia\tia.exe serve --remote --no-save --root \"C:\tia-remote;C:\Projects\"" ssh-ed25519 AAAA... plc-coding
  ```
- **On the client:** `--via ssh:user@tia-pc`.
- **Through Cloudflare:** publish `ssh://localhost:22`, set sshd to `ListenAddress 127.0.0.1`, and put `ProxyCommand cloudflared access ssh --hostname %h` in the client's `~/.ssh/config`.
