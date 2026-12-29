"""Concentrated lookup panel.

One place that takes an ore, blueprint, or commodity name and returns the linked chain:
- Where it is found or bought (JumpGuide SHIP_ORES)
- What it crafts into (if we have a mapping)
- Current sell prices
- Matching local inventory

Uses data we already collect. Does not require a new search platform.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Query

router = APIRouter()

CRAFTS_INTO: Dict[str, List[str]] = {
    "Quantanium": ["Quantum Fuel", "High-end components"],
    "Laranite": ["Armor plates", "Components"],
    "Agricium": ["Medical, components"],
    "Titanium": ["Ship components", "Tools"],
    "Gold": ["Luxury, components"],
    "Bexalite": ["Rare components"],
}


@router.get("")
async def lookup(q: str = Query(..., min_length=1)) -> Dict[str, Any]:
    name = q.strip()
    name_lower = name.lower()

    # JumpGuide ore list (SHIP_ORES on GitHub)
    matching_ores = []
    try:
        from modules.jumpguide import SHIP_ORES
        for ore_name, base, codes in SHIP_ORES:
            if name_lower in ore_name.lower():
                matching_ores.append({"ore": ore_name, "base_signal": base, "systems": codes})
    except Exception:
        pass

    # Prices
    price = None
    try:
        from modules.prices import _cache
        prices = _cache.get("prices") or {}
        for k, v in prices.items():
            if k.lower() == name_lower or name_lower in k.lower():
                price = {"name": k, "value": v}
                break
    except Exception:
        pass

    # Local inventory match
    inventory_matches: List[Dict[str, Any]] = []
    try:
        from modules.inventory import load_inventory
        items = load_inventory() or []
        for item in items:
            item_name = (item.get("name") or "").lower()
            if name_lower in item_name:
                inventory_matches.append({
                    "name": item.get("name"),
                    "quantity": item.get("quantity"),
                    "location": item.get("location"),
                    "quality": item.get("quality"),
                })
    except Exception:
        pass

    crafts = CRAFTS_INTO.get(name) or CRAFTS_INTO.get(name.title()) or []

    return {
        "query": name,
        "is_ore": bool(matching_ores),
        "matching_ores": matching_ores[:10],
        "price": price,
        "crafts_into": crafts,
        "inventory_matches": inventory_matches[:10],
        "note": "Chain from JumpGuide SHIP_ORES, price cache, and local inventory.",
    }
