<h1 align="center">HeatMap</h1>

<p align="center">Hardware temperatures, load, memory and fan readings on the Windows desktop.</p>

<p align="center">
  <a href="https://github.com/Antrakt92/HeatMap/releases/latest">Download Python app</a>
  · <a href="docs/SETUP.md">Setup</a>
  · <a href="docs/REFERENCE.md">Sensor and cooling reference</a>
  · <a href="https://github.com/Antrakt92/HeatMap/issues">Report a problem</a>
</p>

<p align="center">
  <a href="https://github.com/Antrakt92/HeatMap/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/Antrakt92/HeatMap"></a>
  <img alt="Windows x64 and ARM64" src="https://img.shields.io/badge/platform-Windows%20x64%20%2B%20ARM64-blue">
  <a href="LICENSE"><img alt="MIT license" src="https://img.shields.io/badge/license-MIT-green"></a>
</p>

<p align="center">
  <img src="docs/heatmap-overlay.png" alt="HeatMap showing sample live readings, 60-second peaks and average CPU and GPU load" width="316">
</p>

Keep hardware readings on your desktop. HeatMap normally sits beneath
application windows, with optional Always on top and edge-hover modes. Drag the
title bar to position it. The app remembers its location.

Read the **current value** on the right of each graph. The line shows the
last minute, with the newest sample on the right. **60s peak** is the highest
reading in that minute. On CPU and GPU, **Avg** helps distinguish a brief
spike from sustained load. **Case fans** shows the mean RPM of the visible
SYS fans. **RAM used** shows the percentage and the used/total GiB.

Hover over a line to inspect a past reading while keeping the current one
visible. Click the heading or graph to [see the numbered scale](docs/heatmap-history.png).
Click again to close it.

Choose **Compact** in the title bar for just CPU, GPU and RAM. Warnings stay
visible. **Expand** brings back the full readings with the same history.

<p align="center">
  <img src="docs/heatmap-compact.png" alt="Compact HeatMap with sample CPU, GPU and RAM usage graphs" width="312">
</p>

## What it shows

The table describes Windows x64 with supported sensors. On ARM64, HeatMap
uses native Windows counters and firmware data. The [setup guide](docs/SETUP.md#windows-arm64-and-snapdragon)
describes the readings available on that backend.

| Component | Metrics |
|-----------|---------|
| **CPU** | Package/Tctl temperature, highest reported core frequency, load (%), RPM of both fans, and percentage when available |
| **GPU** | Core, Hotspot, and memory temperatures on separate rows, load (%), VRAM, and fans |
| **RAM** | Used/total GiB and usage (%) from one Windows memory snapshot |
| **Drives** | One compact row per volume: drive letter, device model, temperature, and fullness (%) |
| **Case** | RPM and available percentage for each SYS header; controller warnings when needed |
| **Warnings** | Overheating, a large Hotspot–Core difference, a previously spinning fan stopping under load, and memory/disk usage |

CPU, GPU and RAM readings update every two seconds; storage readings update
approximately every 30 seconds. Missing or expired readings stay marked as
unavailable. Use **Display → Details** for free space per volume, session peaks
and additional sensors. Use
**Diagnostics → Copy diagnostics** for a technical report.

## Installation

HeatMap selects its backend automatically. On x64 it uses LibreHardwareMonitor.
On ARM64, use native ARM64 Python. Windows supplies available CPU and GPU
metrics, memory, disk capacity and identified thermal zones. The firmware
manages cooling. HeatMap does not need elevation, PawnIO or the x64 DLLs on ARM64.

Use **64-bit Windows and 64-bit Python** with Tcl/Tk. Python 3.13 is a tested
choice on both architectures. The minimum Python version is 3.10. On x64,
administrator access is required for hardware sensors. The release ZIP contains
the Python application and requires a separate Python installation.

1. Download and extract the [latest release](https://github.com/Antrakt92/HeatMap/releases/latest),
   or clone this repository.
2. Follow the [setup guide](docs/SETUP.md) to create a virtual environment,
   install the pinned dependencies and prepare the verified monitoring runtime.
3. Start `.\run_as_admin.bat` from PowerShell in the extracted folder.
   The x64 launcher requests elevation through UAC. ARM64 starts without it.

The setup guide also covers the PawnIO driver needed for x64 CPU and motherboard
sensors. Runtime and driver downloads are verified before use.

## Controls

| Action | Control |
|---|---|
| Move the overlay | Drag the title bar |
| Open settings | Click the gear button or right-click the overlay |
| Inspect recent activity | Hover over a full-view graph for a sample or click to enlarge it |
| Switch between compact and full views | Compact / Expand in the title bar or Display → Compact |
| See free space and session peaks | Display → Details or Show details |
| Start measuring new peaks | Alerts & limits → Reset recorded peaks |
| Keep it above windows | Display → Always on top |
| Raise it temporarily | Display → Raise on edge |
| Start with Windows | Display → Autostart (UAC on x64) |
| Turn sound alerts on or off | Alerts & limits → Alerts |
| View thresholds | Alerts & limits → Colors, thresholds and sensor guide |
| Inspect controller status | Cooling → Cooling status and policy |
| Copy a report | Diagnostics → Copy diagnostics |

## Optional fan control

Monitoring works without automatic fan control. On x64, the Cooling menu can
start controllers for specific Gigabyte B550/B850 boards and the Gigabyte
RX 7900 XT Gaming OC. Saved settings can restart them at the next launch.
On a supported B550 profile without matching calibration, startup can include
a full-speed fan check.

After a temporary window freeze, enabled fan controls can resume automatically
once HeatMap verifies handback, fresh readings and access. The warning panel
shows the countdown. A second interruption within five minutes of a restart
requires 30 seconds of responsive updates. Turning a mode off cancels its retry.

If HWiNFO or CPU-Z opens, HeatMap keeps showing readings and pauses affected
fan controls. Once the tool exits, allow 15 seconds for access checks, then
a few seconds for fresh readings and controller startup. A mode you turn
off while waiting stays off. If HeatMap cannot confirm that the previous
controller released the hardware, check **Cooling → Cooling status and policy**
and **Diagnostics → Copy diagnostics** before retrying.

Review the [cooling reference](docs/REFERENCE.md#automatic-case-cooling) and
[GPU requirements](docs/REFERENCE.md#automatic-gpu-fans) before enabling a
controller. Temperature colors show application warning thresholds only.

## Help and development

If you see **Config read-only this session**, HeatMap has protected your
settings file. Check [settings and recovery](docs/SETUP.md#settings-and-recovery)
before editing or replacing it.

For a problem, include your HeatMap version, Windows version, relevant hardware,
steps to reproduce and a redacted diagnostic report. Review reports before
posting; they can contain device identifiers and local paths.

See [CONTRIBUTING.md](CONTRIBUTING.md) for checks and source layout,
[CHANGELOG.md](CHANGELOG.md) for release history and the
[setup guide](docs/SETUP.md) for missing-runtime or driver problems.

## License

HeatMap uses the [MIT license](LICENSE). Bundled runtime components retain
their own terms; see [third-party notices](THIRD_PARTY_NOTICES.md).
