#!/usr/bin/env bash
# Build the Linux release tarball (backend + Flutter desktop app).
#
# Usage: scripts/package_linux_release.sh <flutter-linux-bundle-dir> [output-dir]
#
# The archive is a clean git archive of HEAD (so it always contains the files
# committed for this version, including second-screen mode) plus flutter-linux/.
# Development-only files are left out. Fails if a required file is missing.
set -euo pipefail

ROOT="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
BUNDLE="${1:-}"
OUT_DIR="${2:-$ROOT/dist-release}"

if [ -z "$BUNDLE" ] || [ ! -x "$BUNDLE/mongrel_hub" ]; then
  echo "Usage: $0 <flutter-linux-bundle-dir> [output-dir]" >&2
  echo "The bundle directory must contain the built mongrel_hub executable." >&2
  exit 2
fi

cd "$ROOT"
VERSION="$(python3 second_screen.py --version)"
TAG="v$VERSION"
NAME="mongrel-hub-$TAG"
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

git archive --format=tar --prefix="$NAME/" HEAD | tar -x -C "$STAGE"

# Files that are not part of the Linux release.
rm -rf "$STAGE/$NAME/flutter-app" "$STAGE/$NAME/.github" "$STAGE/$NAME/tests"
rm -f "$STAGE/$NAME/Install Mongrel Hub.bat" "$STAGE/$NAME/package.py" "$STAGE/$NAME/.gitignore"
rm -f "$STAGE/$NAME/spin_check.py" "$STAGE/$NAME/.spinignore"
find "$STAGE/$NAME" -iname '*autostart*' -prune -exec rm -rf {} +

mkdir -p "$STAGE/$NAME/flutter-linux"
cp -a "$BUNDLE/." "$STAGE/$NAME/flutter-linux/"

for required in second_screen.py mongrel-hub-second-screen.sh launcher.py setup.py install.py main.py flutter-linux/mongrel_hub; do
  if [ ! -e "$STAGE/$NAME/$required" ]; then
    echo "Release check failed: $required is missing from the Linux package." >&2
    exit 1
  fi
done
for forbidden in spin_check.py .spinignore; do
  if [ -e "$STAGE/$NAME/$forbidden" ]; then
    echo "Release check failed: $forbidden must not be in the Linux package." >&2
    exit 1
  fi
done

chmod +x "$STAGE/$NAME/mongrel-hub-second-screen.sh" "$STAGE/$NAME/second_screen.py"

mkdir -p "$OUT_DIR"
OUT_DIR="$(cd "$OUT_DIR" && pwd)"
tar -czf "$OUT_DIR/$NAME-linux.tar.gz" -C "$STAGE" "$NAME"
echo "Created $OUT_DIR/$NAME-linux.tar.gz"
