# The TIA PC: update, build and run the bridge

For the first setup see the [deploy guide](deploy.md). With a [release](https://github.com/waxz/plc-coding/releases) instead of the repository: [unblock the zip](../../README.md#the-bridge), unpack it to a new folder and run its `install.exe` (or `install-bridge.cmd`); token, authenticator key, users and port stay.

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
| `-OpcUaWrites auto` | no OPC UA write is confirmed by anybody, at real PLCs either. Without it each user can switch that for the own login, in the editor |
| `-S7Writes auto` | the same for S7 writes |

| Script in [`scripts/`](https://github.com/waxz/plc-coding/tree/main/scripts) | Does |
|---|---|
| `update.ps1` | the steps above; `-Extension` also reinstalls the VS Code extension, `-NoBridge` only pulls and builds |
| `update.sh` | Ubuntu: `git pull`, then reinstall the extension |
| `start-bridge.ps1` | starts the bridge with the three options above; any option you give replaces all three |
| `install.py` | builds the VS Code extension and installs it into the editors on this machine, on Windows and Ubuntu |
| `build.py` | builds softplc, the extension and the bridge's package (into `dist/`), and tries each; `build.py bridge` for one of them. It installs and starts nothing, so a running bridge stays as it is |
| `release.py`, `check-release.py`, `ci-run.py` | the files of a release, a trial of them, and what CI runs its tests with ([releases](releases.md)) |
| `install-bridge.ps1` | part of a release's bridge package, not for use in the repository |
