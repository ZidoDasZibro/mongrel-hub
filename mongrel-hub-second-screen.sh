#!/usr/bin/env bash
# Open Mongrel Hub as a second screen for a hub on another PC.
# Never starts this device's own backend.
# Usage: ./mongrel-hub-second-screen.sh [app|dashboard|mfd|starmap|deck] [--hub URL]
set -euo pipefail

HERE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"

if [ -x "$HERE/venv/bin/python" ]; then
  PY="$HERE/venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then
  PY="$(command -v python3)"
else
  echo "mongrel-hub-second-screen: Python 3 was not found. Run ./mongrel-hub.sh --setup first." >&2
  exit 1
fi

exec "$PY" "$HERE/second_screen.py" "$@"
