from fastapi import APIRouter
from typing import Optional
import httpx
import os
import math
import logging
import time

router = APIRouter()
logger = logging.getLogger(__name__)
_LAST_WARN: dict[str, float] = {}
_WARN_INTERVAL = 60.0

def _warn_throttled(key: str, msg: str) -> None:
    now = time.monotonic()
    if now - _LAST_WARN.get(key, 0.0) >= _WARN_INTERVAL:
        _LAST_WARN[key] = now
        logger.warning(msg, exc_info=True)
    else:
        logger.debug(msg, exc_info=True)

def get_hub_url():
    # Late import: avoids circular startup dependency between live_map, config, groups, and telemetry.
    from modules.config import PREFS
    return PREFS.get("central_hub") or os.getenv("MONGREL_CENTRAL_HUB", "")


def get_group_hub_url():
    """Group traffic goes to the central hub first, defaulting to the hosted hub."""
    from modules.groups import central_settings
    return central_settings()[0]


async def _push_group_telemetry(hub, group):
    """Share our latest live snapshot with the central hub, tagged with the group."""
    try:
        from modules.telemetry import latest_snapshot
        from modules.config import PREFS
        from modules.groups import central_settings
        if not latest_snapshot or latest_snapshot.get("status") not in ("live", "real"):
            return False
        key = central_settings()[1]
        headers = {"X-Hub-Key": key} if key else {}
        async with httpx.AsyncClient(timeout=5) as client:
            r = await client.post(f"{hub}/api/telemetry", headers=headers, json={
                "member_id": PREFS.get("member_id") or "local",
                "member_name": PREFS.get("member_name") or "Local",
                "data": latest_snapshot,
                "group": group.strip().upper(),
            })
        return r.status_code == 200
    except Exception:
        _warn_throttled("push", "live_map: group telemetry push failed")
        return False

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
        logger.debug("live_map: local member unavailable", exc_info=True)
        return None

def _filter_group(members, group):
    """Keep only members of the given OP group. Unknown group -> empty list."""
    from modules.groups import get_group_members
    names = get_group_members(group)
    if names is None:
        return [], False
    wanted = {n.casefold() for n in names}
    kept = [m for m in members
            if str(m.get("name") or "").casefold() in wanted or str(m.get("id") or "").casefold() in wanted]
    return kept, True


def _distance(a, b):
    """Simple Euclidean distance. None if either point is incomplete."""
    try:
        ax, ay, az = a.get("x"), a.get("y"), a.get("z")
        bx, by, bz = b.get("x"), b.get("y"), b.get("z")
        if None in (ax, ay, az, bx, by, bz):
            return None
        return math.sqrt((ax - bx) ** 2 + (ay - by) ** 2 + (az - bz) ** 2)
    except Exception:
        logger.debug("live_map: distance calculation failed", exc_info=True)
        return None

@router.get("/live")
async def live_map(group: Optional[str] = None):
    """HorizonOS-style live view: member positions + snare/interdiction fields.
    Falls back to local telemetry + local lanes when the central hub is unreachable.
    """
    from modules.map_module import LANES, calculate_snare_position

    grouped = bool(group is not None and group.strip())
    hub = get_group_hub_url() if grouped else get_hub_url()
    group_info_central = {}
    pushed = None
    if grouped and hub:
        pushed = await _push_group_telemetry(hub, group)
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
                _warn_throttled("hub_key", "live_map: hub key unavailable")
            params = {"group": group.strip()} if grouped else None
            async with httpx.AsyncClient(timeout=5 if grouped else 4) as client:
                r = await client.get(f"{hub.rstrip('/')}/api/telemetry", headers=headers, params=params)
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
                    if grouped:
                        group_info_central = {"group": group.strip().upper(),
                                              "group_known": data.get("group_known", True)}
                    if not members and not grouped:
                        # Hub returned empty — still show local if available
                        source = "fallback"
                        note = "Hub empty — showing local position"
                else:
                    note = "Hub reachable but returned non-200 — using local fallback"
                    source = "fallback"
        except Exception as e:
            _warn_throttled("hub_fetch", "live_map: hub fetch failed")
            error = str(e)
            note = "Central hub unreachable — using local telemetry"
            source = "fallback"
    else:
        note = "No central hub configured — local mode"
        source = "local"

    local = _local_member()
    if local and (source != "hub" or (not grouped and not any(m.get("id") == local.get("id") for m in members))):
        members.append(local)
        if not note:
            if source == "hub":
                note = "Hub + local position"
            else:
                note = "Showing local position only"

    # Snare / interdiction fields from saved local lanes (always available)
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

    group_info = {}
    if grouped:
        if source == "hub":
            # Central hub already filtered by group membership / group tag.
            group_info = {**group_info_central, "group_source": "central", "pushed": pushed}
        else:
            members, known = _filter_group(members, group)
            group_info = {"group": group.strip().upper(), "group_known": known,
                          "group_source": "local", "pushed": pushed}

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
                logger.debug("live_map: heading offset failed", exc_info=True)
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
        **group_info,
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
