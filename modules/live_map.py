from fastapi import APIRouter
import httpx
import os
import math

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
            "heading": ship.get("heading") or loc.get("heading"),
            "timestamp": latest_snapshot.get("timestamp"),
            "source": "local"
        }
    except Exception:
        return None

def _distance(a, b):
    """Simple Euclidean distance. None if either point is incomplete."""
    try:
        ax, ay, az = a.get("x"), a.get("y"), a.get("z")
        bx, by, bz = b.get("x"), b.get("y"), b.get("z")
        if None in (ax, ay, az, bx, by, bz):
            return None
        return math.sqrt((ax - bx) ** 2 + (ay - by) ** 2 + (az - bz) ** 2)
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
                            "heading": ship.get("heading") or loc.get("heading"),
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

    local = _local_member()
    if local and not any(m.get("id") == local.get("id") for m in members):
        members.append(local)
        if not note and source == "hub":
            note = "Hub + local position"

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

    # Jump path: nearest snare from the best origin (local preferred)
    jump_path = None
    origin = local or next((m for m in members if m.get("x") is not None), None)
    if origin and origin.get("x") is not None and snares:
        # Pick the nearest snare by distance
        best = None
        best_dist = None
        for s in snares:
            d = _distance(origin, s.get("position") or {})
            if d is not None and (best_dist is None or d < best_dist):
                best = s
                best_dist = d
        if best:
            jump_path = {
                "from": {"x": origin.get("x"), "y": origin.get("y"), "z": origin.get("z")},
                "to": best["position"],
                "name": best.get("name"),
                "distance": best_dist,
                "note": "Nearest saved snare lane",
                "source": origin.get("source")
            }
    elif origin and origin.get("x") is not None:
        # No snare: short forward offset using heading if we have it, else a small +x
        heading = origin.get("heading")
        offset = 50000
        if heading is not None:
            try:
                rad = math.radians(float(heading))
                dx = math.cos(rad) * offset
                dz = math.sin(rad) * offset
            except Exception:
                dx, dz = offset, 0
        else:
            dx, dz = offset, 0
        jump_path = {
            "from": {"x": origin.get("x"), "y": origin.get("y"), "z": origin.get("z")},
            "to": {"x": (origin.get("x") or 0) + dx, "y": origin.get("y"), "z": (origin.get("z") or 0) + dz},
            "note": "Forward offset (no snare lane saved)",
            "source": origin.get("source")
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
