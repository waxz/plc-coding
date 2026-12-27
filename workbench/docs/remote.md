# Remote: plc-coding on any machine, TIA Portal on Windows

plc-coding's tools (the checker, the language server, the VS Code extension, Claude Code) run on Linux, macOS or Windows. TIA Portal runs only on Windows. The bridge is `tia.exe serve --remote`, reached over **SSH**:

```
 Linux / macOS / Windows                       Windows PC with TIA Portal V21
 ───────────────────────                       ──────────────────────────────
 python -m tia.remote ...   ──ssh──────────►   tia.exe serve --remote --root ...
 tia.remote.RemoteTia          JSON lines        Openness → TIA Portal → project
   files go in and out          (stdin/stdout)   files only inside the roots
   with 'file put/get'                           download refused
```

- **No listener of our own.** SSH already gives keys, encryption and one port. Nothing new is opened on the network.
- **One key, one program.** On the Windows side the key may only start `tia.exe serve --remote` (a forced command), not a shell.
- **The remote session can:**
  - read, export, import and compile;
  - create, save and close projects;
  - start or stop PLCSIM through the Python tools.
- **It cannot:**
  - **download:** `tia.exe` refuses it in a remote session, because a person downloads at the machine;
  - use a path outside its roots, or with `..`;
  - attach to the TIA Portal a person has open.
- Files travel inside the same session (`file put`, `file get`, `file list`, `file delete`, up to 64 MB each), so no scp or shared folder is needed.

## Set up the Windows machine (once)

1. **Install `tia.exe`** outside the build folder, and approve it once at the desktop. TIA Portal asks the first time, and that dialog cannot appear over SSH:
   ```powershell
   .\install.ps1 -Destination C:\Tools\tia
   C:\Tools\tia\tia.exe info          # at the desktop: answer TIA's question with "Yes to all"
   ```
2. **Install the OpenSSH server:** Settings → System → Optional features → OpenSSH Server, or run:
   ```powershell
   Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0
   Set-Service sshd -StartupType Automatic; Start-Service sshd
   ```
   Allow port 22 only from the engineering network, never from the internet.
3. **Create the work folder:** `mkdir C:\tia-remote`. Projects the remote side may open must lie under a root too, for example `C:\Projects`.
4. **Add the key with a forced command.** The file is `C:\Users\<you>\.ssh\authorized_keys`, or for an administrator account `C:\ProgramData\ssh\administrators_authorized_keys`. Put this on one line:
   ```text
   restrict,command="C:\Tools\tia\tia.exe serve --remote --no-save --root \"C:\tia-remote;C:\Projects\"" ssh-ed25519 AAAA... plc-coding
   ```
   - `restrict` turns off forwarding and terminals.
   - `command=` replaces whatever the client asks for.
   - `--no-save` means nothing is saved unless the remote side asks.

## Set up the other machine

```bash
ssh-keygen -t ed25519 -f ~/.ssh/tia_remote -C plc-coding      # the .pub goes into step 4 above
cat >> ~/.ssh/config <<'CONFIG'
Host tia-pc
    HostName 192.168.10.5
    User engineer
    IdentityFile ~/.ssh/tia_remote
CONFIG
```

## Use

```bash
cd workbench/python
python -m tia.remote --host tia-pc info
python -m tia.remote --host tia-pc pull 'C:\Projects\Line1\Line1.ap21' ../../line1     # types, tags, blocks
python -m sclang.audit ../../line1                                                    # offline, here
python -m tia.remote --host tia-pc compile 'C:\Projects\Line1\Line1.ap21' Motor.scl   # TIA's own verdict
```

- `compile` imports the sources, compiles, prints TIA's messages and closes the project without saving.
- From Python:

```python
from tia.remote import RemoteTia
with RemoteTia("tia-pc", no_save=True) as tia:
    tia.run("project", "use", r"C:\Projects\Line1\Line1.ap21")
    plc = tia.plc()
    plc.blocks.export("line1/blocks")      # written on Windows, fetched here; paths in the result are local
    plc.import_sources("Motor.scl")        # sent there first
    print(plc.compile()["errors"])
```

Paths on the Windows machine, such as projects, are written as they are there. Local files are sent before a command, and what a command writes is fetched afterwards. Closing the session deletes this session's files on the Windows side.

## Tested, and not yet

| | State |
|---|---|
| Python client: sending files and folders, fetching exports, local paths in results, clean-up, `compile` command line | tested against a stand-in server (`test_remote.py`), on Linux |
| `tia.exe serve --remote`: path rule | unit test in `tests/Tests.cs`; **not yet built or run**, needs the Windows machine |
| SSH with a forced command on Windows | **not tried** |
| TIA Portal started from an SSH session | **not tried.** SSH runs programs without a desktop. Openness can run TIA Portal without its window, but whether a licence check or a dialog needs the desktop has to be seen. If it does not work, the fallback is a person-started `tia serve --remote` behind an SSH tunnel |
| Large projects | the 64 MB limit per file and base64 cost time; to be measured |

## Safety
- **Downloads:** they still need a person at the PC, in TIA Portal or the VS Code extension there. Over the bridge, the AI side can at most change the project, which the programmer reviews before downloading.
- **Who can connect:** whoever holds the key can read and change the projects under the roots. Keep the key on the engineering machine only, with a passphrase or in an agent.
- **What the remote side can see:** it is limited to the roots, so do not make a root of a folder that holds other projects or secrets.

## Over the internet: Cloudflare Tunnel

To reach the PC from outside its network, use a **Cloudflare Tunnel** to its SSH server, guarded by **Cloudflare Access**. The PC dials out to Cloudflare, so no inbound port is opened on the router or firewall. Every connection passes three checks:
1. an Access login (your identity provider, or one-time codes to named addresses);
2. the SSH key;
3. the forced command, so the session refuses download and stays inside its roots.

```
 laptop                    Cloudflare                        Windows PC (TIA Portal)
 ssh tia-pc.example.com ─► Access: who are you? ─► tunnel ─► cloudflared ─► sshd 127.0.0.1:22
   ProxyCommand              (policy: named people)            (outbound only)  └► tia.exe serve --remote
   cloudflared access ssh
```

> **Get approval first.** This puts an engineering station that can reach PLCs on a path from the internet, even though Access guards it. The plant's IT/OT owner must agree to it, and it must fit the site's remote-access policy (for example IEC 62443 zones and conduits). Many sites require their own VPN or jump host instead; then use that, with the same SSH setup.

### On the Windows PC

1. **Do steps 1 to 4 above, and keep sshd on the machine itself.** In `C:\ProgramData\ssh\sshd_config`, set:
   ```text
   ListenAddress 127.0.0.1
   PasswordAuthentication no
   ```
   Then run `Restart-Service sshd`. Only the tunnel reaches sshd now, not even the local network.
2. **Install cloudflared and create the tunnel:**
   ```powershell
   winget install --id Cloudflare.cloudflared
   cloudflared tunnel login                     # in a browser: pick the zone (your domain)
   cloudflared tunnel create tia-pc             # prints the tunnel id and writes <id>.json
   cloudflared tunnel route dns tia-pc tia-pc.example.com
   ```
3. **Configure the tunnel:** copy `workbench/remote/cloudflared.example.yml` and fill in the id and hostname. It publishes SSH and nothing else. Then install the service:
   - copy the config and `<id>.json` into `C:\Windows\System32\config\systemprofile\.cloudflared\`;
   - from an administrator prompt, run `cloudflared service install`.
4. **Require Access** (Cloudflare dashboard → Zero Trust → Access → Applications → Add → Self-hosted):
   - hostname `tia-pc.example.com`;
   - a policy that allows only named people (Include: Emails `you@…`), with a short session duration, for example 8 hours;
   - Cloudflare calls this "recommended". **Here it is required:** without it, anyone who finds the hostname reaches your sshd.

### On the other machine

```bash
# Linux: https://pkg.cloudflare.com, or the release binary from github.com/cloudflare/cloudflared
cat >> ~/.ssh/config <<'CONFIG'
Host tia-pc.example.com
    User engineer
    IdentityFile ~/.ssh/tia_remote
    ProxyCommand cloudflared access ssh --hostname %h
CONFIG
python -m tia.remote --host tia-pc.example.com info     # the first time, a browser opens for the Access login
```

`RemoteTia("tia-pc.example.com")` works unchanged: ssh reads the `ProxyCommand` from its config.

### Notes
- **Long sessions:** Cloudflare suggests its client-to-tunnel route (the Cloudflare One client) for long-lived SSH connections. A `RemoteTia` session that stays open for hours may be cut; the client then raises "the tia session has ended", and a new session starts afresh.
- **Do not publish more than SSH:**
  - not `tia serve` as raw TCP, which has no login of its own;
  - not the web monitor, which writes to PLCs over PUT/GET and has no login;
  - not RDP.
- **Turning it off:** `cloudflared service uninstall` on the PC, or delete the tunnel in the dashboard. Access logs show who connected.
- **Not tried yet.** Like the rest of this page, set it up once on the real PC and record what happened here.
