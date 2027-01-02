#!/usr/bin/env python3
"""CI guard: second-screen mode ships in every release and matches the main version.

Fails when:
- a second-screen file is missing from the repository, the Linux release tarball
  layout, or the Windows release zip layout;
- a file that must stay out of releases would be packaged;
- the version differs between main.py, flutter-app/pubspec.yaml, the Flutter
  appVersion constant, the newest CHANGELOG.md entry, and what the launcher and
  second-screen launcher report.
"""
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SECOND_SCREEN_FILES = [
    "second_screen.py",
    "mongrel-hub-second-screen.sh",
    "launcher.py",
    "setup.py",
    "install.py",
]
WINDOWS_ONLY_REQUIRED = ["Install Mongrel Hub.bat"]
LINUX_EXCLUDED_PREFIXES = ("flutter-app/", ".github/", "tests/")
LINUX_EXCLUDED = {"Install Mongrel Hub.bat", "package.py", ".gitignore"}
WINDOWS_REMOVED = {
    ".github", ".gitignore", ".spinignore", "spin_check.py", "flutter-app", "tests",
    "mongrel-hub.sh", "mongrel-hub-app.sh",
    "package.py", "data", "venv",
}
NEVER_IN_RELEASE = ("spin_check.py", ".spinignore")


def fail(errors):
    for e in errors:
        print("ERROR: " + e)
    sys.exit(1)


def tracked_files():
    out = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode()
    return [f for f in out.split("\0") if f]


def linux_layout(files):
    return {
        f for f in files
        if not f.startswith(LINUX_EXCLUDED_PREFIXES) and f not in LINUX_EXCLUDED
    }


def windows_layout(files):
    return {f for f in files if f.split("/", 1)[0] not in WINDOWS_REMOVED}


def read_versions(errors):
    versions = {}
    main = (ROOT / "main.py").read_text(encoding="utf-8")
    m = re.search(r'^VERSION\s*=\s*"([^"]+)"', main, re.M)
    versions["main.py"] = m.group(1) if m else None

    pubspec = (ROOT / "flutter-app" / "pubspec.yaml").read_text(encoding="utf-8")
    m = re.search(r"^version:\s*([^\s+]+)", pubspec, re.M)
    versions["flutter-app/pubspec.yaml"] = m.group(1) if m else None

    settings = (ROOT / "flutter-app" / "lib" / "services" / "hub_settings.dart").read_text(encoding="utf-8")
    m = re.search(r"const String appVersion\s*=\s*'([^']+)'", settings)
    versions["Flutter appVersion"] = m.group(1) if m else None

    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    m = re.search(r"^## \[?v?(\d+\.\d+\.\d+)", changelog, re.M)
    versions["CHANGELOG.md (newest entry)"] = m.group(1) if m else None

    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    for label, cmd in (
        ("launcher.py --version", [sys.executable, "launcher.py", "--version"]),
        ("second_screen.py --version", [sys.executable, "second_screen.py", "--version"]),
    ):
        try:
            versions[label] = subprocess.check_output(cmd, cwd=ROOT, env=env, text=True, timeout=30).strip()
        except Exception as e:
            versions[label] = None
            errors.append(f"{label} failed: {e}")
    return versions


def check_no_own_version(errors):
    """Second-screen files must not carry a separate version number."""
    for name in ("second_screen.py", "mongrel-hub-second-screen.sh"):
        text = (ROOT / name).read_text(encoding="utf-8")
        for m in re.finditer(r'(?i)(second[_ -]?screen[_ -]?version|__version__)\s*=\s*[\'"]([^\'"]+)', text):
            errors.append(f"{name} defines its own version {m.group(2)}; read VERSION from main.py instead")


def main():
    errors = []
    files = tracked_files()
    for name in SECOND_SCREEN_FILES + WINDOWS_ONLY_REQUIRED:
        if name not in files:
            errors.append(f"{name} is not tracked in the repository")
    if errors:
        fail(errors)

    linux = linux_layout(files)
    windows = windows_layout(files)
    for name in SECOND_SCREEN_FILES:
        if name not in linux:
            errors.append(f"{name} is missing from the Linux release tarball layout")
    for name in SECOND_SCREEN_FILES + WINDOWS_ONLY_REQUIRED:
        if name not in windows:
            errors.append(f"{name} is missing from the Windows release zip layout")

    for layout_name, layout in (("Linux tarball", linux), ("Windows zip", windows)):
        for f in layout:
            base = f.split("/", 1)[0]
            if base in NEVER_IN_RELEASE or "autostart" in Path(f).name.lower():
                errors.append(f"{f} must not be part of the {layout_name}")

    # Build both layouts the same way the release packaging does and inspect them.
    with tempfile.TemporaryDirectory() as tmp:
        # The index tree includes staged changes; in CI it equals HEAD.
        tree = subprocess.check_output(["git", "write-tree"], cwd=ROOT, text=True).strip()
        tar_path = Path(tmp) / "linux.tar"
        subprocess.check_call(["git", "archive", "--format=tar", "-o", str(tar_path), tree], cwd=ROOT)
        with tarfile.open(tar_path) as tf:
            archived = set(tf.getnames())
        for name in SECOND_SCREEN_FILES:
            if name not in archived:
                errors.append(f"{name} is missing from git archive (Linux tarball source)")
        zip_path = Path(tmp) / "windows.zip"
        with zipfile.ZipFile(zip_path, "w") as zf:
            for name in windows:
                zf.write(ROOT / name, "mongrel-hub/" + name)
        with zipfile.ZipFile(zip_path) as zf:
            packed = {n.split("/", 1)[1] for n in zf.namelist()}
        for name in SECOND_SCREEN_FILES + WINDOWS_ONLY_REQUIRED:
            if name not in packed:
                errors.append(f"{name} is missing from the simulated Windows zip")

    versions = read_versions(errors)
    distinct = {v for v in versions.values() if v}
    if None in versions.values() or len(distinct) != 1:
        errors.append("Version mismatch: " + ", ".join(f"{k}={v}" for k, v in versions.items()))
    check_no_own_version(errors)

    if errors:
        fail(errors)
    print("Second-screen release check passed.")
    print("Linux tarball files checked: " + ", ".join(SECOND_SCREEN_FILES))
    print("Versions: " + ", ".join(f"{k}={v}" for k, v in versions.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
