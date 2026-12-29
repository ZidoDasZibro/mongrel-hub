"""Fixed deck button order and ship roles for Mongrel Hub.

Thin wrapper around modules.starter_layouts so every consumer uses the same
core order and specials. The core is identical on every ship and in every
Stream Deck / OpenDeck page. Specials are always appended after the core.
"""
from __future__ import annotations

from typing import List, Optional

from modules.starter_layouts import CORE_PANELS, starter

CORE_PANELS = list(CORE_PANELS)


def specials_for(ship_name: Optional[str]) -> List[str]:
    """Special button ids for this ship, or an empty list. Never includes core buttons."""
    result = starter(ship_name)
    return [item["id"] for item in (result.get("specials") or []) if isinstance(item, dict) and item.get("id")]


def role_for(ship_name: Optional[str]) -> Optional[str]:
    """Return the ship role. Golem is mining; Golem OX is light cargo (cargo)."""
    result = starter(ship_name)
    role = result.get("role")
    if role == "cargo" and "golem ox" in " ".join(str(ship_name or "").casefold().split()):
        return "light cargo"
    return role if role and role != "default" else None


def build_layout(ship_name: Optional[str] = None, extra: Optional[List[str]] = None) -> List[str]:
    """Core order first, then this ship's extras/specials, then any other extras.

    The core is always present and always in the same positions. Specials
    and extras never insert into or shift the core.
    """
    result = starter(ship_name)
    buttons = list(result.get("panels") or CORE_PANELS)
    seen = set(buttons)
    for button in extra or []:
        if not isinstance(button, str):
            continue
        name = button.strip()
        if not name or name in seen or name in CORE_PANELS:
            continue
        buttons.append(name)
        seen.add(name)
    return buttons
