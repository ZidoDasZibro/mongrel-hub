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
    "import PIL,pytesseract,requests,mss,pynput;"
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


def win_write_launcher():
    if not win_valid_venv():
        raise RuntimeError("Cannot create the Mongrel Hub launcher because its Python environment is missing.")
    locations = [win_desktop()]
    try:
        locations.append(win_known_folder("A77F5D77-2E2B-44C3-A6A2-ABA601054A51"))  # Start menu Programs
    except Exception:
        pass
    locations.append(ROOT)

    errors = []
    for folder in locations:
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
                    continue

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
    raise RuntimeError("Could not create a Mongrel Hub launcher.\n" + "\n".join(errors))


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
        + f'"{py_bat}" "{root_bat}\\main.py"\r\n'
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

    launcher = win_write_launcher()
    state = {
        "windows_setup": 2,
        "firewall": bool(firewall),
        "launcher": str(launcher),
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

        port = win_running_port()
        if port is not None:
            win_open_browser(port)
        else:
            try:
                WIN_RUNTIME.unlink()
            except FileNotFoundError:
                pass
            env = win_env()
            env["MONGREL_WINDOWS_INSTALL_LAUNCH"] = "1"
            proc = subprocess.Popen(
                [str(win_venv_python()), str(ROOT / "main.py")],
                cwd=str(ROOT), env=env,
                creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
            )
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline:
                port = win_running_port()
                if port is not None:
                    break
                if proc.poll() is not None:
                    break
                time.sleep(0.5)
            if port is None:
                if proc.poll() is None:
                    raise RuntimeError(
                        "Mongrel Hub was installed, but it did not respond within 90 seconds.\n"
                        "Check the Mongrel Hub window, or close it and open the desktop shortcut again."
                    )
                if WIN_ERROR_FLAG.exists():
                    # The launched app already displayed the error.
                    sys.exit(1)
                raise RuntimeError("Mongrel Hub was installed, but the application stopped during startup.")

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
        lines.extend([
            "",
            f"Launcher: {state['launcher']}",
            "Close the Mongrel Hub window to stop the hub.",
        ])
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
            return sock, candidate
        except OSError as e:
            errors.append(f"{candidate}: {e}")
            sock.close()
    raise RuntimeError("Mongrel Hub could not open a local port.\n" + "\n".join(errors))


def win_serve(app, port, reload=False):
    import uvicorn

    sock, actual = win_bind(port)
    config = uvicorn.Config(app, host="0.0.0.0", port=actual, log_config=None if sys.stderr is None else uvicorn.config.LOGGING_CONFIG)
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


def do_setup():
    """Perform the actual setup (must be elevated)."""
    if IS_WINDOWS:
        win_init()
        win_prepare_environment()
        return win_setup(force=True)
    print("Mongrel Hub first-launch setup...")
    MARKER.parent.mkdir(parents=True, exist_ok=True)

    if IS_LINUX:
        run(["dnf", "install", "-y", "avahi", "nss-mdns"])
        run(["systemctl", "enable", "--now", "avahi-daemon"])
        run(["firewall-cmd", "--add-service=mdns", "--permanent"])
        run(["firewall-cmd", "--add-port=80/tcp", "--permanent"])
        run(["firewall-cmd", "--reload"])
        run(["hostnamectl", "set-hostname", "mongrel-hub"])
        run(["systemctl", "restart", "avahi-daemon"])
        py = VENV / "bin/python"
        if py.exists():
            real_py = py.resolve()
            run(["setcap", "cap_net_bind_service=+ep", str(real_py)])
        # Desktop launcher
        home = Path.home()
        if os.getenv("SUDO_USER"):
            import pwd
            home = Path(pwd.getpwnam(os.getenv("SUDO_USER")).pw_dir)
        elif os.getenv("PKEXEC_UID"):
            import pwd
            home = Path(pwd.getpwuid(int(os.getenv("PKEXEC_UID"))).pw_dir)
        desktop = home / "Desktop" / "Mongrel Hub.desktop"
        desktop.parent.mkdir(exist_ok=True)
        icon = ROOT / "static" / "mongrel-logo.png"
        py_exec = VENV / "bin/python"
        launcher = f"""[Desktop Entry]
Name=Mongrel Hub
Comment=Start Mongrel Hub
Exec={py_exec} {ROOT / "main.py"}
Path={ROOT}
Icon={icon}
Terminal=false
Type=Application
Categories=Network;
StartupNotify=true
"""
        desktop.write_text(launcher)
        os.chmod(desktop, 0o755)
        app_dir = home / ".local/share/applications"
        app_dir.mkdir(parents=True, exist_ok=True)
        (app_dir / "mongrel-hub.desktop").write_text(launcher)
        print(f"Launcher: {desktop}")

    MARKER.write_text("done\n")
    # Hand ownership of data/ and launchers back to the real user
    try:
        import pwd
        uid = None
        if os.getenv("PKEXEC_UID"):
            uid = int(os.getenv("PKEXEC_UID"))
        elif os.getenv("SUDO_UID"):
            uid = int(os.getenv("SUDO_UID"))
        elif os.getenv("SUDO_USER"):
            uid = pwd.getpwnam(os.getenv("SUDO_USER")).pw_uid
        if uid is not None:
            user_info = pwd.getpwuid(uid)
            home = Path(user_info.pw_dir)
            # Fix data dir
            for p in [MARKER.parent, MARKER]:
                if p.exists():
                    os.chown(p, uid, user_info.pw_gid)
            # Fix desktop launchers
            for launcher in [
                home / "Desktop" / "Mongrel Hub.desktop",
                home / ".local/share/applications" / "mongrel-hub.desktop",
            ]:
                if launcher.exists():
                    os.chown(launcher, uid, user_info.pw_gid)
            print(f"Ownership restored to uid {uid}")
    except Exception as e:
        print(f"Could not restore ownership: {e}")
    print("Setup complete. Subsequent launches will skip this.")
    print("Open http://mongrel-hub.local from any device on the network.")

def ensure_setup():
    """Call this from main.py. If setup is needed, elevate and do it."""
    if IS_WINDOWS:
        win_init()
        with win_lock():
            win_prepare_environment()
            return win_setup(force=False)
    if not needs_setup():
        return
    if not is_admin():
        print("First launch — requesting elevation for setup...")
        elevate_and_setup()
        sys.exit(0)
    do_setup()

if __name__ == "__main__":
    # When re-launched elevated
    if IS_WINDOWS:
        if "--windows-firewall" in sys.argv[1:]:
            sys.exit(win_firewall_helper())
        win_install_entry()
    elif is_admin():
        do_setup()
    else:
        ensure_setup()
