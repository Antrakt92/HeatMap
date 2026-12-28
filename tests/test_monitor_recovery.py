"""Replay monitor updates with fake controller processes and a deterministic clock."""
import unittest
from unittest import mock

import hardware_access_guard as guard
import overlay
from test_sensor_lifecycle import sensor_app


CONTROLLERS = (('fan_worker', 'case_fans_enabled'), ('gpu_fan_worker', 'gpu_fans_enabled'))


def controller(*, case, stopped=False):
    worker = mock.Mock(b850=case)
    worker.process = None
    worker.poll.return_value = {'state': 'off'}

    def run():
        worker.process = mock.Mock()
        worker.process.poll.return_value = None
        worker.process.stdin.closed = False
        worker.poll.return_value = {'state': 'active'}

    def stop():
        if worker.process is None or worker.process.poll() is not None:
            return
        worker.process.stdin.closed = True
        worker.process.poll.return_value = 0
        worker.poll.return_value = dict(
            state='stopped', control_attempted=case, restore_confirmed=case,
            restore_errors=[], recovery_pending=False)

    worker.start.side_effect = run
    worker.stop.side_effect = stop
    run()
    if stopped:
        stop()
        worker.poll.return_value.update(state='error', stop_cause='hardware_access_paused',
                                        reason='hwinfo64.exe')
    return worker


class MonitorRecoveryTests(unittest.TestCase):
    def app(self, *, stopped=False, iterations=24):
        app = sensor_app(iterations, mock.Mock())
        app.config = dict(case_fans_enabled=True, case_fans_b850_enabled=True, gpu_fans_enabled=True)
        app._monitor_coexistence = app._gpu_monitor_coexistence = app._case_monitor_coexistence = False
        app.fan_worker = controller(case=True, stopped=stopped)
        app.gpu_fan_worker = controller(case=False, stopped=stopped)
        return app

    def replay(self, app, tools, *, tick=None, sample=None):
        clock = app._stop_event
        wait = clock.wait
        records = []

        def ui_and_wait(seconds):
            if tick:
                tick(clock)
            for name, setting in CONTROLLERS:
                status = app._poll_fan_controller(name, setting)
                records.append((clock.now, name, status))
            return wait(seconds)

        clock.wait = ui_and_wait
        with (mock.patch.object(overlay, 'windows_only_mode', return_value=False),
              mock.patch.object(guard, 'hardware_conflicts', side_effect=lambda: tools(clock.now)),
              mock.patch.object(overlay, 'init_hardware_monitor', side_effect=lambda **kw: mock.Mock()) as reopen,
              mock.patch.object(overlay, 'read_sensors', side_effect=lambda *_, **kw: sample(clock.now) if sample
                                else {'cpu_temp': 56, 'gpu_core_temp': 52}),
              mock.patch.object(overlay.time, 'monotonic', side_effect=lambda: clock.now),
              mock.patch.object(overlay.psutil, 'cpu_percent'),
              mock.patch.object(app, '_cache_sensor_diagnostics')):
            app.sensor_loop()
        return records, reopen

    def test_repeated_window_timeouts_recover_both_owners_and_idle_gpu(self):
        app = self.app(iterations=76)

        def timeout(clock):
            if clock.now not in (100, 160, 210):
                return
            for name, _ in CONTROLLERS:
                worker = getattr(app, name)
                worker.stop()
                attempted = name == 'fan_worker' or clock.now == 100
                worker.poll.return_value.update(
                    state='error', stop_cause='heartbeat_expired', time=clock.now,
                    reason='Owner heartbeat expired', control_attempted=attempted,
                    restore_confirmed=attempted)

        records, _ = self.replay(app, lambda t: [], tick=timeout)
        for name, _ in CONTROLLERS:
            with self.subTest(controller=name):
                restarts = [(t, s) for t, key, s in records if key == name and s['state'] == 'checking']
                self.assertEqual([t for t, _ in restarts], [102, 190, 240])
                self.assertEqual([s['recovery_attempts'] for _, s in restarts], [1, 2, 3])
                self.assertEqual([s['previous_stop']['time'] for _, s in restarts], [100, 160, 210])
                self.assertIs(restarts[1][1]['previous_stop']['control_attempted'], name == 'fan_worker')
                self.assertEqual(getattr(app, name).start.call_args_list, [mock.call()] * 3)

    def test_repeat_timeout_wait_resets_after_a_gap_and_a_missing_native_sample(self):
        app = self.app(iterations=68)

        def tick(clock):
            if clock.now in (100, 140):
                app.fan_worker.stop()
                app.fan_worker.poll.return_value.update(state='error', stop_cause='heartbeat_expired')
            if clock.now == 162:
                clock.now += 20

        records, _ = self.replay(app, lambda t: [], tick=tick,
                                 sample=lambda t: {} if t == 204 else {'cpu_temp': 56})
        retries = [t for t, key, s in records if key == 'fan_worker' and s['state'] == 'checking']
        self.assertEqual(retries, [102, 236])
        app.gpu_fan_worker.start.assert_not_called()

    def test_both_detection_orders_resume_once_without_accepting_external_settings(self):
        for stopped in (False, True):
            with self.subTest(worker_first=stopped):
                app = self.app(stopped=stopped)
                records, reopen = self.replay(app, lambda t: ['hwinfo64.exe'] if t < 108 else [])
                for name, _ in CONTROLLERS:
                    getattr(app, name).start.assert_called_once_with()
                    self.assertFalse(app._fan_control_paused(name))
                self.assertEqual(reopen.call_args_list, [mock.call(coexistence=True), mock.call()])
                self.assertTrue(all(s['state'] != 'error' for _, _, s in records))
                retries = [(t, name) for t, name, s in records if 'previous_stop' in s and s['state'] == 'checking']
                self.assertEqual(len(retries), 2)
                self.assertTrue(all(123 <= t <= 128 for t, _ in retries))
                self.assertEqual(app.sensor_data['cpu_temp'], 56)

    def test_reappearing_monitor_and_sleep_restart_the_clear_interval(self):
        app = self.app(iterations=28)
        def tick(clock):
            if clock.now == 128:
                clock.now += 60
        records, reopen = self.replay(app, lambda t: ['hwinfo32.exe'] if t in (100, 114) else [], tick=tick)
        self.assertEqual(reopen.call_count, 2)
        self.assertTrue(all('previous_stop' not in s for t, _, s in records if t < 205))
        app.fan_worker.start.assert_called_once_with()

    def test_gcc_does_not_hide_later_monitor_or_prevent_independent_recovery(self):
        app = self.app()
        records, reopen = self.replay(app, lambda t: ['gcc.exe'] + (['hwinfo64.exe'] if 106 <= t < 112 else []))
        reopen.assert_called_once_with(coexistence=True)
        for name, _ in CONTROLLERS:
            getattr(app, name).stop.assert_called_once_with()
            getattr(app, name).start.assert_called_once_with()
        self.assertTrue(all(s['state'] == 'active' for t, _, s in records if t < 106))

    def test_other_controller_joining_the_pause_prevents_new_takeover(self):
        app = self.app(stopped=True)
        records, _ = self.replay(app, lambda t: ['hwinfo64.exe'] if t < 106 else ['fancontrol.exe'] if t == 108 else [])
        self.assertIn('fancontrol.exe', records[-1][2]['pause_message'])
        self.assertNotIn('Automatic retry', records[-1][2]['pause_message'])
        app.fan_worker.start.assert_not_called()
        app.gpu_fan_worker.start.assert_not_called()

    def test_monitor_with_installer_keeps_reading_and_control_paused_until_clear(self):
        app = self.app(iterations=35)
        def inventory(t):
            if t < 106:
                return ['atisetup.exe', 'hwinfo64.exe']
            return ['hwinfo64.exe'] if t < 128 else []
        records, reopen = self.replay(app, inventory)
        self.assertEqual(reopen.call_args_list, [mock.call(coexistence=True), mock.call()])
        self.assertTrue(all('previous_stop' not in s for t, _, s in records if t < 143))
        app.fan_worker.start.assert_called_once_with()
        app.gpu_fan_worker.start.assert_called_once_with()

    def test_persistent_monitor_never_restarts_or_reopens_repeatedly(self):
        app = self.app(stopped=True)
        records, reopen = self.replay(app, lambda t: ['cpuz_x64.exe'])
        self.assertIn('CPU-Z', records[-1][2]['pause_message'])
        reopen.assert_called_once_with(coexistence=True)
        app.fan_worker.start.assert_not_called()
        app.gpu_fan_worker.start.assert_not_called()

    def test_shared_ec_stays_paused_after_gcc_while_gpu_recovers(self):
        app = self.app()
        app.config['case_fans_b850_enabled'] = False
        app.fan_worker.b850 = False
        self.replay(app, lambda t: ['hwinfo64.exe', 'gcc.exe'] if t < 104 else [])
        app.fan_worker.start.assert_not_called()
        app.gpu_fan_worker.start.assert_called_once_with()

    def test_disable_while_waiting_cancels_the_matching_retry(self):
        app = self.app()
        app._save_config = app._set_menu_label = mock.Mock()
        self.replay(app, lambda t: ['hwinfo64.exe'] if t < 106 else [],
                    tick=lambda clock: app.toggle_gpu_fans() if clock.now == 104 else None)
        app.gpu_fan_worker.start.assert_not_called()
        app.fan_worker.start.assert_called_once_with()

    def test_failed_or_stale_sample_after_clear_cannot_restart_a_controller(self):
        for invalid in ({'error': 'read failed'}, {'cpu_temp': None, 'ram_pct': 42},
                        {'cpu_temp': 55, overlay.SENSOR_REINIT_KEY: True}):
            with self.subTest(sample=invalid):
                app = self.app()
                self.replay(app, lambda t: ['hwinfo64.exe'] if t < 102 else [],
                            sample=lambda t: {'cpu_temp': 55} if t < 118 else dict(invalid))
                app.fan_worker.start.assert_not_called()
                app.gpu_fan_worker.start.assert_not_called()

    def test_independent_later_monitor_visit_can_recover_again(self):
        app = self.app(iterations=35)
        self.replay(app, lambda t: ['hwinfo64.exe'] if t < 106 or 134 <= t < 140 else [])
        for name, _ in CONTROLLERS:
            worker = getattr(app, name)
            self.assertEqual(worker.start.call_args_list, [mock.call(), mock.call()])
            self.assertEqual(worker.stop.call_count, 2)

    def test_installer_does_not_conceal_a_competing_owner(self):
        app = self.app()
        self.replay(app, lambda t: ['atisetup.exe', 'fancontrol.exe'] if t == 100 else [])
        app.fan_worker.start.assert_not_called()
        app.gpu_fan_worker.start.assert_not_called()
        self.assertEqual(app.sensor_data['cpu_temp'], 56)

    def test_unrelated_exit_is_not_adopted_as_a_monitor_stop(self):
        app = self.app(stopped=True)
        del app.fan_worker.poll.return_value['stop_cause']
        app.fan_worker.poll.return_value['reason'] = 'hwinfo64.exe'
        records, _ = self.replay(app, lambda t: ['hwinfo64.exe'] if t < 108 else [])
        app.fan_worker.start.assert_not_called()
        app.gpu_fan_worker.start.assert_called_once_with()
        self.assertTrue(all(s['state'] == 'error' for _, name, s in records if name == 'fan_worker'))

    def test_unsafe_terminal_reports_stay_visible_and_block_recovery(self):
        for change in (dict(status_publication_error='failed'), dict(restore_confirmed=False),
                       dict(recovery_pending=True), dict(settings_conflict={'external': True})):
            with self.subTest(change=change):
                app = self.app(stopped=True)
                app.fan_worker.poll.return_value.update(change)
                self.replay(app, lambda t: ['hwinfo64.exe'] if t < 108 else [])
                self.assertIn('restoration could not be confirmed', app._hardware_pause_reason)
                self.assertEqual(app._poll_fan_controller('fan_worker', 'case_fans_enabled')['state'], 'error')
                app.fan_worker.start.assert_not_called()
                app.gpu_fan_worker.start.assert_not_called()

    def test_saved_enabled_profile_at_launch_waits_for_access_and_fresh_sample(self):
        app = self.app()
        app.computer = None
        for name, _ in CONTROLLERS:
            worker = getattr(app, name)
            worker.process = None
            worker.poll.return_value = {'state': 'off'}
        with mock.patch.object(guard, 'hardware_conflicts', return_value=['hwinfo64.exe']):
            app._start_enabled_fan_workers()
        app.fan_worker.start.assert_not_called()
        app.gpu_fan_worker.start.assert_not_called()
        records, _ = self.replay(app, lambda t: ['hwinfo64.exe'] if t < 106 else [])
        self.assertTrue(all(s['state'] != 'active' for t, _, s in records if t < 121))
        app.fan_worker.start.assert_called_once_with()
        app.gpu_fan_worker.start.assert_called_once_with()

    def test_driver_update_detected_only_at_launch_must_clear_before_initial_open(self):
        app = self.app()
        app.computer = None
        for name, _ in CONTROLLERS:
            worker = getattr(app, name)
            worker.process = None
            worker.poll.return_value = {'state': 'off'}
        with mock.patch.object(guard, 'hardware_conflicts', return_value=['atisetup.exe']):
            app._start_enabled_fan_workers()
        records, reopen = self.replay(app, lambda t: [])
        reopen.assert_called_once_with()
        self.assertTrue(all(s['state'] == 'off' for t, _, s in records if t < 115))
        app.fan_worker.start.assert_called_once_with()
        app.gpu_fan_worker.start.assert_called_once_with()

    def test_disabled_startup_has_no_deferred_takeover(self):
        app = self.app()
        app.config = {'case_fans_enabled': False, 'gpu_fans_enabled': False}
        for name, _ in CONTROLLERS:
            worker = getattr(app, name)
            worker.process = None
            worker.poll.return_value = {'state': 'off'}
        with mock.patch.object(guard, 'hardware_conflicts', return_value=['hwinfo64.exe']):
            app._start_enabled_fan_workers()
        self.assertFalse(app._fan_deferred_starts)
        self.replay(app, lambda t: [])
        app.fan_worker.start.assert_not_called()
        app.gpu_fan_worker.start.assert_not_called()
