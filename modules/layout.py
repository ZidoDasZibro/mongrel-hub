"""Dashboard panel layout persistence (data/panel_layout.json)."""
from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict

from fastapi import APIRouter, Body, HTTPException

router = APIRouter()

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.getenv("MONGREL_DATA", str(ROOT / "data")))
if not DATA.is_absolute():
    DATA = ROOT / DATA
LAYOUT_FILE = DATA / "panel_layout.json"
DEFAULT_PANELS = ["hologram", "telemetry", "velocity", "fleet", "mining", "inventory", "map", "org"]
_lock = threading.Lock()


def _read():
    try:
        data = json.loads(LAYOUT_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    panels = data.get("panels") if isinstance(data, dict) else data
    if isinstance(panels, list) and all(isinstance(p, str) for p in panels):
        return panels
    return None


def _write(panels: list) -> None:
    LAYOUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".panel_layout.", dir=str(LAYOUT_FILE.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"panels": panels}, f, ensure_ascii=False, indent=2)
        os.replace(tmp, LAYOUT_FILE)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


@router.get("/")
def get_layout():
    with _lock:
        panels = _read()
    return {"panels": panels if panels is not None else list(DEFAULT_PANELS),
            "default": panels is None, "default_panels": list(DEFAULT_PANELS)}


@router.post("/")
def save_layout(payload: Dict[str, Any] = Body(...)):
    panels = payload.get("panels")
    if not isinstance(panels, list) or not all(isinstance(p, str) for p in panels):
        raise HTTPException(400, "panels must be a list of strings")
    if len(panels) > 64:
        raise HTTPException(400, "too many panels")
    panels = [p.strip()[:60] for p in panels if p.strip()]
    with _lock:
        _write(panels)
    return {"saved": True, "panels": panels}
