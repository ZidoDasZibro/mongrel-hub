import os
import json
import asyncio
import time
from fastapi import APIRouter
from fastapi.responses import StreamingResponse
import httpx

router = APIRouter()

PASSPHRASE = os.getenv("SC_TELEMETRY_PASSPHRASE", "")
ADDRESS = os.getenv("SC_TELEMETRY_ADDRESS", "127.0.0.1:2942")
CENTRAL_HUB = os.getenv("MONGREL_CENTRAL_HUB", "")  # e.g. http://hub:8001
MEMBER_ID = os.getenv("MONGREL_MEMBER_ID", "local")
MEMBER_NAME = os.getenv("MONGREL_MEMBER_NAME", "Mongrel")
HUB_PUSH_INTERVAL = float(os.getenv("MONGREL_HUB_PUSH_INTERVAL", "3.0"))  # seconds
HUB_KEY = os.getenv("MONGREL_HUB_KEY", "")

USE_REAL = False
try:
    from sc_telemetry import AsyncTelemetryClient
    USE_REAL = True
except ImportError:
    pass

# In-memory latest snapshot for polling devices
latest_snapshot = {
    "source": "none",
    "timestamp": 0,
    "status": "waiting",
    "message": "No telemetry yet"
}
_last_hub_push = 0.0
_hub_client = None

def _get_hub_settings():
    """Prefer Config UI prefs, fall back to env."""
    try:
        from modules.config import PREFS
        return {
            "hub": PREFS.get("central_hub") or os.getenv("MONGREL_CENTRAL_HUB", ""),
            "member_id": PREFS.get("member_id") or os.getenv("MONGREL_MEMBER_ID", "local"),
            "member_name": PREFS.get("member_name") or os.getenv("MONGREL_MEMBER_NAME", "Mongrel"),
            "hub_key": PREFS.get("hub_key") or os.getenv("MONGREL_HUB_KEY", "")
        }
    except Exception:
        return {
            "hub": os.getenv("MONGREL_CENTRAL_HUB", ""),
            "member_id": os.getenv("MONGREL_MEMBER_ID", "local"),
            "member_name": os.getenv("MONGREL_MEMBER_NAME", "Mongrel"),
            "hub_key": os.getenv("MONGREL_HUB_KEY", "")
        }

def update_snapshot(data):
    global latest_snapshot, _last_hub_push
    latest_snapshot = data
    settings = _get_hub_settings()
    now = time.time()
    if settings["hub"] and data.get("status") == "live" and (now - _last_hub_push) >= HUB_PUSH_INTERVAL:
        _last_hub_push = now
        asyncio.create_task(push_to_hub(data, settings))

async def push_to_hub(data: dict, settings: dict):
    global _hub_client
    try:
        if _hub_client is None:
            _hub_client = httpx.AsyncClient(timeout=5)
        headers = {"X-Hub-Key": settings["hub_key"]} if settings["hub_key"] else {}
        await _hub_client.post(
            f"{settings['hub'].rstrip('/')}/api/telemetry",
            json={
                "member_id": settings["member_id"],
                "member_name": settings["member_name"],
                "data": data
            },
            headers=headers
        )
    except Exception:
        pass  # silent fail — hub optional

def extract_telemetry(frame) -> dict:
    """Extract as many useful fields as possible from a sc-telemetry frame.
    Defensive: tries common attribute paths used by sc-telemetry / SC 5.0+."""
    data = {
        "source": "real",
        "timestamp": time.time(),
        "status": "live"
    }
    try:
        # Actor / player
        actor = getattr(frame, "actor", None)
        if actor:
            vitals = getattr(actor, "vitals", None)
            if vitals:
                health = getattr(vitals, "health", None)
                oxygen = getattr(vitals, "oxygen", None)
                data["player"] = {
                    "health": getattr(health, "current", None) if health else None,
                    "oxygen": getattr(oxygen, "current", None) if oxygen else None,
                    "heart_rate": getattr(vitals, "heart_rate", None),
                    "temperature": getattr(vitals, "temperature", None),
                    "hunger": getattr(vitals, "hunger", None),
                    "thirst": getattr(vitals, "thirst", None),
                }
            loc = getattr(actor, "location", None)
            if loc:
                data["location"] = {
                    "raw": str(loc),
                    "system": getattr(loc, "system", None),
                    "body": getattr(loc, "body", None),
                    "x": getattr(loc, "x", None),
                    "y": getattr(loc, "y", None),
                    "z": getattr(loc, "z", None),
                    "jurisdiction": getattr(loc, "jurisdiction", None),
                    "armistice": getattr(loc, "armistice", None) or getattr(loc, "in_armistice", None),
                }

        # Vehicle / ship
        veh = getattr(frame, "vehicle", None)
        if veh:
            data["ship"] = {
                "name": getattr(veh, "name", None),
                "speed": getattr(veh, "speed", None),
                "altitude": getattr(veh, "altitude", None),
                "hull": getattr(veh, "hull", None),
                "fuel_qt": getattr(veh, "fuel_quantum", None) or getattr(veh, "quantum_fuel", None),
                "fuel_h2": getattr(veh, "fuel_hydrogen", None) or getattr(veh, "hydrogen_fuel", None),
                "power": getattr(veh, "power", None),
                "seat": getattr(veh, "seat", None) or getattr(veh, "current_seat", None),
            }
            shields = getattr(veh, "shields", None)
            if shields:
                data["ship"].update({
                    "shield_front": getattr(shields, "front", None),
                    "shield_rear": getattr(shields, "rear", None),
                    "shield_left": getattr(shields, "left", None),
                    "shield_right": getattr(shields, "right", None),
                    "shield_top": getattr(shields, "top", None),
                    "shield_bottom": getattr(shields, "bottom", None),
                })

        # Quantum
        q = getattr(frame, "quantum", None)
        if q:
            data["quantum"] = {
                "active": getattr(q, "active", None),
                "destination": getattr(q, "destination", None),
                "eta": getattr(q, "eta", None),
                "distance": getattr(q, "distance", None),
                "fuel": getattr(q, "fuel", None),
            }

        # Contract / mission (if present)
        contract = getattr(frame, "contract", None) or getattr(frame, "mission", None)
        if contract:
            data["contract"] = {
                "name": getattr(contract, "name", None),
                "type": getattr(contract, "type", None),
                "status": getattr(contract, "status", None),
            }
    except Exception as e:
        data["extraction_error"] = str(e)
        data["raw"] = str(frame)
    return data

async def real_telemetry_stream():
    if not USE_REAL:
        msg = {"source": "error", "status": "error", "message": "sc-telemetry package not installed", "timestamp": time.time()}
        update_snapshot(msg)
        yield f"data: {json.dumps(msg)}\n\n"
        return
    if not PASSPHRASE:
        msg = {"source": "error", "status": "error", "message": "SC_TELEMETRY_PASSPHRASE not set", "timestamp": time.time()}
        update_snapshot(msg)
        yield f"data: {json.dumps(msg)}\n\n"
        return

    try:
        client_kwargs = {"address": ADDRESS, "passphrase": PASSPHRASE}
        async with AsyncTelemetryClient(**client_kwargs) as client:
            async for frame in client.stream():
                data = extract_telemetry(frame)
                update_snapshot(data)
                yield f"data: {json.dumps(data)}\n\n"
                await asyncio.sleep(0.05)
    except Exception as e:
        err = {
            "source": "error",
            "status": "error",
            "message": str(e),
            "timestamp": time.time()
        }
        update_snapshot(err)
        yield f"data: {json.dumps(err)}\n\n"

@router.get("/stream")
async def telemetry_stream():
    return StreamingResponse(real_telemetry_stream(), media_type="text/event-stream")

@router.get("/latest")
async def telemetry_latest():
    """Polling endpoint for devices that don't want SSE (Stream Deck, simple clients)."""
    return latest_snapshot

@router.get("/status")
async def telemetry_status():
    return {
        "module": "telemetry",
        "real_available": USE_REAL,
        "passphrase_set": bool(PASSPHRASE),
        "address": ADDRESS,
        "mode": "real" if (USE_REAL and PASSPHRASE) else "error",
        "note": "Requires SC_TELEMETRY_PASSPHRASE and Game Telemetry enabled in Star Citizen. No mock data."
    }
