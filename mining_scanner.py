#!/usr/bin/env python3
"""
Cross-platform hotkey OCR scanner for Mongrel Hub mining (AUTO-READ equivalent).

Works on both Linux and Windows.

Usage:
  python mining_scanner.py

Press the hotkey (default F8) while the mining scan UI is visible.
It captures a configurable region, OCRs the RS number / rock stats,
and posts them to the local Mongrel Hub for break advice.

Requirements (system + pip):
  - Tesseract OCR:
      Linux: sudo apt install tesseract-ocr
      Windows: install from https://github.com/UB-Mannheim/tesseract/wiki
               and add to PATH, or set TESSERACT_CMD
  - pip install mss pillow pytesseract pynput requests

Configure region and hotkey in the script, via env vars, or via the Config UI
(the scanner pulls the region from the hub on start).

What this is for:
  This is the AUTO-READ equivalent for mining scans (RS number + rock mass /
  resistance / instability). Inventory scanning is separate and remains manual
  (or can reuse the same OCR if you point it at an inventory screen).
"""

import os
import sys
import time
import requests
from typing import Optional, Tuple

try:
    import mss
    from PIL import Image
    import pytesseract
    from pynput import keyboard
except ImportError as e:
    print(f"Missing dependency: {e}")
    print("Install: pip install mss pillow pytesseract pynput requests")
    print("And system tesseract: sudo apt install tesseract-ocr  (or equivalent)")
    sys.exit(1)

HUB_URL = os.getenv("MONGREL_HUB_URL", "http://127.0.0.1:8000")
HOTKEY = os.getenv("MINING_HOTKEY", "f8")  # e.g. f8, <ctrl>+m

def load_capture_region():
    """Prefer the region saved in Mongrel Hub Config UI, fall back to env."""
    try:
        r = requests.get(f"{HUB_URL}/api/config/scanner-region", timeout=2)
        if r.status_code == 200:
            data = r.json()
            if data and all(k in data for k in ("left", "top", "width", "height")):
                return {
                    "left": int(data["left"]),
                    "top": int(data["top"]),
                    "width": int(data["width"]),
                    "height": int(data["height"]),
                }
    except Exception:
        pass
    return {
        "left": int(os.getenv("SCAN_LEFT", "700")),
        "top": int(os.getenv("SCAN_TOP", "300")),
        "width": int(os.getenv("SCAN_WIDTH", "500")),
        "height": int(os.getenv("SCAN_HEIGHT", "200")),
    }

CAPTURE_REGION = load_capture_region()

def capture_and_ocr() -> str:
    with mss.mss() as sct:
        monitor = sct.monitors[1]  # primary
        region = {
            "left": CAPTURE_REGION["left"],
            "top": CAPTURE_REGION["top"],
            "width": CAPTURE_REGION["width"],
            "height": CAPTURE_REGION["height"],
        }
        sct_img = sct.grab(region)
        img = Image.frombytes("RGB", sct_img.size, sct_img.bgra, "raw", "BGRX")
        # Optional: enhance for OCR (grayscale, contrast) – keep simple for now
        text = pytesseract.image_to_string(img, config="--psm 6 -c tessedit_char_whitelist=0123456789. ")
        return text.strip()

def parse_and_submit(text: str):
    print(f"\n[OCR] Raw: {text!r}")
    import re
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    rs_candidate = None
    mass = resistance = instability = None

    # Better extraction
    full = " ".join(lines)
    rs_match = re.search(r"\b(\d{4,6})\b", full)
    if rs_match:
        rs_candidate = rs_match.group(1)

    # Look for labeled or sequential numbers
    nums = [float(n) for n in re.findall(r"[\d]+\.?[\d]*", full) if n.replace(".", "").isdigit()]
    if len(nums) >= 1:
        mass = nums[0]
    if len(nums) >= 2:
        resistance = nums[1]
    if len(nums) >= 3:
        instability = nums[2]

    results = {}
    if rs_candidate:
        try:
            r = requests.post(f"{HUB_URL}/api/mining/rs", json={"rs": rs_candidate}, timeout=5)
            results["rs"] = r.json()
            print(f"[RS] {rs_candidate} → {results['rs']}")
        except Exception as e:
            print(f"RS submit failed: {e}")

    if mass is not None and resistance is not None:
        payload = {"mass": mass, "resistance": resistance, "instability": instability or 0}
        try:
            r = requests.post(f"{HUB_URL}/api/mining/break", json=payload, timeout=5)
            results["break"] = r.json()
            print(f"[BREAK] Suggested power: {results['break'].get('suggested_power_pct')}% | Risk: {results['break'].get('risk')}")
            for tip in results["break"].get("tips", []):
                print(f"  - {tip}")
        except Exception as e:
            print(f"Break submit failed: {e}")

    if not results:
        print("[SCAN] No usable data extracted. Adjust SCAN_* env vars or OCR settings.")

def on_press(key):
    try:
        if hasattr(key, "name") and key.name == HOTKEY.lower():
            print(f"\n[HOTKEY] {HOTKEY} pressed – scanning...")
            text = capture_and_ocr()
            parse_and_submit(text)
    except Exception as e:
        print(f"Hotkey error: {e}")

def main():
    print("Mongrel Hub Mining Scanner (Linux hotkey OCR)")
    print(f"Hotkey: {HOTKEY}  |  Hub: {HUB_URL}")
    print(f"Region: {CAPTURE_REGION}")
    print("Press Ctrl+C to quit. Focus the game scan UI and hit the hotkey.")
    print("Tune SCAN_LEFT/TOP/WIDTH/HEIGHT env vars for your HUD layout.\n")

    with keyboard.Listener(on_press=on_press) as listener:
        listener.join()

if __name__ == "__main__":
    main()
