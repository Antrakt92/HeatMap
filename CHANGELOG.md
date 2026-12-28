# Changelog

## 1.10.1 — 2026-12-28

- On x64, automatic case and GPU fan control can recover after repeated
  window freezes. Previously a second timeout could leave both modes off
  until you switched them off and on again.
- The warning panel shows the retry countdown. HeatMap checks for fresh
  sensor readings, available access and confirmed handback. It waits
  longer after closely spaced interruptions. Switching a mode off still
  cancels its retry.
- The window now signals both controllers between status checks so two
  slow reads are less likely to trigger a timeout. The 15-second watchdog
  still applies when the window stops responding.

## 1.10.0 — 2026-12-25

- See the current reading and 60-second peak beside each full-view graph.
  CPU and GPU also show the average load, making a brief spike easier to
  distinguish from sustained activity. The case graph shows the average
  measured RPM of the visible SYS fans.
- Hover over a small graph to inspect past readings without covering the
  current number. Click to enlarge it with a numbered percentage or RPM
  scale. On narrow screens the graph moves below the figures.
- Missing readings leave gaps and stay out of averages. A change in the
  GPU load source or the visible fan sensors starts a new graph for that
  reading. The other graphs keep their history.

## 1.9.0 — 2026-12-24

- See the last minute of CPU load, GPU load and RAM usage in the full view.
  On x64, CASE COOLING also plots the average measured RPM of visible SYS
  fans. Switching views keeps the history. Missing readings leave gaps.
- Click a heading or graph to enlarge it. Move the pointer across the graph
  to inspect a reading and its age. Click again to close it. Right-click
  anywhere on the overlay to open settings.
- Long readings wrap on narrow displays with large fonts. Opening a graph
  near the bottom of the window scrolls it into view.

## 1.8.1 — 2026-12-24

- Starting HeatMap through a Windows directory junction now recognizes
  an existing startup task registered for the same installation. This
  avoids an unnecessary task repair or a blocked launch. The launcher
  and working directory must still match, and Windows still asks for
  administrator consent on x64.

## 1.8.0 — 2026-12-24

- HeatMap now rechecks fan control automatically when HWiNFO or CPU-Z
  closes, even if it was open at launch. Enabled modes can resume after
  15 seconds of stable access, fresh temperatures and verified handback.
- One notice shows which controls paused and why. A countdown starts when
  the tool exits. The Cooling menu returns to **ON** after the wait.
  Anything you switch off while waiting stays off.
- Full sensor readings return when monitoring tools close. A competing
  fan controller, changed GPU settings or an unconfirmed restoration still
  prevents automatic takeover.

## 1.7.0 — 2026-12-24

- Choose **Compact** in the title bar for three rows with one-minute CPU,
  GPU and RAM usage graphs. Warnings stay visible. **Expand** returns to
  the full view with your previous Details setting.
- **Display → Details** now shows free GiB per volume and peak CPU, GPU and
  VRAM usage. Session peaks remain visible through sensor interruptions.
  Fresh RAM and drive space readings still count towards those peaks.
- Expanding the widget near a monitor boundary keeps it on the screen
  where you placed it. Graphs move below the numbers on narrow screens.
- Expired capacity readings disappear even during a slow startup. On ARM64,
  drive temperatures, warnings and peaks now follow the latest volume
  readings even when other Windows counters are delayed.
- Changing the Windows clock no longer shortens or extends the one-minute
  interval between sound alerts.

## 1.6.3 — 2026-12-12

- HeatMap keeps the original settings file intact if it cannot read it or
  back it up before retiring an old cooling profile. The overlay shows
  `Config read-only this session`. Changes made during that session are
  temporary. Use a regular, unlinked `overlay_config.json` in each installation.
- Saving display preferences on Windows ARM64 now preserves the desktop
  fan calibration and controller selections for the next x64 launch.
- Clicking a settings error no longer opens PawnIO repair. When the driver
  is missing, the repair command remains available under Diagnostics.
- Updated the Windows setup and troubleshooting guides. Automated checks
  now cover dependency updates and distinguish local Python environments
  from executables shipped in the source.

## 1.6.2 — 2026-11-20

- Restore automatic GPU and case cooling when a fan controller detects a
  temporary driver operation before the overlay's sensor monitor does. After
  verified handback, HeatMap waits for fresh native sensor readings and 15
  seconds of verified access in the controller's scope before starting it again.
- A competing fan control tool or unverified restoration still blocks automatic
  takeover. Diagnostics retain the cause of the controller's stop.

## 1.6.1 — 2026-11-20

- Automatic GPU and case cooling resume after a temporary hardware-access
  pause, such as AMD driver installer activity. HeatMap retries each enabled
  controller it stopped for the pause once it confirms the controller exited
  cleanly, firmware or driver control was restored, and native sensors are
  reporting again.
- Cooling diagnostics keep the original stop reason. The restarted controllers
  check hardware access and ownership again before taking over. GPU settings
  conflicts still require manual review.

## 1.6.0 — 2026-11-07

- B850 automatic case cooling retries startup after a 30-second pause if
  sensor readings have not settled within the first minute. It also retries
  after losing tachometer feedback during operation, once firmware restoration
  has been verified. Each attempt still needs two complete, valid samples
  before taking control.
- The overlay shows the reason and next retry while the motherboard controls
  the fans. Unverified restoration, hardware conflicts and invalid identities
  still stop automatic takeover.

## 1.5.4 — 2026-11-07

- Retry out-of-range B850 SYS1/2/3 readings above 10,000 RPM during startup.
  A transient spike can no longer end automatic case cooling before the
  readings settle. HeatMap still requires two consecutive valid samples from
  all three fans before sending any commands. Persistent spikes time out
  under firmware control and the warning identifies the affected header.

## 1.5.3 — 2026-11-06

- Show every unavailable, zero-RPM or below-200-RPM B850 case-fan header in
  the startup failure report and directly in the overlay warning. Previously
  the report stopped at the first missing channel and the overlay hid its cause.
- Check the remaining header identities before retrying missing startup readings,
  so an absent first tachometer cannot hide an invalid later channel.
- Retain the 60-second wait, two complete running samples before takeover and
  no-command behavior when startup feedback remains incomplete. This update
  does not repair a physical fan or establish why firmware reports missing RPM.

## 1.5.2 — 2026-11-03

- Retry a disk-temperature probe on the next scheduled poll after a transient
  failure, instead of leaving its temperature unavailable for five minutes.
  Repeated failures increase the retry delay to 60, 120, 240 and at most 300
  seconds; a successful reading resets the delay for that disk.
- Count time spent querying disks as part of the 30-second polling period.
  Slow or timed-out devices no longer add a further 30-second wait after each
  pass. This prevents two eight-second timeouts from stretching the next healthy
  disk sample beyond the 45-second freshness limit.
- Log disk-probe failures with their elapsed time and retry delay, and record
  successful recovery so intermittent problems can be investigated afterward.
- Keep the eight-second per-probe deadline, cancellation and child-process
  cleanup, stale-reading checks and independent volume-capacity reads. Drivers,
  dependencies, sensor thresholds and fan-control policies are unchanged.

## 1.5.1 — 2026-10-31

- Log the original reason and category when hardware access pauses because of
  driver activity or an unverifiable process inventory. These recoverable
  pauses previously could leave only a later "resuming sensor monitoring" line.
- Retain the most recent hardware-access pause and its start/recovery times in
  Copy diagnostics after live sensor readings return. A stopped fan controller
  can now be investigated without losing the guard event that stopped it.
- Keep the existing safety behavior: sensor reads resume only after verified
  access and confirmed fan handback; fan assistance still requires deliberate
  re-enabling after a safety pause. Drivers, dependencies, cooling thresholds
  and fan-control policies are unchanged from 1.5.0.

## 1.5.0 — 2026-10-31

HeatMap now runs on Windows ARM64 as well as x64. The same application selects
the appropriate monitoring backend automatically, while retaining the existing
x64 sensor access and commissioned cooling profiles.

### Windows ARM64 monitoring

- Add a native Windows backend for ARM64/Snapdragon computers. Read CPU load
  and frequency, GPU engine load and current frequency, RAM use, fixed-volume
  fullness and supported temperatures without administrator access, pythonnet,
  LibreHardwareMonitor or PawnIO. Detect the ARM host even under x64 emulation.
- Discover thermal associations from the computer's firmware. On supported
  SDM8380 systems, show identified CPU/SoC and GPU-zone temperatures in their
  component rows. Keep unidentified zones in Details and diagnostics rather
  than guessing which temperature belongs to a component. SoC/thermal-zone
  readings are distinct from x64 package, core and junction sensors.
- Match GPU utilization and current WDDM engine frequency to the same adapter.
  Exclude software adapters and withhold ambiguous readings. Retry failed
  Windows performance counters after 30 seconds while preserving independent
  GPU-clock and CPU/RAM readings.
- Read disk manufacturer/model from verified volume-to-device mappings,
  independently of temperature availability. Add read-only UFS case-temperature
  support when the standard Windows temperature property is unavailable.
- Keep firmware-managed cooling on ARM64. Hide unsupported fan rows and routine
  backend notices from the compact display; retain limitations and sources in
  diagnostics, and keep actual failures and stale readings visible.

### Display, settings and startup

- Shorten long drive names with an ellipsis after reserving room for temperature
  and fullness. Numeric readings remain visible at the tested display scales;
  the compact row keeps its model / temperature / percentage format.
- Preserve saved x64 fan-control flags when display preferences are saved on
  ARM64. Disable those controls only for the ARM session and prevent ARM CPU-fan
  calibration from changing the original computer's settings.
- Add `launch.py` as an architecture-aware entry point. ARM64 starts without
  UAC; x64 forwards to the verified elevated launcher. Native startup errors stop
  the launch instead of falling through into the x64 driver path.
- Add an updated desktop screenshot and clarify that release downloads contain
  the Python application, with separate setup and sensor/cooling guides.

### Dependencies and maintenance

- On x64 with Python 3.11 or newer, update the production pins: pythonnet
  **3.1.0 → 3.2.1** and pycparser **3.0 → 3.12**. Python 3.10 retains pythonnet
  3.1.0 and pycparser 3.0. Preflight selects the matching exact pins and rejects
  incomplete, unsupported or ambiguous conditional constraints. Native ARM64
  installations exclude pythonnet and continue to require psutil 7.2.2.
- Add optional firmware discovery using **ACPICA iASL 20260408**. The ARM launcher
  downloads the official executable on first preparation, checks its exact size
  and SHA-256, and caches it locally. Discovery disassembles a copied firmware
  table without executing firmware methods or uploading firmware. Validated
  profiles are cached by firmware hash; cache-write failures do not discard
  successfully discovered readings.
- Update CI tooling: actions/checkout **4.3.1 → 7.0.1** and actions/setup-python
  **5.6.0 → 7.1.0**, retaining commit-SHA pins.
- Add regressions for backend selection, copied settings, firmware associations,
  GPU identity, counter recovery, UFS replies and layout at three display scales.
  Bundled DLLs, PawnIO, thermal thresholds and commissioned fan-control policies
  are unchanged from 1.4.5.

### Upgrading and limitations

- Close HeatMap normally, preserve `overlay_config.json` and the original
  computer's commissioning data, then update the application and reinstall the
  dependencies using `requirements.txt` with `constraints-known-good.txt`.
  Use native ARM64 Python on ARM64; do not install the x64 PawnIO runtime there.
  See [Setup](docs/SETUP.md) for the platform-specific steps.
- Sensor availability depends on firmware and drivers. ARM64 fan RPM/control
  remains unavailable through the supported interfaces; some computers cannot
  expose identifiable component temperatures, GPU clocks or drive temperatures.
- Local Windows x64 validation passed 1,218 automated tests, runtime integrity,
  preflight and native integration checks. Elevated reads confirmed CPU/GPU/fan
  sensors and all four local disk temperatures; existing controller profiles
  restarted successfully. ARM64 hardware checks are recorded in the
  [portability audit](docs/portability-audit-2026-10-31.md). These checks do not
  establish extended gaming, sleep/resume, reboot/login or physical multi-monitor
  acceptance. Hosted CI was not run for this release.

## 1.4.5 — 2026-10-29

- Discover fixed volumes from Windows drive letters and types, avoiding a global
  filesystem enumeration that could time out and hide capacity for healthy disks.
  Keep individual volume reads isolated with the existing deadlines and freshness.
- Retain startup, normal shutdown, process-exit and unhandled main-thread error
  details in the rotating log to help investigate unexpected exits.
- Separate installation instructions and the sensor/cooling reference from the
  overview, and add a contributor guide.
- Configure weekly Dependabot update proposals. Runtime dependencies, drivers,
  sensor thresholds and fan-control policies are unchanged from 1.4.4.

## 1.4.4 — 2026-10-24

- Close settings menus and dialogs when the pointer leaves the temporarily raised
  widget, active edge and settings. Cancel unsaved CPU reference input and start
  the next hover with no stranded settings window.
- Recognize native Windows menus and dialog bounds while hovering, keeping
  settings usable when they extend beyond the widget.
- Restore raised HeatMap above overlapping picture-in-picture and other topmost
  windows without stealing focus or moving the widget. Apply this in both
  Always on top and edge-hover modes; keep normal desktop placement unchanged.
- Preserve settings dialogs and native submenu order above the widget during
  topmost recovery. Runtime dependencies, drivers and fan-control policies are
  unchanged from 1.4.3.

## 1.4.3 — 2026-10-22

- Resume sensor and storage-temperature monitoring after a temporary driver or
  process-inventory block clears, using a fresh native reader after 15 seconds
  of verified access and confirmed fan handback. Keep Windows RAM available
  during pauses, including its normal warnings and alerts.
- Restore an interrupted GPU fan session before waiting for missing or frozen
  temperature readings; new fan takeover still requires fresh complete metrics.
- Guard legacy PnPUtil driver-change commands and unavailable command lines.
  Keep read-only enumeration and package staging available.
- Renew fan-owner heartbeats between completed sensor-rendering stages, including
  storage and unavailable readings, so a long but progressing refresh does not
  unnecessarily stop automatic cooling. A single blocked call still times out.
- Split regular layout work into short event-loop stages and cache the window
  handle, avoiding repeated forced redraws that could block edge-hover and
  controller polling under load. Keep the resized widget inside the work area.
- Retry discovery of a temporarily absent B850 controller before taking fan
  ownership; wrong or ambiguous hardware identities remain blocked.
- Keep GPU and case-fan heartbeats alive between progressing UI layout passes,
  preventing a slow multi-pass refresh from exhausting watchdog recovery.
  A frozen UI still releases control through the unchanged 15-second watchdog.
- Log slow layout flushes separately to help trace future UI delays.
- Run autostarted sensor owners at normal interactive priority instead of
  background priority, reducing scheduling delays under load. Migrate enabled
  tasks with the old priority while preserving disabled autostart preferences.

## 1.4.2 — 2026-10-17

- Retry GPU cooling startup once after a temporary access conflict clears,
  instead of leaving Cooling in ERROR. Retry only when the AMD interface was
  never opened, no commands were sent and no recovery is pending; preserve
  driver-installation safeguards and the original diagnostics.
- Recover temporarily missing B850 motherboard sensors through guarded monitor
  reopening, and check pending fan handback before waiting for tachometers.
  Keep an unconfirmed restoration visible instead of treating it as success.
- Open settings only through the header gear button; right-click no longer
  opens the menu.

## 1.4.1 — 2026-10-12

- Recover a GPU heartbeat timeout after untouched driver-curve standby, as well
  as after verified restoration. Require explicit no-write/no-pending evidence;
  unknown ownership, conflicts and restore errors still block the single retry.
- Keep the UI polling chain alive after a transient refresh failure. Move manual
  Task Scheduler changes off the UI thread and show in-app notices without a
  native modal loop that stops fan-owner heartbeats. Keep the 15-second watchdog.
- Drain already queued storage/volume replies after a scheduling delay only
  when their timestamps prove completion within the existing deadline. Preserve
  their actual age, reject late replies and honor cancellation after the deadline.
- Include the last completed probe stage in disk timeout diagnostics, and log
  long UI refreshes and polling gaps to help identify future interruptions.

## 1.4.0 — 2026-10-12

- Add an explicitly commissioned SYS_FAN1/2/3 profile for the Gigabyte B850
  AORUS ELITE WIFI7 ICE. Case fans assist the greater CPU/GPU fan demand, retain
  a verified minimum, and return their owned channels to motherboard control.
  CPU, CPU OPT and other case headers keep their firmware settings.
- Smooth ordinary fan increases at 10 percentage points per second and reduce
  speed gradually after a cooling hold. During active control, critical
  temperatures and missing required temperature readings bypass the normal ramp.
- Balance the supported Gigabyte RX 7900 XT's software assistance with separate
  Core, Hotspot and memory protection and a bounded temperature correction.
  Sustained moderate temperatures no longer accumulate into a permanent 100%
  request. Restore the saved driver curve and Zero RPM setting after cooling.
  An explicit preview/apply tool can save a balanced driver curve; upgrading
  alone does not replace a user's saved profile.
- Strengthen fan ownership, interrupted-session recovery and partial-write
  restoration. Wait for startup tachometers after reboot, detect changed or
  lost sensor identities, and avoid treating identical valid LHM values as
  proof of frozen sensors. Preserve recovery evidence when handback is uncertain.
- Select the exact discrete GPU beside integrated AMD graphics, use fresh
  unambiguous ADLX load when available, and clarify driver-curve standby status.
  Show actionable health warnings and retry failed autostart inspections.
- Isolate SMART and Windows volume queries in bounded disposable processes.
  Keep capacity readings available through mapping failures, preserve each
  reading's age, drain final replies, and clean up failed or blocked probes.
- Harden runtime preparation and device-access guards, concurrent configuration
  saves, and cleanup after partially completed startup. Keep the locked DLL,
  driver and Python dependency versions unchanged.
- 1064 local automated tests pass (up from 868 in 1.3.0), with runtime integrity,
  preflight, compilation and local Windows integration checks. Hardware noise,
  extended gaming, reboot/login, Explorer and multi-monitor checks remain
  informational follow-ups; these settings are not a measured universal optimum.

## 1.3.0 — 2026-09-26

- Share fan-worker infrastructure through a new dependency-free `fan_common`
  module: heartbeat watchdog, status validation behind a contract matrix,
  terminal compact-key policy, commissioning wait-loop, journal envelope, and
  restore retry. Behavior is unchanged; the 19-row status contract locks every
  intentional case/GPU difference (command bounds, channel checks, standby,
  error wording and order).
- Read GPU load from all D3D engine counters (3D, compute, copy, video) as the
  README describes; keep AMD temperature aliases in a tested table; beep on
  VRAM alerts; ignore non-finite readings in alerts and recorded peaks; build
  the sensor guide from the live threshold tables.
- Harden automatic fan control: hold full airflow on frozen sensor readings
  and fault loudly after 15 seconds; require a 10-second continuous
  Hotspot–Core gap before gap-driven full airflow (including frozen frames);
  verify shared-EC PWM duties on restore; ride through transient command
  feedback loss while keeping instant faults for real conflicts; accumulate
  restore errors across the retry instead of overwriting them.
- Recover an interrupted shared-controller takeover from a journaled baseline
  on the next start, and restore verified firmware control explicitly.
- Verify the signed shared fan module during preflight and at overlay startup
  (tampering disables the shared profile instead of failing later); reject
  unrecognized extra DLLs before elevated launch; re-check for a newly
  started overlay before replacing the runtime; detect duplicate pins,
  sanitize installer metadata, cap download sizes, and clean up restore locks.
- Keep fresh volume capacity rows visible while hardware readings are stale;
  retry the peek check when the window is mid-transition; warn on high disk
  usage even when free space is unknown; document the 200 RPM case-assist
  floor; match CPU fans by sensor identity across duplicate chip names.
- Show the expected PawnIO installer hash in the repair dialog and re-verify
  size and hash at presentation time; distinguish launcher relay crashes from
  successful relays by exit code.
- 868 automated tests pass (up from 799), including the new status contract
  matrix, supply-chain guards, and hardware-failure simulations. Manual
  reboot, gaming, Explorer and multi-monitor checks remain informational
  follow-ups as defined in `AGENTS.md`.

## 1.2.8 — 2026-09-25

- Restore the exact previous DLL set after an interrupted runtime upgrade only
  when its saved hashes match; leave damaged backups for inspection.
- Let a Codex-started launcher hand startup to the independent Windows logon
  task, so closing Codex does not end the overlay.
- Keep sensor monitoring available alongside recognized hardware tools while
  pausing fan control when ownership is uncertain.
- Exercise clean-room runtime restoration on Python 3.10, 3.13, and 3.14 in CI.

## 1.2.7 — 2026-09-18

- Keep sensors and fan control running when a recognized GCC compiler is used.
  Distinguish its installation from Gigabyte Control Center, which has the same
  executable name. Unknown or unreadable installations still pause hardware access.
- Show intentional hardware-access pauses without false controller-failure or
  OFF → ON messages when fan restoration is confirmed. Keep unconfirmed
  restoration and controller errors visible.
- Put the age of diagnostic snapshots before their readings and clearly label
  old or paused readings as historical.
- Remove the empty space left by missing drive readings and keep status messages
  above the warning panel when they reappear.

## 1.2.6 — 2026-09-16

- Remove the separate Mode row from CASE COOLING to save space. Keep controller
  warnings in the overlay and full status in Cooling status and policy and Copy
  diagnostics. Preserve SYS header order when fan readings appear later.

## 1.2.5 — 2026-09-16

- Keep RAM as a standalone cyan row followed by orange drive rows, removing the
  combined MEMORY & STORAGE heading and extra storage title for a compact layout.

## 1.2.4 — 2026-09-16

- Combine the drive letter, device model, temperature, and Windows fullness into
  one compact storage row. Keep detailed capacity in diagnostics instead of
  showing used/total GiB in the main overlay.
- Match volumes to sensors by confirmed Windows physical disk numbers. Preserve
  safe separate readings when mapping is unknown or ambiguous, including volumes
  spanning devices; never match by model name or discovery order.

## 1.2.3 — 2026-09-13

- Replace misleading physical-drive fullness with separate Windows volume rows
  showing used/total GiB and percentage. Use the same volume source for warnings,
  alerts, and usage peaks; retain physical-drive temperatures independently.
- Preserve verified fan-restoration results in a compact fallback when the full
  shutdown report cannot be written. Storage failures remain errors and do not
  trigger automatic controller recovery.
- Keep fresh Windows volume readings visible when hardware sensors fail. Include
  their age in diagnostics and exclude stale readings from current warnings,
  capacity rows, alerts, and usage peaks.

## 1.2.2 — 2026-09-12

- Recover automatically once after a fan controller loses the window heartbeat,
  provided the old process has exited, restoration is verified, and the window
  is responsive again. Keep manual recovery for repeated failures, conflicts,
  unknown shutdown causes, and unconfirmed restoration.
- Preserve the actual controller shutdown reason in Copy diagnostics, including
  the previous report after recovery. Identify heartbeat expiry consistently
  during startup, sensor reads, and before fan commands.
- Keep the 15-second watchdog, verified rollback, and external GPU settings
  protections. Reject malformed controller stop causes before recovery.

## 1.2.1 — 2026-09-08

- Use ordinary version numbers for published releases. This release contains the
  same runtime fixes as 1.2.0-rc.8; only the version label and documentation change.
- Keep known limitations and unperformed hardware checks explicit in AUDIT.md
  and release notes. A new version number does not certify those checks.

## 1.2.0-rc.8 — 2026-09-08

- Check CLR/LHM compatibility in the candidate-dependency CI lane without
  incorrectly requiring production's exact pins; retain strict launcher preflight.
- Keep CPU fan readings and control percentages associated with the same board
  and channel. Show valid NVIDIA memory usage when VRAM capacity is unavailable;
  never interpret AMD memory activity as fullness.
- Request both fan workers to stop even if one heartbeat pipe cannot close;
  share the guarded stop sequence between hardware pause and normal shutdown.
- Reject wrong-profile, previous-launch and malformed case-controller reports.
  Surface owner-process lookup failures as startup errors for both controllers.
- Recheck GPU ownership after recovery-journal writes even without an additional
  caller callback, preserving an external fan-curve edit during the flush.
- Use one runtime restore lock across Windows path aliases. Preserve settings
  saved during commissioning shutdown, use the running Python environment for
  restart, and retain restart errors in the commissioning report.
- Require explicit restoration evidence before commissioning restarts HeatMap.
  See `docs/audit-cleanup-2026-09-08.md` for validation and remaining manual checks.

## 1.2.0-rc.7 — 2026-09-07

- Leave a cool GPU on its saved driver curve, including Zero RPM. Intervene only
  for GPU heat, preserve the original curve's cooling, and restore it after ten
  seconds of fresh cool readings. Reserve the 15-second GPU full-airflow sweep
  for explicit commissioning; reuse exact-profile case-fan calibration at startup.
- Recover from external GPU fan-setting conflicts through an explicit OFF/ON.
  Validate the GPU, journal and current settings; archive unknown external states
  without overwriting them. Automatic starts retain the conflict gate. Include
  expected and observed settings in diagnostics.
- Recheck ownership after slow pre-write work, and cancellation after the final
  native read. Apply the same safeguards before interrupted-session recovery.
  Preserve external edits and pending journals if recovery is cancelled.
- Prevent repeated GPU metrics from reducing fan commands or counting toward
  cooling hold time. Keep missing-sensor and frozen-metrics safeguards.
- Unload the installed ADLX library after termination, matching AMD's helper
  lifecycle. Invalidate released interfaces even on native errors, preventing
  double release. Three successive read-only open/close cycles passed on this PC.
- Require fresh full-airflow evidence in commissioning tools. Retain original
  startup errors when explicit no-command evidence proves no restoration is due.
- Remain a prerelease pending physical reboot/login, prolonged gaming/noise and
  Explorer/multi-monitor acceptance. No drivers, DLL versions or CPU tuning changed.

## 1.2.0-rc.6 — 2026-09-06

- Recover an empty motherboard-controller inventory at startup. The pinned LHM
  can miss discovery while its ISA bus mutex is busy; polling readings alone
  never rebuilds that inventory. Re-enumerate only the empty supported motherboard
  group, at most five times ten seconds apart within the existing 60-second budget.
- Keep CPU/GPU instances, preloaded fan settings and all takeover checks. Never
  reopen an existing controller or retry identity, conflict or native failures.
  Check cancellation, owner, heartbeat and deadline between close and reopen.
- Include controller inventory and rediscovery count in waiting, active and
  terminal diagnostics. Add regressions for boot recovery, bounded failure,
  invalid rediscovered hardware and cancellation during native operations.
- Remain a prerelease pending physical reboot/login and extended hardware checks.

## 1.2.0-rc.5 — 2026-09-06

- Start at Windows login without the fixed 30-second task delay. Keep ordinary
  UAC, preserve disabled/absent startup preferences and refuse foreign tasks.
- Create the overlay before Task Scheduler inspection. Check and migrate startup
  in the background; show failures without blocking the UI or fan heartbeats.
- Wait up to 60 seconds for missing case/GPU sensor readings before takeover.
  Require exact channels, valid temperatures and fresh GPU metrics; reject
  malformed values, conflicts, unsupported devices and native cleanup failures.
- Show waiting before the first sensor sample, preserve pending GPU recovery
  ownership, and treat normal cancellation before takeover as a clean stop.
- Allow readiness and full-airflow checks within commissioning time budgets.
  Preserve the original startup failure only with explicit no-command evidence.
- Keep preview status pending physical reboot/login and extended hardware/UI
  acceptance. See `docs/immediate-startup-2026-09-06.md` for verified live results.

## 1.2.0-rc.4 — 2026-09-06

- Add an opt-in, verified four-case-fan profile for the commissioned B550 AORUS
  PRO AC: SYS1/SYS2/SYS4/SYS5, with the unused SYS6 held at full duty. Use a pinned,
  signed PawnIO EC module and verify actual shared-controller restoration.
- Add isolated RX 7900 XT fan control using the installed AMD ADLX runtime.
  Core, Hotspot and Memory demand cooling independently; Hotspot reaches 100%
  at 90°C. Retain a driver heat-response curve, freshness checks and slow ramp-down.
- Journal original GPU fan settings before writes; recover recognized interrupted
  sessions on next launch. Preserve external fan changes and report ownership
  conflicts. Attempt all native cleanup operations even after a release failure.
- Preload full duty before both case profiles enter software mode. Check shared
  output/manual modes and independently attempt EC and primary-channel restoration.
  Reject nonfinite control bounds and stale commissioning evidence.
- Color the GPU fan percentage with the existing 80%/95% intensity thresholds,
  independently from RPM. Show GPU startup failures before the first sensor sample.
  Warn when a previously running fan disappears from enumeration under heat;
  preserve its temperature scope and retire obsolete channels after GPU replacement.
  Remove obsolete CPU combined-format and config-loader wrappers.
- Preserve exclamation marks in launcher paths, fail closed on inaccessible
  runtime ownership checks, and report filesystem races during DLL verification.
  Repair native launcher/Task Scheduler integration scripts for Windows PowerShell 5.
- Keep this release a preview pending real reboot/login, extended cooling/noise,
  Explorer and physical multi-monitor acceptance. See `docs/audit-1.2.0-rc.4.md`.

## 1.2.0-rc.3 — 2026-09-06

- Retry missing startup fan sensors up to four reads on the same hardware instance,
  with cancellable half-second waits before any control command. Reject duplicates,
  foreign identities, stopped fans and unavailable control objects immediately.
- Distinguish startup refusal before fan commands from unconfirmed restoration;
  retain firmware ownership labels when startup explicitly never acquired control.
  Diagnostics now identify missing control/tachometer counts and exhausted retries.
- Preserve the original startup failure in the activation wizard when explicit
  status confirms that no control commands were sent; retain restoration gates.

- Add bounded airflow assistance from sustained temperature rises and confirmed
  stops of previously running firmware-owned case fans under thermal load.
  Keep the existing temperature curves, full-airflow safeguards and slow decline.
- Show all headers as SYS numbers, distinguish firmware/unknown ownership in every
  controller state, and warn when a previously running fan tachometer disappears.
- Include observed case-fan readings and base/policy demand in controller diagnostics.
- Verify primary fan-output mode bits before takeover and after restoration;
  refuse unsupported or unreadable modes instead of trusting duty readback alone.
- Keep SYS4 and pump channels under firmware ownership regardless of instantaneous
  pump duty: LHM's secondary-controller switch affects their shared EC mode.
- Pause sensor access and restore owned fans when a known competing hardware tool
  appears; require restart after resolving the conflict. Copy diagnostics uses the
  sensor owner's cached inventory instead of opening another hardware monitor.
- Remove the CPU fan `ref` suffix and show an independently colored percentage
  beside each CPU/case fan: measured channel duty first, verified RPM reference
  otherwise. Retain `~` for estimates and show `--%` when unavailable.
- Match motherboard duty by exact chip/channel identifiers; reject ambiguous
  controls and clear percentages with stale sensor data. Orange from 80% and red
  from 95% describe fan speed, without changing thermal alerts or fan commands.
- Reduce unused width and wrap warnings within the content width; retain scaling,
  scrolling and readable layouts at higher DPI. Shorten the firmware marker to FW.

## 1.2.0-rc.2 — 2026-09-06

- Keep SYS1/SYS2 automatic cooling available when the separate pump controller
  prevents SYS4 ownership. Verify exact chip/channel identities and retain pump
  guards, full-speed verification, heartbeat and firmware restoration.
- Show selected automatic channels and SYS4 firmware mode. Add a live, nonmodal
  Cooling status and policy window with requested/commanded airflow and its cause.
- Support verified RPM references for both approved channel sets and preserve
  existing channel calibration when moving between two and three channels.
- Make fan slowdown depend on elapsed time after the cooling delay, including
  fractional intervals and duplicate timestamps. Report the limiting temperature,
  fail to full airflow on malformed demands and reset gap warnings on GPU changes.

- Keep one persistent desktop window. Hovering an exposed right edge temporarily
  raises that same window above applications; leaving lowers it without moving,
  hiding, cloaking or reparenting it. Remove slide animations and coverage hiding.
- Preserve the widget's monitor and coordinates across edge hover and topmost
  toggles. Fit content at its existing position, clamping only when necessary.
- Rename the existing edge setting to Raise on edge while retaining its saved
  preference. Menus, settings dialogs and dragging keep the temporary raise active.

## 1.2.0-rc.1 — 2026-09-05

- Fix stale Peek timers, quick re-entry during slide-out, monitor-specific hover,
  and transient cursor-query failures. Leave six pixels of the application edge
  reachable beside the preview.
- Stop drag/animation conflicts, recover missing mouse-release events, ignore
  duplicate releases, and keep released positions inside the monitor work area.
- Refit Details immediately in Peek, retain error panels on-screen, and adapt
  long detail lines to narrow and subsequently wider work areas.
- Complete cleanup after destroyed windows or event-loop failures; hide the
  overlay before waiting for workers. Ignore modal results after shutdown and
  allow PawnIO preparation retries after a worker-launch failure.
- Add 30 lifecycle/layout/shutdown regressions. Real Explorer, gaming and
  physical multi-monitor/mixed-DPI acceptance remain open for this candidate.

- Keep the independent desktop fallback hidden and DWM-cloaked when an application
  fully covers its location. Finishing a Peek slide no longer remaps that window
  over a game; the next edge preview and Show Desktop can reveal it again.

- Prevent clicks on the overlay from activating Tk's native wrapper and taking
  foreground ownership from the game. Handle WM_MOUSEACTIVATE explicitly while
  preserving mouse delivery and normal activation of separate settings dialogs.

- Restore component identity colors on group headings and sensor labels: blue
  CPU, purple GPU, cyan RAM, orange disks and mint case cooling. Reading colors
  continue to express their independent health/activity policy.

- Group the dashboard into CPU, GPU, case cooling and memory/storage; expose
  grouped settings through a header button. Keep Peek open while using menus.
- Show CPU fan duty when available, otherwise an explicitly configured approximate
  RPM/reference percentage. Match CPU Optional control to its own header.
- Make activity and unrated auxiliary readings neutral; share capacity alarm
  thresholds with row colors. Cancel queued/second beeps after sound is muted.
- Stop periodic re-embedding of an already positioned desktop fallback. Disable
  DWM shell transitions and cloak the composed surface while changing position
  and window layer; add native DWM and fallback timer regressions.

- Show used/total GB beside VRAM percentage in the main view and label RAM
  capacity explicitly as GB. Collapse the warning panel when empty; keep sound
  state in the menu and reserve RAM/VRAM panel warnings for critical usage.

- Hide the native Peek window during its return to the saved desktop position;
  finish Tk geometry and opacity changes before desktop placement, then show it
  without raising it. Prevent visibility recovery from showing a pending return.
- Prepare Peek entry off-screen before restoring opacity, including a new Peek
  that interrupts the previous return. Add real off-screen Tk/Win32 regressions
  for animations, repeated transitions, saved position, z-order and focus.

## 1.1.0 — 2026-09-05

- Keep expanded metrics reachable with scrolling while the header and warning
  panel stay visible; wrap long disk names and fit the current/Peek work area.
- Monitor every reported GPU fan, pair primary RPM with the correct fan control,
  and ignore unrelated power controls. Detect persistent hot GPU fan stalls;
  CPU-only heat does not turn normal GPU Zero RPM into an alarm.
- Apply CPU fan stall warnings to CPU heat and color confirmed stalled fan rows
  red. Report missing previously available GPU temperatures and required airflow inputs.
- Show concise controller errors with restoration status, count omitted warnings,
  and preserve complete details in click-to-copy diagnostics. Muted sound remains
  labelled when temperatures are normal. Add a sensor guide to the menu.
- Discard invalid saved fan calibration with a configuration warning, allowing
  settings to remain saveable. Source ZIP tests explicitly skip the Git-index-only
  check while retaining local artifact integrity tests.
- Add native Tk layout tests and regressions for the verified findings. Hardware
  curves, runtime dependencies, drivers and autostart security are unchanged.

## 1.0.2 — 2026-09-05

- Fix intermittent Windows Access denied errors that stopped automatic case fan
  control when its status file was being read. Shared snapshot reads and native
  replacement avoid the original reader/writer conflict.
- Retry temporary Windows file contention with bounded delays. Keep the last
  verified report through brief read failures, with the existing PID and freshness
  checks; persistent write failures still restore original fan control.
- Add native Windows regressions for open readers, transient and permanent locks,
  concurrent status traffic, expired cached reports and restoration after a
  status publication failure. No fan curve, driver or dependency changes.

## 1.0.1 — 2026-09-05

- Accept the real worker process behind Windows virtualenv redirectors; a valid
  native report no longer fails because its PID differs from the launcher PID.
- Preserve terminal restore/error reports after shutdown instead of marking them
  stale after ten seconds. Reject malformed active-status data and report directory
  write failures without crashing the UI.
- Persist verified full-speed RPM for safe restart checks when fans are already
  spinning fast. Validate complete channel correspondence for response/restore.
- Distinguish a failed control operation from a failed restoration in activation
  diagnostics. Require verified RPM evidence before saving automatic activation.
- Real B550 AORUS PRO AC activation, command/RPM response, original-control
  restoration and subsequent automatic regulation verified; see the linked report
  in README. This does not establish gaming temperature improvement.


## 1.0.0 — 2026-09-05

- GPU Core, Hotspot, memory temperature and Hotspot–Core are separate primary rows.
  Each temperature has independent color and alert thresholds; persistent hotspot
  gaps produce an actionable warning even when the ordinary GPU temperature is low.
- CPU and GPU fans show measured RPM and, when available, explicitly labelled
  controller duty. Removed observed-maximum estimates and ambiguous CPU fan/control
  matching. Added CPU Optional and detected system fan RPM.
- Always-visible warnings cover temperature, persistent fan stalls under load,
  hotspot gaps and memory/disk capacity; muted sound is labelled.
- SSD primary/composite temperature takes priority over additional sensors, which
  remain visible in Details. Samsung 980 PRO / 860 EVO use distinct warning limits.
- Added opt-in B550 AORUS PRO AC case airflow control for SYS1/SYS2/SYS4, conservative
  CPU/GPU curves, full-speed/RPM verification, heartbeat, ownership checks and
  readback of restored controls. Unsupported boards/wiring are rejected.
- One-time `enable_case_fans.bat` verifies the hardware profile, enables alerts and
  existing consent-based autostart, and launches the new overlay.
- No dependency, driver, DLL or silent-elevation changes. Native control recovery
  cannot be guaranteed after killing its worker or a hung driver; see README.

Validation: automated regressions, runtime preflight/integrity checks and hidden Tk
layout checks. Live activation results are machine-specific; consult the activation
report and AIRFLOW status. Physical multi-monitor/Explorer acceptance remains in AUDIT.md.
