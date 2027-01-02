# Mongrel Hub

**Modular all-in-one community hub for Mongrel Horde** (Star Citizen org).  
**Version 1.17.1**

Cross-platform (Windows + Linux) FastAPI backend, browser UI, and Flutter app (desktop and Android).  
Inspired by CrowsNest telemetry, VerseKit, and Spooner Systems.  
New modules can be added without breaking existing ones.

Central hub (separate service): https://github.com/ZidoDasZibro/mongrel-hub-central

> **Read-only toward the game.** Mongrel Hub never reads Star Citizen's memory and never modifies game files, the Wine prefix, or `user.cfg`. Telemetry comes from the game's official telemetry interface, and Blueprint Farmer reads `Game.log` without writing to it. The optional non-combat ship actions send ordinary key presses to the focused game window, the same way a keyboard would.

---

## Features

**Flight and telemetry**
- Real SC 5.0+ telemetry (gRPC via `sc-telemetry`): ship, speed, altitude, shields, fuel, position and more
- Live map of member positions, with a `?group=CODE` filter for OP groups, plus the snare calculator (local fallback when the central hub is down)
- 3D starmap (`/starmap`)
- 3D ship holograms for the full 254-ship catalog, with damage shown on the hub
- Mode detection (`/api/mode/current`): flight, FPS (on foot), turret, mining, or unknown
- Terrain warnings helper (`static/terrain-warnings.js`): loaded on the web dashboard (`/`) and wired to `mongrel:telemetry` to display `pull_up` and low-altitude warnings in the Flight tab
- Session recording: `POST /api/sessions/event` records an event (`type`, `detail`, `ship`) to `data/sessions.json` (last 500 events); `GET /api/sessions/recent?n=50` returns the latest events
- Deck API for small displays and deck devices: `/api/deck/values` (flat speed, altitude, heading, shields, fuel, qt_progress, on_foot, in_turret, mining, ship, status) and `/api/deck/mode`

**Mining and trade**
- Mining: RS lookup, break advice, hold / refinery, blueprint tracking
- Refinery comparison
- Mining yield estimate (`POST /api/mining/estimate`): estimated aUEC and a per-ore breakdown from a rock composition and size in SCU, using static average prices
- Mining laser advice (`POST /api/mining/advice`): estimates `can_crack`, `power_percent` and `needed_power` from the rock composition, laser power and laser type. The values are heuristic estimates
- Commodity prices (`GET /api/prices/prices`): live sell prices from UEX, cached for 1 hour, falling back to static averages when UEX is unreachable
- Hotkey OCR scanner for mining (Windows + Linux)

**Inventory**
- Manual inventory scanner: **Scan Assets** takes a single mobiGlas Assets capture (saved locally only); **Hover-Watch** collects Local Inventory item tooltips until you press Stop
- Inventory sharing (who has what) and wanted items; Local Inventory scans are pushed to the central hub only if you opt in with `share_inventory_to_central`

**Blueprint Farmer**
- Blueprint Farmer (`/blueprints/farmer`): mission sources, unlock and reputation checks, and the smartest path to a blueprint
- Guidance (`/api/blueprint-farmer/guidance`) for a chosen blueprint, optionally limited to one system

**Org and ops**
- Discord OAuth + role gates (member / officer / admin)
- Anonymous org fleet + `fleetview.json` import
- Ops calendar, org ranks, op codes
- **OP groups** with 5-character share codes (no 0/O/1/I/L): create, join, leave. Groups are stored on the central hub first, with a local backup in `data/groups.json` when central is unreachable
- **Party beacons** (medic, fuel, backup, danger, custom): short-lived shared markers. Beacons tagged with a group are shared through the central hub, with a local fallback in `data/beacons.json` when central is unreachable; ungrouped beacons stay local (`GET /api/beacons/list`)
- **OP codes** (`/api/ops/op-code`, `/api/ops/join-code`): central hub first, with a local backup in `data/op_codes.json` when central is unreachable

**Layouts**
- Dashboard panel layout (`/api/layout`)
- Per-ship panel layouts (`/api/layouts/ship/{ship_name}`): get, save, or clear a custom layout for each ship (stored in `data/ship_layouts.json`)
- Starter layouts for each ship (`GET /api/layout/starter?ship=`) with a fixed core order; see [Starter layouts](#starter-layouts)
- Fixed core button order on every ship and in Stream Deck / OpenDeck: **flight, shields, weapons, power, warnings, map**. The core never shifts.
- Special buttons sit after the core: Mantis (Quantum Snare + Quantum Dampen), Sabre Raven (EMP), Sabre Raven EX (Quantum Dampen)
- Ship roles: Golem is mining, Golem OX is light cargo
- `static/layout-fill.js`: `applyLayout(panels)` hides, shows and reorders panels and sets the grid so the visible panels fill the space (intentionally not auto-loaded on `/` until a layout-editor UI is added, so the tabbed dashboard stays intact)

**Ship actions**
- Non-combat ship actions (`/api/actions`): landing gear, lights, VTOL and all doors only. No combat actions are exposed. Actions are refused when telemetry is not connected or Star Citizen is not focused. Sending keys currently works on Linux only (through `/dev/uinput`)

**Devices and decks**
- Multi-device views: `/mfd`, `/deck`, `/overlay`
- Standalone display overlay (`overlay.py`)
- Pairing for a second device: `/api/pairing/url` and a PNG QR code at `/api/pairing/qr`
- Stream Deck / OpenDeck profiles in `profiles/`, plus `static/streamdeck-profile.json` (a list of hub actions such as telemetry refresh, scanner start/stop, blueprint sync and beacons)
- Mongrel Hub plugin for OpenDeck / Stream Deck (installed separately; not part of this repository)

**Other**
- Config UI (hub key, scanner region, webhook, overlay, voice)
- Streamer mode
- Updater status (`/api/updater`): reports update state; applying an update is refused while Star Citizen is running
- Flutter app in `flutter-app/` (Linux and Windows desktop, Android)

---

## Starter layouts

Every ship, including the default layout, starts with the same core panels in this order:

1. `flight`
2. `shields`
3. `weapons`
4. `power`
5. `warnings`
6. `map`

The core never changes order. Ship-specific panels and special buttons are appended after it:

| Ship type | Appended panels |
| --- | --- |
| Mining (Prospector, Golem, MOLE, and others) | `mining`, `yield`, `hold` |
| Salvage (Vulture, Reclaimer, and others) | `salvage`, `hold` |
| Cargo (Golem OX, Prowler Utility) | `hold` |

Special buttons, also appended after the core:

| Ship | Special buttons |
| --- | --- |
| Mantis | Quantum Snare (`qed_snare`), Quantum Dampen (`qed_dampen`) |
| Sabre Raven / Raven | EMP (`emp`) |
| Sabre Raven EX / Raven EX | Quantum Dampen (`qed_dampen`) |

These special buttons describe deck buttons only; they do not send input to the game.

- `GET /api/layout/starter?ship=Prospector`: starter layout for a ship
- `GET /api/layout/starter/core`: the fixed core only
- `static/deck-core.js`: the same fixed order for Stream Deck / OpenDeck (keys 0-5 are the core; extras start at key 6)
- `static/ship-specials.js`: labels for the ship-specific special buttons

`static/deck-core.js` and `static/ship-specials.js` are loaded on `/deck` (and `/deck` renders ship-specific special buttons via `MongrelShipSpecials`). `static/beacons-layout.js` remains an unloaded standalone helper library because `/` uses its own group-aware beacons panel in `static/app.js` (avoiding global `loadBeacons` collision). Save a custom panel layout per ship with `/api/layouts/ship/{ship_name}`.

## Install

Requires Python 3.10+.

### One-step installer (Windows)

1. Open the [Releases page](https://github.com/ZidoDasZibro/mongrel-hub/releases) and download the single Windows archive `mongrel-hub-v<version>-windows.zip` (for v1.17.1: [`mongrel-hub-v1.17.1-windows.zip`](https://github.com/ZidoDasZibro/mongrel-hub/releases/download/v1.17.1/mongrel-hub-v1.17.1-windows.zip)). It already includes both the backend and the Flutter desktop app (`flutter-windows/`).
2. Right-click the downloaded ZIP file and choose **Extract All**. Extract it to a writable folder, such as a folder in your user profile.
3. Open the extracted folder and double-click **Install Mongrel Hub.bat**.

`Install Mongrel Hub.bat` runs `install.py`, which hands over to `setup.py`.

The installer finds Python 3.10 or newer, or installs Python automatically if it is missing. It creates the virtual environment, installs all required components (from `requirements.txt`), and creates a **Mongrel Hub** shortcut on your Desktop (including a Desktop redirected to OneDrive) and in the Start menu.

Windows asks for administrator permission only to allow other devices on your local network through the firewall. If you decline, Mongrel Hub still works on this computer.

When installation finishes, Mongrel Hub starts in the background and opens **http://127.0.0.1** in the Flutter desktop app or your browser. If port 80 is unavailable, it uses port 8000 (or another available port). The final dialog shows the actual address and the address other devices on your network can use.

Later, double-click the **Mongrel Hub** Desktop shortcut. To repair an installation, close Mongrel Hub and double-click **Install Mongrel Hub.bat** again. Installation and startup details are saved in **data/windows-install.log**.

### Portable release archive (Linux — includes Flutter desktop app)

Open the [Releases page](https://github.com/ZidoDasZibro/mongrel-hub/releases) and download the Linux archive `mongrel-hub-v<version>-linux.tar.gz` (for v1.17.1: [`mongrel-hub-v1.17.1-linux.tar.gz`](https://github.com/ZidoDasZibro/mongrel-hub/releases/download/v1.17.1/mongrel-hub-v1.17.1-linux.tar.gz)), extract it (`tar xzf mongrel-hub-v1.17.1-linux.tar.gz`), `cd` into the extracted folder, and run:

```bash
./mongrel-hub.sh       # starts or reuses the background hub and opens the app (creates venv on first run)
./mongrel-hub-app.sh   # launches only the bundled Linux x64 Flutter desktop app
```

`mongrel-hub-app.sh` uses software rendering by default (`--gpu` opts into hardware OpenGL).

The desktop app finds the local hub on its own on first launch (it checks ports 80 and 8000-8005). If it does not connect, open **Hub Connection** in the app and press **Auto-detect**, or enter the hub address shown at startup.

### Windows Flutter desktop app

The Windows Flutter desktop app is bundled directly inside `mongrel-hub-v<version>-windows.zip` (in the `flutter-windows/` folder) and registered automatically when you run **Install Mongrel Hub.bat**. No separate download is needed. To build from source instead, see `flutter-app/README.md`.

On first launch the desktop app looks for the local hub automatically. If it does not connect, open **Hub Connection** and press **Auto-detect**.

Each release also includes `SHA256SUMS.txt` so you can verify downloads (`sha256sum -c SHA256SUMS.txt` on Linux, `Get-FileHash` in PowerShell on Windows).

### One-step installer (Linux, from git checkout)

```bash
git clone https://github.com/ZidoDasZibro/mongrel-hub.git
cd mongrel-hub
python3 install.py          # non-root: creates venv, installs all deps, creates launcher
./mongrel-hub.sh            # opens the hub (auto-falls back to port 8000-8005 if port 80 needs root)
```

What `python3 install.py` does without root:
- Creates `./venv` and installs every dependency from `requirements.txt` (including OCR/mining scanner packages and QR code support)
- Creates the application menu launcher (and Desktop shortcut if `~/Desktop` exists)
- Prints your local URL and LAN IP URL (for phones and tablets)
- Safe to re-run (idempotent; skips reinstalling dependencies when `requirements.txt` is unchanged; pass `--reinstall` to rebuild the venv)

**Optional login autostart (no root needed):**
```bash
python3 install.py --autostart
# or: ./mongrel-hub.sh --install-autostart
systemctl --user start mongrel-hub.service
```

**Optional port 80 + mDNS + firewall setup (requires root):**
If you want `http://<PC-IP>` without `:8000`, run the system helper or apply the one-line `setcap` command yourself:
```bash
python3 install.py --system          # installs Avahi/mDNS, opens ports 80 & 8000-8005, sets cap_net_bind_service
# Optional: add --set-hostname ONLY if you want to rename this PC to "mongrel-hub" (off by default)
```
Or just enable port 80 without changing anything else:
```bash
sudo setcap cap_net_bind_service=+ep "$(readlink -f venv/bin/python)"
```

### Opening Mongrel Hub

The **Mongrel Hub** launcher reuses a hub that is already running. Otherwise it starts the backend in the background and writes its log to **data/backend.log**. It then opens the Flutter desktop app if one is installed, or the web dashboard at the hub's actual address in your browser.

- Linux: the installer creates **Mongrel Hub** and a separate **Mongrel Hub Backend** menu entry. `./mongrel-hub.sh --backend` starts only the backend; `./mongrel-hub.sh --console` runs it in the terminal for debugging; `./mongrel-hub.sh --web` opens the browser version.
- Windows: the **Mongrel Hub** shortcut behaves the same way. For debugging, run `"Install Mongrel Hub.bat" --console`. To stop a background hub, end its **main.py** process in Task Manager on Windows, or with your system monitor on Linux. If Linux autostart is used, run `systemctl --user stop mongrel-hub.service`.
- Linux looks for the desktop app in `flutter-linux/`, `flutter-app/build/linux/x64/release/bundle/`, and the neighbouring `../mongrel-hub-flutter/` build. Windows looks in `flutter-windows/`, `flutter-app/build/windows/x64/runner/Release/`, and `../mongrel-hub-flutter/`. Set `MONGREL_HUB_APP` to use another executable, or save its location:
  - Linux: `python3 install.py --no-venv --app /path/to/mongrel_hub`
  - Windows: `venv\Scripts\python.exe launcher.py --configure-app C:\path\to\mongrel_hub.exe`
- A non-default port such as `--port 8010` is treated as a separate, dedicated instance, for testing. `MONGREL_HUB_DRY_RUN=1` shows what the launcher would do without starting anything.

Existing installations get the new behavior after updating; to recreate the Linux menu entries, run `python3 install.py --no-venv`.

### Manual install (if you prefer)

**Linux**
```bash
git clone https://github.com/ZidoDasZibro/mongrel-hub.git
cd mongrel-hub
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python main.py
```

**Windows**
```powershell
git clone https://github.com/ZidoDasZibro/mongrel-hub.git
cd mongrel-hub
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

Open **http://127.0.0.1** locally, or **http://mongrel-hub.local** from any device on the network after running the installer.

### Android (Flutter app)

The Flutter app in `flutter-app/` also builds for Android (`flutter build apk`). There is no Android APK on the Releases page yet, so build it from source.

- Install the APK on the phone or tablet and connect it to the same Wi-Fi network as the PC running Mongrel Hub.
- Use the PC's LAN IP address, for example `http://<PC-IP>` (or `http://<PC-IP>:8000` if the hub fell back to port 8000). Many Android devices cannot resolve `mongrel-hub.local`.
- To change the hub address, tap the **LIVE / OFFLINE** pill in the app header and enter the URL. The choice is remembered.

---

## Second device / QR pairing

Any phone, tablet or second PC on the same network can open the hub in a browser.

- `GET /api/pairing/url` returns `{"url": "http://mongrel-hub.local", "lan_url": "http://<PC-IP>"}`.
- `GET /api/pairing/qr` returns a PNG QR code for `http://mongrel-hub.local`. Add `?lan=true` to encode the LAN IP address instead, which is the better choice for Android devices.
- QR codes need the `qrcode` and Pillow packages (`qrcode[pil]` in `requirements.txt`). If they are missing, `/api/pairing/qr` returns 501 with an install hint.

Scan the QR code with the device camera, or type the URL into its browser.

To use a second Linux PC or laptop as a second screen, install the Linux release there and open the desktop app's hub connection dialog (the **LIVE / OFFLINE** pill), then enter the address of the PC that runs Star Citizen, for example `http://<PC-IP>` or `http://mongrel-hub.local`. The app then shows and controls that PC's live data. The compact MFD (`/mfd`), deck (`/deck`) and 3D starmap (`/starmap`) also open in any browser. The second device's own backend is not needed for this.

## Second screen mode

Second screen mode turns a laptop or second PC into a display and controller for the Mongrel Hub on the PC that runs Star Citizen. It ships in every Linux and Windows release and always has the same version as the rest of that release.

**What it does**

- Opens the Mongrel Hub desktop app connected to the hub on the other PC. The app shows the full dashboard (flight, map, mining, on foot, fleet, org and more).
- Never starts this device's own backend. If this device's backend is running and the hub is on another computer, second screen mode stops it, because it is not needed.
- Keeps its own hub address, separate from the normal "Mongrel Hub" launcher, so local use still opens this device's own hub.
- Compares its version with the other hub's version (`/api/health`). If they differ, it shows **Update available** (the other hub is newer) or **Version mismatch** (the other hub is older). The Flutter app shows the same notice on the login screen and above the dashboard.

**Hub address**

The address is chosen in this order:

1. `--hub URL` on the command line (also saved)
2. the saved address (`second-screen.json` in the Mongrel Hub config folder: `~/.config/mongrel-hub/` on Linux, `%APPDATA%\mongrel-hub\` on Windows)
3. the last address that worked
4. `http://mongrel-hub.local`

If none of these answers and a terminal is open, the launcher asks for the address. To save an address without opening anything: `./mongrel-hub-second-screen.sh --set-hub http://<PC-IP>` (Linux) or `python launcher.py --second-screen --set-hub http://<PC-IP>` (Windows).

**Linux**

Install the optional shortcut once, from the extracted release folder:

```bash
python3 install.py --second-screen --hub http://<PC-IP>
```

This adds **Mongrel Hub – Second Screen (PC)** to the application menu and the desktop. Right-click it to open the compact MFD, the 3D starmap or the deck controls of the other PC in the browser. From a terminal:

```bash
./mongrel-hub-second-screen.sh            # desktop app as second screen
./mongrel-hub-second-screen.sh mfd        # compact MFD in the browser
./mongrel-hub-second-screen.sh starmap    # 3D starmap in the browser
./mongrel-hub-second-screen.sh deck       # deck controls in the browser
./mongrel-hub-second-screen.sh dashboard  # web dashboard in the browser
```

**Windows**

Add the optional shortcuts once, from the extracted release folder:

```bat
"Install Mongrel Hub.bat" --install-second-screen http://<PC-IP>
```

This adds **Mongrel Hub - Second Screen (PC)** to the Desktop and the Start Menu. To start second screen mode directly:

```bat
"Install Mongrel Hub.bat" --second-screen
python launcher.py --second-screen mfd
```

**Flutter app**

On the login screen, **Second screen / connect to another hub** opens the hub connection dialog. Enter the other PC's address, test it and save. Inside the dashboard, the **LIVE / OFFLINE** pill opens the same dialog.

**Updating**

Install the new release over the old folder as usual. The second-screen launcher and shortcuts are part of the release, so they are updated together with the hub. The saved hub address is kept in the config folder.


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

## JumpGuide reference

JumpGuide (`modules/jumpguide.py`) is a read-only reference for mining signals, ores, and system tips.

- `GET /api/jumpguide/signals`: scan signatures for 26 ores and their cluster multiples, plus ROC gems, hand-mineable gems, and salvage panels. Ore and gem signals come from [SCUplift](https://scuplift.com/en/resources/radar) and [Jokers Gambit](https://jokersgambit.org/mining) for Star Citizen 5.0. Salvage signals are from 4.7 and have not been re-verified for 5.0.
- `GET /api/jumpguide/tips?system=Stanton`: tips for a system; use `Stanton`, `Pyro`, or `Nyx`.

All values are reference values and approximate; game patches can change scanner signals, so confirm finds with a detailed scan.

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

The central hub is a separate service that stores shared inventory, telemetry, wanted items, ops, snare lanes, OP groups and group beacons.  
Hosted at: https://mongrel-hub-central.fly.dev  
Repo: https://github.com/ZidoDasZibro/mongrel-hub-central

The client already points at the hosted hub. No manual URL entry is needed.

### What the hub provides

- Shared telemetry (member positions for the live map)
- Inventory scans (who has what, where)
- Wanted items
- Ops calendar
- Snare / interdiction lanes
- OP groups (5-character codes) shared between all clients
- Group beacons, and telemetry filtered by group

### Configure the client

The central hub URL is built in (`https://mongrel-hub-central.fly.dev`).  
To use a different central hub, set `central_hub` in the client preferences (`data/user_prefs.json`, editable in the Config tab under Connection) or set the `MONGREL_CENTRAL_HUB` environment variable before starting the hub. The preference takes priority over the environment variable.  
If the hub was started with `MONGREL_HUB_KEY`, set the matching key in the Config tab under Connection.

### Fallback

If the hub is unreachable, the client keeps working with local data:
- Live map shows your own position
- Local snare lanes still calculate
- Inventory and fleet stay local
- OP groups, group beacons, and OP codes use the local backup (`data/groups.json`, `data/beacons.json`, `data/op_codes.json`)

### Hosting the hub (summary)

The hub is currently hosted on Fly.io.  
Full instructions are in the central hub repo.

---

## Discord Auth

Discord login works out of the box through the hosted Mongrel Hub Central server (`https://mongrel-hub-central.fly.dev`) — org members do **not** need to create a Discord application or configure credentials.

- Access is restricted to members of the Mongrel Horde Discord server (`1246275219866517615`). Non-members are rejected automatically.
- Works on any local port (80 or 8000–8005) and from phones/tablets on your LAN.
- Discord OAuth secrets stay on the central server and access tokens are never forwarded to local hubs.
- You can also click **Continue without login** to use local-only features.
- If a hub has its own Discord credentials, Discord returns the browser to `127.0.0.1`. Logins started on another device over the LAN therefore use the central login automatically and return to the hub's LAN address, in both the web dashboard and the app.

*(Self-hosters who want fully local OAuth credentials can optionally set `DISCORD_CLIENT_ID`, `DISCORD_CLIENT_SECRET`, and `DISCORD_REDIRECT_URI` in the environment.)*

---

## Multi-device / LAN

The server binds to all network interfaces on port 80, or port 8000 if port 80 is unavailable. From any device on the same network (omit the port when using port 80):

- Full UI: `http://<host-ip>:8000`
- Compact MFD: `http://<host-ip>:8000/mfd`
- Deck grid: `http://<host-ip>:8000/deck`
- 3D starmap: `http://<host-ip>:8000/starmap`
- Blueprint Farmer: `http://<host-ip>:8000/blueprints/farmer`
- Overlay: `http://<host-ip>:8000/overlay`

Telemetry polling for custom devices: `/api/telemetry/latest` or `/api/deck/values`

---

## Profiles

- `profiles/streamdeck-mongrel-hub.json` — Windows Stream Deck. Core order is flight, shields, weapons, power, warnings, map on every ship. Specials sit after the core.
- `profiles/opendeck-mongrel-hub.json` — Linux OpenDeck. Same core order on every page. Specials sit after the core.
- `static/streamdeck-profile.json` — hub action list (telemetry, scanner, blueprints, beacons, map, overlay)

Import in the respective app. The core never shifts. Mantis adds Snare + Dampen, Sabre Raven adds EMP, Sabre Raven EX adds Dampen. Golem is mining; Golem OX is light cargo.

---

## Environment variables (client)

| Variable | Purpose |
|----------|---------|
| `SC_TELEMETRY_PASSPHRASE` | Game telemetry passphrase |
| `MONGREL_CENTRAL_HUB` | Override central hub URL (default: hosted Fly.io) |
| `MONGREL_HUB_KEY` | Optional hub write key |
| `MONGREL_MEMBER_ID` / `MONGREL_MEMBER_NAME` | Local identity |
| `MONGREL_DATA` | Data directory (default `data/`) |
| `MONGREL_PORT` | Port to listen on (default 80) |
| `MONGREL_HUB_APP` | Optional path to the Flutter desktop app opened by the launcher |
| `UEX_TOKEN` | Optional UEX API token for price lookups |
| `DISCORD_CLIENT_ID` / `DISCORD_CLIENT_SECRET` | Discord OAuth |
| `MONGREL_RELOAD` | `1` to enable uvicorn reload |

---

## Adding a module

1. Create `modules/yourmodule.py` with a FastAPI `APIRouter`
2. Import and `app.include_router(...)` in `main.py`
3. Add a tab in `static/index.html` + JS in `static/app.js`


---

## What's new in release v0.2.0

This GitHub release packages the client (application version 1.15.0) together with the Flutter desktop app.

- **Blueprint Farmer** (`/blueprints/farmer`): choose a blueprint, see which missions award it, whether those missions are unlocked or still need reputation, and the smartest path there, including estimated runs and alternative routes. Ownership and faction reputation can be edited in the page. Mission history and the live session tracker follow `Game.log`. Blueprint data comes from the public SCMDB mirror and is cached locally on first use.
- **254-ship 3D holograms**: the flight hologram matches the ship you are in, including variants such as the A1 Spirit, and shows damage on the hub. The catalog, aliases, and simplified meshes are downloaded into `data/ship-models/` when needed. That cache is not stored in git. To fill it ahead of time:

```bash
python scripts/precache_ship_models.py
```

- **Flutter desktop app**: a desktop client for the same hub. Source is in `flutter-app/`. The Linux release archive also includes a prebuilt Linux x64 bundle.

## Flutter desktop app

Start the Mongrel Hub backend first.

### Linux release archive

```bash
./mongrel-hub.sh
./mongrel-hub-app.sh
```

`mongrel-hub-app.sh` uses software rendering by default. Pass `--gpu` to use hardware OpenGL.

### From source

See `flutter-app/README.md`. On Windows, the **Build Windows Flutter** GitHub Actions workflow can produce `mongrel-hub-flutter-windows-x64.zip`. The Windows release ZIP includes the Flutter source and those build instructions; it does not include a prebuilt Windows executable.
