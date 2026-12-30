"""Dashboard panel layout persistence, compatible with both client formats."""
from __future__ import annotations

import copy
import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict

from fastapi import APIRouter, Body, HTTPException, Request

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
LEGACY_DEFAULT = [p["id"] for p in DEFAULT_PANELS]
_lock = threading.RLock()


def _imported() -> list:
    try:
        # Late import: optional VerseMFD layouts loaded on demand to avoid startup coupling.
        from modules.versemfd_converter import _load as load_imported
        imported = load_imported().get("panels", [])
        result = []
        for imp in imported if isinstance(imported, list) else []:
            if isinstance(imp, dict) and isinstance(imp.get("id"), str) and imp["id"]:
                result.append({
                    "id": imp["id"],
                    "title": imp.get("title", "Imported"),
                    "visible": False,
                    "order": 100,
                    "source": "versemfd",
                })
        return result
    except Exception:
        return []


def _normalize(panels: list, known: list = (), strict: bool = False) -> list:
    lookup = {}
    for p in list(DEFAULT_PANELS) + _imported() + list(known):
        if isinstance(p, dict) and isinstance(p.get("id"), str):
            lookup[p["id"]] = p
    result = []
    seen = set()
    for index, p in enumerate(panels):
        if isinstance(p, str):
            pid = p.strip()[:60]
            if not pid:
                continue
            item = copy.deepcopy(lookup.get(pid, {"id": pid, "title": pid.title(), "popout": False}))
            item["id"] = pid
            item["visible"] = True
            item.pop("hidden", None)
            item["order"] = index
        elif isinstance(p, dict) and isinstance(p.get("id"), str) and p["id"].strip():
            item = copy.deepcopy(p)
            pid = p["id"].strip()
            item["id"] = pid
        else:
            if strict:
                raise HTTPException(400, "panels must contain panel ids or objects with an id")
            continue
        if pid not in seen:
            seen.add(pid)
            result.append(item)
    return result


def _read():
    try:
        data = json.loads(LAYOUT_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    panels = data.get("panels") if isinstance(data, dict) else data
    if not isinstance(panels, list):
        return None
    return _normalize(panels)


def _with_imported(panels: list) -> list:
    result = copy.deepcopy(panels)
    existing = {p["id"] for p in result}
    for imp in _imported():
        if imp["id"] not in existing:
            result.append(imp)
            existing.add(imp["id"])
    return result


def _save(data: Dict[str, Any]) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".panel_layout.", dir=str(DATA))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, LAYOUT_FILE)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _is_new(request: Request) -> bool:
    path = request.url.path.rstrip("/")
    return path.endswith("/api/panel-layout")


def _visible(panels: list) -> list:
    return [p["id"] for p in panels if p.get("visible", True) is not False and p.get("hidden") is not True]


def _load() -> Dict[str, Any]:
    with _lock:
        saved = _read()
        return {"panels": _with_imported(saved if saved is not None else DEFAULT_PANELS)}


@router.get("/")
def get_layout(request: Request) -> Dict[str, Any]:
    with _lock:
        if _is_new(request):
            return _load()
        saved = _read()
        return {
            "panels": _visible(saved) if saved is not None else list(LEGACY_DEFAULT),
            "default": saved is None,
            "default_panels": list(LEGACY_DEFAULT),
        }


@router.post("/")
def save_layout(request: Request, payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    panels = payload.get("panels")
    if not isinstance(panels, list):
        raise HTTPException(400, "panels must be a list")
    if len(panels) > 64:
        raise HTTPException(400, "too many panels")
    with _lock:
        saved = _read()
        known = _with_imported(saved if saved is not None else DEFAULT_PANELS)
        normalized = _normalize(panels, known, strict=True)
        if not _is_new(request):
            ids = {p["id"] for p in normalized}
            # Keep metadata for omitted panels so the newer editor can show them again.
            for old in known:
                if old["id"] not in ids:
                    hidden = copy.deepcopy(old)
                    hidden["visible"] = False
                    hidden["order"] = len(normalized)
                    normalized.append(hidden)
        _save({"panels": normalized})
        if _is_new(request):
            return {"ok": True, "panels": normalized}
        return {"saved": True, "panels": _visible(normalized)}
