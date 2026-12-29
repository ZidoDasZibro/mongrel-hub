"""Read-only JumpGuide reference: scanner signals and system tips.

All responses are static reference data bundled with the hub or read from
existing hub modules. This module makes no network requests and writes nothing.
"""
from copy import deepcopy

from fastapi import APIRouter, HTTPException

from modules import mining, refinery, systems

router = APIRouter()

GAME_VERSION = "Star Citizen 5.0.0 LIVE (build 13486822)"
SCUPLIFT = "https://scuplift.com/en/resources/radar"
JOKERS = "https://jokersgambit.org/mining"
SALVAGE_SOURCE = "https://github.com/Diftic/SC_Signature_Scanner/blob/master/SignatureValue.md"

# Base radar signal per rock. Both 5.0 sources above list the same values.
# S = Stanton, P = Pyro, N = Nyx.
SHIP_ORES = [
    ("Quantanium", 3170, "S"),
    ("Stileron", 3185, "PN"),
    ("Savrilium", 3200, "N"),
    ("Ouratite", 3370, "S"),
    ("Riccite", 3385, "PN"),
    ("Lindinium", 3400, "N"),
    ("Beryl", 3540, "S"),
    ("Taranite", 3555, "SP"),
    ("Borase", 3570, "SP"),
    ("Gold", 3585, "SP"),
    ("Bexalite", 3600, "SPN"),
    ("Laranite", 3825, "SP"),
    ("Aslarite", 3840, "SP"),
    ("Titanium", 3855, "SP"),
    ("Tungsten", 3870, "SP"),
    ("Agricium", 3885, "SP"),
    ("Torite", 3900, "SPN"),
    ("Hephaestanite", 4180, "SP"),
    ("Tin", 4195, "SPN"),
    ("Quartz", 4210, "SPN"),
    ("Corundum", 4225, "SPN"),
    ("Copper", 4240, "SP"),
    ("Silicon", 4255, "SP"),
    ("Iron", 4270, "SPN"),
    ("Aluminum", 4285, "SPN"),
    ("Ice", 4300, "SPN"),
]
SYSTEM_CODES = {"S": "Stanton", "P": "Pyro", "N": "Nyx"}


def _multiples(base, count=5):
    return [{"count": n, "signal": base * n} for n in range(1, count + 1)]


def _hub_entries():
    """Current entries of the existing mining RS lookup, kept separate."""
    entries = []
    for rs, info in list(mining.RS_MAP.items()):
        if not isinstance(info, dict) or not info.get("ore"):
            continue
        entry = {"rs": str(rs), "ore": str(info.get("ore"))}
        for field in ("nodes", "rarity", "notes"):
            if field in info:
                entry[field] = deepcopy(info[field])
        entry["default_starter_entry"] = mining.DEFAULT_RS.get(str(rs)) == info
        entries.append(entry)
    return entries


@router.get("/signals")
async def signals():
    hub = _hub_entries()
    ores = []
    for name, base, codes in SHIP_ORES:
        item = {
            "ore": name,
            "base_signal": base,
            "rs": base,
            "clusters": _multiples(base),
            "systems": [SYSTEM_CODES[c] for c in codes],
            "hub_rs": [e for e in hub if e["ore"].casefold() == name.casefold()],
        }
        if name == "Quantanium":
            item["aliases"] = ["Quantainium"]
            item["notes"] = "Volatile; refine or transfer it promptly after extraction."
        ores.append(item)

    def category(kind, label, base, materials, source, version, notes=""):
        return {
            "type": kind,
            "label": label,
            "base_signal": base,
            "materials": materials,
            "examples": _multiples(base),
            "source": source,
            "game_version": version,
            "notes": notes,
        }

    reference = [
        category(
            "roc_gems", "ROC / ground vehicle gems", 4000,
            ["Beradom", "Feynmaline", "Glacosite", "Carinite"],
            [SCUPLIFT, JOKERS], GAME_VERSION,
            "The signal does not identify which gem is in the cluster.",
        ),
        category(
            "hand_mining", "FPS / hand-mineable gems", 3000,
            ["Aphorite", "Dolivine", "Hadanite", "Janalite", "Jaclium", "Sadaryx", "Saldynium"],
            [SCUPLIFT, JOKERS], GAME_VERSION,
            "The signal does not identify which gem is in the cluster.",
        ),
        category(
            "salvage_panels", "Salvage panels / scrap", 2000, [],
            [SALVAGE_SOURCE], "Star Citizen 4.7",
            "Not re-verified for Star Citizen 5.0.",
        ),
        category(
            "salvage_debris_small", "Small wreck debris", 1700, [],
            [SALVAGE_SOURCE], "Star Citizen 4.7",
            "Not re-verified for Star Citizen 5.0.",
        ),
        category(
            "salvage_debris_medium", "Medium wreck debris", 1850, [],
            [SALVAGE_SOURCE], "Star Citizen 4.7",
            "Not re-verified for Star Citizen 5.0.",
        ),
        category(
            "salvage_debris_large", "Large wreck debris", 2400, [],
            [SALVAGE_SOURCE], "Star Citizen 4.7",
            "Not re-verified for Star Citizen 5.0.",
        ),
        category(
            "salvage_debris_capital", "Capital wreck debris", 3000, [],
            [SALVAGE_SOURCE], "Star Citizen 4.7",
            "Overlaps with hand-mineable gems. Not re-verified for Star Citizen 5.0.",
        ),
    ]

    return {
        "reference": True,
        "approximate": True,
        "version": "2026-12-29",
        "game_version": GAME_VERSION,
        "source": [SCUPLIFT, JOKERS, SALVAGE_SOURCE, "modules.mining.RS_MAP"],
        "note": (
            "Reference values only; game patches can change scanner signals. "
            "A cluster's signal is the base signal multiplied by the number of "
            "rocks or objects. Confirm the composition with a detailed scan."
        ),
        "ores": ores,
        "signal_reference": reference,
        "hub_rs": {
            "source": "modules.mining.RS_MAP",
            "lookup": "POST /api/mining/rs",
            "verified": False,
            "note": (
                "Existing hub lookup entries. The default starter entries "
                "(10001, 10002, 20001, ...) do not match the published game "
                "signals; use ores for reference values."
            ),
            "entries": hub,
        },
    }


@router.get("/tips")
async def tips(system: str = "Stanton"):
    key = system.strip().casefold()
    # Accept an optional trailing "system", e.g. "Stanton system".
    if key not in systems.SYSTEMS and key.endswith(" system"):
        key = key[:-len(" system")].strip()
    data = systems.SYSTEMS.get(key)
    if data is None:
        raise HTTPException(
            status_code=404,
            detail={
                "message": f"Unknown system: {system}",
                "available": [v["name"] for v in systems.SYSTEMS.values()],
            },
        )

    name = data["name"]
    result = []

    code = next((c for c, n in SYSTEM_CODES.items() if n == name), None)
    available = [ore for ore, _, codes in SHIP_ORES if code and code in codes]
    if available:
        result.append(
            f"Ship-mineable ores listed for {name}: {', '.join(available)}. "
            "Compare scan signals with /api/jumpguide/signals, then scan the rock "
            "to confirm its composition before mining."
        )

    planets = [b["name"] for b in data.get("bodies", []) if b.get("type") == "planet"]
    stations = [s["name"] for s in data.get("stations", [])]
    locations = []
    if planets:
        locations.append("planets: " + ", ".join(planets))
    if stations:
        locations.append("stations: " + ", ".join(stations))
    if locations:
        result.append(
            f"The hub's {name} starmap lists " + "; ".join(locations)
            + ". Its coordinates are approximate; use the in-game starmap for navigation."
        )

    jumps = data.get("jumps", [])
    if jumps:
        dest = [systems.SYSTEMS.get(j.get("target"), {}).get("name", str(j.get("target"))) for j in jumps]
        result.append(
            f"Jump connections from {name} in the hub's starmap: {', '.join(dest)}. "
            "Check the in-game starmap for the current route and jump-point location "
            "before leaving."
        )

    result.append(
        f"Before a long quantum trip in {name}, check fuel for the trip and a return "
        "or refuelling stop, and leave enough reserve for detours."
    )

    if key == "stanton" and refinery.STATIONS:
        listed = "; ".join(
            f"{station} ({', '.join(info.get('specialty', []))})"
            for station, info in refinery.STATIONS.items()
        )
        result.append(
            f"The hub's approximate refinery comparison lists these Stanton locations "
            f"and specialties: {listed}. These are estimates; confirm available "
            "refining services and yields at the in-game terminal."
        )
    else:
        result.append(
            f"The hub has no refinery data for {name}. Choose a planned stop and "
            "confirm refining and cargo services in-game before filling your hold."
        )

    if key == "pyro":
        result.append(
            "Pyro has little UEE law enforcement. Travel prepared, keep cargo risks "
            "in mind, and consider mining or salvaging with an escort."
        )
    elif key == "nyx":
        result.append(
            "The hub's Nyx map shows Levski near Delamar. Treat Delamar and Levski "
            "as nearby reference points and confirm the destination in-game."
        )

    result.append(
        "If you carry Quantanium, refine or transfer it promptly after extraction. "
        "Stop mining before the hold is full if you still need room for other cargo."
    )
    result.append(
        "Use the hub's Blueprint Farmer (/blueprints/farmer) to plan missions and "
        "check which materials your blueprints need."
    )

    return {
        "system": name,
        "tips": result,
        "jumps": [
            {
                "name": j.get("name"),
                "target": systems.SYSTEMS.get(j.get("target"), {}).get("name", j.get("target")),
            }
            for j in jumps
        ],
        "reference": True,
        "game_version": GAME_VERSION,
        "version": "2026-12-29",
        "source": ["modules.systems", "modules.refinery", JOKERS, SCUPLIFT],
        "note": "General reference tips. Check the in-game starmap and terminals for current conditions.",
    }

