"""Use the existing offscreen Tk fixture, with no live sensors or controllers."""
from types import SimpleNamespace
import time
import unittest
from unittest import mock

import overlay
from compact_view import ActivityHistory
from test_layout_audit import mapped_layout_app
from test_ui_layout import TkTestCase, settle_layout


class HistoryTests(unittest.TestCase):
    def test_history_has_real_time_gaps_and_no_duplicate_samples(self):
        history = ActivityHistory()
        for stamp, value in [(0, 100), (1, 25), (2, 10), (2, 15), (3, None), (4, 30),
                             (5, float("nan")), (6, 40), (60, 0), (61, 100)]:
            history.record(stamp, dict(cpu_load=value, gpu_load=True, ram_pct=200))
        self.assertEqual(list(history.segments("cpu_load", 61)),
                         [[(1, 25), (2, 15)], [(4, 30)], [(6, 40)], [(60, 0), (61, 100)]])
        self.assertEqual(list(history.segments("gpu_load", 61)), [])
        self.assertEqual(list(history.segments("ram_pct", 61)), [])
        self.assertEqual(list(history.segments("cpu_load", 122)), [])
        for index in range(1000):
            history.record(130 + index / 100, dict(cpu_load=50))
        self.assertLessEqual(len(history.samples), 128)

    def test_compact_is_opt_in_and_only_accepts_a_boolean(self):
        for setting in (False, True, 1, "true", None):
            with self.subTest(setting=setting):
                cfg, errors = overlay._normalize_config({"compact_enabled": setting}, overlay._default_config())
                self.assertIs(cfg["compact_enabled"], setting is True)
                self.assertEqual(errors, [] if type(setting) is bool else ["compact_enabled"])


class CompactViewTests(TkTestCase):
    def setUp(self):
        access = mock.patch.object(overlay, "require_hardware_access", return_value="full")
        access.start()
        self.addCleanup(access.stop)

    def publish(self, app, **changes):
        app.sensor_data = dict(overlay._empty_sensor_data(), cpu_load=10, cpu_temp=53, gpu_temp=69,
                               gpu_core_temp=69, gpu_load=100, gpu_load_source="Driver activity",
                               ram_used_gb=101.2, ram_total_gb=256, ram_pct=40)
        app.sensor_data.update(changes)
        app._sensor_sample_time = time.monotonic()
        app.update_ui()
        self.assertEqual(app._ui_refresh_failures, 0)

    def test_clicking_header_during_deferred_layout_keeps_readings_alerts_and_details(self):
        with mapped_layout_app(height=720) as (app, _area):
            app.toggle_details()
            app.peek_visible = True
            self.publish(app, gpu_hotspot_temp=110)
            self.assertIsNotNone(app._layout_iterator)
            before = app.root.winfo_height()
            app.view_button.event_generate("<Button-1>")
            settle_layout(app)
            self.assertTrue(app.config["compact_enabled"])
            self.assertTrue(app.peek_visible)
            self.assertTrue(app.compact_view.winfo_ismapped())
            self.assertFalse(app.content.winfo_ismapped())
            self.assertLess(app.root.winfo_height(), before)
            self.assertEqual(app.compact_view.values["gpu_load"].cget("text"), "100% drv")
            self.assertEqual(app.compact_view.values["ram_gb"].cget("text"), "101.2 GiB")
            self.assertEqual(app.health_label.cget("fg"), "#f87171")
            self.assertIn("GPU Hotspot", app.health_label.cget("text"))
            self.assertTrue(app.health_label.winfo_ismapped())
            self.publish(app, cpu_temp=89, gpu_hotspot_temp=88)
            settle_layout(app)
            self.assertEqual(app.compact_view.values["cpu_temp"].cget("fg"), "#f87171")
            menu, index = app._menu_idx["details"]
            self.assertEqual(menu.entrycget(index, "label"), "Show details")
            menu.invoke(index)
            settle_layout(app)
            self.assertFalse(app.config["compact_enabled"])
            self.assertTrue(app.details_frame.winfo_ismapped())
            self.assertIn("HOT 110°C", app.rows["detail_peak_temps"].cget("text"))
            self.assertEqual(menu.entrycget(index, "label"), "Details: ON")

    def test_mapped_numbers_plots_and_header_fit_on_both_backends(self):
        for scaling, width, native in ((1.333, 640, False), (2.0, 480, True), (2.666, 300, False)):
            with self.subTest(scale=scaling), mapped_layout_app(
                    scaling, width=width, height=640, windows_only=native) as (app, area):
                self.publish(app, thermal_zones=[{"name": "TZ01", "temp": 53}])
                app.toggle_compact()
                settle_layout(app)
                view = app.compact_view
                self.assertLessEqual(app.root.winfo_width(), width)
                self.assertLessEqual(app.root.winfo_height(), 640)
                self.assertFalse(app._content_overflow)
                for label in [*view.values.values(), *app.header.winfo_children()]:
                    self.assertTrue(label.winfo_ismapped(), label.cget("text"))
                    self.assertLessEqual(label.winfo_rootx() + label.winfo_width(), area[1][2])
                    font = overlay.tkfont.Font(root=label, font=label.cget("font"))
                    self.assertGreaterEqual(label.winfo_width(), font.measure(label.cget("text")))
                for chart in view.charts.values():
                    self.assertGreaterEqual(len(chart.find_all()), 2)
                    self.assertGreater(chart.winfo_width(), 30)
                    self.assertLessEqual(chart.winfo_y() + chart.winfo_height(), app.canvas.winfo_height())
                size = app.root.winfo_width(), app.root.winfo_height()
                self.publish(app, cpu_temp=62, gpu_load=1, thermal_zones=[{"name": "TZ01", "temp": 53}])
                settle_layout(app)
                self.assertEqual((app.root.winfo_width(), app.root.winfo_height()), size)
                self.assertGreaterEqual(len(view.charts["cpu_load"].find_all()), 3)
                self.publish(app, cpu_temp=72, thermal_zones=[{"name": "TZ01", "temp": 53}])
                settle_layout(app)
                self.assertGreater(app.root.winfo_height(), size[1])
                self.assertIn("CPU 72°C", app.health_label.cget("text"))

    def test_stale_readings_and_pause_clear_live_values_without_overwriting_settings(self):
        with mapped_layout_app(windows_only=True) as (app, _area):
            app._config_read_only = True
            with mock.patch.object(overlay, "save_config") as save:
                app.toggle_compact()
                self.publish(app, cpu_temp=None, gpu_temp=None)
                settle_layout(app)
                values = app.compact_view.values
                self.assertEqual(values["cpu_temp"].cget("text"), "--")
                self.assertEqual(values["cpu_load"].cget("text"), "10%")
                self.assertEqual(values["gpu_temp"].cget("text"), "--")
                app._sensor_sample_time -= overlay.SENSOR_STALE_SECONDS + 1
                with mock.patch.object(overlay.psutil, "virtual_memory", return_value=SimpleNamespace(
                        percent=50, used=8 * 2**30, total=16 * 2**30)):
                    app.update_ui()
                    settle_layout(app)
                    self.assertEqual(values["cpu_load"].cget("text"), "--")
                    self.assertEqual(values["ram_gb"].cget("text"), "8.0 GiB")
                    self.assertTrue(app.status_label.winfo_ismapped())
                    app._hardware_pause_reason = "Sensors paused"
                    app.update_ui()
                    self.assertIn("Sensors paused", app.health_messages)
                save.assert_not_called()

    def test_expanding_above_another_screen_keeps_the_original_monitor(self):
        with mapped_layout_app(height=720) as (app, area):
            app.toggle_compact()
            left, top, right, bottom = area[1]
            lower = ((left, bottom, right, bottom + 1080),) * 2
            app.config["y"] = bottom - app.root.winfo_height()
            app.root.geometry(f"+{left}+{app.config['y']}")
            app.root.update_idletasks()
            with mock.patch.object(overlay, "_get_monitor_areas", return_value=(area, lower)):
                app.toggle_details()
                settle_layout(app)
                self.assertEqual(app.root.winfo_rooty() + app.root.winfo_height(), bottom)
                self.assertEqual(app.config["y"], app.root.winfo_rooty())
                self.assertGreaterEqual(app.config["y"], top)
                self.assertFalse(app.compact_enabled)
                self.assertTrue(app.details_enabled)

    def test_restore_compact_on_arm_then_expand_without_changing_cooling_preferences(self):
        cfg = dict(overlay._default_config(), compact_enabled=True, details_enabled=True,
                   gpu_fans_enabled=True, case_fans_enabled=True, cpu_fan_reference_rpm=1600)
        with (mock.patch.object(overlay, "_default_config", return_value=cfg),
              mapped_layout_app(windows_only=True) as (app, _area),
              mock.patch.object(overlay, "save_config", return_value=(True, "")) as saved):
            self.assertTrue(app.compact_view.winfo_ismapped())
            self.assertFalse(app.config["gpu_fans_enabled"])
            app.toggle_compact()
            settle_layout(app)
            self.assertTrue(app.details_frame.winfo_ismapped())
            persisted = saved.call_args.args[0]
            self.assertFalse(persisted["compact_enabled"])
            self.assertTrue(persisted["gpu_fans_enabled"])
            self.assertTrue(persisted["case_fans_enabled"])
            self.assertEqual(persisted["cpu_fan_reference_rpm"], 1600)
