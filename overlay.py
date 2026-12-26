#!/usr/bin/env python3
"""
Mongrel Hub — Standalone Display Overlay
Optional, display-only. Not part of the main web UI.

Polls the local Mongrel Hub for the latest telemetry snapshot and shows
a compact, always-on-top panel. Click-through is OS-dependent; this window
is meant to sit beside or over the game on a second screen.

Usage:
    python overlay.py                  # default http://127.0.0.1:8000
    python overlay.py --url http://192.168.1.10:8000
    python overlay.py --interval 2

Requires the main Mongrel Hub to be running. Exit with Esc or close the window.
"""

import argparse
import json
import sys
import threading
import time
from urllib.request import urlopen, Request
from urllib.error import URLError

try:
    import tkinter as tk
    from tkinter import font as tkfont
except ImportError:
    print("tkinter is required (usually included with Python on Windows/Linux).")
    sys.exit(1)


DEFAULT_URL = "http://127.0.0.1:8000"
POLL_INTERVAL = 1.5


class OverlayApp:
    def __init__(self, url: str, interval: float):
        self.url = url.rstrip("/")
        self.interval = interval
        self.running = True
        self.latest = {}

        self.root = tk.Tk()
        self.root.title("Mongrel Overlay")
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", 0.92)
        self.root.configure(bg="#0a0f1a")
        self.root.resizable(False, False)

        # Try to remove window decorations where supported
        try:
            self.root.overrideredirect(True)
        except Exception:
            pass

        self.root.bind("<Escape>", lambda e: self.quit())
        self.root.protocol("WM_DELETE_WINDOW", self.quit)

        self.frame = tk.Frame(self.root, bg="#0a0f1a", padx=10, pady=8)
        self.frame.pack()

        self.title_lbl = tk.Label(
            self.frame, text="MONGREL", bg="#0a0f1a", fg="#7dd3fc",
            font=("Consolas", 9, "bold")
        )
        self.title_lbl.pack(anchor="w")

        self.labels = {}
        fields = [
            ("ship", "Ship"),
            ("speed", "Speed"),
            ("hull", "Hull"),
            ("shields", "Shields"),
            ("health", "Health"),
            ("oxygen", "O₂"),
            ("system", "System"),
            ("status", "Status"),
        ]
        for key, label in fields:
            row = tk.Frame(self.frame, bg="#0a0f1a")
            row.pack(fill="x", pady=1)
            tk.Label(row, text=f"{label}:", bg="#0a0f1a", fg="#94a3b8",
                     font=("Consolas", 9), width=8, anchor="w").pack(side="left")
            val = tk.Label(row, text="—", bg="#0a0f1a", fg="#4ade80",
                           font=("Consolas", 9, "bold"), anchor="w")
            val.pack(side="left", fill="x")
            self.labels[key] = val

        self.status_lbl = tk.Label(
            self.frame, text="connecting…", bg="#0a0f1a", fg="#64748b",
            font=("Consolas", 8)
        )
        self.status_lbl.pack(anchor="w", pady=(4, 0))

        # Drag to move
        self._drag_data = {"x": 0, "y": 0}
        self.title_lbl.bind("<ButtonPress-1>", self._start_drag)
        self.title_lbl.bind("<B1-Motion>", self._do_drag)

        self.root.geometry("+40+40")
        threading.Thread(target=self._poll_loop, daemon=True).start()

    def _start_drag(self, event):
        self._drag_data["x"] = event.x
        self._drag_data["y"] = event.y

    def _do_drag(self, event):
        x = self.root.winfo_x() + (event.x - self._drag_data["x"])
        y = self.root.winfo_y() + (event.y - self._drag_data["y"])
        self.root.geometry(f"+{x}+{y}")

    def _poll_loop(self):
        while self.running:
            try:
                req = Request(f"{self.url}/api/telemetry/latest", headers={"Accept": "application/json"})
                with urlopen(req, timeout=3) as resp:
                    data = json.loads(resp.read().decode())
                self.latest = data
                self.root.after(0, self._update_ui)
            except Exception as e:
                err = type(e).__name__
                self.root.after(0, lambda: self.status_lbl.config(text=f"offline ({err})"))
            time.sleep(self.interval)

    def _update_ui(self):
        d = self.latest or {}
        ship = d.get("ship") or {}
        player = d.get("player") or {}

        def fmt(v, suffix=""):
            if v is None:
                return "—"
            if isinstance(v, float):
                return f"{v:.0f}{suffix}"
            return f"{v}{suffix}"

        self.labels["ship"].config(text=fmt(ship.get("name")))
        self.labels["speed"].config(text=fmt(ship.get("speed"), " m/s"))
        self.labels["hull"].config(text=fmt(ship.get("hull"), "%"))
        shields = " / ".join(
            fmt(ship.get(k)) for k in ("shield_front", "shield_rear", "shield_left", "shield_right")
        )
        self.labels["shields"].config(text=shields if any(x != "—" for x in shields.split(" / ")) else "—")
        self.labels["health"].config(text=fmt(player.get("health"), "%"))
        self.labels["oxygen"].config(text=fmt(player.get("oxygen"), "%"))
        self.labels["system"].config(text=fmt((d.get("location") or {}).get("system") or (d.get("location") or {}).get("jurisdiction")))
        self.labels["status"].config(text=d.get("status") or d.get("source") or "—")

        self.status_lbl.config(text="live" if d.get("status") in ("live", "real") or d.get("source") == "real" else "waiting")

    def quit(self, *_):
        self.running = False
        self.root.destroy()

    def run(self):
        self.root.mainloop()


def main():
    p = argparse.ArgumentParser(description="Mongrel Hub display-only overlay")
    p.add_argument("--url", default=DEFAULT_URL, help="Base URL of the running Mongrel Hub")
    p.add_argument("--interval", type=float, default=POLL_INTERVAL, help="Poll interval in seconds")
    args = p.parse_args()

    print(f"Mongrel Overlay — polling {args.url} every {args.interval}s")
    print("Drag the title to move. Esc to quit.")
    app = OverlayApp(args.url, args.interval)
    app.run()


if __name__ == "__main__":
    main()
