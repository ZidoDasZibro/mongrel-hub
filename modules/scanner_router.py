"""
Inventory scanner integration for Mongrel Hub.

Exposes the scanner modules through Hub endpoints.
Assets scans stay local-only. Local inventory scans push to central only if the user opted in.
"""

from fastapi import APIRouter, Body, HTTPException, Request
from typing import Optional
import ipaddress
import os
import threading
from pathlib import Path
from urllib.parse import urlsplit

router = APIRouter()

# Import the scanner package that was copied in
try:
    from modules.scanner import capture, parser, mapper, sync, scanner as scn
    from modules import inventory
    SCANNER_AVAILABLE = True
    _import_error = None
except Exception as e:
    SCANNER_AVAILABLE = False
    _import_error = str(e)


def _data_dir() -> Path:
    return Path(inventory.DATA_DIR).resolve()


def _prefs_path() -> Path:
    override = os.getenv("INVENTORY_SCANNER_PREFS")
    if override:
        return Path(override).expanduser()
    return _data_dir() / "user_prefs.json"


def _capture(frac):
    region = capture.region_from_frac(frac, capture.get_game_monitor())
    img, _backend = capture.capture_region(region)
    return img


def _save(parsed, source, location=None):
    data = _data_dir()
    items = mapper.map_scan(parsed, source, data_dir=data, telemetry_paths=[
        data / name for name in ("telemetry.json", "latest_telemetry.json", "shared_telemetry.json", "state.json")
    ])
    if not items:
        return {"count": 0, "source": source, "saved_locally": False, "pushed_to_central": False}
    prefs_path = _prefs_path()
    if not prefs_path.exists() and not os.getenv("INVENTORY_SCANNER_PREFS"):
        # Keep the Hub's default configuration and leave central sharing disabled.
        with sync._locked(data):
            if not prefs_path.exists():
                from modules import config
                defaults = dict(config.PREFS)
                defaults["share_inventory_to_central"] = False
                sync.write_json(prefs_path, defaults)
    result = sync.sync_scan(items, source, location=location, data_dir=data, prefs_path=prefs_path)
    if result.get("saved_locally"):
        inventory.INVENTORY[:] = inventory.load_inventory()
    else:
        raise RuntimeError(result.get("error") or result.get("reason") or "could not save scan")
    return {
        "count": len(items),
        "items": items,
        "source": source,
        "saved_locally": bool(result.get("saved_locally")),
        "pushed_to_central": bool(result.get("pushed_to_central")),
        "reason": result.get("reason"),
    }


def _authorize(request: Request):
    """Only the local machine or an administrator may control screen capture."""
    origin = request.headers.get("origin")
    if origin and urlsplit(origin).netloc != request.headers.get("host"):
        raise HTTPException(403, "Cross-origin scanner control is not allowed")
    host = request.client.host if request.client else ""
    try:
        if ipaddress.ip_address(host).is_loopback:
            return
    except ValueError:
        pass
    from modules.org import get_session, has_permission
    session = get_session(request)
    if session and has_permission(session, "manage_ops"):
        return
    raise HTTPException(403, "Scanner controls require access from the local machine or an administrator")


HINTS = {
    None: "Ready. Choose Scan Assets for a single mobiGlas Assets capture, or Start Hover-Watch to collect Local Inventory tooltips.",
    "assets": "Open mobiGlas Assets (left list visible) and click Scan Assets for a single local-only capture.",
    "hover": "Open Local Inventory in Star Citizen and hover over each item slowly; press Stop when done.",
}
MODE_ALIASES = {"assets": "assets", "hover": "hover", "inventory": "hover", "watch": "hover"}


def _item_name(item):
    if isinstance(item, dict):
        name = item.get("name") or item.get("item")
        return str(name) if name else None
    return None


class ScannerState:
    def __init__(self):
        self.active = False
        self.mode = None
        self.thread: Optional[threading.Thread] = None
        self.stop_event = threading.Event()
        self.status = "idle"
        self.last_result = None
        self.items = []          # collected items of the current/last scan
        self.items_seen = 0
        self.last_item = None
        self.lock = threading.Lock()

    def start(self, mode: str):
        if not SCANNER_AVAILABLE:
            return {"started": False, "reason": f"scanner modules missing: {_import_error}"}
        with self.lock:
            if self.active:
                return {"started": False, "reason": "already running"}
            self.mode = mode
            self.stop_event.clear()
            self.active = True
            self.status = f"running ({mode})"
            self.items = []
            self.items_seen = 0
            self.last_item = None
            self.last_result = None
            self.thread = threading.Thread(target=self._run, daemon=True)
            self.thread.start()
            return {"started": True, "mode": mode, "hint": HINTS[mode]}

    def _record(self, items):
        """Update the live collected-items view (called from the worker thread)."""
        items = [i for i in items if isinstance(i, dict)]
        with self.lock:
            self.items = list(items)
            self.items_seen = len(items)
            if items:
                self.last_item = _item_name(items[-1]) or self.last_item

    def stop(self, wait: float = 5.0):
        with self.lock:
            was_active = self.active
            thread = self.thread
            mode = self.mode
            if was_active:
                self.stop_event.set()
                self.status = "stopping and saving"
        if was_active and thread is not None and thread is not threading.current_thread():
            thread.join(timeout=wait)
        finished = not (thread is not None and thread.is_alive())
        with self.lock:
            result = {
                "stopped": was_active,
                "mode": mode,
                "finished": finished,
                "items": list(self.items),
                "count": len(self.items),
                "items_seen": self.items_seen,
                "last_item": self.last_item,
                "saved": self.last_result,
                "status": self.status,
            }
        if not was_active:
            result["reason"] = "not running"
        elif not finished:
            result["reason"] = "still saving; poll /api/scanner/status"
        return result

    def status_payload(self):
        with self.lock:
            running = self.active
            mode = self.mode if running else None
            if running and self.stop_event.is_set():
                hint = "Stopping and saving…"
            elif running:
                hint = HINTS.get(mode, HINTS[None])
            else:
                hint = HINTS[None]
                if self.mode and self.status and self.status != "idle":
                    hint = f"Last scan: {self.status}. " + hint
            return {
                "running": running,
                "mode": mode,
                "items_seen": self.items_seen,
                "last_item": self.last_item,
                "hint": hint,
                "available": SCANNER_AVAILABLE,
                "active": running,
                "status": self.status,
                "last": self.last_result,
                "last_mode": self.mode,
                "items": list(self.items),
            }

    def _run(self):
        try:
            if self.mode == "assets":
                img = _capture(capture.ASSETS_FRAC)
                if img is None:
                    self.status = "capture failed"
                    return
                parsed = parser.parse_assets(parser.ocr_assets(img))
                location = mapper.clean_location(parsed.get("location")) or mapper.UNKNOWN
                recognized = [i for i in (parsed.get("items") or []) if isinstance(i, dict)]
                self._record(recognized)
                self.last_result = _save(parsed, "assets", location=location)
                saved_items = self.last_result.get("items")
                if saved_items:
                    self._record(saved_items)
                count = self.last_result["count"]
                self.status = f"assets done — {count} items (local only)" if count else "assets done — no items recognized"
            elif self.mode == "hover":
                seen = {}
                interval = 0.8 if capture.is_wayland() else 0.3
                prev_sig = None
                stable_count = 0
                last_ocr_sig = None
                try:
                    while not self.stop_event.is_set():
                        img = _capture(capture.TOOLTIP_FRAC)
                        if img is not None:
                            sig = scn.InventoryScanner._frame_signature(None, img)
                            if prev_sig is not None and scn.InventoryScanner._signature_delta(sig, prev_sig) < 4.0:
                                stable_count += 1
                            else:
                                stable_count = 0
                            prev_sig = sig
                            if stable_count >= 1 and (
                                last_ocr_sig is None or scn.InventoryScanner._signature_delta(sig, last_ocr_sig) >= 4.0
                            ):
                                parsed = parser.parse_tooltip(parser.ocr_tooltip(img))
                                last_ocr_sig = sig
                                if parsed and parser.tooltip_is_useful(parsed):
                                    key = parser.item_fingerprint(parsed)
                                    if key and key not in seen:
                                        seen[key] = parsed
                                        self._record(list(seen.values()))
                        self.stop_event.wait(interval)
                finally:
                    if seen:
                        self.last_result = _save(list(seen.values()), "local_inventory")
                        saved_items = self.last_result.get("items")
                        if saved_items:
                            self._record(saved_items)
                        self.status = f"hover done — {len(seen)} items"
                    else:
                        self.status = "hover stopped — no items"
        except Exception as e:
            self.status = f"error: {e}"
        finally:
            with self.lock:
                self.active = False


state = ScannerState()


@router.post("/start")
async def start_scan(request: Request, payload: dict = Body(...)):
    _authorize(request)
    requested = str(payload.get("mode", "hover") or "hover").strip().lower()
    mode = MODE_ALIASES.get(requested)
    if mode is None:
        raise HTTPException(400, "mode must be assets or hover")
    return state.start(mode)


@router.post("/stop")
def stop_scan(request: Request):
    # Sync endpoint: runs in the threadpool so waiting for the worker never blocks the event loop.
    _authorize(request)
    return state.stop()


@router.get("/status")
async def status():
    result = state.status_payload()
    if not SCANNER_AVAILABLE:
        result["reason"] = f"scanner modules missing: {_import_error}"
    return result
