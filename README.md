# Mongrel Hub

**Modular all-in-one community hub for Mongrel Horde** (Star Citizen org).  
**Version 1.15.0**

Cross-platform (Windows + Linux) FastAPI backend + browser UI.  
Inspired by CrowsNest telemetry, VerseKit, and Spooner Systems.  
New modules can be added without breaking existing ones.

Central hub (separate service): https://github.com/ZidoDasZibro/mongrel-hub-central

---

## Features

- Real SC 5.0+ telemetry (gRPC via `sc-telemetry`)
- Mining: RS lookup, break advice, hold / refinery, blueprint tracking
- Hotkey OCR scanner for mining (Windows + Linux)
- Anonymous org fleet + `fleetview.json` import
- Live map + snare calculator (local fallback when central hub is down)
- 3D starmap (`/starmap`)
- Discord OAuth + role gates (member / officer / admin)
- Inventory sharing (who has what)
- Config UI (hub URL, key, scanner region, webhook, overlay, voice)
- Multi-device views: `/mfd`, `/deck`, `/overlay`
- Standalone display overlay (`overlay.py`)
- Stream Deck / OpenDeck profile skeletons in `profiles/`

---

## Install

Requires Python 3.10+.

### Linux

```bash
git clone https://github.com/ZidoDasZibro/mongrel-hub.git
cd mongrel-hub
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python main.py
```

Open **http://127.0.0.1:8000**

### Windows

```powershell
git clone https://github.com/ZidoDasZibro/mongrel-hub.git
cd mongrel-hub
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

Open **http://127.0.0.1:8000**

---

## Real Telemetry (Star Citizen 5.0+)

1. In game: **Options → Comms, FOIP, VR & Head Tracking**
2. Enable **Game Telemetry**
3. Copy the **Game Telemetry Passphrase**
4. Set it before starting the hub:

**Linux**
```bash
export SC_TELEMETRY_PASSPHRASE="your-passphrase-here"
python main.py
```

**Windows (PowerShell)**
```powershell
$env:SC_TELEMETRY_PASSPHRASE = "your-passphrase-here"
python main.py
```

If the game is not running or the passphrase is missing, the UI shows offline (no mock data).

---

## Mining Scanner (AUTO-READ parity)

Captures a screen region on a hotkey (default F8), OCRs the RS number / rock stats, and posts them to the hub.

### Linux

```bash
sudo apt install tesseract-ocr          # Debian/Ubuntu
# sudo dnf install tesseract            # Fedora
# sudo pacman -S tesseract              # Arch

source venv/bin/activate
pip install mss pillow pytesseract pynput
python mining_scanner.py
```

### Windows

1. Install Tesseract: https://github.com/UB-Mannheim/tesseract/wiki  
   Add the install folder to your PATH (or set `TESSDATA_PREFIX`).
2. In the venv:
```powershell
pip install mss pillow pytesseract pynput
python mining_scanner.py
```

Tune the region in the Config UI or with env vars:

```bash
# Linux
export SCAN_LEFT=800 SCAN_TOP=250 SCAN_WIDTH=600 SCAN_HEIGHT=250
export MINING_HOTKEY=f9

# Windows (PowerShell)
$env:SCAN_LEFT = "800"
$env:SCAN_TOP = "250"
$env:SCAN_WIDTH = "600"
$env:SCAN_HEIGHT = "250"
$env:MINING_HOTKEY = "f9"
```

---

## Standalone Overlay

Display-only, always-on-top, transparent. Polls `/api/telemetry/latest`.

```bash
python overlay.py
```

Works on both Windows and Linux (requires a desktop session).  
Optional — the browser `/overlay` view is available either way.

---

## Connecting to the Central Hub

The central hub is a separate service that stores shared inventory, telemetry, wanted items, ops, and snare lanes.  
Repo: https://github.com/ZidoDasZibro/mongrel-hub-central

You do **not** need to update the client or the hub code when the hub is hosted. Point the client at the URL.

### What the hub provides

- Shared telemetry (member positions for the live map)
- Inventory scans (who has what, where)
- Wanted items
- Ops calendar
- Snare / interdiction lanes

### Configure the client

**Option A — Config UI (preferred)**  
1. Log in via Discord.  
2. Open the **Config** tab.  
3. Set **Central hub URL** (example: `http://192.168.1.10:8001` or a public host).  
4. Set **Hub key** if the hub was started with `MONGREL_HUB_KEY`.  
5. Save. The client picks it up without a restart.

**Option B — Environment**

**Linux**
```bash
export MONGREL_CENTRAL_HUB="http://your-hub-host:8001"
export MONGREL_HUB_KEY="optional-shared-key"
python main.py
```

**Windows (PowerShell)**
```powershell
$env:MONGREL_CENTRAL_HUB = "http://your-hub-host:8001"
$env:MONGREL_HUB_KEY = "optional-shared-key"
python main.py
```

### Fallback

If the hub is unreachable or not configured, the client keeps working with local data:
- Live map shows your own position
- Local snare lanes still calculate
- Inventory and fleet stay local

### Hosting the hub (summary)

Full instructions are in the central hub repo. Short version:

**Linux**
```bash
git clone https://github.com/ZidoDasZibro/mongrel-hub-central.git
cd mongrel-hub-central
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
export MONGREL_HUB_KEY="your-shared-secret"   # optional
python main.py
```

**Windows**
```powershell
git clone https://github.com/ZidoDasZibro/mongrel-hub-central.git
cd mongrel-hub-central
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
$env:MONGREL_HUB_KEY = "your-shared-secret"   # optional
python main.py
```

Hub listens on `0.0.0.0:8001` by default.  
Then set that URL (and key, if used) in each client’s Config tab.

---

## Discord Auth

Set in the environment (or Config) before starting:

- `DISCORD_CLIENT_ID`
- `DISCORD_CLIENT_SECRET`
- `DISCORD_REDIRECT_URI` (e.g. `http://127.0.0.1:8000/api/org/callback`)

Create the application at https://discord.com/developers/applications.  
Roles are pulled from the Mongrel Horde server (`1246275219866517615`).

---

## Multi-device / LAN

The server binds to `0.0.0.0:8000`. From any device on the same network:

- Full UI: `http://<host-ip>:8000`
- Compact MFD: `http://<host-ip>:8000/mfd`
- Deck grid: `http://<host-ip>:8000/deck`
- 3D starmap: `http://<host-ip>:8000/starmap`
- Overlay: `http://<host-ip>:8000/overlay`

Telemetry polling for custom devices: `/api/telemetry/latest`

---

## Profiles

- `profiles/streamdeck-mongrel-hub.json` — Windows Stream Deck
- `profiles/opendeck-mongrel-hub.json` — Linux OpenDeck

Import in the respective app.

---

## Environment variables (client)

| Variable | Purpose |
|----------|---------|
| `SC_TELEMETRY_PASSPHRASE` | Game telemetry passphrase |
| `MONGREL_CENTRAL_HUB` | Central hub base URL |
| `MONGREL_HUB_KEY` | Optional hub write key |
| `MONGREL_MEMBER_ID` / `MONGREL_MEMBER_NAME` | Local identity |
| `MONGREL_DATA` | Data directory (default `data/`) |
| `DISCORD_CLIENT_ID` / `DISCORD_CLIENT_SECRET` | Discord OAuth |
| `MONGREL_RELOAD` | `1` to enable uvicorn reload |

---

## Adding a module

1. Create `modules/yourmodule.py` with a FastAPI `APIRouter`
2. Import and `app.include_router(...)` in `main.py`
3. Add a tab in `static/index.html` + JS in `static/app.js`
