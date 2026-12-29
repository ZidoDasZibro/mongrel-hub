"""Non-combat ship actions, sent only to a focused Star Citizen window."""
from __future__ import annotations

import atexit
import json
import os
import re
import struct
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from modules import deck_api, layout, telemetry

router = APIRouter()

# Fixed allowlist. No combat actions are accepted or exposed.
ACTIONS = {
    "landing_gear": ("Toggle landing gear", "v_toggle_landing_system", "n"),
    "lights": ("Toggle lights", "v_lights", "l"),
    "vtol": ("Toggle VTOL", "v_vtol_toggle", "k"),
    "doors": ("Toggle all doors", "v_toggle_all_doors", ""),
}

HOME = Path.home()
FOCUS_FILE = HOME / ".var/app/me.amankhanna.opendeck/config/mongrel-hub/opendeck-kwin-focus"
KEYBINDS_FILE = HOME / ".var/app/me.amankhanna.opendeck/config/opendeck/plugins/com.mongrelhub.sdPlugin/sc-keybinds.json"
LOCAL_KEYBINDS_FILE = layout.DATA / "sc-keybinds.json"
UINPUT = "/dev/uinput"
FOCUS_MAX_AGE = 2.0
MIN_INTERVAL = 1.0

KEY_CODES = {
    "esc": 1, "1": 2, "2": 3, "3": 4, "4": 5, "5": 6, "6": 7, "7": 8, "8": 9, "9": 10, "0": 11,
    "minus": 12, "equals": 13, "backspace": 14, "tab": 15,
    "q": 16, "w": 17, "e": 18, "r": 19, "t": 20, "y": 21, "u": 22, "i": 23, "o": 24, "p": 25,
    "lbracket": 26, "rbracket": 27, "enter": 28, "lctrl": 29,
    "a": 30, "s": 31, "d": 32, "f": 33, "g": 34, "h": 35, "j": 36, "k": 37, "l": 38,
    "semicolon": 39, "apostrophe": 40, "grave": 41, "lshift": 42, "backslash": 43,
    "z": 44, "x": 45, "c": 46, "v": 47, "b": 48, "n": 49, "m": 50,
    "comma": 51, "period": 52, "slash": 53, "rshift": 54, "np_multiply": 55, "lalt": 56,
    "space": 57, "capslock": 58,
    "f1": 59, "f2": 60, "f3": 61, "f4": 62, "f5": 63, "f6": 64, "f7": 65, "f8": 66, "f9": 67, "f10": 68,
    "numlock": 69, "scrolllock": 70,
    "np_7": 71, "np_8": 72, "np_9": 73, "np_subtract": 74, "np_4": 75, "np_5": 76, "np_6": 77,
    "np_add": 78, "np_1": 79, "np_2": 80, "np_3": 81, "np_0": 82, "np_period": 83,
    "f11": 87, "f12": 88, "np_enter": 96, "rctrl": 97, "np_divide": 98, "ralt": 100,
    "home": 102, "up": 103, "pgup": 104, "left": 105, "right": 106, "end": 107, "down": 108,
    "pgdn": 109, "insert": 110, "delete": 111, "pause": 119, "lwin": 125, "rwin": 126,
}

KEY_ALIASES = {"escape": "esc", "return": "enter", "ctrl": "lctrl", "shift": "lshift", "alt": "lalt",
               "pgdown": "pgdn", "pageup": "pgup", "pagedown": "pgdn"}

_lock = threading.Lock()
_last_sent = 0.0
_fd = None


def _parse(keys):
    if not isinstance(keys, str) or not keys.strip():
        return None
    parts = keys.strip().lower().split("+")
    if len(parts) > 4:
        return None
    codes = []
    for part in parts:
        part = part.strip()
        part = KEY_ALIASES.get(part, part)
        if part not in KEY_CODES:
            return None
        codes.append(KEY_CODES[part])
    return codes


def _actionmap_files():
    custom = os.getenv("MONGREL_ACTIONMAPS", "").strip()
    if custom:
        return [Path(custom).expanduser()]
    roots = [HOME / "Games/star-citizen", HOME / "Games"]
    files = []
    for root in roots:
        for channel in ("LIVE", "PTU", "EPTU", "HOTFIX"):
            for base in (
                root / "drive_c/Program Files/Roberts Space Industries/StarCitizen",
                root / "star-citizen/drive_c/Program Files/Roberts Space Industries/StarCitizen",
            ):
                p = base / channel / "user/client/0/Profiles/default/actionmaps.xml"
                if p not in files:
                    try:
                        if p.is_file():
                            files.append(p)
                    except OSError:
                        pass
    if sys.platform == "win32":
        for drive in ("C:/", "D:/", "E:/"):
            p = Path(drive) / "Program Files/Roberts Space Industries/StarCitizen/LIVE/user/client/0/Profiles/default/actionmaps.xml"
            if p.is_file():
                files.append(p)
    return files


def _read_actionmap(path: Path, game_action: str):
    """Read the user's keyboard rebind. Returns None if there is no keyboard rebind."""
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return None
    for entry in root.iter("action"):
        if entry.get("name") != game_action:
            continue
        for rebind in entry.findall("rebind"):
            value = (rebind.get("input") or "").strip()
            match = re.match(r"^kb\d+_(.*)$", value, re.I)
            if match:
                return match.group(1).strip().lower()
    return None


def _load_keybinds():
    for path in (LOCAL_KEYBINDS_FILE, KEYBINDS_FILE):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            bindings = data.get("bindings")
            if isinstance(bindings, dict):
                return path, bindings
        except FileNotFoundError:
            continue
        except (OSError, ValueError, AttributeError):
            # A broken file must not silently trigger a different binding.
            raise HTTPException(503, "Could not read key bindings from %s; nothing sent." % path.name)
    return None, {}


def _resolve(action: str, keybinds=None):
    _, game_action, default = ACTIONS[action]
    path, bindings = keybinds if keybinds is not None else _load_keybinds()
    keys, source, hold = default, "default" if default else "none", "folgen"
    entry = bindings.get(game_action)
    if isinstance(entry, dict):
        keys = entry.get("keys") or ""
        source = path.name
        hold = str(entry.get("hold") or "folgen")

    files = _actionmap_files()
    warning = None
    if files:
        xml = files[0]
        custom = _read_actionmap(xml, game_action)
        if custom is not None:
            # The game's own saved rebind is authoritative for custom keyboard bindings.
            previous = keys
            keys, source = custom, "actionmaps.xml"
            if isinstance(entry, dict) and previous != custom:
                warning = "%s lists a different keyboard binding (%s); using the game's actionmaps.xml." % (
                    path.name, previous or "unbound")

    codes = _parse(keys)
    # Refuse if this binding is identical to a configured combat binding.
    if codes:
        for name, other in bindings.items():
            if not isinstance(name, str) or not isinstance(other, dict):
                continue
            if re.search(r"weapon|countermeasure|missile|fire|attack|self_destruct|eject", name, re.I):
                if _parse(other.get("keys")) == codes:
                    return {
                        "keys": "", "source": source, "hold": hold, "codes": None,
                        "warning": "This binding conflicts with a combat or emergency binding; action disabled.",
                    }
    return {"keys": keys if codes else "", "source": source, "hold": hold,
            "codes": codes, "warning": warning}


def _focus():
    try:
        with open(FOCUS_FILE, encoding="utf-8") as f:
            fields = f.read(256).split()
        age = time.time() - float(fields[1])
    except (OSError, ValueError, IndexError):
        return False, "Star Citizen focus tracker is unavailable."
    if not (-1.0 <= age <= FOCUS_MAX_AGE):
        return False, "Star Citizen focus tracker is stale."
    if fields[0] != "1":
        return False, "Star Citizen does not have focus."
    return True, "Star Citizen has focus."


def _uinput_available():
    if not sys.platform.startswith("linux"):
        return False
    return os.access(UINPUT, os.W_OK)


def _close_keyboard():
    global _fd
    if _fd is not None:
        fd, _fd = _fd, None
        try:
            import fcntl
            fcntl.ioctl(fd, 0x5502)  # UI_DEV_DESTROY
        except OSError:
            pass
        finally:
            try:
                os.close(fd)
            except OSError:
                pass


atexit.register(_close_keyboard)


def _open_keyboard():
    global _fd
    if _fd is not None:
        return
    if not sys.platform.startswith("linux"):
        raise HTTPException(503, "Sending ship actions requires Linux /dev/uinput; nothing sent.")
    import fcntl
    fd = None
    try:
        fd = os.open(UINPUT, os.O_WRONLY | os.O_NONBLOCK)
        fcntl.ioctl(fd, 0x40045564, 1)  # UI_SET_EVBIT, EV_KEY
        for code in sorted(set(KEY_CODES.values())):
            fcntl.ioctl(fd, 0x40045565, code)  # UI_SET_KEYBIT
        setup = struct.pack("HHHH80sI", 0x03, 0x1D6B, 0x4D49, 1, b"Mongrel Hub ship controls", 0)
        fcntl.ioctl(fd, 0x405C5503, setup)  # UI_DEV_SETUP
        fcntl.ioctl(fd, 0x5501)  # UI_DEV_CREATE
    except (OSError, ValueError) as e:
        if fd is not None:
            os.close(fd)
        reason = getattr(e, "strerror", None) or type(e).__name__
        raise HTTPException(503, "Cannot open /dev/uinput (%s); nothing sent." % reason)
    _fd = fd
    time.sleep(0.25)  # allow the compositor to enumerate the virtual keyboard


def _emit(code: int, down: bool):
    if _fd is None:
        raise OSError("virtual keyboard is closed")
    os.write(_fd, struct.pack("llHHi", 0, 0, 1, code, 1 if down else 0))
    os.write(_fd, struct.pack("llHHi", 0, 0, 0, 0, 0))


def _live():
    snapshot = telemetry.latest_snapshot
    return isinstance(snapshot, dict) and deck_api._live(snapshot)


def _gate():
    if not _live():
        raise HTTPException(409, "Telemetry is not connected; nothing sent.")
    focused, detail = _focus()
    if not focused:
        raise HTTPException(409, detail + " Nothing sent.")


@router.get("/available")
async def available():
    snapshot = await deck_api._snapshot()
    connected = bool(deck_api._live(snapshot))

    def build():
        focused, detail = _focus()
        writable = _uinput_available()
        result = []
        try:
            keybinds = _load_keybinds()
            error = None
        except HTTPException as e:
            keybinds = None
            error = str(e.detail)
        for action, (label, game_action, _) in ACTIONS.items():
            binding = _resolve(action, keybinds) if keybinds is not None else {
                "keys": "", "source": "none", "codes": None, "warning": error}
            item = {
                "action": action,
                "label": label,
                "game_action": game_action,
                "keys": binding["keys"],
                "binding_source": binding["source"],
                "ready": bool(connected and focused and writable and binding["codes"]),
            }
            if binding.get("warning"):
                item["warning"] = binding["warning"]
            result.append(item)
        return {
            "actions": result,
            "telemetry_connected": connected,
            "focused": focused,
            "focus_detail": detail,
            "uinput_available": writable,
            "min_interval_seconds": MIN_INTERVAL,
        }

    return await run_in_threadpool(build)


def _check_origin(request: Request):
    """Block browser requests sent from other websites."""
    origin = request.headers.get("origin")
    site = request.headers.get("sec-fetch-site", "").lower()
    if site == "cross-site":
        raise HTTPException(403, "Cross-site action requests are not allowed.")
    if origin is not None:
        try:
            parsed = urlsplit(origin)
            host = request.headers.get("host", "").lower()
            same = parsed.scheme in ("http", "https") and bool(host) and parsed.netloc.lower() == host
        except ValueError:
            same = False
        if not same:
            raise HTTPException(403, "Cross-origin action requests are not allowed.")


def _duration(hold: str) -> float:
    duration = 0.08
    try:
        kind, _, value = hold.partition(":")
        seconds = int(value) / 1000.0
        if kind == "mindestens":
            if seconds > 2.0:
                raise HTTPException(409, "Configured key hold is too long; nothing sent.")
            duration = max(duration, seconds)
        elif kind == "hoechstens":
            duration = min(duration, max(0.06, seconds))
    except ValueError:
        pass
    return duration


def _tap(codes, duration):
    pressed = []
    try:
        for code in codes:
            _gate()
            pressed.append(code)
            _emit(code, True)
        time.sleep(duration)
    finally:
        failed = False
        for code in reversed(pressed):
            try:
                _emit(code, False)
            except OSError:
                failed = True
        if failed:
            _close_keyboard()
            raise OSError("could not release virtual keys")


def _send(action: str):
    global _last_sent
    if not _lock.acquire(blocking=False):
        raise HTTPException(429, "Another action is in progress; try again shortly.",
                            headers={"Retry-After": "1"})
    try:
        _gate()
        remaining = MIN_INTERVAL - (time.monotonic() - _last_sent)
        if _last_sent and remaining > 0:
            raise HTTPException(429, "Too many actions; wait a moment and try again.",
                                headers={"Retry-After": "1"})
        binding = _resolve(action)
        codes = binding["codes"]
        if not codes:
            raise HTTPException(409, binding.get("warning") or
                                "No supported keyboard binding is configured for %s; nothing sent." % action)
        duration = _duration(binding["hold"])
        try:
            _open_keyboard()
            _gate()
            _last_sent = time.monotonic()
            _tap(codes, duration)
            if binding["hold"] == "zweimal":
                time.sleep(0.05)
                _tap(codes, duration)
        except OSError as e:
            _close_keyboard()
            raise HTTPException(503, "Failed to send keys through /dev/uinput (%s)." %
                                (e.strerror or type(e).__name__))
        return {"sent": True, "action": action, "keys": binding["keys"],
                "binding_source": binding["source"]}
    finally:
        _lock.release()


@router.post("/{action}")
async def trigger(action: str, request: Request):
    if action not in ACTIONS:
        raise HTTPException(404, "Unknown or unsupported action. Allowed actions: " + ", ".join(ACTIONS))
    _check_origin(request)
    snapshot = await deck_api._snapshot()
    if not deck_api._live(snapshot):
        raise HTTPException(409, "Telemetry is not connected; nothing sent.")
    return await run_in_threadpool(_send, action)
