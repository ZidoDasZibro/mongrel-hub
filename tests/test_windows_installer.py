"""Linux-verifiable tests for the unified Windows installer and archive structure."""
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import launcher
import setup as setup_mod

REPO_ROOT = Path(__file__).resolve().parent.parent


class WindowsInstallerTests(unittest.TestCase):
    def test_install_bat_has_crlf_and_launch_mode(self):
        bat = REPO_ROOT / "Install Mongrel Hub.bat"
        raw = bat.read_bytes()
        self.assertIn(b"\r\n", raw, "Install Mongrel Hub.bat must use CRLF line endings")
        # Ensure no bare LF exists
        self.assertNotIn(b"\n", raw.replace(b"\r\n", b""), "Install Mongrel Hub.bat has bare LF")
        text = raw.decode("ascii")
        self.assertIn("--launch", text)
        self.assertIn("launcher.py", text)
        self.assertIn("install.py", text)

    def test_win_write_launcher_creates_desktop_and_start_menu_idempotently(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "install"
            desktop = Path(tmp) / "Desktop"
            start_menu = Path(tmp) / "Programs"
            root.mkdir()
            desktop.mkdir()
            start_menu.mkdir()

            created = []

            def fake_create(path: Path):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("shortcut", encoding="utf-8")
                created.append(path)

            with mock.patch.object(setup_mod, "ROOT", root), \
                 mock.patch.object(setup_mod, "win_valid_venv", return_value=True), \
                 mock.patch.object(setup_mod, "win_desktop", return_value=desktop), \
                 mock.patch.object(setup_mod, "win_known_folder", return_value=start_menu), \
                 mock.patch.object(setup_mod, "win_create_shortcut", side_effect=fake_create):
                first = setup_mod.win_write_launcher()
                self.assertEqual(first, desktop / "Mongrel Hub.lnk")
                self.assertTrue((desktop / "Mongrel Hub.lnk").is_file())
                self.assertTrue((start_menu / "Mongrel Hub.lnk").is_file())
                # Re-running is idempotent and refreshes both shortcuts
                second = setup_mod.win_write_launcher()
                self.assertEqual(second, desktop / "Mongrel Hub.lnk")
                self.assertEqual(len(created), 4)

    def test_win_install_desktop_app_registers_bundled_flutter_exe(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "mongrel-hub-v1.17.0"
            fw = root / "flutter-windows"
            fw.mkdir(parents=True)
            exe = fw / "mongrel_hub.exe"
            exe.write_bytes(b"MZ")
            cfg_path = Path(tmp) / "launcher.json"

            with mock.patch.object(setup_mod, "ROOT", root), \
                 mock.patch.object(launcher, "IS_WINDOWS", True), \
                 mock.patch.object(launcher, "config_path", return_value=cfg_path):
                registered = setup_mod.win_install_desktop_app()
                self.assertEqual(registered, exe.resolve())
                self.assertTrue(cfg_path.is_file())
                # Re-running is idempotent
                registered2 = setup_mod.win_install_desktop_app()
                self.assertEqual(registered2, exe.resolve())

    def test_win_install_desktop_app_returns_none_when_not_bundled(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "mongrel-hub-dev"
            root.mkdir()
            with mock.patch.object(setup_mod, "ROOT", root):
                self.assertIsNone(setup_mod.win_install_desktop_app())


if __name__ == "__main__":
    unittest.main()

