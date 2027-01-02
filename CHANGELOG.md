# Changelog

## 1.18.0 (2027-01-02)

Second-screen mode is now part of every release.

### Changes
- **Second screen mode:** A laptop or second PC can show and control the Mongrel Hub on the PC that runs Star Citizen. The new launcher never starts this device's own backend and stops it when the hub is on another computer. The hub address comes from the saved setting, the last address that worked, or mongrel-hub.local.
- **Linux:** mongrel-hub-second-screen.sh and the optional shortcut "Mongrel Hub – Second Screen (PC)", installed with python3 install.py --second-screen --hub http://<PC-IP>. Right-click actions open the compact MFD, 3D starmap and deck controls in the browser.
- **Windows:** launcher.py --second-screen or Install Mongrel Hub.bat --second-screen. Install Mongrel Hub.bat --install-second-screen adds the "Mongrel Hub - Second Screen (PC)" shortcuts to the Desktop and Start Menu.
- **Flutter:** The login screen has "Second screen / connect to another hub", which opens the hub connection dialog. Second-screen windows keep their own hub address, separate from local use.
- **Version check:** When connecting, second-screen mode compares its own version with the hub's /api/health version and shows "Update available" or "Version mismatch" when they differ. The launcher and second-screen files read the version from main.py.
- **Release checks:** The PR smoke check fails if second-screen files are missing from the Linux or Windows package layout, or if versions differ between main.py, pubspec.yaml, the changelog and the launchers. scripts/package_linux_release.sh builds the Linux tarball and checks its contents.

## 1.17.1 (2027-01-02)

### Changes
- **Discord login from other devices:** When a hub uses its own Discord credentials with a loopback redirect, logins started from another device on the LAN (second-screen laptop, tablet, phone) now go through Mongrel Hub Central and return to the hub's LAN address. Logins on the hub's own PC are unchanged. Applies to the web dashboard and the Flutter app. Membership in the Mongrel Horde Discord server is still required.
- **Docs:** Added second-screen instructions for laptops and second PCs.

## 1.17.0 (2027-01-01)

Members-only central Discord login and unified Windows installer with the desktop app bundled.

### Changes
- **Central Discord login (members only):** Discord login now routes through Mongrel Hub Central (`https://mongrel-hub-central.fly.dev`) with no local Discord app setup required. Only members of the Mongrel Horde Discord server are allowed; non-members are rejected in both central and local-credential modes. Works across any local port and LAN devices (phones/tablets).
- **Clearer login UI:** Both the web dashboard and Flutter login screen now show clear states for logging in, non-member rejection, and central server unreachable, and Flutter no longer opens the browser when login is unavailable.
- **Unified Windows download & installer:** Windows releases now ship a single `mongrel-hub-v1.17.0-windows.zip` containing both the backend and the Flutter desktop app (`flutter-windows/`). `Install Mongrel Hub.bat` registers the desktop app and creates both Desktop and Start Menu shortcuts that launch through `launcher.py`.

## 1.16.1 (2026-12-30)

Codebase polish round ahead of org-member testing (no user-visible behavior changes).

### Changes
- **Router prefixes & CI guard:** Mounted `mining_advice` on `/api/mining-advice` and `starter_layouts` on `/api/starter-layouts` while keeping all `/api/mining/*` and `/api/layout/*` paths permanently; added a CI duplicate-route check covering all 149 endpoints.
- **Exception logging:** Logged previously swallowed failures in `modules/lookup.py` (warning + optional `unavailable` list) and `modules/live_map.py` (rate-limited warnings for central/push/key errors, debug for local fallbacks).
- **Single version source:** Unified backend `VERSION` across FastAPI, `/api/health`, and `/api/status`; web header now reads `/api/health`; added a Flutter test enforcing `appVersion` / `pubspec.yaml` sync.
- **Startup logger & late-import docs:** Replaced `main.py` startup prints with a `mongrel_hub.startup` logger (quietable via `MONGREL_QUIET=1` or `MONGREL_LOG_LEVEL`) and documented late-import sites across backend modules.
- **Flutter polish:** Added shared `HubApiResult<T>` / `HubApiError` backing `HubApi` calls and extracted `TacticalMapPainter` and reusable blueprint UI primitives (`BlueprintDisclosure`, etc.) into `flutter-app/lib/widgets/`.
- **Static web split:** Split `static/app.js` into four sequential classic panel scripts (`app.js`, `app-mining.js`, `app-org.js`, `app-groups.js`) with cache-busting and CI smoke checks.


## 1.16.0 (2026-12-30)

First stabilization release ready for org-member testing.

### Highlights
- **Local hub auto-discovery (Flutter):** Desktop builds automatically probe `127.0.0.1` on ports `80` and `8000–8005` via `/api/health` on first launch, and the Hub Connection dialog adds an **Auto-detect** button.
- **Version visibility:** Both the web dashboard and Flutter app now display the running version (`v1.16.0`) for easier bug reports.
- **Desktop launchers:** Linux and Windows launchers now open the Flutter app cleanly instead of spawning duplicate backend instances.
- **Web & Flutter parity:** Lookup panel with live prices, jump path & nearest-snare marker on the live map, web groups/beacons/mode indicator, terrain warnings, deck specials, and clear Discord login hints for Ranks/Ops.
- **Security hardening:** Escaped remaining HTML outputs on the dashboard, strengthened VerseMFD `import-url` SSRF protection (IPv4/IPv6/link-local/DNS checks + redirect re-check + 1 MB cap), added 24h TTL and pruning for `X-Mongrel-Token` sessions, sanitized `POST /api/config/`, and capped upload sizes.
- **Stability:** Atomic JSON file writes across backend modules, fixed duplicate `#refinery-list` / `loadRefinery()` collision between Refinery Comparison and Active Refinery Jobs, and added graceful telemetry shutdown.
