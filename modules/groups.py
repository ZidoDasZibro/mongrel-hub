"""Private OP groups: short share codes that let party members group up.

Stored in data/groups.json (atomic writes, thread-safe).
"""
from __future__ import annotations

import json
import os
import secrets
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, HTTPException

router = APIRouter()

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.getenv("MONGREL_DATA", str(ROOT / "data")))
if not DATA.is_absolute():
    DATA = ROOT / DATA
GROUPS_FILE = DATA / "groups.json"

# Uppercase letters and digits without ambiguous characters (0/O, 1/I/L).
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 5
_lock = threading.RLock()


def _read() -> Dict[str, dict]:
    try:
        data = json.loads(GROUPS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    groups = data.get("groups", data) if isinstance(data, dict) else {}
    if not isinstance(groups, dict):
        return {}
    return {str(k).upper(): v for k, v in groups.items() if isinstance(v, dict)}


def _write(groups: Dict[str, dict]) -> None:
    GROUPS_FILE.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".groups.", dir=str(GROUPS_FILE.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"groups": groups}, f, ensure_ascii=False, indent=2)
        os.replace(tmp, GROUPS_FILE)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


# ---------------------------------------------------------------------------
# Central hub first (https://mongrel-hub-central.fly.dev), local file as backup.
# ---------------------------------------------------------------------------
import httpx

DEFAULT_CENTRAL = "https://mongrel-hub-central.fly.dev"
CENTRAL_TIMEOUT = 5.0


def central_settings():
    hub = ""
    key = ""
    try:
        # Late import: reads live PREFS without creating a startup import cycle with modules.config.
        from modules.config import PREFS
        hub = PREFS.get("central_hub") or ""
        key = PREFS.get("hub_key") or ""
    except Exception:
        pass
    hub = hub or os.getenv("MONGREL_CENTRAL_HUB", "") or DEFAULT_CENTRAL
    key = key or os.getenv("MONGREL_HUB_KEY", "")
    return hub.rstrip("/"), key


def central_request(method: str, path: str, *, json_body=None, params=None):
    """Call the central hub. Returns (status_code, data) or (None, None) if unreachable."""
    hub, key = central_settings()
    headers = {"X-Hub-Key": key} if key else {}
    try:
        r = httpx.request(method, hub + path, json=json_body, params=params,
                          headers=headers, timeout=CENTRAL_TIMEOUT)
    except Exception:
        return None, None
    try:
        data = r.json()
    except ValueError:
        data = None
    return r.status_code, data


def _mirror(group: dict) -> None:
    code = _norm_code(group.get("code"))
    if not code:
        return
    clean = {k: v for k, v in group.items() if k != "source"}
    with _lock:
        groups = _read()
        groups[code] = clean
        _write(groups)


def _norm_code(code: Any) -> str:
    return str(code or "").strip().upper()


def _name(value: Any, field: str) -> str:
    name = str(value or "").strip()
    if not name:
        raise HTTPException(400, f"{field} is required")
    return name[:80]


def _new_code(existing) -> str:
    for _ in range(1000):
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
        if code not in existing:
            return code
    raise HTTPException(503, "Could not allocate a unique group code")


def get_group(code: str) -> Optional[dict]:
    with _lock:
        return _read().get(_norm_code(code))




def _local_create(name, leader):
    with _lock:
        groups = _read()
        code = _new_code(groups)
        group = {"code": code, "name": name, "leader": leader, "members": [leader],
                 "private": True, "created_at": time.time()}
        groups[code] = group
        _write(groups)
    return group


def _central_unavailable(status, data):
    """True when the central hub could not serve the request (offline, 5xx, auth, route missing)."""
    if status is None:
        return True
    if status >= 500 or status in (401, 403, 429):
        return True
    if status == 404 and not (isinstance(data, dict) and data.get("detail") == "Group not found"):
        return True
    return False


def _raise_central_error(status, data):
    detail = data.get("detail") if isinstance(data, dict) else None
    raise HTTPException(status, detail or "Central hub rejected the request")


def fetch_group(code: str):
    """Return (group, source). Central first; mirrors to local; falls back to local."""
    code = _norm_code(code)
    status, data = central_request("GET", f"/api/groups/{code}")
    if status == 200 and isinstance(data, dict) and data.get("code"):
        _mirror(data)
        return {k: v for k, v in data.items() if k != "source"}, "central"
    if status == 404 and isinstance(data, dict) and data.get("detail") == "Group not found":
        return None, "central"
    return get_group(code), "local"


def get_group_members(code: str) -> Optional[set]:
    """Members of a group as a set of names, or None if the group does not exist."""
    group, _source = fetch_group(code)
    if group is None:
        return None
    return {str(m) for m in (group.get("members") or [])}


@router.post("/create")
def create_group(payload: Dict[str, Any] = Body(...)):
    name = _name(payload.get("name"), "name")
    leader = _name(payload.get("leader"), "leader")
    status, data = central_request("POST", "/api/groups/create", json_body={"name": name, "leader": leader})
    if status == 200 and isinstance(data, dict) and isinstance(data.get("group"), dict):
        group = {k: v for k, v in data["group"].items() if k != "source"}
        _mirror(group)
        return {"created": True, "code": group.get("code"), "group": group, "source": "central"}
    if not _central_unavailable(status, data):
        _raise_central_error(status, data)
    group = _local_create(name, leader)
    return {"created": True, "code": group["code"], "group": group, "source": "local"}


def _membership(action: str, payload):
    code = _norm_code(payload.get("code"))
    member = _name(payload.get("member"), "member")
    status, data = central_request("POST", f"/api/groups/{action}", json_body={"code": code, "member": member})
    if status == 200 and isinstance(data, dict) and isinstance(data.get("group"), dict):
        group = {k: v for k, v in data["group"].items() if k != "source"}
        _mirror(group)
        flag = "joined" if action == "join" else "left"
        return {flag: data.get(flag, True), "code": code, "group": group, "source": "central"}
    if not _central_unavailable(status, data):
        _raise_central_error(status, data)
    with _lock:
        groups = _read()
        group = groups.get(code)
        if group is None:
            raise HTTPException(404, "Group not found")
        members = list(group.get("members") or [])
        if action == "join":
            if member.casefold() not in {str(m).casefold() for m in members}:
                members.append(member)
            group["members"] = members
            flag, value = "joined", True
        else:
            group["members"] = [m for m in members if str(m).casefold() != member.casefold()]
            flag, value = "left", len(group["members"]) != len(members)
        _write(groups)
    return {flag: value, "code": code, "group": group, "source": "local"}


@router.post("/join")
def join_group(payload: Dict[str, Any] = Body(...)):
    return _membership("join", payload)


@router.post("/leave")
def leave_group(payload: Dict[str, Any] = Body(...)):
    return _membership("leave", payload)


@router.get("/mine/{member}")
def my_groups(member: str):
    status, data = central_request("GET", "/api/groups/mine/" + member.strip())
    if status == 200 and isinstance(data, dict) and isinstance(data.get("groups"), list):
        mine = []
        for g in data["groups"]:
            if isinstance(g, dict):
                _mirror(g)
                mine.append({k: v for k, v in g.items() if k != "source"})
        return {"member": member, "groups": mine, "count": len(mine), "source": "central"}
    key = member.strip().casefold()
    with _lock:
        groups = _read()
    mine = [g for g in groups.values()
            if key in {str(m).casefold() for m in (g.get("members") or [])}]
    mine.sort(key=lambda g: g.get("created_at") or 0, reverse=True)
    return {"member": member, "groups": mine, "count": len(mine), "source": "local"}


@router.get("/{code}")
def group_details(code: str):
    group, source = fetch_group(code)
    if group is None:
        raise HTTPException(404, "Group not found")
    return {**group, "source": source}
