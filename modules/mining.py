from fastapi import APIRouter, Body, UploadFile, File, HTTPException
from typing import Optional, List, Dict
import json
import os
from pathlib import Path
from modules.storage import atomic_write_json

router = APIRouter()

DATA_DIR = Path(os.getenv("MONGREL_DATA", "data"))
DATA_DIR.mkdir(exist_ok=True)
RS_FILE = DATA_DIR / "rs_signatures.json"
BLUEPRINTS_FILE = DATA_DIR / "blueprints.json"

# Default starter signatures (expandable via import or edit)
DEFAULT_RS = {
    "10001": {"ore": "Quantanium", "nodes": 2, "rarity": "rare", "notes": "Volatile – use careful extraction"},
    "10002": {"ore": "Quantanium", "nodes": 4, "rarity": "rare", "notes": "High yield, high risk"},
    "20001": {"ore": "Bexalite", "nodes": 3, "rarity": "uncommon", "notes": "Stable refining target"},
    "20002": {"ore": "Agricium", "nodes": 5, "rarity": "common", "notes": "Good bulk"},
    "30001": {"ore": "Laranite", "nodes": 2, "rarity": "uncommon", "notes": ""},
    "40001": {"ore": "Taranite", "nodes": 1, "rarity": "rare", "notes": ""},
}

def load_rs() -> Dict:
    if RS_FILE.exists():
        try:
            return json.loads(RS_FILE.read_text())
        except Exception:
            pass
    return DEFAULT_RS.copy()

def save_rs(data: Dict):
    atomic_write_json(RS_FILE, data)

def load_blueprints() -> List[Dict]:
    if BLUEPRINTS_FILE.exists():
        try:
            return json.loads(BLUEPRINTS_FILE.read_text())
        except Exception:
            pass
    return []

def save_blueprints(data: List[Dict]):
    atomic_write_json(BLUEPRINTS_FILE, data)

RS_MAP = load_rs()
BLUEPRINTS = load_blueprints()

# Simple local blueprint catalog (expandable)
BLUEPRINT_CATALOG = [
    {"item": "Aves Helmet", "category": "Armor", "ores": ["Quantanium", "Bexalite"], "source": "Contract"},
    {"item": "Fuselage", "category": "Ship", "ores": ["Laranite", "Agricium"], "source": "Crafting"},
    {"item": "Power Plant", "category": "Component", "ores": ["Taranite"], "source": "Mission"},
    {"item": "Shield Generator", "category": "Component", "ores": ["Bexalite", "Agricium"], "source": "Contract"},
    {"item": "Cooler", "category": "Component", "ores": ["Laranite"], "source": "Mission"},
    {"item": "Mining Laser", "category": "Tool", "ores": ["Quantanium"], "source": "Crafting"},
]

@router.post("/blueprints/import-log")
async def import_log(file: UploadFile = File(...)):
    """Scan game.log-style text for common blueprint award patterns."""
    content = await file.read(50 * 1024 * 1024 + 1)
    if len(content) > 50 * 1024 * 1024:
        raise HTTPException(413, "Log file too large (max 50 MB)")
    text = content.decode(errors="ignore")
    found = []
    patterns = ["blueprint", "awarded", "unlocked", "crafting", "item received"]
    for line in text.splitlines():
        low = line.lower()
        if any(p in low for p in patterns):
            found.append(line.strip())
    return {
        "scanned_lines": len(text.splitlines()),
        "potential_awards": found[:50],
        "note": "Expanded pattern matching. Feed real Star Citizen game.log for best results."
    }

HOLD_FILE = DATA_DIR / "hold.json"
REFINERY_FILE = DATA_DIR / "refinery.json"

def load_hold() -> List[Dict]:
    if HOLD_FILE.exists():
        try:
            return json.loads(HOLD_FILE.read_text())
        except Exception:
            pass
    return []

def save_hold(data: List[Dict]):
    atomic_write_json(HOLD_FILE, data)

def load_refinery() -> List[Dict]:
    if REFINERY_FILE.exists():
        try:
            return json.loads(REFINERY_FILE.read_text())
        except Exception:
            pass
    return []

def save_refinery(data: List[Dict]):
    atomic_write_json(REFINERY_FILE, data)

HOLD = load_hold()
REFINERY = load_refinery()

@router.get("/hold")
async def get_hold():
    return {"hold": HOLD, "total_items": len(HOLD)}

@router.post("/hold")
async def set_hold(items: List[Dict] = Body(...)):
    global HOLD
    HOLD = items
    save_hold(HOLD)
    return {"saved": True, "items": len(HOLD)}

@router.get("/refinery")
async def get_refinery():
    now = __import__("time").time()
    active = []
    for job in REFINERY:
        eta = job.get("eta_seconds")
        started = job.get("started", now)
        remaining = max(0, (eta or 0) - (now - started)) if eta else None
        active.append({**job, "remaining_seconds": remaining})
    return {"jobs": active}

@router.post("/refinery")
async def add_refinery_job(ore: str = Body(...), amount: float = Body(0), eta_seconds: float = Body(0)):
    job = {
        "ore": ore,
        "amount": amount,
        "eta_seconds": eta_seconds,
        "started": __import__("time").time(),
        "status": "refining"
    }
    REFINERY.append(job)
    save_refinery(REFINERY)
    return {"added": True, "job": job}

@router.get("/blueprints/needs")
async def blueprint_needs():
    """Compare tracked blueprints against shared inventory and local hold. Show ores still needed."""
    try:
        # Late import: avoids circular import with modules.inventory.
        from modules.inventory import INVENTORY
    except Exception:
        INVENTORY = []
    have = {}
    for e in INVENTORY:
        for item in e.get("items", []):
            name = str(item.get("name") or item.get("item") or "").lower()
            qty = item.get("quantity") or 1
            have[name] = have.get(name, 0) + (qty if isinstance(qty, (int, float)) else 1)
    for h in HOLD:
        name = str(h.get("ore") or h.get("name") or "").lower()
        qty = h.get("amount") or h.get("quantity") or 1
        have[name] = have.get(name, 0) + (qty if isinstance(qty, (int, float)) else 1)

    results = []
    for bp in BLUEPRINTS:
        ores = bp.get("ores_needed") or []
        missing = []
        for ore in ores:
            key = ore.lower()
            if have.get(key, 0) < 1:
                missing.append(ore)
        results.append({
            "item": bp.get("item"),
            "ores_needed": ores,
            "missing": missing,
            "complete": len(missing) == 0
        })
    return {"tracked": results, "have_summary": have}

@router.post("/rs")
async def lookup_rs(rs: str = Body(..., embed=True)):
    key = str(rs).strip()
    info = RS_MAP.get(key)
    if not info:
        return {"rs": key, "found": False, "message": "Unknown signature. Import updated RS data or add manually."}
    return {"rs": key, "found": True, **info}

@router.post("/rs/import")
async def import_rs(file: UploadFile = File(...)):
    content = await file.read(2 * 1024 * 1024 + 1)
    if len(content) > 2 * 1024 * 1024:
        raise HTTPException(413, "RS JSON file too large (max 2 MB)")
    try:
        data = json.loads(content)
        if isinstance(data, dict):
            RS_MAP.update(data)
            save_rs(RS_MAP)
            return {"imported": len(data), "total": len(RS_MAP)}
        return {"error": "Expected JSON object of rs → info"}
    except Exception as e:
        return {"error": str(e)}

@router.post("/break")
async def break_advice(
    mass: float = Body(...),
    resistance: float = Body(...),
    instability: float = Body(0),
    laser_power: float = Body(100),
    gadgets: Optional[list] = Body(None)
):
    base_power = min(100, max(20, resistance * 1.2))
    suggested_power = base_power
    risk = "low"
    tips = []

    if instability > 30:
        suggested_power = max(suggested_power - 10, 25)
        risk = "high"
        tips.append("High instability – reduce power and use damping gadgets")
    elif instability > 15:
        risk = "medium"
        tips.append("Moderate instability – watch fracture meter")

    if resistance > 70:
        tips.append("High resistance – consider power increase or Fracture gadgets")
        suggested_power = min(100, suggested_power + 10)

    if mass > 5000:
        tips.append("Large mass – expect longer break time")

    if not tips:
        tips.append("Standard break – start at suggested power and adjust")

    return {
        "mass": mass,
        "resistance": resistance,
        "instability": instability,
        "suggested_power_pct": round(suggested_power, 1),
        "risk": risk,
        "tips": tips,
        "note": "Heuristic – calibrate with your laser and current patch."
    }

@router.get("/blueprints")
async def get_blueprints():
    return {"tracked": BLUEPRINTS}

@router.post("/blueprints")
async def add_blueprint(item: str = Body(...), ores_needed: List[str] = Body(default=[]), status: str = Body("missing")):
    entry = {"item": item, "ores_needed": ores_needed, "status": status}
    BLUEPRINTS.append(entry)
    save_blueprints(BLUEPRINTS)
    return {"added": entry, "total": len(BLUEPRINTS)}

@router.get("/farm/{item}")
async def farm_blueprint(item: str):
    """Best path to farm a blueprint. Tries local catalog first, then live Star Citizen Wiki API."""
    matches = [b for b in BLUEPRINT_CATALOG if item.lower() in b["item"].lower()]
    if matches:
        bp = matches[0]
        path = []
        if bp["source"] == "Contract":
            path.append("Run contracts that list this as a reward.")
        elif bp["source"] == "Mission":
            path.append("Complete related missions. Check faction standing.")
        else:
            path.append("Craft if you have the blueprint, or farm the listed ores.")
        path.append(f"Ores needed: {', '.join(bp['ores'])}")
        path.append("Use Mining tab + RS lookup for materials.")
        return {
            "item": bp["item"],
            "found": True,
            "source": "local",
            "category": bp["category"],
            "recommended_path": path
        }

    # Fallback to live API
    try:
        import httpx
        async with httpx.AsyncClient(timeout=8) as client:
            r = await client.get("https://api.star-citizen.wiki/api/blueprints", params={"filter[search]": item, "page[size]": 5})
            if r.status_code == 200:
                data = r.json()
                items = data.get("data", [])
                if items:
                    first = items[0]
                    return {
                        "item": item,
                        "found": True,
                        "source": "star-citizen-wiki",
                        "api_data": first,
                        "recommended_path": [
                            "See unlocking missions / ingredients in the API data.",
                            "Cross-check on scmdb.net for the most efficient contract or mission chain.",
                            "Gather required materials via mining or purchase."
                        ]
                    }
    except Exception:
        pass

    return {"item": item, "found": False, "message": "Not found locally or via Wiki API. Check scmdb.net manually."}

@router.get("/status")
async def mining_status():
    return {
        "module": "mining",
        "rs_count": len(RS_MAP),
        "blueprints": len(BLUEPRINTS),
        "features": ["rs-lookup", "rs-import", "break-advice", "targets-from-blueprints", "blueprint-tracking", "linux-hotkey-ocr-scanner", "live-wiki-farm"]
    }
