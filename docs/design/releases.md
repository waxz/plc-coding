# Releases

`scripts/release.py` builds the files into `dist/`. It needs Python and git, nothing else:

```bash
python3 scripts/release.py
```

| File | For | Holds |
|---|---|---|
| `plc-proof-<version>-linux-x64.vsix` | VS Code-family editors on Ubuntu and other Linux, also as the remote end of an SSH window | the extension with its Python tools inside |
| `plc-proof-<version>-win32-x64.vsix` | the same on Windows | the same |
| `plc-proof-bridge-<version>-windows.zip` | the PC with TIA Portal V21 | the bridge, `install-bridge.ps1`, and `tia.exe` or its source |
| `SHA256SUMS.txt` | | checksums |

The two extension packages hold the same code; each installs only on its system. For another processor, such as ARM, install from the repository (`scripts/install-extension.sh`).

`scripts/check-release.py` unpacks what was built outside the repository and tries it: the extension's tools check and test an example, the bridge's server starts.

## tia.exe

`tia.exe` is compiled against Siemens' Openness libraries. They come with TIA Portal and are not ours to pass on, and GitHub's machines don't have them. So there are two kinds of bridge package:

- **From CI:** without `tia.exe`. `install-bridge.ps1` compiles it on the TIA PC, which needs the .NET SDK for that.
- **From a TIA PC:** run `workbench\build-windows.ps1`, then `python scripts\release.py bridge`. The package then holds the compiled `tia.exe`, and the PC it goes to needs no SDK.

A GitHub runner on the TIA PC would close that gap, but this repository is public: a pull request could then run code on a PC that reaches PLCs. Don't.

TIA Portal asks once whether to trust a `tia.exe` that it has not seen.

## CI

`.github/workflows/release.yml` runs for every push to `main` and every pull request: the tests on Ubuntu and Windows, then the three packages, each tried after it is built. They are kept as artifacts of the run.

To publish a release, set the version in `vscode/package.json`, push it, then tag it:

```bash
git tag v0.63.0
```

```bash
git push origin v0.63.0
```

The workflow stops when the tag and the version differ. Not tested in CI: TIA Portal, PLCSIM, a PLC, compiling `tia.exe`, and the editor tests in `vscode/test` that need a running editor.
