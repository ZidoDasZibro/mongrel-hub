#!/usr/bin/env python3
"""
Thin wrapper — the real setup lives in setup.py and runs automatically
on the first launch of Mongrel Hub.
"""
import sys

if __name__ == "__main__" and sys.platform == "win32":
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
else:
    from setup import ensure_setup

    if __name__ == "__main__":
        ensure_setup()
        print("Done. You can now launch Mongrel Hub normally.")
