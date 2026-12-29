"""Concentrated lookup panel.

One place that takes an ore, blueprint, or commodity name and returns the linked chain:
- Where it is found or bought (JumpGuide tips + ore list)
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


@router.get("/lookup")
async def lookup(q: str = Query(..., min_length=1)) -> Dict[str, Any]:
    name = q.strip()
    name_lower = name.lower()

    from modules.jumpguide import ORES, LOCATION_TIPS
    is_ore = any(name_lower == o.lower() for o in ORES)
    matching_ores = [o for o in ORES if name_lower in o.lower()]

    prices = {}
    try:
        from modules.prices import _cache
        prices = _cache.get("prices") or {}
    except Exception:
        pass
    price = None
    for k, v in prices.items():
        if k.lower() == name_lower or name_lower in k.lower():
            price = {"name": k, "value": v}
            break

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

    tips: List[str] = []
    for system, tip_list in LOCATION_TIPS.items():
        for tip in tip_list:
            if name_lower in tip.lower():
                tips.append(f"{system}: {tip}")

    return {
        "query": name,
        "is_ore": is_ore or bool(matching_ores),
        "matching_ores": matching_ores,
        "price": price,
        "crafts_into": crafts,
        "inventory_matches": inventory_matches,
        "tips": tips,
        "note": "Chain from JumpGuide reference, price cache, and local inventory.",
    }
