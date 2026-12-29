"""Estimated mining laser advice.

This is a heuristic estimate, not a live scan or an exact game-physics model.
Game patches, modules, gadgets and individual rocks change actual results.

Model (all power values use the same units as laser_power):
  * Existing hub modules contain ore prices and signature data but no per-ore
    resistance/instability table, so this module defines heuristic estimates.
    Ore names and aliases are reused from modules.prices.
  * Ore resistance and instability are averaged by composition percentage.
    An unspecified remainder up to 100% is treated as inert material.
  * needed_power = 450 * (mass / 5000) / (1 - effective_resistance / 100).
    Default mass is 5000 kg; 450 is a heuristic base requirement for that mass.
  * effective_resistance = resistance * (1 + laser resistance modifier).
  * power_percent = needed_power / laser_power * 100. It is not capped, so a
    value above 100 shows how much power is missing.
  * can_crack is true when power_percent <= 100.

laser_power is the user's available power at 100% throttle. If omitted or null,
the selected laser's nominal power is used. The user's supplied power always
takes precedence, allowing modules and different scales to be represented.
Default laser is the Prospector's Arbor MH1.
"""
from __future__ import annotations

import math
import re
from typing import Dict, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from modules.mining_yield import EstimateRoute, _check_number
from modules.prices import STATIC_PRICES, normalize

router = APIRouter(route_class=EstimateRoute)

# Heuristic values: resistance in percent (0-100), instability as a relative
# score (0-100; above 30 is high risk, consistent with /api/mining/break).
# These are planning assumptions, not current in-game scan measurements.
ORE_DATA = {
    "Agricium": (30, 25),
    "Aluminum": (5, 5),
    "Aphorite": (20, 25),
    "Aslarite": (20, 10),
    "Atlasium": (50, 60),
    "Beradom": (25, 30),
    "Beryl": (25, 20),
    "Bexalite": (35, 30),
    "Borase": (30, 20),
    "Carbon": (5, 5),
    "Cobalt": (20, 15),
    "Copper": (10, 5),
    "Corundum": (25, 10),
    "Diamond": (35, 20),
    "Dolivine": (25, 30),
    "Dymantium": (30, 25),
    "Gold": (20, 20),
    "Hadanite": (20, 25),
    "Hephaestanite": (25, 10),
    "Ice": (5, 10),
    "Iron": (10, 5),
    "Janalite": (25, 35),
    "Laranite": (30, 25),
    "Lindinium": (40, 40),
    "Ouratite": (40, 35),
    "Partillium": (45, 45),
    "Quantanium": (40, 100),
    "Quartz": (10, 10),
    "Riccite": (45, 55),
    "Savrilium": (50, 70),
    "Silicon": (5, 5),
    "Stileron": (55, 80),
    "Taranite": (35, 30),
    "Tin": (10, 5),
    "Titanium": (25, 15),
    "Torite": (20, 15),
    "Tungsten": (40, 20),
    "Inert Materials": (0, 0),
}
UNKNOWN_ORE = (30, 30)
_ORES = {normalize(name): name for name in set(STATIC_PRICES) | set(ORE_DATA)}

# Nominal powers are approximate watts; use ratio-based laser behavior and an
# approximate resistance modifier for each preset. Modifiers are heuristic.
LASERS = {
    "Arbor MH1": {"power": 2340, "resistance_modifier": 0.00, "note": "Default Prospector laser; easy to control."},
    "Hofstede S1": {"power": 2600, "resistance_modifier": -0.30, "note": "Reduces resistance and provides a wider control window."},
    "Helix I": {"power": 3900, "resistance_modifier": -0.30, "note": "High power; narrower control window."},
    "Lancet MH1": {"power": 3120, "resistance_modifier": 0.00, "note": "Higher power; narrower control window."},
    "Impact I": {"power": 2600, "resistance_modifier": 0.10, "note": "Moderate power."},
    "Pitman": {"power": 2000, "resistance_modifier": 0.00, "note": "Wide control window; filters some inert material."},
    "Klein S1": {"power": 2200, "resistance_modifier": -0.30, "note": "Reduces resistance."},
    "Generic": {"power": 2340, "resistance_modifier": 0.00, "note": "Generic laser with no modifiers."},
}
DEFAULT_LASER = "Arbor MH1"
DEFAULT_MASS = 5000.0
BASE_POWER = 450.0
TOLERANCE = 0.5


def _laser_key(value: str) -> str:
    key = re.sub(r"[^a-z0-9]", "", value.casefold())
    aliases = {
        "": "arbormh1", "default": "arbormh1", "prospector": "arbormh1",
        "miscprospector": "arbormh1", "arbor": "arbormh1",
        "hofstede": "hofstedes1", "helix1": "helixi", "helix": "helixi",
        "lancet": "lancetmh1", "impact1": "impacti", "impact": "impacti",
        "klein": "kleins1", "pitman": "pitman",
    }
    return aliases.get(key, key)


_LASER_LOOKUP = {re.sub(r"[^a-z0-9]", "", name.casefold()): name for name in LASERS}


class AdviceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    composition: Dict[str, float]
    laser_power: Optional[float] = Field(default=None, ge=0)
    laser_type: Optional[str] = Field(default=DEFAULT_LASER, max_length=100)
    mass: Optional[float] = Field(default=None, gt=0, description="Rock mass in kg; defaults to 5000 kg")
    resistance: Optional[float] = Field(default=None, ge=0, le=100, description="Optional scanned resistance, percent")
    instability: Optional[float] = Field(default=None, ge=0, description="Optional scanned instability on the model's relative scale")

    @field_validator("composition", mode="before")
    @classmethod
    def check_composition(cls, value):
        if not isinstance(value, dict) or not value:
            raise ValueError("composition must be a non-empty object of ore names and percentages")
        if len(value) > 100:
            raise ValueError("composition contains too many ores")
        for name, pct in value.items():
            if not isinstance(name, str) or not name.strip() or len(name) > 100:
                raise ValueError("ore names must be non-empty strings of at most 100 characters")
            n = _check_number(pct)
            if n < 0 or n > 100 + TOLERANCE:
                raise ValueError("each percentage must be between 0 and 100")
        return value

    @field_validator("laser_power", "mass", "resistance", "instability", mode="before")
    @classmethod
    def check_numbers(cls, value):
        if value is None:
            return None
        return _check_number(value)


@router.post("/advice")
def advice(body: AdviceRequest):
    requested_laser = body.laser_type if body.laser_type is not None else DEFAULT_LASER
    laser_name = _LASER_LOOKUP.get(_laser_key(requested_laser))
    if laser_name is None:
        raise HTTPException(400, {
            "message": "unknown laser_type",
            "supported": list(LASERS),
        })
    laser = LASERS[laser_name]
    available = float(body.laser_power) if body.laser_power is not None else float(laser["power"])

    combined: dict[str, float] = {}
    for raw_name, pct in body.composition.items():
        key = normalize(raw_name)
        name = _ORES.get(key, raw_name.strip())
        combined[name] = combined.get(name, 0.0) + pct

    total = sum(combined.values())
    if total <= 0:
        raise HTTPException(400, "composition must contain a positive percentage")
    if total > 100 + TOLERANCE:
        raise HTTPException(400, "composition percentages sum to %.2f; the maximum is 100" % total)

    remainder = max(0.0, 100.0 - total)
    if remainder > 0:
        combined["Inert Materials"] = combined.get("Inert Materials", 0.0) + remainder
    weight = sum(combined.values())

    breakdown = []
    warnings = []
    unknown = []
    resistance = 0.0
    instability = 0.0
    for name, pct in combined.items():
        values = ORE_DATA.get(name)
        known = values is not None
        ore_resistance, ore_instability = values if values is not None else UNKNOWN_ORE
        if not known and pct > 0:
            unknown.append(name)
        fraction = pct / weight
        resistance += fraction * ore_resistance
        instability += fraction * ore_instability
        breakdown.append({
            "ore": name,
            "percent": round(fraction * 100, 3),
            "resistance": ore_resistance,
            "instability": ore_instability,
            "known": known,
        })

    if body.resistance is not None:
        resistance = body.resistance
    if body.instability is not None:
        instability = body.instability
    if unknown:
        warnings.append("Unknown ores use assumed resistance 30% and instability 30: " + ", ".join(unknown))
    if remainder > 0:
        warnings.append("The unspecified %.2f%% of the composition was treated as inert material." % remainder)

    mass = float(body.mass) if body.mass is not None else DEFAULT_MASS
    effective_resistance = min(100.0, max(0.0, resistance * (1.0 + float(laser["resistance_modifier"]))))

    needed = None
    percent = None
    can_crack = False
    if effective_resistance < 100:
        needed = BASE_POWER * (mass / DEFAULT_MASS) / (1.0 - effective_resistance / 100.0)
        if not math.isfinite(needed):
            raise HTTPException(400, "calculated power is too large")
        if available > 0:
            percent = needed / available * 100.0
            can_crack = needed <= available
            if not math.isfinite(percent):
                percent = None

    if instability > 30:
        risk = "high"
    elif instability > 15:
        risk = "medium"
    else:
        risk = "low"

    if not can_crack:
        warnings.append("This laser is estimated to be too weak for this rock; use a stronger laser, combine lasers, or attach a fracture gadget.")
    if risk == "high":
        warnings.append("High instability: increase power gradually and watch the charge meter; consider a stabilizing module.")
    elif can_crack and percent is not None and percent > 90:
        warnings.append("Close to the laser's limit; allow for some variation in the actual rock.")
    if combined.get("Quantanium", 0) > 0:
        warnings.append("Quantanium is volatile; refine or transfer it promptly after extraction.")

    recommended = None
    if percent is not None:
        recommended = round(min(100.0, percent), 1)
    elif available == 0:
        recommended = None

    return {
        "estimate": True,
        "can_crack": can_crack,
        "power_percent": round(percent, 1) if percent is not None else None,
        "needed_power": round(needed, 1) if needed is not None else None,
        "recommended_power_percent": recommended,
        "laser_type": laser_name,
        "laser_power": available,
        "laser_power_source": "request" if body.laser_power is not None else "laser preset",
        "mass": mass,
        "mass_assumed": body.mass is None,
        "resistance": round(resistance, 2),
        "effective_resistance": round(effective_resistance, 2),
        "instability": round(instability, 2),
        "risk": risk,
        "breakdown": breakdown,
        "unknown_ores": unknown,
        "warnings": warnings,
        "laser_note": laser["note"],
        "note": "Estimate only. Based on heuristic ore and laser values; adjust to the in-game scan and charge meter.",
    }
