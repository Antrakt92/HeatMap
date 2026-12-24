"""Separate shared monitoring from exclusive control and driver installation."""
from pathlib import Path

import psutil


CONFLICTING_PROCESS_NAMES = frozenset({
    "fancontrol.exe", "siv.exe", "gcc.exe", "easytune.exe",
    "cpuz.exe", "cpuz_x64.exe", "hwinfo32.exe", "hwinfo64.exe",
    "amdryzenmaster.exe", "ryzenmaster.exe", "amd-ryzen-master.exe",
    "amd ryzen master.exe",
    "atisetup.exe",
})
_UNREADABLE = object()
DRIVER_INSTALLER_PROCESS_NAMES = frozenset({'atisetup.exe', 'pnputil.exe'})
TEMPORARY_MONITORS = frozenset({'hwinfo32.exe', 'hwinfo64.exe', 'cpuz.exe', 'cpuz_x64.exe'})
RECOVERABLE_ACCESS_KINDS = frozenset({'driver_change', 'inventory_unverified', 'monitor_active'})
_PNPUTIL_DEVICE_OPERATIONS = frozenset({
    "/disable-device", "/enable-device", "/restart-device", "/remove-device", "/scan-devices",
})
RYZEN_MASTER_PROCESS_NAMES = frozenset({
    "amdryzenmaster.exe", "ryzenmaster.exe", "amd-ryzen-master.exe",
    "amd ryzen master.exe",
})
_INVENTORY_ERROR = (
    "Cannot verify which hardware monitoring tools are running. "
    "Sensor access will be checked again automatically."
)


class HardwareAccessConflict(RuntimeError):
    """Exclusive sensor access is blocked or cannot be verified."""

    def __init__(self, message, *, kind=None):
        super().__init__(message)
        # Recovery callers must opt in to a known condition; an unclassified
        # conflict may also mean failed controller restoration and stays latched.
        self.kind = kind


def _pnputil_changes_live_devices(command):
    """Classify only a complete argv; unavailable arguments remain guarded."""
    if (not isinstance(command, (list, tuple)) or not command
            or any(not isinstance(arg, str) for arg in command)
            or not command[0].strip()):
        return True
    aliases = {'-a': '/add-driver', '-i': '/install',
               '-d': '/delete-driver', '-f': '/force'}
    args = {aliases.get(arg.casefold(), arg.casefold()) for arg in command[1:]}
    # Legacy -a/-i and -d/-f remain supported by Windows. Enumeration, export,
    # and package staging alone do not replace an in-use device driver.
    return bool({'/add-driver', '/install'} <= args
                or ('/delete-driver' in args and args & {'/uninstall', '/force'})
                or args & _PNPUTIL_DEVICE_OPERATIONS)


def _is_gnu_compiler(process):
    """Recognize GCC's compiler/runtime layout without executing another program.

    GCC.exe is also Gigabyte Control Center. A basename or a suggestive directory
    alone is insufficient; unknown/unreadable installations remain blocked.
    Inspect only this ambiguous process, never other command lines or paths.
    """
    try:
        executable = process.exe() if hasattr(process, 'exe') else None
        if not isinstance(executable, str) or not executable:
            return False
        binary = Path(executable)
        if not binary.is_absolute() or binary.name.casefold() != 'gcc.exe':
            return False
        if binary.parent.name.casefold() != 'bin' or not binary.is_file():
            return False
        root = binary.parent.parent
        if any('gigabyte' in part.casefold() for part in root.parts):
            return False
        # Match target/version trees, or the flattened portable compiler layout.
        if (binary.parent / 'cc1.exe').is_file() and (root / 'lib/libgcc.a').is_file():
            return True
        support = root / 'libexec/gcc'
        for compiler in support.glob('*/*/cc1.exe'):
            relative = compiler.parent.relative_to(support)
            if compiler.is_file() and (root / 'lib/gcc' / relative / 'libgcc.a').is_file():
                return True
    except psutil.NoSuchProcess:
        raise
    except (psutil.Error, OSError, ValueError):
        return False
    return False


def hardware_conflicts():
    """Inspect only ambiguous GCC and PnP installer processes beyond their names."""
    conflicts = set()
    try:
        # psutil substitutes ad_value when reading a protected process fails.
        # An unreadable name must not silently turn an incomplete scan into OK.
        processes = iter(psutil.process_iter(["name"], ad_value=_UNREADABLE))
        while True:
            try:
                process = next(processes)
            except StopIteration:
                break
            except psutil.NoSuchProcess:
                continue
            try:
                info = getattr(process, "info", None)
            except psutil.NoSuchProcess:
                continue
            if not isinstance(info, dict):
                raise HardwareAccessConflict(_INVENTORY_ERROR, kind='inventory_unverified')
            name = info.get("name", _UNREADABLE)
            # psutil reports Windows' Secure System kernel entry as an empty
            # executable basename. Unreadable names use ad_value instead.
            if isinstance(name, str) and name == "":
                continue
            if not isinstance(name, str) or not name.strip():
                raise HardwareAccessConflict(_INVENTORY_ERROR, kind='inventory_unverified')
            name = name.casefold()
            if name == "pnputil.exe":
                try:
                    command = process.cmdline()
                except psutil.NoSuchProcess:
                    continue
                except (psutil.AccessDenied, OSError):
                    conflicts.add(name)
                    continue
                # Package staging/enumeration is read-only for live devices.
                # Installation, forced removal and PnP state changes can detach
                # or replace devices during an in-flight native sensor call.
                if _pnputil_changes_live_devices(command):
                    conflicts.add(name)
                continue
            if name in CONFLICTING_PROCESS_NAMES:
                if name == 'gcc.exe':
                    try:
                        if _is_gnu_compiler(process):
                            continue
                    except psutil.NoSuchProcess:
                        continue
                conflicts.add(name)
    except (psutil.Error, OSError) as exc:
        raise HardwareAccessConflict(_INVENTORY_ERROR, kind='inventory_unverified') from exc
    return sorted(conflicts)


def require_hardware_access(scope="control", observed=None):
    """Monitoring tools share reads; EC controllers require exclusive ownership.

    A monitoring process is not evidence of a driver replacement. Apply one
    read policy to the entire tool inventory rather than per-program exceptions.
    Live installers still block native reads, even alongside monitoring tools.
    GPU control permits background GCC and verifies ADLX ownership. The separate
    B850 profile permits it only with exact independent-register ownership checks.
    A caller may collect the same inventory for all owners in one sensor poll.
    """
    if scope not in ("control", "monitor", "gpu_control", "independent_case_control"):
        raise ValueError("Unknown hardware access scope")
    conflicts = hardware_conflicts()
    if observed is not None:
        observed.extend(conflicts)
    if scope in ("gpu_control", "independent_case_control"):
        # GCC's updater/tray alone does not establish fan ownership. These scopes
        # verify ADLX curves or exact B850 registers; shared EC stays exclusive.
        conflicts = [name for name in conflicts if name != "gcc.exe"]
    installers = sorted(set(conflicts) & DRIVER_INSTALLER_PROCESS_NAMES)
    if installers and (scope == "monitor" or set(conflicts) - TEMPORARY_MONITORS == set(installers)):
        raise HardwareAccessConflict(
            "Driver installation detected: " + ", ".join(installers) + ". "
            "Sensor access will be checked again after driver activity finishes.",
            kind='driver_change',
        )
    if scope == "monitor" and conflicts:
        return "shared"
    if conflicts and set(conflicts) <= TEMPORARY_MONITORS:
        raise HardwareAccessConflict(
            "Fan control paused for " + ", ".join(conflicts) + ". "
            "HeatMap will check access automatically.",
            kind="monitor_active",
        )
    if conflicts:
        raise HardwareAccessConflict(
            "Hardware monitoring or driver tools are running: " + ", ".join(conflicts) + ". "
            "Close monitoring tools or finish driver installation, then restart HeatMap."
        )
    if scope in ("monitor", "gpu_control", "independent_case_control"):
        return "full"


class MonitorAccess:
    """Track stable access separately for the reader, independent owners and shared EC."""

    def __init__(self):
        self.tools = frozenset()
        self.locked = {}
        self._blocked = set()
        self._clear_since = {}
        self._last_check = None

    def observe(self, tools, now, clear_seconds, *, interrupted=False):
        self.tools = frozenset(tools) - DRIVER_INSTALLER_PROCESS_NAMES
        independent = self.tools - {'gcc.exe'}
        # A competing owner may have changed a curve or register. Its exit
        # alone never authorizes taking ownership again in this session.
        if interrupted or not self.recent(now):
            self._clear_since.clear()
        self._last_check = None if interrupted else now
        for scope, blocked in (('monitor', self.tools), ('control', self.tools),
                               ('gpu_control', independent), ('independent_case_control', independent)):
            competing = blocked - TEMPORARY_MONITORS
            if scope != 'monitor' and competing:
                self.locked[scope] = competing
            if blocked or scope in self.locked:
                self._blocked.add(scope)
                self._clear_since.pop(scope, None)
            elif not interrupted and scope in self._blocked:
                since = self._clear_since.setdefault(scope, now)
                if now - since >= clear_seconds:
                    self._blocked.remove(scope)
                    del self._clear_since[scope]

    def blocked(self, scope):
        return scope in self._blocked

    def recent(self, now):
        return self._last_check is not None and 0 <= now - self._last_check <= 5

    def clear_since(self, scope):
        return self._clear_since.get(scope)
