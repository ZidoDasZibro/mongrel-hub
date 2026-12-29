"""Hub update status.

Read-only toward Star Citizen: this module never writes game files or the Wine prefix.
Applying an update is refused while StarCitizen.exe is running, and is never performed
automatically because no update source/installer is configured for this local client.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import JSONResponse

router = APIRouter()

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.getenv("MONGREL_DATA", str(ROOT / "data")))
if not DATA.is_absolute():
    DATA = ROOT / DATA
STATE_FILE = DATA / "updater_state.json"
HUB_VERSION = "1.15.0"
_lock = threading.Lock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def game_processes() -> list:
    """Return Star Citizen game processes (StarCitizen.exe), excluding CrashHandler."""
    try:
        out = subprocess.run(["ps", "-eo", "pid=,comm=,args="], capture_output=True, text=True, timeout=5).stdout
    except Exception:
        return []
    found = []
    for line in out.splitlines():
        parts = line.strip().split(None, 2)
        if len(parts) < 2:
            continue
        pid, comm = parts[0], parts[1]
        args = parts[2] if len(parts) > 2 else ""
        hay = (comm + " " + args).lower()
        if "crashhandler" in hay or comm.lower() in ("ps", "grep"):
            continue
        exe_names = [comm.lower()] + [Path(tok.replace("\\", "/")).name.lower() for tok in args.split()[:2]]
        if any(n in ("starcitizen.exe", "starcitizen") for n in exe_names):
            found.append({"pid": pid, "comm": comm})
    return found


def game_running() -> bool:
    return bool(game_processes())


def _read_state() -> dict:
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".updater_state.", dir=str(STATE_FILE.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
        os.replace(tmp, STATE_FILE)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


@router.get("/status")
def status():
    state = _read_state()
    procs = game_processes()
    return {
        "game_running": bool(procs),
        "pending_update": state.get("pending_update"),
        "last_check": state.get("last_check"),
        "current_version": HUB_VERSION,
        "game_processes": procs,
    }


@router.post("/check")
def check():
    """Record a check. No remote update source is configured, so nothing is downloaded."""
    with _lock:
        state = _read_state()
        state["last_check"] = _now()
        state.setdefault("pending_update", None)
        state["note"] = "No update source configured; nothing to download."
        try:
            _write_state(state)
            saved = True
        except OSError:
            saved = False
    return {
        "checked": True,
        "game_running": game_running(),
        "pending_update": state.get("pending_update"),
        "last_check": state["last_check"],
        "current_version": HUB_VERSION,
        "saved": saved,
        "note": state["note"],
    }


@router.post("/apply")
def apply():
    procs = game_processes()
    if procs:
        return JSONResponse(status_code=409, content={
            "applied": False,
            "reason": "Star Citizen is running",
            "game_running": True,
        })
    state = _read_state()
    if not state.get("pending_update"):
        return {"applied": False, "reason": "No pending update", "game_running": False}
    # A pending update would be installed here; none is configured, so never touch files.
    return {"applied": False, "reason": "Update installation is not configured", "game_running": False,
            "pending_update": state.get("pending_update")}
