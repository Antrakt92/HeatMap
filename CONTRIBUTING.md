# Contributing to HeatMap

[Overview](README.md) · [Setup](docs/SETUP.md) · [Technical reference](docs/REFERENCE.md)

## Report a problem

Use [GitHub Issues](https://github.com/Antrakt92/HeatMap/issues). Include the
version, relevant hardware, Windows version, reproduction steps and expected
result. Redact device identifiers and private paths from diagnostics.

## Local Windows checks

Use a clean checkout. Follow [Setup](docs/SETUP.md) through the virtual
environment and locked dependency installation. Stop before any driver,
launcher or hardware steps. Run these commands in PowerShell from the root.

```powershell
$python = ".\.venv\Scripts\python.exe"
& $python -m pip check
& $python -m unittest discover -s tests
& $python -m compileall -q (Get-ChildItem -File -Filter *.py).FullName tests tools
& $python tools/sync_runtime_manifest.py --check
& $python setup.py --verify
& $python setup.py --preflight
git diff --check
```

`--verify` checks the bundled DLLs and shared module on both architectures.
On x64, `--preflight` checks pinned packages and loads the verified CLR bridge.
It may report a PawnIO warning. On ARM Windows it checks the native Python,
psutil and Tk environment. Neither command starts a fan worker.

Use temporary data and mocked hardware for regressions. Run in a Git checkout
to include index checks for exact license bytes and tracked executables.
The [CI workflow](.github/workflows/ci.yml) also restores the runtime in a
disposable checkout and checks online license provenance. Its scheduled and
manual runs probe newer compatible packages separately from the locked set.
[Windows integration](.github/workflows/windows-integration.yml) exercises a
disposable scheduled task and a launcher fixture without elevation.

Report native checks separately. A clean test run cannot establish sensor
accuracy, a physical sign-in, fan restoration or desktop behavior on a specific
machine.

## Source layout

| Location | Contents |
|---|---|
| `overlay.py`, `compact_view.py`, `activity_charts.py` | Window, settings, sensor presentation and shared one-minute activity graphs |
| `run_as_admin.bat`, `launch.py`, `codex_detach.py` | Interpreter selection, backend routing and x64 task handoff |
| `windows_native.py`, `windows_telemetry.py`, `windows_gpu.py`, `native_discovery.py` | ARM Windows monitoring and firmware discovery |
| `volume_probe.py`, `storage_identity.py`, `storage_probe.py` | Bounded volume and device queries |
| `case_fans.py`, `gpu_fans.py`, `fan_common.py` | Worker lifecycle, ownership and recovery |
| `thermal_policy.py`, `hardware_access_guard.py` | Temperature policy and access conflicts |
| `setup.py`, runtime manifests and constraints | Verified runtime setup and dependency pins |
| `tools/`, `tests/` | Diagnostic helpers and regression coverage |
| `docs/` | Setup, technical reference and historical investigation reports |

Keep changes focused and add regression coverage for behavior fixes. Preserve
runtime hashes, hardware identity checks and controller-restoration behavior.
Do not commit real diagnostic output, local configuration or downloaded installers.
