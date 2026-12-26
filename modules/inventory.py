from fastapi import APIRouter, Body, Depends, HTTPException, Request
from typing import List, Dict, Optional
import json
import os
import httpx
from pathlib import Path

router = APIRouter()

DATA_DIR = Path(os.getenv("MONGREL_DATA", "data"))
DATA_DIR.mkdir(exist_ok=True)
INVENTORY_FILE = DATA_DIR / "org_inventory.json"

def load_inventory() -> List[Dict]:
    if INVENTORY_FILE.exists():
        try:
            return json.loads(INVENTORY_FILE.read_text())
        except Exception:
            pass
    return []

def save_inventory(data: List[Dict]):
    INVENTORY_FILE.write_text(json.dumps(data, indent=2))

INVENTORY = load_inventory()

def get_current_user(request: Request):
    """Pull Discord identity from the signed session cookie. Sharing is on by default."""
    from modules.org import get_session
    session = get_session(request)
    if not session or not session.get("authenticated"):
        raise HTTPException(401, "Login with Discord required to share inventory")
    return session

WANTED_FILE = DATA_DIR / "wanted_items.json"

def load_wanted() -> List[Dict]:
    if WANTED_FILE.exists():
        try:
            return json.loads(WANTED_FILE.read_text())
        except Exception:
            pass
    return []

def save_wanted(data: List[Dict]):
    WANTED_FILE.write_text(json.dumps(data, indent=2))

WANTED = load_wanted()

async def maybe_notify_webhook(item_name: str, owner: str, location: str, wanted_match: bool = False):
    """Post to Discord webhook. If notify_on_wanted_only, only fire on matches."""
    try:
        from modules.config import PREFS
        webhook = PREFS.get("discord_webhook") or ""
        if not webhook:
            return
        only_wanted = PREFS.get("notify_on_wanted_only", True)
        if only_wanted and not wanted_match:
            return
        if not PREFS.get("notify_on_item", True) and not wanted_match:
            return
        label = "WANTED" if wanted_match else "Inventory"
        async with httpx.AsyncClient(timeout=5) as client:
            await client.post(webhook, json={
                "content": f"**{label}** — {owner} has **{item_name}** at {location}"
            })
    except Exception:
        pass

def is_wanted(item_name: str) -> bool:
    ql = item_name.lower().strip()
    if not ql:
        return False
    for w in WANTED:
        wn = (w.get("name") or "").lower().strip()
        if not wn:
            continue
        if ql in wn or wn in ql:
            return True
    return False

@router.post("/scan")
async def scan_inventory(
    request: Request,
    location: str = Body(...),
    items: List[Dict] = Body(...),
    user=Depends(get_current_user)
):
    """Record a local inventory scan. Owner identity is shared by default so the org can find who has what."""
    from modules.org import has_permission
    if not has_permission(user, "submit_inventory"):
        raise HTTPException(403, "Permission required to submit inventory")
    entry = {
        "location": location,
        "items": items,
        "owner_id": user["id"],
        "owner_name": user["username"],
        "timestamp": __import__("time").time()
    }
    INVENTORY.append(entry)
    save_inventory(INVENTORY)
    # Notify (smarter: only on wanted matches if configured)
    for item in items:
        name = str(item.get("name") or item.get("item") or "")
        if name:
            match = is_wanted(name)
            await maybe_notify_webhook(name, user["username"], location, wanted_match=match)
    return {"recorded": True, "total_entries": len(INVENTORY), "owner": user["username"]}

@router.get("/wanted")
async def get_wanted(user=Depends(get_current_user)):
    return {"wanted": WANTED}

@router.post("/wanted")
async def add_wanted(name: str = Body(...), notes: str = Body(""), user=Depends(get_current_user)):
    entry = {"name": name, "notes": notes, "added_by": user["username"], "timestamp": __import__("time").time()}
    WANTED.append(entry)
    save_wanted(WANTED)
    return {"added": True, "total": len(WANTED)}

@router.delete("/wanted/{idx}")
async def remove_wanted(idx: int, user=Depends(get_current_user)):
    if 0 <= idx < len(WANTED):
        WANTED.pop(idx)
        save_wanted(WANTED)
    return {"removed": True}

@router.get("/org")
async def get_org_inventory(user=Depends(get_current_user)):
    """Shared org view: who has what, where. Requires login."""
    from modules.org import has_permission
    if not has_permission(user, "view_inventory"):
        raise HTTPException(403, "Permission required")
    return {
        "entries": INVENTORY,
        "total_scans": len(INVENTORY),
        "note": "Owner identity included so members can find who has an item."
    }

@router.get("/search")
async def search_inventory(q: str = "", user=Depends(get_current_user)):
    """Search for an item across the org and see who has it."""
    from modules.org import has_permission
    if not has_permission(user, "view_inventory"):
        raise HTTPException(403, "Permission required")
    ql = q.lower()
    results = []
    for e in INVENTORY:
        for item in e.get("items", []):
            name = str(item.get("name") or item.get("item") or "")
            if ql in name.lower():
                results.append({
                    "item": name,
                    "quantity": item.get("quantity"),
                    "location": e["location"],
                    "owner_id": e["owner_id"],
                    "owner_name": e["owner_name"],
                })
    return {"query": q, "results": results}

@router.get("/status")
async def inventory_status():
    return {
        "module": "inventory",
        "entries": len(INVENTORY),
        "sharing": "on by default (owner identity included)",
        "note": "Use /search to find who in the org has an item."
    }
