#!/usr/bin/env bash
# Installs the PLC Proof extension on Ubuntu (and other Linux, macOS). Options are install.py's: --list, --only NAME, --all.
# With several editors found and no option, it asks which.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

for python in python3 python; do
    if command -v "$python" >/dev/null 2>&1 &&
        "$python" -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then
        exec "$python" "$here/install.py" "$@"
    fi
done
echo "Python 3.9 or newer is needed:  sudo apt install python3" >&2
exit 1
