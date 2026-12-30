#!/usr/bin/env bash
# Mongrel Hub portable Linux launcher & installer.
# Extract or clone anywhere and run: ./mongrel-hub.sh
# First run creates ./venv and installs requirements.txt (no root needed).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
VENV_DIR="$SCRIPT_DIR/venv"
VENV_PY="$VENV_DIR/bin/python"
STAMP="$VENV_DIR/.requirements.sha256"
REQ="$SCRIPT_DIR/requirements.txt"

usage() {
  cat <<'EOF'
Mongrel Hub Linux launcher

Usage: ./mongrel-hub.sh [option]

  (no option)            Reuse or start the background hub, then open the desktop app or browser
  --backend              Start only the background backend (reuse it if already running)
  --console              Run only the backend in this terminal, for debugging
  --web                  Open the web dashboard instead of the Flutter desktop app
  --dry-run              Show what would happen without starting anything
  --setup                Set up venv, dependencies, and desktop launcher, then exit
  --install-autostart    Install and enable a user systemd service (no root needed)
  --uninstall-autostart  Disable and remove the user systemd service
  --reinstall            Delete the local venv, rebuild it, then start
  --port PORT            Port to bind (default: 80, falls back to 8000-8005 automatically)
  -h, --help             Show this help

Environment:
  SC_TELEMETRY_PASSPHRASE   Enables live Star Citizen telemetry.
  MONGREL_PORT              Port to request (default: 80, auto-falls back to 8000-8005).
  MONGREL_HUB_APP           Path to the Flutter desktop app executable.
  MONGREL_HUB_DRY_RUN       Set to 1 to show what would happen without starting anything.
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
SETUP_ONLY=0
INSTALL_AUTOSTART=0
UNINSTALL_AUTOSTART=0
FORWARD=()
while [ "$#" -gt 0 ]; do
  case "$1" in
    -h|--help) usage; exit 0 ;;
    --reinstall) REINSTALL=1 ;;
    --setup|--install-only) SETUP_ONLY=1 ;;
    --install-autostart) INSTALL_AUTOSTART=1 ;;
    --uninstall-autostart) UNINSTALL_AUTOSTART=1 ;;
    *) FORWARD+=("$1") ;;
  esac
  shift
done

need_python

if [ "$UNINSTALL_AUTOSTART" -eq 1 ]; then
  exec python3 "$SCRIPT_DIR/setup.py" --uninstall-autostart
fi

# Reusing an existing hub does not need to check or change the virtual environment.
if [ "$SETUP_ONLY" -eq 0 ] && [ "$INSTALL_AUTOSTART" -eq 0 ]; then
  set --
  if [ "${#FORWARD[@]}" -gt 0 ]; then set -- "${FORWARD[@]}"; fi
  DRY=0
  if [ "${MONGREL_HUB_DRY_RUN:-0}" = 1 ]; then DRY=1; fi
  for arg in "$@"; do
    if [ "$arg" = "--dry-run" ]; then DRY=1; fi
  done
  if [ "$DRY" -eq 1 ]; then
    exec python3 "$SCRIPT_DIR/launcher.py" --dry-run "$@"
  fi
  if [ "$REINSTALL" -eq 0 ]; then
    if python3 "$SCRIPT_DIR/launcher.py" --check "$@" 2>/dev/null; then
      exec python3 "$SCRIPT_DIR/launcher.py" "$@"
    fi
  elif [ "$REINSTALL" -eq 1 ]; then
    if python3 "$SCRIPT_DIR/launcher.py" --check 2>/dev/null; then
      echo "mongrel-hub: stop the running hub before reinstalling its environment." >&2
      exit 1
    fi
  fi
fi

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

if [ "$INSTALL_AUTOSTART" -eq 1 ]; then
  "$VENV_PY" "$SCRIPT_DIR/setup.py" --autostart --no-venv
  if [ "$SETUP_ONLY" -eq 1 ]; then
    exit 0
  fi
  exit 0
fi

if [ "$SETUP_ONLY" -eq 1 ]; then
  exec "$VENV_PY" "$SCRIPT_DIR/setup.py" --no-venv
fi

cd "$SCRIPT_DIR"
export MONGREL_SKIP_SETUP=1
if [ "${#FORWARD[@]}" -gt 0 ]; then
  exec "$VENV_PY" "$SCRIPT_DIR/launcher.py" "${FORWARD[@]}"
else
  exec "$VENV_PY" "$SCRIPT_DIR/launcher.py"
fi
