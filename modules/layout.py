"""Panel layout editor: hide, reorder, and pop-out panels per user."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List

from fastapi import APIRouter, Body

router = APIRouter()

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.getenv("MONGREL_DATA", str(ROOT / "data")))
if not DATA.is_absolute():
    DATA = ROOT / DATA
LAYOUT_FILE = DATA / "panel_layout.json"

DEFAULT_PANELS = [
    {"id": "hologram", "title": "Ship Hologram", "visible": True, "order": 0, "popout": False},
    {"id": "telemetry", "title": "Telemetry", "visible": True, "order": 1, "popout": False},
    {"id": "velocity", "title": "Velocity", "visible": True, "order": 2, "popout": False},
    {"id": "fleet", "title": "Fleet", "visible": True, "order": 3, "popout": False},
    {"id": "mining", "title": "Mining", "visible": True, "order": 4, "popout": False},
    {"id": "inventory", "title": "Inventory", "visible": True, "order": 5, "popout": False},
    {"id": "map", "title": "Map", "visible": True, "order": 6, "popout": False},
    {"id": "org", "title": "Org", "visible": True, "order": 7, "popout": False},
]


def _load() -> Dict[str, Any]:
    if not LAYOUT_FILE.exists():
        base = {"panels": DEFAULT_PANELS}
    else:
        try:
            base = json.loads(LAYOUT_FILE.read_text(encoding="utf-8"))
        except Exception:
            base = {"panels": DEFAULT_PANELS}
    try:
        from modules.versemfd_converter import _load as load_imported
        imported = load_imported().get("panels", [])
        existing_ids = {p.get("id") for p in base.get("panels", [])}
        for imp in imported:
            if imp.get("id") not in existing_ids:
                base.setdefault("panels", []).append({
                    "id": imp["id"],
                    "title": imp.get("title", "Imported"),
                    "visible": False,
                    "order": 100,
                    "source": "versemfd",
                })
    except Exception:
        pass
    return base


def _save(data: Dict[str, Any]) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    LAYOUT_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


@router.get("/")
async def get_layout() -> Dict[str, Any]:
    return _load()


@router.post("/")
async def save_layout(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    panels = payload.get("panels")
    if not isinstance(panels, list):
        return {"ok": False, "error": "panels must be a list"}
    _save({"panels": panels})
    return {"ok": True, "panels": panels}
