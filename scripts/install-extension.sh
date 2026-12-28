#!/usr/bin/env bash
# Installs the VS Code extension (vscode/install.sh). Options: --list, --only NAME, --all.
exec bash "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/../vscode/install.sh" "$@"
