#!/usr/bin/env python3
"""
Mongrel Hub entry point.

On first launch (no venv), this script:
1. Creates a venv and installs dependencies
2. Runs elevated setup (mDNS, port 80, launcher) if needed
3. Re-launches itself with the venv python

After that, it starts the hub normally.
"""

import os
import sys
import subprocess
import platform
from pathlib import Path

ROOT = Path(__file__).parent.resolve()
VENV = ROOT / "venv"
MARKER = ROOT / "data" / ".setup_done"
IS_WINDOWS = platform.system() == "Windows"
VERSION = "1.16.0"

def venv_python():
    if IS_WINDOWS:
        return VENV / "Scripts" / "python.exe"
    return VENV / "bin" / "python"

def in_venv():
    return sys.prefix != sys.base_prefix or str(Path(sys.executable).resolve()).startswith(str(VENV.resolve()))

def bootstrap():
    """Create venv and install deps if needed. Returns True if we should re-exec."""
    if IS_WINDOWS:
        import setup
        setup.win_prepare_main()
        return False
    if in_venv() and VENV.exists():
        return False
    print("First launch: creating virtual environment...")
    subprocess.check_call([sys.executable, "-m", "venv", str(VENV)])
    pip = VENV / ("Scripts/pip.exe" if IS_WINDOWS else "bin/pip")
    py = venv_python()
    print("Installing dependencies...")
    subprocess.check_call([str(pip), "install", "-r", str(ROOT / "requirements.txt")])
    print("Re-launching with venv Python...")
    os.execv(str(py), [str(py), str(ROOT / "main.py")] + sys.argv[1:])
    return True

def ensure_setup():
    """Run first-launch setup on Windows; on Linux stay non-root and print optional tips."""
    if os.getenv("MONGREL_SKIP_SETUP", "").strip().lower() in ("1", "true", "yes"):
        return
    if MARKER.exists():
        return
    if IS_WINDOWS:
        import setup
        setup.ensure_setup()
    else:
        MARKER.parent.mkdir(parents=True, exist_ok=True)
        try:
            MARKER.write_text("done\n", encoding="utf-8")
        except OSError:
            pass
        print("First launch (Linux): starting without root. For optional port 80 / mDNS setup run 'python3 install.py --system', or './mongrel-hub.sh --install-autostart' for login autostart.")

def create_app():
    """Create and configure the FastAPI application without starting uvicorn."""
    # Now import and run the app
    from contextlib import asynccontextmanager
    from fastapi import FastAPI, Request
    from fastapi.staticfiles import StaticFiles
    from fastapi.responses import HTMLResponse
    from modules import telemetry, fleet, map_module, mining, org, inventory, config, live_map, systems, hologram, ops, refinery, extras, scanner_router

    @asynccontextmanager
    async def _lifespan(_app):
        yield
        await telemetry.shutdown()

    app = FastAPI(title="Mongrel Hub", version=VERSION, lifespan=_lifespan)

    app.include_router(telemetry.router, prefix="/api/telemetry", tags=["telemetry"])
    app.include_router(fleet.router, prefix="/api/fleet", tags=["fleet"])
    app.include_router(map_module.router, prefix="/api/map", tags=["map"])
    app.include_router(mining.router, prefix="/api/mining", tags=["mining"])
    app.include_router(org.router, prefix="/api/org", tags=["org"])
    app.include_router(inventory.router, prefix="/api/inventory", tags=["inventory"])
    app.include_router(config.router, prefix="/api/config", tags=["config"])
    app.include_router(live_map.router, prefix="/api/live-map", tags=["live-map"])
    app.include_router(systems.router, prefix="/api/systems", tags=["systems"])
    app.include_router(scanner_router.router, prefix="/api/scanner", tags=["scanner"])
    app.include_router(hologram.router, prefix="/hologram", tags=["hologram"])
    from modules import ship_models
    app.include_router(ship_models.router, prefix="/api/hologram", tags=["hologram"])
    app.include_router(ops.router, prefix="/api/ops", tags=["ops"])
    app.include_router(refinery.router, prefix="/api/refinery", tags=["refinery"])
    app.include_router(extras.router, prefix="/api/extras", tags=["extras"])
    from modules import blueprint_farmer
    app.include_router(blueprint_farmer.router, tags=["blueprint-farmer"])
    from modules import beacons, layout, updater
    app.include_router(beacons.router, prefix="/api/beacons", tags=["beacons"])
    from modules import starter_layouts, sessions, mining_advice
    # Keep original paths permanently for web, Flutter and OpenDeck.
    app.include_router(starter_layouts.router, prefix="/api/layout", tags=["layout"])
    app.include_router(starter_layouts.router, prefix="/api/starter-layouts", tags=["starter-layouts"])
    app.include_router(sessions.router, prefix="/api/sessions", tags=["sessions"])
    app.include_router(mining_advice.router, prefix="/api/mining", tags=["mining"])
    app.include_router(mining_advice.router, prefix="/api/mining-advice", tags=["mining-advice"])
    app.include_router(layout.router, prefix="/api/layout", tags=["layout"])
    app.include_router(updater.router, prefix="/api/updater", tags=["updater"])
    from modules import groups, mode_switch
    app.include_router(groups.router, prefix="/api/groups", tags=["groups"])
    app.include_router(mode_switch.router, prefix="/api/mode", tags=["mode"])
    from modules import ship_layouts, deck_api
    app.include_router(ship_layouts.router, prefix="/api/layouts", tags=["layouts"])
    app.include_router(deck_api.router, prefix="/api/deck", tags=["deck"])
    from modules import mining_yield, prices, actions, pairing
    app.include_router(mining_yield.router, prefix="/api/mining", tags=["mining"])
    app.include_router(mining_yield.router, prefix="/api/mining-yield", tags=["mining-yield"])
    app.include_router(prices.router, prefix="/api/prices", tags=["prices"])
    app.include_router(actions.router, prefix="/api/actions", tags=["actions"])
    app.include_router(pairing.router, prefix="/api/pairing", tags=["pairing"])
    from modules import jumpguide
    app.include_router(jumpguide.router, prefix="/api/jumpguide", tags=["jumpguide"])
    from modules import versemfd_adapter, lookup, versemfd_converter
    app.include_router(versemfd_adapter.router, prefix="/api/versemfd", tags=["versemfd"])
    app.include_router(versemfd_converter.router, prefix="/api/versemfd-convert", tags=["versemfd-convert"])
    app.include_router(lookup.router, prefix="/api/lookup", tags=["lookup"])
    # Keep the newer aliases alongside the original client routes.
    app.include_router(layout.router, prefix="/api/panel-layout", tags=["layout"])

    app.mount("/static", StaticFiles(directory="static"), name="static")

    @app.get("/", response_class=HTMLResponse)
    async def root():
        with open("static/index.html", encoding="utf-8") as f:
            return f.read()

    @app.get("/mfd", response_class=HTMLResponse)
    async def mfd_view():
        with open("static/mfd.html", encoding="utf-8") as f:
            return f.read()

    @app.get("/deck", response_class=HTMLResponse)
    async def deck_view():
        with open("static/deck.html", encoding="utf-8") as f:
            return f.read()

    @app.get("/starmap", response_class=HTMLResponse)
    async def starmap_view():
        with open("static/starmap.html", encoding="utf-8") as f:
            return f.read()

    @app.get("/overlay", response_class=HTMLResponse)
    async def overlay_view():
        with open("static/overlay.html", encoding="utf-8") as f:
            return f.read()

    @app.get("/api/health")
    async def health():
        return {"ok": True, "version": VERSION}

    @app.get("/api/status")
    async def status(request: Request):
        host = request.client.host if request.client else "unknown"
        return {
            "app": "Mongrel Hub",
            "version": VERSION,
            "modules": ["telemetry", "fleet", "map", "mining", "org", "inventory", "config", "live-map", "systems", "scanner", "hologram", "ship-models", "ops", "refinery", "extras", "blueprint-farmer", "beacons", "layout", "updater", "groups", "mode", "layouts", "deck", "deck-layout", "mining-yield", "prices", "actions", "pairing", "starter-layouts", "sessions", "mining-advice", "jumpguide", "versemfd", "lookup"],
            "discord_server": "1246275219866517615",
            "platform": "cross-platform (Windows + Linux)",
            "lan_accessible": True,
            "client_ip": host,
            "note": "Open http://mongrel-hub.local from any device on the network."
        }

    return app

if __name__ == "__main__":
    # Windows: report startup and import errors even when no console is attached.
    if IS_WINDOWS:
        try:
            import setup as _windows_setup
        except Exception as error:
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                None, "Mongrel Hub could not load setup.py. Extract the entire ZIP file and try again.\n\n" + str(error),
                "Mongrel Hub", 0x10 | 0x10000 | 0x40000)
            sys.exit(1)

        def _windows_excepthook(kind, value, tb):
            try:
                raise value.with_traceback(tb)
            except BaseException:
                _windows_setup.win_report_exception()

        sys.excepthook = _windows_excepthook

    # Bootstrap venv before any heavy imports
    if bootstrap():
        sys.exit(0)

    # System setup (mDNS, port 80, launcher)
    try:
        if not IS_WINDOWS:  # Windows bootstrap already completed setup.
            ensure_setup()
    except Exception as e:
        print(f"Setup check skipped: {e}")

    import uvicorn
    app = create_app()

    import argparse
    import socket as _socket

    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=int(os.getenv("MONGREL_PORT", "80")))
    parser.add_argument("--skip-setup", action="store_true", help="Skip first-launch setup checks")
    args = parser.parse_args()
    reload = os.getenv("MONGREL_RELOAD", "0") == "1"

    def _detect_lan_ip():
        s = _socket.socket(_socket.AF_INET, _socket.SOCK_DGRAM)
        try:
            s.connect(("192.0.2.1", 80))
            return s.getsockname()[0]
        except OSError:
            return None
        finally:
            s.close()

    def _probe_bind(port):
        """Return (ok, error_or_None). Pre-check because uvicorn exits instead of raising OSError."""
        s = _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM)
        try:
            s.setsockopt(_socket.SOL_SOCKET, _socket.SO_REUSEADDR, 1)
            s.bind(("0.0.0.0", port))
            return True, None
        except OSError as err:
            return False, err
        finally:
            s.close()

    def _pick_linux_port(requested):
        candidates = [requested] + [p for p in range(8000, 8006) if p != requested]
        first_err = None
        for idx, port in enumerate(candidates):
            ok, err = _probe_bind(port)
            if not ok and idx == 0:
                # Never fall back to another port when a Mongrel Hub is already running.
                # A free requested port stays usable, even if a separate test instance exists.
                import launcher
                existing = launcher.find_running(requested)
                if existing is not None:
                    print(f"Mongrel Hub is already running at {launcher.hub_url(existing)}. No second backend started.")
                    sys.exit(0)
            if ok:
                if idx > 0:
                    if isinstance(first_err, PermissionError) or getattr(first_err, "errno", None) == 13:
                        real_py = Path(sys.executable).resolve()
                        print(f"Port {requested} requires elevated privileges. Using port {port} instead.")
                        print(f"  To allow port 80 without root, run once: sudo setcap cap_net_bind_service=+ep {real_py}")
                    else:
                        print(f"Port {requested} is unavailable ({first_err}). Using port {port} instead.")
                return port
            if idx == 0:
                first_err = err
        print(f"Failed to bind any port ({candidates}): {first_err}")
        sys.exit(1)

    def start(port):
        if IS_WINDOWS:
            # Bind before serving: uvicorn itself exits on bind errors instead of raising OSError.
            try:
                _windows_setup.win_serve(app, port, reload=reload)
            except KeyboardInterrupt:
                pass
            except SystemExit as e:
                if e.code not in (None, 0):
                    _windows_setup.win_fail(f"Mongrel Hub stopped unexpectedly (exit code {e.code}).")
                raise
            except Exception:
                _windows_setup.win_report_exception()
                sys.exit(1)
            return
        actual_port = _pick_linux_port(port)
        if os.getenv("MONGREL_BACKGROUND") == "1":
            import launcher
            launcher.record_runtime(actual_port)
        suffix = "" if actual_port == 80 else f":{actual_port}"
        lan_ip = _detect_lan_ip()
        print(f"Mongrel Hub starting on http://0.0.0.0:{actual_port}")
        print(f"  Local URL:      http://127.0.0.1{suffix}")
        if lan_ip:
            print(f"  LAN URL:        http://{lan_ip}{suffix}  (recommended for Android/tablet)")
        print(f"  mDNS URL:       http://mongrel-hub.local{suffix}")
        uvicorn.run(app, host="0.0.0.0", port=actual_port, reload=reload, timeout_graceful_shutdown=5)

    start(args.port)
