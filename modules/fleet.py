from fastapi import APIRouter, UploadFile, File, Body, Depends, HTTPException
from pydantic import BaseModel
from typing import List, Optional, Dict, Any
import json
from modules.org import require_permission

router = APIRouter()

# In-memory store for scaffold (replace with DB later)
org_fleet: Dict[str, Any] = {}
personal_shares: Dict[str, Any] = {}

class FleetItem(BaseModel):
    ship: str
    count: int
    owner_id: Optional[str] = None  # anonymous by default

@router.get("/org")
async def get_org_fleet():
    # Aggregate only
    totals = {}
    for item in org_fleet.values():
        ship = item.get("ship") or item.get("name") or "Unknown"
        count = item.get("count", 1)
        totals[ship] = totals.get(ship, 0) + count
    return {"fleet": totals, "note": "Anonymous totals only", "items": len(org_fleet)}

@router.get("/personal")
async def get_personal_hangars():
    """Shared personal hangars (only those who opted in)."""
    shared = []
    for owner, ships in personal_shares.items():
        shared.append({"owner": owner, "ships": ships})
    return {"hangars": shared, "count": len(shared)}

@router.post("/personal")
async def share_personal_hangar(owner: str = Body(...), ships: List[Dict] = Body(...)):
    """Opt-in personal hangar share. Controlled by config checkbox on the client."""
    personal_shares[owner] = ships
    return {"shared": True, "owner": owner, "ships": len(ships)}

@router.delete("/personal/{owner}")
async def unshare_personal(owner: str):
    personal_shares.pop(owner, None)
    return {"removed": True}

@router.post("/import")
async def import_fleet(items: List[FleetItem], session=Depends(require_permission("manage_ops"))):
    # Placeholder for structured import
    for i, item in enumerate(items):
        org_fleet[f"item_{len(org_fleet)}_{i}"] = item.dict()
    return {"imported": len(items), "note": "Structured import"}

@router.post("/import-json")
async def import_fleetview_json(file: UploadFile = File(...), session=Depends(require_permission("manage_ops"))):
    """Import fleetview.json (or similar CCU Game / Hangar export)."""
    content = await file.read(5 * 1024 * 1024 + 1)
    if len(content) > 5 * 1024 * 1024:
        raise HTTPException(413, "Fleet JSON file too large (max 5 MB)")
    try:
        data = json.loads(content)
        # Flexible parser: look for common structures
        imported = 0
        if isinstance(data, list):
            for i, item in enumerate(data):
                if isinstance(item, dict):
                    org_fleet[f"json_{len(org_fleet)}_{i}"] = {
                        "ship": item.get("name") or item.get("ship") or item.get("title") or "Unknown",
                        "count": item.get("count", 1),
                        "raw": item
                    }
                    imported += 1
        elif isinstance(data, dict):
            # Common keys in fleet exports
            ships = data.get("ships") or data.get("fleet") or data.get("items") or []
            if isinstance(ships, list):
                for i, item in enumerate(ships):
                    if isinstance(item, dict):
                        org_fleet[f"json_{len(org_fleet)}_{i}"] = {
                            "ship": item.get("name") or item.get("ship") or "Unknown",
                            "count": item.get("count", 1),
                            "raw": item
                        }
                        imported += 1
            else:
                org_fleet["raw_json"] = data
                imported = 1
        return {"imported": imported, "filename": file.filename, "note": "fleetview.json style import"}
    except Exception as e:
        return {"error": str(e)}

@router.get("/status")
async def fleet_status():
    return {"module": "fleet", "status": "scaffold + json import", "opt_in": "profile checkbox after Discord login", "items": len(org_fleet)}
