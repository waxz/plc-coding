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
