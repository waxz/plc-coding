# Remote: plc-coding on any machine, TIA Portal on Windows

plc-coding's tools (the `plcc` workflow, the checker, the language server, VS Code, Claude Code) run on Linux, macOS or Windows. TIA Portal runs only on Windows. The bridge between them is **HTTP**: `python -m bridge.server` runs on the Windows PC, reached over **HTTPS through a Cloudflare Tunnel** guarded by Cloudflare Access.

```
 any machine                         Cloudflare                     Windows PC with TIA Portal V21
 ───────────                         ──────────                     ──────────────────────────────
 python -m plcc ...                  Access: service token    ┌──── cloudflared (dials out; checks the Access JWT)
   bridge.client.HttpTia ──HTTPS──►  or a person's login ─────┘        │
   Bearer token, lease                                                 ▼
                                                              bridge.server on 127.0.0.1:8765
                                                                (token, one lease, jobs)
                                                                       │ JSON lines
                                                                       ▼
                                                              tia.exe serve --remote --root ...
                                                                (no download; paths inside the roots)
                                                                       │ Openness
                                                                       ▼
                                                              TIA Portal → project
```

## Checks on every request
1. **Cloudflare Access:** a service token (`CF-Access-Client-Id` and `CF-Access-Client-Secret`) for programs, or a person's login. `cloudflared` itself checks the Access JWT (`originRequest.access.required`), so a request that bypasses Access never reaches the bridge.
2. **The bridge's own token:** `Authorization: Bearer ...`. It is a second key, so a mistake in the Access setup alone does not open the PC.
3. **The lease:** one client at a time works in the project. An idle lease ends after 10 minutes and its project is closed.
4. **`tia.exe serve --remote`:** download is refused (the bridge refuses it too), and paths must lie inside the roots, with no `..`. It cannot attach to a TIA Portal a person has open.

The bridge listens on 127.0.0.1 only. The PC opens no inbound port, because `cloudflared` dials out.

## The bridge's API

All JSON, all behind the token:

| Request | Answer |
|---|---|
| `GET /v1/health` | `{"ok", "tia": "running"\|"stopped", "lease"}` |
| `POST /v1/lease` | `{"lease", "idle"}`; 409 when another client holds it |
| `DELETE /v1/lease` (`X-Lease`) | closes the project, frees the lease |
| `POST /v1/commands` `{"words": [...]}` (`X-Lease`) | 202 `{"id"}`; 403 for download |
| `GET /v1/commands/<id>?wait=<s>` | `{"state": "queued"\|"running"\|"done", "reply"}`; waits at most 25 s |

A command is a job because Cloudflare ends a request after about 100 s, and starting TIA Portal or a compile can take longer. The client polls with waits of 25 s or less. Files travel as commands too (`file put/get/list/delete`, 64 MB each), so the client sends local files before a command and fetches what TIA wrote.

## Set up the Windows PC (once)

> **Get approval first.** This puts an engineering station that can reach PLCs on a path from the internet, even behind Access. The plant's IT/OT owner must agree to it, and it must fit the site's remote-access policy (for example IEC 62443 zones and conduits). Where the site requires its own VPN or jump host, run the bridge behind that instead, with the same tokens.

1. **Install `tia.exe`** outside the build folder and approve it once at the desktop. TIA Portal asks the first time, and that dialog cannot appear in a background program:
   ```powershell
   .\install.ps1 -Destination C:\Tools\tia
   C:\Tools\tia\tia.exe info          # at the desktop: answer TIA's question with "Yes to all"
   ```
2. **Create the folders.** Run `mkdir C:\tia-remote`. Projects the remote side may open must lie under a root too, for example `C:\Projects`.
3. **Create a token and start the bridge** as the user who approved `tia.exe`, signed in at the desktop. Running it as a service may not work, see *Tested, and not yet*.
   ```powershell
   cd <plc-coding>\workbench\python
   python -m bridge.server --new-token C:\tia-remote\bridge.token     # prints the token once: keep it
   python -m bridge.server --exe C:\Tools\tia\tia.exe --root "C:\tia-remote;C:\Projects" --token-file C:\tia-remote\bridge.token
   ```
4. **Create the Cloudflare Tunnel:**
   ```powershell
   winget install --id Cloudflare.cloudflared
   cloudflared tunnel login                     # in a browser: pick the zone (your domain)
   cloudflared tunnel create tia-pc             # prints the tunnel id, writes <id>.json
   cloudflared tunnel route dns tia-pc tia-pc.example.com
   ```
5. **Set up Access** (Cloudflare dashboard → Zero Trust → Access):
   - **Application:** Applications → Add → Self-hosted, hostname `tia-pc.example.com`, short session duration. Note its **AUD tag**.
   - **Policy for programs:** Service Auth, with a service token (Access → Service credentials → Service tokens). Keep its client id and secret.
   - **Policy for people, if wanted:** Allow, named email addresses only.
6. **Configure and start the tunnel:**
   - copy `workbench/remote/cloudflared.example.yml`, and fill in the tunnel id, hostname, team name and AUD tag;
   - put the config and `<id>.json` in `C:\Windows\System32\config\systemprofile\.cloudflared\`;
   - from an administrator prompt, run `cloudflared service install`.

   The tunnel publishes the bridge and nothing else.

## Set up the other machine

```bash
export PLC_BRIDGE_TOKEN=...            # the bridge's token (step 3)
export CF_ACCESS_CLIENT_ID=...         # the Access service token (step 5)
export CF_ACCESS_CLIENT_SECRET=...
cd workbench/python
python -m plcc pull ../../line1 --project 'C:\Projects\Line1\Line1.ap21' --via https://tia-pc.example.com
```

Keep these values in a password manager or a file only you can read, never in the repository.

## Use: the plc-coding workflow

```bash
python -m plcc pull    ../../line1 --project 'C:\Projects\Line1\Line1.ap21' --via https://tia-pc.example.com
python -m plcc verify  ../../line1          # offline, here: sclang on the sources, LAD/FBD and tag tables
python -m plcc status  ../../line1          # what changed since the pull
python -m plcc push    ../../line1 --dry-run
python -m plcc push    ../../line1          # backup (project archive) first, then only what changed, then save
python -m plcc compile ../../line1          # TIA's messages as log entries
```

See [architecture.md](architecture.md) for the folder layout and the adapter interface. Every step writes `logs/<time>-<step>.json`.

## Tested, and not yet

| | State |
|---|---|
| Bridge: token, lease, jobs, long waits, download refused, idle lease closing the project | tested on Linux (`test_bridge.py`), against a stand-in for `tia.exe serve` |
| `plcc` pull, verify, status, push (plan, backup, order, failure saves nothing, hardware changes), compile | tested on Linux (`test_plcc.py`), directly and through the bridge |
| `tia.exe serve --remote` (`src/Remote.cs`) | unit test in `tests/Tests.cs`; **not yet built or run**, needs the Windows PC |
| Real TIA Portal behind the bridge | **not tried.** Run the bridge in the desktop session of the user who approved `tia.exe`. As a Windows service (no desktop), TIA Portal may not start, or a licence dialog may need the desktop; to be seen |
| Cloudflare Tunnel and Access | **not tried.** The config follows Cloudflare's documentation |
| Large projects | 64 MB per file; base64 over HTTPS; to be measured |

## Safety
- **Downloads:** they still need a person at the PC, in TIA Portal or the VS Code extension there. Through the bridge, the remote side can at most change the project. `plcc push` archives the project before it changes it, and the programmer reviews the result before any download.
- **Who can connect:** whoever holds both the Access service token and the bridge token can read and change the projects under the roots. Rotate both if either leaks. Access logs show who connected.
- **What not to publish:**
  - `tia serve` as raw TCP (it has no login);
  - the web monitor (it writes to PLCs over PUT/GET and has no login);
  - remote desktop.
- **Turning it off:** stop `bridge.server`, or `cloudflared service uninstall`, or delete the tunnel in the dashboard.

## Alternative: SSH instead of HTTP

Where SSH is the site's standard, `tia.remote.RemoteTia("user@host")` (or `--via ssh:user@host`) starts `tia.exe serve --remote` over SSH instead. On the Windows PC:
- install the OpenSSH server, with `ListenAddress 127.0.0.1` when it is reached through a tunnel;
- in `authorized_keys`, pin the key to that one command:
  ```text
  restrict,command="C:\Tools\tia\tia.exe serve --remote --no-save --root \"C:\tia-remote;C:\Projects\"" ssh-ed25519 AAAA... plc-coding
  ```

Through Cloudflare, publish `ssh://localhost:22` instead of the bridge, and use `ProxyCommand cloudflared access ssh --hostname %h` on the client. The same path and download rules apply.
