"""
Streamer mode and auto-update.
"""
from fastapi import APIRouter, Body, Depends
import os
import json
from pathlib import Path
from modules.storage import atomic_write_json
from modules.org import require_permission

router = APIRouter()

DATA_DIR = Path(os.getenv("MONGREL_DATA", "data"))
PREFS_FILE = DATA_DIR / "user_prefs.json"

def load_prefs():
    if PREFS_FILE.exists():
        try:
            return json.loads(PREFS_FILE.read_text())
        except Exception:
            pass
    return {}

def save_prefs(p):
    atomic_write_json(PREFS_FILE, p)

@router.get("/streamer")
async def get_streamer(session=Depends(require_permission("view_inventory"))):
    p = load_prefs()
    return {"streamer_mode": p.get("streamer_mode", False)}

@router.post("/streamer")
async def set_streamer(enabled: bool = Body(..., embed=True), session=Depends(require_permission("manage_ops"))):
    p = load_prefs()
    p["streamer_mode"] = enabled
    save_prefs(p)
    return {"saved": True, "streamer_mode": enabled}

@router.get("/update-check")
async def update_check():
    # Placeholder: in production check GitHub releases
    return {
        "current": "1.15.0",
        "latest": "1.15.0",
        "update_available": False,
        "note": "Auto-update runs when Star Citizen is closed"
    }
