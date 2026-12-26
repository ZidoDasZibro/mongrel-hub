#!/usr/bin/env python3
"""Create a portable zip of Mongrel Hub (like CrowsNest)."""
import zipfile
import os
from pathlib import Path

ROOT = Path(__file__).parent
OUT = ROOT / "mongrel-hub-1.8.0.zip"

EXCLUDE = {"__pycache__", ".git", "data", ".secret", "*.pyc", "venv", ".env"}

def should_include(p: Path) -> bool:
    for part in p.parts:
        if part in EXCLUDE or part.endswith(".pyc"):
            return False
    return True

with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
    for p in ROOT.rglob("*"):
        if p.is_file() and should_include(p) and p != OUT:
            z.write(p, p.relative_to(ROOT))

print(f"Created {OUT}")
