import os
import json
import asyncio
import time
from fastapi import APIRouter
from fastapi.responses import StreamingResponse
import httpx

router = APIRouter()

# --- Telemetry adapter ---
# The only place that talks to the sc-telemetry package.
# Everything else in the app reads the normalized snapshot.
# If the package API changes, update _normalize() here.

def _normalize(raw: dict) -> dict:
    """Turn whatever the package returns into a stable shape, preserving existing fields."""
    return {
        **raw,
        "source": raw.get("source", "none"),
        "timestamp": raw.get("timestamp", 0),
        "status": raw.get("status", "waiting"),
        "message": raw.get("message", ""),
        "location": raw.get("location") or raw.get("position") or {},
        "velocity": raw.get("velocity") or raw.get("speed") or {},
        "ship": raw.get("ship") or raw.get("vehicle") or {},
        "mode": raw.get("mode") or raw.get("state") or "unknown",
    }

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
    latest_snapshot = _normalize(data) if isinstance(data, dict) else data
    if not isinstance(data, dict):
        return
    settings = _get_hub_settings()
    now = time.time()
    if settings["hub"] and data.get("status") == "live" and (now - _last_hub_push) >= HUB_PUSH_INTERVAL:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return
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

def _plain(v):
    """Turn sc-telemetry objects (Gauge, etc.) into JSON-safe values."""
    if v is None or isinstance(v, (str, int, float, bool)):
        return v
    if hasattr(v, "current") and hasattr(v, "max"):
        return {
            "current": _plain(getattr(v, "current", None)),
            "max": _plain(getattr(v, "max", None)),
            "fraction": getattr(v, "fraction", None),
        }
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    if isinstance(v, dict):
        return {str(k): _plain(x) for k, x in v.items()}
    for attr in ("value", "amount", "level"):
        if hasattr(v, attr):
            return _plain(getattr(v, attr))
    try:
        return float(v)
    except Exception:
        return str(v)

def _extract_legacy_telemetry(frame) -> dict:
    """Extract as many useful fields as possible from a sc-telemetry frame.
    Defensive: tries common attribute paths used by sc-telemetry / SC 5.0+.
    All values are made JSON-safe."""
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
                data["player"] = {
                    "health": _plain(getattr(vitals, "health", None)),
                    "oxygen": _plain(getattr(vitals, "oxygen", None)),
                    "heart_rate": _plain(getattr(vitals, "heart_rate", None)),
                    "temperature": _plain(getattr(vitals, "temperature", None)),
                    "hunger": _plain(getattr(vitals, "hunger", None)),
                    "thirst": _plain(getattr(vitals, "thirst", None)),
                }
            loc = getattr(actor, "location", None)
            if loc:
                data["location"] = {
                    "raw": str(loc),
                    "system": _plain(getattr(loc, "system", None)),
                    "body": _plain(getattr(loc, "body", None)),
                    "x": _plain(getattr(loc, "x", None)),
                    "y": _plain(getattr(loc, "y", None)),
                    "z": _plain(getattr(loc, "z", None)),
                    "jurisdiction": _plain(getattr(loc, "jurisdiction", None)),
                    "armistice": _plain(getattr(loc, "armistice", None) or getattr(loc, "in_armistice", None)),
                }

        # Vehicle / ship
        veh = getattr(frame, "vehicle", None)
        if veh:
            data["ship"] = {
                "name": _plain(getattr(veh, "name", None)),
                "speed": _plain(getattr(veh, "speed", None)),
                "altitude": _plain(getattr(veh, "altitude", None)),
                "hull": _plain(getattr(veh, "hull", None)),
                "fuel_qt": _plain(getattr(veh, "fuel_quantum", None) or getattr(veh, "quantum_fuel", None)),
                "fuel_h2": _plain(getattr(veh, "fuel_hydrogen", None) or getattr(veh, "hydrogen_fuel", None)),
                "power": _plain(getattr(veh, "power", None)),
                "seat": _plain(getattr(veh, "seat", None) or getattr(veh, "current_seat", None)),
            }
            shields = getattr(veh, "shields", None)
            if shields:
                data["ship"].update({
                    "shield_front": _plain(getattr(shields, "front", None)),
                    "shield_rear": _plain(getattr(shields, "rear", None)),
                    "shield_left": _plain(getattr(shields, "left", None)),
                    "shield_right": _plain(getattr(shields, "right", None)),
                    "shield_top": _plain(getattr(shields, "top", None)),
                    "shield_bottom": _plain(getattr(shields, "bottom", None)),
                })

        # Quantum
        q = getattr(frame, "quantum", None)
        if q:
            data["quantum"] = {
                "active": _plain(getattr(q, "active", None)),
                "destination": _plain(getattr(q, "destination", None)),
                "eta": _plain(getattr(q, "eta", None)),
                "distance": _plain(getattr(q, "distance", None)),
                "fuel": _plain(getattr(q, "fuel", None)),
            }

        # Contract / mission (if present)
        contract = getattr(frame, "contract", None) or getattr(frame, "mission", None)
        if contract:
            data["contract"] = {
                "name": _plain(getattr(contract, "name", None)),
                "type": _plain(getattr(contract, "type", None)),
                "status": _plain(getattr(contract, "status", None)),
            }
    except Exception as e:
        data["extraction_error"] = str(e)
        data["raw"] = str(frame)
    return data

def _fraction_percent(v):
    if v is None:
        return None
    try:
        return round(float(v) * 100.0, 1)
    except (TypeError, ValueError):
        return None


def _gauge_percent(v, scale=None):
    if v is None:
        return None
    if not (hasattr(v, "current") and hasattr(v, "max")):
        return _plain(v)
    cur = getattr(v, "current", None)
    if cur is None:
        return None
    if scale == "fraction":
        return round(float(cur) * 100.0, 1)
    if scale == "percent":
        return round(float(cur), 1)
    mx = getattr(v, "max", None)
    return round(float(cur) / float(mx) * 100.0, 1) if mx else _plain(cur)


def _enum(v, prefix):
    if not v:
        return None
    v = str(v)
    if v.startswith(prefix):
        v = v[len(prefix):]
    return None if v == "UNSPECIFIED" else v


def extract_telemetry(frame) -> dict:
    """Support both legacy flat frames and the nested sc-telemetry 0.2 models."""
    data = _extract_legacy_telemetry(frame)
    try:
        actor = getattr(frame, "actor", None)
        vitals = getattr(actor, "vitals", None) if actor else None
        nested_player = vitals is not None and hasattr(vitals, "body_temperature")
        if nested_player:
            data["player"].update({
                "health": _gauge_percent(getattr(vitals, "health", None), "percent"),
                "oxygen": _gauge_percent(getattr(vitals, "oxygen", None), "fraction"),
                "hunger": _gauge_percent(getattr(vitals, "hunger", None), "percent"),
                "thirst": _gauge_percent(getattr(vitals, "thirst", None), "percent"),
                "temperature": _plain(getattr(getattr(vitals, "body_temperature", None), "current", None)),
                "gravity": _plain(getattr(vitals, "gravity", None)),
            })
            env = getattr(actor, "environment", None)
            if env:
                data["player"].update({
                    "external_temperature": _plain(getattr(env, "external_temperature", None)),
                    "radiation": _plain(getattr(env, "ambient_radiation_rate", None)),
                })

        veh = getattr(frame, "vehicle", None)
        state = getattr(veh, "state", None) if veh else None
        if state is not None and hasattr(state, "flight"):
            flight = getattr(state, "flight", None)
            ins = getattr(flight, "instruments", None)
            fs = getattr(flight, "state", None)
            name = getattr(state, "class_name", None) or getattr(state, "name", None)
            power = getattr(state, "power", None)
            actor_state = getattr(actor, "state", None) if actor else None
            master = getattr(state, "master_mode", None)
            shields = getattr(state, "shields", None)
            boost = getattr(ins, "boost", None)
            ship = {
                "name": _plain(name),
                "speed": _plain(getattr(ins, "speed", None)),
                "altitude": _plain(getattr(ins, "reported_altitude", None)),
                "radar_altitude": None,
                "heading": _plain(getattr(ins, "heading_normalized", None)),
                "g_force": _plain(getattr(getattr(ins, "g_meter", None), "current", None)),
                "vertical_speed": _plain(getattr(ins, "vertical_speed_indicator", None)),
                "hull": _fraction_percent(getattr(state, "health", None)),
                "fuel_qt": _fraction_percent(getattr(ins, "quantum_fuel", None)),
                "fuel_h2": _fraction_percent(getattr(ins, "hydrogen_fuel", None)),
                "boost": _fraction_percent(getattr(boost, "reserves", None)),
                "power": _plain(getattr(power, "powerplants", None)),
                "engines": _plain(getattr(power, "engines", None)),
                "seat": _plain(getattr(actor_state, "seat_name", None)),
                "master_mode": _enum(getattr(master, "mode", None), "VEHICLE_MASTER_MODE_"),
                "landed": _plain(getattr(fs, "is_landed", None)),
                "gear": _enum(getattr(fs, "gear", None), "VEHICLE_COMPONENT_DEPLOYMENT_STATE_"),
                "shields": _fraction_percent(getattr(shields, "level", None)),
                # The game does not document the order of individual shield faces.
                "shield_faces": [_fraction_percent(x) for x in (getattr(shields, "faces", None) or [])],
            }
            radar = getattr(ins, "radar_altitude", None)
            if radar is not None and abs(float(radar)) <= 1e30:
                ship["radar_altitude"] = float(radar)
            for face in ("front", "rear", "left", "right", "top", "bottom"):
                value = getattr(shields, face, None)
                if value is not None:
                    ship["shield_" + face] = _fraction_percent(value)
            try:
                from modules.ship_damage import add_ship_details
                add_ship_details(frame, ship)
            except Exception as e:
                data["damage_extraction_error"] = str(e)
            data["ship"] = ship

        weapons = getattr(frame, "weapons", None)
        if weapons:
            cm = {}
            for item in getattr(weapons, "countermeasures", None) or []:
                kind = _enum(getattr(item, "type", None), "COUNTERMEASURE_TYPE_")
                if kind:
                    cm[kind.lower()] = _plain(getattr(item, "amount", None))
            data["countermeasures"] = cm
        if nested_player or (state is not None and hasattr(state, "flight")):
            data["percent_scale"] = 100
    except Exception as e:
        data["extraction_error"] = str(e)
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
        # sc-telemetry 0.2.0 takes host + port (not address)
        host, port_s = (ADDRESS.split(":", 1) + ["2942"])[:2]
        try:
            port = int(port_s)
        except ValueError:
            port = 2942
        from sc_telemetry import TelemetryConfig
        cfg = TelemetryConfig(host=host, port=port, passphrase=PASSPHRASE)
        async with AsyncTelemetryClient(config=cfg) as client:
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

_poll_task = None
_last_poll_request = 0.0


async def _collect_for_polling():
    """Populate /latest for polling clients when no SSE client has supplied recent data."""
    try:
        while time.time() - _last_poll_request < 30:
            stream = real_telemetry_stream()
            try:
                async for _ in stream:
                    if time.time() - _last_poll_request >= 30:
                        break
            finally:
                await stream.aclose()
            await asyncio.sleep(5)
    except asyncio.CancelledError:
        raise
    except Exception:
        pass


@router.get("/latest")
async def telemetry_latest():
    """Polling endpoint for devices that don't want SSE (Stream Deck, simple clients)."""
    global _poll_task, _last_poll_request
    _last_poll_request = time.time()
    age = time.time() - float(latest_snapshot.get("timestamp") or 0)
    if age > 5 and (_poll_task is None or _poll_task.done()):
        _poll_task = asyncio.create_task(_collect_for_polling())
    return latest_snapshot

async def shutdown():
    """Cancel background polling task and close shared HTTP client on app shutdown."""
    global _poll_task, _hub_client
    if _poll_task is not None and not _poll_task.done():
        _poll_task.cancel()
        try:
            await _poll_task
        except (asyncio.CancelledError, Exception):
            pass
    _poll_task = None
    if _hub_client is not None:
        try:
            await _hub_client.aclose()
        except Exception:
            pass
        _hub_client = None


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
