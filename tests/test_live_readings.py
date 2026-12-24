"""Stale hardware must not freeze the independent Windows readings or session peaks."""
from types import SimpleNamespace
import unittest
from unittest import mock

import overlay
from test_overlay_helpers import _FakeLabel, _sample_data, _update_ui_app


class LiveReadingTests(unittest.TestCase):
    def setUp(self):
        self.app = _update_ui_app()
        self.app.health_label = mock.Mock()
        self.app._check_alerts = mock.Mock()
        self.now = 100
        self.clock = mock.patch.object(overlay.time, "monotonic", side_effect=lambda: self.now)
        self.clock.start()
        self.addCleanup(self.clock.stop)
        self.memory = mock.patch.object(overlay.psutil, "virtual_memory", return_value=SimpleNamespace(
            percent=50, used=8 * 2**30, total=16 * 2**30))
        self.memory.start()
        self.addCleanup(self.memory.stop)
        self.volume = dict(name="C:", used_pct=91, free_bytes=9 * 2**30, total_bytes=100 * 2**30)
        self.app._volume_snapshot = (self.now, dict(volumes=[self.volume], volume_errors=[]))

    def test_capacity_expires_while_waiting_for_the_first_hardware_sample(self):
        app = self.app
        app.sensor_data = {}
        app.update_ui()
        self.assertEqual(app.rows["disk_0_usage"].options["text"], "91.0%")
        self.now += overlay.VOLUME_STALE_SECONDS + 1
        app._check_alerts.reset_mock()
        app.update_ui()
        self.assertNotIn("disk_0_usage", app.rows)
        self.assertFalse(any("91%" in message for message in app.health_messages))
        app._check_alerts.assert_not_called()
        app._volume_snapshot = (self.now, dict(volumes=[dict(self.volume, used_pct=35)]))
        app.update_ui()
        self.assertEqual(app.rows["disk_0_usage"].options["text"], "35.0%")

    def test_unavailable_hardware_keeps_capacity_row_and_independent_peaks(self):
        app = self.app
        for key in ("detail_peak_temps", "detail_peak_usage", "detail_free_space"):
            app.rows[key] = _FakeLabel()
        app.sensor_data = dict(_sample_data(), cpu_temp=66, cpu_load=86, gpu_load=92, gpu_vram_pct=83)
        app._sensor_sample_time = self.now
        app.update_ui()
        usage = app.rows["disk_0_usage"]
        self.now += overlay.SENSOR_STALE_SECONDS + 1
        app._volume_snapshot = (self.now, dict(volumes=[dict(self.volume, used_pct=95, free_bytes=5 * 2**30)]))
        app.update_ui()
        self.assertEqual(app.rows["cpu_temp"].options["text"], "--")
        self.assertIs(app.rows["disk_0_usage"], usage)
        self.assertEqual(usage.options["text"], "95.0%")
        self.assertEqual(app.rows["detail_free_space"].options["text"], "C: 5.0 GiB")
        self.assertEqual(app.rows["detail_peak_temps"].options["text"], "CPU 66°C")
        peaks = app.rows["detail_peak_usage"].options["text"]
        for value in ("CPU 86%", "GPU 92%", "VRAM 83%", "RAM 50%", "VOLUME 95%"):
            self.assertIn(value, peaks)
        app.reset_peaks()
        app.update_ui()
        self.assertEqual(app.rows["detail_peak_temps"].options["text"], "--")
        self.assertNotIn("GPU", app.rows["detail_peak_usage"].options["text"])

    def test_invalid_sensor_times_cannot_refresh_an_old_critical_reading(self):
        app = self.app
        app._volume_snapshot = None
        app.sensor_data = dict(_sample_data(), cpu_temp=95)
        for stamp in (float("nan"), float("inf"), 101, True, "100"):
            with self.subTest(stamp=stamp):
                app._sensor_sample_time = stamp
                app.update_ui()
                self.assertEqual(app.rows["cpu_temp"].options["text"], "--")
                self.assertFalse(getattr(app, "_ui_refresh_failures", 0))
                self.assertIsNone(app.peaks["cpu_temp"])
                app._check_alerts.assert_not_called()

    def test_alert_cooldown_does_not_follow_wall_clock_changes(self):
        app = self.app
        app.alerts_enabled = True
        app._last_alert_time = 0
        app._ALERT_COOLDOWN = 60
        with mock.patch.object(overlay.threading, "Thread") as sound, mock.patch.object(overlay.time, "time") as wall:
            for self.now, wall.return_value, count in ((100, 1000, 1), (110, 8000, 1), (160, 800, 2)):
                overlay.OverlayApp._check_alerts(app, {"cpu_temp": 95})
                self.assertEqual(sound.call_count, count)

    def test_free_space_distinguishes_a_full_volume_from_a_small_remaining_balance(self):
        readings = [dict(name="C:", free_bytes=0), dict(name="D:", free_bytes=5000),
                    dict(name="E:", free_bytes=15 * 2**29), dict(name="F:", free_bytes=float("nan")),
                    dict(name="G:", total_bytes=10, free_bytes=11), dict(name="H:", total_bytes=0, free_bytes=0)]
        self.assertEqual(overlay._format_free_space(readings), "C: 0.0 GiB  D: <0.1 GiB  E: 7.5 GiB")
        self.assertEqual(overlay._format_free_space([]), "--")

    def test_fresh_arm_drive_temperatures_still_warn_when_telemetry_fails(self):
        app = self.app
        app._windows_only = True
        app.sensor_data = {"error": "Native counters unavailable"}
        app._volume_snapshot = (self.now, dict(volumes=[
            dict(self.volume, disk_number=2, device_name="SSD", temp=70, used_pct=25)]))
        app.update_ui()
        self.assertEqual(app.peaks["disk_temp"], 70)
        self.assertTrue(any("70°C" in message for message in app.health_messages))
        app._check_alerts.assert_called_once()
        self.now += overlay.VOLUME_STALE_SECONDS + 1
        app.update_ui()
        self.assertFalse(any("70°C" in message for message in app.health_messages))
        app._check_alerts.assert_called_once()
        self.assertEqual(app.peaks["disk_temp"], 70)

    def test_native_disk_only_uses_the_current_volume_sample(self):
        app = self.app
        app._windows_only = True
        disk = dict(name="SSD", disk_number=2, temp=70)
        app.sensor_data = dict(_sample_data(), disks=[disk], cpu_temp=35, gpu_core_temp=40)
        app._sensor_sample_time = self.now
        app._volume_snapshot = (self.now, dict(volumes=[
            dict(self.volume, disk_number=2, device_name="SSD", temp=30, used_pct=25)]))
        app.update_ui()
        self.assertEqual(app.rows["disk_0"].options["text"], "30°C")
        self.assertFalse(any("70°C" in message for message in app.health_messages))
        self.assertEqual(app.peaks["disk_temp"], 30)
        self.now += overlay.VOLUME_STALE_SECONDS + 1
        app._sensor_sample_time = self.now
        app.update_ui()
        self.assertEqual(app.disk_labels, [])
        self.assertEqual(app.peaks["disk_temp"], 30)
