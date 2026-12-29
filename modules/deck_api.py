"""Flat telemetry values for deck and dashboard clients."""
from __future__ import annotations

import math
import time
from typing import Any

from fastapi import APIRouter

from modules import telemetry
from modules.mode_switch import _find, _truthy, detect_mode

router = APIRouter()
FRESH_SECONDS = 10.0


async def _snapshot() -> dict:
    # Same on-demand collection used by /api/telemetry/latest for deck devices.
    try:
        await telemetry.telemetry_latest()
    except Exception:
        pass
    snapshot = telemetry.latest_snapshot
    return snapshot if isinstance(snapshot, dict) else {}


def _number(v: Any):
    if isinstance(v, dict):
        if v.get("fraction") is not None:
            n = _number(v.get("fraction"))
            if n is not None:
                return round(n * 100.0, 1)
        return _number(v.get("current"))
    if v is None or isinstance(v, (bool, list, tuple)):
        return None
    try:
        n = float(v)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(n):
        return None
    return v if isinstance(v, (int, float)) else n


def _first(*values):
    for v in values:
        n = _number(v)
        if n is not None:
            return n
    return None


def _live(snapshot: dict) -> bool:
    ts = _number(snapshot.get("timestamp"))
    if ts is None or ts <= 0 or snapshot.get("status") != "live":
        return False
    age = time.time() - ts
    return -FRESH_SECONDS <= age <= FRESH_SECONDS


def build_values(snapshot) -> dict:
    if not isinstance(snapshot, dict):
        snapshot = {}
    ship = snapshot.get("ship")
    nested = snapshot.get("data") if isinstance(snapshot.get("data"), dict) else {}
    if ship is None:
        ship = nested.get("ship")
    s = ship if isinstance(ship, dict) else {}
    if isinstance(ship, dict):
        name = ship.get("name") or ship.get("display_name")
    else:
        name = ship if isinstance(ship, str) else None
    name = name or _find(snapshot, "ship_name")
    name = str(name) if name is not None and name != "" else None

    shields = _first(s.get("shields"), _find({k: v for k, v in snapshot.items() if k != "ship"}, "shields"))
    if shields is None:
        faces = s.get("shield_faces")
        values = []
        if isinstance(faces, list):
            values = [n for n in (_number(x) for x in faces) if n is not None]
        if not values:
            for face in ("front", "rear", "left", "right", "top", "bottom"):
                n = _number(s.get("shield_" + face))
                if n is not None:
                    values.append(n)
        if values:
            shields = round(sum(values) / len(values), 1)

    quantum = snapshot.get("quantum") if isinstance(snapshot.get("quantum"), dict) else {}
    if not quantum and isinstance(nested.get("quantum"), dict):
        quantum = nested["quantum"]

    mode = detect_mode(snapshot)
    on_foot = _find(snapshot, "on_foot", "is_on_foot")
    return {
        "speed": _first(s.get("speed"), _find(snapshot, "speed", "velocity")),
        "altitude": _first(s.get("altitude"), s.get("radar_altitude"), _find(snapshot, "altitude")),
        "heading": _first(s.get("heading"), _find(snapshot, "heading")),
        "shields": shields,
        "fuel": _first(s.get("fuel"), s.get("fuel_h2"), s.get("fuel_qt"), _find(snapshot, "fuel")),
        "qt_progress": _first(_find(snapshot, "qt_progress", "quantum_progress"), s.get("qt_progress"), quantum.get("progress")),
        "on_foot": _truthy(on_foot) if on_foot is not None else mode == "fps",
        "in_turret": mode == "turret",
        "mining": mode == "mining",
        "ship": name,
        "status": "live" if _live(snapshot) else "offline",
    }


@router.get("/values")
async def deck_values():
    snapshot = await _snapshot()
    try:
        return build_values(snapshot)
    except Exception:
        return build_values({})


@router.get("/mode")
async def deck_mode():
    snapshot = await _snapshot()
    try:
        return {"mode": detect_mode(snapshot)}
    except Exception:
        return {"mode": "unknown"}
