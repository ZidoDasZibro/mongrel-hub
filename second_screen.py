#!/usr/bin/env python3
"""Second screen mode: show and control a Mongrel Hub running on another PC.

Used on Linux through mongrel-hub-second-screen.sh and on Windows through
"Install Mongrel Hub.bat" --second-screen or launcher.py --second-screen.

This mode never starts this device's own backend. When the chosen hub is on
another computer, it stops this device's own backend if one is running, because
a second screen does not need it.

Hub address, in order:
  1. --hub URL on the command line (also saved as the configured address)
  2. the configured address in second-screen.json
  3. the last address that worked
  4. http://mongrel-hub.local
If none of these answers, and a terminal is attached, the address is asked for.
"""
import argparse
import json
import os
import platform
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
IS_WINDOWS = platform.system() == "Windows"
APP_NAME = "Mongrel Hub - Second Screen (PC)"
VIEWS = {
    "app": None,
    "dashboard": "/",
    "mfd": "/mfd",
    "starmap": "/starmap",
    "deck": "/deck",
}
MDNS_URL = "http://mongrel-hub.local"
SECOND_SCREEN_ENV = "MONGREL_SECOND_SCREEN_PREFS"


def config_dir():
    if IS_WINDOWS and os.getenv("APPDATA"):
        base = Path(os.environ["APPDATA"])
    else:
        base = Path(os.getenv("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    return base / "mongrel-hub"


def config_path():
    return config_dir() / "second-screen.json"


def data_dir():
    """Separate Flutter settings folder so the local launcher keeps its own hub address."""
    if IS_WINDOWS and os.getenv("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "MongrelHub" / "second-screen"
    base = Path(os.getenv("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    if base == second_screen_data_default():
        base = Path.home() / ".local" / "share"
    return base / "mongrel-hub-second-screen"


def second_screen_data_default():
    return Path.home() / ".local" / "share" / "mongrel-hub-second-screen"


def prefs_path():
    return data_dir() / "second-screen-prefs.json"


def pid_path():
    return data_dir() / "app.pid"


def local_version():
    """The release version, read from the single version source in main.py."""
    try:
        text = (ROOT / "main.py").read_text(encoding="utf-8")
    except OSError:
        return ""
    match = re.search(r'^VERSION\s*=\s*"([^"]+)"', text, re.M)
    return match.group(1) if match else ""


def normalize_hub_url(value):
    value = (value or "").strip()
    if not value:
        return None
    if "://" not in value:
        value = "http://" + value
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    host = parts.hostname
    if ":" in host:
        host = "[" + host + "]"
    port = ""
    try:
        if parts.port:
            port = ":" + str(parts.port)
    except ValueError:
        return None
    return parts.scheme + "://" + host + port


def load_config():
    try:
        data = json.loads(config_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_config(**changes):
    data = load_config()
    data.update({k: v for k, v in changes.items() if v is not None})
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path


def get_json(url, timeout=2.5):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(url, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def probe(base, timeout=2.5):
    """Return the hub's /api/health data if base is a Mongrel Hub, else None."""
    try:
        health = get_json(base + "/api/health", timeout=timeout)
    except Exception:
        return None
    if isinstance(health, dict) and health.get("ok") is True:
        return health
    return None


def ask(prompt):
    try:
        if not sys.stdin or not sys.stdin.isatty():
            return ""
        return input(prompt).strip()
    except (EOFError, KeyboardInterrupt):
        return ""


def resolve_hub(explicit=None, interactive=True):
    """Return (base_url, health, note). base_url is None when nothing answered."""
    config = load_config()
    candidates = []
    if explicit:
        url = normalize_hub_url(explicit)
        if not url:
            raise ValueError("Not a valid hub address: " + explicit)
        candidates.append(("command line", url))
    for label, key in (("configured", "hub_url"), ("last used", "last_used")):
        url = normalize_hub_url(str(config.get(key) or ""))
        if url and url not in [c[1] for c in candidates]:
            candidates.append((label, url))
    if MDNS_URL not in [c[1] for c in candidates]:
        candidates.append(("mongrel-hub.local", MDNS_URL))

    tried = []
    for label, url in candidates:
        health = probe(url)
        tried.append(url)
        if health is not None:
            if explicit:
                save_config(hub_url=url)
            return url, health, label
    if interactive:
        while True:
            hint = tried[0] if tried else MDNS_URL
            answer = ask("Address of the Mongrel Hub on the other PC (e.g. " + hint + "), empty to cancel: ")
            if not answer:
                break
            url = normalize_hub_url(answer)
            if not url:
                print("Not a valid address: " + answer)
                continue
            health = probe(url)
            if health is None:
                print("No Mongrel Hub answered at " + url)
                continue
            save_config(hub_url=url)
            return url, health, "entered"
    return None, None, ", ".join(tried)


def version_notice(health):
    """Compare this release with the remote hub. Returns a message or None."""
    own = local_version()
    remote = str((health or {}).get("version") or "").strip()
    if not own or not remote or own == remote:
        return None

    def parts(v):
        nums = re.findall(r"\d+", v)
        return tuple(int(n) for n in nums[:3])

    if parts(remote) > parts(own):
        return ("Update available: this second screen is Mongrel Hub " + own +
                ", but the hub on the other PC is " + remote +
                ". Install Mongrel Hub " + remote + " on this device so both match.")
    return ("Version mismatch: this second screen is Mongrel Hub " + own +
            ", but the hub on the other PC is " + remote +
            ". Update the hub on the other PC, or install " + remote + " here, so both match.")


def notify(message, error=False):
    print(message, file=sys.stderr if error else sys.stdout)
    if os.getenv("MONGREL_HUB_DRY_RUN") == "1":
        return
    if IS_WINDOWS:
        try:
            import ctypes
            flags = 0x10 if error else 0x40
            ctypes.windll.user32.MessageBoxW(None, message, APP_NAME, flags | 0x10000)
        except Exception:
            pass
    elif shutil.which("notify-send") and (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")):
        try:
            subprocess.run(["notify-send", "-a", "Mongrel Hub", "-u", "critical" if error else "normal",
                            APP_NAME, message], timeout=5, check=False,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass


def fail(message):
    notify(message, error=True)
    return 1


# ---------------------------------------------------------------- processes

def _linux_processes():
    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit() or int(entry.name) == os.getpid():
            continue
        try:
            if entry.stat().st_uid != os.getuid():
                continue
            args = [a.decode("utf-8", "replace") for a in (entry / "cmdline").read_bytes().split(b"\0") if a]
            exe = os.readlink(entry / "exe").replace(" (deleted)", "")
            env = (entry / "environ").read_bytes().split(b"\0")
        except OSError:
            continue
        try:
            cwd = os.readlink(entry / "cwd")
        except OSError:
            cwd = ""
        found.append((int(entry.name), exe, args, env, cwd))
    return found


def _windows_processes():
    script = ("Get-CimInstance Win32_Process | Select-Object ProcessId,ExecutablePath,CommandLine | "
              "ConvertTo-Json -Compress")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                             capture_output=True, text=True, timeout=30).stdout
        data = json.loads(out or "[]")
    except Exception:
        return []
    if isinstance(data, dict):
        data = [data]
    found = []
    for item in data:
        pid = int(item.get("ProcessId") or 0)
        if not pid or pid == os.getpid():
            continue
        exe = item.get("ExecutablePath") or ""
        cmd = item.get("CommandLine") or ""
        found.append((pid, exe, cmd))
    return found


def _under_root(path):
    try:
        Path(path).resolve().relative_to(ROOT)
        return True
    except (ValueError, OSError):
        return False


def app_executables():
    names = []
    if IS_WINDOWS:
        names += [ROOT / "flutter-windows" / "mongrel_hub.exe"]
    else:
        names += [ROOT / "flutter-linux" / "mongrel_hub"]
    try:
        import launcher
        app = launcher.find_app()
        if app:
            names.append(Path(app[0]))
    except Exception:
        pass
    return {str(p.resolve()).lower() if IS_WINDOWS else str(p.resolve()) for p in names}


def find_processes():
    """Return (backend pids of this install, app pids of this install, second-screen app pids)."""
    backends, apps, second = [], [], []
    marker = (SECOND_SCREEN_ENV + "=" + str(prefs_path())).encode()
    data_marker = ("XDG_DATA_HOME=" + str(data_dir())).encode()
    recorded = read_pid()
    exes = app_executables()
    main_py = str(ROOT / "main.py")
    if IS_WINDOWS:
        for pid, exe, cmd in _windows_processes():
            low = cmd.lower()
            if "main.py" in low and (main_py.lower() in low or _under_root(exe) and "python" in exe.lower()):
                if main_py.lower() in low or "mongrel-hub-start" in low:
                    backends.append(pid)
            if exe and exe.lower() in exes:
                apps.append(pid)
                if pid == recorded:
                    second.append(pid)
    else:
        for pid, exe, args, env, cwd in _linux_processes():
            script = None
            for arg in args[1:3]:
                if arg == "main.py" or arg.endswith("/main.py"):
                    script = arg
                    break
            if script and args and "python" in os.path.basename(args[0]):
                full = script if script.startswith("/") else os.path.join(cwd or "/", script)
                if os.path.realpath(full) == os.path.realpath(main_py):
                    backends.append(pid)
            if exe in exes:
                apps.append(pid)
                if marker in env or data_marker in env or pid == recorded:
                    second.append(pid)
    # The backend records its own pid in this install's data folder. Use it when
    # the process working directory cannot be read (for example a systemd service).
    try:
        state = json.loads((ROOT / "data" / "launcher-runtime.json").read_text(encoding="utf-8"))
        pid = int(state["pid"])
        if pid not in backends and pid != os.getpid() and _pid_is_main(pid):
            backends.append(pid)
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return backends, apps, second


def _pid_is_main(pid):
    try:
        if IS_WINDOWS:
            for other, exe, cmd in _windows_processes():
                if other == pid:
                    return "main.py" in cmd.lower()
            return False
        args = [a for a in (Path("/proc") / str(pid) / "cmdline").read_bytes().split(b"\0") if a]
        return any(a == b"main.py" or a.endswith(b"/main.py") for a in args[1:3])
    except OSError:
        return False


def read_pid():
    try:
        return int(pid_path().read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def terminate(pids):
    for pid in pids:
        try:
            if IS_WINDOWS:
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], check=False,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            else:
                os.kill(pid, signal.SIGTERM)
        except (OSError, ProcessLookupError):
            pass
    if pids and not IS_WINDOWS:
        time.sleep(0.6)


def close_second_screen_app():
    """Called by the normal launcher so local use does not reuse a second-screen window."""
    try:
        _, _, second = find_processes()
        terminate(second)
        with_suppress_unlink(pid_path())
    except Exception:
        pass


def with_suppress_unlink(path):
    try:
        Path(path).unlink()
    except OSError:
        pass


def local_addresses():
    hosts = {"127.0.0.1", "localhost", "::1", socket.gethostname().lower()}
    try:
        hosts.add(socket.gethostname().lower() + ".local")
    except Exception:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None):
            hosts.add(info[4][0].lower())
    except OSError:
        pass
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.0.2.1", 9))
        hosts.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    return hosts


def hub_is_this_device(base):
    host = (urlsplit(base).hostname or "").lower()
    if host in local_addresses():
        return True
    try:
        return any(info[4][0].lower() in local_addresses() for info in socket.getaddrinfo(host, None))
    except OSError:
        return False


# ---------------------------------------------------------------- launching

def detached():
    if IS_WINDOWS:
        return {"creationflags": getattr(subprocess, "DETACHED_PROCESS", 0x8)
                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)}
    return {"start_new_session": True}


def write_prefs(base):
    folder = data_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = prefs_path()
    data = {}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            data = loaded
    except (OSError, ValueError):
        pass
    data["hub_url"] = base
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    if not IS_WINDOWS:
        # Older app builds read the hub address from shared_preferences only.
        legacy = folder / "com.example.mongrel_hub" / "shared_preferences.json"
        legacy.parent.mkdir(parents=True, exist_ok=True)
        old = {}
        try:
            loaded = json.loads(legacy.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                old = loaded
        except (OSError, ValueError):
            pass
        old["flutter.mongrel_hub_base_url"] = base
        legacy.write_text(json.dumps(old), encoding="utf-8")


def find_flutter_app():
    import launcher
    return launcher.find_app()


def open_app(base):
    app = find_flutter_app()
    if not app:
        return open_browser(base, "/")
    executable, cwd = app
    _, apps, second = find_processes()
    terminate(apps)
    backends, _, _ = find_processes()
    if backends and not hub_is_this_device(base):
        terminate(backends)
    write_prefs(base)
    env = os.environ.copy()
    env.pop("MONGREL_BACKGROUND", None)
    env[SECOND_SCREEN_ENV] = str(prefs_path())
    if not IS_WINDOWS:
        env["XDG_DATA_HOME"] = str(data_dir())
    cmd = [str(executable)]
    bundled = ROOT / "mongrel-hub-app.sh"
    if not IS_WINDOWS and Path(executable).resolve() == (ROOT / "flutter-linux" / "mongrel_hub").resolve() and bundled.is_file():
        cmd = ["bash", str(bundled)]
    log_dir = data_dir()
    log_dir.mkdir(parents=True, exist_ok=True)
    with open(log_dir / "second-screen.log", "ab") as log:
        proc = subprocess.Popen(cmd, cwd=str(cwd), env=env, stdin=subprocess.DEVNULL,
                                stdout=log, stderr=subprocess.STDOUT, close_fds=True, **detached())
    pid_path().write_text(str(proc.pid) + "\n", encoding="utf-8")
    print("Opened second screen for " + base)
    return 0


def open_browser(base, path):
    backends, _, _ = find_processes()
    if backends and not hub_is_this_device(base):
        terminate(backends)
    url = base + path
    try:
        if IS_WINDOWS:
            os.startfile(url)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", url], **detached())
        else:
            browser = shutil.which("brave-browser") or shutil.which("xdg-open")
            if not browser:
                raise RuntimeError("No web browser found.")
            cmd = [browser, "--new-window", url] if browser.endswith("brave-browser") else [browser, url]
            subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, **detached())
    except Exception as e:
        return fail("Could not open " + url + ": " + str(e))
    print("Opened " + url)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Open Mongrel Hub as a second screen for a hub on another PC.")
    parser.add_argument("view", nargs="?", default="app", choices=sorted(VIEWS),
                        help="app (default, desktop app), dashboard, mfd, starmap or deck (browser)")
    parser.add_argument("--hub", metavar="URL", help="Hub address on the other PC; saved for next time")
    parser.add_argument("--set-hub", metavar="URL", help="Save the hub address without opening anything")
    parser.add_argument("--show-config", action="store_true", help="Show the saved second-screen settings")
    parser.add_argument("--dry-run", action="store_true", help="Show which hub would be used without opening anything")
    parser.add_argument("--version", action="store_true", help="Show this Mongrel Hub version")
    parser.add_argument("--no-prompt", action="store_true", help="Never ask for the hub address")
    args = parser.parse_args(argv)

    if args.version:
        print(local_version())
        return 0
    if args.show_config:
        data = load_config()
        data["version"] = local_version()
        data["config"] = str(config_path())
        print(json.dumps(data, indent=2))
        return 0
    if args.set_hub:
        url = normalize_hub_url(args.set_hub)
        if not url:
            return fail("Not a valid hub address: " + args.set_hub)
        print("Saved second-screen hub address " + url + " in " + str(save_config(hub_url=url)))
        return 0

    try:
        base, health, note = resolve_hub(args.hub, interactive=not args.no_prompt)
    except ValueError as e:
        return fail(str(e))
    if not base:
        return fail("The Mongrel Hub on the other PC is not reachable (tried " + note + "). "
                    "Check that the other PC is on and its hub is running, or set the address with --hub.")
    if not args.dry_run:
        save_config(last_used=base)
    notice = version_notice(health)
    if notice:
        notify(notice)
    if args.dry_run:
        print("Would open " + args.view + " on " + base + " (" + note + "), version " +
              str(health.get("version")) + ", this device " + local_version())
        return 0
    path = VIEWS[args.view]
    if path is None:
        return open_app(base)
    return open_browser(base, path)


if __name__ == "__main__":
    sys.exit(main())
