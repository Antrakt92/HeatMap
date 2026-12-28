# HeatMap open work

Keep unresolved risks and reproducible follow-ups here. Move completed work
to Git history. Consult the [earlier investigations](docs/audit-history-2026-11-20.md)
for the original symptoms and evidence. Historical readings do not establish
the current state of any machine.

The [project instructions](AGENTS.md#release-policy) govern publication.
Physical observations below are optional follow-ups for an authorized live
session. Do not trigger an installer, force a fault or change hardware settings
to complete the list.

## P1 - Windows freeze and native process lifetime

The cause of the September 2026 machine freeze remains unknown. The system
events and lack of a new dump do not establish what failed. A separate CLR
crash occurred around a driver update. A later unexpected exit lacked enough
evidence to explain it. Preserve this distinction in any follow-up.
See the [freeze investigation](docs/freeze-and-fan-ownership-2026-09-06.md)
and [driver recovery report](docs/driver-recovery-audit-2026-10-22.md).

- On a recurrence, compare the affected build, time, process exit evidence
  and any available Windows event or dump evidence with permission. Redact
  identifiers and paths. Keep extended stability and native-call hangs open.
- During normal use check the handoff for both sensor-first and worker-first
  interruptions. Distinguish a verified release from pending or unknown
  restoration. A conflicting controller must still block takeover. Use mocks
  to reproduce unavailable drivers and loss of ownership.
- A second window timeout previously exhausted the restart allowance for
  the session. Simulated repeated timeouts now recover both controllers,
  including a GPU that stayed on its driver curve. Observe the countdown
  and return to normal during natural interruptions. The cause of the long
  UI updates remains unknown. Compare slow controller polls with total
  refresh times if it recurs.
- During ordinary x64 use with HWiNFO or CPU-Z, check that sensor updates
  continue, enabled controls show one pause notice and the countdown starts
  on exit. After access clears, confirm that only previously enabled modes
  resume. The automated checks cover both detection orders, tools already
  open at launch, repeated interruptions and unconfirmed restoration.

## P2 - Storage and low-space recovery

The previously affected machine showed SATA controller resets and Disk 0 I/O
retries. The cause remains unconfirmed. Verify recovery from an ordinary
transient timeout, independent volume updates and bounded retries. Preserve
per-disk isolation and check DiskInfoToolkit compatibility on any runtime change.
See [volume isolation](docs/volume-isolation-audit-2026-10-03.md).

Check extended operation after free space has recovered, including status
publication and independent proof of controller release. Do not fill the
system volume for testing. Compare capacity after ordinary file operations.
Allow a storage refresh and check unknown or spanned mappings, hot-plug and
multiple partitions without guessing identity from names.

Automated tests cover expired volume rows before hardware initialization,
independent RAM and volume peaks during a sensor outage, and ARM64 drive
readings during a delayed counter refresh. Compare **Details → Free space**
with Windows after an ordinary volume refresh on each backend.

## P2 - Sign-in, sleep and controller recovery

- On x64 verify a normal sign-in with the existing `HWMonitorOverlay` task,
  least privilege and UAC. Check process lifetime independently of the calling
  host. Observe cold-start readiness, fan noise and recovery after sleep.
  [Setup](docs/SETUP.md) describes the two launch routes.
- Intermittent B850 startup tachometer loss and spikes have no confirmed
  physical cause. Check the three headers on the relevant board after a
  normal cold start. Keep firmware behavior, physical wiring, sensor validity
  and restoration evidence separate. A missing reading cannot prove a stop.
- On ARM64 verify sign-in and resume without elevation, x64 runtime loads
  or fan workers. Check the native counters, identified and unknown thermal
  zones, volume model and temperature fallback. Confirm that saving view
  settings preserves the original calibration and controller preferences.

## P2 - Cooling and sensor validation on supported x64 hardware

Compare simultaneous readings at comparable load. Check Core, Hotspot and
memory temperature independently of load and clock sources. The previously
reported large Hotspot–Core gap still needs independent verification.
The difference between AMD activity and Windows engine readings remains
unexplained. See [sensor sources](docs/sensor-source-audit-2026-09-24.md)
and the [current thresholds](docs/REFERENCE.md#temperatures-and-thresholds).

- Observe peaks, sound alerts on and off, missing data and recovery during
  ordinary use. Never induce overheating. Keep actual RPM, percentages
  estimated from reference speed and measured duty distinguishable.
- For existing commissioned setups check responsiveness with menus and
  dialogs open, standby-to-assistance transitions and return to driver or
  firmware control. Verify external curve conflicts and their lockout using
  the [coexistence policy](docs/shared-monitoring-2026-09-24.md).
- On applicable B550 wiring verify extended stability, noise and physical
  airflow separately from tachometer response. Matched-load comparisons
  remain open. See [shared fan evidence](docs/shared-fans-2026-09-06.md).

## P2 - Desktop placement and interaction

Check ordinary application windows, browser picture-in-picture and native
menus with both Raise on edge and Always on top. Verify keyboard focus,
submenu ordering and return to the desktop layer after leaving the menu.

- Hover at the right edge, leave and return. Click readings, the title and
  the menu. Check that the window stays put and returns beneath applications
  without taking focus away from the active application.
- Check maximize, minimize, Show Desktop, a hidden taskbar and repeated use
  of the button beside the clock. Repeat with Raise on edge turned off.
- Check menus, CPU reference entry, dragging and a missed mouse release when
  the shell changes. Expand Details and warnings near the lower edge. Keep
  the widget within the work area without moving it unnecessarily.
- Check closing during startup and while a dialog is open, then restart.
  Verify visibility and access to desktop icons.
- On the next normal sign-in, confirm a single window when the installation
  is also accessible through a directory junction. Automatic checks cover the
  existing task, mismatched paths, changed permissions and disabled preferences.
- Switch between Compact, Expand and Show details during a normal workload.
  Compare the bold readings with the last point on each graph. Hover over
  the same sample in both graph sizes and check the age and value across
  sleep and resume. Compare the case graph with the mean RPM of the visible
  SYS rows. Check a GPU load source switch during normal use.
  Confirm that a restart restores the view and starts a fresh history.

## P3 - Multi-monitor and mixed DPI

- Try staggered screens, negative origins and mixed 100% and 150% scaling.
  Drag, save and restart on each. Test outer right edges, internal seams and
  taskbars, including supported top and right taskbars. Leave the registry alone.
- Verify that hovering at an outer edge leaves the widget on its own monitor.
  Disconnect and reconnect a display in normal, temporarily raised and Always
  on top modes. The window must remain accessible and save its new position.
- Offscreen Tk tests cover both views at three scales, including narrow rows
  that previously clipped readings and scrolling to an expanded RAM graph.
  Repeat on stacked physical displays with different scale settings and a
  taskbar along the seam. Check the peak, average and live number at each scale.
- Check wrapping, scrolling, menus and actual window order. Verify the title,
  close button and taskbar remain accessible. Exercise narrow layouts at 100%,
  150% and 200% with long warnings, missing readings, actual and estimated
  percentages and the SYS4 firmware indicator on the applicable board.

## Maintenance boundaries

`fan_common.py` already shares heartbeat, status validation, release checks,
journal staging and commissioning verification. Keep controller-specific ramp
policy separate. Review further duplication only for a demonstrated defect,
with both controller suites and failure-path tests.

## Deferred runtime upgrade

Revisit the bundle when a specific compatibility or security fix warrants it
or the scheduled dependency and license checks reveal a problem. Review
LibreHardwareMonitor, the matching PawnIO installer and shared module, DLL
graph, runtime lock, manifest, fixtures and licenses in one change.

- Require a clean-room restore and staged CLR smoke check before replacement.
  Test download, hash and import failures with the previous bundle intact.
- After an authorized driver change, distinguish the elevated CPU-only
  `setup.py --hardware-smoke` result from separate checks of GPU, RAM, storage
  and available fan readings.

## Suggested next checks

Start with desktop placement, then complete the mixed-DPI matrix on a suitable
setup. Keep unobserved checks open even after CI succeeds.
