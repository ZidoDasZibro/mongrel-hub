"""
Game-monitor capture for the Mongrel Hub Inventory Scanner.

Capture is always limited to the monitor Star Citizen is running on.
Other monitors are never included in OCR regions.

Backends:
- Windows: mss, then PIL.ImageGrab(all_screens=True).
- Linux KDE Wayland: spectacle -b -n -f, then mss, then ImageGrab.
  mss/X11 grabs are black on KDE Wayland, so spectacle is first.
- Linux X11: mss, then spectacle, then ImageGrab.

Blank / black frames are rejected so a failed backend falls through.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
import tempfile

try:
    import mss
except ImportError:
    mss = None

try:
    from PIL import Image, ImageGrab, ImageStat
except ImportError:
    Image = None
    ImageGrab = None
    ImageStat = None


# Fractions of the Star Citizen monitor: (left, top, width, height)
ASSETS_FRAC = (0.05, 0.05, 0.57, 0.90)  # left item list only (5%-62% width); excludes Object Information panel
INVENTORY_FRAC = (0.50, 0.00, 0.50, 1.00)
TOOLTIP_FRAC = (0.52, 0.23, 0.19, 0.69)       # x 52%..71%, y 23%..92%
PAGINATION_FRAC = (0.72, 0.82, 0.24, 0.10)    # x 72%..96%, y 82%..92%
AUTO_GRID_FRAC = (0.68, 0.25, 0.28, 0.55)     # x 68%..96%, y 25%..80%

# Next-page ">" button, as a fraction of the game monitor.
NEXT_PAGE_FRAC = (0.905, 0.875)


def configure_tesseract():
    """Point pytesseract at tesseract, including common Windows install paths."""
    try:
        import pytesseract
    except ImportError:
        return None

    found = shutil.which("tesseract")
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA", "")
        candidates = [
            found,
            r"C:\Program Files\Tesseract-OCR\tesseract.exe",
            r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
            os.path.join(local, "Programs", "Tesseract-OCR", "tesseract.exe") if local else "",
            os.path.join(local, "Tesseract-OCR", "tesseract.exe") if local else "",
        ]
        for cand in candidates:
            if cand and os.path.isfile(cand):
                pytesseract.pytesseract.tesseract_cmd = cand
                return cand
        return found
    if found:
        pytesseract.pytesseract.tesseract_cmd = found
    return found


def is_wayland() -> bool:
    return sys.platform.startswith("linux") and (
        bool(os.environ.get("WAYLAND_DISPLAY"))
        or os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland"
    )


def _find_sc_window_center():
    """Return (cx, cy) of the Star Citizen window, or None."""
    if sys.platform == "win32":
        found = []
        try:
            user32 = ctypes.windll.user32
            WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

            class RECT(ctypes.Structure):
                _fields_ = [
                    ("left", ctypes.c_long),
                    ("top", ctypes.c_long),
                    ("right", ctypes.c_long),
                    ("bottom", ctypes.c_long),
                ]

            def cb(hwnd, _):
                if not user32.IsWindowVisible(hwnd):
                    return True
                length = user32.GetWindowTextLengthW(hwnd)
                if length <= 0:
                    return True
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                title = buf.value.lower()
                if "star citizen" in title or title.strip() == "starcitizen":
                    rect = RECT()
                    if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                        w = rect.right - rect.left
                        h = rect.bottom - rect.top
                        if w > 200 and h > 200:
                            found.append((rect.left + w // 2, rect.top + h // 2))
                            return False
                return True

            user32.EnumWindows(WNDENUMPROC(cb), 0)
        except Exception:
            pass
        return found[0] if found else None

    try:
        out = subprocess.check_output(
            ["wmctrl", "-lG"], text=True, stderr=subprocess.DEVNULL, timeout=2
        )
        for line in out.splitlines():
            low = line.lower()
            if "star citizen" in low or "starcitizen" in low:
                parts = line.split()
                if len(parts) >= 6:
                    x, y, w, h = map(int, parts[2:6])
                    if w > 200 and h > 200:
                        return (x + w // 2, y + h // 2)
    except Exception:
        pass
    return None


def list_monitors():
    if not mss:
        return []
    cls = getattr(mss, "MSS", mss.mss)
    try:
        with cls() as sct:
            return list(sct.monitors[1:])
    except Exception:
        return []


def get_game_monitor():
    """(left, top, width, height, label) of the Star Citizen monitor, else primary."""
    monitors = list_monitors()
    if not monitors:
        return (0, 0, 1920, 1080, "default")

    center = _find_sc_window_center()
    if center:
        cx, cy = center
        for idx, mon in enumerate(monitors, start=1):
            if (
                mon["left"] <= cx < mon["left"] + mon["width"]
                and mon["top"] <= cy < mon["top"] + mon["height"]
            ):
                label = mon.get("output") or f"monitor-{idx}"
                return (mon["left"], mon["top"], mon["width"], mon["height"], f"{label} (Star Citizen)")

    primary = next((m for m in monitors if m.get("is_primary")), None)
    if primary is None:
        primary = next((m for m in monitors if str(m.get("output", "")).upper() == "DP-1"), monitors[0])
    label = primary.get("output") or "primary"
    return (primary["left"], primary["top"], primary["width"], primary["height"], f"{label} (primary)")


def region_from_frac(frac, monitor=None):
    """Convert a monitor fraction into absolute (left, top, width, height)."""
    if monitor is None:
        monitor = get_game_monitor()
    mx, my, mw, mh = monitor[:4]
    fl, ft, fw, fh = frac
    left = mx + int(round(mw * fl))
    top = my + int(round(mh * ft))
    width = int(round(mw * fw))
    height = int(round(mh * fh))
    right = min(mx + mw, left + width)
    bottom = min(my + mh, top + height)
    left = max(mx, left)
    top = max(my, top)
    return (left, top, max(1, right - left), max(1, bottom - top))


def point_from_frac(frac, monitor=None):
    if monitor is None:
        monitor = get_game_monitor()
    mx, my, mw, mh = monitor[:4]
    return (mx + int(round(mw * frac[0])), my + int(round(mh * frac[1])))


def is_blank_frame(img) -> bool:
    if img is None or Image is None:
        return True
    rgb = img.convert("RGB")
    extrema = rgb.getextrema()
    if all(lo == hi for lo, hi in extrema):
        return True
    if ImageStat is not None and ImageStat.Stat(rgb.convert("L")).mean[0] < 2.0:
        return True
    return False


def _capture_mss(region):
    if not mss or Image is None:
        return None
    left, top, width, height = region
    cls = getattr(mss, "MSS", mss.mss)
    with cls() as sct:
        raw = sct.grab({"left": left, "top": top, "width": width, "height": height})
        return Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")


def _capture_spectacle(region):
    if Image is None or not shutil.which("spectacle"):
        return None
    left, top, width, height = region
    fd, tmp_path = tempfile.mkstemp(prefix="sc_scan_", suffix=".png")
    os.close(fd)
    try:
        res = subprocess.run(
            ["spectacle", "-b", "-n", "-f", "-o", tmp_path],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=12,
        )
        if res.returncode != 0 or not os.path.exists(tmp_path) or os.path.getsize(tmp_path) == 0:
            return None
        with Image.open(tmp_path) as full:
            full.load()
            img = full.convert("RGB")
        # spectacle writes the whole virtual desktop; crop to the requested
        # absolute region, which the caller already limited to the game monitor.
        x1 = max(0, min(left, img.width))
        y1 = max(0, min(top, img.height))
        x2 = max(x1 + 1, min(left + width, img.width))
        y2 = max(y1 + 1, min(top + height, img.height))
        return img.crop((x1, y1, x2, y2))
    except Exception:
        return None
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


def _capture_imagegrab(region):
    if ImageGrab is None:
        return None
    left, top, width, height = region
    try:
        bbox = (left, top, left + width, top + height)
        if sys.platform == "win32":
            return ImageGrab.grab(bbox=bbox, all_screens=True).convert("RGB")
        return ImageGrab.grab(bbox=bbox).convert("RGB")
    except Exception:
        return None


def capture_region(region):
    """Capture an absolute region. Returns (image, backend_name) or (None, None)."""
    if not region or Image is None:
        return None, None

    if sys.platform == "win32":
        backends = [("mss", _capture_mss), ("imagegrab", _capture_imagegrab)]
    elif is_wayland():
        backends = [
            ("spectacle", _capture_spectacle),
            ("mss", _capture_mss),
            ("imagegrab", _capture_imagegrab),
        ]
    else:
        backends = [
            ("mss", _capture_mss),
            ("spectacle", _capture_spectacle),
            ("imagegrab", _capture_imagegrab),
        ]

    for name, fn in backends:
        try:
            img = fn(region)
        except Exception:
            img = None
        if img is not None and not is_blank_frame(img):
            return img, name
    return None, None


def crop_tooltip_from_saved(img, source_left_frac: float, source_width_frac: float):
    """Crop the tooltip zone out of a saved capture that starts at source_left_frac."""
    tl, tt, tw, th = TOOLTIP_FRAC
    x1 = (tl - source_left_frac) / source_width_frac
    x2 = (tl + tw - source_left_frac) / source_width_frac
    box = (
        max(0, int(round(x1 * img.width))),
        max(0, int(round(tt * img.height))),
        min(img.width, int(round(x2 * img.width))),
        min(img.height, int(round((tt + th) * img.height))),
    )
    return img.crop(box)
