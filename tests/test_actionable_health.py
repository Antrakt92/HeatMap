"""User-facing problems stay brief while diagnostic evidence remains intact."""
from unittest import mock

import overlay
import hardware_access_guard
from test_monitor_recovery import controller
from test_thermal_advisor import sample
from test_ui_layout import TkTestCase, layout_app


class ActionableHealthTests(TkTestCase):
    def test_watchdog_countdown_replaces_manual_retry_and_respects_user_switch(self):
        with mock.patch.object(hardware_access_guard, 'hardware_conflicts', return_value=[]), layout_app() as app:
            app.config.update(case_fans_enabled=True, gpu_fans_enabled=True, case_fans_b850_enabled=True)
            app._monitor_access = hardware_access_guard.MonitorAccess()
            app.fan_worker = controller(case=True)
            app.gpu_fan_worker = controller(case=False)
            app.sensor_data = dict(overlay._empty_sensor_data(), **sample())

            def poll(now):
                with mock.patch.object(overlay.time, 'monotonic', return_value=now):
                    app._check_monitor_access()
                    app._fan_resume_sample_time = app._sensor_sample_time = now
                    app._update_ui_once()
                return app.health_label.cget('text')

            for now in (100, 160):
                for worker in (app.fan_worker, app.gpu_fan_worker):
                    worker.stop()
                    worker.poll.return_value.update(state='error', stop_cause='heartbeat_expired',
                                                    reason='Owner heartbeat expired')
                message = poll(now)
                self.assertIn('Case and GPU fans paused', message)
                self.assertIn('2s' if now == 100 else '30s', message)
                self.assertNotIn('OFF', message)
                self.assertEqual(app._gpu_fan_status['reason'], 'Owner heartbeat expired')
                poll(now + 2)

            with mock.patch.object(app, '_save_config'):
                app.toggle_gpu_fans()
            for now in range(164, 192, 2):
                message = poll(now)
            self.assertNotIn('paused', message)
            app.gpu_fan_worker.start.assert_called_once_with()
            self.assertEqual(app.fan_worker.start.call_count, 2)

    def test_both_fan_menus_and_one_notice_follow_verified_monitor_recovery(self):
        names = ['hwinfo64.exe']
        with mock.patch.object(hardware_access_guard, 'hardware_conflicts', return_value=names), layout_app() as app:
            app.config.update(case_fans_enabled=True, gpu_fans_enabled=True, case_fans_b850_enabled=True)
            app._monitor_access = hardware_access_guard.MonitorAccess()
            app._case_monitor_coexistence = app._gpu_monitor_coexistence = False
            app.fan_worker = controller(case=True, stopped=True)
            app.gpu_fan_worker = controller(case=False, stopped=True)
            app.sensor_data = dict(overlay._empty_sensor_data(), **sample())

            def poll(now):
                with mock.patch.object(overlay.time, 'monotonic', return_value=now):
                    app._check_monitor_access()
                    app._fan_resume_sample_time = app._sensor_sample_time = now
                    app._update_ui_once()
                return app.health_label.cget('text')

            def menu_label(key):
                menu, index = app._menu_idx[key]
                return menu.entrycget(index, 'label')

            message = poll(100)
            self.assertEqual(message.count('HWiNFO'), 1)
            self.assertIn('Automatic retry', message)
            self.assertNotIn('OFF', message)
            self.assertIn('PAUSED', menu_label('case_fans'))
            self.assertIn('PAUSED', menu_label('gpu_fans'))
            names.clear()
            self.assertIn('15s', poll(102))
            for now in range(104, 120, 2):
                poll(now)
            self.assertNotIn('paused', poll(120))
            self.assertTrue(menu_label('case_fans').endswith('ON'))
            self.assertTrue(menu_label('gpu_fans').endswith('ON'))
            app.fan_worker.start.assert_called_once_with()
            app.gpu_fan_worker.start.assert_called_once_with()

    def test_normal_waiting_does_not_warn_but_pending_restore_does(self):
        with layout_app() as app:
            app._gpu_fan_status = dict(state='checking', phase='waiting', reason='Waiting GPU')
            app._set_health_panel([], 0)
            self.assertEqual(app.health_label.winfo_manager(), '')
            app._gpu_fan_status['recovery_pending'] = True
            app._set_health_panel([], 0)
            self.assertIn('Recovery pending', app.health_label.cget('text'))

    def test_disabled_case_control_does_not_warn_about_other_monitor(self):
        with layout_app() as app:
            app.config['case_fans_enabled'] = False
            app._monitor_coexistence = True
            app._update_thermal_advice(sample())
            self.assertEqual(app.health_label.cget('text'), '')
            self.assertEqual(app.health_label.winfo_manager(), '')
            app.config['case_fans_enabled'] = True
            app._update_thermal_advice(sample())
            self.assertIn('Close other monitor', app.health_label.cget('text'))

    def test_volume_error_is_brief_and_clears_on_fresh_success(self):
        with layout_app() as app:
            raw = 'C: Volume probe timed out or exited without a reading'
            app._update_thermal_advice(sample(volume_errors=[raw]))
            self.assertEqual(app.health_label.cget('text'), 'C: space unavailable; click for details')
            self.assertIn(raw, '\n'.join(app.health_messages))
            app._update_thermal_advice(sample(volumes=[]))
            self.assertEqual(app.health_label.winfo_manager(), '')

    def test_autostart_stack_is_retained_only_in_diagnostics(self):
        with layout_app() as app:
            raw = 'Autostart: exit code 1: Get-ScheduledTask\nHRESULT 0x80070002'
            app._autostart_warning = raw
            app._set_health_panel([], 0)
            self.assertEqual(app.health_label.cget('text'), 'Autostart: check failed; click for details')
            self.assertEqual(app.health_messages, [raw])
            app._autostart_warning = ''
            app._set_health_panel([], 0)
            self.assertEqual(app.health_label.winfo_manager(), '')

    def test_critical_temperature_and_restore_errors_remain_visible(self):
        with layout_app() as app:
            app._gpu_fan_status = {'state': 'error', 'reason': 'restore unconfirmed'}
            app._update_thermal_advice(sample(gpu_hotspot_temp=110))
            self.assertIn('restore unconfirmed', app.health_label.cget('text'))
            self.assertIn('GPU Hotspot', app.health_label.cget('text'))
            self.assertEqual(app.health_label.cget('fg'), '#f87171')

    def test_readonly_autostart_retry_never_repairs_stale_task(self):
        definition = mock.Mock(enabled='true', trigger_enabled='true')
        with (mock.patch.object(overlay, '_resolve_autostart_identity', return_value=('user', [], None)),
              mock.patch.object(overlay, '_query_autostart_task_definition', return_value=(definition, None)),
              mock.patch.object(overlay, '_classify_autostart_task', return_value=overlay.AUTOSTART_STALE_HEATMAP),
              mock.patch.object(overlay, '_autostart_owner_error', return_value=None),
              mock.patch.object(overlay, 'enable_autostart') as enable):
            result = overlay.reconcile_autostart_security(read_only=True)
        self.assertFalse(result.ok)
        self.assertFalse(result.changed)
        enable.assert_not_called()
