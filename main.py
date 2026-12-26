from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse
import uvicorn
import os
from modules import telemetry, fleet, map_module, mining, org, inventory, config, live_map, systems

app = FastAPI(title="Mongrel Hub", version="1.15.0")

# Register modules (add new ones here without touching existing code)
app.include_router(telemetry.router, prefix="/api/telemetry", tags=["telemetry"])
app.include_router(fleet.router, prefix="/api/fleet", tags=["fleet"])
app.include_router(map_module.router, prefix="/api/map", tags=["map"])
app.include_router(mining.router, prefix="/api/mining", tags=["mining"])
app.include_router(org.router, prefix="/api/org", tags=["org"])
app.include_router(inventory.router, prefix="/api/inventory", tags=["inventory"])
app.include_router(config.router, prefix="/api/config", tags=["config"])
app.include_router(live_map.router, prefix="/api/live-map", tags=["live-map"])
app.include_router(systems.router, prefix="/api/systems", tags=["systems"])

app.mount("/static", StaticFiles(directory="static"), name="static")

@app.get("/", response_class=HTMLResponse)
async def root():
    with open("static/index.html", encoding="utf-8") as f:
        return f.read()

@app.get("/mfd", response_class=HTMLResponse)
async def mfd_view():
    """Compact MFD-style view optimized for tablets, Stream Deck-like grids, second screens."""
    with open("static/mfd.html", encoding="utf-8") as f:
        return f.read()

@app.get("/deck", response_class=HTMLResponse)
async def deck_view():
    """Stream Deck / OpenDeck / small-screen optimized grid."""
    with open("static/deck.html", encoding="utf-8") as f:
        return f.read()

@app.get("/starmap", response_class=HTMLResponse)
async def starmap_view():
    """3D starmap for second screen / device. Starts in user's system, switchable."""
    with open("static/starmap.html", encoding="utf-8") as f:
        return f.read()

@app.get("/overlay", response_class=HTMLResponse)
async def overlay_view():
    """Configurable modular overlay. Choose panels, position, or disable entirely."""
    with open("static/overlay.html", encoding="utf-8") as f:
        return f.read()

@app.get("/api/status")
async def status(request: Request):
    host = request.client.host if request.client else "unknown"
    return {
        "app": "Mongrel Hub",
        "version": "1.15.0",
        "modules": ["telemetry", "fleet", "map", "mining", "org", "inventory", "config", "live-map", "systems"],
        "discord_server": "1246275219866517615",
        "platform": "cross-platform (Windows + Linux)",
        "lan_accessible": True,
        "client_ip": host,
        "note": "Open http://<this-machine-ip>:8000 from any device. /mfd /deck /starmap /overlay for specialized views."
    }

if __name__ == "__main__":
    reload = os.getenv("MONGREL_RELOAD", "0") == "1"
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=reload)
