"""
First-launch setup for Mongrel Hub.

Called automatically from main.py on first run.
Sets up mDNS, port 80, firewall, and desktop launcher, then writes a marker
so it stays out of the way until needed again.
"""

import os
import sys
import subprocess
import platform
import shutil
from pathlib import Path

ROOT = Path(__file__).parent.resolve()
MARKER = ROOT / "data" / ".setup_done"
VENV = ROOT / "venv"
IS_WINDOWS = platform.system() == "Windows"
IS_LINUX = platform.system() == "Linux"

def is_admin():
    if IS_WINDOWS:
        try:
            import ctypes
            return ctypes.windll.shell32.IsUserAnAdmin() != 0
        except Exception:
            return False
    else:
        return os.geteuid() == 0

def needs_setup() -> bool:
    return not MARKER.exists()

def elevate_and_setup():
    """Re-launch this module elevated so setup can run, then exit."""
    script = str(Path(__file__).resolve())
    if IS_WINDOWS:
        return win_elevate_firewall()
    else:
        if shutil.which("pkexec"):
            os.execvp("pkexec", ["pkexec", sys.executable, script])
        os.execvp("sudo", ["sudo", sys.executable, script])

def run(cmd, check=False):
    print(f"  $ {' '.join(cmd)}")
    return subprocess.run(cmd, check=check)

# ---------------------------------------------------------------------------
# Windows installation. Linux continues to use the original flow below.
# ---------------------------------------------------------------------------
import contextlib
import hashlib
import json
import socket
import tempfile
import threading
import time
import traceback

WIN_LOG = ROOT / "data" / "windows-install.log"
WIN_RUNTIME = ROOT / "data" / "windows-runtime.json"
WIN_ERROR_FLAG = ROOT / "data" / ".windows-error-shown"
WIN_STAMP = VENV / ".mongrel-requirements"
_win_logging = False


def win_url(port):
    return "http://127.0.0.1" + ("" if int(port) == 80 else f":{int(port)}")


def win_message(message, error=False, warning=False):
    """Show a visible dialog without requiring terminal input."""
    try:
        print(message, flush=True)
    except Exception:
        pass
    try:
        import ctypes
        flags = 0x00000000 | 0x00010000 | 0x00040000
        flags |= 0x10 if error else (0x30 if warning else 0x40)
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.MessageBoxW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint]
        user32.MessageBoxW.restype = ctypes.c_int
        user32.MessageBoxW(None, str(message), "Mongrel Hub", flags)
    except Exception:
        pass


def win_fail(message):
    try:
        WIN_ERROR_FLAG.parent.mkdir(parents=True, exist_ok=True)
        WIN_ERROR_FLAG.write_text("1", encoding="utf-8")
    except OSError:
        pass
    win_message(f"{message}\n\nLog: {WIN_LOG}", error=True)


class _WinTee:
    encoding = "utf-8"
    errors = "replace"

    def __init__(self, original, logfile):
        self.original = original
        self.logfile = logfile

    def write(self, text):
        try:
            self.logfile.write(text)
            self.logfile.flush()
        except Exception:
            pass
        try:
            if self.original is not None:
                self.original.write(text)
                self.original.flush()
        except Exception:
            pass
        return len(text)

    def flush(self):
        for stream in (self.logfile, self.original):
            try:
                if stream is not None:
                    stream.flush()
            except Exception:
                pass

    def isatty(self):
        return False

    def fileno(self):
        return self.logfile.fileno()


def win_init():
    """Check the extracted folder and enable logging, including under pythonw."""
    global _win_logging
    os.chdir(ROOT)
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    if _win_logging:
        return
    missing = [name for name in ("main.py", "setup.py", "requirements.txt", "modules", "static/index.html")
               if not (ROOT / name).exists()]
    if missing:
        raise RuntimeError(
            "Some Mongrel Hub files are missing: " + ", ".join(missing) +
            ".\nRight-click the downloaded ZIP, choose Extract All, and run the installer from the extracted folder."
        )
    if len(str(ROOT)) > 200:
        raise RuntimeError(
            "The Mongrel Hub folder path is too long for some Windows installations.\n"
            "Extract Mongrel Hub to a shorter folder, for example C:\\MongrelHub, and double-click the installer there."
        )
    try:
        WIN_LOG.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=str(ROOT)):
            pass
        if WIN_LOG.exists() and WIN_LOG.stat().st_size > 5 * 1024 * 1024:
            try:
                os.replace(WIN_LOG, WIN_LOG.with_suffix(".log.old"))
            except OSError:
                pass
        logfile = open(WIN_LOG, "a", encoding="utf-8", errors="replace", buffering=1)
    except OSError as e:
        raise RuntimeError(
            f"Mongrel Hub cannot write to its folder:\n{ROOT}\n\n"
            "Extract the ZIP to a writable folder in your user profile (not Program Files) "
            "and double-click Install Mongrel Hub.bat again.\n\n" + str(e)
        ) from e
    sys.stdout = _WinTee(sys.stdout, logfile)
    sys.stderr = _WinTee(sys.stderr, logfile)
    _win_logging = True
    print(f"\n--- Mongrel Hub Windows: {time.strftime('%Y-%m-%d %H:%M:%S')} ---")


def win_env():
    env = os.environ.copy()
    env.pop("PYTHONHOME", None)
    env.pop("PYTHONPATH", None)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PIP_NO_INPUT"] = "1"
    env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    return env


def win_run(cmd, timeout=120, check=True, quiet=False):
    """Run without a shell, capture output, and stop commands that hang."""
    cmd = [str(c) for c in cmd]
    if not quiet:
        print("  > " + subprocess.list2cmdline(cmd), flush=True)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.Popen(
        cmd, cwd=str(ROOT), env=win_env(), stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", creationflags=flags,
    )
    timed_out = threading.Event()

    def stop():
        timed_out.set()
        try:
            # Kill child processes as well (for example pip build workers).
            taskkill = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "taskkill.exe"
            subprocess.run([str(taskkill), "/PID", str(proc.pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=flags, timeout=10)
        except Exception:
            pass
        try:
            proc.kill()
        except Exception:
            pass

    timer = threading.Timer(timeout, stop)
    timer.daemon = True
    timer.start()
    output = []
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            output.append(line)
            if not quiet:
                print(line, end="", flush=True)
        proc.wait()
    finally:
        timer.cancel()
        if proc.stdout:
            proc.stdout.close()
    text = "".join(output)
    if timed_out.is_set():
        raise RuntimeError(f"A setup step timed out after {timeout} seconds: {Path(cmd[0]).name}")
    if check and proc.returncode != 0:
        tail = "\n".join(text.strip().splitlines()[-12:])
        raise RuntimeError(f"Setup step failed (exit code {proc.returncode}): {Path(cmd[0]).name}\n{tail}")
    return proc.returncode, text


def win_venv_python():
    return VENV / "Scripts" / "python.exe"


def _same_path(a, b):
    return os.path.normcase(os.path.abspath(str(a))) == os.path.normcase(os.path.abspath(str(b)))


def win_in_venv():
    return _same_path(sys.prefix, VENV)


def win_python_info(py):
    py = Path(py)
    if not py.is_file():
        return None
    code = (
        "import sys,json,venv,ensurepip;"
        "print(json.dumps({'version':list(sys.version_info[:2]),'base':getattr(sys,'_base_executable',sys.executable),"
        "'prefix':sys.prefix}))"
    )
    try:
        rc, out = win_run([py, "-E", "-c", code], timeout=20, check=False, quiet=True)
        if rc == 0:
            info = json.loads(out.strip().splitlines()[-1])
            if tuple(info["version"]) >= (3, 10):
                return info
    except Exception:
        pass
    return None


def win_valid_venv():
    info = win_python_info(win_venv_python())
    return bool(info and _same_path(info["prefix"], VENV))


@contextlib.contextmanager
def win_lock():
    """Prevent two double-clicks from modifying the same installation at once."""
    import msvcrt
    lock_path = ROOT / "data" / ".windows-install.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    f = open(lock_path, "a+b")
    acquired = False
    try:
        f.seek(0, os.SEEK_END)
        if f.tell() == 0:
            f.write(b"0")
            f.flush()
        f.seek(0)
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            acquired = True
        except OSError:
            raise RuntimeError("Mongrel Hub setup is already running. Wait for the other setup window to finish.")
        yield
    finally:
        if acquired:
            try:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        f.close()


def win_probe(port):
    """Return True only if this installation's Mongrel Hub answers on the port."""
    import urllib.request
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://127.0.0.1:{int(port)}/api/status", timeout=1.5) as response:
            data = json.loads(response.read().decode("utf-8"))
        return isinstance(data, dict) and data.get("app") == "Mongrel Hub"
    except Exception:
        return False


def win_running_port():
    try:
        state = json.loads(WIN_RUNTIME.read_text(encoding="utf-8"))
        port = int(state["port"])
        if _same_path(state.get("root", ""), ROOT) and win_probe(port):
            return port
    except Exception:
        pass
    return None


def win_requirements_hash():
    return hashlib.sha256((ROOT / "requirements.txt").read_bytes()).hexdigest()


WIN_CHECK_DEPS = (
    "import fastapi,uvicorn,multipart,pydantic,httpx,itsdangerous,grpc;"
    "import PIL,pytesseract,requests,mss,pynput,qrcode;"
    "from importlib.metadata import version;version('sc-telemetry')"
)


def win_deps_ready():
    try:
        if WIN_STAMP.read_text(encoding="utf-8").strip() != win_requirements_hash():
            return False
    except OSError:
        return False
    rc, _ = win_run([win_venv_python(), "-c", WIN_CHECK_DEPS], timeout=60, check=False, quiet=True)
    return rc == 0


def win_powershell():
    base = Path(os.environ.get("SystemRoot", r"C:\Windows"))
    for sub in ("Sysnative", "System32"):
        p = base / sub / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        if p.exists():
            return p
    return None


def win_compatible_python(exclude=None):
    """Reuse the batch bootstrap to locate or install a Python with compatible wheels."""
    ps = win_powershell()
    bat = ROOT / "Install Mongrel Hub.bat"
    if ps and bat.exists():
        with tempfile.TemporaryDirectory(prefix="mongrel-compat-") as tmp:
            result = Path(tmp) / "python.txt"
            env = win_env()
            env.update({
                "MH_SELF": str(bat),
                "MH_ROOT": str(ROOT),
                "MH_FORCE_COMPAT": "1",
                "MH_RESULT": str(result),
                "MH_EXCLUDE_PYTHON": str(exclude or ""),
            })
            command = (
                "$s=[IO.File]::ReadAllText($env:MH_SELF); "
                "$m=[string]([char]35)+' BEGIN-MONGREL-POWERSHELL'; "
                "$i=$s.LastIndexOf($m); & ([scriptblock]::Create($s.Substring($i)))"
            )
            print("Looking for a compatible Python version...", flush=True)
            try:
                subprocess.run(
                    [str(ps), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", command],
                    cwd=str(ROOT), env=env, stdin=subprocess.DEVNULL, timeout=1500,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except (OSError, subprocess.TimeoutExpired) as e:
                print(f"Could not obtain another Python version: {e}")
            if result.exists():
                candidate = result.read_text(encoding="utf-8").strip()
                if candidate and win_python_info(candidate):
                    return candidate
    return None


def win_create_venv(base):
    """Create or repair venv, preserving the previous environment if creation fails."""
    if win_in_venv():
        raise RuntimeError(
            "The existing Mongrel Hub environment needs to be rebuilt.\n"
            "Close Mongrel Hub and double-click Install Mongrel Hub.bat to repair it."
        )
    backup = None
    if VENV.exists():
        backup = ROOT / f"venv.backup-{int(time.time())}-{os.getpid()}"
        try:
            VENV.rename(backup)
        except OSError as e:
            raise RuntimeError(
                "The existing Mongrel Hub environment is in use or cannot be replaced.\n"
                "Close all Mongrel Hub windows and double-click Install Mongrel Hub.bat again."
            ) from e
    try:
        print("Creating Mongrel Hub virtual environment...", flush=True)
        win_run([base, "-m", "venv", VENV], timeout=180)
        if not win_valid_venv():
            raise RuntimeError("The virtual environment was created but its Python cannot start.")
    except Exception:
        if VENV.exists():
            shutil.rmtree(VENV, ignore_errors=True)
        if backup and backup.exists() and not VENV.exists():
            backup.rename(VENV)
        raise
    if backup and backup.exists():
        shutil.rmtree(backup, ignore_errors=True)


def win_install_deps():
    py = win_venv_python()
    try:
        WIN_STAMP.unlink()
    except FileNotFoundError:
        pass
    rc, _ = win_run([py, "-m", "pip", "--version"], timeout=30, check=False, quiet=True)
    if rc != 0:
        win_run([py, "-m", "ensurepip", "--upgrade"], timeout=120)
    # A current pip recognizes newer wheels. Keep the bundled pip if upgrading fails.
    try:
        win_run([py, "-m", "pip", "install", "--no-input", "--upgrade", "pip"], timeout=180, check=False)
    except RuntimeError as e:
        print(f"Continuing with the existing pip: {e}")
    print("Installing Mongrel Hub dependencies...", flush=True)
    win_run([
        py, "-m", "pip", "install", "--no-input", "--only-binary=:all:",
        "--retries", "3", "--timeout", "30", "-r", ROOT / "requirements.txt",
    ], timeout=900)
    win_run([py, "-c", WIN_CHECK_DEPS], timeout=60)
    WIN_STAMP.write_text(win_requirements_hash() + "\n", encoding="utf-8")


def win_prepare_environment():
    valid = win_valid_venv()
    if valid and win_deps_ready():
        return
    if win_running_port() is not None:
        raise RuntimeError(
            "Mongrel Hub is running and its installation needs to be updated.\n"
            "Close the running Mongrel Hub window, then double-click Install Mongrel Hub.bat again."
        )

    if not valid:
        base = sys.executable
        if win_in_venv() or not win_python_info(base):
            base = win_compatible_python()
        if not base:
            raise RuntimeError("No working Python 3.10 or newer was found. Double-click Install Mongrel Hub.bat again.")
        win_create_venv(base)

    try:
        win_install_deps()
        return
    except RuntimeError as first_error:
        print(f"Dependency installation failed: {first_error}")
        info = win_python_info(win_venv_python()) or {}
        version = tuple(info.get("version", sys.version_info[:2]))
        # Retry with a broadly supported Python when the selected version lacks wheels.
        if win_in_venv() and version in ((3, 11), (3, 12), (3, 13)):
            raise RuntimeError(
                "Mongrel Hub could not install its required components.\n"
                "Check your internet connection, close this window, and double-click Install Mongrel Hub.bat again.\n\n"
                + str(first_error)
            ) from first_error

        alternate = None
        if version not in ((3, 11), (3, 12), (3, 13)):
            alternate = win_compatible_python(exclude=info.get("base"))
        if alternate:
            if win_in_venv():
                # The running venv cannot replace itself. Hand the repair to the other interpreter.
                print("Restarting setup with compatible Python...", flush=True)
                raise WinRepairRequired(alternate)
            win_create_venv(alternate)

        try:
            win_install_deps()
        except RuntimeError as second_error:
            raise RuntimeError(
                "Mongrel Hub could not install its required components.\n"
                "Check your internet connection and double-click Install Mongrel Hub.bat again. "
                "The installer uses prebuilt packages and does not require C++ Build Tools.\n\n"
                + str(second_error)
            ) from second_error


class WinRepairRequired(Exception):
    def __init__(self, python):
        super().__init__(python)
        self.python = python


def win_system32(name):
    return str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / name)


def win_firewall_present():
    try:
        rc, _ = win_run(
            [win_system32("netsh.exe"), "advfirewall", "firewall", "show", "rule", "name=Mongrel Hub"],
            timeout=15, check=False, quiet=True,
        )
        return rc == 0
    except Exception:
        return False


def win_firewall_helper():
    """Elevated helper: change only Mongrel Hub firewall rules."""
    netsh = win_system32("netsh.exe")
    result = ROOT / "data" / ".windows-firewall-result"
    try:
        # Remove duplicates left by older installers.
        win_run([netsh, "advfirewall", "firewall", "delete", "rule", "name=Mongrel Hub"],
                timeout=20, check=False, quiet=True)
        win_run([
            netsh, "advfirewall", "firewall", "add", "rule", "name=Mongrel Hub",
            "dir=in", "action=allow", "protocol=TCP", "localport=80,8000",
            "profile=any", "remoteip=localsubnet",
        ], timeout=20)
        result.write_text("ok", encoding="utf-8")
        return 0
    except Exception as e:
        try:
            result.write_text(str(e), encoding="utf-8")
        except OSError:
            pass
        return 1


def win_elevate_firewall():
    """Request UAC only for firewall configuration and wait for the helper."""
    import ctypes
    from ctypes import wintypes

    class SHELLEXECUTEINFOW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("fMask", wintypes.ULONG),
            ("hwnd", wintypes.HWND),
            ("lpVerb", wintypes.LPCWSTR),
            ("lpFile", wintypes.LPCWSTR),
            ("lpParameters", wintypes.LPCWSTR),
            ("lpDirectory", wintypes.LPCWSTR),
            ("nShow", ctypes.c_int),
            ("hInstApp", wintypes.HINSTANCE),
            ("lpIDList", ctypes.c_void_p),
            ("lpClass", wintypes.LPCWSTR),
            ("hkeyClass", wintypes.HKEY),
            ("dwHotKey", wintypes.DWORD),
            ("hIconOrMonitor", wintypes.HANDLE),
            ("hProcess", wintypes.HANDLE),
        ]

    py = win_venv_python()
    info = SHELLEXECUTEINFOW()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x00000040 | 0x00000100 | 0x00000400  # NOCLOSEPROCESS | NOASYNC | FLAG_NO_UI
    info.lpVerb = "runas"
    info.lpFile = str(py)
    info.lpParameters = subprocess.list2cmdline([str(ROOT / "setup.py"), "--windows-firewall"])
    info.lpDirectory = str(ROOT)
    info.nShow = 0

    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(SHELLEXECUTEINFOW)]
    shell32.ShellExecuteExW.restype = wintypes.BOOL
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    ole32 = ctypes.WinDLL("ole32")
    ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    ole32.CoInitializeEx.restype = ctypes.c_long
    initialized = ole32.CoInitializeEx(None, 2) in (0, 1)
    try:
        print("Requesting administrator permission for the Windows firewall rule...", flush=True)
        if not shell32.ShellExecuteExW(ctypes.byref(info)):
            error = ctypes.get_last_error()
            if error == 1223:
                print("Administrator permission was declined. Continuing with local access.")
            else:
                print(f"Could not request administrator permission (Windows error {error}).")
            return False
        if not info.hProcess:
            return False
        try:
            wait = kernel32.WaitForSingleObject(info.hProcess, 60000)
            if wait != 0:
                print("Firewall setup did not finish in time. Continuing with local access.")
                return False
            code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(code)):
                return False
            return code.value == 0
        finally:
            kernel32.CloseHandle(info.hProcess)
    finally:
        if initialized:
            ole32.CoUninitialize()


def _win_guid(value):
    import ctypes
    import uuid
    return (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(value).bytes_le)


def win_known_folder(folder_id):
    import ctypes
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    ole32 = ctypes.WinDLL("ole32")
    guid = _win_guid(folder_id)
    out = ctypes.c_void_p()
    shell32.SHGetKnownFolderPath.argtypes = [
        ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
    ]
    shell32.SHGetKnownFolderPath.restype = ctypes.c_long
    ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    hr = shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(out))
    try:
        if hr != 0 or not out.value:
            raise OSError(f"Could not locate Windows folder (HRESULT {hr}).")
        return Path(ctypes.wstring_at(out.value))
    finally:
        if out.value:
            ole32.CoTaskMemFree(out)


def win_desktop():
    # FOLDERID_Desktop follows OneDrive and other redirected Desktop locations.
    try:
        return win_known_folder("B4BFCC3A-DB2C-424C-B029-7FE99A87C641")
    except Exception:
        try:
            import winreg
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
            ) as key:
                value, _ = winreg.QueryValueEx(key, "Desktop")
                return Path(os.path.expandvars(value))
        except Exception:
            return Path.home() / "Desktop"


def win_shortcut_target():
    # The bootstrap repairs a missing virtual environment before launching the hub.
    bat = ROOT / "Install Mongrel Hub.bat"
    if bat.is_file():
        return str(bat), "--launch"
    return str(win_venv_python()), subprocess.list2cmdline([str(ROOT / "main.py")])


def win_create_shortcut(path):
    """Create a Unicode Windows shortcut through the native IShellLinkW interface."""
    import ctypes

    ole32 = ctypes.WinDLL("ole32")
    ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    ole32.CoInitializeEx.restype = ctypes.c_long
    ole32.CoCreateInstance.argtypes = [
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32,
        ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
    ]
    ole32.CoCreateInstance.restype = ctypes.c_long

    def check(hr):
        if hr < 0:
            raise OSError(f"Windows shortcut operation failed (HRESULT 0x{hr & 0xffffffff:08X}).")

    def call(obj, index, types, *args):
        table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        fn = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)(table[index])
        return fn(obj, *args)

    initialized = ole32.CoInitializeEx(None, 2) in (0, 1)
    link = ctypes.c_void_p()
    persist = ctypes.c_void_p()
    try:
        clsid = _win_guid("00021401-0000-0000-C000-000000000046")
        iid_link = _win_guid("000214F9-0000-0000-C000-000000000046")
        iid_file = _win_guid("0000010B-0000-0000-C000-000000000046")
        check(ole32.CoCreateInstance(ctypes.byref(clsid), None, 1, ctypes.byref(iid_link), ctypes.byref(link)))

        target, arguments = win_shortcut_target()
        check(call(link, 20, [ctypes.c_wchar_p], target))                        # SetPath
        check(call(link, 11, [ctypes.c_wchar_p], arguments))                     # SetArguments
        check(call(link, 9, [ctypes.c_wchar_p], str(ROOT)))                      # SetWorkingDirectory
        check(call(link, 7, [ctypes.c_wchar_p], "Start Mongrel Hub"))            # SetDescription
        check(call(link, 15, [ctypes.c_int], 1))                                # SetShowCmd
        check(call(link, 0, [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)],
                   ctypes.byref(iid_file), ctypes.byref(persist)))             # QueryInterface
        path.parent.mkdir(parents=True, exist_ok=True)
        check(call(persist, 6, [ctypes.c_wchar_p, ctypes.c_int], str(path), 1))  # Save
        if not path.is_file():
            raise OSError(f"Shortcut was not created: {path}")
    finally:
        for obj in (persist, link):
            if obj:
                try:
                    call(obj, 2, [])
                except Exception:
                    pass
        if initialized:
            ole32.CoUninitialize()


def win_install_desktop_app():
    """Register the bundled Windows Flutter desktop app with launcher.py (idempotent)."""
    exe = ROOT / "flutter-windows" / "mongrel_hub.exe"
    if not exe.is_file():
        return None
    try:
        import launcher
        launcher.save_app_config(exe, workdir=exe.parent)
        print(f"Desktop app: {exe}")
    except Exception as e:
        print(f"Could not register desktop app config ({e}); launcher will still auto-detect {exe}.")
    return exe.resolve()


def _win_write_one_shortcut(folder, errors):
    shortcut = folder / "Mongrel Hub.lnk"
    try:
        win_create_shortcut(shortcut)
    except Exception as e:
        errors.append(f"{shortcut}: {e}")
        print(f"Could not create shortcut {shortcut}: {e}")
        # PowerShell is a fallback; pass paths through environment variables, not script text.
        try:
            win_shortcut_powershell(shortcut)
        except Exception as e2:
            errors.append(str(e2))
            try:
                return win_write_batch_launcher(folder)
            except Exception as e3:
                errors.append(str(e3))
                return None

    # Retire the launcher created by the previous installer, if it belongs to this installation.
    old = folder / "Mongrel Hub.bat"
    try:
        if old.is_file():
            content = old.read_text(encoding="utf-8", errors="ignore")
            if str(win_venv_python()) in content and "main.py" in content and len(content) < 2000:
                old.unlink()
    except OSError:
        pass
    print(f"Launcher: {shortcut}")
    return shortcut


def win_write_launchers():
    """Create Desktop and Start Menu shortcuts pointing at Install Mongrel Hub.bat --launch."""
    if not win_valid_venv():
        raise RuntimeError("Cannot create the Mongrel Hub launcher because its Python environment is missing.")
    primary_folders = []
    try:
        primary_folders.append(win_desktop())
    except Exception:
        pass
    try:
        start_menu = win_known_folder("A77F5D77-2E2B-44C3-A6A2-ABA601054A51")  # Start menu Programs
        if start_menu not in primary_folders:
            primary_folders.append(start_menu)
    except Exception:
        pass

    errors = []
    created = []
    for folder in primary_folders:
        path = _win_write_one_shortcut(folder, errors)
        if path is not None:
            created.append(path)

    if not created:
        fallback = _win_write_one_shortcut(ROOT, errors)
        if fallback is not None:
            created.append(fallback)

    if not created:
        raise RuntimeError("Could not create a Mongrel Hub launcher.\n" + "\n".join(errors))
    return created


def win_write_launcher():
    return win_write_launchers()[0]


def win_shortcut_powershell(path):
    import base64
    ps = win_powershell()
    if not ps:
        raise RuntimeError("PowerShell is unavailable.")
    script = (
        "$ErrorActionPreference='Stop';"
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:MH_LINK);"
        "$s.TargetPath=$env:MH_TARGET;"
        "$s.Arguments=$env:MH_ARGS;"
        "$s.WorkingDirectory=$env:MH_WORKDIR;"
        "$s.Description='Start Mongrel Hub';"
        "$s.Save();"
    )
    env = win_env()
    env.update({
        "MH_LINK": str(path),
        "MH_TARGET": win_shortcut_target()[0],
        "MH_ARGS": win_shortcut_target()[1],
        "MH_WORKDIR": str(ROOT),
    })
    encoded = base64.b64encode(script.encode("utf-16le")).decode("ascii")
    subprocess.run(
        [str(ps), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded],
        env=env, cwd=str(ROOT), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        timeout=30, check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if not path.is_file():
        raise RuntimeError("PowerShell did not create the shortcut.")


def win_write_batch_launcher(folder):
    # Last-resort launcher. Escape percent signs, which cmd.exe expands even inside quotes.
    root = str(ROOT)
    py = str(win_venv_python())
    if not (root + py).isascii():
        import ctypes
        def short(value):
            buf = ctypes.create_unicode_buffer(32768)
            n = ctypes.windll.kernel32.GetShortPathNameW(value, buf, len(buf))
            return buf.value if n else value
        root, py = short(root), short(py)
    root_bat = root.replace("%", "%%")
    py_bat = py.replace("%", "%%")
    content = (
        "@echo off\r\n"
        "setlocal DisableDelayedExpansion\r\n"
        + ("chcp 65001 >nul\r\n" if not (root + py).isascii() else "")
        + f'cd /d "{root_bat}"\r\n'
        + f'"{py_bat}" "{root_bat}\\launcher.py"\r\n'
    )
    path = folder / "Mongrel Hub.bat"
    path.write_bytes(content.encode("utf-8"))
    print(f"Launcher: {path}")
    return path


def win_read_state():
    try:
        state = json.loads(MARKER.read_text(encoding="utf-8"))
        if isinstance(state, dict) and state.get("windows_setup") == 2:
            return state
    except (OSError, ValueError):
        pass
    return None


def win_setup(force=False):
    """Finish Windows setup as the current user; elevate only the firewall helper."""
    state = win_read_state()
    if state and not force:
        launcher = state.get("launcher")
        if launcher and Path(launcher).is_file():
            return state
        state["launcher"] = str(win_write_launcher())
        MARKER.write_text(json.dumps(state, indent=2), encoding="utf-8")
        return state

    firewall = False
    if state and state.get("firewall") and win_firewall_present():
        firewall = True
    else:
        try:
            if is_admin():
                firewall = win_firewall_helper() == 0
            else:
                firewall = win_elevate_firewall()
        except Exception as e:
            print(f"Firewall setup failed: {e}")

    desktop_app = win_install_desktop_app()
    launchers = win_write_launchers()
    state = {
        "windows_setup": 2,
        "firewall": bool(firewall),
        "launcher": str(launchers[0]),
        "launchers": [str(p) for p in launchers],
        "desktop_app": str(desktop_app) if desktop_app else "",
        "root": str(ROOT),
    }
    MARKER.parent.mkdir(parents=True, exist_ok=True)
    temp = MARKER.with_name(".setup_done.tmp")
    temp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    os.replace(temp, MARKER)
    return state


def win_lan_urls(port):
    urls = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            # UDP connect selects the local interface; no packet needs to be sent.
            s.connect(("192.0.2.1", 9))
            ip = s.getsockname()[0]
        if ip and not ip.startswith("127."):
            urls.append(f"http://{ip}" + ("" if int(port) == 80 else f":{int(port)}"))
    except OSError:
        pass
    return urls


def win_open_browser(port):
    import webbrowser
    try:
        if not webbrowser.open(win_url(port)):
            os.startfile(win_url(port))
    except Exception as e:
        print(f"Could not open the browser automatically: {e}. Open {win_url(port)}")


def win_report_exception():
    error = sys.exc_info()[1]
    try:
        traceback.print_exc()
    except Exception:
        pass
    win_fail(str(error) or error.__class__.__name__)


def win_install_entry():
    try:
        win_init()
        try:
            WIN_ERROR_FLAG.unlink()
        except FileNotFoundError:
            pass
        with win_lock():
            win_prepare_environment()
            print("Checking Mongrel Hub components...", flush=True)
            modules = [
                "telemetry", "fleet", "map_module", "mining", "org", "inventory",
                "config", "live_map", "systems", "hologram", "ops", "refinery", "extras",
                "blueprint_farmer", "ship_models", "scanner_router",
                "beacons", "layout", "updater", "groups", "mode_switch",
                "ship_layouts", "deck_layout", "deck_api", "mining_yield", "prices", "actions", "pairing",
                "starter_layouts", "sessions", "mining_advice",
            ]
            check = "import importlib\n" + "\n".join(
                f"importlib.import_module('modules.{name}')" for name in modules
            )
            win_run([win_venv_python(), "-c", check], timeout=90)
            state = win_setup(force=True)

        import launcher
        requested = launcher.parse_port(os.getenv("MONGREL_PORT", "80"))
        with launcher.launch_lock():
            port = launcher.ensure_backend(requested, prepared=True)
        launcher.open_client(port)

        data_log = ROOT / "data" / "backend.log"
        lines = [
            "Mongrel Hub is installed and running.",
            "",
            f"Open: {win_url(port)}",
        ]
        if state.get("firewall") and port in (80, 8000):
            for url in win_lan_urls(port):
                lines.append(f"Other devices on your network: {url}")
        else:
            lines.extend([
                "",
                "Local access works. Access from other devices may be blocked because the firewall rule "
                "was not added or this port is different from 80/8000.",
                "To retry firewall setup, double-click Install Mongrel Hub.bat again.",
            ])
        launcher_list = state.get("launchers") or [state["launcher"]]
        lines.append("")
        if state.get("desktop_app"):
            lines.append(f"Desktop app: {state['desktop_app']}")
        for lp in launcher_list:
            lines.append(f"Shortcut: {lp}")
        lines.append(f"Mongrel Hub runs in the background. Log: {data_log}")
        win_message("\n".join(lines), warning=not state.get("firewall"))
    except WinRepairRequired as repair:
        win_delegate_repair(repair.python)
    except SystemExit:
        raise
    except KeyboardInterrupt:
        win_fail("Installation was cancelled. Double-click Install Mongrel Hub.bat to try again.")
        sys.exit(1)
    except Exception:
        win_report_exception()
        sys.exit(1)


def win_delegate_repair(python):
    # Start a separate installer after this process exits, releasing the venv executable.
    # The helper waits for this process before running the installer.
    helper = (
        "import ctypes,subprocess,sys,os\n"
        "k=ctypes.WinDLL('kernel32',use_last_error=True)\n"
        "k.OpenProcess.restype=ctypes.c_void_p\n"
        "h=k.OpenProcess(0x00100000,False,int(sys.argv[1]))\n"
        "if h:\n"
        " k.WaitForSingleObject.argtypes=[ctypes.c_void_p,ctypes.c_uint32]\n"
        " k.WaitForSingleObject(h,30000)\n"
        " k.CloseHandle.argtypes=[ctypes.c_void_p]\n"
        " k.CloseHandle(h)\n"
        "subprocess.call([sys.executable,sys.argv[2]],cwd=sys.argv[3])\n"
    )
    subprocess.Popen(
        [python, "-c", helper, str(os.getpid()), str(ROOT / "install.py"), str(ROOT)],
        cwd=str(ROOT), env=win_env(),
        creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
    )
    sys.exit(0)


def win_prepare_main():
    """Prepare a Windows launch and switch to the hub's own virtual environment."""
    win_init()
    try:
        WIN_ERROR_FLAG.unlink()
    except FileNotFoundError:
        pass

    port = win_running_port()
    if port is not None:
        print(f"Mongrel Hub is already running at {win_url(port)}")
        if os.getenv("MONGREL_BACKGROUND") != "1":
            win_open_browser(port)
        sys.exit(0)

    try:
        with win_lock():
            win_prepare_environment()
            win_setup(force=False)
    except WinRepairRequired as repair:
        win_delegate_repair(repair.python)

    if not win_in_venv():
        # os.execv on Windows does not keep the parent waiting; use a child process instead.
        py = str(win_venv_python())
        proc = subprocess.Popen(
            [py, str(ROOT / "main.py")] + sys.argv[1:],
            cwd=str(ROOT), env=win_env(),
        )
        try:
            rc = proc.wait()
        except KeyboardInterrupt:
            rc = proc.wait()
        sys.exit(rc)

    try:
        import ctypes
        ctypes.windll.kernel32.SetConsoleTitleW("Mongrel Hub - close this window to stop")
    except Exception:
        pass


def win_bind(port):
    ports = [port]
    for candidate in (8000, 8001, 8002, 8003, 8004, 8005):
        if candidate not in ports:
            ports.append(candidate)
    errors = []
    for candidate in ports:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind(("0.0.0.0", candidate))
            sock.listen(128)
            sock.set_inheritable(True)
            if candidate != port:
                print(f"Port {port} is unavailable. Using port {candidate} instead.")
            if os.getenv("MONGREL_BACKGROUND") == "1":
                import launcher
                launcher.record_runtime(candidate)
            return sock, candidate
        except OSError as e:
            errors.append(f"{candidate}: {e}")
            sock.close()
            if candidate == port:
                import launcher
                existing = launcher.find_running(port)
                if existing is not None:
                    print(f"Mongrel Hub is already running at {launcher.hub_url(existing)}. No second backend started.")
                    if os.getenv("MONGREL_BACKGROUND") != "1":
                        launcher.open_client(existing)
                    sys.exit(0)
    raise RuntimeError("Mongrel Hub could not open a local port.\n" + "\n".join(errors))


def win_serve(app, port, reload=False):
    import uvicorn

    sock, actual = win_bind(port)
    config = uvicorn.Config(app, host="0.0.0.0", port=actual, log_config=None if sys.stderr is None else uvicorn.config.LOGGING_CONFIG, timeout_graceful_shutdown=5)
    server = uvicorn.Server(config)
    stopped = threading.Event()

    def announce():
        while not stopped.is_set():
            if server.started:
                try:
                    WIN_RUNTIME.write_text(
                        json.dumps({"port": actual, "pid": os.getpid(), "root": str(ROOT)}),
                        encoding="utf-8",
                    )
                except OSError:
                    pass
                print(f"Mongrel Hub is running at {win_url(actual)}", flush=True)
                for url in win_lan_urls(actual):
                    print(f"Other devices on your network: {url}", flush=True)
                if os.getenv("MONGREL_BACKGROUND") == "1":
                    return
                print("Close this window to stop Mongrel Hub.", flush=True)
                win_open_browser(actual)
                return
            stopped.wait(0.2)

    thread = threading.Thread(target=announce, daemon=True)
    thread.start()
    try:
        server.run(sockets=[sock])
    finally:
        stopped.set()
        try:
            sock.close()
        except OSError:
            pass
        try:
            state = json.loads(WIN_RUNTIME.read_text(encoding="utf-8"))
            if state.get("pid") == os.getpid():
                WIN_RUNTIME.unlink()
        except Exception:
            pass
    if not server.started:
        raise RuntimeError("Mongrel Hub stopped before the web server started.")


def _linux_lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 80))
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def _linux_real_user():
    """Return (uid, gid, home_path) for the invoking user even when elevated via sudo/pkexec."""
    import pwd
    uid = None
    if os.getenv("PKEXEC_UID"):
        uid = int(os.getenv("PKEXEC_UID"))
    elif os.getenv("SUDO_UID"):
        uid = int(os.getenv("SUDO_UID"))
    elif os.getenv("SUDO_USER"):
        uid = pwd.getpwnam(os.getenv("SUDO_USER")).pw_uid
    if uid is not None:
        info = pwd.getpwuid(uid)
        return info.pw_uid, info.pw_gid, Path(info.pw_dir)
    info = pwd.getpwuid(os.getuid())
    return info.pw_uid, info.pw_gid, Path(info.pw_dir)


def linux_install_venv(reinstall: bool = False):
    """Create or update ./venv and install requirements.txt (idempotent, non-root)."""
    req = ROOT / "requirements.txt"
    if not req.exists():
        raise RuntimeError(f"requirements.txt not found in {ROOT}")
    venv_py = VENV / "bin" / "python"
    stamp = VENV / ".requirements.sha256"

    if reinstall and VENV.exists():
        print("Removing existing virtual environment...")
        shutil.rmtree(VENV)

    if not venv_py.exists():
        print(f"Creating virtual environment at {VENV}...")
        subprocess.check_call([sys.executable, "-m", "venv", str(VENV)])

    req_hash = hashlib.sha256(req.read_bytes()).hexdigest()
    old_hash = stamp.read_text(encoding="utf-8").strip() if stamp.exists() else ""
    if old_hash != req_hash:
        print("Installing Python dependencies from requirements.txt...")
        subprocess.check_call([str(venv_py), "-m", "pip", "install", "--upgrade", "pip", "--quiet"])
        subprocess.check_call([str(venv_py), "-m", "pip", "install", "-r", str(req)])
        stamp.write_text(req_hash + "\n", encoding="utf-8")
    else:
        print("Python dependencies are already up to date.")
    return venv_py


def linux_install_desktop_launcher(home: Path, uid: int = None, gid: int = None):
    """Install user desktop launcher (no root required)."""
    icon = ROOT / "static" / "mongrel-logo.png"
    launcher_sh = ROOT / "mongrel-hub.sh"
    exec_cmd = str(launcher_sh) if launcher_sh.exists() else f"{VENV / 'bin/python'} {ROOT / 'main.py'}"
    launcher = f"""[Desktop Entry]
Name=Mongrel Hub
Comment=Open Mongrel Hub
Exec={exec_cmd}
Path={ROOT}
Icon={icon}
Terminal=false
Type=Application
Categories=Network;
StartupNotify=true
"""
    written = []
    app_dir = home / ".local" / "share" / "applications"
    app_dir.mkdir(parents=True, exist_ok=True)
    app_file = app_dir / "mongrel-hub.desktop"
    app_file.write_text(launcher, encoding="utf-8")
    os.chmod(app_file, 0o755)
    written.append(app_file)

    backend_exec = f"{exec_cmd} --backend" if launcher_sh.exists() else exec_cmd
    backend_launcher = launcher.replace("Name=Mongrel Hub\n", "Name=Mongrel Hub Backend\n", 1)
    backend_launcher = backend_launcher.replace("Comment=Open Mongrel Hub", "Comment=Start only the Mongrel Hub backend")
    backend_launcher = backend_launcher.replace(f"Exec={exec_cmd}\n", f"Exec={backend_exec}\n", 1)
    backend_file = app_dir / "mongrel-hub-backend.desktop"
    backend_file.write_text(backend_launcher, encoding="utf-8")
    os.chmod(backend_file, 0o755)
    written.append(backend_file)

    desktop_dir = home / "Desktop"
    if desktop_dir.is_dir():
        desk_file = desktop_dir / "Mongrel Hub.desktop"
        desk_file.write_text(launcher, encoding="utf-8")
        os.chmod(desk_file, 0o755)
        written.append(desk_file)

    if uid is not None and gid is not None and is_admin():
        for p in written:
            try:
                os.chown(p, uid, gid)
            except OSError:
                pass
    return written



SECOND_SCREEN_NAME = "Mongrel Hub \u2013 Second Screen (PC)"


def linux_install_second_screen(home: Path, hub: str = None):
    """Install the optional second-screen shortcut in the menu and on the desktop."""
    import second_screen
    if hub:
        url = second_screen.normalize_hub_url(hub)
        if not url:
            raise RuntimeError(f"Not a valid hub address: {hub}")
        second_screen.save_config(hub_url=url)
        print(f"Second-screen hub address: {url}")
    script = ROOT / "mongrel-hub-second-screen.sh"
    icon = ROOT / "static" / "mongrel-logo.png"
    entry = f"""[Desktop Entry]
Version=1.0
Type=Application
Name={SECOND_SCREEN_NAME}
Comment=Show and control the live Mongrel Hub on another PC
Exec={script}
Path={ROOT}
Icon={icon}
Terminal=false
Categories=Network;
Actions=MFD;Starmap;Deck;

[Desktop Action MFD]
Name=Open compact MFD in browser
Exec={script} mfd

[Desktop Action Starmap]
Name=Open 3D starmap in browser
Exec={script} starmap

[Desktop Action Deck]
Name=Open deck controls in browser
Exec={script} deck
"""
    written = []
    app_dir = home / ".local" / "share" / "applications"
    app_dir.mkdir(parents=True, exist_ok=True)
    targets = [app_dir / "mongrel-hub-second-screen.desktop"]
    desktop_dir = home / "Desktop"
    if desktop_dir.is_dir():
        targets.append(desktop_dir / "Mongrel Hub - Second Screen (PC).desktop")
    for target in targets:
        target.write_text(entry, encoding="utf-8")
        os.chmod(target, 0o755)
        written.append(target)
    return written


def win_second_screen_shortcut(path: Path):
    """Create a Windows shortcut that starts second-screen mode."""
    import base64
    ps = win_powershell()
    if not ps:
        raise RuntimeError("PowerShell is unavailable.")
    bat = ROOT / "Install Mongrel Hub.bat"
    script = (
        "$ErrorActionPreference='Stop';"
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:MH_LINK);"
        "$s.TargetPath=$env:MH_TARGET;"
        "$s.Arguments=$env:MH_ARGS;"
        "$s.WorkingDirectory=$env:MH_WORKDIR;"
        "$s.Description='Show a Mongrel Hub on another PC';"
        "$icon=$env:MH_ICON;"
        "if ($icon) { $s.IconLocation=$icon };"
        "$s.Save();"
    )
    exe = ROOT / "flutter-windows" / "mongrel_hub.exe"
    env = win_env()
    env.update({
        "MH_LINK": str(path),
        "MH_TARGET": str(bat),
        "MH_ARGS": "--second-screen",
        "MH_WORKDIR": str(ROOT),
        "MH_ICON": (str(exe) + ",0") if exe.is_file() else "",
    })
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = base64.b64encode(script.encode("utf-16le")).decode("ascii")
    subprocess.run(
        [str(ps), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded],
        env=env, cwd=str(ROOT), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        timeout=30, check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if not path.is_file():
        raise RuntimeError(f"Shortcut was not created: {path}")
    return path


def win_install_second_screen(hub: str = None):
    """Create the optional second-screen shortcuts on the Desktop and in the Start Menu."""
    import second_screen
    if hub:
        url = second_screen.normalize_hub_url(hub)
        if not url:
            raise RuntimeError(f"Not a valid hub address: {hub}")
        second_screen.save_config(hub_url=url)
        print(f"Second-screen hub address: {url}")
    folders = []
    for getter in (win_desktop, lambda: win_known_folder("A77F5D77-2E2B-44C3-A6A2-ABA601054A51")):
        try:
            folder = getter()
            if folder not in folders:
                folders.append(folder)
        except Exception:
            pass
    created = []
    for folder in folders or [ROOT]:
        try:
            created.append(win_second_screen_shortcut(folder / "Mongrel Hub - Second Screen (PC).lnk"))
        except Exception as e:
            print(f"Could not create second-screen shortcut in {folder}: {e}")
    if not created:
        raise RuntimeError("Could not create the second-screen shortcut.")
    return created


def second_screen_setup_cli(argv):
    """Install the optional second-screen shortcut (Linux and Windows). Does not start a backend."""
    import argparse
    parser = argparse.ArgumentParser(description="Add the Mongrel Hub second-screen shortcut")
    parser.add_argument("--second-screen", action="store_true")
    parser.add_argument("--hub", metavar="URL", help="Address of the Mongrel Hub on the other PC")
    args = parser.parse_args(argv)
    if args.hub and not args.second_screen:
        parser.error("--hub requires --second-screen")
    hub = args.hub
    if not hub and sys.stdin and sys.stdin.isatty():
        try:
            hub = input("Address of the Mongrel Hub on the other PC (e.g. http://192.168.1.20), empty to detect it automatically: ").strip()
        except (EOFError, KeyboardInterrupt):
            hub = ""
    if IS_WINDOWS:
        win_init()
        if not win_valid_venv():
            with win_lock():
                win_prepare_environment()
        written = win_install_second_screen(hub or None)
    else:
        if not args.hub and hub:
            pass
        written = linux_install_second_screen(Path.home(), hub or None)
        written = linux_install_desktop_launcher(Path.home()) + written
    for item in written:
        print(f"Shortcut: {item}")
    print("Second screen mode is ready. It never starts this device's own backend.")
    return 0


def linux_install_autostart(home: Path = None):
    """Install and enable a generic user-level systemd service for Mongrel Hub."""
    if home is None:
        home = Path.home()
    unit_dir = home / ".config" / "systemd" / "user"
    unit_dir.mkdir(parents=True, exist_ok=True)
    unit_path = unit_dir / "mongrel-hub.service"
    venv_py = VENV / "bin" / "python"
    unit_text = f"""[Unit]
Description=Mongrel Hub Local Client
After=network-online.target

[Service]
Type=simple
WorkingDirectory={ROOT}
Environment=MONGREL_SKIP_SETUP=1
ExecStart={venv_py} {ROOT / "main.py"}
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
"""
    unit_path.write_text(unit_text, encoding="utf-8")
    print(f"Installed user systemd unit: {unit_path}")
    if shutil.which("systemctl") and not is_admin():
        r1 = subprocess.run(["systemctl", "--user", "daemon-reload"], check=False)
        r2 = subprocess.run(["systemctl", "--user", "enable", "mongrel-hub.service"], check=False)
        if r1.returncode == 0 and r2.returncode == 0:
            print("Enabled mongrel-hub.service for login autostart.")
            print("  Start now:   systemctl --user start mongrel-hub.service")
            print("  Check logs:  journalctl --user -u mongrel-hub.service -f")
        else:
            print("Note: could not talk to user systemd (no active user session). Enable later with:")
            print("  systemctl --user daemon-reload && systemctl --user enable --now mongrel-hub.service")
    return unit_path


def linux_uninstall_autostart(home: Path = None):
    """Disable and remove the user-level systemd service."""
    if home is None:
        home = Path.home()
    unit_path = home / ".config" / "systemd" / "user" / "mongrel-hub.service"
    if shutil.which("systemctl") and not is_admin():
        subprocess.run(["systemctl", "--user", "disable", "--now", "mongrel-hub.service"], check=False)
    if unit_path.exists():
        unit_path.unlink()
        print(f"Removed {unit_path}")
    else:
        print(f"No user systemd unit found at {unit_path}")
    if shutil.which("systemctl") and not is_admin():
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=False)


def _linux_print_summary(port80_ready: bool = False):
    lan_ip = _linux_lan_ip()
    real_py = (VENV / "bin" / "python").resolve() if (VENV / "bin" / "python").exists() else Path(sys.executable).resolve()
    port_note = "" if port80_ready else ":8000"
    print("\n=== Mongrel Hub Linux Setup Complete ===")
    print(f"  Install dir:    {ROOT}")
    print(f"  Start command:  {ROOT / 'mongrel-hub.sh'}")
    print(f"  Local URL:      http://127.0.0.1{port_note}")
    if lan_ip:
        print(f"  LAN URL:        http://{lan_ip}{port_note}  (use this on Android/tablet)")
    if not port80_ready:
        print("\nOptional: to bind port 80 without root (so URLs need no :8000), run once:")
        print(f"  sudo setcap cap_net_bind_service=+ep {real_py}")
        if shutil.which("firewall-cmd"):
            print("  sudo firewall-cmd --add-port=80/tcp --add-port=8000-8005/tcp --permanent && sudo firewall-cmd --reload")
        elif shutil.which("ufw"):
            print("  sudo ufw allow 80/tcp && sudo ufw allow 8000:8005/tcp")
    print("")


def _linux_has_port80_cap() -> bool:
    py = VENV / "bin" / "python"
    target = py.resolve() if py.exists() else Path(sys.executable).resolve()
    if shutil.which("getcap"):
        r = subprocess.run(["getcap", str(target)], capture_output=True, text=True, check=False)
        if "cap_net_bind_service" in (r.stdout or ""):
            return True
    try:
        val = int(Path("/proc/sys/net/ipv4/ip_unprivileged_port_start").read_text().strip())
        if val <= 80:
            return True
    except Exception:
        pass
    return False


def do_setup(set_hostname: bool = False):
    """Perform elevated system setup (Avahi/mDNS, firewall, port 80 setcap)."""
    if IS_WINDOWS:
        win_init()
        win_prepare_environment()
        return win_setup(force=True)
    print("Mongrel Hub Linux system setup...")
    MARKER.parent.mkdir(parents=True, exist_ok=True)

    if IS_LINUX:
        if shutil.which("dnf"):
            run(["dnf", "install", "-y", "avahi", "nss-mdns"])
        elif shutil.which("apt-get"):
            run(["apt-get", "install", "-y", "avahi-daemon", "libnss-mdns"])
        elif shutil.which("pacman"):
            run(["pacman", "-S", "--noconfirm", "--needed", "avahi", "nss-mdns"])
        else:
            print("  Note: unknown package manager — install avahi / nss-mdns manually if you want .local mDNS.")

        if shutil.which("systemctl"):
            run(["systemctl", "enable", "--now", "avahi-daemon"])

        if shutil.which("firewall-cmd"):
            run(["firewall-cmd", "--add-service=mdns", "--permanent"])
            run(["firewall-cmd", "--add-port=80/tcp", "--permanent"])
            run(["firewall-cmd", "--add-port=8000-8005/tcp", "--permanent"])
            run(["firewall-cmd", "--reload"])
        elif shutil.which("ufw"):
            run(["ufw", "allow", "5353/udp"])
            run(["ufw", "allow", "80/tcp"])
            run(["ufw", "allow", "8000:8005/tcp"])

        if set_hostname and shutil.which("hostnamectl"):
            print("Setting system hostname to 'mongrel-hub' (--set-hostname was requested)...")
            run(["hostnamectl", "set-hostname", "mongrel-hub"])
            if shutil.which("systemctl"):
                run(["systemctl", "restart", "avahi-daemon"])
        else:
            print("  Skipping hostname change (pass --set-hostname if you want to rename this PC to 'mongrel-hub').")

        py = VENV / "bin" / "python"
        real_py = py.resolve() if py.exists() else Path(sys.executable).resolve()
        if shutil.which("setcap"):
            run(["setcap", "cap_net_bind_service=+ep", str(real_py)])
        else:
            print("  Note: setcap not found; hub will automatically fall back to ports 8000-8005.")

        uid, gid, home = _linux_real_user()
        written = linux_install_desktop_launcher(home, uid=uid, gid=gid)
        for p in written:
            print(f"Launcher: {p}")

        MARKER.write_text("done\n", encoding="utf-8")
        if is_admin():
            for p in (MARKER.parent, MARKER):
                try:
                    os.chown(p, uid, gid)
                except OSError:
                    pass

    print("System setup complete.")


def linux_install_cli(argv=None) -> int:
    """Non-root-by-default Linux installer CLI (used by install.py and setup.py)."""
    import argparse
    parser = argparse.ArgumentParser(description="Mongrel Hub Linux installer")
    parser.add_argument("--reinstall", action="store_true", help="Rebuild ./venv from scratch")
    parser.add_argument("--no-venv", action="store_true", help="Skip venv creation/dependency install")
    parser.add_argument("--autostart", action="store_true", help="Install and enable user systemd autostart service")
    parser.add_argument("--uninstall-autostart", action="store_true", help="Remove user systemd autostart service")
    parser.add_argument("--system", action="store_true", help="Run elevated system setup (Avahi/mDNS, firewall, port 80 setcap)")
    parser.add_argument("--set-hostname", action="store_true", help="Opt-in with --system: rename this machine to 'mongrel-hub'")
    parser.add_argument("--app", metavar="PATH", help="Save the Flutter desktop app path for the launcher")
    parser.add_argument("--app-workdir", metavar="DIR", help="Working directory for --app")
    args = parser.parse_args(argv if argv is not None else [])

    if args.uninstall_autostart:
        linux_uninstall_autostart()
        return 0

    if args.app_workdir and not args.app:
        parser.error("--app-workdir requires --app")
    if args.app:
        import launcher
        if is_admin():
            uid, gid, home = _linux_real_user()
            home = Path(home)
            config = launcher.save_app_config(args.app, args.app_workdir, path=launcher.config_path(home))
            for item in (config.parent, config):
                os.chown(item, uid, gid)
        else:
            config = launcher.save_app_config(args.app, args.app_workdir)
        print(f"Desktop app configuration: {config}")

    if not args.no_venv and not is_admin():
        linux_install_venv(reinstall=args.reinstall)

    if args.system:
        if not is_admin():
            cmd = [sys.executable, str(Path(__file__).resolve()), "--system", "--no-venv"]
            if args.set_hostname:
                cmd.append("--set-hostname")
            if shutil.which("pkexec"):
                os.execvp("pkexec", ["pkexec"] + cmd)
            os.execvp("sudo", ["sudo"] + cmd)
        do_setup(set_hostname=args.set_hostname)
    else:
        MARKER.parent.mkdir(parents=True, exist_ok=True)
        MARKER.write_text("done\n", encoding="utf-8")
        written = linux_install_desktop_launcher(Path.home())
        for p in written:
            print(f"Launcher: {p}")

    if args.autostart:
        linux_install_autostart()

    _linux_print_summary(port80_ready=_linux_has_port80_cap())
    return 0


def ensure_setup():
    """Call this from main.py or install.py."""
    if IS_WINDOWS:
        win_init()
        with win_lock():
            win_prepare_environment()
            return win_setup(force=False)
    return linux_install_cli([])


if __name__ == "__main__":
    if "--second-screen" in sys.argv[1:]:
        sys.exit(second_screen_setup_cli(sys.argv[1:]))
    if IS_WINDOWS:
        if "--windows-firewall" in sys.argv[1:]:
            sys.exit(win_firewall_helper())
        win_install_entry()
    else:
        sys.exit(linux_install_cli(sys.argv[1:]))
