"""Read-only starter panel layouts for different ship roles."""
from __future__ import annotations

import re
from typing import Optional
from urllib.parse import unquote

from fastapi import APIRouter, Query


router = APIRouter()

MINING_SHIPS = ("Prospector", "MOLE", "Arrastra", "ROC-DS", "ROC", "Orion", "Golem")
# The SRV is a towing ship, not a salvager.
SALVAGE_SHIPS = ("Vulture", "Reclaimer", "Salvation", "Fortune")
TOWING_SHIPS = ("SRV",)
COMBAT_SHIPS = (
    "Gladius", "Arrow", "Wolf",
    "F7A Hornet", "F7C Hornet",
    "F7A Hornet Mk II", "F7C Hornet Mk II",
    "Sabre", "Meteor",
    "Guardian", "Guardian MX", "Guardian QI",
    "F8C Lightning", "Talon", "Mantis", "Marauder",
    "Spirit A1",
)
LIGHT_SHIPS = ("Razor EX", "Sabre Raven", "Sabre Raven EX")
CARGO_SHIPS = ("Prowler Utility", "Golem OX")

ALIASES = {
    "F7A Hornet": ("F7A",),
    "F7C Hornet": ("F7C",),
    "F7A Hornet Mk II": ("F7A Mk II",),
    "F7C Hornet Mk II": ("F7C Mk II",),
    "F8C Lightning": ("F8C",),
    "Spirit A1": ("A1 Spirit",),
    "Sabre Raven": ("Raven",),
    "Sabre Raven EX": ("Raven EX",),
}

MANUFACTURER_CODES = (
    "aegs", "anvl", "argo", "banu", "cnou", "crus", "drak", "espr",
    "gatac", "gatc", "glsn", "krig", "mira", "mrai", "misc", "musa",
    "mnsc", "orig", "rsi", "tmbl", "aopo", "xian", "vncl",
)


# Fixed core for every ship, including the default layout.
# Keep static/deck-core.js in sync with this order.
CORE_PANELS = ("flight", "shields", "weapons", "power", "warnings", "map")

EXTRA_PANELS = {
    "mining": ("mining", "yield", "hold"),
    "salvage": ("salvage", "hold"),
    "cargo": ("hold",),
    "towing": ("hold",),
}

# UI labels only; these do not send any input to the game.
SPECIAL_LABELS = {
    "qed_snare": "Quantum Snare",
    "qed_dampen": "Quantum Dampen",
    "emp": "EMP",
}
SHIP_SPECIALS = {
    "Mantis": ("qed_snare", "qed_dampen"),
    "Sabre Raven": ("emp",),
    "Sabre Raven EX": ("qed_dampen",),
}

DASHBOARD_MAP = {
    "flight": ("velocity", "telemetry"),
    "shields": ("hologram",),
    "weapons": ("hologram",),
    "power": ("telemetry",),
    "warnings": ("telemetry",),
    "map": ("map",),
    "mining": ("mining",),
    "yield": ("mining",),
    "salvage": ("inventory",),
    "hold": ("inventory",),
    # Special buttons are deck-only and are omitted from the web dashboard.
}


def _dashboard_panels(panels: list[str]) -> list[str]:
    return list(dict.fromkeys(d for panel in panels for d in DASHBOARD_MAP.get(panel, ())))


@router.get("/starter/core")
def starter_core():
    core = list(CORE_PANELS)
    return {"core": core, "panels": core.copy(), "dashboard_panels": _dashboard_panels(core)}


def _tokens(value: str) -> list[str]:
    value = value.casefold()
    # Normalize Mark II spellings, including compact internal class names.
    value = re.sub(r"(?:mk|mark)[\s_-]*(?:ii|2)(?=$|[^a-z0-9]|\d*$)", "mk2", value)
    return [t for t in re.split(r"[^a-z0-9]+", value) if t]


@router.get("/starter")
def starter(ship: Optional[str] = Query(default=None, max_length=200)):
    requested = (ship or "").strip() or "default"
    decoded = requested
    for _ in range(2):
        if not re.search(r"%[0-9a-fA-F]{2}", decoded):
            break
        decoded = unquote(decoded)
    # Form-encoded spaces can remain as '+' in an otherwise encoded name.
    if decoded != requested or "+" in decoded:
        decoded = decoded.replace("+", " ")
    decoded = decoded.strip() or "default"

    normalized = decoded.casefold()
    tokens = _tokens(decoded)

    groups = (
        ("mining", MINING_SHIPS),
        ("salvage", SALVAGE_SHIPS),
        ("towing", TOWING_SHIPS),
        ("combat", COMBAT_SHIPS),
        ("light", LIGHT_SHIPS),
        ("cargo", CARGO_SHIPS),
    )

    # Compare contiguous groups of tokens so spaces, underscores and
    # concatenated model names are equivalent.
    segments = set()
    for start in range(len(tokens)):
        joined = ""
        for end in range(start, min(len(tokens), start + 8)):
            joined += tokens[end]
            segments.add(joined)
        token = tokens[start]
        # Also accept a manufacturer code attached directly to the ship name.
        for code in MANUFACTURER_CODES:
            if token.startswith(code) and len(token) > len(code):
                joined = token[len(code):]
                segments.add(joined)
                for end in range(start + 1, min(len(tokens), start + 8)):
                    joined += tokens[end]
                    segments.add(joined)

    role = "default"
    matched = None
    best = 0
    for candidate_role, ships in groups:
        for name in ships:
            for alias in (name, *ALIASES.get(name, ())):
                key = "".join(_tokens(alias))
                found = key in segments
                # ROC-DS without the existing short-name behavior uses the
                # generic normalized matching above.
                if not found and candidate_role in ("mining", "salvage") and len(alias) > 4:
                    found = alias.casefold() in normalized or key in normalized.replace(" ", "")
                if found and len(key) > best:
                    role, matched, best = candidate_role, name, len(key)

    # Allow a shortened query (e.g. "Prosp") when no full name matched.
    if not matched and len(normalized) >= 4 and normalized != "default":
        compact = "".join(tokens)
        for candidate_role, ships in groups:
            for name in ships:
                key = "".join(_tokens(name))
                if len(key) >= 5 and compact and key.startswith(compact):
                    role, matched = candidate_role, name
                    break
            if matched:
                break

    core = list(CORE_PANELS)
    special_ids = list(SHIP_SPECIALS.get(matched, ())) if matched else []
    extra = list(EXTRA_PANELS.get(role, ())) + special_ids
    panels = core + extra
    return {
        "ship": decoded,
        "role": role,
        "matched": matched,
        "core": core,
        "extra": extra,
        "panels": panels,
        "dashboard_panels": _dashboard_panels(panels),
        "specials": [{"id": p, "label": SPECIAL_LABELS[p]} for p in special_ids],
    }
