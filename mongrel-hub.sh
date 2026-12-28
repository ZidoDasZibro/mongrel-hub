#!/usr/bin/env bash
# Mongrel Hub portable Linux launcher.
# Extract the archive anywhere and run: ./mongrel-hub.sh
# The first run creates ./venv and installs requirements.txt.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
VENV_DIR="$SCRIPT_DIR/venv"
VENV_PY="$VENV_DIR/bin/python"
STAMP="$VENV_DIR/.requirements.sha256"
REQ="$SCRIPT_DIR/requirements.txt"

usage() {
  cat <<'EOF'
Mongrel Hub launcher

Usage: ./mongrel-hub.sh [option]

  (no option)     Create the virtual environment if needed, then start Mongrel Hub
  --reinstall     Delete the local venv, rebuild it, then start
  -h, --help      Show this help

Environment:
  SC_TELEMETRY_PASSPHRASE   Enables live Star Citizen telemetry.
  MONGREL_PORT              Port to request (default: the hub's own default, port 80).
EOF
}

need_python() {
  if ! command -v python3 >/dev/null 2>&1; then
    echo "mongrel-hub: python3 was not found. Install Python 3.10 or newer, then run ./mongrel-hub.sh again." >&2
    exit 1
  fi
  if ! python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)'; then
    echo "mongrel-hub: Python 3.10 or newer is required." >&2
    exit 1
  fi
  if ! python3 -m venv --help >/dev/null 2>&1; then
    echo "mongrel-hub: the Python venv module is missing." >&2
    echo "  Fedora/Nobara: sudo dnf install python3" >&2
    echo "  Debian/Ubuntu: sudo apt install python3-venv" >&2
    exit 1
  fi
}

req_hash() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$REQ" | awk '{print $1}'
  else
    python3 -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$REQ"
  fi
}

REINSTALL=0
FORWARD=()
for arg in "$@"; do
  case "$arg" in
    -h|--help) usage; exit 0 ;;
    --reinstall) REINSTALL=1 ;;
    *) FORWARD+=("$arg") ;;
  esac
done

need_python
if [ ! -f "$REQ" ]; then
  echo "mongrel-hub: requirements.txt is missing next to the launcher." >&2
  exit 1
fi

if [ "$REINSTALL" -eq 1 ]; then
  echo "Removing existing environment and rebuilding it..."
  rm -rf "$VENV_DIR"
fi

if [ ! -x "$VENV_PY" ]; then
  echo "First run: creating virtual environment..."
  rm -rf "$VENV_DIR"
  python3 -m venv "$VENV_DIR"
fi

HASH="$(req_hash)"
OLD=""
if [ -f "$STAMP" ]; then
  OLD="$(tr -d '[:space:]' < "$STAMP")"
fi
if [ "$OLD" != "$HASH" ]; then
  echo "Installing Python dependencies (first run or requirements changed)..."
  "$VENV_PY" -m pip install --upgrade pip --quiet
  "$VENV_PY" -m pip install -r "$REQ"
  printf '%s\n' "$HASH" > "$STAMP"
else
  echo "Dependencies are up to date."
fi

cd "$SCRIPT_DIR"
echo "Starting Mongrel Hub (Ctrl+C to stop). Open http://127.0.0.1 after it starts."
if [ "${#FORWARD[@]}" -gt 0 ]; then
  exec "$VENV_PY" "$SCRIPT_DIR/main.py" "${FORWARD[@]}"
else
  exec "$VENV_PY" "$SCRIPT_DIR/main.py"
fi
