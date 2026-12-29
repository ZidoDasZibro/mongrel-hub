"""Local session event recording (data/sessions.json, last 500 events)."""
from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Optional
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, field_validator

from modules import layout

try:
    import fcntl
except ImportError:
    fcntl = None

try:
    import msvcrt
except ImportError:
    msvcrt = None


class SessionsRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def custom(request):
            try:
                return await handler(request)
            except RequestValidationError as exc:
                details = [
                    {"type": e.get("type"), "loc": [str(x) for x in e.get("loc", [])],
                     "msg": str(e.get("msg", "Invalid input"))}
                    for e in exc.errors()
                ]
                return JSONResponse(status_code=422, content={"detail": details})
        return custom


router = APIRouter(route_class=SessionsRoute)
DATA = layout.DATA
SESSIONS_FILE = DATA / "sessions.json"
LOCK_FILE = DATA / ".sessions.lock"
MAX_EVENTS = 500
_lock = threading.RLock()


class SessionEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: str = Field(min_length=1, max_length=100)
    detail: Any = None
    ship: Optional[str] = Field(default=None, max_length=200)

    @field_validator("type")
    @classmethod
    def check_type(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("type must not be empty")
        return value


@contextmanager
def locked():
    """Serialize read-modify-write operations across threads and processes."""
    with _lock:
        LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
        f = open(LOCK_FILE, "a+b")
        windows_locked = False
        try:
            if fcntl is not None:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            elif msvcrt is not None:
                f.seek(0, os.SEEK_END)
                if f.tell() == 0:
                    f.write(b"\0")
                    f.flush()
                while True:
                    try:
                        f.seek(0)
                        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                        windows_locked = True
                        break
                    except OSError:
                        time.sleep(0.05)
            yield
        finally:
            try:
                if fcntl is not None:
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)
                elif msvcrt is not None and windows_locked:
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            finally:
                f.close()


def _read() -> list:
    try:
        data = json.loads(SESSIONS_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError):
        raise HTTPException(500, "could not read saved session events")
    if isinstance(data, dict):
        data = data.get("events")
    if not isinstance(data, list):
        raise HTTPException(500, "invalid session events file")
    return data


def _write(events: list) -> None:
    SESSIONS_FILE.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".sessions.", dir=str(SESSIONS_FILE.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(events, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, SESSIONS_FILE)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


@router.post("/event")
def record_event(body: SessionEvent):
    try:
        encoded = json.dumps(body.detail, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, UnicodeError, RecursionError):
        raise HTTPException(400, "detail must be valid JSON")
    if len(encoded) > 16384:
        raise HTTPException(413, "detail must not exceed 16 KiB")

    event = {
        "id": uuid4().hex,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "type": body.type,
        "detail": body.detail,
        "ship": body.ship.strip() if isinstance(body.ship, str) else None,
    }
    with locked():
        events = _read()
        events.append(event)
        events = events[-MAX_EVENTS:]
        try:
            _write(events)
        except OSError:
            raise HTTPException(500, "could not save session event")
    return {"saved": True, "event": event, "count": len(events)}


@router.get("/recent")
def recent(n: int = Query(default=50, ge=1)):
    """Return the most recent n events, oldest first. n is capped at 500."""
    n = min(n, MAX_EVENTS)
    with locked():
        events = _read()
    selected = events[-n:]
    return {"events": selected, "count": len(selected), "total": len(events), "n": n}
