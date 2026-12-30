"""
Org ranks, permissions, ops calendar, and op codes.
"""
from fastapi import APIRouter, Body, Depends, HTTPException
from typing import Dict, List
import json
import os
from pathlib import Path
from modules.storage import atomic_write_json
from datetime import datetime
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
    atomic_write_json(path, data)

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

def _local_create_code(op_id: str) -> dict:
    import secrets
    code = secrets.token_hex(4).upper()
    entry = {"op_id": op_id, "created": datetime.utcnow().isoformat()}
    CODES[code] = entry
    save_json(CODES_FILE, CODES)
    return {"code": code, **entry}


@router.post("/op-code")
async def create_op_code(op_id: str = Body(..., embed=True), session=Depends(require_permission("manage_ops"))):
    """Create an OP code. Central hub first, local data/op_codes.json as fallback."""
    # Late import: avoids circular startup dependency with modules.groups.
    from modules.groups import central_request, _central_unavailable
    status, data = central_request("POST", "/api/ops/op-code", json_body={"op_id": op_id})
    if status == 200 and isinstance(data, dict) and data.get("code"):
        code = str(data["code"]).upper()
        entry = {"op_id": op_id, "created": data.get("created") or datetime.utcnow().isoformat()}
        CODES[code] = entry
        save_json(CODES_FILE, CODES)
        return {"code": code, "op_id": op_id, "source": "central"}
    if not _central_unavailable(status, data):
        detail = data.get("detail") if isinstance(data, dict) else None
        raise HTTPException(status, detail or "Central hub rejected the request")
    local = _local_create_code(op_id)
    return {**local, "source": "local"}


@router.post("/join-code")
async def join_with_code(code: str = Body(..., embed=True)):
    """Join with an OP code. Central hub first, local data/op_codes.json as fallback."""
    from modules.groups import central_request, _central_unavailable
    code = str(code or "").strip().upper()
    if not code:
        raise HTTPException(status_code=400, detail="code is required")
    status, data = central_request("POST", "/api/ops/join-code", json_body={"code": code})
    if status == 200 and isinstance(data, dict) and data.get("op_id"):
        entry = {"op_id": data["op_id"], "created": data.get("created") or datetime.utcnow().isoformat()}
        CODES[code] = entry
        save_json(CODES_FILE, CODES)
        return {"joined": True, "op_id": data["op_id"], "source": "central"}
    if status == 404 and isinstance(data, dict) and data.get("detail") == "Invalid code":
        raise HTTPException(status_code=404, detail="Invalid code")
    if not _central_unavailable(status, data):
        detail = data.get("detail") if isinstance(data, dict) else None
        raise HTTPException(status, detail or "Central hub rejected the request")
    entry = CODES.get(code)
    if not entry:
        raise HTTPException(status_code=404, detail="Invalid code")
    return {"joined": True, "op_id": entry["op_id"], "source": "local"}
