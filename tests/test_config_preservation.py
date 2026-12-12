"""Startup, interactive saves and shutdown against disposable overlay configs."""
import json
import os
import stat
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import overlay


class ConfigPreservationTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "overlay_config.json"
        paths = mock.patch.multiple(overlay, CONFIG_PATH=str(self.path),
                                    LOG_PATH=str(self.path.with_name("HeatMap.log")))
        paths.start()
        self.addCleanup(paths.stop)

    def start_without_window(self):
        app = overlay.OverlayApp.__new__(overlay.OverlayApp)
        with (
            mock.patch.object(overlay, "windows_only_mode", return_value=False),
            mock.patch.object(overlay, "require_hardware_access", return_value="full"),
            mock.patch.object(overlay, "is_pawnio_driver_installed", return_value=True),
            mock.patch.object(overlay, "_supported_case_fan_board", return_value=False),
            mock.patch.object(overlay.tk, "Tk", side_effect=RuntimeError("window reached")),
            self.assertRaisesRegex(RuntimeError, "window reached"),
        ):
            app._initialize()
        return app

    def assert_read_only_until_exit(self, app, original):
        app.status_label = mock.Mock()
        app._driver_status = overlay.SENSOR_STATUS_DRIVER_MISSING
        app._refresh_runtime_status()
        self.assertIn("read-only", app.status_label.config.call_args.kwargs["text"])
        app.config["x"] = 177
        ok, message = app._save_config()
        app.root = mock.Mock()
        app.root.tk.call.return_value = ()
        app.root.winfo_rootx.return_value = 200
        app.root.winfo_rooty.return_value = 300
        app.peek_enabled = False
        with mock.patch.object(app, "_stop_fan_workers"), mock.patch.object(overlay, "release_single_instance"):
            app.quit()
        self.assertEqual(self.path.read_bytes(), original)
        self.assertFalse(ok)
        self.assertIn("read-only", message)
        self.assertIn("read-only", overlay.STATUS_TEXT[app._current_runtime_status()])

    def test_invalid_document_survives_saves_and_quit(self):
        for original in (b'{"x": 17,', b'["wrong root"]'):
            with self.subTest(original=original), self.assertLogs("HeatMap", level="WARNING"):
                self.path.write_bytes(original)
                self.assert_read_only_until_exit(self.start_without_window(), original)

    def test_read_failure_is_not_first_run_even_if_stat_cannot_see_file(self):
        original = b'{"x": 451, "custom": true}'
        self.path.write_bytes(original)
        with (
            mock.patch.object(overlay.os.path, "exists", return_value=False),
            mock.patch("builtins.open", side_effect=PermissionError("read denied")),
            self.assertLogs("HeatMap", level="WARNING"),
        ):
            app = self.start_without_window()
        self.assert_read_only_until_exit(app, original)

    def test_missing_link_target_is_not_a_new_installation(self):
        # Simulate the dangling link on Windows without requiring symlink privileges.
        original = b'{"x": 85}'
        self.path.write_bytes(original)
        real_lstat = os.lstat

        def inspect(path, *args, **kwargs):
            if Path(path) == self.path:
                return mock.Mock(st_mode=stat.S_IFLNK, st_nlink=1)
            return real_lstat(path, *args, **kwargs)

        with (
            mock.patch.object(os, "lstat", side_effect=inspect),
            mock.patch("builtins.open", side_effect=FileNotFoundError),
        ):
            app = self.start_without_window()
        self.assert_read_only_until_exit(app, original)

    def test_save_does_not_detach_an_existing_linked_config(self):
        self.path.write_bytes(b'{"x": 128}')
        linked = self.path.with_name("shared.json")
        os.link(self.path, linked)
        ok, _ = overlay.save_config({"x": 66})
        self.assertFalse(ok)
        self.assertTrue(self.path.samefile(linked))
        self.assertEqual(self.path.read_bytes(), b'{"x": 128}')

    def test_config_staging_never_replaces_or_cleans_an_existing_file(self):
        other = self.path.with_name(self.path.name + ".occupied.tmp")
        other.write_bytes(b"other writer")
        with mock.patch.object(overlay.uuid, "uuid4", return_value=mock.Mock(hex="occupied")):
            ok, _ = overlay.save_config({"x": 66})
        self.assertFalse(ok)
        self.assertFalse(self.path.exists())
        self.assertEqual(other.read_bytes(), b"other writer")

    def test_failed_or_unavailable_backup_keeps_old_profile_on_disk(self):
        original = b'{"case_fans_enabled": true, "custom": 9}'
        for failure in (mock.patch.object(overlay.shutil, "copy2", side_effect=OSError("disk full")),
                        mock.patch.object(overlay, "_back_up_case_fan_config", return_value=None)):
            self.path.write_bytes(original)
            with self.subTest(failure=failure.attribute), failure, self.assertLogs("HeatMap", level="WARNING"):
                app = self.start_without_window()
                self.assertFalse(app.config["case_fans_enabled"])
                self.assert_read_only_until_exit(app, original)

    def test_successful_backup_allows_retirement_and_later_edits(self):
        original = b'{"case_fans_enabled": true, "custom": 9}'
        self.path.write_bytes(original)
        with self.assertLogs("HeatMap", level="WARNING"):
            app = self.start_without_window()
        backup, = self.path.parent.glob("config-before-board-change-*.json")
        self.assertEqual(backup.read_bytes(), original)
        self.assertFalse(json.loads(self.path.read_bytes())["case_fans_enabled"])
        app.config["x"] = 177
        self.assertTrue(app._save_config()[0])
        self.assertEqual(json.loads(self.path.read_bytes())["x"], 177)

    def test_first_run_and_single_field_repairs_remain_writable(self):
        app = self.start_without_window()
        self.assertTrue(app._save_config()[0])
        self.assertEqual(json.loads(self.path.read_bytes()), overlay._default_config())
        self.path.write_bytes(b'{"x": true, "y": 207, "custom": 9}')
        with self.assertLogs("HeatMap", level="WARNING"):
            app = self.start_without_window()
        self.assertTrue(app._save_config()[0])
        self.assertEqual(json.loads(self.path.read_bytes()), dict(overlay._default_config(), y=207, custom=9))
