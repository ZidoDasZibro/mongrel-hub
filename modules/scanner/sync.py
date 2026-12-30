"""Local inventory storage and opt-in central sharing.

Assets scans are always local-only. This module does not import Mongrel Hub
and writes only inside the scanner's data directory (or an explicit data_dir).
"""

from __future__ import annotations

import copy
import json
import logging
import os
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from urllib import request as urlrequest
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

try:
    from . import mapper
except ImportError:
    import mapper

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
TIMEOUT = 5
CENTRAL_ENDPOINT = "/api/inventory/scan"

DEFAULT_PREFS = {
    "share_inventory_to_central": False,
    "central_hub": "https://mongrel-hub-central.fly.dev",
    "hub_key": "",
    "member_id": "local",
    "member_name": "Mongrel",
}

_LOCK = threading.RLock()


def _data_dir(data_dir=None) -> Path:
    return Path(data_dir) if data_dir is not None else DATA_DIR


@contextmanager
def _locked(data: Path):
    data.mkdir(parents=True, exist_ok=True)
    with _LOCK:
        fd = None
        try:
            if fcntl is not None:
                fd = os.open(str(data), os.O_RDONLY)
                fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            if fd is not None:
                try:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                finally:
                    os.close(fd)


def write_json(path: Path, value):
    """Atomically replace a JSON file; mkstemp creates owner-only (0600) files."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(value, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def prefs_file(data_dir=None, prefs_path=None) -> Path:
    if prefs_path is not None:
        return Path(prefs_path).expanduser()
    override = os.getenv("INVENTORY_SCANNER_PREFS")
    if override:
        return Path(override).expanduser()
    return _data_dir(data_dir) / "prefs.json"


def load_prefs(data_dir=None, prefs_path=None) -> dict:
    """Load preferences, creating defaults only when the default file is absent.

    A corrupt or missing override file disables sharing and is left untouched.
    """
    path = prefs_file(data_dir, prefs_path)
    defaults = copy.deepcopy(DEFAULT_PREFS)
    disabled = dict(defaults, share_inventory_to_central=False, central_hub="")
    try:
        if not path.exists():
            if prefs_path is not None or os.getenv("INVENTORY_SCANNER_PREFS"):
                return disabled
            with _locked(path.parent):
                if not path.exists():
                    write_json(path, defaults)
        stored = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(stored, dict):
            raise ValueError("Preferences must be a JSON object")
        return {**defaults, **stored}
    except (OSError, ValueError, UnicodeError):
        logger.warning("Could not read preferences at %s; central sharing disabled.", path)
        return disabled


def sharing_block_reason(source, items, prefs: dict) -> str | None:
    """Return why a scan must stay local, or None if it may be shared."""
    if source == mapper.ASSETS:
        return "assets_local_only"
    if not isinstance(items, list):
        return "invalid_items"
    for item in items:
        if isinstance(item, dict) and (
            item.get("source") == mapper.ASSETS
            or item.get("scan_mode") in ("assets", "assets_manual", "hover+assets")
        ):
            return "assets_local_only"
    if source != mapper.LOCAL_INVENTORY:
        return "unsupported_source"
    if not items:
        return "no_items"
    if any(not isinstance(it, dict) or it.get("source") != mapper.LOCAL_INVENTORY for it in items):
        return "unsupported_source"
    if not isinstance(prefs, dict) or prefs.get("share_inventory_to_central") is not True:
        return "sharing_disabled"
    hub = prefs.get("central_hub")
    if not isinstance(hub, str) or not hub.strip():
        return "central_hub_not_configured"
    return None


class _NoRedirect(urlrequest.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Do not forward inventory data or the hub key to another URL.
        return None


def build_payload(items: list[dict], prefs: dict, location: str | None = None) -> dict:
    """Body required by Mongrel Hub Central POST /api/inventory/scan."""
    return {
        "location": location or (items[0]["location"] if items else mapper.UNKNOWN),
        "items": copy.deepcopy(items),
        "owner_id": prefs.get("member_id") or "local",
        "owner_name": prefs.get("member_name") or "Mongrel",
    }


def push_to_central(source: str, items: list[dict], prefs: dict, location: str | None = None) -> dict:
    """Send one local-inventory scan. Enforces all sharing rules independently."""
    reason = sharing_block_reason(source, items, prefs)
    if reason:
        return {"pushed_to_central": False, "reason": reason}
    try:
        hub = prefs["central_hub"].strip().rstrip("/")
        parsed = urlsplit(hub)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return {"pushed_to_central": False, "reason": "invalid_central_hub"}
        payload = build_payload(items, prefs, location)
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        key = prefs.get("hub_key") or os.getenv("MONGREL_HUB_KEY", "")
        if key:
            headers["X-Hub-Key"] = str(key)
        req = urlrequest.Request(
            hub + CENTRAL_ENDPOINT,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        opener = urlrequest.build_opener(_NoRedirect())
        with opener.open(req, timeout=TIMEOUT) as response:
            status = response.getcode()
            if status is None or not 200 <= status < 300:
                return {"pushed_to_central": False, "reason": "central_push_failed", "error": f"HTTP {status}"}
        return {"pushed_to_central": True, "reason": "shared"}
    except Exception as exc:
        # Avoid including request headers or credentials in the error message.
        code = getattr(exc, "code", None)
        detail = f"HTTP {code}" if isinstance(code, int) else type(exc).__name__
        try:
            if hasattr(exc, "close"):
                exc.close()
        except Exception:
            pass
        return {"pushed_to_central": False, "reason": "central_push_failed", "error": detail}


def sync_scan(items: list[dict], source: str, *, location: str | None = None,
              data_dir=None, prefs_path=None) -> dict:
    """Save a mapped scan locally, then conditionally share it."""
    data = _data_dir(data_dir)
    inventory_path = data / "org_inventory.json"
    items = copy.deepcopy(list(items))
    result = {
        "saved_locally": False,
        "path": str(inventory_path),
        "pushed_to_central": False,
        "reason": None,
    }

    # Preserve the private classification even if a caller mislabels the batch.
    if any(isinstance(it, dict) and it.get("source") == mapper.ASSETS for it in items):
        if source != mapper.ASSETS and not all(
            isinstance(it, dict) and it.get("source") == mapper.ASSETS for it in items
        ):
            mixed = True
        else:
            mixed = False
            source = mapper.ASSETS
    else:
        mixed = False

    loc = mapper.clean_location(location)
    if not loc and location != mapper.UNKNOWN and items and isinstance(items[0], dict):
        loc = mapper.clean_location(items[0].get("location"))
    loc = loc or mapper.UNKNOWN

    try:
        prefs = load_prefs(data, prefs_path)
        with _locked(data):
            if inventory_path.exists():
                # Never overwrite an unreadable inventory file.
                entries = json.loads(inventory_path.read_text(encoding="utf-8"))
                if not isinstance(entries, list):
                    raise ValueError("org_inventory.json must contain a list of scans")
            else:
                entries = []

            if items:
                entry = {
                    "location": loc,
                    "items": items,
                    "owner_id": prefs.get("member_id") or "local",
                    "owner_name": prefs.get("member_name") or "Mongrel",
                    "timestamp": time.time(),
                    "source": "mixed" if mixed else source,
                    "scan_mode": "assets" if source == mapper.ASSETS else "hover",
                }
                entries.append(entry)
                write_json(inventory_path, entries)
                result["saved_locally"] = True

            if source == mapper.ASSETS and not mixed and loc != mapper.UNKNOWN:
                state_path = data / "scanner_state.json"
                state = mapper.read_json(state_path, {})
                if not isinstance(state, dict):
                    state = {}
                state["last_assets_location"] = loc
                state["updated_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
                try:
                    write_json(state_path, state)
                except OSError as exc:
                    logger.warning("Could not save scanner state (%s).", type(exc).__name__)
    except Exception as exc:
        result["reason"] = "local_save_failed"
        result["error"] = f"{type(exc).__name__}: {exc}"
        return result

    if mixed:
        result["reason"] = "assets_local_only"
        return result

    try:
        reason = sharing_block_reason(source, items, prefs)
        if reason:
            result["reason"] = reason
            return result
        outcome = push_to_central(source, items, prefs, loc)
        if isinstance(outcome, dict):
            result.update({
                k: outcome[k]
                for k in ("pushed_to_central", "reason", "error")
                if k in outcome
            })
        else:
            result["reason"] = "central_push_failed"
    except Exception as exc:
        result["pushed_to_central"] = False
        result["reason"] = "central_push_failed"
        result["error"] = type(exc).__name__
    return result
