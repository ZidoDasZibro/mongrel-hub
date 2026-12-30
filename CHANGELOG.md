# Changelog

## 1.16.0 (2026-12-30)

First stabilization release ready for org-member testing.

### Highlights
- **Local hub auto-discovery (Flutter):** Desktop builds automatically probe `127.0.0.1` on ports `80` and `8000–8005` via `/api/health` on first launch, and the Hub Connection dialog adds an **Auto-detect** button.
- **Version visibility:** Both the web dashboard and Flutter app now display the running version (`v1.16.0`) for easier bug reports.
- **Desktop launchers:** Linux and Windows launchers now open the Flutter app cleanly instead of spawning duplicate backend instances.
- **Web & Flutter parity:** Lookup panel with live prices, jump path & nearest-snare marker on the live map, web groups/beacons/mode indicator, terrain warnings, deck specials, and clear Discord login hints for Ranks/Ops.
- **Security hardening:** Escaped remaining HTML outputs on the dashboard, strengthened VerseMFD `import-url` SSRF protection (IPv4/IPv6/link-local/DNS checks + redirect re-check + 1 MB cap), added 24h TTL and pruning for `X-Mongrel-Token` sessions, sanitized `POST /api/config/`, and capped upload sizes.
- **Stability:** Atomic JSON file writes across backend modules, fixed duplicate `#refinery-list` / `loadRefinery()` collision between Refinery Comparison and Active Refinery Jobs, and added graceful telemetry shutdown.
