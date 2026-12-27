"""
Org ranks, permissions, ops calendar, and op codes.
"""
from fastapi import APIRouter, Body, Depends, HTTPException
from typing import Dict, List, Any, Optional
import json
import os
from pathlib import Path
from datetime import datetime, timedelta
from modules.org import require_permission

router = APIRouter()

DATA_DIR = Path(os.getenv("MONGREL_DATA", "data"))
DATA_DIR.mkdir(exist_ok=True)
RANKS_FILE = DATA_DIR / "ranks.json"
OPS_FILE = DATA_DIR / "ops.json"
CODES_FILE = DATA_DIR / "op_codes.json"

DEFAULT_RANKS = [
    {"name": "Member", "permissions": ["view_inventory", "view_map"]},
    {"name": "Officer", "permissions": ["view_inventory", "view_map", "manage_ops", "manage_fleet"]},
    {"name": "Leader", "permissions": ["view_inventory", "view_map", "manage_ops", "manage_fleet", "manage_ranks"]}
]

def load_json(path: Path, default):
    if path.exists():
        try:
            return json.loads(path.read_text())
        except Exception:
            pass
    return default

def save_json(path: Path, data):
    path.write_text(json.dumps(data, indent=2))

RANKS = load_json(RANKS_FILE, DEFAULT_RANKS)
OPS = load_json(OPS_FILE, [])
CODES = load_json(CODES_FILE, {})

@router.get("/ranks")
async def get_ranks(session=Depends(require_permission("view_inventory"))):
    return {"ranks": RANKS}

@router.post("/ranks")
async def set_ranks(ranks: List[Dict] = Body(...), session=Depends(require_permission("manage_ranks"))):
    global RANKS
    RANKS = ranks
    save_json(RANKS_FILE, RANKS)
    return {"saved": True, "ranks": RANKS}

@router.get("/ops")
async def get_ops(session=Depends(require_permission("view_inventory"))):
    # return upcoming
    now = datetime.utcnow().isoformat()
    upcoming = [o for o in OPS if o.get("start", "") >= now]
    return {"ops": upcoming}

@router.post("/ops")
async def add_op(op: Dict = Body(...), session=Depends(require_permission("manage_ops"))):
    op.setdefault("id", str(len(OPS) + 1))
    op.setdefault("created", datetime.utcnow().isoformat())
    OPS.append(op)
    save_json(OPS_FILE, OPS)
    return {"saved": True, "op": op}

@router.post("/ops/import-discord")
async def import_discord_ops(events: List[Dict] = Body(...), session=Depends(require_permission("manage_ops"))):
    """Accept Discord scheduled events or channel messages parsed into ops."""
    imported = 0
    for e in events:
        op = {
            "id": e.get("id") or str(len(OPS) + 1),
            "title": e.get("name") or e.get("title") or "Discord Op",
            "start": e.get("scheduled_start_time") or e.get("start"),
            "description": e.get("description") or "",
            "source": "discord",
            "slots": e.get("slots") or []
        }
        if not any(o.get("id") == op["id"] for o in OPS):
            OPS.append(op)
            imported += 1
    save_json(OPS_FILE, OPS)
    return {"imported": imported}

@router.post("/op-code")
async def create_op_code(op_id: str = Body(..., embed=True), session=Depends(require_permission("manage_ops"))):
    import secrets
    code = secrets.token_hex(4).upper()
    CODES[code] = {"op_id": op_id, "created": datetime.utcnow().isoformat()}
    save_json(CODES_FILE, CODES)
    return {"code": code}

@router.post("/join-code")
async def join_with_code(code: str = Body(..., embed=True)):
    entry = CODES.get(code.upper())
    if not entry:
        raise HTTPException(status_code=404, detail="Invalid code")
    return {"joined": True, "op_id": entry["op_id"]}
