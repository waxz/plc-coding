# The TIA PC: update, build and run the bridge

For the first setup see the [deploy guide](deploy.md). With a [release](https://github.com/waxz/plc-coding/releases) instead of the repository: [unblock the zip](../../README.md#the-bridge), unpack it to a new folder and run its `install.exe` (or `install-bridge.cmd`); token, authenticator key, users and port stay.

From the repository root, in PowerShell: pull, install the bridge (which compiles `tia.exe`), start it. It stops if the pull or the installation fails; stop a running bridge (Ctrl+C) first.

```powershell
.\scripts\update.ps1
```

The same by hand (with `;`, later commands run even if an earlier one fails):

```powershell
git pull; .\scripts\install-bridge.ps1; .\scripts\start-bridge.ps1
```

| Bridge option | Does |
|---|---|
| `-Downloads` | allows downloads; each one to a PLC or PLCSIM still waits for a person |
| `-RemoteApproval totp` | that person may also allow from the editor, with the code from an authenticator app |
| `-Confirm all` | PLCSIM is confirmed like a real PLC (the default) |
| `-OpcUaWrites auto` | no OPC UA write is confirmed by anybody, at real PLCs either. Without it each user can switch that for the own login, in the editor |
| `-S7Writes auto` | the same for S7 writes |

## Scripts

In [`scripts/`](https://github.com/waxz/plc-coding/tree/main/scripts): a build and an install script for each of the three products. The `.py` files run on Windows (`py scripts\name.py`) and Ubuntu (`python3 scripts/name.py`), the `.ps1` files on the TIA PC.

| Product | Build into `dist/`, and try it | Build and install |
|---|---|---|
| **1. softplc and the SCL language server**, without an editor | `build-softplc.py` | `install-softplc.py` |
| **2. The VS Code extension**, with softplc and the language server inside | `build-extension.py` | `install-extension.py` |
| **3. TIA Openness (`tia.exe`) and the bridge** | `build-bridge.py` | `install-bridge.ps1` |

- `build-bridge.py` puts `tia.exe` into the package where TIA Portal and the .NET SDK are, its source elsewhere. A running bridge stays as it is.
- `install-bridge.ps1` compiles and installs `tia.exe`, and makes the bridge's folders, token and settings. It starts nothing. `-Tests` also runs the tests. The bridge's package has it too.

| Other script | Does |
|---|---|
| `pack-release.py` | all three products as the files of a [release](releases.md), with checksums |
| `start-bridge.ps1` | starts the bridge with the first three options above; any option you give replaces all three |
| `update.ps1` | on the TIA PC: pull, install the bridge, start it; `-Extension` also reinstalls the extension, `-NoBridge` does not start the bridge |
| `update.sh` | Ubuntu: pull, then reinstall the extension |
| `check-release.py`, `ci-run.py` | used by the build scripts and by CI: a trial of what was built, and a runner that shows failed tests |
