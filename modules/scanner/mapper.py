"""Normalize scanner output into Mongrel Hub's common inventory item shape.

This module only reads files. sync.py persists the last known Assets location.
Replace map_item() or map_scan() to plug in another mapper; the scanner uses
map_scan(parsed, mode, data_dir=...).
"""

from __future__ import annotations

import copy
import json
import math
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
HUB_DATA_DIR = ROOT.parent / "mongrel-hub" / "data"

ASSETS = "assets"
LOCAL_INVENTORY = "local_inventory"
UNKNOWN = "unknown"

MODE_SOURCES = {
    "assets": ASSETS,
    "assets_manual": ASSETS,
    "local_inventory": LOCAL_INVENTORY,
    "tooltip": LOCAL_INVENTORY,
    "watch": LOCAL_INVENTORY,
    "manual": LOCAL_INVENTORY,
    "auto": LOCAL_INVENTORY,
    "inventory_watch": LOCAL_INVENTORY,
    "inventory_manual": LOCAL_INVENTORY,
    "inventory_auto": LOCAL_INVENTORY,
}

OPTIONAL_FIELDS = (
    "quality", "scu", "category", "item_type", "manufacturer",
    "crafted", "crafted_stats", "stats", "raw_fields", "scanned_at",
)


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        return default


def normalize_source(mode: str) -> str:
    key = str(mode or "").strip().lower()
    if key not in MODE_SOURCES:
        raise ValueError(f"Unsupported scan mode: {mode!r}")
    return MODE_SOURCES[key]


def clean_location(value) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not value or value.lower() == UNKNOWN:
        return None
    return value


def last_assets_location(data_dir=None) -> str | None:
    data = Path(data_dir) if data_dir is not None else DATA_DIR
    state = read_json(data / "scanner_state.json", {})
    if isinstance(state, dict):
        loc = clean_location(state.get("last_assets_location"))
        if loc:
            return loc
    entries = read_json(data / "org_inventory.json", [])
    if isinstance(entries, list):
        for entry in reversed(entries):
            if isinstance(entry, dict) and entry.get("source") == ASSETS:
                loc = clean_location(entry.get("location"))
                if loc:
                    return loc
    return None


def _telemetry_value(loc) -> str | None:
    if isinstance(loc, str):
        return clean_location(loc)
    if isinstance(loc, dict):
        for key in ("name", "location_name"):
            value = clean_location(loc.get(key))
            if value:
                return value
        parts = [clean_location(loc.get(k)) for k in ("system", "body")]
        parts = [p for p in parts if p]
        if parts:
            return " \\ ".join(parts)
        return clean_location(loc.get("raw"))
    return None


def telemetry_location(paths=None) -> str | None:
    """Read optional local telemetry snapshots. Never imports or writes to the hub."""
    if paths is None:
        paths = [
            HUB_DATA_DIR / name
            for name in ("telemetry.json", "latest_telemetry.json", "shared_telemetry.json", "state.json")
        ]
    for path in paths:
        try:
            snapshot = read_json(path)
            if not isinstance(snapshot, dict):
                continue
            candidates = [snapshot]
            if Path(path).name == "shared_telemetry.json":
                prefs = read_json(HUB_DATA_DIR / "user_prefs.json", {})
                member = prefs.get("member_id", "local") if isinstance(prefs, dict) else "local"
                candidates = [snapshot.get(member or "local")]
            for candidate in candidates:
                if not isinstance(candidate, dict):
                    continue
                for obj in (candidate, candidate.get("data"), candidate.get("telemetry")):
                    if isinstance(obj, dict):
                        loc = _telemetry_value(obj.get("location"))
                        if loc:
                            return loc
        except Exception:
            continue
    return None


def resolve_location(data_dir=None, telemetry_paths=None) -> str:
    return (
        last_assets_location(data_dir)
        or telemetry_location(telemetry_paths)
        or UNKNOWN
    )


def _present(value) -> bool:
    if value is None:
        return False
    if isinstance(value, (str, list, tuple, dict)) and len(value) == 0:
        return False
    return True


def _quantity(item: dict):
    value = item.get("quantity")
    if value is None:
        value = item.get("count")
    if value is None or isinstance(value, bool):
        return 1
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 1
    if not math.isfinite(number) or number < 0:
        return 1
    return int(number) if number.is_integer() else number


def map_item(item: dict, source: str, location: str, scanned_at: str | None = None) -> dict | None:
    """Convert one parsed item. Return None for entries without a usable name."""
    if not isinstance(item, dict):
        return None
    name = str(item.get("name") or item.get("item") or "").strip()
    if not name:
        return None

    # An item already identified as an Asset must never become shareable.
    if item.get("source") == ASSETS or item.get("scan_mode") in ("assets", "assets_manual"):
        source = ASSETS

    result = {
        "name": name,
        "quantity": _quantity(item),
        "location": location,
        "source": source,
    }

    values = {key: item.get(key) for key in OPTIONAL_FIELDS}
    if values["crafted"] is None and "is_crafted" in item:
        values["crafted"] = bool(item["is_crafted"])
    if values["stats"] is None:
        values["stats"] = item.get("base_stats")
    if not _present(values["raw_fields"]):
        consumed = set(OPTIONAL_FIELDS) | {
            "name", "item", "quantity", "count", "location", "source",
            "is_crafted", "base_stats",
        }
        values["raw_fields"] = {
            k: v for k, v in item.items() if k not in consumed and _present(v)
        }
    values["scanned_at"] = item.get("scanned_at") or scanned_at or datetime.now().astimezone().isoformat(timespec="seconds")

    for key in OPTIONAL_FIELDS:
        if _present(values[key]):
            result[key] = copy.deepcopy(values[key])
    return result


def map_scan(parsed, mode: str, data_dir=None, telemetry_paths=None) -> list[dict]:
    """Map an Assets result, a tooltip dict, or a list of tooltips."""
    source = normalize_source(mode)
    if parsed is None:
        return []
    if isinstance(parsed, dict) and "items" in parsed:
        raw_items = parsed.get("items") or []
    elif isinstance(parsed, dict):
        raw_items = [parsed]
    elif isinstance(parsed, (list, tuple)):
        raw_items = parsed
    else:
        raise TypeError("Unsupported parsed scan data")

    location = None
    if source == ASSETS and isinstance(parsed, dict):
        location = clean_location(parsed.get("location"))
    location = location or resolve_location(data_dir, telemetry_paths)
    scanned_at = datetime.now().astimezone().isoformat(timespec="seconds")

    mapped = []
    for item in raw_items:
        result = map_item(item, source, location, scanned_at)
        if result is not None:
            mapped.append(result)
    return mapped
