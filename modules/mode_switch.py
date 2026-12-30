"""Detect the player's current activity mode from the latest telemetry snapshot."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter

router = APIRouter()

MODES = ("flight", "fps", "turret", "mining", "unknown")


def _truthy(v: Any) -> bool:
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "on")
    return bool(v)


def _sources(snapshot: dict):
    """Yield the snapshot and common nested containers that may hold mode fields."""
    yield snapshot
    for key in ("data", "telemetry", "state", "player", "ship", "vehicle"):
        nested = snapshot.get(key)
        if isinstance(nested, dict):
            yield nested
            for sub in ("data", "state"):
                deeper = nested.get(sub)
                if isinstance(deeper, dict):
                    yield deeper


def _find(snapshot: dict, *keys):
    for src in _sources(snapshot):
        for key in keys:
            if key in src and src[key] is not None:
                return src[key]
    return None


def detect_mode(snapshot) -> str:
    if not isinstance(snapshot, dict) or not snapshot:
        return "unknown"
    explicit = _find(snapshot, "mode", "activity", "game_mode")
    if isinstance(explicit, str) and explicit.strip().lower() in MODES[:-1]:
        return explicit.strip().lower()

    ship = snapshot.get("ship") if isinstance(snapshot.get("ship"), dict) else {}
    nested = snapshot.get("data") if isinstance(snapshot.get("data"), dict) else {}
    if not ship and isinstance(nested.get("ship"), dict):
        ship = nested["ship"]
    seat = str(_find(snapshot, "seat", "seat_name") or "").lower()
    master = str(ship.get("master_mode") or _find(snapshot, "master_mode") or "").lower()

    mining = _find(snapshot, "mining", "is_mining", "mining_mode")
    if _truthy(mining) or "mining" in master or "mining" in seat:
        return "mining"
    if _truthy(_find(snapshot, "in_turret", "turret")) or "turret" in seat:
        return "turret"

    on_foot = _find(snapshot, "on_foot", "is_on_foot")
    if on_foot is not None and _truthy(on_foot):
        return "fps"
    in_ship = _find(snapshot, "in_ship", "in_vehicle")
    if in_ship is not None:
        return "flight" if _truthy(in_ship) else "fps"

    ship_name = ship.get("name") or _find(snapshot, "ship_name")
    if ship_name:
        return "flight"
    if on_foot is not None or snapshot.get("player"):
        # Player vitals without any ship/vehicle means the player is on foot.
        return "fps"
    return "unknown"


@router.get("/current")
def current_mode():
    # Late import: avoids circular startup dependency with modules.telemetry.
    from modules import telemetry
    snapshot = telemetry.latest_snapshot if isinstance(telemetry.latest_snapshot, dict) else {}
    return {
        "mode": detect_mode(snapshot),
        "source": snapshot.get("source", "none"),
        "timestamp": snapshot.get("timestamp", 0),
        "status": snapshot.get("status"),
    }
