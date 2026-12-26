"""
Approximate Star Citizen system coordinates for the 3D starmap.
Positions are relative (not exact game units) but consistent for visualization
and snare-line calculations. Expand with real game-file data later.
"""

SYSTEMS = {
    "stanton": {
        "name": "Stanton",
        "bodies": [
            {"id": "hurston", "name": "Hurston", "type": "planet", "pos": [0, 0, 0], "r": 12, "color": 0x8b5a2b},
            {"id": "arial", "name": "Arial", "type": "moon", "pos": [35, 4, 8], "r": 4, "color": 0x4a90a4},
            {"id": "aberdeen", "name": "Aberdeen", "type": "moon", "pos": [-28, -6, 12], "r": 3.5, "color": 0x6b4c3b},
            {"id": "magda", "name": "Magda", "type": "moon", "pos": [12, 18, -20], "r": 3, "color": 0x3d5a3d},
            {"id": "ita", "name": "Ita", "type": "moon", "pos": [-8, -12, -18], "r": 2.8, "color": 0x5a4a3a},
            {"id": "arccorp", "name": "ArcCorp", "type": "planet", "pos": [75, 2, 35], "r": 10, "color": 0x2a4a6a},
            {"id": "lyria", "name": "Lyria", "type": "moon", "pos": [92, 8, 48], "r": 2.5, "color": 0x4a3a2a},
            {"id": "wala", "name": "Wala", "type": "moon", "pos": [65, -4, 55], "r": 2.2, "color": 0x3a4a5a},
            {"id": "microtech", "name": "microTech", "type": "planet", "pos": [-55, 12, -38], "r": 9.5, "color": 0xd0e0f0},
            {"id": "calliope", "name": "Calliope", "type": "moon", "pos": [-72, 22, -48], "r": 2.2, "color": 0xa0b0c0},
            {"id": "clio", "name": "Clio", "type": "moon", "pos": [-48, 4, -55], "r": 1.8, "color": 0x8090a0},
            {"id": "euterpe", "name": "Euterpe", "type": "moon", "pos": [-65, -8, -28], "r": 2, "color": 0x90a0b0},
            {"id": "crusader", "name": "Crusader", "type": "planet", "pos": [18, -25, 68], "r": 11, "color": 0x3a5a7a},
            {"id": "cellin", "name": "Cellin", "type": "moon", "pos": [32, -18, 82], "r": 2.3, "color": 0x4a3a2a},
            {"id": "daymar", "name": "Daymar", "type": "moon", "pos": [8, -35, 78], "r": 2.6, "color": 0x5a4a3a},
            {"id": "yela", "name": "Yela", "type": "moon", "pos": [22, -22, 92], "r": 2.1, "color": 0x6a5a4a},
        ],
        "stations": [
            {"id": "port_olisar", "name": "Port Olisar", "pos": [20, -20, 72], "type": "station"},
            {"id": "everus", "name": "Everus Harbor", "pos": [5, 2, 2], "type": "station"},
            {"id": "baijini", "name": "Baijini Point", "pos": [78, 3, 38], "type": "station"},
            {"id": "port_tressler", "name": "Port Tressler", "pos": [-58, 14, -36], "type": "station"},
            {"id": "grimhex", "name": "Grim HEX", "pos": [25, -28, 95], "type": "station"},
        ],
        "jumps": [
            {"id": "stanton_pyro", "name": "Stanton → Pyro", "pos": [120, 0, 0], "target": "pyro"},
            {"id": "stanton_nyx", "name": "Stanton → Nyx", "pos": [-100, 10, -20], "target": "nyx"},
        ]
    },
    "pyro": {
        "name": "Pyro",
        "bodies": [
            {"id": "pyro1", "name": "Pyro I", "type": "planet", "pos": [0, 0, 0], "r": 8, "color": 0x8b3a2b},
            {"id": "bloom", "name": "Bloom", "type": "moon", "pos": [45, 8, 18], "r": 3, "color": 0x6a4a3a},
            {"id": "terminus", "name": "Terminus", "type": "moon", "pos": [-38, -4, 28], "r": 2.5, "color": 0x5a3a2a},
            {"id": "monox", "name": "Monox", "type": "planet", "pos": [60, -10, -30], "r": 5, "color": 0x4a2a2a},
        ],
        "stations": [
            {"id": "ruin", "name": "Ruin Station", "pos": [25, 15, -35], "type": "station"},
            {"id": "checkmate", "name": "Checkmate", "pos": [-20, 5, 40], "type": "station"},
        ],
        "jumps": [
            {"id": "pyro_stanton", "name": "Pyro → Stanton", "pos": [-80, 0, 0], "target": "stanton"},
        ]
    },
    "nyx": {
        "name": "Nyx",
        "bodies": [
            {"id": "nyx", "name": "Nyx", "type": "planet", "pos": [0, 0, 0], "r": 6, "color": 0x2a3a4a},
            {"id": "delamar", "name": "Delamar", "type": "moon", "pos": [38, 4, 12], "r": 3.5, "color": 0x4a5a6a},
        ],
        "stations": [
            {"id": "levski", "name": "Levski", "pos": [40, 5, 14], "type": "station"},
        ],
        "jumps": [
            {"id": "nyx_stanton", "name": "Nyx → Stanton", "pos": [70, 0, -10], "target": "stanton"},
        ]
    }
}

from fastapi import APIRouter
router = APIRouter()

def list_systems():
    return [{"id": k, "name": v["name"]} for k, v in SYSTEMS.items()]

@router.get("/")
async def systems_list():
    return {"list": list_systems(), "systems": SYSTEMS}
