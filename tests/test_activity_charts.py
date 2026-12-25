"""Offscreen full-view graphs with synthetic samples and no device operations."""
import time
import unittest
from unittest import mock

import overlay
from compact_view import ActivityHistory
from test_layout_audit import mapped_layout_app
from test_ui_layout import TkTestCase, settle_layout


def fan(number, rpm):
    return dict(name=f"System Fan #{number}", id=f"test/{number}", rpm=rpm, control_pct=100)


class CaseHistoryTests(unittest.TestCase):
    def test_graph_uses_measured_speed_and_breaks_on_missing_or_changed_sources(self):
        history = ActivityHistory()
        for stamp, second in enumerate((1200, 0, None, False, float("nan"), 800)):
            history.record(stamp, {}, case_fans={1: fan(1, 1000), 2: fan(2, second)})
        history.record(6, {}, case_fans={1: fan(1, 1000)})
        history.record(7, {}, case_fans={1: dict(fan(1, 900), id="other")})
        history.record(8, {}, case_fans={1: None})
        self.assertEqual(list(history.segments("case_rpm", 8)),
                         [[(0, 1100), (1, 500)], [(5, 900)], [(6, 1000)], [(7, 900)]])
        self.assertFalse(list(history.segments("case_rpm", 70)))

    def test_summary_does_not_mix_sources_across_a_pause(self):
        history = ActivityHistory()
        history.record(0, dict(gpu_load=98, gpu_load_source="Driver activity"),
                       case_fans={1: fan(1, 1500)})
        history.record(2, {})
        history.record(4, dict(gpu_load=4, gpu_load_source="Windows D3D"),
                       case_fans={1: fan(1, 700), 2: fan(2, 900)})
        history.record(6, {})
        history.record(8, dict(gpu_load=0, gpu_load_source="Windows D3D"),
                       case_fans={1: fan(1, 900), 2: fan(2, 900)})
        self.assertEqual(list(history.segments("case_rpm", 8, latest_source=True)),
                         [[(4, 800)], [(8, 900)]])
        self.assertEqual(list(history.segments("gpu_load", 8, latest_source=True)),
                         [[(4, 4)], [(8, 0)]])
        self.assertEqual(history.current("gpu_load", 8), 0)
        self.assertIsNone(history.current("gpu_load", 14))


class FullViewChartTests(TkTestCase):
    def setUp(self):
        access = mock.patch.object(overlay, "require_hardware_access", return_value="full")
        access.start()
        self.addCleanup(access.stop)

    def publish(self, app, **changes):
        app.sensor_data = dict(overlay._empty_sensor_data(), cpu_load=43, cpu_temp=53, cpu_clock=4700,
                               gpu_load=23, gpu_core_temp=40, gpu_temp=40, gpu_hotspot_temp=52,
                               gpu_memory_temp=50, ram_used_gb=28.6, ram_total_gb=47.1, ram_pct=61,
                               fans=[fan(1, 900), fan(2, 1100), fan(3, 0)])
        app.sensor_data.update(changes)
        app._sensor_sample_time = time.monotonic()
        app.update_ui()
        settle_layout(app)
        self.assertEqual(app._ui_refresh_failures, 0)

    def test_full_view_fits_graphs_in_existing_rows_and_shares_history_with_compact(self):
        for scaling in (1.333, 2.0, 2.666):
            with self.subTest(scaling=scaling), mapped_layout_app(scaling, height=1200) as (app, _):
                self.publish(app)
                plots = app.activity.plots
                self.assertEqual(set(plots), {"cpu_load", "gpu_load", "case_rpm", "ram_pct"})
                width = app.root.winfo_width()
                history = app.compact_view.history
                self.assertEqual(history.samples[-1][1]["case_rpm"], 1000)
                for key, plot in plots.items():
                    self.assertTrue(plot.winfo_ismapped(), key)
                    self.assertIs(plot.history, history)
                    self.assertGreater(plot.winfo_width(), 25)
                    self.assertTrue(plot.find_withtag("latest"))
                    children = sorted(plot.master.pack_slaves(), key=lambda widget: widget.winfo_x())
                    for left, right in zip(children, children[1:]):
                        self.assertLessEqual(left.winfo_x() + left.winfo_width(), right.winfo_x())
                app.toggle_compact()
                self.publish(app, cpu_load=86, fans=[fan(1, 1000), fan(2, 1400)])
                app.toggle_compact()
                settle_layout(app)
                self.assertEqual(len(history.samples), 2)
                self.assertEqual(history.samples[-1][1]["case_rpm"], 1200)
                self.assertTrue(plots["case_rpm"].find_withtag("trace"))
                self.assertEqual(app.root.winfo_width(), width)
                self.assertEqual(app.rows["ram_pct"].cget("text"), "61%")

    def test_click_inspects_a_real_sample_and_returns_without_changing_preferences(self):
        with mapped_layout_app(height=540) as (app, _):
            app.compact_view.history.record(time.monotonic() - 30, {"cpu_load": 78})
            self.publish(app)
            charts = app.activity
            with (mock.patch.object(overlay, "save_config") as save,
                  mock.patch.object(app.fan_worker, "start") as start,
                  mock.patch.object(app.gpu_fan_worker, "start") as gpu):
                charts.plots["cpu_load"].event_generate("<Button-1>")
                settle_layout(app)
                graph = charts.details["cpu_load"]
                self.assertTrue(graph.winfo_ismapped())
                self.assertGreater(graph.winfo_height(), 60)
                self.assertIn("78%", graph.itemcget("readout", "text"))
                self.assertEqual([graph.itemcget(i, "text") for i in graph.find_withtag("scale")],
                                 ["0%", "50%", "100%"])
                middle = graph.find_withtag("time")[1]
                self.assertEqual(graph.itemcget(middle, "text"), "30s")
                graph.event_generate("<Motion>", x=round(graph.coords(middle)[0]), y=22)
                self.assertIn("78%", graph.itemcget("readout", "text"))
                graph.event_generate("<Motion>", x=8, y=22)
                self.assertNotIn("78%", graph.itemcget("readout", "text"))
                graph.event_generate("<Leave>")
                self.assertIn("78%", graph.itemcget("readout", "text"))
                charts.labels["case_rpm"].event_generate("<Button-1>")
                settle_layout(app)
                self.assertFalse(graph.winfo_ismapped())
                detail = charts.details["case_rpm"]
                self.assertTrue(detail.winfo_ismapped())
                self.assertIn("RPM", detail.itemcget("readout", "text"))
                detail.event_generate("<Button-1>")
                settle_layout(app)
                self.assertIsNone(charts.expanded)
                save.assert_not_called()
                start.assert_not_called()
                gpu.assert_not_called()

    def test_graph_identifies_the_live_load_and_rolling_peak_without_a_click(self):
        with mapped_layout_app() as (app, _):
            now = time.monotonic()
            app.compact_view.history.record(now-70, dict(cpu_load=99))
            app.compact_view.history.record(now-30, dict(cpu_load=76))
            self.publish(app, cpu_load=7, gpu_load=8, gpu_load_source="Driver activity")
            charts = app.activity
            self.assertEqual(charts.labels["cpu_load"].cget("text"), "CPU load")
            self.assertEqual(charts.labels["gpu_load"].cget("text"), "GPU load")
            self.assertEqual(charts.labels["ram_pct"].cget("text"), "RAM used")
            self.assertEqual(app.rows["cpu_load"].cget("text"), "7%")
            self.assertEqual(app.rows["gpu_load"].cget("text"), "8% drv")
            self.assertEqual(charts.values["case_rpm"].cget("text"), "1000 RPM")
            plot = charts.plots["cpu_load"]
            caption = charts.captions["cpu_load"]
            self.assertEqual(caption.cget("text"), "60s peak 76%")
            self.assertEqual(charts.notes["cpu_load"].cget("text"), "Avg 42%")
            self.assertEqual(charts.notes["case_rpm"].cget("text"), "SYS average")
            self.assertEqual(charts.notes["gpu_load"].cget("text"), "")
            plot.event_generate("<Motion>", x=plot.winfo_width() // 2, y=8)
            self.assertIn("76%", caption.cget("text"))
            self.assertIn("ago", caption.cget("text"))
            self.assertEqual(app.rows["cpu_load"].cget("text"), "7%")
            self.assertIsNone(charts.expanded)
            plot.event_generate("<Leave>")
            self.assertEqual(caption.cget("text"), "60s peak 76%")
            self.publish(app, cpu_load=None, fans=[fan(1, 1000)])
            self.assertEqual(charts.notes["cpu_load"].cget("text"), "")
            for key in ("cpu_load", "case_rpm"):
                self.assertEqual(charts.captions[key].cget("text"), "No reading")
                self.assertEqual(charts.values[key].cget("text"), "--")
                self.assertFalse(charts.plots[key].find_withtag("latest"))

    def test_live_zero_and_missing_samples_have_different_summaries(self):
        with mapped_layout_app() as (app, _):
            now = time.monotonic()
            history = app.compact_view.history
            history.record(now - 59, dict(cpu_load=80))
            history.record(now - 6, dict(cpu_load=20))
            history.record(now - 4, dict(cpu_load=None))
            self.publish(app, cpu_load=0)
            charts = app.activity
            self.assertEqual(charts.notes["cpu_load"].cget("text"), "Avg 33%")
            self.assertEqual(charts.captions["cpu_load"].cget("text"), "60s peak 80%")
            charts.render(app._sensor_sample_time + 2)
            self.assertEqual(charts.notes["cpu_load"].cget("text"), "Avg 10%")
            self.assertEqual(charts.captions["cpu_load"].cget("text"), "60s peak 20%")
            self.assertTrue(charts.plots["cpu_load"].find_withtag("latest"))

    def test_hover_over_an_explicit_gap_does_not_report_a_neighboring_sample(self):
        with mapped_layout_app() as (app, _):
            now = time.monotonic()
            for age, load in [(32, 90), (30, None), (28, 12)]:
                app.compact_view.history.record(now - age, {"cpu_load": load})
            self.publish(app)
            app.activity.toggle("cpu_load")
            graph = app.activity.details["cpu_load"]
            middle = graph.find_withtag("time")[1]
            graph.event_generate("<Motion>", x=round(graph.coords(middle)[0]), y=22)
            self.assertIn("No sample", graph.itemcget("readout", "text"))

    def test_narrow_screen_preserves_readings_and_reveals_ram_chart(self):
        with mapped_layout_app(2.666, width=300, height=640) as (app, area):
            self.publish(app, gpu_load_source="Driver activity", gpu_clock=2423,
                         gpu_vram_pct=25, gpu_vram_used_gb=4.8, gpu_vram_total_gb=19.9,
                         cpu_fan=1440, gpu_fan=900, gpu_fan_pct=52)
            self.assertLessEqual(app.root.winfo_width(), 300)
            for key, chart in app.activity.plots.items():
                self.assertGreater(chart.winfo_width(), 160, key)
            for item in app.header.winfo_children():
                font = overlay.tkfont.Font(root=item, font=item.cget("font"))
                self.assertGreaterEqual(item.winfo_width(), font.measure(item.cget("text")))
            for entries in (app.activity.labels, app.activity.values, app.activity.captions, app.activity.notes):
                for key, label in entries.items():
                    self.assertTrue(label.winfo_ismapped(), key)
                    self.assertGreaterEqual(label.winfo_width(), label.winfo_reqwidth(), key)
                    self.assertGreaterEqual(label.winfo_height(), label.winfo_reqheight(), key)
            for key in ("cpu_temp", "cpu_load", "cpu_clock", "cpu_fan", "gpu_temp", "gpu_clock",
                        "gpu_load", "gpu_fan", "vram", "ram_gb", "ram_pct"):
                label = app.rows[key]
                self.assertTrue(label.winfo_ismapped(), key)
                self.assertGreaterEqual(label.winfo_width(), label.winfo_reqwidth(), key)
            plot = app.activity.plots["ram_pct"]
            self.assertGreater(plot.winfo_width(), 30)
            plot.event_generate("<Button-1>")
            settle_layout(app)
            graph = app.activity.details["ram_pct"]
            self.assertLessEqual(graph.winfo_rooty() + graph.winfo_height(),
                                 app.canvas.winfo_rooty() + app.canvas.winfo_height())
            app.activity.labels["cpu_load"].event_generate("<Button-1>")
            settle_layout(app)
            self.assertGreaterEqual(app.activity.plots["cpu_load"].winfo_rooty(), app.canvas.winfo_rooty())
            left, top, _, bottom = area[1]
            wider = ((left, top, left + 1280, bottom),) * 2
            with mock.patch.object(overlay, "_get_monitor_areas", return_value=(wider,)):
                app._fit_content()
                self.assertEqual(app.rows["cpu_temp"].winfo_rooty(), app.rows["cpu_clock"].winfo_rooty())
                for key in ("cpu_load", "gpu_load", "case_rpm", "ram_pct"):
                    plot = app.activity.plots[key]
                    value = app.activity.values[key]
                    self.assertLessEqual(plot.winfo_rootx() + plot.winfo_width(), value.winfo_rootx())
                    self.assertLessEqual(plot.winfo_rooty(), value.winfo_rooty())
                    self.assertGreaterEqual(plot.winfo_rooty() + plot.winfo_height(),
                                            value.winfo_rooty() + value.winfo_height())
                self.assertGreaterEqual(plot.winfo_rooty() + plot.winfo_height(),
                                        app.rows["ram_gb"].winfo_rooty() + app.rows["ram_gb"].winfo_height())

    def test_missing_data_has_no_live_dot_and_case_feedback_never_uses_duty(self):
        with mapped_layout_app() as (app, _):
            self.publish(app)
            self.publish(app, cpu_load=None, gpu_load=None, fans=[fan(1, 1234)])
            for key in ("cpu_load", "gpu_load", "case_rpm"):
                self.assertFalse(app.activity.plots[key].find_withtag("latest"))
            self.assertTrue(app.activity.plots["ram_pct"].find_withtag("latest"))
            app._sensor_sample_time -= overlay.SENSOR_STALE_SECONDS + 1
            app.update_ui()
            settle_layout(app)
            self.assertIsNone(app.compact_view.history.samples[-1][1]["case_rpm"])
            self.assertTrue(app.activity.plots["ram_pct"].find_withtag("latest"))

    def test_arm_has_only_supported_plots_and_right_click_opens_the_settings_menu(self):
        with mapped_layout_app(windows_only=True, width=320, height=540) as (app, _):
            self.publish(app, cpu_temp=None, gpu_core_temp=None, gpu_temp=None)
            self.assertEqual(set(app.activity.plots), {"cpu_load", "gpu_load", "ram_pct"})
            with mock.patch.object(app.menu, "tk_popup") as popup:
                app.activity.plots["gpu_load"].event_generate("<Button-3>", x=4, y=5)
                popup.assert_called_once()
                self.assertIsNone(app.activity.expanded)
            self.assertLessEqual(app.root.winfo_width(), 320)
