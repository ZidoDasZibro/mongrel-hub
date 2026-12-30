"""
Refinery comparison fed by mining hold.
"""
from fastapi import APIRouter, Body, Depends, HTTPException, Request
from typing import Dict
import json
import os
from pathlib import Path
from modules.storage import atomic_write_json
from modules.org import require_permission

router = APIRouter()

DATA_DIR = Path(os.getenv("MONGREL_DATA", "data"))
HOLD_FILE = DATA_DIR / "mining_hold.json"

# Simple station data (expandable)
STATIONS = {
    "Orison": {"efficiency": 0.92, "specialty": ["Quantanium", "Bexalite"]},
    "Lorville": {"efficiency": 0.88, "specialty": ["Hadanite", "Aphorite"]},
    "Area18": {"efficiency": 0.90, "specialty": ["Laranite", "Agricium"]},
    "Grim HEX": {"efficiency": 0.85, "specialty": ["Quantanium"]}
}

def load_hold():
    if HOLD_FILE.exists():
        try:
            return json.loads(HOLD_FILE.read_text())
        except Exception:
            pass
    return {}

def save_hold(data):
    atomic_write_json(HOLD_FILE, data)

@router.get("/hold")
async def get_hold(session=Depends(require_permission("view_inventory"))):
    return {"hold": load_hold()}

@router.post("/hold")
async def set_hold(hold: Dict = Body(...), session=Depends(require_permission("view_inventory"))):
    save_hold(hold)
    return {"saved": True}

@router.get("/status")
async def refinery_status():
    return {"ok": True}

@router.get("/compare")
async def compare_refineries(request: Request):
    try:
        await require_permission("view_inventory")(request)
    except HTTPException:
        return {"stations": [], "hold": {}, "authenticated": False}
    hold = load_hold()
    results = []
    for station, info in STATIONS.items():
        score = info["efficiency"]
        bonus = 0
        for ore in hold:
            if ore in info["specialty"]:
                bonus += hold[ore] * 0.05
        results.append({
            "station": station,
            "efficiency": info["efficiency"],
            "bonus": round(bonus, 2),
            "total": round(score + bonus, 2)
        })
    results.sort(key=lambda x: x["total"], reverse=True)
    return {"stations": results, "hold": hold}
