#!/usr/bin/env python3
"""
Mongrel Hub installer entry point.

Windows: delegates to setup.win_install_entry().
Linux/macOS: runs non-root setup by default (venv, dependencies, desktop launcher).
Optional flags on Linux:
  --autostart      Install and enable a user-level systemd service
  --system         Run elevated system setup (mDNS/Avahi, firewall, port 80 setcap)
  --set-hostname   Opt-in with --system: set machine hostname to 'mongrel-hub'
  --reinstall      Rebuild the virtual environment from scratch
"""
import sys

if __name__ == "__main__" and sys.platform == "win32" and "--second-screen" not in sys.argv[1:]:
    try:
        from setup import win_install_entry
    except Exception as error:
        import ctypes
        ctypes.windll.user32.MessageBoxW(
            None,
            "Mongrel Hub could not load its installer.\n"
            "Extract the entire ZIP file and double-click Install Mongrel Hub.bat again.\n\n"
            + str(error),
            "Mongrel Hub",
            0x10 | 0x10000 | 0x40000,
        )
        sys.exit(1)
    win_install_entry()
elif "--second-screen" in sys.argv[1:]:
    from setup import second_screen_setup_cli

    if __name__ == "__main__":
        sys.exit(second_screen_setup_cli(sys.argv[1:]))
else:
    from setup import linux_install_cli

    if __name__ == "__main__":
        sys.exit(linux_install_cli(sys.argv[1:]))
