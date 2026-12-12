# HeatMap

HeatMap is a Windows desktop monitor. The x64 version can also control
specific cooling hardware. A launch can restore saved controls or migrate
a scheduled task. Use a clean checkout for tests.

## Start here

Read the [overview](README.md) and [current work](AUDIT.md) before planning.
Use [Contributing](CONTRIBUTING.md) for the source map and local checks.
Open the relevant contract before changing behavior.

- For installation, launchers, autostart or runtime changes read
  [Setup](docs/SETUP.md), [autostart security](docs/REFERENCE.md#autostart-security),
  `run_as_admin.bat` and `launch.py`. The batch launcher probes interpreter
  pairs before selecting a backend. Only native-route exit code 20 permits
  x64 handoff. Preserve the verified task relay in `codex_detach.py`.
- For UI, readings, alerts, storage or cooling read the affected sections
  of the [technical reference](docs/REFERENCE.md). Check the matching tests
  and current callers. Dated reports document earlier builds and machines.
- For the shared fan module also read [its provenance](hardware_modules/README.md).
  Review `runtime-lock.json`, `runtime_sources.json`, `lib_manifest.json`,
  `constraints-known-good.txt` and third-party notices together before changing
  any pin or binary. Require verified origins and exact hashes.

## Keep hardware and user data safe

- On x64, LibreHardwareMonitor uses the CLR bridge and elevated sensor access.
  On ARM Windows, including emulated x64 Python, keep the native monitoring
  path free of elevation, x64 runtime loads, PawnIO and fan control. Preserve
  x64 settings and calibration on disk when disabling them in memory.
- Keep config reads distinct from first launch. A failed read or required
  backup must leave the original intact across UI actions and shutdown.
  In tests use temporary `CONFIG_PATH`, `LOG_PATH` and application-data
  locations. Keep real logs, diagnostics, settings and recovery journals private.
- Use fake sensors, controllers, clocks and Windows APIs. Test stale or missing
  readings through collection, display and alerts. Preserve bounded probe
  processes and match volumes by confirmed disk identity. Keep hardware I/O
  off the Tk thread and changes to `overlay.py` focused.
- Preserve exact board and adapter checks, ownership, heartbeats, restoration
  evidence and pending recovery. Exercise both worker-first and sensor-first
  pauses. A stopped process alone cannot prove release. Keep conflicts and
  uncertain handback from triggering a new takeover.
- Ordinary checks never start the overlay, request UAC, install a driver,
  register a real task or exercise cooling. Commissioning tools can issue
  hardware commands even without `--enable`. Use only a specifically requested
  live operation on the identified target. Never clear a journal to bypass a guard.

## Verification

Run the [local Windows checks](CONTRIBUTING.md#local-windows-checks) for code,
test, runtime or workflow changes. Run focused regressions first. Keep
[CI](.github/workflows/ci.yml) and [Windows integration](.github/workflows/windows-integration.yml)
in scope for affected paths. Restore and scheduler tests belong in disposable
environments. For prose alone verify claims, commands, links and the diff.

`setup.py --verify` checks artifacts. `--preflight` also checks the applicable
runtime. Bare `setup.py` can replace `lib/` on x64. Keep manifest sync in
`--check` mode for verification. A CPU hardware smoke check does not exercise
the other sensors or controllers.

During implementation update [open work](AUDIT.md) for confirmed findings
and closures. For UI, autostart, sensor or cooling changes give a short manual
checklist for the affected platform and state which live checks are outstanding.

## Release policy

A request to release HeatMap means an ordinary public GitHub release tagged
with a stable `X.Y.Z` version. Do not introduce a candidate stage or a version
suffix. Verify the published result has both draft and prerelease disabled.
Preserve existing tags.

Keep automated and runtime-integrity checks. Physical reboot, sign-in, gaming,
fan noise, Explorer and multi-monitor observations are informational follow-ups.
They do not delay a requested release or require separate approval. Report
untested behavior explicitly. This policy supersedes conflicting publication
conditions in historical reports and release notes.
