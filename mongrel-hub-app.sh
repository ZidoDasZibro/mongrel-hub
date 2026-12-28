#!/usr/bin/env bash
# Portable launcher for the bundled Mongrel Hub Flutter desktop app.
# Default: software rendering, which avoids GPU driver crashes.
# Pass --gpu to use hardware OpenGL.
set -euo pipefail

HERE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
BUNDLE="$HERE/flutter-linux"
gpu=0
args=()
for arg in "$@"; do
  case "$arg" in
    --gpu) gpu=1 ;;
    -h|--help)
      echo "Usage: ./mongrel-hub-app.sh [--gpu]"
      echo "Starts the bundled Mongrel Hub desktop app with software rendering."
      echo "  --gpu  Use hardware OpenGL rendering."
      exit 0
      ;;
    *) args+=("$arg") ;;
  esac
done

if [ ! -x "$BUNDLE/mongrel_hub" ]; then
  echo "Mongrel Hub desktop app not found: $BUNDLE/mongrel_hub" >&2
  exit 1
fi

if [ "$gpu" -eq 1 ]; then
  unset LIBGL_ALWAYS_SOFTWARE GALLIUM_DRIVER LIBGL_ALWAYS_INDIRECT FLUTTER_LINUX_RENDERER LP_NUM_THREADS GSK_RENDERER || true
else
  export LIBGL_ALWAYS_SOFTWARE=1
  export GALLIUM_DRIVER=llvmpipe
  export FLUTTER_LINUX_RENDERER=software
  export LP_NUM_THREADS=4
  export GSK_RENDERER=cairo
fi

cd "$BUNDLE"
exec "$BUNDLE/mongrel_hub" "${args[@]}"
