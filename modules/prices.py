"""Commodity sell prices from UEX, cached for one hour, with static fallback."""
from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import tempfile
import threading
import time
from datetime import datetime, timezone
from typing import Any

import httpx
from fastapi import APIRouter

from modules import layout

router = APIRouter()
log = logging.getLogger(__name__)

UEX_URL = "https://api.uexcorp.space/2.0/commodities_prices_all"
CACHE_SECONDS = 3600
TIMEOUT_SECONDS = 8.0
FAILURE_BACKOFF_SECONDS = 60
CACHE_FILE = layout.DATA / "prices_cache.json"
STATIC_AS_OF = "2026-12-29"

# Approximate refined sell prices (aUEC per SCU), averaged from UEX on 2026-12-29.
STATIC_PRICES = {
    "Agricium": 9400,
    "Aluminum": 3500,
    "Aphorite": 104500,
    "Aslarite": 5100,
    "Atlasium": 90900,
    "Beradom": 148900,
    "Beryl": 19300,
    "Bexalite": 29000,
    "Borase": 26200,
    "Carbon": 350,
    "Cobalt": 20400,
    "Copper": 3600,
    "Corundum": 3600,
    "Diamond": 7200,
    "Dolivine": 147100,
    "Dymantium": 22800,
    "Gold": 27400,
    "Hadanite": 562700,
    "Hephaestanite": 4500,
    "Ice": 5300,
    "Iron": 3300,
    "Janalite": 1611800,
    "Laranite": 8400,
    "Lindinium": 47500,
    "Ouratite": 46000,
    "Partillium": 92600,
    "Quantanium": 152100,
    "Quartz": 4200,
    "Riccite": 69000,
    "Savrilium": 127100,
    "Silicon": 2450,
    "Stileron": 134800,
    "Taranite": 25600,
    "Tin": 3800,
    "Titanium": 7800,
    "Torite": 7500,
    "Tungsten": 9900,
    "Inert Materials": 0,
}

INERT_NAMES = {"inert", "inert material", "inert materials", "inert materials (raw)"}

_lock = threading.Lock()
_memory: dict | None = None
_last_failure = 0.0
_last_error = ""


def normalize(name: str) -> str:
    key = " ".join(str(name).strip().casefold().replace("_", " ").split())
    for suffix in (" (ore)", " (refined)", " (raw)"):
        if key.endswith(suffix):
            key = key[: -len(suffix)].strip()
    if key in INERT_NAMES:
        return "inert materials"
    if key in ("quantainium", "quantanium"):
        return "quantanium"
    return key


def _number(value: Any):
    if value is None or isinstance(value, bool):
        return None
    try:
        n = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return n if math.isfinite(n) else None


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds")


def _token() -> str:
    """Optional UEX token from user preferences or environment."""
    keys = ("uex_token", "uex_api_key", "uex_api_token", "uex_secret_key")
    try:
        # Late import: reads user config lazily to avoid startup import cycle.
        from modules import config
        prefs = config.PREFS
        for key in keys:
            value = prefs.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    except Exception:
        pass
    for key in ("UEX_TOKEN", "UEX_API_KEY", "UEX_API_TOKEN", "UEX_SECRET_KEY"):
        value = os.getenv(key, "").strip()
        if value:
            return value
    return ""


def _parse(payload: Any) -> dict:
    if not isinstance(payload, dict) or payload.get("status") != "ok":
        raise ValueError("UEX returned an unsuccessful response")
    rows = payload.get("data")
    if not isinstance(rows, list):
        raise ValueError("UEX returned no price data")
    grouped: dict[str, list[float]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = row.get("commodity_name")
        price = _number(row.get("price_sell"))
        if not isinstance(name, str) or not name.strip() or price is None or price <= 0:
            continue
        name = name.strip()
        if name.casefold() in ("quantainium", "quantanium"):
            name = "Quantanium"
        grouped.setdefault(name, []).append(price)
    if not grouped:
        raise ValueError("UEX returned no usable sell prices")
    prices = {}
    details = {}
    for name in sorted(grouped, key=str.casefold):
        values = grouped[name]
        avg = round(sum(values) / len(values), 2)
        if normalize(name) == "inert materials":
            avg = 0
        prices[name] = avg
        details[name] = {
            "average": avg,
            "min": min(values),
            "max": max(values),
            "terminals": len(values),
        }
    return {"prices": prices, "details": details}


async def _request() -> dict:
    headers = {"User-Agent": "MongrelHub/1.15", "Accept": "application/json"}
    token = _token()
    if token:
        headers["Authorization"] = "Bearer " + token
    async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS, follow_redirects=True) as client:
        response = await client.get(UEX_URL, headers=headers)
        response.raise_for_status()
        return response.json()


def _fetch() -> dict:
    async def run():
        return await asyncio.wait_for(_request(), timeout=TIMEOUT_SECONDS)
    return _parse(asyncio.run(run()))


def _valid(cache: Any) -> bool:
    if not isinstance(cache, dict):
        return False
    ts = _number(cache.get("timestamp"))
    values = cache.get("prices")
    return (
        ts is not None
        and ts > 0
        and isinstance(values, dict)
        and bool(values)
        and all(_number(v) is not None for v in values.values())
    )


def _fresh(cache: Any, now: float) -> bool:
    return _valid(cache) and -60 <= now - float(cache["timestamp"]) < CACHE_SECONDS


def _load_disk():
    try:
        with open(CACHE_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return data if _valid(data) else None
    except (OSError, ValueError):
        return None


def _save_disk(data: dict) -> None:
    tmp = None
    try:
        CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".prices_cache.", dir=str(CACHE_FILE.parent))
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, CACHE_FILE)
        tmp = None
    except OSError as e:
        log.warning("Could not save price cache: %s", e)
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def _response(source: str, cache: dict) -> dict:
    return {
        "source": source,
        "fetched_at": _iso(cache["timestamp"]),
        "currency": "aUEC",
        "unit": "SCU",
        "cache_seconds": CACHE_SECONDS,
        "prices": dict(cache["prices"]),
        "details": cache.get("details") if isinstance(cache.get("details"), dict) else {},
    }


@router.get("/prices")
def get_prices():
    global _memory, _last_failure, _last_error
    with _lock:
        now = time.time()
        if _fresh(_memory, now):
            return _response("cache", _memory)
        disk = _load_disk()
        if _fresh(disk, now):
            _memory = disk
            return _response("cache", disk)

        mono = time.monotonic()
        if not (_last_failure and mono - _last_failure < FAILURE_BACKOFF_SECONDS):
            try:
                data = _fetch()
                data["timestamp"] = time.time()
                _memory = data
                _last_failure = 0.0
                _last_error = ""
                _save_disk(data)
                return _response("uex", data)
            except Exception as e:
                _last_failure = time.monotonic()
                # Do not expose request details, which may contain credentials.
                if isinstance(e, httpx.HTTPStatusError):
                    _last_error = "UEX returned HTTP %s" % e.response.status_code
                elif isinstance(e, (asyncio.TimeoutError, TimeoutError, httpx.TimeoutException)):
                    _last_error = "UEX request timed out"
                else:
                    _last_error = "UEX unavailable (%s)" % type(e).__name__
                log.warning("%s; using static prices", _last_error)

        return {
            "source": "static",
            "fetched_at": _iso(time.time()),
            "currency": "aUEC",
            "unit": "SCU",
            "cache_seconds": CACHE_SECONDS,
            "static_as_of": STATIC_AS_OF,
            "prices": dict(STATIC_PRICES),
            "details": {},
            "error": _last_error,
        }
