"""
Mongrel Hub Inventory Scanner — standalone CLI.

Modes:
- watch   Passive Hover-Watch (default, no synthetic input). You hover items yourself.
- manual  Guided Enter-to-capture of the current tooltip.
- assets  Guided mobiGlas Assets page capture.
- auto    Opt-in Auto-Sweep. Requires typing YES at the TOS warning every session.
- log     Parse Game.log for blueprint and item events.

Capture stays on the monitor Star Citizen is running on.
"""

from __future__ import annotations

import json
import random
import sys
import time
from datetime import datetime
from pathlib import Path

from PIL import Image

try:
    from . import capture as cap
    from . import mapper
    from . import parser as scparse
    from . import sync
except ImportError:
    import capture as cap
    import mapper
    import parser as scparse
    import sync

try:
    import pyautogui
except Exception as exc:
    pyautogui = None
    PYAUTOGUI_ERROR = str(exc)
else:
    PYAUTOGUI_ERROR = None


ROOT = Path(__file__).resolve().parent


class InventoryScanner:
    def __init__(self, output_dir: str | None = None, data_dir: str | None = None,
                 prefs_path: str | None = None):
        self.output_dir = Path(output_dir) if output_dir else ROOT / "scans"
        self.data_dir = Path(data_dir) if data_dir else ROOT / "data"
        self.prefs_path = Path(prefs_path) if prefs_path else None
        self.last_sync_result = None
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.game_monitor = cap.get_game_monitor()
        self.region = None
        self.last_capture_backend = None
        self.auto_confirmed = False
        self.session_items = []
        self._seen = set()

    def refresh_monitor(self):
        self.game_monitor = cap.get_game_monitor()
        return self.game_monitor

    def set_region_frac(self, frac, label):
        self.refresh_monitor()
        self.region = cap.region_from_frac(frac, self.game_monitor)
        mx, my, mw, mh, mon_label = self.game_monitor
        print(f"{label} on {mon_label} [{mw}x{mh} @ ({mx},{my})]: {self.region}")
        return self.region

    def set_assets_region(self):
        return self.set_region_frac(cap.ASSETS_FRAC, "Assets region (left item list, 5%-62% of game monitor width)")

    def set_inventory_region(self):
        return self.set_region_frac(cap.INVENTORY_FRAC, "Inventory region (right 50% of game monitor)")

    def set_tooltip_region(self):
        return self.set_region_frac(cap.TOOLTIP_FRAC, "Tooltip region (x 52-71%, y 23-92% of game monitor)")

    def set_pagination_region(self):
        return self.set_region_frac(cap.PAGINATION_FRAC, "Pagination region (x 72-96%, y 82-92% of game monitor)")

    def capture_frac(self, frac):
        self.refresh_monitor()
        region = cap.region_from_frac(frac, self.game_monitor)
        img, backend = cap.capture_region(region)
        self.last_capture_backend = backend
        self.region = region
        return img

    def confirm_auto_warning(self) -> bool:
        """Must be called and return True before any auto mouse movement."""
        print("\n" + "=" * 60)
        print("WARNING: AUTOMATIC SCANNING")
        print("Moving the mouse automatically over inventory tiles is")
        print("technically against Star Citizen Terms of Service.")
        print("This can be detected. Use at your own risk.")
        print("Manual mode and watch mode are safer alternatives.")
        print("=" * 60)
        resp = input("Type YES to confirm you understand and want to continue: ")
        self.auto_confirmed = resp.strip().upper() == "YES"
        return self.auto_confirmed

    def _remember(self, item: dict) -> bool:
        fp = scparse.item_fingerprint(item)
        if not fp or fp in self._seen:
            return False
        self._seen.add(fp)
        self.session_items.append(item)
        return True

    def _print_item(self, item: dict):
        bits = [item.get("name") or "?"]
        if item.get("quality") is not None:
            bits.append(f"Q{item['quality']}")
        if item.get("scu") is not None:
            bits.append(f"{item['scu']} SCU")
        if item.get("volume_uscu") is not None:
            bits.append(f"{item['volume_uscu']} uSCU")
        if item.get("is_crafted"):
            bits.append("crafted")
        print("  + " + " | ".join(bits))
        for key, value in (item.get("crafted_stats") or {}).items():
            print(f"      {key}: {value}")

    def read_tooltip_image(self, img) -> dict:
        text = scparse.ocr_tooltip(img)
        return scparse.parse_tooltip(text)

    def capture_tooltip(self):
        img = self.capture_frac(cap.TOOLTIP_FRAC)
        if img is None:
            return None, None
        return img, self.read_tooltip_image(img)

    def scan_inventory_manual(self):
        print("\n=== Inventory Manual Scan ===")
        print("1. Open local inventory")
        print("2. Hover your mouse over an item so the tooltip appears")
        print("3. Press Enter here to capture the tooltip")
        print("4. Type DONE when finished")
        self.session_items = []
        self._seen = set()
        while True:
            cmd = input("Hover then Enter (or DONE): ").strip()
            if cmd.upper() == "DONE":
                break
            img, item = self.capture_tooltip()
            if img is None:
                print("  Capture returned blank/empty frame.")
                continue
            if item and scparse.tooltip_is_useful(item):
                if self._remember(item):
                    self._print_item(item)
                else:
                    print(f"  Duplicate skipped: {item.get('name')}")
            else:
                print("  No tooltip recognized.")
        self._save("inventory_manual", self.session_items)
        return self.session_items

    def scan_assets_manual(self):
        print("\n=== Assets Manual Scan ===")
        print("1. Open mobiGlas -> Assets")
        print("2. Position the list so items are visible")
        print("3. Press Enter here after each page is ready (scroll yourself)")
        print("4. Type DONE when finished")
        pages = []
        while True:
            cmd = input("Press Enter to capture current page, or DONE: ").strip()
            if cmd.upper() == "DONE":
                break
            img = self.capture_frac(cap.ASSETS_FRAC)
            if img is None:
                print("Capture returned blank/empty frame.")
                continue
            parsed = scparse.parse_assets(scparse.ocr_assets(img))
            pages.append(parsed)
            names = ", ".join(f"{it['name']} x{it['count']}" for it in parsed["items"])
            print(f"  {parsed.get('location') or 'location?'}: {names or '(no items)'}")
        merged = scparse.merge_assets(pages)
        merged["pages"] = len(pages)
        self._save("assets_manual", merged)
        return merged

    def _frame_signature(self, img):
        small = img.convert("L").resize((32, 32), Image.Resampling.BILINEAR)
        return list(small.getdata())

    @staticmethod
    def _signature_delta(a, b) -> float:
        if not a or not b or len(a) != len(b):
            return 999.0
        return sum(abs(x - y) for x, y in zip(a, b)) / len(a)

    def scan_watch(self):
        """Passive hover watch. Never moves the mouse."""
        interval = 0.8 if cap.is_wayland() else 0.3
        print("\n=== Passive Hover-Watch ===")
        print("No synthetic input. Hover items yourself, scroll, and change pages.")
        print(f"Watching the tooltip zone every {interval:.1f}s. Press Ctrl+C to stop and save.")
        self.session_items = []
        self._seen = set()
        prev_sig = None
        stable_sig = None
        stable_count = 0
        last_ocr_sig = None
        try:
            while True:
                img = self.capture_frac(cap.TOOLTIP_FRAC)
                if img is None:
                    time.sleep(interval)
                    continue
                sig = self._frame_signature(img)
                if prev_sig is not None and self._signature_delta(sig, prev_sig) < 4.0:
                    stable_count += 1
                    stable_sig = sig
                else:
                    stable_count = 0
                prev_sig = sig
                if stable_count >= 1 and (
                    last_ocr_sig is None or self._signature_delta(sig, last_ocr_sig) >= 4.0
                ):
                    # Stable for 2 consecutive frames (previous + current).
                    item = self.read_tooltip_image(img)
                    last_ocr_sig = sig
                    if scparse.tooltip_is_useful(item) and self._remember(item):
                        self._print_item(item)
                time.sleep(interval)
        except KeyboardInterrupt:
            print("\nStopped.")
        self._save("inventory_watch", self.session_items)
        return self.session_items

    def _cursor(self):
        return pyautogui.position()

    def _moved_away(self, expected, tolerance=28) -> bool:
        try:
            x, y = self._cursor()
        except Exception:
            return False
        return abs(x - expected[0]) > tolerance or abs(y - expected[1]) > tolerance

    def _human_move(self, x, y, abort_from=None):
        """Eased quadratic Bezier move with slight control-point jitter."""
        start = self._cursor()
        sx, sy = start
        if abort_from is not None and self._moved_away(abort_from):
            raise RuntimeError("aborted")
        mx = (sx + x) / 2 + random.uniform(-40, 40)
        my = (sy + y) / 2 + random.uniform(-30, 30)
        steps = random.randint(12, 22)
        duration = random.uniform(0.18, 0.42)
        for i in range(1, steps + 1):
            t = i / steps
            t = t * t * (3 - 2 * t)  # smoothstep easing
            bx = (1 - t) ** 2 * sx + 2 * (1 - t) * t * mx + t ** 2 * x
            by = (1 - t) ** 2 * sy + 2 * (1 - t) * t * my + t ** 2 * y
            pyautogui.moveTo(int(bx), int(by), duration=0)
            time.sleep(duration / steps)
        pyautogui.moveTo(int(x), int(y), duration=0)
        return (int(x), int(y))

    def _grid_points(self):
        self.refresh_monitor()
        mx, my, mw, mh, _ = self.game_monitor
        left = mx + mw * cap.AUTO_GRID_FRAC[0]
        top = my + mh * cap.AUTO_GRID_FRAC[1]
        width = mw * cap.AUTO_GRID_FRAC[2]
        height = mh * cap.AUTO_GRID_FRAC[3]
        step_x = max(48, int(mw * 0.065))
        step_y = max(48, int(mh * 0.090))
        points = []
        y = top + step_y * 0.45
        while y < top + height - step_y * 0.2:
            x = left + step_x * 0.45
            while x < left + width - step_x * 0.2:
                jx = random.uniform(-step_x * 0.12, step_x * 0.12)
                jy = random.uniform(-step_y * 0.12, step_y * 0.12)
                points.append((int(x + jx), int(y + jy)))
                x += step_x
            y += step_y
        return points

    def _read_pagination(self):
        img = self.capture_frac(cap.PAGINATION_FRAC)
        if img is None:
            return None, ""
        text = scparse.ocr_pagination(img)
        return scparse.parse_pagination(text), text

    def _sweep_visible(self, commanded):
        for x, y in self._grid_points():
            if commanded is not None and self._moved_away(commanded):
                raise RuntimeError("aborted")
            commanded = self._human_move(x, y, abort_from=commanded)
            time.sleep(random.uniform(0.35, 0.70))
            if self._moved_away(commanded):
                raise RuntimeError("aborted")
            img, item = self.capture_tooltip()
            if item and scparse.tooltip_is_useful(item) and self._remember(item):
                self._print_item(item)
        return commanded

    def _scroll_inventory(self):
        pyautogui.scroll(-4)
        time.sleep(random.uniform(0.35, 0.6))

    def scan_inventory_auto(self):
        """Auto mouse sweep. Requires prior confirm_auto_warning() == True."""
        if not self.auto_confirmed:
            print("Auto mode blocked — call confirm_auto_warning() first.")
            return []
        if not pyautogui:
            msg = "pyautogui not available"
            if PYAUTOGUI_ERROR:
                msg += f" ({PYAUTOGUI_ERROR})"
            print(msg)
            print("Auto-sweep cannot move the mouse on this session. Use watch or manual.")
            return []

        print("\n=== Inventory Auto Scan ===")
        print("Sweeping the local inventory grid. Move the mouse yourself to abort.")
        self.session_items = []
        self._seen = set()
        commanded = None
        pages_done = 0
        try:
            while pages_done < 30:
                commanded = self._sweep_visible(commanded)
                # Scroll within the page while the panel content keeps changing.
                unchanged = 0
                before = self.capture_frac(cap.INVENTORY_FRAC)
                before_sig = self._frame_signature(before) if before is not None else None
                for _ in range(8):
                    if commanded is not None and self._moved_away(commanded):
                        raise RuntimeError("aborted")
                    self._scroll_inventory()
                    after = self.capture_frac(cap.INVENTORY_FRAC)
                    after_sig = self._frame_signature(after) if after is not None else None
                    if before_sig is not None and after_sig is not None and self._signature_delta(before_sig, after_sig) < 3.0:
                        unchanged += 1
                        if unchanged >= 2:
                            break
                    else:
                        unchanged = 0
                        commanded = self._sweep_visible(commanded)
                    before_sig = after_sig

                page, raw = self._read_pagination()
                if page:
                    print(f"  Page {page[0]}/{page[1]}")
                    if page[0] >= page[1]:
                        break
                else:
                    print("  Pagination not readable; stopping after this page.")
                    break

                nx, ny = cap.point_from_frac(cap.NEXT_PAGE_FRAC, self.game_monitor)
                commanded = self._human_move(nx, ny, abort_from=commanded)
                time.sleep(random.uniform(0.25, 0.45))
                pyautogui.click()
                commanded = (nx, ny)
                time.sleep(random.uniform(0.6, 0.9))
                pages_done += 1
        except RuntimeError as exc:
            if str(exc) == "aborted":
                print("Auto scan aborted because the mouse was moved.")
            else:
                raise
        except pyautogui.FailSafeException:
            print("Auto scan aborted by fail-safe.")
        self._save("inventory_auto", self.session_items)
        return self.session_items

    def parse_log(self, log_path: str):
        events = []
        p = Path(log_path).expanduser()
        if not p.exists():
            print(f"Log not found: {p}")
            return events
        events = scparse.parse_log_lines(p.read_text(errors="ignore").splitlines())
        self._save("log_events", events)
        print(f"{len(events)} events")
        return events

    def _save(self, name: str, data):
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = self.output_dir / f"{name}_{ts}.json"
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False))
        print(f"Saved {path}")

        # Game.log events remain raw snapshots only.
        if name not in mapper.MODE_SOURCES:
            return
        self.last_sync_result = None
        try:
            items = mapper.map_scan(data, name, data_dir=self.data_dir)
            source = mapper.normalize_source(name)
            location = None
            if source == mapper.ASSETS and isinstance(data, dict):
                # Only an actual location read from Assets updates stored state.
                location = mapper.clean_location(data.get("location")) or mapper.UNKNOWN
            result = sync.sync_scan(
                items, source, location=location,
                data_dir=self.data_dir, prefs_path=self.prefs_path,
            )
            self.last_sync_result = result
            if result.get("saved_locally"):
                print(f"Saved {len(items)} mapped item(s) to {result['path']}")
            if result.get("pushed_to_central"):
                print("Shared local inventory scan with central hub.")
            elif result.get("reason") == "local_save_failed":
                print(f"Warning: could not save mapped inventory: {result.get('error')}")
            elif result.get("reason") == "central_push_failed":
                print(f"Warning: central push failed ({result.get('error')}); local data is saved.")
            elif items:
                print(f"Central sharing skipped: {result.get('reason')}")
        except Exception as exc:
            print(f"Warning: could not map or sync inventory ({type(exc).__name__}: {exc}). Raw scan is saved.")


HELP = "watch | manual | assets | auto | log <path> | region-inv | region-assets | quit"


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    s = InventoryScanner()
    sync.load_prefs(s.data_dir, s.prefs_path)
    print("Inventory Scanner v0.2")
    mon = s.game_monitor
    print(f"Game monitor: {mon[4]} {mon[2]}x{mon[3]} @ ({mon[0]},{mon[1]})")
    s.set_tooltip_region()
    print("\nCommands: " + HELP)
    print("watch = passive hover-watch (recommended, no synthetic input)")

    if argv:
        cmd = " ".join(argv).strip().lower()
        return _dispatch(s, cmd)

    while True:
        try:
            cmd = input("> ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if cmd == "quit":
            break
        _dispatch(s, cmd)
    return 0


def _dispatch(s: InventoryScanner, cmd: str):
    if cmd == "watch":
        s.scan_watch()
    elif cmd == "auto":
        if s.confirm_auto_warning():
            s.scan_inventory_auto()
        else:
            print("Auto mode blocked — confirmation was not YES.")
    elif cmd == "manual":
        s.scan_inventory_manual()
    elif cmd == "assets":
        s.scan_assets_manual()
    elif cmd.startswith("log "):
        s.parse_log(cmd[4:].strip())
    elif cmd == "region-inv":
        s.set_inventory_region()
    elif cmd == "region-assets":
        s.set_assets_region()
    elif cmd == "region-tip":
        s.set_tooltip_region()
    elif cmd in ("quit", ""):
        return 0
    else:
        print(HELP)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
