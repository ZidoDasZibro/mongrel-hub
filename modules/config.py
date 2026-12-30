from fastapi import APIRouter, Body, Depends
from typing import Dict, Any
import json
import os
from pathlib import Path
from modules.org import require_permission
from modules.storage import atomic_write_json

router = APIRouter()

DATA_DIR = Path(os.getenv("MONGREL_DATA", "data"))
DATA_DIR.mkdir(exist_ok=True)
PREFS_FILE = DATA_DIR / "user_prefs.json"

def load_prefs() -> Dict:
    if PREFS_FILE.exists():
        try:
            return json.loads(PREFS_FILE.read_text())
        except Exception:
            pass
    return {
        "member_id": os.getenv("MONGREL_MEMBER_ID", "local"),
        "member_name": os.getenv("MONGREL_MEMBER_NAME", "Mongrel"),
        "central_hub": os.getenv("MONGREL_CENTRAL_HUB", "https://mongrel-hub-central.fly.dev"),
        "hub_key": os.getenv("MONGREL_HUB_KEY", ""),
        "scanner_region": {"left": 700, "top": 300, "width": 500, "height": 200},
        "discord_webhook": "",
        "notify_on_item": True,
        "notify_on_wanted_only": True,
        "personal_hangar_share": False,
        "overlay_enabled": False,
        "overlay_panels": ["telemetry", "mining", "map", "hold"],
        "overlay_position": "top-right",
        "overlay_opacity": 0.85,
        "voice_alerts": {
            "hull_critical": True,
            "shields_low": True,
            "oxygen_low": False,
            "health_low": False,
            "quantum_eta": False,
            "wanted_item": True
        },
        "voice_style": "urgent",
        "voice_name": ""
    }

def save_prefs(data: Dict):
    atomic_write_json(PREFS_FILE, data)

PREFS = load_prefs()

@router.get("/")
async def get_prefs():
    # Return prefs without secrets
    safe = {k: v for k, v in PREFS.items() if k not in ("hub_key", "discord_webhook")}
    safe["hub_key_set"] = bool(PREFS.get("hub_key"))
    safe["webhook_set"] = bool(PREFS.get("discord_webhook"))
    return safe

@router.post("/")
async def update_prefs(updates: Dict[str, Any] = Body(...), session=Depends(require_permission("manage_ops"))):
    PREFS.update(updates)
    save_prefs(PREFS)
    safe = {k: v for k, v in PREFS.items() if k not in ("hub_key", "discord_webhook")}
    safe["hub_key_set"] = bool(PREFS.get("hub_key"))
    safe["webhook_set"] = bool(PREFS.get("discord_webhook"))
    return {"saved": True, "prefs": safe}

@router.get("/scanner-region")
async def get_scanner_region():
    return PREFS.get("scanner_region", {})

@router.post("/scanner-region")
async def set_scanner_region(region: Dict = Body(...)):
    # Accept either a single region or {"inventory": {...}, "assets": {...}}
    PREFS["scanner_region"] = region
    save_prefs(PREFS)
    return {"saved": True, "region": region}
