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

import hashlib
import ipaddress
import json
import os
import re
import socket
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin, urlparse

import httpx
from fastapi import APIRouter, Body, HTTPException

router = APIRouter()

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.getenv("MONGREL_DATA", str(ROOT / "data")))
if not DATA.is_absolute():
    DATA = ROOT / DATA
IMPORTED = DATA / "imported_panels.json"

# Only allow public https URLs. Blocks localhost, private ranges, and non-https.
ALLOWED_SCHEMES = {"https"}
BLOCKED_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "::1"}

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
    # "ship" alone is not aliased to ship.name so a tile asking for the ship object keeps it
}


def _load() -> Dict[str, Any]:
    if not IMPORTED.exists():
        return {"panels": []}
    try:
        return json.loads(IMPORTED.read_text(encoding="utf-8"))
    except Exception:
        return {"panels": []}


def _save(data: Dict[str, Any]) -> None:
    """Atomic write so a crash mid-save cannot corrupt the file."""
    DATA.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".imported.", dir=str(DATA))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        os.replace(tmp, IMPORTED)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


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


def _as_list(value: Any) -> List[Any]:
    """Treat only real lists as element lists. A string is not iterated as characters."""
    if isinstance(value, list):
        return value
    return []


def _panels_from_raw(raw: Dict[str, Any]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    panels = raw.get("panels")
    if isinstance(panels, list):
        for p in panels:
            if isinstance(p, dict):
                out.append(p)
        if out:
            return out
    if raw.get("elements") or raw.get("tiles") or raw.get("items") or raw.get("name") or raw.get("title"):
        out.append(raw)
        return out
    content = raw.get("content")
    if isinstance(content, list):
        out.append({"name": raw.get("name") or "Imported", "elements": content})
        return out
    return out


def convert_panel(raw: Dict[str, Any]) -> Dict[str, Any]:
    name = raw.get("name") or raw.get("title") or "Imported Panel"
    elements = _as_list(raw.get("elements") or raw.get("tiles") or raw.get("items") or raw.get("content"))
    tiles = [_convert_element(e) for e in elements if isinstance(e, dict)]
    # Include a short content hash so two panels with the same name do not overwrite each other
    digest = hashlib.sha1(json.dumps(tiles, sort_keys=True).encode()).hexdigest()[:8]
    safe = re.sub(r"[^a-z0-9-]", "", name.lower().replace(" ", "-"))[:24]
    panel_id = f"vmfd-{safe or 'panel'}-{digest}"
    return {
        "id": panel_id,
        "title": name,
        "source": "versemfd",
        "tiles": tiles,
        "visible": True,
        "order": 100,
        "note": "Imported. Values resolve against /api/versemfd/telemetry.",
    }


MAX_IMPORT_BYTES = 1_048_576  # 1 MB


def _check_ip_public(ip_str: str) -> None:
    ip = ipaddress.ip_address(ip_str)
    if getattr(ip, "ipv4_mapped", None) is not None:
        ip = ip.ipv4_mapped
    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    ):
        raise HTTPException(400, "Private or local network hosts are not allowed")


def _safe_url(url: str) -> str:
    """Reject non-https, localhost, link-local, private IPs, and DNS resolving to them."""
    parsed = urlparse(url)
    if parsed.scheme not in ALLOWED_SCHEMES:
        raise HTTPException(400, "Only https URLs are allowed")
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host or host in BLOCKED_HOSTS or host.endswith(".local") or host.endswith(".internal"):
        raise HTTPException(400, "Host not allowed")
    try:
        _check_ip_public(host)
        return url
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
    except OSError:
        raise HTTPException(400, "Could not resolve host")
    if not infos:
        raise HTTPException(400, "Could not resolve host")
    for info in infos:
        sockaddr = info[4]
        if sockaddr:
            _check_ip_public(sockaddr[0])
    return url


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
    safe = _safe_url(url)
    try:
        # Do not follow redirects automatically so every hop can be re-checked by the SSRF guard.
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=False) as client:
            current = safe
            for _hop in range(3):
                r = await client.get(current)
                if r.status_code in (301, 302, 303, 307, 308):
                    loc = r.headers.get("location")
                    if not loc:
                        raise HTTPException(400, "Redirect with no Location")
                    # Resolve relative redirects against the current URL
                    next_url = urljoin(current, loc)
                    current = _safe_url(next_url)
                    continue
                if r.status_code != 200:
                    raise HTTPException(400, f"URL returned {r.status_code}")
                if len(r.content) > MAX_IMPORT_BYTES:
                    raise HTTPException(413, "Imported panel file is too large (max 1 MB)")
                raw = r.json()
                return await import_panel(raw)
            raise HTTPException(400, "Too many redirects")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(400, f"Could not fetch: {e}")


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
