"""Concentrated lookup panel.

One place that takes an ore, blueprint, or commodity name and returns the linked chain:
- Where it is found or bought (JumpGuide SHIP_ORES)
- What it crafts into (if we have a mapping)
- Current sell prices
- Matching local inventory

Uses data we already collect. Does not require a new search platform.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, List

from fastapi import APIRouter, Query

router = APIRouter()
logger = logging.getLogger(__name__)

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
    unavailable: List[str] = []

    # JumpGuide ore list (SHIP_ORES on GitHub)
    matching_ores = []
    try:
        # Late imports below pull optional data sources on demand and avoid startup cycles.
        from modules.jumpguide import SHIP_ORES
        for ore_name, base, codes in SHIP_ORES:
            if name_lower in ore_name.lower():
                matching_ores.append({"ore": ore_name, "base_signal": base, "systems": codes})
    except Exception:
        logger.warning("lookup: JumpGuide ores unavailable", exc_info=True)
        unavailable.append("ores")

    # Prices
    price = None
    try:
        from modules.prices import get_prices, normalize as normalize_price_name
        price_data = await asyncio.to_thread(get_prices)
        prices = (price_data or {}).get("prices") or {}
        target_norm = normalize_price_name(name)
        exact_match = None
        partial_matches = []
        for k, v in prices.items():
            k_norm = normalize_price_name(k)
            if k.lower() == name_lower or (target_norm and k_norm == target_norm):
                exact_match = (k, v)
                break
            if name_lower in k.lower() or (target_norm and target_norm in k_norm):
                partial_matches.append((k, v))
        if exact_match is not None:
            price = {"name": exact_match[0], "value": exact_match[1]}
        elif partial_matches:
            partial_matches.sort(key=lambda kv: len(kv[0]))
            price = {"name": partial_matches[0][0], "value": partial_matches[0][1]}
    except Exception:
        logger.warning("lookup: prices unavailable", exc_info=True)
        unavailable.append("prices")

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
        logger.warning("lookup: inventory unavailable", exc_info=True)
        unavailable.append("inventory")

    crafts = CRAFTS_INTO.get(name) or CRAFTS_INTO.get(name.title()) or []

    result: Dict[str, Any] = {
        "query": name,
        "is_ore": bool(matching_ores),
        "matching_ores": matching_ores[:10],
        "price": price,
        "crafts_into": crafts,
        "inventory_matches": inventory_matches[:10],
        "note": "Chain from JumpGuide SHIP_ORES, price cache, and local inventory.",
    }
    if unavailable:
        result["unavailable"] = unavailable
    return result
