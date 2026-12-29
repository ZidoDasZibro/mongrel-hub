"""VerseMFD compatibility adapter.

VerseMFD's base app is closed; their example modules and add-ons are open source on GitLab.
This module exposes a thin compatible surface so a converter (or a future import) can map
their panel/module definitions onto Mongrel Hub without rewriting every community contribution.

What we match:
- A normalized telemetry snapshot under keys that VerseMFD-style modules commonly read.
- An action endpoint that accepts the same kind of button/action requests their modules send.

Full plug-and-play requires their module format. Until then this is the connection point
a converter can target.
"""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Body

router = APIRouter()


def _snapshot_for_versemfd() -> Dict[str, Any]:
    """Map our normalized telemetry into a shape close to what VerseMFD modules expect."""
    try:
        from modules.telemetry import latest_snapshot
    except Exception:
        latest_snapshot = None

    if not latest_snapshot or latest_snapshot.get("status") not in ("live", "real"):
        return {"status": "offline", "source": "mongrel"}

    player = latest_snapshot.get("player") or {}
    ship = latest_snapshot.get("ship") or {}
    loc = latest_snapshot.get("location") or {}

    return {
        "status": "live",
        "source": "mongrel",
        "player": {
            "name": player.get("name"),
            "health": player.get("health"),
            "oxygen": player.get("oxygen"),
            "suit": player.get("suit"),
        },
        "ship": {
            "name": ship.get("name"),
            "speed": ship.get("speed"),
            "hull": ship.get("hull"),
            "shields": ship.get("shields"),
            "power": ship.get("power"),
            "altitude": ship.get("altitude"),
            "shield_front": ship.get("shield_front"),
            "shield_rear": ship.get("shield_rear"),
            "shield_left": ship.get("shield_left"),
            "shield_right": ship.get("shield_right"),
        },
        "location": {
            "system": loc.get("system"),
            "body": loc.get("body"),
            "x": loc.get("x"),
            "y": loc.get("y"),
            "z": loc.get("z"),
        },
        "mode": latest_snapshot.get("mode"),
        "timestamp": latest_snapshot.get("timestamp"),
        "speed": ship.get("speed"),
        "hull": ship.get("hull"),
        "shields": ship.get("shields"),
        "health": player.get("health"),
        "oxygen": player.get("oxygen"),
    }


@router.get("/telemetry")
async def versemfd_telemetry() -> Dict[str, Any]:
    """Compatible telemetry feed for a VerseMFD-style module or converter."""
    return _snapshot_for_versemfd()


@router.post("/action")
async def versemfd_action(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """Accept an action request (button press, emote, etc.).

    Forwards known safe actions to /api/actions/{action}.
    Unknown actions are acknowledged so a converter can log them.
    """
    action = (payload.get("action") or payload.get("name") or "").lower()
    if not action:
        return {"ok": False, "reason": "no action"}

    # Forward to the real actions router
    try:
        from modules.actions import SAFE_ACTIONS
        if action in SAFE_ACTIONS:
            # Call the action endpoint logic directly
            from modules.actions import trigger
            result = await trigger(action)
            return {"ok": True, "forwarded": True, "result": result}
    except Exception:
        pass
    return {"ok": True, "forwarded": False, "action": action, "note": "acknowledged"}


@router.get("/status")
async def versemfd_status() -> Dict[str, Any]:
    return {
        "adapter": "versemfd",
        "compatible": True,
        "notes": (
            "Thin adapter. VerseMFD base is closed; community modules are open source on GitLab. "
            "A converter can target /api/versemfd/telemetry and /api/versemfd/action."
        ),
    }
