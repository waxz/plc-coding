# Releases

`scripts/pack-release.py` builds the files into `dist/`. It needs Python and git, and for the bridge's `install.exe` the .NET SDK; without that SDK the bridge package has no `install.exe`:

```bash
python3 scripts/pack-release.py
```

| File | For | Holds |
|---|---|---|
| `softplc-<version>-py3-none-any.whl` | Python 3.10 or newer on Windows or Linux, without an editor | softplc and the SCL language server, with the commands `softplc` and `scl-lsp` |
| `plc-proof-<version>-linux-x64.vsix` | VS Code-family editors on Ubuntu and other Linux, also as the remote end of an SSH window | the extension with its Python tools inside |
| `plc-proof-<version>-win32-x64.vsix` | the same on Windows | the same |
| `plc-proof-bridge-<version>-windows.zip` | the PC with TIA Portal V21 | what the bridge loads (`BRIDGE` in `build-bridge.py`), its setup window `install.exe`, `install-bridge.cmd`, `start-bridge.cmd`, and `tia.exe` or its source |
| `SHA256SUMS.txt` | | checksums |

The two extension packages hold the same code; each installs only on its system. For another processor, such as ARM, install from the repository (`python3 scripts/install-extension.py`).

It runs `scripts/build-softplc.py`, `scripts/build-extension.py` and `scripts/build-bridge.py`, which also work alone. Each calls `scripts/check-release.py`, which unpacks what was built outside the repository and tries it: softplc checks and tests an example and its language server answers, the extension's tools check and test an example, and the bridge passes its tests with the package's files and starts.

`install.exe` (source: [`workbench/setup`](../../workbench/setup)) holds no part of the bridge: it runs `start-bridge.ps1` without a window and shows what that says, stops it as Ctrl+C does, and a bridge whose window is gone ends by itself. For the setup it shows what the PC has, writes the token and the authenticator key to `%LOCALAPPDATA%\plc-coding`, readable by that user, SYSTEM and administrators, and runs `install-bridge.ps1` beside it. Neither secret is put on a command line or in the log. It makes the QR code itself, so the key goes to no website. On Windows, `check-release.py` opens it and keeps a picture of its window with the run (`install-window.png` and `install-window-bridge.png`, made-up secrets), and lets it start and stop a bridge twice.

Neither `install.exe` nor the scripts are signed. A signature would not end SmartScreen's warning at once: that takes many downloads, also with a paid certificate. So the zip is [unblocked before it is unpacked](../../README.md#the-bridge), which keeps the internet mark off everything in it. Without that, SmartScreen warns about `install.exe`. Smart App Control, where it is on, can block unsigned files all the same. Windows refuses a `.ps1` from the internet that isn't ("is not digitally signed"), so the bridge package has `.cmd` files that start them with `-ExecutionPolicy Bypass`, for that run only; installing also takes the internet mark off the package's files. Where a group policy sets the execution policy (`Get-ExecutionPolicy -List` shows one for `MachinePolicy` or `UserPolicy`), that is not enough: the administrator has to allow the scripts.

## tia.exe

`tia.exe` is compiled against Siemens' Openness libraries. They come with TIA Portal and are not ours to pass on, and GitHub's machines don't have them. So there are two kinds of bridge package:

- **From CI:** without `tia.exe`. `install.exe` or `install-bridge.cmd` compiles it on the TIA PC, which needs the .NET SDK for that.
- **From a TIA PC:** run `py scripts\build-bridge.py`, which compiles `tia.exe` first. The package then holds the compiled `tia.exe`, and the PC it goes to needs no SDK.

A GitHub runner on the TIA PC would close that gap, but this repository is public: a pull request could then run code on a PC that reaches PLCs. Don't.

TIA Portal asks once whether to trust a `tia.exe` that it has not seen.

## CI

`.github/workflows/release.yml` runs for every push to `main` and every pull request: the tests on Ubuntu and Windows, then the packages with `build-softplc.py`, `build-extension.py --platform …` and `build-bridge.py`, each tried after it is built. They are kept as artifacts of the run.

To publish a release, set the version in `vscode/package.json`, push it, then tag it:

```bash
git tag v0.63.0
```

```bash
git push origin v0.63.0
```

The workflow stops when the tag and the version differ. Not tested in CI: TIA Portal, PLCSIM, a PLC, compiling `tia.exe`, and the editor tests in `vscode/test` that need a running editor.
