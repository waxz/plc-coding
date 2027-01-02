#!/usr/bin/env bash
# Updates this checkout on Ubuntu: git pull, then reinstall the VS Code extension.
# Options go to the installer: --only NAME, --all. The bridge and tia.exe are Windows only (update.ps1).
set -euo pipefail

main() {   # in a function: bash has read it all before git pull can change this file
    local here
    here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    git -C "$here/.." pull --ff-only
    exec python3 "$here/install-extension.py" "$@"
}
main "$@"
