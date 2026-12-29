"""Per-ship panel layouts (data/ship_layouts.json)."""
from __future__ import annotations

import json
import os
import tempfile
import threading
from typing import Any, Dict

from fastapi import APIRouter, Body, HTTPException

from modules import layout
from modules import deck_layout

router = APIRouter()
DATA = layout.DATA
LAYOUTS_FILE = DATA / "ship_layouts.json"
_lock = threading.Lock()


def _key(ship_name: str) -> str:
    key = ship_name.strip().casefold()
    if not key:
        raise HTTPException(400, "ship name must not be empty")
    return key


def _read() -> dict:
    try:
        data = json.loads(LAYOUTS_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        raise HTTPException(500, "could not read saved ship layouts")
    if not isinstance(data, dict):
        raise HTTPException(500, "invalid ship layouts file")
    return data


def _write(data: dict) -> None:
    LAYOUTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".ship_layouts.", dir=str(LAYOUTS_FILE.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, LAYOUTS_FILE)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _result(ship_name: str, data: dict) -> dict:
    panels = data.get(_key(ship_name))
    custom = isinstance(panels, list)
    # Core order is fixed. Specials and any saved extras sit after the core.
    ordered = deck_layout.build_layout(ship_name, list(panels) if custom else None)
    return {
        "ship": ship_name.strip(),
        "panels": ordered,
        "core": list(deck_layout.CORE_PANELS),
        "specials": deck_layout.specials_for(ship_name),
        "role": deck_layout.role_for(ship_name),
        "custom": custom,
    }


@router.get("/ship/{ship_name}")
def get_ship_layout(ship_name: str):
    _key(ship_name)
    with _lock:
        return _result(ship_name, _read())


@router.post("/ship/{ship_name}")
def save_ship_layout(ship_name: str, payload: Dict[str, Any] = Body(...)):
    key = _key(ship_name)
    panels = payload.get("panels")
    if not isinstance(panels, list) or not all(isinstance(p, str) for p in panels):
        raise HTTPException(400, "panels must be a list of strings")
    if len(panels) > 64:
        raise HTTPException(400, "too many panels")
    panels = [p.strip()[:60] for p in panels if p.strip()]
    with _lock:
        data = _read()
        data[key] = panels
        _write(data)
        return _result(ship_name, data)


@router.delete("/ship/{ship_name}")
def delete_ship_layout(ship_name: str):
    key = _key(ship_name)
    with _lock:
        data = _read()
        if key in data:
            del data[key]
            _write(data)
        return _result(ship_name, data)


@router.get("/buttons/{ship_name}")
def get_ship_buttons(ship_name: str):
    """Fixed core order plus this ship's specials. Core never shifts."""
    _key(ship_name)
    return {
        "ship": ship_name.strip(),
        "panels": deck_layout.build_layout(ship_name),
        "core": list(deck_layout.CORE_PANELS),
        "specials": deck_layout.specials_for(ship_name),
        "role": deck_layout.role_for(ship_name),
    }
