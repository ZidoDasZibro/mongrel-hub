"""Estimate refined mining yield using static average prices."""
from __future__ import annotations

import math
from typing import Dict

from fastapi import APIRouter, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, field_validator

from modules.prices import STATIC_AS_OF, STATIC_PRICES, normalize

class EstimateRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def custom(request):
            try:
                return await handler(request)
            except RequestValidationError as exc:
                # Invalid values such as NaN cannot always be serialized back to JSON.
                details = [
                    {"type": e.get("type"), "loc": [str(x) for x in e.get("loc", [])],
                     "msg": str(e.get("msg", "Invalid input"))}
                    for e in exc.errors()
                ]
                return JSONResponse(status_code=422, content={"detail": details})
        return custom


router = APIRouter(route_class=EstimateRoute)
TOLERANCE = 0.5

_LOOKUP = {normalize(name): name for name in STATIC_PRICES}
_LOOKUP["pressurized ice"] = "Ice"


def _check_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("must be a number")
    try:
        number = float(value)
    except OverflowError:
        raise ValueError("must be a finite number")
    if not math.isfinite(number):
        raise ValueError("must be a finite number")
    return number


class EstimateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    composition: Dict[str, float]
    size_scu: float = Field(ge=0)

    @field_validator("composition", mode="before")
    @classmethod
    def check_composition(cls, value):
        if not isinstance(value, dict):
            raise ValueError("composition must be an object of ore names and percentages")
        if not value:
            raise ValueError("composition must contain at least one ore")
        if len(value) > 100:
            raise ValueError("composition contains too many ores")
        for name, pct in value.items():
            if not isinstance(name, str) or not name.strip():
                raise ValueError("ore names must not be empty")
            if len(name) > 100:
                raise ValueError("ore name is too long")
            n = _check_number(pct)
            if n < 0 or n > 100 + TOLERANCE:
                raise ValueError("each percentage must be between 0 and 100")
        return value

    @field_validator("size_scu", mode="before")
    @classmethod
    def check_size(cls, value):
        n = _check_number(value)
        if n < 0:
            raise ValueError("size_scu must not be negative")
        return n


@router.post("/estimate")
def estimate(body: EstimateRequest):
    combined: dict[str, float] = {}
    names: dict[str, str] = {}
    for raw_name, pct in body.composition.items():
        key = normalize(raw_name)
        names.setdefault(key, _LOOKUP.get(key, raw_name.strip()))
        combined[key] = combined.get(key, 0.0) + pct

    total_percent = sum(combined.values())
    if total_percent > 100 + TOLERANCE:
        raise HTTPException(400, "composition percentages sum to %.2f; the maximum is 100" % total_percent)

    breakdown = []
    unknown = []
    total = 0.0
    for key, pct in combined.items():
        name = names[key]
        known = key in _LOOKUP
        price = STATIC_PRICES[name] if known else 0
        scu = body.size_scu * pct / 100.0
        value = scu * price
        total += value
        if not known:
            unknown.append(name)
        breakdown.append({
            "ore": name,
            "percent": round(pct, 4),
            "scu": round(scu, 4),
            "price_per_scu": price,
            "value": round(value, 2),
            "known": known,
        })

    if not math.isfinite(total):
        raise HTTPException(400, "estimated value is too large")

    warnings = []
    if unknown:
        warnings.append("Unknown ores are excluded from the estimated value: " + ", ".join(unknown))
    return {
        "estimated_auec": round(total, 2),
        "currency": "aUEC",
        "size_scu": body.size_scu,
        "total_percent": round(total_percent, 4),
        "price_source": "static",
        "prices_as_of": STATIC_AS_OF,
        "breakdown": breakdown,
        "unknown_ores": unknown,
        "warnings": warnings,
        "note": "Estimate assumes fully refined material, before refining costs and losses.",
    }
