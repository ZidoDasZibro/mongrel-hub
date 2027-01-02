#!/usr/bin/env python3
"""Open Mongrel Hub on Linux and Windows without starting a duplicate backend."""
import argparse
import contextlib
import http.client
import json
import os
import platform
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
IS_WINDOWS = platform.system() == "Windows"
STANDARD_PORTS = [80, 8000, 8001, 8002, 8003, 8004, 8005]
DATA = ROOT / "data"
LOG = DATA / "backend.log"
RUNTIME = DATA / "launcher-runtime.json"


def unique(values):
    return list(dict.fromkeys(values))


def parse_port(value):
    try:
        port = int(value)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError(f"Invalid port: {value}")
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError(f"Invalid port: {value}")
    return port


def candidate_ports(requested):
    """Normal launches share the default ports; a custom port is a dedicated test instance."""
    if requested not in STANDARD_PORTS:
        return [requested]
    return unique([requested] + STANDARD_PORTS)


def _get_json(port, path, timeout=1.5):
    conn = http.client.HTTPConnection("127.0.0.1", int(port), timeout=timeout)
    try:
        conn.request("GET", path)
        response = conn.getresponse()
        if response.status != 200:
            return None
        return json.loads(response.read(1024 * 1024).decode("utf-8"))
    except (OSError, ValueError, http.client.HTTPException):
        return None
    finally:
        conn.close()


def is_hub(port):
    health = _get_json(port, "/api/health")
    if not isinstance(health, dict) or health.get("ok") is not True or "version" not in health:
        return False
    # The health response alone is fairly generic; confirm that this is Mongrel Hub.
    status = _get_json(port, "/api/status")
    return isinstance(status, dict) and status.get("app") == "Mongrel Hub"


def find_running(requested):
    ports = candidate_ports(requested)
    # Prefer the requested port, which is usually the running service.
    if is_hub(ports[0]):
        return ports[0]
    rest = ports[1:]
    if not rest:
        return None
    with ThreadPoolExecutor(max_workers=len(rest)) as pool:
        for port, found in zip(rest, pool.map(is_hub, rest)):
            if found:
                return port
    return None


def hub_url(port):
    return f"http://127.0.0.1:{int(port)}/"


def record_runtime(port):
    """Tell the launcher which port its background backend selected."""
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        temp = RUNTIME.with_name(f".launcher-runtime-{os.getpid()}.tmp")
        temp.write_text(json.dumps({"port": int(port), "pid": os.getpid()}), encoding="utf-8")
        os.replace(temp, RUNTIME)
    except OSError:
        pass


def config_path(home=None):
    if home is not None:
        return Path(home) / ".config" / "mongrel-hub" / "launcher.json"
    if IS_WINDOWS and os.getenv("APPDATA"):
        base = Path(os.environ["APPDATA"])
    else:
        base = Path(os.getenv("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    return base / "mongrel-hub" / "launcher.json"


def load_config():
    path = config_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        print(f"Could not read launcher configuration {path}: {e}", file=sys.stderr)
        return {}


def save_app_config(app, workdir=None, path=None):
    app_path = Path(app).expanduser().resolve()
    if not usable(app_path):
        raise RuntimeError(f"Mongrel Hub desktop app is not an executable file: {app_path}")
    data = {"app": str(app_path)}
    if workdir:
        work_path = Path(workdir).expanduser().resolve()
        if not work_path.is_dir():
            raise RuntimeError(f"Desktop app working directory does not exist: {work_path}")
        data["workdir"] = str(work_path)
    path = Path(path) if path else config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return path


def usable(path):
    try:
        return Path(path).is_file() and (IS_WINDOWS or os.access(path, os.X_OK))
    except OSError:
        return False


def find_app():
    """Return (executable, working directory), or None to use the web dashboard."""
    config = load_config()
    saved = config.get("app")
    override = os.getenv("MONGREL_HUB_APP", "").strip()
    for configured in (override, saved):
        if not configured or not isinstance(configured, str):
            continue
        path = Path(configured).expanduser()
        if usable(path):
            path = path.absolute()
            cwd = path.parent
            if configured == saved and isinstance(config.get("workdir"), str):
                work = Path(config["workdir"]).expanduser()
                if work.is_dir():
                    cwd = work
            return path, cwd
        print(f"Configured desktop app not found: {path}. Looking for another client.", file=sys.stderr)

    home = Path.home()
    candidates = []
    if IS_WINDOWS:
        exe = "mongrel_hub.exe"
        relative = Path("build/windows/x64/runner/Release") / exe
        candidates += [
            ROOT / "flutter-windows" / exe,
            ROOT / "flutter-app" / relative,
            ROOT.parent / "mongrel-hub-flutter" / relative,
        ]
        if os.getenv("LOCALAPPDATA"):
            local = Path(os.environ["LOCALAPPDATA"])
            candidates += [
                local / "MongrelHub" / "flutter-windows" / exe,
                local / "Programs" / "MongrelHub" / exe,
            ]
    else:
        exe = "mongrel_hub"
        relative = Path("build/linux/x64/release/bundle") / exe
        candidates += [
            ROOT / "flutter-linux" / exe,
            ROOT / "flutter-app" / relative,
            ROOT.parent / "mongrel-hub-flutter" / relative,
            home / ".local/share/mongrel-hub/flutter-linux" / exe,
            home / ".local/opt/mongrel-hub-flutter" / exe,
            home / ".local/bin" / exe,
        ]
    for path in candidates:
        if usable(path):
            return path, path.parent
    return None


def detached_options():
    if IS_WINDOWS:
        return {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)
                | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
    return {"start_new_session": True}


def spawn(cmd, cwd=None, env=None, output=None):
    return subprocess.Popen(
        [str(c) for c in cmd],
        cwd=str(cwd or ROOT),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=output if output is not None else subprocess.DEVNULL,
        stderr=subprocess.STDOUT if output is not None else subprocess.DEVNULL,
        close_fds=True,
        **detached_options(),
    )


@contextlib.contextmanager
def launch_lock():
    DATA.mkdir(parents=True, exist_ok=True)
    with open(DATA / ".launcher.lock", "a+b") as f:
        if IS_WINDOWS:
            f.seek(0, os.SEEK_END)
            if f.tell() == 0:
                f.write(b"0")
                f.flush()
        deadline = time.monotonic() + 120
        while True:
            try:
                if IS_WINDOWS:
                    import msvcrt
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise RuntimeError("Another Mongrel Hub launcher is still starting. Try again in a moment.")
                time.sleep(0.2)
        try:
            yield
        finally:
            if IS_WINDOWS:
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def backend_python():
    py = ROOT / "venv" / ("Scripts/python.exe" if IS_WINDOWS else "bin/python")
    return py if py.is_file() else Path(sys.executable)


def ensure_backend(requested, skip_setup=False, prepared=False):
    """Return a healthy port. Caller must hold launch_lock()."""
    existing = find_running(requested)
    if existing is not None:
        print(f"Mongrel Hub is already running at {hub_url(existing)}")
        return existing

    env = os.environ.copy()
    if IS_WINDOWS:
        import setup
        if not prepared:
            setup.win_init()
            with setup.win_lock():
                setup.win_prepare_environment()
                setup.win_setup(force=False)
        env = setup.win_env()
    else:
        env["MONGREL_SKIP_SETUP"] = "1"

    env["MONGREL_BACKGROUND"] = "1"
    env["PYTHONUNBUFFERED"] = "1"
    DATA.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(FileNotFoundError):
        RUNTIME.unlink()
    try:
        if LOG.exists() and LOG.stat().st_size > 5 * 1024 * 1024:
            os.replace(LOG, LOG.with_suffix(".log.old"))
    except OSError:
        pass

    cmd = [backend_python(), ROOT / "main.py", "--port", str(requested)]
    if skip_setup:
        cmd.append("--skip-setup")
    with open(LOG, "ab") as log:
        log.write(f"\n--- Starting Mongrel Hub: {time.strftime('%Y-%m-%d %H:%M:%S')} ---\n".encode())
        log.flush()
        proc = spawn(cmd, cwd=ROOT, env=env, output=log)

    deadline = time.monotonic() + (180 if IS_WINDOWS else 60)
    while time.monotonic() < deadline:
        try:
            state = json.loads(RUNTIME.read_text(encoding="utf-8"))
            port = int(state["port"])
            if is_hub(port):
                print(f"Mongrel Hub started in the background at {hub_url(port)} (log: {LOG})")
                return port
        except (OSError, ValueError, KeyError, TypeError):
            pass
        if is_hub(requested):
            return requested
        if proc.poll() is not None:
            existing = find_running(requested)
            if existing is not None:
                return existing
            raise RuntimeError(f"Mongrel Hub stopped during startup (exit code {proc.returncode}). See {LOG}")
        time.sleep(0.25)
    raise RuntimeError(f"Mongrel Hub did not respond in time. See {LOG}")


def open_client(port, dry_run=False, web=False):
    url = hub_url(port)
    app = None if web else find_app()
    if app:
        executable, cwd = app
        cmd = [str(executable)]
        bundled = ROOT / "mongrel-hub-app.sh"
        if not IS_WINDOWS and executable == ROOT / "flutter-linux" / "mongrel_hub" and bundled.is_file():
            cmd = ["bash", str(bundled)]
        if dry_run:
            print(f"Dry run: would open desktop app: {executable} (working directory: {cwd}; hub: {url})")
            return
        # Do not pass backend-only settings to the client.
        env = os.environ.copy()
        env.pop("MONGREL_BACKGROUND", None)
        try:
            spawn(cmd, cwd=cwd, env=env)
            print(f"Opened Mongrel Hub desktop app: {executable}")
            return
        except OSError as e:
            print(f"Could not open the desktop app: {e}. Opening the web dashboard instead.", file=sys.stderr)

    if dry_run:
        print(f"Dry run: would open web dashboard: {url}")
        return

    env = os.environ.copy()
    env.pop("MONGREL_BACKGROUND", None)
    try:
        if os.getenv("BROWSER"):
            browser = os.environ["BROWSER"]
            if browser == "echo":
                print(url)
                return
            import webbrowser
            if webbrowser.open(url):
                return
        if IS_WINDOWS:
            os.startfile(url)
        elif sys.platform == "darwin":
            spawn(["open", url], env=env)
        elif shutil.which("xdg-open"):
            spawn(["xdg-open", url], env=env)
        else:
            import webbrowser
            if not webbrowser.open(url):
                raise RuntimeError("No web browser found.")
        print(f"Opened web dashboard: {url}")
    except Exception as e:
        raise RuntimeError(f"Could not open the web dashboard: {e}. Open {url} manually.")


def notify_error(message):
    print(message, file=sys.stderr)
    if os.getenv("MONGREL_HUB_DRY_RUN") == "1":
        return
    if IS_WINDOWS:
        import setup
        setup.win_fail(message)
    elif shutil.which("notify-send") and (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")):
        with contextlib.suppress(Exception):
            subprocess.run(["notify-send", "-u", "critical", "Mongrel Hub", message],
                           timeout=5, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Open Mongrel Hub without starting a duplicate backend.")
    parser.add_argument("--port", type=parse_port, default=None)
    parser.add_argument("--backend", action="store_true", help="Start only the background backend")
    parser.add_argument("--console", action="store_true", help="Run the backend in this terminal for debugging")
    parser.add_argument("--web", action="store_true", help="Open the web dashboard even if the desktop app is installed")
    parser.add_argument("--skip-setup", action="store_true", help="Skip first-launch setup checks")
    parser.add_argument("--dry-run", action="store_true", help="Show what would happen without starting anything")
    parser.add_argument("--check", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--configure-app", metavar="PATH", help="Save the Flutter desktop app path")
    parser.add_argument("--app-workdir", metavar="DIR", help="Working directory for --configure-app")
    parser.add_argument("--second-screen", nargs="?", const="app", default=None,
                        choices=["app", "dashboard", "mfd", "starmap", "deck"],
                        help="Second screen mode: show a hub on another PC without starting this device's backend")
    parser.add_argument("--hub", metavar="URL", help="With --second-screen: address of the hub on the other PC")
    parser.add_argument("--set-hub", metavar="URL", help="With --second-screen: save the other PC's hub address")
    parser.add_argument("--show-config", action="store_true", help="With --second-screen: show saved second-screen settings")
    parser.add_argument("--version", action="store_true", help="Show the Mongrel Hub version")
    args, extra = parser.parse_known_args(argv)
    if extra and args.second_screen is None and not args.version:
        parser.error("unrecognized arguments: " + " ".join(extra))

    try:
        if args.version:
            import second_screen
            print(second_screen.local_version())
            return 0
        if args.second_screen is not None or args.set_hub or args.show_config:
            import second_screen
            forwarded = [args.second_screen or "app", *extra]
            if args.hub:
                forwarded += ["--hub", args.hub]
            if args.set_hub:
                forwarded += ["--set-hub", args.set_hub]
            if args.show_config:
                forwarded.append("--show-config")
            if args.dry_run or os.getenv("MONGREL_HUB_DRY_RUN") == "1":
                forwarded.append("--dry-run")
            return second_screen.main(forwarded)

        # Local use: close a second-screen window first so it is not mistaken for the local app.
        if not (args.dry_run or os.getenv("MONGREL_HUB_DRY_RUN") == "1"):
            try:
                import second_screen
                second_screen.close_second_screen_app()
            except Exception:
                pass

        requested = args.port if args.port is not None else parse_port(os.getenv("MONGREL_PORT", "80"))
        dry = args.dry_run or os.getenv("MONGREL_HUB_DRY_RUN") == "1"

        if args.configure_app:
            if args.dry_run or dry:
                print(f"Dry run: would save desktop app configuration to {config_path()}")
                return 0
            print(f"Saved desktop app configuration: {save_app_config(args.configure_app, args.app_workdir)}")
            return 0
        if args.app_workdir:
            raise RuntimeError("--app-workdir requires --configure-app.")

        if args.check:
            return 0 if find_running(requested) is not None else 1

        if dry:
            port = find_running(requested)
            if port is not None:
                print(f"Dry run: reusing Mongrel Hub at {hub_url(port)}; no backend started.")
            else:
                print(f"Dry run: no Mongrel Hub running; would start backend on port {requested}.")
                port = requested
            if args.backend or args.console:
                print("Dry run: backend only; no client opened.")
            else:
                open_client(port, dry_run=True, web=args.web)
            return 0

        if IS_WINDOWS:
            import setup
            setup.win_init()
            with contextlib.suppress(FileNotFoundError):
                setup.WIN_ERROR_FLAG.unlink()

        with launch_lock():
            if args.console:
                existing = find_running(requested)
                if existing is not None:
                    print(f"Mongrel Hub is already running at {hub_url(existing)}. No second backend started.")
                    return 0
                cmd = [str(backend_python()), str(ROOT / "main.py"), "--port", str(requested)]
                if args.skip_setup:
                    cmd.append("--skip-setup")
            else:
                port = ensure_backend(requested, skip_setup=args.skip_setup)

        if args.console:
            env = os.environ.copy()
            if not IS_WINDOWS:
                env["MONGREL_SKIP_SETUP"] = "1"
            return subprocess.call(cmd, cwd=str(ROOT), env=env)

        if not args.backend:
            open_client(port, web=args.web)
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception as e:
        if IS_WINDOWS:
            import setup
            if isinstance(e, setup.WinRepairRequired):
                setup.win_delegate_repair(e.python)
        message = str(e) or e.__class__.__name__
        if isinstance(e, argparse.ArgumentTypeError):
            print(message, file=sys.stderr)
            return 2
        notify_error(message)
        return 1


if __name__ == "__main__":
    sys.exit(main())
