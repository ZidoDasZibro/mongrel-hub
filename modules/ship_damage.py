"""Additional ship condition data from Star Citizen telemetry."""
import math


def _number(v):
    try:
        n = float(v)
        return n if math.isfinite(n) else None
    except (TypeError, ValueError):
        return None


def _pct(v):
    n = _number(v)
    return None if n is None else round(max(0.0, min(1.0, n)) * 100.0, 1)


def _state(v, prefix):
    if v is None:
        return None
    v = getattr(v, "value", v)
    v = str(v)
    return v[len(prefix):] if v.startswith(prefix) else v


ANNUNCIATORS = {
    "pwr": "Power",
    "wpn": "Weapons",
    "thr": "Thrusters",
    "shld": "Shields",
    "cool": "Cooling",
    "qdrv": "Quantum drive",
    "radr": "Radar",
    "prox": "Proximity",
    "hit": "Projectile hit",
    "misl": "Missile warning",
}
POWER = (
    "powerplants", "engines", "weapons", "coolers", "life_support",
    "gravity_generators", "sensors", "shield_generators", "shield_emitters",
)


def extract_damage(frame):
    vehicle = getattr(frame, "vehicle", None)
    state = getattr(vehicle, "state", None)
    if state is None:
        return None

    hull = _pct(getattr(state, "health", None))
    shields = getattr(state, "shields", None)
    faces = list(getattr(shields, "faces", None) or [])
    labels = {
        1: ["ALL"],
        2: ["FRONT", "REAR"],
        4: ["FRONT", "REAR", "LEFT", "RIGHT"],
    }.get(len(faces), ["FACE " + str(i + 1) for i in range(len(faces))])

    ann = getattr(state, "annunciators", None)
    annunciators = {}
    alerts = []
    if ann is not None:
        for key, label in ANNUNCIATORS.items():
            value = _state(getattr(ann, key, None), "ANNUNCIATOR_STATE_")
            severity = "unknown"
            if value == "NOMINAL":
                severity = "nominal"
            elif value == "OFF":
                severity = "off"
            elif value and value.startswith("MINOR"):
                severity = "caution"
            elif value and value.startswith("MAJOR"):
                severity = "critical"
            item = {
                "label": label,
                "state": value,
                "severity": severity,
                "flashing": bool(value and value.endswith("_FLASHING")),
                "kind": "alert" if key in ("prox", "hit", "misl") else "subsystem",
            }
            annunciators[key] = item
            if severity in ("caution", "critical"):
                alerts.append(dict(item, id=key))

    power = getattr(state, "power", None)
    power_data = {}
    if power is not None:
        for key in POWER:
            value = getattr(power, key, None)
            power_data[key] = None if value is None else bool(value)

    weapons_frame = getattr(frame, "weapons", None)
    weapons = []
    for w in getattr(weapons_frame, "weapons", None) or []:
        weapons.append({
            "name": getattr(w, "name", None),
            "is_powered": getattr(w, "is_powered", None),
            "ready_to_fire": getattr(w, "ready_to_fire", None),
            "contained_in_preset": getattr(w, "contained_in_preset", None),
        })

    flight = getattr(state, "flight", None)
    fs = getattr(flight, "state", None)
    ins = getattr(flight, "instruments", None)
    boost = getattr(ins, "boost", None)
    doors = getattr(state, "doors", None)
    result = {
        "hull": hull,
        # The 5.0 telemetry stream reports aggregate health, not individual hull parts.
        "per_part_available": False,
        "shield_level": _pct(getattr(shields, "level", None)),
        "shield_faces": [
            {"index": i, "direction": labels[i], "value": _pct(v)}
            for i, v in enumerate(faces)
        ],
        "annunciators": annunciators,
        "alerts": alerts,
        "power": power_data,
        "weapons": weapons,
    }
    if boost is not None:
        result["boost"] = {
            "engaged": getattr(boost, "engaged", None),
            "output": _pct(getattr(boost, "output", None)),
            "reserves": _pct(getattr(boost, "reserves", None)),
            "critical": getattr(boost, "critical", None),
        }
    if fs is not None:
        result["flight_state"] = {
            key: _state(getattr(fs, key, None), "VEHICLE_COMPONENT_DEPLOYMENT_STATE_")
            for key in ("gear", "vtol", "transformation")
        }
    if doors is not None:
        result["doors"] = {
            "open_state": _plain_string(getattr(doors, "open_state", None)),
            "lock_state": _plain_string(getattr(doors, "lock_state", None)),
        }
    return result


def _plain_string(v):
    if v is None:
        return None
    return str(getattr(v, "value", v))


def add_ship_details(frame, ship):
    state = frame.vehicle.state
    damage = extract_damage(frame)
    if damage is not None:
        ship["damage"] = damage
        if "boost" in damage:
            ship["boosting"] = bool(damage["boost"].get("engaged"))
    for key, attr in (
        ("class_name", "class_name"),
        ("display_name", "name"),
        ("manufacturer", "manufacturer"),
        ("vehicle_type", "type"),
    ):
        value = getattr(state, attr, None)
        if value is not None:
            ship[key] = _plain_string(value)
