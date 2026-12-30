from fastapi import APIRouter, Body, Depends, HTTPException, Request
from typing import List, Dict
import json
import os
import httpx
from pathlib import Path
from modules.storage import atomic_write_json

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
    atomic_write_json(INVENTORY_FILE, data)

INVENTORY = load_inventory()

def get_current_user(request: Request):
    """Pull Discord identity from the signed session cookie. Sharing is on by default."""
    # Late import: avoids circular dependency with modules.org auth helpers.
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
    atomic_write_json(WANTED_FILE, data)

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
    """Record a local inventory scan. Owner identity is shared by default so the org can find who has what.

    Items may include optional fields (backward-compatible):
      quality, crafted (dict of stats), scan_mode ("assets" | "hover")
    Hover-scanned quality/stats are merged into matching item names at the same location
    from a prior Assets scan when possible.
    """
    from modules.org import has_permission
    if not has_permission(user, "submit_inventory"):
        raise HTTPException(403, "Permission required to submit inventory")

    # Normalize items
    normalized = []
    for it in items:
        name = str(it.get("name") or it.get("item") or "").strip()
        if not name:
            continue
        normalized.append({
            "name": name,
            "quantity": it.get("quantity", 1),
            "quality": it.get("quality"),
            "crafted": it.get("crafted"),
            "scan_mode": it.get("scan_mode") or "assets",
            "location": it.get("location") or location,
        })

    # Merge hover quality into existing assets entries at the same location
    loc_key = location.lower().strip()
    for entry in INVENTORY:
        if entry.get("location", "").lower().strip() != loc_key:
            continue
        existing = { (it.get("name") or "").lower(): it for it in entry.get("items", []) }
        for new in normalized:
            if new.get("scan_mode") != "hover":
                continue
            key = new["name"].lower()
            if key in existing:
                # Enrich with quality / crafted if missing
                if new.get("quality") and not existing[key].get("quality"):
                    existing[key]["quality"] = new["quality"]
                if new.get("crafted") and not existing[key].get("crafted"):
                    existing[key]["crafted"] = new["crafted"]
                # Prefer hover scan_mode marker if we enriched
                existing[key]["scan_mode"] = "hover+assets"
        entry["items"] = list(existing.values())

    # Always append the new scan as its own entry (full history)
    entry = {
        "location": location,
        "items": normalized,
        "owner_id": user["id"],
        "owner_name": user["username"],
        "timestamp": __import__("time").time(),
        "scan_mode": normalized[0].get("scan_mode") if normalized else "assets",
    }
    INVENTORY.append(entry)
    save_inventory(INVENTORY)

    for item in normalized:
        name = item["name"]
        if name:
            match = is_wanted(name)
            await maybe_notify_webhook(name, user["username"], location, wanted_match=match)

    return {
        "recorded": True,
        "total_entries": len(INVENTORY),
        "owner": user["username"],
        "items_in_scan": len(normalized),
        "merged": any(it.get("scan_mode") == "hover" for it in normalized),
    }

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
