"""Hardware exclusions without starting, terminating, or inspecting real tools."""
from types import SimpleNamespace as NS
import unittest
from unittest import mock
from pathlib import Path
import tempfile
import itertools

import psutil

import hardware_access_guard as guard


def process(name):
    return NS(info={"name": name})


class HardwareAccessGuardTests(unittest.TestCase):
    def test_background_gcc_allows_gpu_only_and_other_conflicts_still_block(self):
        with mock.patch.object(guard, 'hardware_conflicts', return_value=['gcc.exe']):
            self.assertEqual(guard.require_hardware_access('gpu_control'), 'full')
            with self.assertRaises(guard.HardwareAccessConflict):
                guard.require_hardware_access('control')
        for other in sorted((guard.CONFLICTING_PROCESS_NAMES - {'gcc.exe'}) | {'pnputil.exe'}):
            with self.subTest(other=other), mock.patch.object(
                    guard, 'hardware_conflicts', return_value=['gcc.exe', other]):
                with self.assertRaises(guard.HardwareAccessConflict):
                    guard.require_hardware_access('gpu_control')

    def test_all_monitor_combinations_share_reading_but_never_control(self):
        names = sorted(guard.CONFLICTING_PROCESS_NAMES - {'atisetup.exe'})
        for count in (1, 2, 3):
            for combination in itertools.combinations(names, count):
                with self.subTest(tools=combination), mock.patch.object(
                    guard, 'hardware_conflicts', return_value=list(combination)
                ):
                    self.assertEqual(guard.require_hardware_access('monitor'), 'shared')
                    with self.assertRaises(guard.HardwareAccessConflict):
                        guard.require_hardware_access('control')

    def test_driver_installation_overrides_every_monitor_combination(self):
        monitors = sorted(guard.CONFLICTING_PROCESS_NAMES - {'atisetup.exe'})
        for installer in ('atisetup.exe', 'pnputil.exe'):
            with self.subTest(installer=installer), mock.patch.object(
                guard, 'hardware_conflicts', return_value=monitors + [installer]
            ):
                with self.assertRaisesRegex(guard.HardwareAccessConflict, installer):
                    guard.require_hardware_access('monitor')

    def test_controllers_classify_installer_only_without_masking_ownership_conflict(self):
        for scope in ('control', 'gpu_control', 'independent_case_control'):
            for names, kind in ((['atisetup.exe'], 'driver_change'),
                                (['atisetup.exe', 'hwinfo64.exe'], 'driver_change'),
                                (['atisetup.exe', 'fancontrol.exe'], None)):
                with self.subTest(scope=scope, conflicts=names), mock.patch.object(
                        guard, 'hardware_conflicts', return_value=names):
                    with self.assertRaises(guard.HardwareAccessConflict) as conflict:
                        guard.require_hardware_access(scope)
                    self.assertEqual(conflict.exception.kind, kind)

    def test_gnu_compiler_layout_does_not_block_hardware(self):
        for layout in ('mingw', 'w64devkit'):
            with self.subTest(layout=layout), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                binary = root / 'bin' / 'gcc.exe'
                binary.parent.mkdir()
                binary.touch()
                if layout == 'mingw':
                    support = root / 'libexec/gcc/x86_64-w64-mingw32/15.1.0'
                    library = root / 'lib/gcc/x86_64-w64-mingw32/15.1.0'
                else:
                    support, library = binary.parent, root / 'lib'
                support.mkdir(parents=True, exist_ok=True)
                library.mkdir(parents=True, exist_ok=True)
                (support / 'cc1.exe').touch()
                (library / 'libgcc.a').touch()
                compiler = mock.Mock(info={'name': 'GCC.exe'})
                compiler.exe.return_value = str(binary)
                with mock.patch.object(guard.psutil, 'process_iter', return_value=[compiler]):
                    self.assertEqual(guard.hardware_conflicts(), [])
                # A suggestive path alone cannot authorize access.
                (library / 'libgcc.a').unlink()
                with mock.patch.object(guard.psutil, 'process_iter', return_value=[compiler]):
                    self.assertEqual(guard.hardware_conflicts(), ['gcc.exe'])

    def test_gigabyte_unknown_or_unreadable_gcc_still_blocks(self):
        for path in (r'C:\Program Files\GIGABYTE\Control Center\GCC.exe', '', None):
            candidate = mock.Mock(info={'name': 'gcc.exe'})
            candidate.exe.return_value = path
            with mock.patch.object(guard.psutil, 'process_iter', return_value=[candidate]):
                self.assertEqual(guard.hardware_conflicts(), ['gcc.exe'])
        candidate.exe.side_effect = psutil.AccessDenied(42)
        with mock.patch.object(guard.psutil, 'process_iter', return_value=[candidate]):
            self.assertEqual(guard.hardware_conflicts(), ['gcc.exe'])

    def test_gcc_only_allows_restricted_monitor_not_fan_control(self):
        candidate = mock.Mock(info={'name': 'gcc.exe'})
        candidate.exe.return_value = None
        with mock.patch.object(guard.psutil, 'process_iter', return_value=[candidate]):
            self.assertEqual(guard.require_hardware_access('monitor'), 'shared')
            with self.assertRaises(guard.HardwareAccessConflict):
                guard.require_hardware_access()
        with mock.patch.object(guard.psutil, 'process_iter', return_value=[candidate, process('hwinfo64.exe')]):
            self.assertEqual(guard.require_hardware_access('monitor'), 'shared')

    def test_ryzen_master_allows_monitoring_but_keeps_control_exclusive(self):
        for name in guard.RYZEN_MASTER_PROCESS_NAMES:
            for names in ([name], [name, 'gcc.exe']):
                with self.subTest(names=names), mock.patch.object(
                    guard, 'hardware_conflicts', return_value=sorted(names)
                ):
                    self.assertEqual(guard.require_hardware_access('monitor'), 'shared')
                    with self.assertRaises(guard.HardwareAccessConflict):
                        guard.require_hardware_access()
        for other in ('atisetup.exe', 'pnputil.exe'):
            with mock.patch.object(guard, 'hardware_conflicts',
                                   return_value=['amd ryzen master.exe', other]):
                with self.assertRaises(guard.HardwareAccessConflict):
                    guard.require_hardware_access('monitor')

    def test_non_gcc_tools_never_inspect_executable_paths(self):
        candidate = mock.Mock(info={'name': 'cpuz.exe'})
        with mock.patch.object(guard.psutil, 'process_iter', return_value=[candidate]):
            self.assertEqual(guard.hardware_conflicts(), ['cpuz.exe'])
        candidate.exe.assert_not_called()

    def test_gcc_exit_during_identity_check_does_not_latch_a_conflict(self):
        candidate = mock.Mock(info={'name': 'gcc.exe'})
        candidate.exe.side_effect = psutil.NoSuchProcess(42)
        with mock.patch.object(guard.psutil, 'process_iter', return_value=[candidate, process('cpuz.exe')]):
            self.assertEqual(guard.hardware_conflicts(), ['cpuz.exe'])

    def test_official_ryzen_master_executable_blocks_control_access(self):
        # File table in AMD's signed 3.1.1.5502 MSI uses this spaced basename.
        with mock.patch.object(guard.psutil, "process_iter", return_value=[
            process("AMD Ryzen Master.exe"),
        ]):
            with self.assertRaisesRegex(guard.HardwareAccessConflict, "amd ryzen master"):
                guard.require_hardware_access()

    def test_known_conflicts_are_exact_case_insensitive_sorted_unique_names(self):
        expected = sorted({
            "fancontrol.exe", "siv.exe", "gcc.exe", "easytune.exe",
            "cpuz.exe", "cpuz_x64.exe", "hwinfo32.exe", "hwinfo64.exe",
            "amdryzenmaster.exe", "ryzenmaster.exe", "amd-ryzen-master.exe",
            "amd ryzen master.exe",
            "atisetup.exe",
        })
        inventory = [process(name.upper()) for name in reversed(expected)]
        inventory += [process("CPUZ.exe"), process("FanControl.EXE")]
        with mock.patch.object(guard.psutil, "process_iter", return_value=inventory) as scan:
            self.assertEqual(guard.hardware_conflicts(), expected)
        self.assertEqual(scan.call_args.args, (["name"],))
        self.assertEqual(set(scan.call_args.kwargs), {"ad_value"})

    def test_adrenalin_drivers_desktop_apps_and_substrings_do_not_conflict(self):
        names = ["AMDRSServ.exe", "AMDRSSrcExt.exe", "RadeonSoftware.exe", "atiesrxx.exe",
                 "atieclxx.exe", "dwm.exe", "explorer.exe", "notepad.exe", "HeatMap.exe",
                 "cpuz.exe.backup", "my-fancontrol.exe", "hwinfo64-helper.exe", "gcc"]
        with mock.patch.object(guard.psutil, "process_iter", return_value=[process(name) for name in names]):
            self.assertEqual(guard.hardware_conflicts(), [])
            self.assertIsNone(guard.require_hardware_access())

    def test_amd_driver_installation_blocks_even_gcc_monitor_mode(self):
        with mock.patch.object(guard.psutil, 'process_iter', return_value=[process('AtiSetup.exe')]):
            with self.assertRaisesRegex(guard.HardwareAccessConflict, 'atisetup.exe'):
                guard.require_hardware_access('monitor')

    def test_pnputil_only_blocks_live_driver_installation(self):
        candidate = mock.Mock(info={'name': 'pnputil.exe'})
        for args, blocked in ((['pnputil.exe', '/enum-devices'], False),
                              (['pnputil.exe', '/add-driver', 'amd.inf'], False),
                              (['pnputil.exe', '/ADD-DRIVER', 'amd.inf', '/INSTALL'], True)):
            candidate.cmdline.return_value = args
            with mock.patch.object(guard.psutil, 'process_iter', return_value=[candidate]):
                self.assertEqual(guard.hardware_conflicts(), ['pnputil.exe'] if blocked else [])

    def test_pnputil_legacy_live_mutations_block_but_queries_and_staging_do_not(self):
        candidate = mock.Mock(info={'name': 'pnputil.exe'})
        for args, blocked in ((['-a', 'amd.inf', '-i'], True),
                              (['-I', '-A', 'amd.inf'], True),
                              (['-d', 'oem0.inf', '-f'], True),
                              (['-F', '-D', 'oem0.inf'], True),
                              (['-e'], False),
                              (['-a', 'amd.inf'], False),
                              (['-d', 'oem0.inf'], False)):
            candidate.cmdline.return_value = ['pnputil.exe', *args]
            with self.subTest(args=args), mock.patch.object(
                guard.psutil, 'process_iter', return_value=[candidate]
            ):
                self.assertEqual(guard.hardware_conflicts(), ['pnputil.exe'] if blocked else [])

    def test_pnputil_missing_or_malformed_command_line_cannot_authorize_native_reads(self):
        candidate = mock.Mock(info={'name': 'pnputil.exe'})
        for command in (None, [], '', 'pnputil.exe /enum-devices',
                        ['pnputil.exe', None], ['pnputil.exe', 123],
                        [None, '/enum-devices'], ['', '/enum-devices']):
            candidate.cmdline.return_value = command
            with self.subTest(command=command), mock.patch.object(
                guard.psutil, 'process_iter', return_value=[candidate]
            ):
                with self.assertRaises(guard.HardwareAccessConflict):
                    guard.require_hardware_access('monitor')

    def test_transient_kinds_distinguish_inventory_and_driver_from_generic_conflicts(self):
        self.assertIsNone(guard.HardwareAccessConflict('unclassified').kind)
        with mock.patch.object(guard.psutil, 'process_iter', side_effect=psutil.AccessDenied(42)):
            with self.assertRaises(guard.HardwareAccessConflict) as caught:
                guard.require_hardware_access('monitor')
            self.assertEqual(caught.exception.kind, 'inventory_unverified')
        with mock.patch.object(guard.psutil, 'process_iter', return_value=[process('atisetup.exe')]):
            with self.assertRaises(guard.HardwareAccessConflict) as caught:
                guard.require_hardware_access('monitor')
            self.assertEqual(caught.exception.kind, 'driver_change')
        with mock.patch.object(guard.psutil, 'process_iter', return_value=[process('fancontrol.exe')]):
            with self.assertRaises(guard.HardwareAccessConflict) as caught:
                guard.require_hardware_access('control')
            self.assertIsNone(caught.exception.kind)

    def test_unreadable_pnputil_is_guarded_and_exited_pnputil_is_ignored(self):
        candidate = mock.Mock(info={'name': 'pnputil.exe'})
        for error, expected in ((psutil.AccessDenied(1), ['pnputil.exe']),
                                (psutil.NoSuchProcess(1), [])):
            candidate.cmdline.side_effect = error
            with mock.patch.object(guard.psutil, 'process_iter', return_value=[candidate]):
                self.assertEqual(guard.hardware_conflicts(), expected)

    def test_pnputil_device_reconfiguration_blocks_all_native_scopes(self):
        commands = [
            ["pnputil.exe", "/delete-driver", "oem0.inf", "/uninstall"],
            ["pnputil.exe", "/delete-driver", "oem0.inf", "/force"],
            *[["pnputil.exe", option, "PCI\\VEN_1002"] for option in
              ("/disable-device", "/enable-device", "/restart-device", "/remove-device")],
            ["pnputil.exe", "/SCAN-DEVICES"],
        ]
        candidate = mock.Mock(info={"name": "pnputil.exe"})
        for command in commands:
            candidate.cmdline.return_value = command
            with self.subTest(command=command), mock.patch.object(
                guard.psutil, "process_iter", return_value=[candidate]
            ):
                self.assertEqual(guard.hardware_conflicts(), ["pnputil.exe"])
                for scope in ("control", "monitor", "gpu_control", "independent_case_control"):
                    with self.assertRaisesRegex(guard.HardwareAccessConflict, "pnputil.exe"):
                        guard.require_hardware_access(scope)

    def test_pnputil_read_only_queries_and_unused_package_operations_do_not_block(self):
        candidate = mock.Mock(info={"name": "pnputil.exe"})
        for command in (["pnputil.exe", "/enum-drivers"],
                        ["pnputil.exe", "/enum-devices", "/drivers"],
                        ["pnputil.exe", "/export-driver", "*", "C:\\backup"],
                        ["pnputil.exe", "/delete-driver", "oem0.inf"],
                        ["pnputil.exe", "/add-driver", "C:\\scan-devices.inf"]):
            candidate.cmdline.return_value = command
            with self.subTest(command=command), mock.patch.object(
                guard.psutil, "process_iter", return_value=[candidate]
            ):
                self.assertEqual(guard.require_hardware_access("monitor"), "full")

    def test_each_call_detects_newly_started_tools_and_their_exit(self):
        with mock.patch.object(guard.psutil, "process_iter", side_effect=(
            [process("explorer.exe")], [process("CPUZ_X64.exe")], [process("explorer.exe")],
        )):
            guard.require_hardware_access()
            with self.assertRaisesRegex(guard.HardwareAccessConflict, "cpuz_x64.exe"):
                guard.require_hardware_access()
            guard.require_hardware_access()

    def test_monitor_only_conflict_is_a_typed_pause_until_tools_exit(self):
        for name in ('hwinfo64.exe', 'hwinfo32.exe', 'cpuz.exe', 'cpuz_x64.exe'):
            for scope in ('control', 'gpu_control', 'independent_case_control'):
                with self.subTest(name=name, scope=scope), mock.patch.object(
                        guard.psutil, 'process_iter', return_value=[process(name.upper())]):
                    with self.assertRaises(guard.HardwareAccessConflict) as caught:
                        guard.require_hardware_access(scope)
                    self.assertIn(caught.exception.kind, guard.RECOVERABLE_ACCESS_KINDS)
                    self.assertIn(name, str(caught.exception))
                    self.assertNotIn('restart HeatMap', str(caught.exception))

    def test_competing_controller_still_requires_explicit_restart(self):
        with mock.patch.object(guard.psutil, "process_iter", return_value=[
                process("HwInfo64.exe"), process("FanControl.exe")]):
            with self.assertRaises(guard.HardwareAccessConflict) as caught:
                guard.require_hardware_access()
        self.assertIsNone(caught.exception.kind)
        self.assertIn("hwinfo64.exe", str(caught.exception))
        self.assertIn("Close", str(caught.exception))
        self.assertIn("restart HeatMap", str(caught.exception))

    def test_process_disappearing_before_info_read_is_skipped(self):
        vanished = mock.Mock()
        type(vanished).info = mock.PropertyMock(side_effect=psutil.NoSuchProcess(123))
        with mock.patch.object(guard.psutil, "process_iter", return_value=[vanished, process("cpuz.exe")]):
            self.assertEqual(guard.hardware_conflicts(), ["cpuz.exe"])

    def test_process_disappearing_during_iteration_does_not_hide_later_conflict(self):
        class Inventory:
            def __init__(self):
                self.items = iter((psutil.NoSuchProcess(123), process("hwinfo32.exe")))

            def __iter__(self):
                return self

            def __next__(self):
                item = next(self.items)
                if isinstance(item, Exception):
                    raise item
                return item

        with mock.patch.object(guard.psutil, "process_iter", return_value=Inventory()):
            self.assertEqual(guard.hardware_conflicts(), ["hwinfo32.exe"])

    def test_malformed_or_unreadable_inventory_is_not_treated_as_clear(self):
        for info in (None, [], {}, {"name": None}, {"name": "  "},
                     {"name": True}, {"name": 123}, {"name": object()}):
            with self.subTest(info=info), mock.patch.object(
                guard.psutil, "process_iter", return_value=[NS(info=info)],
            ):
                with self.assertRaises(guard.HardwareAccessConflict):
                    guard.require_hardware_access()

    def test_empty_secure_system_kernel_name_is_skipped_without_skipping_real_tools(self):
        with mock.patch.object(guard.psutil, "process_iter", return_value=[process(""), process("CPUZ.exe")]):
            self.assertEqual(guard.hardware_conflicts(), ["cpuz.exe"])
        with mock.patch.object(guard.psutil, "process_iter", return_value=[process("")]):
            self.assertIsNone(guard.require_hardware_access())

    def test_enumeration_errors_fail_closed_without_exposing_exception_details(self):
        for error in (psutil.AccessDenied(42), OSError("private inventory detail")):
            with self.subTest(error=type(error).__name__), mock.patch.object(
                guard.psutil, "process_iter", side_effect=error,
            ):
                with self.assertRaises(guard.HardwareAccessConflict) as caught:
                    guard.require_hardware_access()
                self.assertIn("Cannot verify", str(caught.exception))
                self.assertNotIn("private inventory detail", str(caught.exception))

    def test_error_midway_through_inventory_does_not_return_partial_success(self):
        def inventory():
            yield process("notepad.exe")
            raise psutil.AccessDenied(42)

        with mock.patch.object(guard.psutil, "process_iter", return_value=inventory()):
            with self.assertRaises(guard.HardwareAccessConflict):
                guard.hardware_conflicts()


if __name__ == "__main__":
    unittest.main()
