"""Party beacons: short-lived shared markers (medic, fuel, backup, danger, custom).

Stored in data/beacons.json. Expired beacons are dropped automatically.
"""
from __future__ import annotations

import json
import math
import os
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, HTTPException

router = APIRouter()

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.getenv("MONGREL_DATA", str(ROOT / "data")))
if not DATA.is_absolute():
    DATA = ROOT / DATA
BEACONS_FILE = DATA / "beacons.json"

KINDS = {"medic", "fuel", "backup", "danger", "custom"}
DEFAULT_TTL_S = 900
MAX_TTL_S = 7 * 24 * 3600
_lock = threading.Lock()


def _read() -> list:
    try:
        data = json.loads(BEACONS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if isinstance(data, dict):
        data = data.get("beacons", [])
    return [b for b in data if isinstance(b, dict)] if isinstance(data, list) else []


def _write(beacons: list) -> None:
    BEACONS_FILE.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".beacons.", dir=str(BEACONS_FILE.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"beacons": beacons}, f, ensure_ascii=False, indent=2)
        os.replace(tmp, BEACONS_FILE)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _live(beacons: list, now: Optional[float] = None) -> list:
    now = time.time() if now is None else now
    return [b for b in beacons if not isinstance(b.get("expires_at"), (int, float)) or b["expires_at"] > now]


def _number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        try:
            value = float(value)
        except (TypeError, ValueError):
            raise HTTPException(400, f"{name} must be a number")
    value = float(value)
    if not math.isfinite(value):
        raise HTTPException(400, f"{name} must be a finite number")
    return value


def _local_live():
    with _lock:
        stored = _read()
        live = _live(stored)
        if len(live) != len(stored):
            _write(live)
    return live


def _merge_local(remote: list) -> None:
    """Mirror central beacons into the local backup (central copy wins per beacon_id)."""
    with _lock:
        local = {b.get("beacon_id"): b for b in _live(_read())}
        for b in remote:
            if isinstance(b, dict) and b.get("beacon_id"):
                local[b["beacon_id"]] = b
        _write(_live(list(local.values())))


def _filter_group_local(live, group):
    # Late import: avoids circular import with modules.groups at startup.
    from modules.groups import get_group_members
    members = get_group_members(group)
    if members is None:
        return [], False
    wanted = {m.casefold() for m in members}
    code = group.strip().upper()
    return [b for b in live
            if str(b.get("group") or "").upper() == code
            or str(b.get("creator") or b.get("member") or "").casefold() in wanted], True


@router.get("/list")
def list_beacons(system: str = "", group: Optional[str] = None):
    grouped = bool(group is not None and group.strip())
    if grouped:
        # Group beacons: pull from the central hub first, fall back to the local backup.
        from modules.groups import central_request
        params = {"group": group.strip()}
        if system:
            params["system"] = system
        status, data = central_request("GET", "/api/beacons/list", params=params)
        if status == 200 and isinstance(data, dict) and isinstance(data.get("beacons"), list):
            remote = [b for b in data["beacons"] if isinstance(b, dict)]
            _merge_local(remote)
            return {"beacons": remote, "count": len(remote), "kinds": sorted(KINDS),
                    "group": group.strip().upper(), "group_known": data.get("group_known", True),
                    "source": "central"}
    live = _local_live()
    if system:
        live = [b for b in live if str(b.get("system") or "").casefold() == system.strip().casefold()]
    group_known = None
    if grouped:
        live, group_known = _filter_group_local(live, group)
    live.sort(key=lambda b: b.get("created_at") or 0, reverse=True)
    result = {"beacons": live, "count": len(live), "kinds": sorted(KINDS), "source": "local"}
    if group_known is not None:
        result["group"] = group.strip().upper()
        result["group_known"] = group_known
    return result


@router.post("/create")
def create_beacon(payload: Dict[str, Any] = Body(...)):
    kind = str(payload.get("kind") or "custom").strip().lower()
    if kind not in KINDS:
        raise HTTPException(400, "kind must be one of: " + ", ".join(sorted(KINDS)))
    x = _number(payload.get("x", 0), "x")
    y = _number(payload.get("y", 0), "y")
    z = _number(payload.get("z", 0), "z")
    ttl = payload.get("ttl_s", DEFAULT_TTL_S)
    ttl = _number(DEFAULT_TTL_S if ttl is None else ttl, "ttl_s")
    if ttl <= 0 or ttl > MAX_TTL_S:
        raise HTTPException(400, f"ttl_s must be between 1 and {MAX_TTL_S}")
    label = str(payload.get("label") or "").strip()[:120]
    system = str(payload.get("system") or "").strip()[:60]
    creator = str(payload.get("creator") or payload.get("member") or "").strip()[:80]
    beacon_group = str(payload.get("group") or "").strip().upper()[:12]
    now = time.time()
    beacon = {
        "beacon_id": uuid.uuid4().hex[:12],
        "kind": kind,
        "x": x, "y": y, "z": z,
        "label": label,
        "system": system,
        "creator": creator or None,
        "group": beacon_group or None,
        "ttl_s": ttl,
        "created_at": now,
        "expires_at": now + ttl,
    }
    with _lock:
        beacons = _live(_read())
        while any(b.get("beacon_id") == beacon["beacon_id"] for b in beacons):
            beacon["beacon_id"] = uuid.uuid4().hex[:12]
        beacons.append(beacon)
        _write(beacons)
    source = "local"
    if beacon_group:
        # Group beacon: share it through the central hub; the local copy is the backup.
        from modules.groups import central_request
        status, data = central_request("POST", "/api/beacons/create", json_body=beacon)
        if status == 200 and isinstance(data, dict) and data.get("created"):
            source = "central"
    return {"created": True, "beacon": beacon, "source": source}


@router.delete("/{beacon_id}")
def delete_beacon(beacon_id: str, group: Optional[str] = None):
    with _lock:
        existing = next((b for b in _read() if b.get("beacon_id") == beacon_id), None)
    central_deleted = False
    if (group is not None and group.strip()) or (existing and existing.get("group")):
        from modules.groups import central_request
        status, _data = central_request("DELETE", f"/api/beacons/{beacon_id}")
        central_deleted = status == 200
    local_deleted = False
    with _lock:
        beacons = _read()
        kept = [b for b in beacons if b.get("beacon_id") != beacon_id]
        if len(kept) != len(beacons):
            local_deleted = True
            _write(_live(kept))
    if not local_deleted and not central_deleted:
        raise HTTPException(404, "Beacon not found")
    return {"deleted": True, "beacon_id": beacon_id, "source": "central" if central_deleted else "local"}
