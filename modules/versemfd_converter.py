"""VerseMFD panel/module converter — easy import.

Accepts a wide range of VerseMFD-style definitions and turns them into Mongrel panels
that appear immediately in the Config tab and can be shown on the MFD view.

Supported shapes:
- Single panel: {name, elements: [...]}
- Module with multiple panels: {name, panels: [{name, elements}, ...]}
- Flat tile list
- Nested elements with different key names (path, telemetry, value, binding)

Tiles resolve against /api/versemfd/telemetry. Common keys are auto-mapped.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, Body, HTTPException

router = APIRouter()

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.getenv("MONGREL_DATA", str(ROOT / "data")))
if not DATA.is_absolute():
    DATA = ROOT / DATA
IMPORTED = DATA / "imported_panels.json"

KEY_ALIASES = {
    "speed": "ship.speed",
    "velocity": "ship.speed",
    "hull": "ship.hull",
    "hullhp": "ship.hull",
    "shields": "ship.shields",
    "shield": "ship.shields",
    "power": "ship.power",
    "health": "player.health",
    "oxygen": "player.oxygen",
    "oxy": "player.oxygen",
    "suit": "player.suit",
    "system": "location.system",
    "body": "location.body",
    "x": "location.x",
    "y": "location.y",
    "z": "location.z",
    "mode": "mode",
    "shipname": "ship.name",
    "ship": "ship.name",
}


def _load() -> Dict[str, Any]:
    if not IMPORTED.exists():
        return {"panels": []}
    try:
        return json.loads(IMPORTED.read_text(encoding="utf-8"))
    except Exception:
        return {"panels": []}


def _save(data: Dict[str, Any]) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    IMPORTED.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _normalize_key(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    k = raw.strip().lower().replace(" ", "").replace("_", "")
    return KEY_ALIASES.get(k, raw)


def _convert_element(el: Dict[str, Any]) -> Dict[str, Any]:
    label = el.get("label") or el.get("name") or el.get("id") or el.get("title") or "Value"
    key = el.get("key") or el.get("path") or el.get("telemetry") or el.get("value") or el.get("binding")
    action = el.get("action") or el.get("command") or el.get("button")
    kind = el.get("type") or ("action" if action else "value")
    return {
        "label": str(label),
        "kind": kind,
        "key": _normalize_key(key),
        "action": action,
        "source": "versemfd",
    }


def _panels_from_raw(raw: Dict[str, Any]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    if isinstance(raw.get("panels"), list):
        for p in raw["panels"]:
            if isinstance(p, dict):
                out.append(p)
        if out:
            return out
    if raw.get("elements") or raw.get("tiles") or raw.get("items") or raw.get("name") or raw.get("title"):
        out.append(raw)
        return out
    if isinstance(raw.get("content"), list):
        out.append({"name": raw.get("name") or "Imported", "elements": raw["content"]})
        return out
    return out


def convert_panel(raw: Dict[str, Any]) -> Dict[str, Any]:
    name = raw.get("name") or raw.get("title") or "Imported Panel"
    elements = raw.get("elements") or raw.get("tiles") or raw.get("items") or raw.get("content") or []
    tiles = [_convert_element(e) for e in elements if isinstance(e, dict)]
    safe = re.sub(r"[^a-z0-9-]", "", name.lower().replace(" ", "-"))[:32]
    panel_id = f"vmfd-{safe or 'panel'}"
    return {
        "id": panel_id,
        "title": name,
        "source": "versemfd",
        "tiles": tiles,
        "visible": True,
        "order": 100,
        "note": "Imported. Values resolve against /api/versemfd/telemetry.",
    }


@router.get("/imported")
async def list_imported() -> Dict[str, Any]:
    return _load()


@router.post("/import")
async def import_panel(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    raw_panels = _panels_from_raw(payload)
    if not raw_panels:
        raise HTTPException(400, "No panels found in the definition")
    data = _load()
    imported = []
    for raw in raw_panels:
        panel = convert_panel(raw)
        data["panels"] = [p for p in data.get("panels", []) if p.get("id") != panel["id"]]
        data["panels"].append(panel)
        imported.append(panel)
    _save(data)
    return {"ok": True, "imported": imported, "count": len(imported)}


@router.post("/import-url")
async def import_from_url(url: str = Body(..., embed=True)) -> Dict[str, Any]:
    try:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
            r = await client.get(url)
            if r.status_code != 200:
                raise HTTPException(400, f"URL returned {r.status_code}")
            raw = r.json()
    except Exception as e:
        raise HTTPException(400, f"Could not fetch: {e}")
    return await import_panel(raw)


@router.delete("/imported/{panel_id}")
async def delete_imported(panel_id: str) -> Dict[str, Any]:
    data = _load()
    before = len(data.get("panels", []))
    data["panels"] = [p for p in data.get("panels", []) if p.get("id") != panel_id]
    _save(data)
    return {"ok": True, "removed": before - len(data["panels"])}


@router.get("/status")
async def converter_status() -> Dict[str, Any]:
    data = _load()
    return {
        "converter": "versemfd",
        "imported_count": len(data.get("panels", [])),
        "notes": "Paste JSON or a URL in the Config tab. Panels appear immediately and resolve against /api/versemfd/telemetry.",
    }
