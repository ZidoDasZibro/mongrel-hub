from fastapi import APIRouter, Body
from typing import Optional, List, Dict
import json
import os
from pathlib import Path
from modules.storage import atomic_write_json
import math

router = APIRouter()

DATA_DIR = Path(os.getenv("MONGREL_DATA", "data"))
DATA_DIR.mkdir(exist_ok=True)
LANES_FILE = DATA_DIR / "interdiction_lanes.json"

# Approximate comm array range in km (common community value ~150 km)
COMM_ARRAY_RANGE_KM = 150
# Mantis snare effective radius in km
SNARE_RADIUS_KM = 20

def load_lanes() -> List[Dict]:
    if LANES_FILE.exists():
        try:
            return json.loads(LANES_FILE.read_text())
        except Exception:
            pass
    return []

def save_lanes(lanes: List[Dict]):
    atomic_write_json(LANES_FILE, lanes)

LANES = load_lanes()

def calculate_snare_position(origins: List[Dict], destination: Dict, offset_km: float = 50) -> Dict:
    """
    Improved multi-origin snare geometry with coverage percentage.
    Supports 2D (x/y or lat/lon) and basic 3D (adds z if present).
    Places snare outside comm range with coverage notes.
    """
    if not origins:
        return {"error": "No origins provided"}

    def coord(d, *keys):
        for k in keys:
            if d.get(k) is not None:
                return float(d[k])
        return 0.0

    dx = coord(destination, "x", "lon")
    dy = coord(destination, "y", "lat")
    dz = coord(destination, "z")

    ox = sum(coord(o, "x", "lon") for o in origins) / len(origins)
    oy = sum(coord(o, "y", "lat") for o in origins) / len(origins)
    oz = sum(coord(o, "z") for o in origins) / len(origins)

    dist = math.sqrt((dx - ox)**2 + (dy - oy)**2 + (dz - oz)**2)
    if dist == 0:
        return {"error": "Origin and destination are the same"}

    target_dist_from_dest = max(COMM_ARRAY_RANGE_KM + offset_km, SNARE_RADIUS_KM * 2)
    ratio = max(0.05, min(0.95, 1 - (target_dist_from_dest / dist)))
    sx = ox + (dx - ox) * ratio
    sy = oy + (dy - oy) * ratio
    sz = oz + (dz - oz) * ratio

    dist_to_dest = math.sqrt((dx - sx)**2 + (dy - sy)**2 + (dz - sz)**2)
    outside_comm = dist_to_dest > COMM_ARRAY_RANGE_KM

    # Coverage percentage: how much of the route the snare radius covers
    # Approximate as fraction of route length within snare radius of the point
    coverage_km = min(dist, SNARE_RADIUS_KM * 2)
    coverage_pct = round(min(100.0, (coverage_km / max(dist, 1)) * 100), 1)

    return {
        "snare_position": {"x": round(sx, 2), "y": round(sy, 2), "z": round(sz, 2)},
        "distance_to_destination_km": round(dist_to_dest, 1),
        "outside_comm_array": outside_comm,
        "snare_radius_km": SNARE_RADIUS_KM,
        "comm_array_range_km": COMM_ARRAY_RANGE_KM,
        "coverage_pct": coverage_pct,
        "origins_used": len(origins),
        "coverage_note": f"Approx {coverage_pct}% route coverage. Averaged multi-origin (3D-aware). For precise SnarePlan cones use exact coordinates and multiple test points.",
        "note": "Feed live telemetry location to refine. Prefer positions well outside comm array range."
    }

@router.get("/locations")
async def get_locations():
    return {
        "members": [],
        "interdiction_fields": [],
        "favorite_lanes": LANES,
        "note": "Live locations from telemetry. Use /calculate for snare positions."
    }

@router.post("/calculate")
async def calculate(
    origins: List[Dict] = Body(...),
    destination: Dict = Body(...),
    offset_km: float = Body(50)
):
    result = calculate_snare_position(origins, destination, offset_km)
    return result

@router.get("/lanes")
async def get_lanes():
    return {"lanes": LANES}

@router.post("/lanes")
async def save_lane(
    name: str = Body(...),
    origin: Dict = Body(...),
    destination: Dict = Body(...),
    notes: Optional[str] = Body(None)
):
    if len(LANES) >= 5:
        return {"error": "Maximum 5 favorite lanes per user (expand later)"}
    lane = {
        "name": name,
        "origin": origin,
        "destination": destination,
        "notes": notes,
        "calculation": calculate_snare_position([origin], destination)
    }
    LANES.append(lane)
    save_lanes(LANES)
    return {"saved": lane, "total": len(LANES)}

@router.get("/status")
async def map_status():
    return {
        "module": "map",
        "status": "active",
        "features": ["snare-line-calculator", "favorite-lanes", "comm-array-check", "telemetry-positioning"]
    }
