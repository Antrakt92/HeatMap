# HeatMap sensor and cooling reference

[Overview](../README.md) · [Setup](SETUP.md) · [Contributing](../CONTRIBUTING.md)

Command examples assume the repository root. Optional fan control requires
Windows x64 and the exact hardware and wiring described below.
**Commissioning can change fan speeds on real hardware** even without `--enable`.
The scripts can also close HeatMap and write reports. Saved controls can resume
on the next launch.

## Sensor readings

On **Windows ARM64**, including under x64 Python emulation, HeatMap uses Windows
counters and firmware data. The main view shows CPU and GPU load, available
clocks, RAM and volume usage. Component temperatures appear only when identified.
`Display → Details` lists ACPI thermal zones. Firmware manages cooling.
See [Setup](SETUP.md) for sensor availability and first-launch requirements.

On **Windows x64**, the following readings depend on the installed hardware
and drivers.

| Component | Metrics |
|-----------|---------|
| **CPU** | Package/Tctl temperature, highest reported core frequency, load (%), RPM of both fans, and percentage when available |
| **GPU** | Core, Hotspot, and memory temperatures on separate rows, load (%), VRAM, and fans |
| **RAM** | Used/total GiB and usage (%) from one Windows memory snapshot |
| **Drives** | One compact row per volume: drive letter, device model, temperature, and fullness (%) |
| **Case** | RPM and available percentage for each SYS header; controller warnings when needed |
| **Warnings** | Overheating, a large Hotspot–Core difference, a previously spinning fan stopping under load, and memory/disk usage |

CPU, GPU and RAM readings refresh every two seconds. Volume usage and drive
temperatures refresh roughly every 30 seconds. A compact row such as
`C: 980 PRO 500GB 36°C 78.2%` shows usage for that Windows volume.
Use **Display → Details** to see free space in GiB for each volume.
`Diagnostics → Copy diagnostics` includes detailed capacity.

HeatMap pairs a volume with a temperature only when Windows identifies a single
physical disk by number. An unknown or spanned volume keeps its own usage
percentage. On x64, separate disk probes use Windows storage properties and
fall back to DiskInfoToolkit SMART. Unmatched disks can appear separately.
On ARM64, the volume probe uses Windows storage properties, including a
read-only UFS case-temperature query on supported devices.

Capacity rows, warnings, alerts, and usage peaks all use Windows volume readings. The warning panel also shows free GiB, using the same 80% warning and 90% critical thresholds. Volume read failures remain visible in the panel and Copy diagnostics. Expired readings are not displayed as current, and fresh volume rows remain available if hardware-temperature readings fail.

The warning panel shows current problems in brief; click it to copy full technical
diagnostics. A monitor pause shows the affected enabled controls, the blocking
tool and a countdown after it exits. Normal GPU standby and initial sensor waiting
do not add warnings; pending restoration and controller errors remain visible.
Failed autostart checks are reinspected every minute without changing task settings;
a successful check removes the warning. Failed task migrations require manual repair.

Fixed-volume discovery, capacity reads, and physical-disk mapping run in disposable
processes with an eight-second deadline, separately from CPU/GPU and SMART reads.
A failed volume is retried after five minutes; other volumes continue updating.
Each capacity reading retains its own age, so refreshing one volume cannot make
another volume's old reading appear current. These queries require no fan takeover
and do not install drivers or change disk contents.

Temperatures and memory/disk usage are color-coded:

- **Green** — below the warning threshold
- **Yellow** — elevated; keep an eye on it
- **Red** — the action threshold has been reached; a sound also plays if Alerts are enabled

Red does not prove damage or represent a universal hardware safety limit. These are
application thresholds; exact hardware limits depend on the model. High CPU/GPU
load and fan speeds do not, by themselves, mean overheating. Load and frequencies
use neutral colors; fans that are spinning normally are green. Gray means a value
is unavailable. Additional sensors without model-specific thresholds and recorded
peaks use neutral colors: their color does not establish that a component is safe.

### Temperatures and thresholds

On x64, the main GPU rows show `Core` (Core/Edge), `Hotspot` (junction),
`Memory temp` (video memory temperature) and `VRAM` usage. A missing Core
reading appears as `--`. Each temperature can trigger an alert independently.
`Display → Details` shows separate Hotspot and memory peaks. Peak usage
includes the highest observed CPU load, GPU load, VRAM and RAM use, and
the highest fullness percentage across volumes. Each peak can come from
a different sample. Peaks stay visible during sensor interruptions, while
live readings require fresh data. Use `Alerts & limits → Reset recorded peaks`
or restart HeatMap to clear them.

The thresholds below are built in. The menu lets you view them and toggle sound.

| Metric | Yellow at | Red / alert at |
|------------|-----------|-------------------|
| CPU Package/Tctl/Tdie | 70°C | 85°C |
| GPU Core/Edge | 80°C | 90°C |
| GPU Hotspot/Junction | 90°C | 105°C |
| GPU Memory | 85°C | 100°C |
| Samsung 980 PRO / 860 EVO | 55°C | 70°C |
| Other drives, conservative general threshold | 45°C | 55°C |
| RAM usage | 80% | 95% |
| VRAM usage | 90% | 98% |
| Disk usage | 80% | 90% |

Core/Hotspot/Memory thresholds are separate application warning settings, not
throttling limits read from the BIOS. A Hotspot of 108–110°C should not be treated
as a normal green state just because Core is substantially cooler. If it persists
under load, reduce the load and check the cooling; GPU clocks remain under driver
control. Optional case and GPU fan control is described below.

On x64, HeatMap uses AMD ADLX for GPU load when the GPU worker supplies fresh
activity for an unambiguous matching board. The reading is marked `drv`.
Otherwise it uses the busiest available Windows D3D engine on the selected adapter,
including 3D, compute, copy and video engines, following Task Manager's aggregation
rule. Engine percentages are not added. If valid D3D readings are unavailable,
HeatMap falls back to the driver's GPU Core activity counter; that counter can
differ substantially from Windows utilization and is marked `drv`. Different sampling intervals can
also cause small differences from Task Manager. Raw sensors remain in diagnostics.

On x64, CPU `GHz max` is the highest reported core clock. Sleeping cores
can retain a high reported clock. Package/Tctl readings take
priority over CCD temperatures. CPU load is busy time across logical processors,
not a frequency-weighted performance percentage.

On x64, GPU selection prefers available sensor devices, AMD/NVIDIA over Intel, then the
largest reported dedicated-memory capacity and a stable name/identifier tie-break.
Temperature and load do not choose the adapter. Diagnostics show its name and ID.
VRAM used/total must come from a complete pair on that adapter: Windows dedicated
memory first, driver memory second. Shared system memory is excluded. RAM and
VRAM capacities use GiB (1024-based units), distinct from decimal GB; their
percentages are calculated before display rounding.

`Δ` next to Hotspot continuously shows the temperature difference. When Hotspot
is at least 80°C, a difference of 25°C or more is yellow and 35°C or more is red;
a text warning appears after 10 seconds of continuous exceedance. This is a
diagnostic heuristic, not proof of bad thermal paste: first compare the sensors
and check airflow.

`CPU → Fan 1 / Fan 2` and `GPU → Fans` show measured RPM. `75% ctl` means the
controller command read back from hardware, not a percentage of maximum RPM.
If the controller does not report a percentage in automatic mode, HeatMap neither
calculates one from an incidental observed maximum nor borrows it from another
header. `0 RPM` is a measured zero; `--` means no reading. A SYS row appears after
rotation is detected and remains if the fan later stops. `SYS 5/P` denotes a
pump-capable header; the program does not infer its physical location from its number.

If the CPU controller does not report duty, you can set the rated speed through
`Cooling → CPU fan % reference`. `~90%` then means RPM / the specified rating,
not PWM: 1800 out of 2000 RPM is approximately 90%. The estimate can exceed 100%.
The stock fans on the [Noctua NH-U12A](https://www.noctua.at/en/products/nh-u12a/specifications)
are rated at 2000 RPM, or 1700 RPM with the low-noise adapter. This setting changes
only the display. A value of 0 disables the estimate; an incidental observed
maximum is not used. An available actual control percentage takes priority.

CPU and SYS rows display the estimate as `~77%`, without a `ref` suffix.
For SYS, the control sensor on the same hardware channel takes priority; otherwise,
HeatMap uses the saved RPM for that fan, verified at full speed. An unknown
percentage appears as `--%`. `FW` next to SYS4 means motherboard control.
For CPU, GPU, and SYS, only the percentage changes color: orange from 80%, red
from 95%. The color indicates proximity to full speed, not overheating, and does
not independently trigger a sound. The window fits its width to the content with
a smaller minimum size; long warnings wrap within that width.

On x64, the SMART fallback uses the drive's primary temperature.
`Display → Details` shows additional readings under `Disk sensors` when
available. HeatMap excludes SMART Warning/Critical limits from current readings.

On x64, VRAM shows used/total GiB and a percentage in its main row without enabling Details.
RAM separately shows system memory capacity. If VRAM capacity is unavailable,
the available percentage is still shown; unknown values are not inferred from
the GPU model.

The warning panel is hidden and takes up no space when there are no messages.
Unavailable drive rows release their space, keeping warnings close to the
remaining readings; the rows expand again when fresh drive data returns.
Muted sound is indicated by `Alerts: OFF` in the menu, without a permanent footer.
Elevated RAM/VRAM usage highlights the row itself; a separate message appears
only from 95% RAM or 98% VRAM usage. Temperature, missing-sensor, and control-error
warnings remain visible regardless of the sound setting. The panel shows three
priority messages and a count of the rest. Clicking it copies diagnostics with
all warnings and the full controller error reason; long paths and tracebacks do
not stretch the window. Messages distinguish confirmed return to motherboard
control from unconfirmed restoration.
Fan-stop detection requires a previously positive RPM followed by 10 seconds of
zero RPM while the relevant component is hot: CPU at 70°C or above; GPU Hotspot
at 85°C, Core at 80°C, or memory at 85°C or above. Any of these heat sources counts
for a case fan. A cool GPU in normal Zero RPM mode is not classified as faulty
because the CPU is under load. An unused header reading zero from its first
sample is not considered a fault. Case-fan assistance additionally requires
the header to have reported at least 200 RPM before stopping; a header that
only ever spun slower still raises the panel warning above. This is
tachometer-based detection, not a guarantee that every physical fan on a
splitter is spinning.

If the GPU exposes multiple tachometers, Fans shows them separately; a previously
working channel stopping while the GPU is hot makes Fans red. For a single
channel, `% ctl` is matched to its fan-control sensor; power limit is not used
as fan speed.

Loss of a previously available Hotspot/video memory temperature triggers a warning.
With automatic case fan control enabled, a missing required sensor is reported
immediately, even if it has never produced a reading.

### Automatic GPU fans

A separate **Cooling → Automatic GPU fans** toggle is available for the
**Gigabyte RX 7900 XT Gaming OC**. HeatMap reads Core, Hotspot, and memory
temperatures through the installed AMD ADLX and selects the highest speed
requested by the three curves. An integrated AMD adapter may coexist: HeatMap
selects exactly one matching Gigabyte board by name and PCI/subsystem identity,
independent of adapter order. Missing or duplicate matching boards block control.
On a cool card, `AUTO · Driver curve` means
HeatMap is monitoring while the fans remain on the saved driver curve. Control
engages only in response to the GPU's own temperatures: **Core at 60°C, Hotspot
at 78°C, or Memory at 78°C or above**. CPU temperature, case fans, and their errors
do not determine GPU fan speed. Full speed starts at **Core 75°C, Hotspot 90°C,
or Memory 90°C**. Feedback aims around **Core 60°C, Hotspot 80°C and Memory 80°C**,
with a normalized tolerance of 3°C for Core and 2°C for Hotspot/memory. These are
soft targets: correction adds at most 10 percentage points and does not accumulate
over time. Its ordinary ceiling is 95%; independent protective curves may request
more. A past emergency cannot latch this correction at 100%. The greatest
thermal request wins; missing readings never earn cooling credit. While HeatMap
intervenes, the minimum is 30%; normal increases are limited to 10 percentage
points per second. Full-temperature, stopped-fan and stale-data protection bypass
that acceleration limit. Decreases require 10 seconds of cooling and are limited
to two percentage points per second.
After 10 seconds of fresh readings with Core ≤50°C, Hotspot ≤68°C, and Memory
≤68°C, HeatMap verifies restoration of the saved curve and Zero RPM. These
are application thresholds, not the card's rated limits. The original Zero RPM
setting is preserved: if it is disabled in Adrenalin, returning control to the
driver does not by itself stop the fans.

An explicitly installed balanced driver profile provides continuous hardware
temperature response even when HeatMap is closed: **30°C → 23%, 50°C → 35%,
70°C → 60%, 80°C → 75%, 90°C → 100%**, preserving the current Zero RPM setting.
This table uses the driver's fan-curve temperature input; it does not establish
which displayed GPU sensor the driver uses. The separate software protections
above always monitor Core, Hotspot and memory independently. To preview this
exact-board profile after closing HeatMap, run
`.venv\Scripts\python.exe tools\configure_gpu_curve.py`; append `--apply` only to
save it. The tool requires fresh advancing readings, saves the previous curve
under `%LOCALAPPDATA%/HeatMap/gpu-fan-profiles/`, uses the normal GPU ownership
mutex/recovery journal, and verifies read-back. It changes fan settings only.
These numbers are application policy, not a universal optimum or guaranteed
temperatures. See [the current audit](audit-and-gpu-targets-2026-10-12.md).

`GPU → Cooling → AUTO N%+ · Hotspot/Core/Memory` shows the required minimum and
the governing sensor. The driver may request more cooling through its saved
temperature protection; when intervening, HeatMap preserves the original curve's
temperature points and never lowers its speeds. Driver full speed is retained
at or before 90°C at its input, sometimes earlier because of the original points.
Fans still shows RPM and duty read from hardware. There is no 100% test during
normal startup. It runs only through an explicitly started `commission_gpu_fans.py`
procedure and lasts 15 seconds. OFF or a normal HeatMap exit restores the previous
curve and Zero RPM and verifies the result. CPU settings, voltages, clocks, and
power limits are unchanged. Do not adjust fans through Adrenalin or another
application at the same time: a curve mismatch stops the controller.
Background Gigabyte Control Center may remain open for checking updates: its
presence alone does not pause GPU assistance. HeatMap still checks the saved
curve and Zero RPM before writes and at every GPU poll. A detected external
change stops assistance and preserves those external settings. This is ownership
verification, not detection of which GCC page is open. Known driver-installation
processes and other competing hardware tools remain blocked.

The command `.venv\Scripts\python.exe tools\commission_gpu_fans.py` runs the
full-speed test, checks restoration and writes a report. With `--enable` from
an administrator terminal, it also closes HeatMap, saves ON after verified
restoration and attempts to restart HeatMap. The script never requests elevation.
The menu toggle can start automatic control without this separate test.
No libraries or drivers are installed. If the worker is forcibly terminated,
the driver retains the last HeatMap curve, reaching 100% at 90°C at the driver's
own temperature input. On its next startup, the GPU controller checks the journal
of original settings and restores them if the GPU and current curve match a known
HeatMap state. External changes are preserved and reported as a conflict. Normal
shutdown removes the journal only after verified restoration. A power loss in
the milliseconds of a journal write can lose the journal itself (Windows cannot
fsync directories); the next start then cannot distinguish a leftover HeatMap
curve from a user curve, so it adopts the current settings as the baseline.
After a power loss, compare the active curve with your Adrenalin profile.
After a conflict, close other fan-control applications and toggle
`Automatic GPU fans` OFF → ON: this explicitly accepts the current curve and
Zero RPM setting. HeatMap verifies the GPU and journal, reads the current settings
twice, and archives the conflicting journal without writing the old settings to
the driver. A damaged journal, a different GPU, or changing settings prevents
re-enabling. If the current settings match a known unfinished HeatMap command,
normal verified restoration runs first. Autostart does not accept conflicts
automatically. Details, hardware results, and limitations:
[GPU fan control](gpu-fans-2026-09-06.md).

Before controlling the GPU, HeatMap waits up to 60 seconds for Core/Hotspot/Memory
and two updated samples, displaying `Waiting GPU`. This check precedes restoration
of an old journal and any new commands. Identity errors, conflicts, and invalid
readings are not bypassed by retries; normal cancellation during the wait stops
the worker without commands. Zero RPM on a cool card is not a reason to increase
speed. If data disappears before intervention, control stays with the driver;
after intervention, emergency cooling and verified restoration on failure remain
in place. Adrenalin curve changes made while waiting become the new baseline at
the next intervention. Repeated old readings neither lower the fan command nor
count toward the cooling hold time. GPU settings and cancellation are rechecked
before writing after a lengthy check; this also applies to old-session recovery.

### Automatic case cooling

#### B850 AORUS ELITE WIFI7 ICE: SYS1/SYS2/SYS3

This separate opt-in profile supports three running case fans on these exact
headers. It assists whichever component requests more cooling: CPU/CPU OPT or
GPU. Controller duty takes priority; where duty is unavailable, RPM divided by
the saved CPU rated-speed / verified GPU full-speed reference is used and marked
as an estimate in Cooling status. Equal percentages are not equal airflow.

Temperature requests can increase the command before the main fans spin up:
CPU at 80°C, GPU Core at 75°C, or Hotspot/memory at 90°C requests 100%.
GPU assistance starts at Core 60°C or Hotspot/memory 78°C, matching the GPU
controller. These are application choices, not manufacturer temperature limits.
The case minimum is 60%; normal rises are limited to 10 percentage points/second;
independent full-temperature and missing/stopped-feedback protection is immediate. Falls use
the existing 15-second hold and two percentage points/second limit. Missing
temperatures or CPU/GPU speed references requests full airflow; lost case
tachometers stop the controller and trigger verified handback.
Startup acceleration begins from the measured SYS RPM / commissioned reference
estimate, because an automatic-mode register may retain an obsolete manual duty.
Every CPU/GPU poll retains its source identity. All exposed GPU tachometers are
considered; a previously running channel disappearing or persistently stopping
under heat requests full case airflow. Zero RPM while cool remains normal.
Identical complete LHM readings are not proof of sensor freezing: these APIs do
not expose per-sensor generations. Missing/invalid reads and owner heartbeat
timeouts still trigger protection/handback; silent native caching cannot be
independently excluded by comparing values.

Run once from an administrator terminal, with HeatMap configured with valid
CPU/GPU RPM references:

```powershell
.venv\Scripts\python.exe tools\commission_b850_fans.py --enable
```

The explicit check closes HeatMap normally, tests 100% and 60%, and verifies
exact restoration before saving ON. Restart with `run_as_admin.bat` afterward.
Ordinary startup uses the saved calibration without another full-speed test.
An existing recovery journal is processed using exact hardware/register ownership
before startup waits for running tachometers and CPU/GPU temperatures. Restoration
confirms automatic mode before writing its retained manual duty and attempts every
owned header even when another fails. The explicit minimum-speed check aborts if
thermal protection requires more airflow; after six seconds at 60%, all three
tachs must still run and fall at least 5% below their verified full-speed readings.
Before takeover, the B850 controller waits up to 60 seconds for two consecutive
running SYS1/2/3 samples. Zero, sub-200 RPM and finite readings above 10,000 RPM
are retried without commands. Persistent out-of-range readings, malformed values
and wrong identities prevent control. Already-owned channels retain their normal
stop checks. If startup times out or the controller loses running tachometer
feedback, the overlay shows the reason and retries after 30 seconds under
firmware control. Each attempt requires two valid samples from all three
headers and confirmed release from the previous worker. Recovery never retries
unverified restoration, ownership conflicts or invalid sensor identities.
If feedback stays unavailable, check physical rotation, connections and
BIOS/Smart Fan settings. HeatMap does not force takeover to test a missing tach.
Results and the configuration backup are in `%LOCALAPPDATA%/HeatMap/`.
Cooling status shows `AUTO …% · SYS 1/2/3`; OFF and normal exit return the three
headers to their original motherboard modes. CPU, CPU OPT and SYS4 are not written.
PWM/DC selection is retained. A recovery journal covers interrupted register writes;
unknown external settings are preserved and stop assistance. Background GCC may
remain running; active motherboard fan changes must be made with HeatMap case
control OFF. Driver installers and other competing tools remain blocked.

#### B550 AORUS PRO AC profiles

This profile is intended only for the **Gigabyte B550 AORUS PRO AC** with working
**System Fan #1 and #2** tachometers on the independent IT8688E. By default,
**SYS4/SYS5/SYS6 remain under motherboard control**: normal SYS4 control in bundled
LHM disables the shared IT8792E automatic mode, affecting SYS5/SYS6. The Pump suffix
in the original sensor name denotes pump capability, not an installed pump.
The motherboard supports ordinary case fans on these headers. An isolated 100%
reading proves neither overheating nor a fixed BIOS setting. Even with air
cooling, the current public API cannot confirm that the shared EC has actually
returned to its original automatic mode; matching PWM does not prove EC restoration.
Exact sensor and controller identifiers are checked.
At startup, missing readings are checked once a second for up to 60 seconds.
If the supported motherboard's hardware-controller list is completely empty,
HeatMap repeats motherboard-only discovery every 10 seconds, at most five times
within the same deadline. This addresses LHM missing discovery because the hardware
bus was busy. CPU/GPU devices and drivers are not reopened. Already-discovered
controllers are not recreated during this wait. The window shows
`Case fans: waiting for sensors.`; no fan commands are sent until the channels and
CPU/Core/Hotspot/Memory temperatures are ready. Retries do not bypass duplicates,
foreign identifiers, a stopped fan, or a missing control object. An error before
takeover explicitly reports that no commands were sent and retains the FW label;
unconfirmed restoration after takeover remains a separate error.
This case profile does not control CPU/GPU fans. A separate verifiable profile
for SYS4/SYS5/SYS6 is described below; it does not use the old LHM SetSoftware
path for them. With a different motherboard or wiring, HeatMap continues monitoring
but rejects this profile. Header numbers do not mean “front” or “rear” fan.

The main overlay shows SYS fan readings without a separate Mode row. SYS4 shows
`FW` under the two-channel profile. **Cooling → Cooling status and policy** displays
the mode and controlled channels (for example `AUTO 70% · SYS 1/2`),
the current reason for cooling, target percentage, and actual command, which
may exceed the target during a gradual decrease. The window updates without
interrupting sensor polling or the controller heartbeat.

#### Four case fans without BIOS changes

For air cooling with fans on **SYS1/SYS2/SYS4/SYS5** and an unused SYS6, you can
explicitly enable the shared profile. From an administrator terminal:

```powershell
.venv\Scripts\python.exe tools\commission_shared_fans.py --enable
```

With or without `--enable`, the check closes HeatMap, backs up the configuration,
tests full speed on all four fans and verifies return to motherboard control.
After successful restoration the script attempts to restart HeatMap.
Only `--enable` saves the verified profile. Results and the backup are stored
in `%LOCALAPPDATA%/HeatMap/shared-controller-2026-09-06/`.
This command does not change sound or autostart settings.

With this profile, **Cooling status and policy** shows `AUTO …% · SYS 1/2/4/5`. All four fans follow the same
temperature curve. The unused SYS6 on the same controller is held at a 100%
command; detecting its tachometer stops this profile. CPU and GPU retain their
own control. To return control to the motherboard, turn off
**Cooling → Automatic case fans**.

The shared profile uses a separate signed `IsaBridgeEC.bin` from PawnIO.Modules
0.2.10, with the AMD decode mask fix, SHA-256 verification, and checks of the
original registers. The installed PawnIO driver and NuGet DLLs are not replaced.
The actual EC mode is read after takeover, during operation, and after restoration;
the original PWM/mode registers are saved and restored. A nonzero command is set
before switching to manual control. Details and verification boundaries:
[four-fan validation](shared-fans-2026-09-06.md).

A nonzero RPM means rotation regardless of the percentage: 100% on SYS5 does not
mean the other fans are off. The command percentage and fraction of rated RPM
(`~`) are not measured airflow; they cannot alone be used to compare different
fan models.

On x64, disk temperatures and model names are read in separate processes, one per
physical disk confirmed by Windows device aliases. Mounted volumes are joined
only through their confirmed disk extents; unmounted disks remain separate rows.
Each probe has an eight-second timeout and refreshes approximately every
30 seconds. Windows storage temperature properties are preferred; unsupported
drivers fall back to direct identification with the pinned DiskInfoToolkit bundle,
without global device enumeration. Secondary NVMe temperatures remain in diagnostics.
The fallback retains the LHM SMART policy, including enabling SMART if initial
attributes are unusable. The processes never control fans or modify user files.

A slow disk cannot block CPU/GPU updates. Failed disks wait five minutes before
retrying, while healthy disks keep updating. Expired readings are hidden after
45 seconds; errors remain visible, and identified model names survive a later
temperature timeout. Shutdown cancels the disposable storage readers.
`"storage_temperatures_enabled": false` in `overlay_config.json` disables these
probes explicitly; the default is `true`. Windows volume fullness remains available.

Before opening sensors and at every poll, HeatMap checks for known monitoring
and fan-control tools, AMD AtiSetup, and live PnP driver/device changes
(installation, uninstall/forced removal, device enable/disable/restart/removal and
rescan). Read-only PnP enumeration, export and package staging remain available.
Monitoring tools share one policy, including CPU-Z, HWiNFO,
FanControl, SIV, EasyTune, GCC and Ryzen Master, alone or together:
HeatMap keeps read-only CPU, GPU, motherboard fan, and storage monitoring available
while B550 case control remains paused. The separately commissioned independent
B850 profile and GPU assistance may continue beside GCC alone, with their own
ownership checks. Other listed tools pause both. RAM usage comes from Windows.
HeatMap confirms handback of the affected controllers before shared reads and
disables the additional DDR5 SPD/SMBus inventory. Full sensor inventory returns
after 15 seconds without a conflicting tool.

HWiNFO and CPU-Z can start before or during a session. After they exit,
HeatMap waits for 15 seconds of verified access for each affected controller.
A returning tool or a long gap between checks resets this wait. With fresh
native temperatures, HeatMap starts only the enabled modes it deferred at launch
or stopped for this pause. A stopped controller must have exited and reported
successful restoration or confirmed it sent no commands, with no pending
recovery, settings conflict or publication error. Switching a mode off cancels
its restart. The two Cooling menu entries reflect the current pause.

FanControl, SIV, EasyTune and Ryzen Master may change settings. Even a brief
appearance blocks automatic takeover for the rest of the session. GCC has
the same effect for B550 case control. Review settings and close the competing
tool before restarting HeatMap. An external GPU curve change still requires
the explicit conflict procedure described under automatic GPU fans.

An installer detected before the next sensor call pauses native monitoring and
stops fan assistance normally. Monitoring checks access every two seconds and
reopens its native reader after 15 seconds of uninterrupted verified access,
successful closure of the old reader, and confirmed fan handback. Another driver
operation resets this wait. Windows RAM and volume capacity remain available.
Storage-temperature polling also resumes after the pause. For each enabled fan
controller that stopped for the pause, an exited process, confirmed handback
and fresh native readings allow one automatic restart attempt. If the sensor
monitor requested the stop, the window polls responsively for two seconds
after monitoring recovers. If only a controller detected the interruption,
its control scope must stay clear across 15 seconds of responsive polls.
The new controller checks hardware access and ownership again before taking over.
An unknown conflict, failed native closure, or unconfirmed fan handback still
requires intervention. This cannot guarantee recovery from a driver removed
during an in-flight native call.
An empty secondary display adapter does not repeatedly reopen a healthy GPU monitor.
Standard AMD Adrenalin is not blocked. For the ambiguous `gcc.exe` name, HeatMap
checks compiler/runtime files to recognize MinGW/MSYS and w64devkit installations;
compiling software does not restrict sensors. A deliberate pause with confirmed
fan restoration shows the access conflict without misleading controller-failure
or OFF → ON instructions.

On x64, HeatMap disables saved case-fan control on a board that does not match
its selected profile. B550 calibration cannot activate the B850 profile. On the exact B850
board, IT8696E tach channels 0/4 display CPU/CPU OPT and 1/2/3 display SYS1/2/3.
Display mapping alone does not enable control; the separate commissioning check
above is required.

This reduces competing access but does not guarantee detection of every driver
or elimination of system freezes. Copy diagnostics uses a snapshot from the main
sensor thread, including its age, without opening another hardware monitor.
Snapshot age appears before the readings, and old or paused snapshots are marked
as historical so they cannot be mistaken for live measurements.

For the supported B550 setup, confirm the board, connected fans and saved
profile before using **`enable_case_fans.bat`**. The tool uses the selected
profile, including B850 if configured. Follow the separate B850 commissioning
instructions above for that board.

Activation requests elevation, closes this checkout's running HeatMap instance
normally, checks RPM at 100% and verifies restoration of the previous control.
It backs up any existing settings before saving the calibration and enabling
automatic case fans. It preserves the sound preference, attempts to enable
autostart and launches HeatMap. Check `autostart_ok` separately in
`%LOCALAPPDATA%/HeatMap/activation-result.json`. Backups are in the same folder.
Use **Cooling → Automatic case fans** to disable control.

Each component has its own linearly interpolated curve; the **highest cooling
demand** is selected, not an average temperature:

| Sensor | Temperature → case fan command |
|--------|--------------------------------------------|
| CPU | 40°C → 60%; 60°C → 70%; 75°C → 90%; 80°C → 100% |
| GPU Core | 40°C → 60%; 60°C → 80%; 75°C → 100% |
| GPU Hotspot | 60°C → 60%; 80°C → 80%; 95°C → 100% |
| GPU Memory | 60°C → 60%; 80°C → 80%; 95°C → 100% |

A large Hotspot–Core difference while hot (35°C or more for 10 continuous
seconds), a missing required sensor, or a lost tachometer requires 100%. Increases take effect at the next poll
(normally 2 seconds); decreases require 15 seconds of cooling and proceed at
approximately 2 percentage points per second, with a 3-point deadband and a 60%
minimum. This is a conservative setting for this profile, not a universal formula
for all fans.

Anticipatory cooling boosts SYS1/SYS2 during a sustained temperature rise: a
10-second window, at least three samples spanning 6 seconds, a rise of at least
2°C, and at least two rising steps. A 5-second projection capped at +5°C is used
in the calculation; the increase over the original target is capped at 10
percentage points. Falling temperatures, a single spike, and steady temperatures
do not add a boost. This is a bounded response heuristic, not a prediction of the
actual future temperature. Base curves and emergency 100% retain priority.
Cooling status shows the reason and current command.

If a previously spinning SYS4/SYS5/SYS6 reports 0 RPM twice consecutively under
thermal load, SYS1/SYS2 receive a 100% target. An unavailable tachometer means
missing data, not a proven stop: a separate warning appears after 10 seconds.
This assistance does not replace a working fan or cooling repairs.

Starting B550 control from the menu or a saved setting can run a 15-second
full-speed check if calibration is missing or the saved channels do not match.
Explicit commissioning repeats that check. The command must
be confirmed and RPM must rise by at least 8% over its baseline (unless the
initial command was already 95–100%). No response means the wiring/mode needs
checking; the program does not switch PWM/DC blindly. During normal startup
with saved verification for the exact current channels, the controller gradually
selects speed from fresh temperatures and shows AUTO after reading the command
back. Old reference RPM values are not presented as a new full-speed check.
SYS4/SYS5 immediately receive the required nonzero command; the brief protective
100% setting inside LHM when switching SYS1/SYS2 remains, without the former
15-second test.

Before the first command, the original SYS1/SYS2 output bits are checked through
the public IT8688E report; an unavailable report or unsupported mode prevents
takeover. On exit, both the previous commands and restoration of these bits are
verified. This works around the current LHM mode-restoration limitation without
changing DLLs or writing to the BIOS.

After successful verification, the measured full-speed RPM is saved for each
channel. During another explicit check, a fan that is already spun up also passes
if it reaches at least 90% of that verified value and the 100% command is read
back. This prevents a false failure after a quick restart; reference RPM does
not replace current readings and is not recalculated at every startup.
The final status of a stopped process retains the restoration result instead
of turning into a stale-data message over time.

Status exchange accounts for Windows file locking: reads allow snapshot replacement,
and temporary write conflicts are retried with a total delay of no more than
0.63 seconds. A brief read failure uses the last confirmed report while it still
passes the existing freshness check (10 seconds for a running process).
A persistent write error still triggers restoration of the original control.
If the full shutdown report cannot be saved, the worker tries one compact report
that retains the actual restoration result. If that also fails, restoration
remains unknown to the window. Storage failures do not qualify for automatic
heartbeat recovery; review disk space and diagnostics before re-enabling control.
WinError 5 fix analysis: [report](fan-status-io-fix-2026-09-05.md).

Hardware validation results and limitations:
[report](thermal-control-validation-2026-09-05.md).

Control runs in a separate process that checks the window heartbeat and owner
process. On normal exit, an error, or loss of heartbeat, it restores the original
control through LHM and verifies readback. Restoration errors are reported
explicitly. The shared four-fan profile additionally records its pre-takeover
registers in a recovery journal, so the next controller start restores
motherboard control even if the previous worker was killed. A native driver
hang or a Windows hang still prevents any guarantee of software restoration:
restart Windows after such a failure. Forcibly killing the controller process
itself is recovered on next start for journaled profiles only. Do not run another fan controller (FanControl, SIV, GCC,
EasyTune) at the same time.

If the window stops responding for more than 15 seconds, the fan controllers
give control back to the motherboard or GPU driver. Each enabled controller
can restart once per verified exit, including after a later window timeout.
The previous process must have exited and confirmed restoration or reported
that it sent no commands. Pending recovery, a settings conflict, incomplete
evidence or a failed status write prevents automatic takeover.

The countdown requires fresh native temperatures, a recent access check
and responsive window updates. HeatMap normally waits two seconds. If the
wait starts within five minutes of that controller's last automatic restart
after a timeout, it waits 30 seconds to avoid rapid cycling. A gap over five
seconds between polls or loss of eligibility resets the wait. Turning a mode
off cancels its restart. Automatic retries never accept external GPU settings.
Copy diagnostics retains the most recent stop report and the retry count.

The UI renews both worker heartbeats between controller polls and layout passes.
A long refresh that continues making progress therefore does not starve the
controllers. Heartbeats still come from the UI thread: a single blocked call,
frozen event loop or lost owner receives no background keepalive and retains
the same 15-second watchdog. Slow controller polls and layout flushes are logged.
Regular refreshes now perform geometry work in short scheduled stages rather
than forcing the whole idle/redraw queue to finish. Edge-hover and controller
polling can run between stages. The final resized window is clamped to its
monitor's work area, including when a long warning expands the footer.

A transient GPU startup block detected before opening the native AMD interface
can also permit one automatic retry. The previous worker must have exited without opening
the interface or sending commands, with no pending recovery or restoration errors.
GPU control access must remain available for two seconds of responsive polling.
The longer wait above applies for detected monitor and driver pauses.
Worker-reported ownership conflicts after native initialization require manual review.
Automatic recovery preserves the GPU settings conflict check.

AMD also [distinguishes Current and Junction Temperature in Adrenalin](https://www.amd.com/en/resources/support-articles/faqs/DH3-038.html).
Sensor names were checked against the [source of the LibreHardwareMonitor version in use](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/blob/30395c48a7f912894a7c392db8c11e1b97859658/LibreHardwareMonitorLib/Hardware/Gpu/AmdGpu.cs).
For the [980 PRO](https://download.semiconductor.samsung.com/resources/data-sheet/Samsung-NVMe-SSD-980-PRO-Data-Sheet_Rev.2.1_230509_10129500052824.pdf)
and [860 EVO](https://download.semiconductor.samsung.com/resources/data-sheet/Samsung_SSD_860_EVO_Data_Sheet_Rev1.pdf),
Samsung specifies an operating range of 0–70°C. This exception does not apply
to all SSDs/HDDs; the previous conservative threshold for unknown models is retained.

The window is created before hardware sensors open and displays warmup status.
Sensor initialization and recovery run in a background thread, with at least
30 seconds between retries. Frequent screen-edge polling pauses when Raise on
edge is disabled or Always on top is enabled.

If sensors stop producing fresh data for more than 10 seconds, old values are
replaced with `--` and `Sensors: waiting for fresh data` appears. Stale data does
not repeat alerts; readings return automatically after a fresh sample. Persistent
errors from individual devices trigger recovery with the same retry delay.
With automatic case fans enabled, frozen sensor readings fail safe: after
6 seconds without an update the controller holds full airflow, and after
15 seconds it reports a fault and restores motherboard control.
After a drive update error, its cached readings remain hidden until a new sample.

Invalid sensor values are not displayed as real percentages or RPM. For CPU,
the highest valid temperature in the Package/Tctl/Tdie group is selected; if
those sensors are absent, the highest available CPU temperature is used.

## Desktop behavior

- **A fixed place on the desktop** — the widget stays in place beneath application windows
- **Dragging** — hold the title bar and drag it wherever you want
- **Alerts** — sound at the red thresholds in the table above; repeats no more than once a minute, and stale data does not trigger alerts
- **Autostart** — the least-privilege `HWMonitorOverlay` task runs the launcher at login with no configured delay. Windows determines startup order.
- **Always on top** — toggle through the settings menu (⚙)
- **Position memory** — remembers its location between sessions

After preflight, `run_as_admin.bat` selects the Windows backend. On ARM64 the
launcher starts HeatMap directly without UAC. The first launch may download
and verify ACPICA iASL for thermal identification.

On x64 the launcher requests elevation through UAC. When it detects Codex,
it first delegates startup to the verified Windows task so HeatMap can outlive
the Codex session. This route requires Autostart to be enabled.

`Raise on edge` temporarily raises the widget above windows when you hover over
the right edge of the work area. Its position and size stay unchanged: hovering
changes only window order, with no slide-out movement or animation. When the
pointer leaves both the edge and the widget, the widget returns beneath applications
and stays visible on uncovered desktop space. Moving into the settings menu,
its submenus, or a HeatMap dialog keeps it raised while you use those controls.
Leaving the widget, active edge, and settings closes the menu and dialogs
(cancelling unsaved input), then returns the widget to its desktop layer.
The next edge hover starts with the settings closed. Dragging keeps it raised
until the mouse button is released.

The hover zone excludes the taskbar, the Show Desktop button, and the internal
boundary between two monitors. With a right-side taskbar, use the edge immediately
to its left. Hovering over another monitor's edge raises the widget in its existing
location; it does not move it to the pointer. `Always on top` separately enables
permanent placement above applications.

While raised by either mode, HeatMap checks every 250 ms for an overlapping
topmost window, such as picture-in-picture video, and restores its position
above that window without taking keyboard focus. Its settings menus and dialogs
remain above the widget. Uncovered topmost windows do not cause reordering.

The window remains on the desktop continuously; covering it with an application
does not hide or recreate it. HeatMap does not attach its window to Explorer.
Placement beneath desktop icons is not guaranteed, so choose an area without
icons. Show Desktop/Win+D should restore the normal widget without stealing focus;
its layer check also runs with Raise on edge disabled. Windows Peek should not
make the widget transparent.

Drag the title bar to change position. On release, the window is constrained to
the monitor's work area. When resized or when a monitor disconnects, its position
is adjusted only as much as necessary to keep the widget and its controls accessible.
Expanding the window keeps the monitor containing its top-left corner when that
corner is inside the work area, even with another screen directly below.

## Controls

The main view groups CPU and GPU readings above the RAM and drive rows.
On x64 it also shows Case fans. On ARM64 the fan, Hotspot, video memory
temperature and VRAM rows are hidden.
The ⚙ title-bar button opens the settings menu with four sections.
The widget stays temporarily raised while the pointer is over its menu or dialogs;
leaving the widget, settings and active edge closes settings and ends the raise.

| Action | How |
|----------|-----|
| Move | Hold and drag the title bar |
| Settings | Click ⚙ in the title bar or right-click the overlay |
| Inspect a graph | Hover over a small or expanded graph in the full view. Click its heading or line to change size |
| Compact view | Compact or Expand in the title bar, or Display → Compact |
| Always on top | Display → Always on top |
| Autostart | Display → Autostart |
| Sound on/off | Alerts & limits → Alerts |
| Automatic case fans (x64) | Commission the matching B550/B850 profile first, then use Cooling → Automatic case fans |
| Automatic GPU fans (supported x64 profile) | Cooling → Automatic GPU fans |
| CPU fan percentage (x64) | Cooling → CPU fan % reference |
| Controller status | Cooling → Cooling status and policy... |
| Raise above windows when hovering at the edge | Display → Raise on edge |
| Extended metrics | Display → Details, or Display → Show details from Compact |
| Labels and thresholds explained | Alerts & limits → Colors, thresholds and sensor guide... |
| Sensor diagnostics | Diagnostics → Copy diagnostics |
| Prepare repair when PawnIO is missing (x64) | Diagnostics → Prepare verified PawnIO repair... or click `Driver: install PawnIO` when shown |
| Log | Diagnostics → Open log file / Copy log path |
| Reset peaks | Alerts & limits → Reset recorded peaks |
| Close | × button or Close HeatMap |

**Activity graphs** run from 60 seconds ago on the left to now on the
right. The bold number in each full-view heading is the current reading.
**60s peak** shows the highest available sample in the window. CPU and GPU
**Avg** is the arithmetic mean of the available load samples. Both summaries
appear after two readings. Missing samples leave gaps and do not count as zero.

CPU load, GPU load and RAM used share a 0–100% scale. On x64, **Case fans**
plots the average measured RPM across the visible SYS rows at each instant.
The scale adjusts to those speeds. A measured stop counts as zero. If any
visible fan lacks a reading, the average is unavailable. A different set of
fans or a switch of GPU load source starts a fresh graph for that metric.
Switching views or resetting session peaks preserves this in-memory history.
Restarting clears it.

Hover over a small graph to replace the peak with a past value and its age.
The live reading stays visible. Click a heading or line to see the numbered
scale, time axis and observed range. Click again to close it or select another
heading to switch graphs. An expanded graph scrolls into view when space is
limited. On narrow displays the graph can move below the readings.

**Compact** shows CPU and GPU temperatures where available, used RAM in GiB
and the current percentages. On a narrow display its three graphs move below
the figures.

Compact keeps the status and warning panel, including warnings for hidden
sensors. The view selection is saved with the other display preferences.
**Expand** restores the previous Details setting. **Show details** opens the
full view with Details enabled.

The rotating log records startup version and process IDs, normal shutdown requests,
process exits and unhandled main-thread errors. An abrupt external termination or
native failure can still prevent a final entry; a missing exit entry alone does
not establish the cause.

`Copy diagnostics` gathers information in the background. While
`Collecting diagnostics...` is displayed, the window remains responsive; the
result is copied to the clipboard when complete. Clicking again does not start
another collection.

If metrics do not fit within the monitor's work area, mouse-wheel scrolling
and a dark scrollbar appear. The title bar with its close button and the warning
panel remain fixed. Details can be collapsed again through the menu. Sensor and
layout checks are described in the [1.1.0 audit](audit-1.1.0.md).

Details recalculates the window size immediately, including while temporarily
raised. Long details wrap to the available width; an error does not leave the
bottom panel offscreen. On exit, the window hides before waiting for background
sensor cleanup (up to 5 seconds). Previous shutdown checks are described in the
[lifecycle audit](lifecycle-audit-2026-09-05.md); open checks for persistent
desktop placement are listed in [AUDIT.md](../AUDIT.md).

Startup, sensor, and error-handling check results are described in the
[follow-up audit report](audit-followup-2026-09-03.md).
The history of the former slide-out Peek behavior and sensor recovery is described
in the [September 5 audit](audit-2026-09-05.md).

### Autostart security

The source checkout and its virtualenv are writable by a regular user, so Task
Scheduler must not execute them with `HighestAvailable` without fresh consent.
HeatMap creates a `LeastPrivilege` task that runs the normal launcher.
Only the x64 route requests elevation. Old unsafe tasks are migrated through
a disable/verification/delete/re-create sequence. XML is passed to Task Scheduler
in memory, without privileged reading of a file from the user's `%TEMP%`.
A launch through a local directory junction can use an existing task for
the resolved installation directory. HeatMap resolves its own directory only,
confirms directory identity and checks the launcher arguments and working
directory as a pair. This leaves an already valid task unchanged.
Autostart must be configured by the same Windows account that opened the desktop
session; over-the-shoulder UAC using different administrator credentials is rejected.
The task explicitly uses ordinary interactive priority (Scheduler level 6), so
sensor deadlines do not inherit Scheduler's background CPU/I/O/memory priority.
Enabled owned tasks with the old background setting are migrated on startup;
disabled autostart preferences remain disabled.
A checkout path containing `%` is unsupported for the Task Scheduler action
because `cmd.exe` performs environment expansion. Silent privileged startup on
x64 would require a separate installation in an admin-owned location.
Automatic task restart is disabled to avoid repeated consent prompts.

## Technologies

- **Python** + **tkinter** — user interface
- **LibreHardwareMonitor** — x64 sensor readings through .NET interop (pythonnet)
- **Windows counters and ACPI** — native monitoring on ARM64
- **psutil** — additional system metrics
- **Windows API (ctypes)** — window placement beneath applications and raising without stealing focus
