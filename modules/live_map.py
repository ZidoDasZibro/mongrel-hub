from fastapi import APIRouter
import httpx
import os

router = APIRouter()

def get_hub_url():
    from modules.config import PREFS
    return PREFS.get("central_hub") or os.getenv("MONGREL_CENTRAL_HUB", "")

def _local_member():
    """Fallback: current local telemetry snapshot when hub is unavailable."""
    try:
        from modules.telemetry import latest_snapshot
        from modules.config import PREFS
        if not latest_snapshot or latest_snapshot.get("status") not in ("live", "real"):
            return None
        loc = latest_snapshot.get("location") or {}
        ship = latest_snapshot.get("ship") or {}
        return {
            "id": PREFS.get("member_id") or "local",
            "name": PREFS.get("member_name") or "Local",
            "x": loc.get("x"),
            "y": loc.get("y"),
            "z": loc.get("z"),
            "system": loc.get("system"),
            "body": loc.get("body"),
            "ship": ship.get("name"),
            "speed": ship.get("speed"),
            "timestamp": latest_snapshot.get("timestamp"),
            "source": "local"
        }
    except Exception:
        return None

@router.get("/live")
async def live_map():
    """HorizonOS-style live view: member positions + snare/interdiction fields.
    Falls back to local telemetry + local lanes when the central hub is unreachable.
    """
    from modules.map_module import LANES, calculate_snare_position

    hub = get_hub_url()
    members = []
    note = None
    error = None
    source = "none"

    if hub:
        try:
            headers = {}
            try:
                from modules.config import PREFS
                key = PREFS.get("hub_key") or os.getenv("MONGREL_HUB_KEY", "")
                if key:
                    headers["X-Hub-Key"] = key
            except Exception:
                pass
            async with httpx.AsyncClient(timeout=4) as client:
                r = await client.get(f"{hub.rstrip('/')}/api/telemetry", headers=headers)
                if r.status_code == 200:
                    data = r.json()
                    for m in data.get("members", []):
                        loc = (m.get("data") or {}).get("location") or {}
                        ship = (m.get("data") or {}).get("ship") or {}
                        members.append({
                            "id": m.get("member_id"),
                            "name": m.get("member_name"),
                            "x": loc.get("x"),
                            "y": loc.get("y"),
                            "z": loc.get("z"),
                            "system": loc.get("system"),
                            "body": loc.get("body"),
                            "ship": ship.get("name"),
                            "speed": ship.get("speed"),
                            "timestamp": m.get("timestamp"),
                            "source": "hub"
                        })
                    source = "hub"
                    if not members:
                        source = "fallback"
                        note = "Hub empty — showing local position"
                else:
                    note = "Hub reachable but returned non-200 — using local fallback"
                    source = "fallback"
        except Exception as e:
            error = str(e)
            note = "Central hub unreachable — using local telemetry"
            source = "fallback"
    else:
        note = "No central hub configured — local mode"
        source = "local"

    if source != "hub":
        local = _local_member()
        if local:
            members.append(local)
            if not note:
                note = "Showing local position only"

    snares = []
    for lane in LANES:
        calc = lane.get("calculation") or calculate_snare_position(
            [lane.get("origin") or {}], lane.get("destination") or {}
        )
        if "snare_position" in calc:
            snares.append({
                "name": lane.get("name"),
                "position": calc["snare_position"],
                "outside_comm": calc.get("outside_comm_array"),
                "radius_km": calc.get("snare_radius_km", 20),
                "notes": lane.get("notes"),
                "source": "local"
            })

    jump_path = None
    local = next((m for m in members if m.get("source") == "local"), None)
    if local and (local.get("x") is not None) and snares:
        target = snares[0]["position"]
        jump_path = {
            "from": {"x": local.get("x"), "y": local.get("y"), "z": local.get("z")},
            "to": target,
            "note": "Current position to first saved snare lane",
            "source": "local"
        }
    elif local and local.get("x") is not None:
        jump_path = {
            "from": {"x": local.get("x"), "y": local.get("y"), "z": local.get("z")},
            "to": {"x": (local.get("x") or 0) + 100000, "y": local.get("y"), "z": local.get("z")},
            "note": "Forward vector (no snare lane saved)",
            "source": "local"
        }

    return {
        "members": members,
        "total_members": len(members),
        "snares": snares,
        "total_snares": len(snares),
        "jump_path": jump_path,
        "source": source,
        "note": note,
        "error": error
    }

@router.get("/status")
async def map_status():
    return {
        "module": "live-map",
        "features": [
            "horizonos-style-member-positions",
            "shared-telemetry",
            "snare-interdiction-fields",
            "jump-path",
            "local-fallback"
        ]
    }
