# Mongrel Hub

**Modular all-in-one community hub for Mongrel Horde** (Star Citizen org).

Cross-platform (Windows + Linux) FastAPI backend + modern web UI.
Inspired by CrowsNest telemetry, VerseKit toolkit features, and Spooner Systems visual style.
Designed so new modules can be added without breaking existing ones.

## Quick start

```bash
cd mongrel-hub
python -m venv venv
source venv/bin/activate   # or venv\Scripts\activate on Windows
pip install -r requirements.txt
python main.py
```

Open **http://127.0.0.1:8000**

## Features

- Real SC 5.0+ telemetry (gRPC via sc-telemetry)
- Mining RS lookup, break advice, hold/refinery, blueprint tracking
- Anonymous org fleet + fleetview.json import
- Live map + snare calculator (local fallback when central hub is down)
- Discord OAuth + role gates
- Inventory sharing (who has what)
- Multi-device: /mfd, /deck, /starmap, /overlay
- Standalone display overlay (overlay.py)
- Config UI

Central hub (separate): https://github.com/ZidoDasZibro/mongrel-hub-central
