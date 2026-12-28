"""
Desktop Temperature Overlay
Desktop widget showing hardware temperatures and usage.
Sits on the desktop layer — above wallpaper, below all app windows.
Requires admin privileges for the x64 hardware sensor backend.
"""
import base64
import ctypes
import csv
import math
import re
import ctypes.wintypes
from dataclasses import dataclass
import json
import locale
import logging
import logging.handlers
import os
import queue
import shutil
import stat
import subprocess
import sys
import threading
import time
import uuid
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk, simpledialog
import winreg
import winsound
import xml.etree.ElementTree as ET

import psutil
from windows_native import windows_only_mode
from windows_telemetry import WindowsTelemetry
from compact_view import CompactView
from activity_charts import SectionCharts

from thermal_policy import (ThermalAdvisor, gpu_delta, delta_severity, finite,
                            GPU_GAP_WARN_DELTA, GPU_GAP_CRITICAL_DELTA,
                            GPU_GAP_MIN_HOTSPOT, GPU_GAP_PERSISTENCE_SECONDS,
                            TACH_PERSISTENCE_SECONDS)
from case_fans import FanWorkerClient, full_rpm_reference
from fan_common import fan_control_released
from gpu_fans import GpuWorkerClient, mode_text as gpu_fan_mode_text
from hardware_access_guard import (HardwareAccessConflict, MonitorAccess, RECOVERABLE_ACCESS_KINDS,
                                   require_hardware_access)
from storage_identity import volume_disk_number, physical_disk_numbers
from storage_probe import probe_disk, snapshot_data as storage_snapshot_data
from volume_probe import probe_volume

VERSION = "1.10.1"


# --- Paths ---
APP_DIR = os.path.dirname(os.path.abspath(__file__))
LIB_DIR = os.path.join(APP_DIR, "lib")
LIB_MANIFEST_PATH = os.path.join(APP_DIR, "lib_manifest.json")
CONFIG_PATH = os.path.join(APP_DIR, "overlay_config.json")
_LOG_FORMAT = "%(asctime)s [%(levelname)s] %(message)s"
_LOG_DATEFMT = "%Y-%m-%d %H:%M:%S"


def _get_log_path(env=None, app_dir=APP_DIR):
    env = os.environ if env is None else env
    local_appdata = env.get("LOCALAPPDATA")
    if local_appdata:
        return os.path.join(local_appdata, "HeatMap", "HeatMap.log")
    return os.path.join(app_dir, "HeatMap.log")


log = logging.getLogger("HeatMap")


def _configure_logging():
    logging.basicConfig(level=logging.WARNING, format=_LOG_FORMAT, datefmt=_LOG_DATEFMT)
    log.setLevel(logging.INFO)

    log_path = _get_log_path()
    abs_log_path = os.path.abspath(log_path)
    for handler in log.handlers:
        if getattr(handler, "_heatmap_log_path", None) == abs_log_path:
            return log_path

    try:
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(
            log_path, maxBytes=1024 * 1024, backupCount=3, encoding="utf-8"
        )
        handler.setLevel(logging.INFO)
        handler.setFormatter(logging.Formatter(_LOG_FORMAT, datefmt=_LOG_DATEFMT))
        handler._heatmap_log_path = abs_log_path
        log.addHandler(handler)
    except Exception:
        log.warning("Failed to configure file logging at %s", log_path, exc_info=True)
    return log_path


LOG_PATH = _get_log_path()

SENSOR_STATUS_KEY = "_sensor_status"
SENSOR_REINIT_KEY = "_sensor_reinit"
SENSOR_STORAGE_FAILED_KEY = "_storage_read_failed"
SENSOR_STATUS_PSUTIL_FALLBACK = "psutil_fallback"
SENSOR_STATUS_WINDOWS_ONLY = "windows_only"
SENSOR_STATUS_PARTIAL = "partial"
SENSOR_STATUS_WARMING_UP = "warming_up"
SENSOR_STATUS_DRIVER_MISSING = "driver_missing"
SENSOR_STATUS_CPU_UNAVAILABLE = "cpu_unavailable"
SENSOR_STATUS_STALE = "stale"
SENSOR_STALE_SECONDS = 10
VOLUME_REFRESH_SECONDS = 30
VOLUME_STALE_SECONDS = VOLUME_REFRESH_SECONDS + SENSOR_STALE_SECONDS
SENSOR_WARMUP_SECONDS = 60
SENSOR_INIT_RETRY_SECONDS = 30
HARDWARE_ACCESS_CLEAR_SECONDS = 15
HARDWARE_ACCESS_POLL_SECONDS = 2
WATCHDOG_REPEAT_WINDOW_SECONDS = 300
WATCHDOG_REPEAT_DELAY_SECONDS = 30
STATUS_CONFIG_SAVE_ERROR = "config_save_error"
STATUS_CONFIG_ADJUSTED = "config_adjusted"
STATUS_CONFIG_READ_ONLY = "config_read_only"
CONFIG_STATUSES = (STATUS_CONFIG_SAVE_ERROR, STATUS_CONFIG_ADJUSTED, STATUS_CONFIG_READ_ONLY)
STATUS_TEXT = {
    STATUS_CONFIG_SAVE_ERROR: "Config save failed",
    STATUS_CONFIG_ADJUSTED: "Config adjusted",
    STATUS_CONFIG_READ_ONLY: "Config read-only this session",
    SENSOR_STATUS_PSUTIL_FALLBACK: "Sensors: psutil fallback",
    SENSOR_STATUS_PARTIAL: "Sensors: partial data",
    SENSOR_STATUS_WARMING_UP: "Sensors: warming up",
    SENSOR_STATUS_DRIVER_MISSING: "Driver: install PawnIO",
    SENSOR_STATUS_CPU_UNAVAILABLE: "CPU sensor unavailable",
    SENSOR_STATUS_STALE: "Sensors: waiting for fresh data",
}
STATUS_COLOR = {
    STATUS_CONFIG_SAVE_ERROR: "#f87171",
    STATUS_CONFIG_ADJUSTED: "#facc15",
    STATUS_CONFIG_READ_ONLY: "#f87171",
    SENSOR_STATUS_PSUTIL_FALLBACK: "#facc15",
    SENSOR_STATUS_PARTIAL: "#facc15",
    SENSOR_STATUS_WARMING_UP: "#facc15",
    SENSOR_STATUS_DRIVER_MISSING: "#f87171",
    SENSOR_STATUS_CPU_UNAVAILABLE: "#f87171",
    SENSOR_STATUS_STALE: "#facc15",
}

# --- Windows API constants ---
GWL_STYLE = -16
GWL_EXSTYLE = -20
WS_CHILD = 0x40000000
WS_POPUP = 0x80000000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW = 0x0040
HWND_BOTTOM = 1
HWND_TOP = 0
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
GW_HWNDPREV = 3
WS_EX_TOPMOST = 0x00000008
DWMWA_EXCLUDED_FROM_PEEK = 12
DWMWA_TRANSITIONS_FORCEDISABLED = 3
DWMWA_CLOAK = 13
user32 = ctypes.windll.user32
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.SetWindowLongW.argtypes = [ctypes.wintypes.HWND, ctypes.c_int, ctypes.c_long]
user32.SetWindowLongW.restype = ctypes.c_long
user32.GetWindowLongW.argtypes = [ctypes.wintypes.HWND, ctypes.c_int]
user32.GetWindowLongW.restype = ctypes.c_long
user32.SetWindowPos.argtypes = [
    ctypes.wintypes.HWND, ctypes.wintypes.HWND,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    ctypes.c_uint,
]
user32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
user32.FindWindowW.restype = ctypes.wintypes.HWND
user32.SendMessageTimeoutW.argtypes = [
    ctypes.wintypes.HWND, ctypes.c_uint, ctypes.wintypes.WPARAM,
    ctypes.wintypes.LPARAM, ctypes.c_uint, ctypes.c_uint,
    ctypes.POINTER(ctypes.c_size_t),
]
user32.SendMessageTimeoutW.restype = ctypes.wintypes.LPARAM
user32.EnumWindows.argtypes = [ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM), ctypes.wintypes.LPARAM]
user32.FindWindowExW.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.HWND, ctypes.c_wchar_p, ctypes.c_wchar_p]
user32.FindWindowExW.restype = ctypes.wintypes.HWND
user32.SetParent.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.HWND]
user32.SetParent.restype = ctypes.wintypes.HWND
user32.GetParent.argtypes = [ctypes.wintypes.HWND]
user32.GetParent.restype = ctypes.wintypes.HWND
user32.IsWindow.argtypes = [ctypes.wintypes.HWND]
user32.IsWindow.restype = ctypes.c_bool
user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = ctypes.wintypes.HWND
user32.IsIconic.argtypes = [ctypes.wintypes.HWND]
user32.IsIconic.restype = ctypes.wintypes.BOOL
user32.IsWindowVisible.argtypes = [ctypes.wintypes.HWND]
user32.IsWindowVisible.restype = ctypes.wintypes.BOOL
user32.ShowWindow.argtypes = [ctypes.wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = ctypes.wintypes.BOOL
user32.GetWindow.argtypes = [ctypes.wintypes.HWND, ctypes.c_uint]
user32.GetWindow.restype = ctypes.wintypes.HWND
dwmapi = ctypes.windll.dwmapi
dwmapi.DwmSetWindowAttribute.argtypes = [
    ctypes.wintypes.HWND, ctypes.wintypes.DWORD, ctypes.c_void_p, ctypes.wintypes.DWORD,
]
dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long

class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.wintypes.DWORD),
        ("rcMonitor", ctypes.wintypes.RECT),
        ("rcWork", ctypes.wintypes.RECT),
        ("dwFlags", ctypes.wintypes.DWORD),
    ]

user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
user32.GetCursorPos.restype = ctypes.c_bool
user32.WindowFromPoint.argtypes = [POINT]
user32.WindowFromPoint.restype = ctypes.wintypes.HWND
user32.GetAncestor.argtypes = [ctypes.wintypes.HWND, ctypes.c_uint]
user32.GetAncestor.restype = ctypes.wintypes.HWND
user32.GetClassName = user32.GetClassNameW
user32.GetClassName.argtypes = [ctypes.wintypes.HWND, ctypes.c_wchar_p, ctypes.c_int]
user32.GetClassName.restype = ctypes.c_int
GA_PARENT = 1
user32.GetWindowThreadProcessId.argtypes = [ctypes.wintypes.HWND, ctypes.POINTER(ctypes.wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = ctypes.wintypes.DWORD
user32.EndMenu.argtypes = []
user32.EndMenu.restype = ctypes.wintypes.BOOL
user32.GetWindowRect.argtypes = [ctypes.wintypes.HWND, ctypes.POINTER(ctypes.wintypes.RECT)]
user32.GetWindowRect.restype = ctypes.wintypes.BOOL
_MONITOR_ENUM_PROC = ctypes.WINFUNCTYPE(
    ctypes.c_bool,
    ctypes.wintypes.HMONITOR,
    ctypes.wintypes.HDC,
    ctypes.POINTER(ctypes.wintypes.RECT),
    ctypes.wintypes.LPARAM,
)
user32.EnumDisplayMonitors.argtypes = [
    ctypes.wintypes.HDC,
    ctypes.POINTER(ctypes.wintypes.RECT),
    _MONITOR_ENUM_PROC,
    ctypes.wintypes.LPARAM,
]
user32.EnumDisplayMonitors.restype = ctypes.c_bool
user32.GetMonitorInfoW.argtypes = [ctypes.wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
user32.GetMonitorInfoW.restype = ctypes.c_bool
_MY_PID = os.getpid()

# Keep the callback alive for the process lifetime; only the UI thread installs
# it on our own overlay HWND. Windows removes it when that HWND is destroyed.
_SUBCLASS_PROC = ctypes.WINFUNCTYPE(
    ctypes.c_ssize_t, ctypes.wintypes.HWND, ctypes.wintypes.UINT,
    ctypes.wintypes.WPARAM, ctypes.wintypes.LPARAM, ctypes.c_size_t, ctypes.c_size_t,
)
comctl32 = ctypes.WinDLL("comctl32")
comctl32.SetWindowSubclass.argtypes = [ctypes.wintypes.HWND, _SUBCLASS_PROC, ctypes.c_size_t, ctypes.c_size_t]
comctl32.SetWindowSubclass.restype = ctypes.wintypes.BOOL
comctl32.RemoveWindowSubclass.argtypes = [ctypes.wintypes.HWND, _SUBCLASS_PROC, ctypes.c_size_t]
comctl32.RemoveWindowSubclass.restype = ctypes.wintypes.BOOL
comctl32.DefSubclassProc.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.UINT,
                                    ctypes.wintypes.WPARAM, ctypes.wintypes.LPARAM]
comctl32.DefSubclassProc.restype = ctypes.c_ssize_t


@_SUBCLASS_PROC
def _overlay_mouse_activation(hwnd, message, wparam, lparam, subclass_id, _reference):
    if message == 0x0021:  # WM_MOUSEACTIVATE
        # Tk's wrapper returns MA_ACTIVATE despite WS_EX_NOACTIVATE. Preserve
        # the game foreground and still deliver the click to our controls.
        return 3  # MA_NOACTIVATE, not MA_NOACTIVATEANDEAT
    if message == 0x0082:  # WM_NCDESTROY
        comctl32.RemoveWindowSubclass(hwnd, _overlay_mouse_activation, subclass_id)
    return comctl32.DefSubclassProc(hwnd, message, wparam, lparam)

# Virtual screen metrics (all monitors combined)
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int
kernel32 = ctypes.windll.kernel32
kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
kernel32.CreateMutexW.restype = ctypes.wintypes.HANDLE
kernel32.ReleaseMutex.argtypes = [ctypes.wintypes.HANDLE]
kernel32.ReleaseMutex.restype = ctypes.c_bool
kernel32.CloseHandle.argtypes = [ctypes.wintypes.HANDLE]
kernel32.CloseHandle.restype = ctypes.c_bool
kernel32.GetLastError.restype = ctypes.wintypes.DWORD
kernel32.GetWindowsDirectoryW.argtypes = [ctypes.c_wchar_p, ctypes.wintypes.UINT]
kernel32.GetWindowsDirectoryW.restype = ctypes.wintypes.UINT
kernel32.ProcessIdToSessionId.argtypes = [ctypes.wintypes.DWORD, ctypes.POINTER(ctypes.wintypes.DWORD)]
kernel32.ProcessIdToSessionId.restype = ctypes.c_bool
wtsapi32 = ctypes.windll.wtsapi32
wtsapi32.WTSQuerySessionInformationW.argtypes = [
    ctypes.wintypes.HANDLE,
    ctypes.wintypes.DWORD,
    ctypes.c_int,
    ctypes.POINTER(ctypes.c_void_p),
    ctypes.POINTER(ctypes.wintypes.DWORD),
]
wtsapi32.WTSQuerySessionInformationW.restype = ctypes.c_bool
wtsapi32.WTSFreeMemory.argtypes = [ctypes.c_void_p]
wtsapi32.WTSFreeMemory.restype = None
_INSTANCE_MUTEX_NAME = r"Local\HeatMapOverlay"
_ERROR_ALREADY_EXISTS = 183
_instance_mutex_handle = None


def _rect_tuple(rect):
    return rect.left, rect.top, rect.right, rect.bottom


def _get_monitor_areas():
    areas = []

    @_MONITOR_ENUM_PROC
    def callback(monitor, _hdc, _rect, _lparam):
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            areas.append((_rect_tuple(info.rcMonitor), _rect_tuple(info.rcWork)))
        return True

    if user32.EnumDisplayMonitors(0, None, callback, 0) and areas:
        return tuple(areas)
    left = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
    top = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    rect = (
        left,
        top,
        left + user32.GetSystemMetrics(SM_CXVIRTUALSCREEN),
        top + user32.GetSystemMetrics(SM_CYVIRTUALSCREEN),
    )
    return ((rect, rect),)


def _rect_contains_point(rect, x, y):
    left, top, right, bottom = rect
    return left <= x < right and top <= y < bottom


def _rect_intersection_area(first, second):
    left = max(first[0], second[0])
    top = max(first[1], second[1])
    right = min(first[2], second[2])
    bottom = min(first[3], second[3])
    return max(0, right - left) * max(0, bottom - top)


def _distance_to_rect_squared(rect, x, y):
    dx = max(rect[0] - x, 0, x - rect[2])
    dy = max(rect[1] - y, 0, y - rect[3])
    return dx * dx + dy * dy


def _select_monitor_for_window(x, y, width, height, monitor_areas):
    if not monitor_areas:
        return None
    window_rect = (x, y, x + max(1, width), y + max(1, height))
    ranked = [
        (_rect_intersection_area(window_rect, work), monitor, work)
        for monitor, work in monitor_areas
    ]
    best = max(ranked, key=lambda item: item[0])
    if best[0] > 0:
        return best[1], best[2]
    center_x = x + max(1, width) // 2
    center_y = y + max(1, height) // 2
    return min(
        monitor_areas,
        key=lambda area: _distance_to_rect_squared(area[1], center_x, center_y),
    )


def _clamp_overlay_to_monitor_areas(x, y, width, height, monitor_areas):
    selected = _select_monitor_for_window(x, y, width, height, monitor_areas)
    if selected is None:
        return int(x), int(y)
    _monitor, work = selected
    return _clamp_overlay_position(
        x,
        y,
        width,
        height,
        work[0],
        work[1],
        work[2] - work[0],
        work[3] - work[1],
    )


def _placement_monitor(x, y, width, height, monitor_areas):
    # Expanding a short widget at a monitor seam must not move it to the
    # screen below. A drag still chooses the monitor by largest overlap.
    for area in monitor_areas:
        if _rect_contains_point(area[1], x, y):
            return area
    return _select_monitor_for_window(x, y, width, height, monitor_areas)


def _exposed_right_edge_monitor(x, y, monitor_areas, width=6):
    for area in monitor_areas:
        monitor, work = area
        # The taskbar (including Show Desktop) is not a Peek target. A right
        # taskbar moves the trigger to the last pixels of usable workspace.
        if not _rect_contains_point(work, x, y) or x < work[2] - width:
            continue
        if any(
            other is not area
            and other[0][0] <= monitor[2]
            and other[0][2] > monitor[2]
            and other[0][1] <= y < other[0][3]
            for other in monitor_areas
        ):
            continue
        return area
    return None


def acquire_single_instance():
    global _instance_mutex_handle
    if _instance_mutex_handle:
        return True
    handle = kernel32.CreateMutexW(None, True, _INSTANCE_MUTEX_NAME)
    if not handle:
        log.warning("Could not create single-instance mutex")
        return False
    if kernel32.GetLastError() == _ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return False
    _instance_mutex_handle = handle
    return True


def release_single_instance():
    global _instance_mutex_handle
    handle = _instance_mutex_handle
    _instance_mutex_handle = None
    if not handle:
        return
    kernel32.ReleaseMutex(handle)
    kernel32.CloseHandle(handle)

# --- Persistent desktop window ---
def set_tool_window(hwnd):
    """Remove from taskbar and alt-tab, make non-activating."""
    style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    style |= WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
    user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
    if not comctl32.SetWindowSubclass(hwnd, _overlay_mouse_activation, 1, 0):
        log.debug("Mouse activation guard could not be installed on hwnd=%s", hwnd)
    # Keep the persistent widget visible through Windows desktop Peek without
    # replaying shell transitions when its z-order changes.
    enabled = ctypes.wintypes.BOOL(True)
    for attribute in (DWMWA_TRANSITIONS_FORCEDISABLED, DWMWA_EXCLUDED_FROM_PEEK):
        result = dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(enabled), ctypes.sizeof(enabled))
        if result < 0:
            log.debug("DWM window attribute %s unavailable: HRESULT=%s", attribute, result)


def _set_window_cloaked(hwnd, cloaked):
    """Keep DWM's composed surface hidden across native/Tk geometry changes."""
    value = ctypes.wintypes.BOOL(cloaked)
    result = dwmapi.DwmSetWindowAttribute(hwnd, DWMWA_CLOAK, ctypes.byref(value), ctypes.sizeof(value))
    if result < 0:
        log.debug("DWM cloak unavailable: HRESULT=%s", result)
    return result >= 0


def _window_has_class(hwnd, classes):
    """Recognize shell children too, without relying on translated titles."""
    name = ctypes.create_unicode_buffer(256)
    for _ in range(20):
        if not hwnd:
            break
        name.value = ""
        user32.GetClassName(hwnd, name, len(name))
        if name.value in classes:
            return True
        parent = user32.GetAncestor(hwnd, GA_PARENT)
        if parent == hwnd:
            break
        hwnd = parent
    return False


def _windows_above(hwnd):
    """Bound traversal because windows can disappear or move while polling."""
    seen = {hwnd}
    for _ in range(256):
        hwnd = user32.GetWindow(hwnd, GW_HWNDPREV)
        if not hwnd or hwnd in seen:
            break
        seen.add(hwnd)
        yield hwnd


def _native_menu_windows():
    """Return our visible native popups in front-to-back order."""
    menus = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)
    def collect(hwnd, _param):
        if user32.IsWindowVisible(hwnd) and _window_has_class(hwnd, {"#32768"}):
            pid = ctypes.wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == os.getpid():
                menus.append(hwnd)
        return True

    user32.EnumWindows(collect, 0)
    return menus


def _foreign_topmost_above(hwnd):
    """Detect another topmost window covering any part of the raised widget."""
    bounds = ctypes.wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(bounds)):
        return False
    for hwnd in _windows_above(hwnd):
        if (not user32.IsWindowVisible(hwnd)
                or not user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOPMOST):
            continue
        other = ctypes.wintypes.RECT()
        if (not user32.GetWindowRect(hwnd, ctypes.byref(other))
                or other.right <= bounds.left or other.left >= bounds.right
                or other.bottom <= bounds.top or other.top >= bounds.bottom):
            continue
        pid = ctypes.wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        # Keep HeatMap's own dialogs and native popup menus ahead of the root.
        if pid.value and pid.value != os.getpid():
            return True
    return False


def _find_desktop_surface():
    """Find the shell icon host; it is a z-order reference, never our parent."""
    progman = user32.FindWindowW("Progman", None)
    if progman and user32.FindWindowExW(progman, 0, "SHELLDLL_DefView", None):
        return progman
    found = None

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)
    def callback(hwnd, _lparam):
        nonlocal found
        if user32.FindWindowExW(hwnd, 0, "SHELLDLL_DefView", None):
            found = hwnd
            return False
        return True

    user32.EnumWindows(callback, 0)
    return found


def _position_above_desktop(hwnd):
    """Keep the independent widget above wallpaper but below application windows."""
    desktop = _find_desktop_surface()
    if not desktop:
        return False
    preceding = user32.GetWindow(desktop, GW_HWNDPREV)
    if preceding == hwnd:
        return True
    # Inserting after a topmost HWND would also promote this window to topmost.
    # HWND_TOP preserves its normal band when the desktop has no normal predecessor.
    if preceding and user32.GetWindowLongW(preceding, GWL_EXSTYLE) & WS_EX_TOPMOST:
        preceding = HWND_TOP
    return bool(user32.SetWindowPos(
        hwnd, preceding or HWND_TOP, 0, 0, 0, 0,
        SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
    ))


def _show_without_reordering(hwnd):
    """Map an already positioned HWND without raising it or taking focus."""
    shown = bool(user32.SetWindowPos(
        hwnd, 0, 0, 0, 0, 0,
        SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_SHOWWINDOW,
    ))
    _set_window_cloaked(hwnd, False)
    return shown


def _show_error_message(title, message):
    try:
        ctypes.windll.user32.MessageBoxW(0, message, title, 0x10)
    except Exception:
        log.warning("Failed to show error message: %s - %s", title, message, exc_info=True)


def _show_info_message(title, message):
    try:
        ctypes.windll.user32.MessageBoxW(0, message, title, 0x40)
    except Exception:
        log.warning("Failed to show information message: %s - %s", title, message, exc_info=True)


# --- Autostart management (least-privilege task; launcher requests UAC) ---
_CREATE_NO_WINDOW = 0x08000000
AUTOSTART_TASK = "HWMonitorOverlay"
AUTOSTART_SCHEMA_VERSION = "2"
AUTOSTART_SOURCE = "HeatMap"
AUTOSTART_DELAY = "PT0S"
AUTOSTART_EXECUTION_TIME_LIMIT = "PT0S"
# Task Scheduler defaults to 7 (background CPU/I/O/memory priority). Sensor
# deadlines and the UI heartbeat need ordinary interactive scheduling under load.
AUTOSTART_PRIORITY = "6"
RUN_AS_ADMIN_PATH = os.path.join(APP_DIR, "run_as_admin.bat")
# Legacy registry key — cleaned up when switching to Task Scheduler
_LEGACY_REG_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_TASK_XML_DECL_RE = re.compile(r"^\s*<\?xml[^>]*\?>", re.IGNORECASE)
_POWERSHELL_XML_ESCAPE_RE = re.compile(r"_x([0-9a-fA-F]{4})_")
_TASK_QUERY_MAX_ATTEMPTS = 3
_TASK_QUERY_RETRY_SECONDS = 0.25
_TRANSIENT_TASK_HRESULTS = ("0x800706ba", "0x800706be")

AUTOSTART_ABSENT = "absent"
AUTOSTART_SAFE_CURRENT = "safe_current"
AUTOSTART_LEGACY_UNSAFE = "legacy_unsafe"
AUTOSTART_STALE_HEATMAP = "stale_heatmap"
AUTOSTART_COLLISION = "collision"


@dataclass(frozen=True)
class AutostartTaskDefinition:
    source: str = ""
    version: str = ""
    uri: str = ""
    enabled: str = ""
    principal_count: int = 0
    principal_id: str = ""
    principal_user_id: str = ""
    logon_type: str = ""
    run_level: str = ""
    total_trigger_count: int = 0
    logon_trigger_count: int = 0
    trigger_user_id: str = ""
    trigger_delay: str = ""
    trigger_enabled: str = ""
    multiple_instances_policy: str = ""
    disallow_start_on_batteries: str = ""
    stop_on_batteries: str = ""
    start_when_available: str = ""
    run_only_if_network_available: str = ""
    allow_start_on_demand: str = ""
    allow_hard_terminate: str = ""
    hidden: str = ""
    wake_to_run: str = ""
    idle_stop_on_end: str = ""
    idle_restart: str = ""
    execution_time_limit: str = ""
    priority: str = ""
    total_action_count: int = 0
    exec_action_count: int = 0
    actions_context: str = ""
    command: str = ""
    arguments: str = ""
    working_directory: str = ""


def _strip_outer_quotes(value):
    value = (value or "").strip()
    if len(value) >= 2 and value[0] == value[-1] == '"':
        return value[1:-1]
    return value


def _normalize_path_for_compare(path):
    return os.path.normcase(os.path.abspath(_strip_outer_quotes(path)))


def _expected_autostart_action(app_dir=None, system_root=None):
    app_dir = os.path.abspath(app_dir or APP_DIR)
    system_root = system_root or _windows_directory()
    command = os.path.join(system_root, "System32", "cmd.exe")
    launcher = os.path.join(app_dir, "run_as_admin.bat")
    arguments = f'/d /s /c ""{launcher}""'
    return command, arguments, app_dir


def _matches_autostart_location(definition, arguments, directory):
    """Keep the launcher and its working directory together through a local junction."""
    if (definition.arguments == arguments and
            _normalize_path_for_compare(definition.working_directory) == _normalize_path_for_compare(directory)):
        return True
    # Resolve only our installation. Never follow a path supplied by task XML.
    if directory.startswith("\\\\") or "%" in directory:
        return False
    try:
        target = os.path.realpath(directory, strict=True)
        if target.startswith("\\\\") or "%" in target or target == directory:
            return False
        _, target_arguments, _ = _expected_autostart_action(target)
        return (definition.arguments == target_arguments
                and os.path.normcase(_strip_outer_quotes(definition.working_directory)) == os.path.normcase(target)
                and os.path.samefile(directory, target))
    except (OSError, ValueError):
        return False


def _windows_directory():
    buffer = ctypes.create_unicode_buffer(32768)
    length = kernel32.GetWindowsDirectoryW(buffer, len(buffer))
    if not length or length >= len(buffer):
        raise OSError("GetWindowsDirectoryW failed")
    return buffer.value


def _run_task_powershell(script, input_text=""):
    try:
        windows_dir = _windows_directory()
        powershell_path = os.path.join(
            windows_dir, "System32", "WindowsPowerShell", "v1.0", "powershell.exe"
        )
        module_dir = os.path.join(
            windows_dir, "System32", "WindowsPowerShell", "v1.0", "Modules"
        )
        env = dict(os.environ)
        env["SystemRoot"] = windows_dir
        env["PSModulePath"] = module_dir
        encoded_script = base64.b64encode(script.encode("utf-16le")).decode("ascii")
        return subprocess.run(
            [powershell_path, "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded_script],
            input=input_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=20,
            creationflags=_CREATE_NO_WINDOW,
            env=env,
        ), None
    except Exception as e:
        return None, str(e)


_TASK_MODULE_IMPORT = (
    "$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; "
    "$module=Join-Path $env:SystemRoot "
    "'System32\\WindowsPowerShell\\v1.0\\Modules\\ScheduledTasks\\ScheduledTasks.psd1'; "
    "Import-Module -Name $module -Force; "
)


def _task_query_script():
    return (
        _TASK_MODULE_IMPORT
        + "$tasks=@(Get-ScheduledTask -ErrorAction Stop | Where-Object { "
        + f"$_.TaskName -eq '{AUTOSTART_TASK}' -and $_.TaskPath -eq '\\'"
        + " }); if($tasks.Count -eq 0){exit 3}; "
        + "if($tasks.Count -ne 1){throw 'duplicate root task definitions'}; "
        + "$OutputEncoding=[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); "
        + f"Export-ScheduledTask -TaskName '{AUTOSTART_TASK}' -TaskPath '\\' -ErrorAction Stop"
    )


def _decode_output(data):
    if not data:
        return ""
    if isinstance(data, str):
        return data
    for encoding in (locale.getpreferredencoding(False), "utf-8", "utf-16"):
        try:
            return data.decode(encoding)
        except UnicodeError:
            continue
    return data.decode(errors="replace")


def _decode_powershell_clixml(data):
    text = _decode_output(data).strip()
    lines = text.splitlines()
    if not lines or lines[0].strip() != "#< CLIXML":
        return text
    try:
        root = ET.fromstring("\n".join(lines[1:]))
    except ET.ParseError:
        return text

    errors = []
    for element in root.iter():
        if element.tag.rsplit("}", 1)[-1] != "S" or element.get("S") != "Error":
            continue
        value = _POWERSHELL_XML_ESCAPE_RE.sub(
            lambda match: chr(int(match.group(1), 16)),
            element.text or "",
        )
        errors.append(value)
    return "".join(errors).strip() or text


def _completed_process_message(result):
    stdout = _decode_powershell_clixml(getattr(result, "stdout", b""))
    stderr = _decode_powershell_clixml(getattr(result, "stderr", b""))
    detail = stderr or stdout or "no output"
    return f"exit code {result.returncode}: {detail}"


def _is_transient_task_query_failure(result):
    message = _completed_process_message(result).casefold()
    return any(hresult in message for hresult in _TRANSIENT_TASK_HRESULTS)


def _decode_task_xml(xml_data):
    if isinstance(xml_data, str):
        text = xml_data
    else:
        last_error = None
        if b"\x00" in xml_data[:120]:
            encodings = ("utf-16", "utf-8-sig", locale.getpreferredencoding(False))
        else:
            encodings = ("utf-8-sig", locale.getpreferredencoding(False), "utf-16")
        for encoding in encodings:
            try:
                text = xml_data.decode(encoding)
                break
            except UnicodeError as e:
                last_error = e
        else:
            raise ValueError(f"could not decode task XML: {last_error}")
    return _TASK_XML_DECL_RE.sub("", text, count=1).lstrip("\ufeff")


def _local_xml_name(tag):
    return tag.rsplit("}", 1)[-1]


def _direct_child(parent, name):
    if parent is None:
        return None
    for child in parent:
        if _local_xml_name(child.tag) == name:
            return child
    return None


def _first_element(root, name):
    for element in root.iter():
        if _local_xml_name(element.tag) == name:
            return element
    return None


def _element_text(parent, name, default=""):
    element = _direct_child(parent, name)
    if element is None or element.text is None:
        return default
    return element.text.strip()


def _parse_autostart_task_xml(xml_data):
    try:
        root = ET.fromstring(_decode_task_xml(xml_data))
    except Exception as e:
        raise ValueError(f"could not parse task XML: {e}") from e

    registration = _first_element(root, "RegistrationInfo")
    principals_element = _first_element(root, "Principals")
    principal_elements = list(principals_element) if principals_element is not None else []
    principals = [
        element for element in principal_elements
        if _local_xml_name(element.tag) == "Principal"
    ]
    principal = principals[0] if len(principals) == 1 else None
    settings = _first_element(root, "Settings")
    triggers_element = _first_element(root, "Triggers")
    trigger_elements = list(triggers_element) if triggers_element is not None else []
    logon_triggers = [
        element for element in trigger_elements
        if _local_xml_name(element.tag) == "LogonTrigger"
    ]
    actions_element = _first_element(root, "Actions")
    action_elements = list(actions_element) if actions_element is not None else []
    exec_elements = [
        element for element in action_elements
        if _local_xml_name(element.tag) == "Exec"
    ]
    exec_element = exec_elements[0] if exec_elements else None
    if exec_element is None or _direct_child(exec_element, "Command") is None:
        raise ValueError("task XML does not contain Exec/Command")
    trigger = logon_triggers[0] if len(logon_triggers) == 1 else None
    idle_settings = _direct_child(settings, "IdleSettings")
    return AutostartTaskDefinition(
        source=_element_text(registration, "Source"),
        version=_element_text(registration, "Version"),
        uri=_element_text(registration, "URI"),
        enabled=_element_text(settings, "Enabled"),
        principal_count=len(principals),
        principal_id=(principal.get("id", "").strip() if principal is not None else ""),
        principal_user_id=_element_text(principal, "UserId"),
        logon_type=_element_text(principal, "LogonType"),
        run_level=_element_text(principal, "RunLevel"),
        total_trigger_count=len(trigger_elements),
        logon_trigger_count=len(logon_triggers),
        trigger_user_id=_element_text(trigger, "UserId"),
        trigger_delay=_element_text(trigger, "Delay"),
        trigger_enabled=_element_text(trigger, "Enabled"),
        multiple_instances_policy=_element_text(settings, "MultipleInstancesPolicy"),
        disallow_start_on_batteries=_element_text(settings, "DisallowStartIfOnBatteries"),
        stop_on_batteries=_element_text(settings, "StopIfGoingOnBatteries"),
        start_when_available=_element_text(settings, "StartWhenAvailable"),
        run_only_if_network_available=_element_text(settings, "RunOnlyIfNetworkAvailable"),
        allow_start_on_demand=_element_text(settings, "AllowStartOnDemand"),
        allow_hard_terminate=_element_text(settings, "AllowHardTerminate"),
        hidden=_element_text(settings, "Hidden"),
        wake_to_run=_element_text(settings, "WakeToRun"),
        idle_stop_on_end=_element_text(idle_settings, "StopOnIdleEnd"),
        idle_restart=_element_text(idle_settings, "RestartOnIdle"),
        execution_time_limit=_element_text(settings, "ExecutionTimeLimit"),
        priority=_element_text(settings, "Priority"),
        total_action_count=len(action_elements),
        exec_action_count=len(exec_elements),
        actions_context=(actions_element.get("Context", "").strip() if actions_element is not None else ""),
        command=_element_text(exec_element, "Command"),
        arguments=_element_text(exec_element, "Arguments"),
        working_directory=_element_text(exec_element, "WorkingDirectory"),
    )


def _xml_tag(name):
    return f"{{http://schemas.microsoft.com/windows/2004/02/mit/task}}{name}"


def _add_xml_text(parent, name, value):
    element = ET.SubElement(parent, _xml_tag(name))
    element.text = str(value)
    return element


def _build_autostart_task_xml(user_id, app_dir=None, system_root=None):
    command, arguments, working_directory = _expected_autostart_action(app_dir, system_root)
    ET.register_namespace("", "http://schemas.microsoft.com/windows/2004/02/mit/task")
    task = ET.Element(_xml_tag("Task"), {"version": "1.2"})
    registration = ET.SubElement(task, _xml_tag("RegistrationInfo"))
    _add_xml_text(registration, "Source", AUTOSTART_SOURCE)
    _add_xml_text(registration, "Version", AUTOSTART_SCHEMA_VERSION)
    _add_xml_text(registration, "Description", "HeatMap launcher; requests UAC for sensor access.")
    _add_xml_text(registration, "URI", f"\\{AUTOSTART_TASK}")

    triggers = ET.SubElement(task, _xml_tag("Triggers"))
    trigger = ET.SubElement(triggers, _xml_tag("LogonTrigger"))
    _add_xml_text(trigger, "Enabled", "true")
    _add_xml_text(trigger, "UserId", user_id)
    _add_xml_text(trigger, "Delay", AUTOSTART_DELAY)

    principals = ET.SubElement(task, _xml_tag("Principals"))
    principal = ET.SubElement(principals, _xml_tag("Principal"), {"id": "Author"})
    _add_xml_text(principal, "UserId", user_id)
    _add_xml_text(principal, "LogonType", "InteractiveToken")
    _add_xml_text(principal, "RunLevel", "LeastPrivilege")

    settings = ET.SubElement(task, _xml_tag("Settings"))
    for name, value in (
        ("MultipleInstancesPolicy", "IgnoreNew"),
        ("DisallowStartIfOnBatteries", "false"),
        ("StopIfGoingOnBatteries", "false"),
        ("StartWhenAvailable", "true"),
        ("RunOnlyIfNetworkAvailable", "false"),
        ("AllowStartOnDemand", "true"),
        ("AllowHardTerminate", "true"),
        ("Enabled", "true"),
        ("Hidden", "false"),
        ("WakeToRun", "false"),
        ("ExecutionTimeLimit", AUTOSTART_EXECUTION_TIME_LIMIT),
        ("Priority", AUTOSTART_PRIORITY),
    ):
        _add_xml_text(settings, name, value)
    idle = ET.SubElement(settings, _xml_tag("IdleSettings"))
    _add_xml_text(idle, "StopOnIdleEnd", "false")
    _add_xml_text(idle, "RestartOnIdle", "false")

    actions = ET.SubElement(task, _xml_tag("Actions"), {"Context": "Author"})
    exec_element = ET.SubElement(actions, _xml_tag("Exec"))
    _add_xml_text(exec_element, "Command", command)
    _add_xml_text(exec_element, "Arguments", arguments)
    _add_xml_text(exec_element, "WorkingDirectory", working_directory)
    return ET.tostring(task, encoding="utf-16", xml_declaration=True)


def _normalized_identity(value):
    return (value or "").strip().casefold()


def _is_legacy_elevated_autostart(definition):
    if definition.run_level.casefold() != "highestavailable":
        return False
    command_name = os.path.basename(_strip_outer_quotes(definition.command)).casefold()
    script_name = os.path.basename(_strip_outer_quotes(definition.arguments)).casefold()
    return command_name in ("python.exe", "pythonw.exe") and script_name == "overlay.py"


def _classify_autostart_task(
    definition,
    user_id,
    app_dir=None,
    system_root=None,
    accepted_trigger_user_ids=None,
    task_name=AUTOSTART_TASK,
):
    if definition is None:
        return AUTOSTART_ABSENT
    if _is_legacy_elevated_autostart(definition):
        return AUTOSTART_LEGACY_UNSAFE
    expected_command, expected_arguments, expected_working_directory = _expected_autostart_action(
        app_dir, system_root
    )
    accepted_trigger_user_ids = accepted_trigger_user_ids or (user_id,)
    safe = (
        definition.source == AUTOSTART_SOURCE
        and definition.version == AUTOSTART_SCHEMA_VERSION
        and definition.uri == f"\\{task_name}"
        and definition.enabled.casefold() in ("", "true")
        and definition.principal_count == 1
        and definition.principal_id == "Author"
        and _normalized_identity(definition.principal_user_id) == _normalized_identity(user_id)
        and definition.logon_type == "InteractiveToken"
        # An absent RunLevel defaults to LeastPrivilege on current Windows;
        # re-audit this assumption if Task Scheduler semantics ever change,
        # since silent elevation would bypass the UAC consent this task relies on.
        and definition.run_level in ("", "LeastPrivilege")
        and definition.total_trigger_count == 1
        and definition.logon_trigger_count == 1
        and any(
            _normalized_identity(definition.trigger_user_id) == _normalized_identity(identity)
            for identity in accepted_trigger_user_ids
        )
        and definition.trigger_delay in ("", "PT0S", "PT0M", "PT0H", "P0D", "PT0H0M0S", "P0DT0H0M0S")
        and definition.trigger_enabled.casefold() in ("", "true")
        and definition.multiple_instances_policy == "IgnoreNew"
        and definition.disallow_start_on_batteries.casefold() == "false"
        and definition.stop_on_batteries.casefold() == "false"
        and definition.start_when_available.casefold() == "true"
        and definition.run_only_if_network_available.casefold() in ("", "false")
        and definition.allow_start_on_demand.casefold() in ("", "true")
        and definition.allow_hard_terminate.casefold() in ("", "true")
        and definition.hidden.casefold() in ("", "false")
        and definition.wake_to_run.casefold() in ("", "false")
        and definition.idle_stop_on_end.casefold() in ("", "false")
        and definition.idle_restart.casefold() in ("", "false")
        and definition.execution_time_limit == AUTOSTART_EXECUTION_TIME_LIMIT
        and definition.priority == AUTOSTART_PRIORITY
        and definition.total_action_count == 1
        and definition.exec_action_count == 1
        and definition.actions_context == "Author"
        and _normalize_path_for_compare(definition.command) == _normalize_path_for_compare(expected_command)
        and _matches_autostart_location(definition, expected_arguments, expected_working_directory)
    )
    if safe:
        return AUTOSTART_SAFE_CURRENT
    if definition.source == AUTOSTART_SOURCE:
        return AUTOSTART_STALE_HEATMAP
    return AUTOSTART_COLLISION


def _query_autostart_task_definition():
    for attempt in range(_TASK_QUERY_MAX_ATTEMPTS):
        result, error = _run_task_powershell(_task_query_script())
        if error:
            return None, f"failed to query task: {error}"
        if result.returncode == 3:
            return None, None
        if result.returncode != 0:
            if (
                attempt + 1 < _TASK_QUERY_MAX_ATTEMPTS
                and _is_transient_task_query_failure(result)
            ):
                time.sleep(_TASK_QUERY_RETRY_SECONDS * (attempt + 1))
                continue
            return None, _completed_process_message(result)
        try:
            definition = _parse_autostart_task_xml(result.stdout)
        except ValueError as e:
            return None, str(e)
        return definition, None
    return None, "task query retry limit reached"


def _current_user_identity():
    try:
        result = subprocess.run(
            [os.path.join(_windows_directory(), "System32", "whoami.exe"), "/user", "/fo", "csv", "/nh"],
            capture_output=True,
            timeout=5,
            creationflags=_CREATE_NO_WINDOW,
        )
        if result.returncode == 0:
            rows = list(csv.reader(_decode_output(result.stdout).splitlines()))
            if rows and len(rows[0]) >= 2 and rows[0][1].strip():
                return rows[0][0].strip(), rows[0][1].strip()
    except Exception:
        log.debug("Failed to resolve current Windows identity with whoami", exc_info=True)
    domain = os.environ.get("USERDOMAIN", "").strip()
    username = os.environ.get("USERNAME", "").strip()
    if username:
        account = f"{domain}\\{username}" if domain else username
        return account, None
    return None, None


def _current_user_id():
    return _current_user_identity()[1]


def _current_user_account():
    return _current_user_identity()[0]


def _wts_session_text(session_id, info_class):
    buffer = ctypes.c_void_p()
    byte_count = ctypes.wintypes.DWORD()
    if not wtsapi32.WTSQuerySessionInformationW(
        0, session_id, info_class, ctypes.byref(buffer), ctypes.byref(byte_count)
    ):
        return ""
    try:
        return ctypes.wstring_at(buffer.value).strip() if buffer.value else ""
    finally:
        if buffer.value:
            wtsapi32.WTSFreeMemory(buffer)


def _interactive_user_account():
    session_id = ctypes.wintypes.DWORD()
    if not kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(session_id)):
        return None
    username = _wts_session_text(session_id.value, 5)  # WTSUserName
    domain = _wts_session_text(session_id.value, 7)  # WTSDomainName
    if not username:
        return None
    return f"{domain}\\{username}" if domain else username


def _resolve_autostart_identity():
    user_id = _current_user_id()
    token_account = _current_user_account()
    interactive_account = _interactive_user_account()
    if not user_id or not token_account or not interactive_account:
        return None, (), "could not determine the elevated and interactive Windows identities"
    if _normalized_identity(token_account) != _normalized_identity(interactive_account):
        return (
            None,
            (),
            "HeatMap was elevated with different administrator credentials; "
            "autostart must be configured by the same interactive Windows user",
        )
    return user_id, (user_id, token_account, interactive_account), None


def is_autostart_enabled():
    """Return true only for the exact least-privilege HeatMap task contract."""
    user_id, accepted_identities, identity_error = _resolve_autostart_identity()
    if identity_error:
        log.debug("Autostart identity check failed: %s", identity_error)
        return False
    definition, error = _query_autostart_task_definition()
    if error:
        log.debug("Autostart task is not enabled for current app: %s", error)
        return False
    return _classify_autostart_task(
        definition,
        user_id,
        accepted_trigger_user_ids=accepted_identities,
    ) == AUTOSTART_SAFE_CURRENT


def _delete_legacy_autostart_value():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _LEGACY_REG_KEY, 0, winreg.KEY_SET_VALUE) as key:
            try:
                winreg.DeleteValue(key, AUTOSTART_TASK)
            except FileNotFoundError:
                return True, "legacy registry entry not present"
    except FileNotFoundError:
        return True, "legacy registry key not present"
    except OSError as e:
        return False, f"failed to remove legacy registry entry: {e}"
    return True, "legacy registry entry removed"


def _delete_autostart_task():
    script = (
        _TASK_MODULE_IMPORT
        + f"Unregister-ScheduledTask -TaskName '{AUTOSTART_TASK}' -TaskPath '\\' "
        + "-Confirm:$false -ErrorAction Stop"
    )
    result, error = _run_task_powershell(script)
    if error:
        return False, error
    if result.returncode != 0:
        return False, _completed_process_message(result)
    return True, "task deleted"


def _disable_autostart_task():
    script = (
        _TASK_MODULE_IMPORT
        + f"Disable-ScheduledTask -TaskName '{AUTOSTART_TASK}' -TaskPath '\\' "
        + "-ErrorAction Stop | Out-Null"
    )
    result, error = _run_task_powershell(script)
    if error:
        return False, error
    if result.returncode != 0:
        return False, _completed_process_message(result)
    return True, "task disabled"


def _register_autostart_xml(xml_bytes):
    script = (
        _TASK_MODULE_IMPORT
        + "$payload=[Console]::In.ReadToEnd(); "
        + "$xml=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($payload)); "
        + f"Register-ScheduledTask -TaskName '{AUTOSTART_TASK}' -TaskPath '\\' "
        + "-Xml $xml -Force -ErrorAction Stop | Out-Null"
    )
    xml_text = _decode_task_xml(xml_bytes)
    payload = base64.b64encode(xml_text.encode("utf-8")).decode("ascii")
    result, error = _run_task_powershell(script, input_text=payload)
    if error:
        return False, error
    if result.returncode != 0:
        return False, _completed_process_message(result)
    return True, "task registered"


def _remove_autostart_task_fail_closed(*, expected_existing=None):
    existing, error = _query_autostart_task_definition()
    if error:
        return False, f"could not inspect task before removal: {error}"
    if expected_existing is not None and existing != expected_existing:
        return False, "autostart task changed before removal; no task was changed"
    if existing is None:
        return True, "task already absent"
    disabled, message = _disable_autostart_task()
    if not disabled:
        return False, f"failed to disable task before removal: {message}"
    definition, error = _query_autostart_task_definition()
    if error:
        return False, f"could not verify disabled task: {error}"
    if definition is None:
        return True, "task disappeared after disable"
    if definition.enabled.casefold() != "false":
        return False, "task did not report disabled state; refusing to delete it"
    deleted, message = _delete_autostart_task()
    if not deleted:
        return False, f"disabled task could not be deleted: {message}"
    remaining, error = _query_autostart_task_definition()
    if error:
        return False, f"could not verify task deletion: {error}"
    if remaining is not None:
        return False, "task still exists after deletion"
    return True, "task disabled, deleted, and verified absent"


def _autostart_owner_error(definition, user_id, accepted_identities):
    if definition is None:
        return None
    if (definition.principal_count != 1
            or _normalized_identity(definition.principal_user_id) != _normalized_identity(user_id)):
        return "existing autostart task belongs to another or unverified Windows user"
    if definition.trigger_user_id and not any(
        _normalized_identity(definition.trigger_user_id) == _normalized_identity(identity)
        for identity in accepted_identities
    ):
        return "existing autostart trigger belongs to another Windows user"
    return None


def enable_autostart(*, expected_existing=None):
    """Create a least-privilege task; run_as_admin.bat requests UAC interactively."""
    if "%" in APP_DIR:
        return False, "autostart is unavailable from a checkout path containing '%'"
    user_id, accepted_identities, identity_error = _resolve_autostart_identity()
    if identity_error:
        return False, identity_error
    existing, error = _query_autostart_task_definition()
    if error:
        return False, error
    classification = _classify_autostart_task(
        existing,
        user_id,
        accepted_trigger_user_ids=accepted_identities,
    )
    if classification == AUTOSTART_COLLISION:
        return False, f"Task {AUTOSTART_TASK} exists but is not owned by HeatMap"
    owner_error = _autostart_owner_error(existing, user_id, accepted_identities)
    if owner_error:
        return False, owner_error
    if expected_existing is not None and existing != expected_existing:
        return False, "autostart task changed during migration; no task was changed"
    if classification == AUTOSTART_SAFE_CURRENT:
        return True, "Autostart already enabled"

    xml_bytes = _build_autostart_task_xml(user_id)
    if existing is not None:
        deleted, message = _remove_autostart_task_fail_closed(expected_existing=existing)
        if not deleted:
            return False, f"failed to remove unsafe/stale task: {message}"

    registered, message = _register_autostart_xml(xml_bytes)
    if not registered:
        return False, f"failed to create safe autostart task: {message}"

    created, error = _query_autostart_task_definition()
    created_classification = _classify_autostart_task(
        created,
        user_id,
        accepted_trigger_user_ids=accepted_identities,
    ) if not error else None
    if error or created_classification != AUTOSTART_SAFE_CURRENT:
        _cleanup_ok, cleanup_message = _remove_autostart_task_fail_closed()
        return False, (
            f"created task failed security validation: {error or 'definition mismatch'}; "
            f"cleanup: {cleanup_message}"
        )

    ok, message = _delete_legacy_autostart_value()
    if not ok:
        log.warning(message)
    return True, "Autostart enabled; Windows will request UAC at logon"


def disable_autostart():
    """Remove the Task Scheduler task."""
    user_id, accepted_identities, identity_error = _resolve_autostart_identity()
    if identity_error:
        return False, identity_error
    definition, error = _query_autostart_task_definition()
    if error:
        return False, error
    if definition is not None:
        classification = _classify_autostart_task(
            definition,
            user_id,
            accepted_trigger_user_ids=accepted_identities,
        )
        if classification == AUTOSTART_COLLISION:
            return False, f"Task {AUTOSTART_TASK} is not owned by HeatMap"
        owner_error = _autostart_owner_error(definition, user_id, accepted_identities)
        if owner_error:
            return False, owner_error
        deleted, message = _remove_autostart_task_fail_closed(expected_existing=definition)
        if not deleted:
            return False, message

    ok, message = _delete_legacy_autostart_value()
    if not ok:
        log.warning(message)
        return False, message
    return True, "Autostart disabled"


@dataclass(frozen=True)
class AutostartReconcileResult:
    changed: bool
    ok: bool
    message: str
    enabled: bool | None


def reconcile_autostart_security(*, read_only=False):
    """Migrate enabled owned tasks while preserving absent/disabled preferences."""
    user_id, accepted_identities, identity_error = _resolve_autostart_identity()
    if identity_error:
        return AutostartReconcileResult(False, False, identity_error, None)
    definition, error = _query_autostart_task_definition()
    if error or definition is None:
        return AutostartReconcileResult(False, not error, error or "no task", None if error else False)
    classification = _classify_autostart_task(
        definition,
        user_id,
        accepted_trigger_user_ids=accepted_identities,
    )
    if classification == AUTOSTART_SAFE_CURRENT:
        return AutostartReconcileResult(False, True, "safe task already current", True)
    if classification in (AUTOSTART_LEGACY_UNSAFE, AUTOSTART_STALE_HEATMAP):
        owner_error = _autostart_owner_error(definition, user_id, accepted_identities)
        if owner_error:
            return AutostartReconcileResult(False, False, owner_error, None)
        if definition.enabled.casefold() == "false" or definition.trigger_enabled.casefold() == "false":
            return AutostartReconcileResult(False, True, "disabled autostart preference preserved", False)
        if read_only:
            return AutostartReconcileResult(False, False, "Autostart task needs repair; toggle Autostart", None)
        ok, message = enable_autostart(expected_existing=definition)
        return AutostartReconcileResult(True, ok, message, True if ok else None)
    return AutostartReconcileResult(
        False, False, f"Task {AUTOSTART_TASK} name collision requires manual review", None
    )


def _format_autostart_reconcile_error(changed, message):
    if changed:
        return (
            "The previous HeatMap autostart task could not be migrated and may be disabled.\n\n"
            f"{message}\n\nOpen HeatMap and toggle Autostart after resolving the error."
        )
    return (
        "HeatMap could not verify autostart security.\n\n"
        f"{message}\n\nNo autostart task was changed. "
        "Open HeatMap and toggle Autostart later to retry."
    )


# --- Load LibreHardwareMonitor ---
def _check_lhm_cpu_temperature(computer, HardwareType, SensorType):
    """Best-effort warning for blocked LHM driver; never disables an opened computer."""
    try:
        hardware_items = list(computer.Hardware)
    except Exception:
        log.warning("Could not enumerate hardware during LHM sanity check", exc_info=True)
        return

    checked_cpu = False
    has_cpu_temp = False
    for hw in hardware_items:
        try:
            if hw.HardwareType != HardwareType.Cpu:
                continue
            hw.Update()
            checked_cpu = True
            for sensor in _iter_hardware_sensors(hw, include_subhardware=True):
                if sensor.SensorType == SensorType.Temperature and sensor.Value is not None:
                    if float(sensor.Value) > 0:
                        has_cpu_temp = True
                        break
            break
        except Exception:
            log.warning("Skipping hardware block during LHM sanity check: %s", _hardware_label(hw), exc_info=True)

    if checked_cpu and not has_cpu_temp:
        log.warning(
            "LHM kernel driver may be blocked (CPU temp unavailable). "
            "Check Windows Vulnerable Driver Blocklist "
            "(HKLM\\SYSTEM\\CurrentControlSet\\Control\\CI\\Config"
            "\\VulnerableDriverBlocklistEnable)."
        )


def _close_hardware_monitor(computer):
    if computer is not None:
        try:
            computer.Close()
        except Exception:
            log.debug("Failed to close hardware monitor", exc_info=True)
            return False
    return True


def init_hardware_monitor(*, coexistence=False, storage_enabled=True):
    """Initialize LibreHardwareMonitor via pythonnet."""
    if coexistence:
        require_hardware_access("monitor")
    else:
        require_hardware_access()
    computer = None
    try:
        import clr  # pythonnet
        dll_path = os.path.join(LIB_DIR, "LibreHardwareMonitorLib.dll")
        if not os.path.exists(dll_path):
            return None
        clr.AddReference(dll_path)
        from LibreHardwareMonitor.Hardware import Computer

        computer = Computer()
        computer.IsCpuEnabled = True
        computer.IsGpuEnabled = True
        # WHY: a blocked native storage probe otherwise prevents every sensor
        # from opening. Allow explicit recovery without disabling CPU/GPU reads.
        computer.IsStorageEnabled = storage_enabled
        # RAM usage comes from Windows. Avoid a second DDR5 SPD/SMBus poller
        # alongside other monitoring tools; it adds no readings used by the main memory row.
        computer.IsMemoryEnabled = not coexistence
        computer.IsMotherboardEnabled = True
        computer.Open()

        from LibreHardwareMonitor.Hardware import HardwareType, SensorType
        _check_lhm_cpu_temperature(computer, HardwareType, SensorType)

        return computer
    except Exception:
        log.warning("Failed to init LibreHardwareMonitor, falling back to psutil", exc_info=True)
        if not _close_hardware_monitor(computer):
            # A partially opened native object may still own device handles.
            # Returning fallback here would authorize another Open next retry.
            raise HardwareAccessConflict(
                "Hardware monitor initialization cleanup failed; restart HeatMap before reopening sensors")
        return None


def _safe_round(value, minimum=None, maximum=None):
    """Validate raw sensor bounds before rounding so invalid values cannot round into range."""
    if value is None:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(v):
        return None
    if minimum is not None and v < minimum:
        return None
    if maximum is not None and v > maximum:
        return None
    return round(v)


def _safe_percentage(value):
    return _safe_round(value, minimum=0, maximum=100)


_MAX_VALID_HARDWARE_TEMP_C = 150


def _safe_temperature(value):
    """Reject common unavailable/sentinel temperatures before they reach UI policy."""
    rounded = _safe_round(value)
    if rounded is None or rounded <= 0 or rounded > _MAX_VALID_HARDWARE_TEMP_C:
        return None
    return rounded


def _empty_sensor_data():
    return {
        "cpu_temp": None,
        "cpu_load": None,
        "cpu_clock": None,
        "gpu_temp": None,
        "gpu_temp_label": None,
        "gpu_core_temp": None,
        "gpu_hotspot_temp": None,
        "gpu_memory_temp": None,
        "gpu_load": None,
        "gpu_clock": None,
        "cpu_fan": None,
        "cpu_fan_pct": None,
        "cpu_optional_fan": None,
        "cpu_optional_fan_pct": None,
        "fans": [],
        "gpu_fan": None,
        "gpu_fan_pct": None,
        "gpu_fans": [],
        "gpu_id": None,
        "gpu_vram_pct": None,
        "gpu_vram_used_gb": None,
        "gpu_vram_total_gb": None,
        "ram_pct": None,
        "ram_used_gb": None,
        "ram_total_gb": None,
        "motherboard_temps": [],
        "disks": [],
    }


def _read_volume_usage():
    """Read mounted fixed volumes; physical-device LHM percentages can hide a full C:."""
    result = {"volumes": [], "volume_errors": []}
    try:
        partitions = psutil.disk_partitions(all=False)
    except (OSError, psutil.Error) as exc:
        result["volume_errors"].append(f"Cannot enumerate local volumes: {exc}")
        return result
    seen = set()
    for partition in partitions:
        mount = partition.mountpoint
        if "fixed" not in partition.opts.split(",") or not re.fullmatch(r"[A-Za-z]:[\\/]", mount):
            continue  # Do not poll network shares, optical drives, or empty removable drives.
        name = mount[:2].upper()
        if name in seen:
            continue
        seen.add(name)
        try:
            usage = psutil.disk_usage(mount)
            total, free = finite(usage.total, 1, 2**64 - 1), finite(usage.free, 0, 2**64 - 1)
            if total is None or free is None or free > total:
                raise ValueError("invalid volume capacity")
            result["volumes"].append(dict(name=name, total_bytes=int(total), free_bytes=int(free),
                                          used_pct=100 * (total - free) / total))
            number = volume_disk_number(name)
            if number is not None:
                result["volumes"][-1]["disk_number"] = number
        except (OSError, psutil.Error, ValueError) as exc:
            result["volume_errors"].append(f"{name} {exc}")
    return result


def _fresh_volume_data(snapshot, now):
    """Volume freshness is independent of the slower native hardware inventory."""
    if snapshot is None:
        return None
    stamp, data = snapshot
    if finite(stamp, 0, 1e15) is None or not 0 <= now - stamp <= VOLUME_STALE_SECONDS:
        return None
    if not any('_sample_time' in volume for volume in data.get('volumes', [])):
        return data
    result = dict(data, volumes=[], volume_errors=list(data.get('volume_errors', [])))
    for volume in data.get('volumes', []):
        sample = dict(volume)
        sample_time = sample.pop('_sample_time', stamp)
        if finite(sample_time, 0, 1e15) is None or not 0 <= now - sample_time <= VOLUME_STALE_SECONDS:
            result['volume_errors'].append(f"{sample.get('name', 'Volume')}: capacity reading expired")
        else:
            result['volumes'].append(sample)
    return result


def _native_volume_disks(volumes):
    """Use one temperature per identified Windows disk, even with multiple partitions."""
    disks = {}
    for volume in volumes:
        number = volume.get("disk_number")
        temp = finite(volume.get("temp"), 1, 150)
        if type(number) is int and volume.get("device_name") and temp is not None:
            disks[number] = {"disk_number": number, "name": volume["device_name"],
                             "temp": temp, "source": volume.get("temperature_source")}
    return list(disks.values())


def format_snapshot_age_banner(snapshot_time, volume_snapshot_time, now, pause_reason):
    """Pure sensor-inventory age banner for copy_diagnostics.

    volume_snapshot_time is accepted for call-site symmetry (volume freshness
    is rendered separately by the caller); only the inventory snapshot drives
    this banner.
    """
    del volume_snapshot_time
    if snapshot_time is None:
        cache_context = "\nSensor inventory: not yet cached; latest published data only."
    else:
        age = max(0.0, now - snapshot_time)
        cache_context = f"\nSensor inventory snapshot age: {age:.1f}s"
        if age > SENSOR_STALE_SECONDS or pause_reason:
            cache_context += "\nHistorical snapshot: the following sensor values are not current."
    if pause_reason:
        cache_context += "\n" + pause_reason
    return cache_context


def _empty_peak_data():
    return {
        "cpu_temp": None,
        "cpu_load": None,
        "gpu_temp": None,
        "gpu_load": None,
        "gpu_vram_pct": None,
        "gpu_temp_label": None,
        "gpu_hotspot_temp": None,
        "gpu_memory_temp": None,
        "ram_pct": None,
        "disk_temp": None,
        "disk_used_pct": None,
    }


def _apply_psutil_fallbacks(data):
    if data["cpu_load"] is None:
        data["cpu_load"] = round(psutil.cpu_percent(interval=0))
    vm = psutil.virtual_memory()
    # Percentage and bytes must describe the same Windows physical-memory sample.
    data["ram_pct"] = round(vm.percent)
    data["ram_used_gb"] = round(vm.used / (1024 ** 3), 1)
    data["ram_total_gb"] = round(vm.total / (1024 ** 3), 1)
    return data


def _hardware_label(hw):
    try:
        name = str(getattr(hw, "Name", "<unknown>"))
    except Exception:
        name = "<unknown>"
    try:
        hw_type = str(getattr(hw, "HardwareType", "<unknown>"))
    except Exception:
        hw_type = "<unknown>"
    return f"{name} ({hw_type})"


def _iter_hardware_sensors(hw, include_subhardware=False):
    for sensor in getattr(hw, "Sensors", ()):
        yield sensor
    if include_subhardware:
        for sub in getattr(hw, "SubHardware", ()):
            for sensor in getattr(sub, "Sensors", ()):
                yield sensor


def _fan_number(name):
    match = re.search(r"#\s*(\d+)|fan\s*#?\s*(\d+)", name)
    if not match:
        return None
    return match.group(1) or match.group(2)


def _is_primary_cpu_fan_name(name):
    return ("cpu" in name or "processor" in name) and "optional" not in name


def _board_fan_name(board_name, sensor_name, identifier):
    # LHM 0.9.5 exposes this board as generic IT8696E channels. The installed
    # GCC board profile identifies tach 0 as CPU and tach 4 as CPU OPT.
    # Match board + chip + channel; never infer a CPU fan from its RPM/order.
    if str(board_name).strip().casefold() == "gigabyte b850 aorus elite wifi7 ice":
        names = {"/lpc/it8696e/0/fan/0": ("Fan #1", "CPU Fan"),
                 "/lpc/it8696e/0/fan/1": ("Fan #2", "System Fan #1"),
                 "/lpc/it8696e/0/fan/2": ("Fan #3", "System Fan #2"),
                 "/lpc/it8696e/0/fan/3": ("Fan #4", "System Fan #3"),
                 "/lpc/it8696e/0/fan/4": ("Fan #5", "CPU Optional Fan")}
        expected = names.get(identifier)
        if expected and sensor_name == expected[0]:
            return expected[1]
    return sensor_name


def _select_cpu_fan(fan_sensors):
    if not fan_sensors:
        return None
    for entry in fan_sensors:
        name, val = entry[0], entry[1]
        if _is_primary_cpu_fan_name(name):
            sensor_id = entry[2] if len(entry) > 2 else None
            return name, val, sensor_id
    # Unknown Fan #1/System Fan #1 cannot be assumed to be a CPU cooler.
    return None


def _match_board_fan(board_fans, name, rpm, sensor_id):
    """Prefer the native sensor identity; name+RPM only breaks ties.

    Duplicate tachometer names across chips with identical RPM resolve to
    the originating chip instead of whichever enumerates first.
    """
    candidates = [fan for fan in board_fans
                  if fan["name"].lower() == name and fan["rpm"] == rpm]
    for fan in candidates:
        if sensor_id is not None and fan.get("id") == sensor_id:
            return fan
    return next(fan for fan in board_fans
                if fan["name"].lower() == name and fan["rpm"] == rpm)


def _select_cpu_fan_control(control_sensors, fan_name, has_cpu_fan):
    if not control_sensors or not has_cpu_fan:
        return None
    fan_idx = _fan_number(fan_name or "")
    for name, val in control_sensors:
        if _is_primary_cpu_fan_name(name) and (
            fan_idx is None or _fan_number(name) in (None, fan_idx)
        ):
            return val
    # Numbered system controls must not be presented as CPU duty (particularly
    # when the CPU itself uses automatic mode and has no readable percentage).
    return None


def _normalized_sensor_name(name):
    return re.sub(r"\s+", " ", str(name).replace("_", " ").lower()).strip()


def _gpu_fan_control_key(name):
    return re.sub(r"\s*#\s*", " ", _normalized_sensor_name(name))


def _is_gpu_load_sensor(name):
    name = _normalized_sensor_name(name)
    if "memory" in name or "bus" in name:
        return False
    if name == "d3d" or name.startswith("d3d ") or name == "gpu d3d":
        # WHY: Windows reports busiest-engine utilization (3D/compute/copy/
        # video encode/decode) as D3D load sensors. Video engines are engine
        # utilization, not memory/bus counters, so the whole D3D prefix is
        # accepted here; only memory/bus readings are excluded above.
        return True
    return (
        name in ("gpu core", "gpu load", "gpu d3d", "d3d", "d3d 3d")
        or ("d3d" in name and ("gpu" in name or "3d" in name))
        or (name.startswith("gpu ") and ("core" in name or "load" in name or "3d" in name))
    )


def _gpu_load_priority(name):
    name = _normalized_sensor_name(name)
    if not _is_gpu_load_sensor(name):
        return None
    if "d3d" in name:
        return 40
    if name in ("gpu core", "gpu load"):
        return 30
    return 20


def _gpu_activity_for_display(data, status, now=None):
    """Prefer fresh exact-board ADLX activity over generation-less D3D counters."""
    if not isinstance(status, dict) or status.get('state') not in ('active', 'standby'):
        return data
    readings = status.get('readings')
    identity = status.get('gpu')
    if (data.get('gpu_name_match_count') != 1
            or status.get('readings_fresh') is not True or not isinstance(readings, dict)
            or not isinstance(identity, dict) or data.get('gpu_name') != identity.get('name')):
        return data
    from amd_gpu_fan import supported_gpu
    if not all(key in identity and isinstance(identity[key], str)
               for key in ('name', 'vendor', 'device', 'subsystem', 'subvendor')) or not supported_gpu(identity):
        return data
    now = time.time() if now is None else now
    stamp = finite(status.get('time'), 0, 1e15)
    load = finite(readings.get('gpu_load'), 0, 100)
    if (stamp is None or finite(now, 0, 1e15) is None or not 0 <= now - stamp <= 6
            or finite(readings.get('timestamp_ms'), 0, 1e15) is None or load is None):
        return data
    return dict(data, gpu_load=round(load), gpu_load_source='AMD ADLX', gpu_load_sensor='GPUUsage')


# WHY: sensor names checked against AmdGpu.cs of the LibreHardwareMonitor
# version in use (see README). LHM also exports GPU VR VDDC/MVDD/SoC, Liquid
# and PLX readings; a generic "gpu" match would silently overwrite the actual
# die temperature, so only these aliases map to a temperature kind.
LHM_AMD_GPU_TEMP_ALIASES = {
    "gpu_memory_temp": ("memory", "vram"),
    "gpu_hotspot_temp": ("hotspot", "hot spot", "junction"),
    "gpu_core_temp": ("core", "gpu core", "gpu", "gpu temperature",
                      "temperature", "edge", "gpu edge",
                      "gpu core temperature"),
}


def _gpu_temperature_key(name):
    name = _normalized_sensor_name(name)
    # A generic "gpu" match silently overwrites the actual die temperature.
    if not name or any(marker in name for marker in (
        "warning", "critical", "threshold", "limit", "vr ", "vrm", "liquid", "plx",
    )):
        return None
    if any(alias in name for alias in LHM_AMD_GPU_TEMP_ALIASES["gpu_memory_temp"]):
        return "gpu_memory_temp"
    if any(alias in name for alias in LHM_AMD_GPU_TEMP_ALIASES["gpu_hotspot_temp"]):
        return "gpu_hotspot_temp"
    if name in LHM_AMD_GPU_TEMP_ALIASES["gpu_core_temp"]:
        return "gpu_core_temp"
    return None


def _select_gpu_display_temperature(data):
    # SYNC: Hotspot and memory have independent rows and alert thresholds.
    # SYNC: gpu_temp is a display alias of gpu_core_temp set here; color and
    # alert tables key gpu_temp off this value, so read/render/alert paths
    # stay synchronized.
    data["gpu_temp"] = data.get("gpu_core_temp")
    data["gpu_temp_label"] = "CORE" if data["gpu_temp"] is not None else None


def _is_gpu_memory_used_sensor(name):
    name = _normalized_sensor_name(name)
    return "memory" in name and "used" in name and "shared" not in name


def _is_gpu_memory_total_sensor(name):
    name = _normalized_sensor_name(name)
    return "memory" in name and "total" in name and "shared" not in name


def _select_gpu_memory_pair(sources):
    pairs = []
    for source, values in sources.items():
        used, total = values.get("used", set()), values.get("total", set())
        if len(used) != 1 or len(total) != 1:
            continue
        used, total = next(iter(used)), next(iter(total))
        if not 0 <= used <= total or total <= 0:
            continue
        priority = 30 if source == "d3d dedicated memory" else 20 if source == "gpu memory" else 10
        pairs.append((priority, source, used, total))
    return max(pairs) if pairs else None


def _is_ram_load_sensor(name):
    name = _normalized_sensor_name(name)
    return name in (
        "memory",
        "memory load",
        "load memory",
        "physical memory",
        "physical memory load",
    )


def _ram_load_priority(hardware_name, sensor_name):
    sensor_name = _normalized_sensor_name(sensor_name)
    if not _is_ram_load_sensor(sensor_name):
        return None
    combined = f"{_normalized_sensor_name(hardware_name)} {sensor_name}"
    if "virtual" in combined:
        return 10
    if "physical" in combined or "total memory" in combined:
        return 30
    return 20


def _apply_ranked_sensor_candidates(data, candidates):
    cpu_temps = candidates["cpu_temp"]
    if cpu_temps:
        _, data["cpu_temp"], data["cpu_temp_sensor"] = max(cpu_temps)
    gpu_samples = candidates["gpus"]
    if gpu_samples:
        _rank, selected = max(gpu_samples, key=lambda item: item[0])
        data.update(selected)
    ram_loads = candidates["ram_pct"]
    if ram_loads:
        data["ram_pct"] = max(ram_loads)[-1]


def _is_storage_temperature_reading(name):
    name = _normalized_sensor_name(name)
    return not any(marker in name for marker in ("warning", "critical", "threshold", "limit"))


def _read_hardware_block(hw, HardwareType, SensorType, data, candidates, update_storage=True):
    hw_type = hw.HardwareType
    if hw_type == HardwareType.GpuIntel and any(
        any(sample.get(key) is not None for key in (
            "gpu_core_temp", "gpu_hotspot_temp", "gpu_memory_temp"
        )) for _rank, sample in candidates["gpus"]
    ):
        return
    is_storage = hw_type == HardwareType.Storage
    if is_storage and not update_storage:
        # Skip Update() but still read cached sensor values
        pass
    else:
        hw.Update()
        for sub in hw.SubHardware:
            sub.Update()

    if hw_type == HardwareType.Cpu:
        core_clocks = []
        for sensor in _iter_hardware_sensors(hw, include_subhardware=True):
            if sensor.SensorType == SensorType.Temperature:
                name = sensor.Name.lower()
                val = _safe_temperature(sensor.Value)
                if val is not None:
                    preferred = (2 if "tctl" in name or "package" in name else
                                 1 if "tdie" in name and "ccd" not in name else 0)
                    candidates["cpu_temp"].append((preferred, val, str(sensor.Name)))
            elif sensor.SensorType == SensorType.Load:
                if "total" in sensor.Name.lower():
                    val = _safe_percentage(sensor.Value)
                    if val is not None:
                        data["cpu_load"] = val
            elif sensor.SensorType == SensorType.Clock:
                if "core" in sensor.Name.lower() and "effective" not in sensor.Name.lower():
                    val = _safe_round(sensor.Value, minimum=0)
                    if val is not None and val > 0:
                        core_clocks.append(val)
        if core_clocks:
            data["cpu_clock"] = round(max(core_clocks))

    elif hw_type in (HardwareType.GpuAmd, HardwareType.GpuNvidia, HardwareType.GpuIntel):
        gpu_keys = (
            "gpu_temp", "gpu_temp_label", "gpu_core_temp", "gpu_hotspot_temp",
            "gpu_memory_temp", "gpu_load", "gpu_clock", "gpu_fan", "gpu_fan_pct",
            "gpu_vram_pct", "gpu_vram_used_gb", "gpu_vram_total_gb",
        )
        gpu_sample = {key: None for key in gpu_keys}
        gpu_sample["gpu_id"] = str(getattr(hw, "Identifier", hw.Name))
        gpu_sample["gpu_name"] = str(hw.Name)
        gpu_sample["gpu_fans"] = []
        gpu_controls = {}
        gpu_load_candidates = []
        gpu_memory_sources = {}
        sensors = list(hw.Sensors)
        if not sensors:
            candidates.setdefault("empty_gpus", []).append(str(hw.Name))
        for sensor in sensors:
            if sensor.SensorType == SensorType.Temperature:
                temp_key = _gpu_temperature_key(sensor.Name)
                if temp_key:
                    val = _safe_temperature(sensor.Value)
                    if val is not None:
                        previous = gpu_sample[temp_key]
                        gpu_sample[temp_key] = max(previous, val) if previous is not None else val
            elif sensor.SensorType == SensorType.Load:
                priority = _gpu_load_priority(sensor.Name)
                if priority is not None:
                    val = _safe_percentage(sensor.Value)
                    if val is not None:
                        gpu_load_candidates.append(
                            (priority, _normalized_sensor_name(sensor.Name), val)
                        )
                elif hw_type == HardwareType.GpuNvidia and _normalized_sensor_name(sensor.Name) == "gpu memory":
                    # LHM 0.9.5 NVIDIA computes capacity usage here; AMD's same
                    # sensor name reports memory activity and cannot be used.
                    val = _safe_percentage(sensor.Value)
                    if val is not None:
                        previous = gpu_sample["gpu_vram_pct"]
                        gpu_sample["gpu_vram_pct"] = max(previous, val) if previous is not None else val
            elif sensor.SensorType == SensorType.Fan:
                val = _safe_round(sensor.Value, minimum=0)
                gpu_sample["gpu_fans"].append({
                    "name": str(sensor.Name), "rpm": val,
                    "id": str(getattr(sensor, "Identifier", gpu_sample["gpu_id"] + "/" + str(sensor.Name))),
                })
            elif sensor.SensorType == SensorType.Control:
                val = _safe_percentage(sensor.Value)
                if val is not None and "fan" in _normalized_sensor_name(sensor.Name):
                    gpu_controls[_gpu_fan_control_key(sensor.Name)] = val
            elif sensor.SensorType == SensorType.Clock:
                if "core" in sensor.Name.lower():
                    val = _safe_round(sensor.Value, minimum=0)
                    if val is not None:
                        gpu_sample["gpu_clock"] = val
            elif sensor.SensorType == SensorType.SmallData:
                kind = ("used" if _is_gpu_memory_used_sensor(sensor.Name) else
                        "total" if _is_gpu_memory_total_sensor(sensor.Name) else None)
                if kind and _safe_round(sensor.Value, minimum=0) is not None:
                    source = re.sub(r"\b(used|total)\b", "", _normalized_sensor_name(sensor.Name)).strip()
                    gpu_memory_sources.setdefault(source, {}).setdefault(kind, set()).add(float(sensor.Value))
        gpu_sample["gpu_fans"].sort(key=lambda fan: (
            int(_fan_number(fan["name"].lower()) or 0), _normalized_sensor_name(fan["name"]), fan["id"]))
        if gpu_sample["gpu_fans"]:
            primary = gpu_sample["gpu_fans"][0]
            gpu_sample["gpu_fan"] = primary["rpm"]
            gpu_sample["gpu_fan_pct"] = gpu_controls.get(_gpu_fan_control_key(primary["name"]))
        # A single generic fan control is useful even without a tachometer.
        # Never pair a different channel's duty with a multi-fan GPU's RPM.
        if len(gpu_sample["gpu_fans"]) <= 1 and len(gpu_controls) == 1 and gpu_sample["gpu_fan_pct"] is None:
            control_name, duty = next(iter(gpu_controls.items()))
            if not gpu_sample["gpu_fans"] or control_name in ("gpu fan", "fan"):
                gpu_sample["gpu_fan_pct"] = duty
        _select_gpu_display_temperature(gpu_sample)
        # Windows reports the busiest engine, not a sum or the driver activity
        # counter. Choose by value before name (engine names are not priorities).
        selected_load = max(gpu_load_candidates, key=lambda item: (item[0], item[2], item[1])) if gpu_load_candidates else None
        if selected_load:
            gpu_sample["gpu_load"] = selected_load[-1]
            gpu_sample["gpu_load_source"] = "Windows D3D" if selected_load[0] == 40 else "Driver activity"
            gpu_sample["gpu_load_sensor"] = selected_load[1]
        memory_pair = _select_gpu_memory_pair(gpu_memory_sources)
        if memory_pair:
            _, source, gpu_mem_used, gpu_mem_total = memory_pair
            gpu_sample["gpu_vram_source"] = source
            gpu_sample["gpu_vram_pct"] = round(gpu_mem_used / gpu_mem_total * 100)
            gpu_sample["gpu_vram_used_gb"] = round(gpu_mem_used / 1024, 1)
            gpu_sample["gpu_vram_total_gb"] = round(gpu_mem_total / 1024, 1)
        hardware_priority = 10 if hw_type == HardwareType.GpuIntel else 20
        # Temperature/load cannot select the adapter: an idle dGPU must not be
        # replaced by a hotter iGPU. Dedicated capacity also works without usage.
        capacity = max((value for source in gpu_memory_sources.values()
                        for value in source.get("total", set())), default=0)
        rank = (
            bool(sensors),
            hardware_priority,
            capacity,
            _normalized_sensor_name(hw.Name),
            gpu_sample["gpu_id"],
        )
        candidates["gpus"].append((rank, gpu_sample))

    elif hw_type == HardwareType.Storage:
        disk_temp = None
        primary_temp = None
        temperature_readings = []
        disk_used = None
        disk_life = None
        for sensor in hw.Sensors:
            if sensor.SensorType == SensorType.Temperature:
                if not _is_storage_temperature_reading(sensor.Name):
                    continue
                val = _safe_temperature(sensor.Value)
                if val is not None:
                    temperature_readings.append({"name": str(sensor.Name), "temp": val})
                    if _normalized_sensor_name(sensor.Name) in (
                        "temperature", "composite", "composite temperature", "drive temperature"
                    ):
                        primary_temp = max(primary_temp, val) if primary_temp is not None else val
                if val is not None and (disk_temp is None or val > disk_temp):
                    disk_temp = val
            elif sensor.SensorType == SensorType.Load:
                if "used space" in sensor.Name.lower():
                    val = _safe_percentage(sensor.Value)
                    if val is not None:
                        disk_used = val
            elif sensor.SensorType == SensorType.Level:
                name = sensor.Name.lower()
                if name == "life" or "remaining life" in name:
                    val = _safe_percentage(sensor.Value)
                    if val is not None:
                        disk_life = val
                elif "percentage used" in name and disk_life is None:
                    # NVMe wear may exceed 100%; exhausted endurance means no
                    # estimated life remains, not an invalid percentage sample.
                    val = _safe_round(sensor.Value, minimum=0)
                    if val is not None:
                        disk_life = max(0, min(100, 100 - val))
        # Always show storage devices — even without sensors
        name = re.sub(
            r"^(Samsung|WDC|Western Digital|Kingston|Crucial|Seagate|Toshiba|SK Hynix|Intel|Micron|SanDisk|ADATA|Corsair)\s*(SSD\s*)?",
            "", str(hw.Name), flags=re.IGNORECASE,
        ).strip() or str(hw.Name)
        disk_data = {
            "name": name,
            "temp": primary_temp if primary_temp is not None else disk_temp,
            "lhm_used_pct": disk_used,  # Raw physical-device aggregate; never volume fullness.
        }
        # LHM Storage.DriveNumber is the Windows physical disk number, independent
        # of discovery order or model names (including identical drive models).
        storage = getattr(getattr(hw, "__implementation__", hw), "Storage", None)
        if storage is not None:
            number = getattr(storage, "DriveNumber", None)
            if number is not None and not isinstance(number, bool) and 0 <= int(number) <= 0xffffffff:
                disk_data["disk_number"] = int(number)
        if len(temperature_readings) > 1:
            disk_data["temperatures"] = temperature_readings
            disk_data["aux_temp"] = max(item["temp"] for item in temperature_readings)
        if disk_life is not None:
            disk_data["life_pct"] = disk_life
        data["disks"].append(disk_data)

    elif hw_type == HardwareType.Motherboard:
        if str(hw.Name) == "Gigabyte B850 AORUS ELITE WIFI7 ICE":
            for sub in hw.SubHardware:
                if (str(getattr(sub, "Identifier", "")) == "/lpc/it8696e/0"
                        and not list(sub.Sensors)):
                    # The pinned IT87XX constructor can return before creating
                    # sensors after a failed native read. Update cannot finish
                    # that constructor; use the owner's existing guarded reopen.
                    data[SENSOR_STATUS_KEY] = SENSOR_STATUS_PARTIAL
                    data[SENSOR_REINIT_KEY] = True
        fan_sensors = []
        control_sensors = []
        board_fans = []
        controls_by_fan_id = {}
        optional_fan = None
        for sensor in _iter_hardware_sensors(hw, include_subhardware=True):
            name = sensor.Name.lower()
            if sensor.SensorType == SensorType.Fan:
                val = _safe_round(sensor.Value, minimum=0)
                identifier = str(getattr(sensor, "Identifier", str(hw.Name) + "/" + name))
                display_name = _board_fan_name(hw.Name, str(sensor.Name), identifier)
                name = display_name.lower()
                # Retain identity when tach feedback disappears so the advisor can report it.
                data["fans"].append({
                    "name": display_name, "rpm": val,
                    "id": identifier,
                    "control_pct": None,
                })
                board_fans.append(data["fans"][-1])
                if val is not None:
                    fan_sensors.append((name, val, identifier))
                    if "cpu" in name and "optional" in name:
                        data["cpu_optional_fan"] = val
                        data["cpu_optional_fan_id"] = data["fans"][-1]["id"]
                        optional_fan = data["fans"][-1]
            elif sensor.SensorType == SensorType.Control:
                val = _safe_percentage(sensor.Value)
                identifier = str(getattr(sensor, "Identifier", ""))
                if "/control/" in identifier:
                    fan_id = identifier.replace("/control/", "/fan/")
                    controls_by_fan_id.setdefault(fan_id, []).append(
                        None if isinstance(sensor.Value, (bool, str)) else val)
                if val is not None:
                    control_sensors.append((name, val))
            elif sensor.SensorType == SensorType.Temperature:
                val = _safe_temperature(sensor.Value)
                if val is not None:
                    data["motherboard_temps"].append({
                        "name": str(sensor.Name),
                        "temp": val,
                    })
        for fan in board_fans:
            readings = controls_by_fan_id.get(fan["id"], [])
            if len(readings) == 1:
                fan["control_pct"] = readings[0]
        if data["cpu_fan"] is None:
            selected_fan = _select_cpu_fan(fan_sensors)
            if selected_fan is not None:
                _name, data["cpu_fan"], sensor_id = selected_fan
                cpu_fan = _match_board_fan(board_fans, _name, data["cpu_fan"], sensor_id)
                data["cpu_fan_id"] = cpu_fan["id"]
                # Native identities disambiguate duplicate names across chips.
                # Name matching remains a fallback only for unidentified sensors.
                data["cpu_fan_pct"] = (cpu_fan["control_pct"] if "/fan/" in cpu_fan["id"] else
                                       _select_cpu_fan_control(control_sensors, _name, True))
        if optional_fan is not None:
            data["cpu_optional_fan_pct"] = (
                optional_fan["control_pct"] if "/fan/" in optional_fan["id"] else
                next((value for name, value in control_sensors if name == optional_fan["name"].lower()), None)
            )

    elif hw_type == HardwareType.Memory:
        for sensor in hw.Sensors:
            if sensor.SensorType == SensorType.Load:
                priority = _ram_load_priority(hw.Name, sensor.Name)
                if priority is not None:
                    val = _safe_percentage(sensor.Value)
                    if val is not None:
                        candidates["ram_pct"].append((
                            priority,
                            _normalized_sensor_name(hw.Name),
                            _normalized_sensor_name(sensor.Name),
                            val,
                        ))


def read_sensors(computer, update_storage=True):
    """Read all temperature and load sensors from hardware.

    Args:
        computer: LibreHardwareMonitor Computer instance (or None for psutil fallback).
        update_storage: If False, skip hw.Update() for storage devices to reduce I/O.
                        Disk data will retain previous values from the last full update.
    """
    data = _empty_sensor_data()
    candidates = {"cpu_temp": [], "gpus": [], "ram_pct": []}

    if computer is None:
        data[SENSOR_STATUS_KEY] = SENSOR_STATUS_PSUTIL_FALLBACK
        return _apply_psutil_fallbacks(data)

    try:
        from LibreHardwareMonitor.Hardware import HardwareType, SensorType
    except Exception:
        log.warning("Failed to import LibreHardwareMonitor sensor enums, falling back to psutil", exc_info=True)
        data[SENSOR_STATUS_KEY] = SENSOR_STATUS_PSUTIL_FALLBACK
        data[SENSOR_REINIT_KEY] = True
        return _apply_psutil_fallbacks(data)

    try:
        hardware_items = list(computer.Hardware)
    except Exception:
        log.warning("Failed to enumerate LibreHardwareMonitor hardware, falling back to psutil", exc_info=True)
        data[SENSOR_STATUS_KEY] = SENSOR_STATUS_PSUTIL_FALLBACK
        data[SENSOR_REINIT_KEY] = True
        return _apply_psutil_fallbacks(data)

    if not hardware_items:
        data[SENSOR_STATUS_KEY] = SENSOR_STATUS_PSUTIL_FALLBACK
        data[SENSOR_REINIT_KEY] = True
        return _apply_psutil_fallbacks(data)

    hardware_items.sort(
        key=lambda hw: (
            0 if hw.HardwareType in (HardwareType.GpuAmd, HardwareType.GpuNvidia) else
            1 if hw.HardwareType == HardwareType.GpuIntel else 2
        )
    )
    for hw in hardware_items:
        try:
            _read_hardware_block(
                hw,
                HardwareType,
                SensorType,
                data,
                candidates,
                update_storage=update_storage,
            )
        except Exception:
            data[SENSOR_STATUS_KEY] = SENSOR_STATUS_PARTIAL
            data[SENSOR_REINIT_KEY] = True
            if hw.HardwareType == HardwareType.Storage:
                data[SENSOR_STORAGE_FAILED_KEY] = True
            log.warning("Skipping hardware block after sensor read failure: %s", _hardware_label(hw), exc_info=True)

    # A sensorless secondary adapter must not reopen a healthy discrete GPU.
    if candidates.get("empty_gpus") and not any(
        sample.get(key) is not None
        for _rank, sample in candidates["gpus"]
        for key in ("gpu_core_temp", "gpu_hotspot_temp", "gpu_memory_temp")
    ):
        data[SENSOR_STATUS_KEY] = SENSOR_STATUS_PARTIAL
        data[SENSOR_REINIT_KEY] = True

    _apply_ranked_sensor_candidates(data, candidates)
    data['gpu_name_match_count'] = sum(sample.get('gpu_name') == data.get('gpu_name')
                                       for _rank, sample in candidates['gpus'])
    _apply_psutil_fallbacks(data)

    return data


# --- Color coding ---
# Application warning/action thresholds, not universal hardware damage limits.
# SYNC: rendering and sound alerts both consume this table.
_METRIC_THRESHOLDS = {
    "cpu_temp": (70, 85),
    "gpu_temp": (80, 90),
    "gpu_hotspot_temp": (90, 105),
    "gpu_memory_temp": (85, 100),
    "disk_temp": (45, 55),
    "disk_used": (80, 90),
    "ram_pct": (80, 95),
    "gpu_vram_pct": (90, 98),
}


def _metric_color(value, thresholds):
    if finite(value) is None:
        return "#888888"
    warning, critical = thresholds
    if value < warning:
        return "#4ade80"
    if value < critical:
        return "#facc15"
    return "#f87171"


def temp_color(temp, metric="cpu_temp"):
    return _metric_color(temp, _METRIC_THRESHOLDS[metric])


def _disk_temperature_thresholds(name):
    # Samsung specifies 0-70 C operating temperature for these SSD families.
    # Unknown disks retain the conservative policy; HDD limits can be lower.
    if re.search(r"\b(?:980\s+PRO|860\s+EVO)\b", str(name), re.IGNORECASE):
        return (55, 70)
    return _METRIC_THRESHOLDS["disk_temp"]


def disk_temp_color(temp, name=""):
    return _metric_color(temp, _disk_temperature_thresholds(name))


def load_color(load):
    if finite(load, 0, 100) is None:
        return "#888888"
    # Utilization is activity, not a temperature or capacity warning.
    return "#cbd5e1"


def disk_usage_color(pct):
    return _metric_color(pct, _METRIC_THRESHOLDS["disk_used"])


def _format_rpm(value):
    if value is None:
        return "--"
    if value == 0:
        return "0 RPM"
    return f"{value} RPM"


def _format_fan_reading(rpm, control_pct=None):
    # PWM/DC duty and tachometer RPM are different quantities; never derive one from the other.
    reading = _format_rpm(rpm)
    if control_pct is not None:
        reading += f" | {control_pct}% ctl"
    return reading


def _fan_percent(rpm, control_pct, reference_rpm=None):
    duty = finite(control_pct, 0, 100)
    if duty is not None:
        return duty, False
    reference = finite(reference_rpm, 1, 10000)
    speed = finite(rpm, 0, 10000)
    if reference is not None and speed is not None:
        return speed / reference * 100, True
    return None, False


def _fan_percent_color(percent):
    percent = finite(percent, 0, 1000000)
    if percent is None:
        return "#888888"
    # Speed reserve, not thermal severity: these colors never trigger alerts.
    return "#f87171" if percent >= 95 else "#fb923c" if percent >= 80 else "#4ade80"


def _format_gpu_fans(data):
    fans = data.get("gpu_fans", [])
    if len(fans) <= 1:
        return _format_fan_reading(data.get("gpu_fan"), data.get("gpu_fan_pct"))
    return " | ".join(f"{_fan_number(fan['name'].lower()) or i}: {_format_rpm(fan['rpm'])}"
                      for i, fan in enumerate(fans, 1))


def _case_fan_never_acquired(status):
    return (status.get("control_attempted") is False
            and status.get("baseline") == [] and status.get("controlled_channels") == []
            and not status.get("restore_errors"))


def _case_fan_advice(status):
    if status.get("state") != "error":
        return None
    if (status.get("recovery_pending") or status.get("restore_errors")
            or (status.get("baseline") and not status.get("restore_confirmed"))):
        return "Case fans: restore unconfirmed; restart Windows. Copy diagnostics for details."
    if "retry_seconds" in status:
        reason = status.get("reason", "Waiting for fan feedback")
        return f"Case fans: firmware control. Retrying in {status['retry_seconds']}s. {reason}"
    if status.get("restore_confirmed"):
        return "Case fans: automatic control stopped; firmware restored. Copy diagnostics; toggle Automatic case fans OFF then ON to retry."
    if _case_fan_never_acquired(status):
        marker = "B850 case fan feedback: "
        reason = status.get("reason", "")
        if status.get("profile") == "b850-aorus-elite-wifi7-ice-case-123" and marker in reason:
            return ("Case fans: " + reason.split(marker, 1)[1]
                    + "; no fan commands sent. Check fans and BIOS/Smart Fan settings.")
        return "Case fans: automatic control could not start; no fan commands sent. Copy diagnostics for the cause."
    if status.get("reason", "").startswith("Shared controller requires"):
        return "Case fans: pump controller baseline unsupported; firmware control retained."
    return "Case fans: controller status error. Check Copy diagnostics before retrying."


def _case_fan_mode(status):
    state = status.get("state", "off")
    if state == "checking" and status.get("phase") == "waiting":
        return "Waiting sensors..."
    if state == "active":
        channels = status.get("controlled_channels", [])
        if not isinstance(channels, list) or any(not isinstance(name, str) for name in channels):
            return "ERROR"
        unused = status.get('unused_channels', [])
        if not isinstance(unused, list) or any(not isinstance(name, str) or name not in channels for name in unused):
            return 'ERROR'
        channels = [name for name in channels if name not in unused]
        scope = "/".join(str(_fan_number(name.lower())) for name in channels)
        return f"AUTO {status.get('command_pct')}%" + (f" · SYS {scope}" if scope else "")
    return {"off": "Firmware", "stopped": "Firmware", "checking": "Checking..."}.get(state, "ERROR")


def _fan_pause_message(access, scope, now, sample_time, retry_seconds):
    if access and scope in access.locked:
        tools = ", ".join(sorted(access.locked[scope]))
        return f"Check settings after {tools} and restart HeatMap"
    if access and access.blocked(scope):
        since = access.clear_since(scope)
        if since is None:
            names = sorted({"HWiNFO" if name.startswith("hwinfo") else "CPU-Z"
                            for name in access.tools if name != "gcc.exe"})
            if names:
                verb = "closes" if len(names) == 1 else "close"
                return f"Automatic retry when {' and '.join(names)} {verb}"
            return "Waiting for a fresh access check"
        retry_seconds = HARDWARE_ACCESS_CLEAR_SECONDS - (now - since)
    if retry_seconds is not None and retry_seconds > 0:
        return f"Checking access. Automatic retry in {math.ceil(retry_seconds)}s"
    if sample_time is None or not 0 <= now - sample_time <= SENSOR_STALE_SECONDS:
        return "Waiting for fresh readings. Automatic retry"
    return "Checking access for automatic retry"


def _case_fan_owner(status, name):
    """Compact ownership, independent of measured duty or historical RPM limits."""
    def header(value):
        match = re.fullmatch(r"System Fan #([1-6])(?: / Pump)?", value) if isinstance(value, str) else None
        return int(match[1]) if match else None

    number = header(name)
    if number is None or not isinstance(status, dict):
        return "?"
    state = status.get("state")
    if state == "off" or (state in ("stopped", "error") and status.get("restore_confirmed") is True):
        return "FW"
    if state in ("checking", "error", "stopped") and _case_fan_never_acquired(status):
        return "FW"
    selected = status.get("controlled_channels")
    if not isinstance(selected, list) or not selected or any(header(item) is None for item in selected):
        # The default controller can have touched SYS1/2 even if its report failed.
        possible = {1, 2} | ({header(item) for item in selected} if isinstance(selected, list) else set())
        return "?" if number in possible else "FW"
    if number in {header(item) for item in selected}:
        return "" if state in ("active", "checking") else "?"
    return "FW"


def _health_summary(messages):
    lines = []
    for message in messages[:3]:
        text = " ".join(str(message).split())
        # Keep raw errors in health_messages for Copy diagnostics, not on the desktop.
        if text.startswith("Autostart:"):
            text = "Autostart: check failed; click for details"
        elif text.startswith("Volume space unavailable:"):
            volume = re.match(r"Volume space unavailable: ([A-Z]:)(?:\s|$)", text)
            text = ((volume[1] + " space unavailable") if volume else "Drive space unavailable") + "; click for details"
        elif text == "Other monitor running: automatic case fan control paused":
            text = "Case fans paused: Close other monitor to resume"
        lines.append(text if len(text) <= 130 else text[:85] + "…" + text[-40:])
    if len(messages) > 3:
        lines.append(f"+{len(messages) - 3} more — Copy diagnostics")
    return "\n".join(lines)


def _format_vram_gb(used_gb, total_gb):
    if used_gb is None or total_gb is None:
        return "--"
    return f"{used_gb:.1f}/{total_gb:.1f} GiB"


def _short_board_temp_name(name):
    lowered = str(name).lower()
    if "vrm" in lowered:
        return "VRM"
    if "chipset" in lowered:
        return "CHIP"
    if "system" in lowered:
        return "SYS"
    if "cpu" in lowered:
        return "CPU"
    cleaned = re.sub(r"[^a-z0-9]+", "", lowered)
    return (cleaned[:4] or "TEMP").upper()


def _format_board_temps(temps):
    parts = []
    def priority(index_item):
        index, item = index_item
        lowered = str(item.get("name", "")).lower()
        if "vrm" in lowered:
            rank = 0
        elif "chipset" in lowered:
            rank = 1
        elif "system" in lowered:
            rank = 2
        elif "cpu" in lowered:
            rank = 3
        elif "pcie" in lowered:
            rank = 4
        else:
            rank = 5
        return rank, index

    for _index, item in sorted(enumerate(temps), key=priority)[:3]:
        temp = item.get("temp")
        if temp is None:
            continue
        parts.append(f"{_short_board_temp_name(item.get('name', ''))} {temp}°C")
    return "  ".join(parts) if parts else "--"


def _format_disk_life(disks):
    parts = []
    for disk in disks:
        life = disk.get("life_pct")
        if life is None:
            continue
        parts.append(f"{disk.get('name', 'Disk')} {life}%")
    return "  ".join(parts) if parts else "--"


def _format_gpu_temps(data):
    parts = []
    for label, key in (
        ("CORE", "gpu_core_temp"),
        ("HOT", "gpu_hotspot_temp"),
        ("MEM", "gpu_memory_temp"),
    ):
        temp = data.get(key)
        if temp is not None:
            parts.append(f"{label} {temp}°C")
    return "  ".join(parts) if parts else "--"


def _update_peak_values(peaks, data):
    for key, minimum, maximum in (
        ("cpu_temp", 1, 150), ("ram_pct", 0, 100),
        ("cpu_load", 0, 100), ("gpu_load", 0, 100), ("gpu_vram_pct", 0, 100),
        ("gpu_hotspot_temp", 1, 150), ("gpu_memory_temp", 1, 150),
    ):
        value = finite(data.get(key), minimum, maximum)
        if value is not None and (peaks.get(key) is None or value > peaks[key]):
            peaks[key] = value

    gpu_temp = finite(data.get("gpu_temp"), 1, 150)
    if gpu_temp is not None and (peaks.get("gpu_temp") is None or gpu_temp > peaks["gpu_temp"]):
        peaks["gpu_temp"] = gpu_temp
        peaks["gpu_temp_label"] = data.get("gpu_temp_label")

    for disk in data.get("disks", []):
        temp = finite(disk.get("temp"), 1, 150)
        if temp is not None and (peaks.get("disk_temp") is None or temp > peaks["disk_temp"]):
            peaks["disk_temp"] = temp
    for volume in data.get("volumes", []):
        used = finite(volume.get("used_pct"), 0, 100)
        if used is not None and (peaks.get("disk_used_pct") is None or used > peaks["disk_used_pct"]):
            peaks["disk_used_pct"] = round(used, 1)
    return peaks


def _format_peak_temps(peaks):
    parts = []
    if peaks.get("cpu_temp") is not None:
        parts.append(f"CPU {peaks['cpu_temp']}°C")
    if peaks.get("gpu_temp") is not None:
        gpu_label = peaks.get("gpu_temp_label")
        label_part = f" {gpu_label}" if gpu_label else ""
        parts.append(f"GPU{label_part} {peaks['gpu_temp']}°C")
    for key, label in (("gpu_hotspot_temp", "HOT"), ("gpu_memory_temp", "MEM")):
        if peaks.get(key) is not None:
            parts.append(f"{label} {peaks[key]}°C")
    if peaks.get("disk_temp") is not None:
        parts.append(f"DISK {peaks['disk_temp']}°C")
    return "  ".join(parts) if parts else "--"


def _format_peak_usage(peaks):
    parts = []
    for key, label in (("cpu_load", "CPU"), ("gpu_load", "GPU"), ("gpu_vram_pct", "VRAM"),
                       ("ram_pct", "RAM"), ("disk_used_pct", "VOLUME")):
        if peaks.get(key) is not None:
            parts.append(f"{label} {peaks[key]:g}%")
    return "  ".join(parts) if parts else "--"


def _format_free_space(volumes):
    parts = []
    for volume in volumes:
        total = finite(volume.get("total_bytes"), 1, 2**64 - 1)
        if "total_bytes" in volume and total is None:
            continue
        free = finite(volume.get("free_bytes"), 0, total if total is not None else 2**64 - 1)
        if free is not None:
            amount = "<0.1" if 0 < free < 0.05 * 2**30 else f"{free / 2**30:.1f}"
            parts.append(f"{volume['name']} {amount} GiB")
    return "  ".join(parts) if parts else "--"


def _wrap_detail_value(key, label, width):
    """Keep each label with its reading when wrapping the two-space-separated lists."""
    label.configure(wraplength=width)
    if key not in ("detail_peak_temps", "detail_peak_usage", "detail_free_space"):
        return
    text = label.cget("text")
    groups = text.replace("\n", "  ").split("  ")
    if len(groups) < 2:
        return
    font = label.cget("font")
    lines = [groups[0]]
    for group in groups[1:]:
        candidate = lines[-1] + "  " + group
        if label.tk.call("font", "measure", font, candidate) <= width:
            lines[-1] = candidate
        else:
            lines.append(group)
    wrapped = "\n".join(lines)
    if wrapped != text:
        label.configure(text=wrapped)


def _detail_row_values(data, peaks=None):
    peaks = _empty_peak_data() if peaks is None else peaks
    return {
        "detail_cpu_fan_rpm": _format_rpm(data.get("cpu_fan")),
        "detail_gpu_fan_rpm": _format_gpu_fans(dict(data, gpu_fan_pct=None)),
        "detail_vram_gb": _format_vram_gb(
            data.get("gpu_vram_used_gb"),
            data.get("gpu_vram_total_gb"),
        ),
        "detail_gpu_temps": _format_gpu_temps(data),
        "detail_board_temps": _format_board_temps(data.get("motherboard_temps", [])),
        "detail_disk_life": _format_disk_life(data.get("disks", [])),
        "detail_free_space": _format_free_space(data.get("volumes", [])),
        "detail_disk_sensors": "  ".join(
            f"{disk['name']}: " + ", ".join(f"{s['name']} {s['temp']}°C" for s in disk["temperatures"])
            for disk in data.get("disks", []) if disk.get("temperatures")
        ) or "--",
        "detail_peak_temps": _format_peak_temps(peaks),
        "detail_peak_usage": _format_peak_usage(peaks),
    }


def _format_diag_value(value):
    if value is None:
        return "None"
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return f"{value:.2f}"
    return str(value)


def build_sensor_diagnostics(computer, sensor_data=None, is_admin=None, pawnio_installed=None):
    native = bool(sensor_data and sensor_data.get(SENSOR_STATUS_KEY) == SENSOR_STATUS_WINDOWS_ONLY)
    is_admin = _is_admin() if is_admin is None else is_admin
    pawnio_installed = (False if native else is_pawnio_driver_installed()) if pawnio_installed is None else pawnio_installed
    lines = [
        "HeatMap diagnostics",
        f"Version: {VERSION}",
        f"Admin: {'yes' if is_admin else 'no'}",
        f"PawnIO: {'not used (ARM64)' if native else 'installed' if pawnio_installed else 'missing'}",
        f"LHM computer: {'yes' if computer is not None else 'no'}",
    ]
    if native:
        lines.extend([
            "Monitoring backend: Windows native (ARM64)",
            "Fan RPM: not exposed by supported Windows interfaces; cooling managed by firmware",
        ])

    if sensor_data:
        lines.append("Sensor data:")
        for key in (
            "cpu_temp", "cpu_temp_sensor", "cpu_load", "cpu_clock", "cpu_fan", "cpu_fan_pct", "cpu_optional_fan", "cpu_optional_fan_pct", "fans",
            "gpu_temp", "gpu_temp_label", "gpu_core_temp", "gpu_hotspot_temp", "gpu_memory_temp",
            "gpu_name", "gpu_id", "gpu_load", "gpu_load_source", "gpu_load_sensor", "gpu_clock", "gpu_fan", "gpu_fan_pct",
            "gpu_vram_pct", "gpu_vram_used_gb", "gpu_vram_total_gb", "gpu_vram_source",
            "ram_pct", "ram_used_gb", "ram_total_gb", "volumes", "volume_errors", "thermal_zones", "native_telemetry_error", "native_thermal_profile_error", "cpu_temp_source", "gpu_temp_source", "gpu_temp_sensor", "gpu_clock_source", "gpu_clock_adapter", "gpu_adapter_luid", SENSOR_STATUS_KEY, SENSOR_REINIT_KEY,
        ):
            if key in sensor_data:
                lines.append(f"  {key}={_format_diag_value(sensor_data.get(key))}")

    if computer is None:
        return "\n".join(lines)

    try:
        hardware_items = list(computer.Hardware)
    except Exception as e:
        lines.append(f"Hardware enumeration failed: {e}")
        return "\n".join(lines)

    lines.append("Hardware inventory:")
    for hw in hardware_items:
        lines.append(f"Hardware: {_hardware_label(hw)}")
        sensors = list(_iter_hardware_sensors(hw, include_subhardware=True))
        if not sensors:
            lines.append("  no sensors")
            continue
        for sensor in sensors:
            try:
                value = sensor.Value
            except Exception as e:
                value = f"ERROR {e}"
            lines.append(
                f"  {sensor.SensorType} {sensor.Name} = {_format_diag_value(value)}"
            )
    return "\n".join(lines)


# --- Config ---
def _default_config():
    return {"x": 50, "y": 50, "peek_enabled": True, "alerts_enabled": True,
            "details_enabled": False,
            "gpu_fan_max_rpm": 2200, "cpu_fan_max_rpm": 1800}


def _supported_case_fan_board(b850=False):
    """Each case profile is tied to its explicitly commissioned board."""
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\BIOS") as key:
            manufacturer = winreg.QueryValueEx(key, "BaseBoardManufacturer")[0]
            product = winreg.QueryValueEx(key, "BaseBoardProduct")[0]
    except (OSError, ValueError):
        return None
    expected = "b850 aorus elite wifi7 ice" if b850 else "b550 aorus pro ac"
    return "gigabyte" in str(manufacturer).casefold() and str(product).strip().casefold() == expected


def _retire_unsupported_case_fan_profile(config):
    if not (config.get("case_fans_enabled") or config.get("case_fans_shared_enabled")
            or "case_fan_full_rpm" in config):
        return False
    supported = (_supported_case_fan_board(True) if config.get("case_fans_b850_enabled")
                 else _supported_case_fan_board())
    if supported:
        return False
    config["case_fans_enabled"] = False
    config["case_fans_shared_enabled"] = False
    if supported is False:
        config.pop("case_fan_full_rpm", None)
    return True


def _retire_broken_shared_module(config):
    """Disable the shared four-fan profile when its signed module fails verification."""
    if not config.get("case_fans_shared_enabled"):
        return False
    try:
        from pawnio_shared import verified_module
        verified_module()
    except Exception:
        config["case_fans_shared_enabled"] = False
        return True
    return False


def _back_up_case_fan_config():
    if not os.path.isfile(CONFIG_PATH):
        return None
    directory = os.path.dirname(LOG_PATH)
    os.makedirs(directory, exist_ok=True)
    backup = os.path.join(directory, f"config-before-board-change-{time.time_ns()}.json")
    shutil.copy2(CONFIG_PATH, backup)
    return backup


def _normalize_config(cfg, defaults):
    invalid_keys = []
    provided_keys = set(cfg)
    normalized = dict(defaults)
    normalized.update(cfg)
    for key in ("x", "y"):
        if key not in provided_keys:
            continue
        value = normalized.get(key)
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or (isinstance(value, float) and not math.isfinite(value))
        ):
            normalized[key] = defaults[key]
            invalid_keys.append(key)
        else:
            normalized[key] = int(value)
    for key in ("peek_enabled", "alerts_enabled", "details_enabled", "compact_enabled",
                "storage_temperatures_enabled", "case_fans_enabled", "case_fans_shared_enabled",
                "case_fans_b850_enabled", "gpu_fans_enabled"):
        if key not in provided_keys:
            continue
        if not isinstance(normalized.get(key), bool):
            normalized[key] = defaults.get(key, key == "storage_temperatures_enabled")
            invalid_keys.append(key)
    for key in ("gpu_fan_max_rpm", "cpu_fan_max_rpm"):
        if key not in provided_keys:
            continue
        value = normalized.get(key)
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or (isinstance(value, float) and not math.isfinite(value))
            or value < 1
            or value > 100000
        ):
            normalized[key] = defaults[key]
            invalid_keys.append(key)
        else:
            normalized[key] = int(value)
    if "case_fan_full_rpm" in provided_keys and full_rpm_reference(normalized["case_fan_full_rpm"]) is None:
        normalized.pop("case_fan_full_rpm")
        invalid_keys.append("case_fan_full_rpm")
    if "cpu_fan_reference_rpm" in provided_keys:
        reference = finite(normalized["cpu_fan_reference_rpm"], 0, 10000)
        if reference is None:
            normalized["cpu_fan_reference_rpm"] = 0
            invalid_keys.append("cpu_fan_reference_rpm")
        else:
            normalized["cpu_fan_reference_rpm"] = int(reference)
    return normalized, invalid_keys


def _clamp_overlay_position(x, y, window_width, window_height, virt_x, virt_y, virt_w, virt_h):
    x = int(x)
    y = int(y)
    virt_x = int(virt_x)
    virt_y = int(virt_y)
    virt_w = int(virt_w)
    virt_h = int(virt_h)
    if virt_w <= 0 or virt_h <= 0:
        return x, y

    window_width = max(1, int(window_width))
    window_height = max(1, int(window_height))
    visible_width = min(window_width, virt_w)
    visible_height = min(window_height, virt_h)
    max_x = virt_x + virt_w - visible_width
    max_y = virt_y + virt_h - visible_height
    return min(max(x, virt_x), max_x), min(max(y, virt_y), max_y)


class _ConfigLoadFailure(str):
    """Keep the warning-string API while distinguishing unsafe fallback defaults."""


def _config_file_present():
    # An atomic save would replace the link itself, splitting shared settings.
    try:
        info = os.lstat(CONFIG_PATH)
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(info.st_mode) or info.st_nlink > 1:
        raise OSError("HeatMap requires an independent regular settings file")
    return True


def load_config_result():
    defaults = _default_config()
    try:
        if not _config_file_present():
            return defaults, None
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg = json.load(f)
    except Exception as e:
        message = _ConfigLoadFailure(f"Failed to load config: {e}")
        log.warning("%s (%s)", message, CONFIG_PATH, exc_info=True)
        return defaults, message
    if not isinstance(cfg, dict):
        message = _ConfigLoadFailure("Invalid config format")
        log.warning("%s in %s", message, CONFIG_PATH)
        return defaults, message
    cfg, invalid_keys = _normalize_config(cfg, defaults)
    if invalid_keys:
        message = f"Adjusted invalid config fields: {', '.join(invalid_keys)}"
        log.warning("%s in %s", message, CONFIG_PATH)
        return cfg, message
    return cfg, None


def save_config(cfg):
    tmp_path = f"{CONFIG_PATH}.{uuid.uuid4().hex}.tmp"
    staged = False
    try:
        with open(tmp_path, "x", encoding="utf-8") as f:
            staged = True
            json.dump(cfg, f, allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        _config_file_present()
        os.replace(tmp_path, CONFIG_PATH)
        return True, "Config saved"
    except Exception as e:
        message = f"Failed to save config: {e}"
        log.warning("%s (%s)", message, CONFIG_PATH, exc_info=True)
        try:
            if staged:
                os.remove(tmp_path)
        except OSError:
            log.debug("Failed to remove temporary config file", exc_info=True)
        return False, message


def _runtime_dll_errors(lib_dir=LIB_DIR, manifest_path=LIB_MANIFEST_PATH):
    try:
        from setup import verify_lib_manifest
    except Exception as e:
        return [f"failed to load DLL verifier: {e}"]

    ok, messages = verify_lib_manifest(
        lib_dir=lib_dir,
        manifest_path=manifest_path,
        allow_extra_dlls=True,
    )
    return [] if ok else messages


def is_pawnio_driver_installed():
    try:
        from setup import is_pawnio_driver_installed as check_pawnio
        return check_pawnio()
    except Exception:
        log.warning("Failed to check PawnIO driver status", exc_info=True)
        return False


def prepare_verified_pawnio_installer():
    try:
        from setup import download_pawnio
        return True, download_pawnio()
    except Exception as e:
        return False, str(e)


def _pawnio_installer_metadata():
    try:
        from setup import _load_runtime_sources
        metadata = _load_runtime_sources()["pawnio"]
        if isinstance(metadata, dict):
            return metadata
    except Exception:
        log.warning("Could not load PawnIO metadata for installer display", exc_info=True)
    return None


def _reverify_pawnio_installer(path, metadata):
    """Fast size+hash recheck at presentation time (no Authenticode subprocess).

    The download directory is user-writable and time passes between the
    background verification and the manual installer run. Returns an error
    string when the file no longer matches, else None.
    """
    try:
        from setup import _sha256_file
        if os.path.getsize(path) != metadata.get("size"):
            return "installer size changed after verification"
        if _sha256_file(path) != metadata.get("sha256"):
            return "installer hash changed after verification"
    except OSError as exc:
        return f"installer unreadable after verification: {exc}"
    return None


# --- Main overlay class ---
class OverlayApp:
    def __init__(self, autostart_result=None):
        try:
            self._initialize(autostart_result)
        except BaseException:
            try:
                self._abort_startup()
            except Exception:
                log.exception('Failed to complete startup cleanup')
            raise

    def _abort_startup(self):
        """Unwind partial construction without saving incomplete UI preferences."""
        self.running = False
        stop = getattr(self, '_stop_event', None)
        if stop is not None:
            stop.set()
        root = getattr(self, 'root', None)
        if root is not None:
            try:
                root.withdraw()
            except tk.TclError:
                pass
        self._stop_fan_workers()
        # Both owners receive stop before either wait. All native restoration
        # and monitor cleanup share one deadline, even after thread-start failure.
        deadline = time.monotonic() + 15
        for attribute in ('gpu_fan_worker', 'fan_worker'):
            worker = getattr(self, attribute, None)
            process = getattr(worker, 'process', None)
            if process is None:
                continue
            try:
                process.wait(timeout=max(0, deadline - time.monotonic()))
                status = worker.poll()
                safe = (isinstance(status, dict) and status.get('state') in ('error', 'stopped')
                        and status.get('restore_errors') == []
                        and not status.get('recovery_pending') and not status.get('settings_conflict')
                        and (status.get('restore_confirmed') is True
                             or status.get('control_attempted') is False))
                if not safe:
                    log.error('%s startup restoration remains unconfirmed: %s', attribute, status)
            except (OSError, ValueError, subprocess.TimeoutExpired):
                log.exception('%s startup restoration did not finish', attribute)
        for attribute in ('sensor_thread', 'storage_thread', 'volume_thread'):
            thread = getattr(self, attribute, None)
            if thread is not None and thread.is_alive():
                try:
                    thread.join(timeout=max(0, deadline - time.monotonic()))
                except RuntimeError:
                    log.debug('Startup thread did not finish: %s', attribute, exc_info=True)
        if root is not None:
            try:
                for callback in list(root.tk.call('after', 'info') or ()):
                    try:
                        root.after_cancel(callback)
                    except tk.TclError:
                        log.debug('Startup callback already removed', exc_info=True)
            except tk.TclError:
                log.debug('Startup callbacks unavailable', exc_info=True)
            try:
                root.destroy()
            except tk.TclError:
                log.debug('Startup window already destroyed', exc_info=True)

    def _initialize(self, autostart_result=None):
        # Hardware discovery runs on the sensor thread so it cannot delay Tk.
        self.computer = None
        self.config, config_warning = load_config_result()
        self._config_read_only = isinstance(config_warning, _ConfigLoadFailure)
        self._windows_only = windows_only_mode()
        self._hardware_settings_to_preserve = {}
        if self._windows_only:
            # A copied desktop config must never start board-specific controls.
            # Configuration is local to this installation.
            self.config = dict(self.config)
            for key in ("case_fans_enabled", "case_fans_shared_enabled",
                        "case_fans_b850_enabled", "gpu_fans_enabled"):
                self._hardware_settings_to_preserve[key] = self.config.get(key, False)
                self.config[key] = False
        self._config_status = STATUS_CONFIG_ADJUSTED if config_warning else None
        can_retire = not (self._windows_only or self._config_read_only)
        retired_board = can_retire and _retire_unsupported_case_fan_profile(self.config)
        retired_module = can_retire and _retire_broken_shared_module(self.config)
        if retired_board or retired_module:
            try:
                backup = _back_up_case_fan_config()
                if not backup:
                    raise OSError("Original case-fan config unavailable")
            except OSError:
                self._config_read_only = True
                log.warning("Could not back up old case-fan config; keeping it on disk", exc_info=True)
            else:
                saved, message = save_config(self.config)
                if not saved:
                    log.warning("Could not persist disabled case-fan profile: %s", message)
                else:
                    reason = ("broken shared fan module" if retired_module and not retired_board
                              else "unsupported case-fan profile")
                    log.warning("Retired %s; previous config: %s", reason, backup)
            self._config_status = STATUS_CONFIG_ADJUSTED
        self._driver_status = (
            SENSOR_STATUS_DRIVER_MISSING
            if not self._windows_only and not is_pawnio_driver_installed()
            else None
        )
        self._sensor_start_time = time.monotonic()
        self._sensor_status = SENSOR_STATUS_WARMING_UP
        self.running = True
        self._stop_event = threading.Event()
        self.sensor_data = {}
        self._isolated_storage = True
        self._volume_snapshot = None
        self._storage_snapshot = {}
        self._storage_numbers = set()
        self._sensor_sample_time = None
        self.lock = threading.Lock()
        self._desktop_fallback_ready = False
        self._embed_after_id = None
        self._window_transition_generation = 0

        # --- Alert system ---
        self.alerts_enabled = self.config.get("alerts_enabled", True)
        self.details_enabled = self.config.get("details_enabled", False)
        self.compact_enabled = self.config.get("compact_enabled", False)
        self._last_alert_time = None
        self._ALERT_COOLDOWN = 60  # seconds between repeated alerts
        self.peaks = _empty_peak_data()
        self.advisor = ThermalAdvisor()
        self.thermal_findings = []
        self.fan_worker = FanWorkerClient(APP_DIR, self.config.get("case_fan_full_rpm"),
                                         shared=self.config.get("case_fans_shared_enabled", False),
                                         b850=self.config.get("case_fans_b850_enabled", False))
        self._case_fan_status = {"state": "off"}
        self.gpu_fan_worker = GpuWorkerClient(APP_DIR)
        self._gpu_fan_status = {"state": "off"}
        self._seen_case_fans = set()

        # --- tkinter setup ---
        self.root = tk.Tk()
        self.root.title("Temp Overlay")
        self.root.overrideredirect(True)
        self.root.wm_attributes("-alpha", 0.88)
        self.root.configure(bg="#1a1a2e")

        # Keep startup transparent until placed below application windows
        # Use alpha=0 instead of withdraw() — withdraw/deiconify cycle resets
        # z-order on Windows, causing the window to appear above app windows.
        self.root.wm_attributes("-alpha", 0)

        # Position from saved config
        self.root.geometry(f"+{self.config.get('x', 50)}+{self.config.get('y', 50)}")

        # --- Drag support ---
        self._drag_x = 0
        self._drag_y = 0
        self._dragged = False
        self._drag_active = False

        # --- Header ---
        header = tk.Frame(self.root, bg="#16213e", cursor="fleur")
        self.header = header
        header.pack(fill="x", padx=2, pady=(2, 0))

        title_label = tk.Label(
            header, text=" HeatMap", font=("Segoe UI", 9, "bold"),
            fg="#a7b5ff", bg="#16213e", anchor="w", width=1
        )
        title_label.pack(side="left", fill="x", expand=True)
        title_width = tkfont.Font(root=title_label, font=title_label.cget("font")).measure(" HeatMap") + 4

        def fit_title(event):
            # Keep the button targets intact on a narrow high-DPI work area.
            narrow = event.width < title_width
            title_label.configure(text="HeatMap" if narrow else " HeatMap",
                                  font=("Segoe UI", 8 if narrow else 9, "bold"))

        title_label.bind("<Configure>", fit_title)

        close_btn = tk.Label(
            header, text="×", padx=5, font=("Segoe UI", 11, "bold"),
            fg="#f87171", bg="#16213e", cursor="hand2"
        )
        close_btn.pack(side="right")
        close_btn.bind("<Button-1>", lambda e: self.quit())
        settings_btn = tk.Label(header, text="⚙", padx=5, font=("Segoe UI", 11),
                                fg="#cbd5e1", bg="#16213e", cursor="hand2")
        settings_btn.pack(side="right")
        settings_btn.bind("<Button-1>", self.show_menu)
        self.view_button = tk.Label(header, font=("Segoe UI", 8, "bold"), fg="#b5caff",
                                    bg="#233458", cursor="hand2", padx=6)
        self.view_button.pack(side="right", padx=(2, 0), pady=2)
        self.view_button.bind("<Button-1>", lambda _event: self.toggle_compact())
        for button, hover in ((close_btn, "#582538"), (settings_btn, "#29385e"),
                              (self.view_button, "#354c7c")):
            button.bind("<Enter>", lambda event, color=hover: event.widget.configure(bg=color))
            button.bind("<Leave>", lambda event, color=button.cget("bg"): event.widget.configure(bg=color))

        header.bind("<Button-1>", self.start_drag)
        header.bind("<B1-Motion>", self.on_drag)
        header.bind("<ButtonRelease-1>", self.end_drag)
        title_label.bind("<Button-1>", self.start_drag)
        title_label.bind("<B1-Motion>", self.on_drag)
        title_label.bind("<ButtonRelease-1>", self.end_drag)

        # --- Content frame ---
        viewport = tk.Frame(self.root, bg="#1a1a2e")
        viewport.pack(fill="both", padx=6, pady=(4, 0))
        self.canvas = tk.Canvas(viewport, bg="#1a1a2e", highlightthickness=0, width=300, height=1)
        self._scroll_style = ttk.Style(self.root)
        self._scroll_style.theme_use("clam")
        self._scroll_style.configure("HeatMap.Vertical.TScrollbar", background="#394062", troughcolor="#1a1a2e",
                                     bordercolor="#1a1a2e", lightcolor="#394062", darkcolor="#394062",
                                     arrowcolor="#a0a0c0", arrowsize=12)
        self._scroll_style.map("HeatMap.Vertical.TScrollbar", background=[("active", "#56618c")])
        self.scrollbar = ttk.Scrollbar(viewport, orient="vertical", command=self.canvas.yview,
                                      style="HeatMap.Vertical.TScrollbar")
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.content = tk.Frame(self.canvas, bg="#1a1a2e")
        self.compact_view = CompactView(self.canvas)
        self.activity = SectionCharts(self.compact_view.history, self._fit_activity_chart)
        self._content_window = self.canvas.create_window(0, 0, anchor="nw")
        self._apply_view()
        self.footer = tk.Frame(self.root, bg="#1a1a2e")
        self.footer.pack(fill="x", padx=6, pady=(0, 4))
        self.root.bind("<MouseWheel>", self._scroll_content)
        self.root.bind("<Button-3>", self.show_menu)

        self.rows = {}
        self.summary_labels = {}
        self._reading_rows = []
        self._wrapped_rows = {}
        self.groups = {}
        self.DISK_CLR = "#fdba74"
        cpu = self._make_group("CPU", "#6ea8fe", "cpu_load")
        self._make_summary_row(cpu, "Clock" if self._windows_only else "Package", "cpu")
        self._make_row("cpu_fan", "Fan 1", parent=cpu)
        self._make_row("cpu_optional_fan", "Fan 2", parent=cpu)

        gpu = self._make_group("GPU", "#c084fc", "gpu_load")
        self._make_summary_row(gpu, "Clock" if self._windows_only else "Core", "gpu")
        self._make_row("gpu_hotspot_temp", "Hotspot", parent=gpu)
        hotspot = self.rows["gpu_hotspot_temp"]
        self.rows["gpu_delta"] = tk.Label(hotspot.master, text="--", font=("Segoe UI", 9),
                                        fg="#888888", bg="#1a1a2e", anchor="e")
        self.rows["gpu_delta"].pack(side="right", before=hotspot, padx=(8, 0))
        self._make_row("gpu_memory_temp", "Memory temp", parent=gpu)
        self._make_row("vram", "VRAM", parent=gpu)
        self._make_row("gpu_fan", "Fans", parent=gpu)
        self._make_row("gpu_fan_control", "Cooling", parent=gpu)

        if self._windows_only:
            native_thermal = self._make_group("THERMAL ZONES", "#a7f3d0")
            native_thermal.pack_forget()
            self._make_row("native_thermal", "Hottest", parent=native_thermal)
            self._make_row("native_thermal_range", "Range", parent=native_thermal)
        cooling = self._make_group("CASE COOLING", "#a7f3d0", None if self._windows_only else "case_rpm")
        if self._windows_only:
            cooling.pack_forget()
            self.rows["cpu_temp"].pack_forget()
            self.rows["gpu_temp"].pack_forget()
            for key in ("gpu_hotspot_temp", "gpu_memory_temp", "vram", "gpu_fan", "gpu_fan_control"):
                self.rows[key].master.pack_forget()
            self.rows["cpu_fan"].master.pack_forget()
            self.rows["cpu_optional_fan"].master.pack_forget()
        for number in range(1, 7):
            self._make_row(f"case_fan_{number}", f"SYS {number}", parent=cooling)
            self.rows[f"case_fan_{number}"].master.pack_forget()

        memory = tk.Frame(self.content, bg="#1a1a2e", padx=5)
        memory.pack(fill="x")
        self.activity.attach("ram_pct", memory, self.rows)
        storage = tk.Frame(self.content, bg="#1a1a2e", padx=5)
        storage.pack(fill="x", pady=(4, 5))
        self.details_frame = tk.Frame(storage, bg="#1a1a2e")
        self.details_frame.pack(fill="x")
        for key, label in (("detail_board_temps", "Board"), ("detail_disk_life", "SSD life"),
                           ("detail_disk_sensors", "Disk sensors"), ("detail_free_space", "Free space"),
                           ("detail_peak_temps", "Peak temp"),
                           ("detail_peak_usage", "Peak usage")):
            self._make_row(key, label, parent=self.details_frame,
                           label_fg=self.DISK_CLR if key.startswith("detail_disk_") else "#cbd5e1")
        if self._windows_only:
            self.rows["native_thermal_details"] = tk.Label(
                self.details_frame, text="--", font=("Segoe UI", 9),
                bg="#1a1a2e", fg="#cbd5e1", anchor="w", justify="left", wraplength=290)
            self.rows["native_thermal_details"].pack(fill="x", pady=(3, 0))
        self.disk_frame = tk.Frame(storage, bg="#1a1a2e")
        self.disk_frame.pack(fill="x")
        self.disk_labels = []
        self._last_disk_names = []
        self._apply_details_visibility()

        # Bottom padding
        tk.Frame(self.content, bg="#1a1a2e", height=2).pack()
        self.status_label = tk.Label(
            self.footer, text="", font=("Segoe UI", 8),
            fg="#facc15", bg="#1a1a2e", anchor="w"
        )
        if self._driver_status == SENSOR_STATUS_DRIVER_MISSING:
            self.status_label.bind("<Button-1>", self._on_status_click)
        self._status_label_visible = False
        self._refresh_runtime_status()
        self._clamp_saved_position_to_visible_screen(persist=True)
        self.health_label = tk.Label(
            self.footer, text="Sensors warming up", font=("Segoe UI", 9, "bold"),
            bg="#1a1a2e", fg="#facc15", anchor="w", justify="left", wraplength=310,
        )
        self.health_label.pack(fill="x", pady=(3, 2))
        self.health_label.configure(cursor="hand2")
        self.health_label.bind("<Button-1>", lambda _event: self.copy_diagnostics())
        self._fit_content()

        # --- Grouped settings, opened from the header button ---
        self.topmost = False
        self.peek_enabled = self.config.get("peek_enabled", True)
        self.menu = self._new_menu(self.root)
        self._menu_idx = {}
        menus = {}
        for title in ("Display", "Alerts & limits", "Cooling", "Diagnostics"):
            menus[title] = self._new_menu(self.menu)
            self.menu.add_cascade(label=title, menu=menus[title])
        self._add_menu_item("topmost", "Always on top: OFF", self.toggle_topmost, menus["Display"])
        self._add_menu_item("peek", "Raise on edge: " + ("ON" if self.peek_enabled else "OFF"), self.toggle_peek, menus["Display"])
        self._add_menu_item("compact", "", self.toggle_compact, menus["Display"])
        self._add_menu_item("details", "", self.toggle_details, menus["Display"])
        self._update_view_menu()
        autostart_enabled = None if autostart_result is None else autostart_result.enabled
        self._autostart_pending = autostart_result is None or (autostart_result.ok and autostart_enabled is None)
        self._autostart_warning = (autostart_result.message if autostart_result is not None and not autostart_result.ok else "")
        self._add_menu_item("autostart", "Autostart: Checking..." if self._autostart_pending else
                            "Autostart: ERROR" if autostart_enabled is None else
                            ("Autostart: ON" if self._windows_only else "Autostart: ON (UAC)") if autostart_enabled else "Autostart: OFF",
                            self.toggle_autostart, menus["Display"])
        self._add_menu_item("alerts", "Alerts: " + ("ON" if self.alerts_enabled else "OFF"), self.toggle_alerts, menus["Alerts & limits"])
        menus["Alerts & limits"].add_command(label="Colors, thresholds and sensor guide...", command=self.show_sensor_guide)
        menus["Alerts & limits"].add_command(label="Reset recorded peaks", command=self.reset_peaks)
        self._add_menu_item("case_fans", "Automatic case fans: " + ("ON" if self.config.get("case_fans_enabled", False) else "OFF"),
                            self.toggle_case_fans, menus["Cooling"])
        self._add_menu_item("gpu_fans", "Automatic GPU fans: " + ("ON" if self.config.get("gpu_fans_enabled", False) else "OFF"),
                            self.toggle_gpu_fans, menus["Cooling"])
        self._add_menu_item("cpu_reference", self._cpu_reference_label(), self.configure_cpu_reference, menus["Cooling"])
        menus["Cooling"].add_command(label="Cooling status and policy...", command=self.show_cooling_status)
        self._add_menu_item("diagnostics", "Copy diagnostics", self.copy_diagnostics, menus["Diagnostics"])
        menus["Diagnostics"].add_command(label="Open log file", command=self.open_log_file)
        menus["Diagnostics"].add_command(label="Copy log path", command=self.copy_log_path)
        if self._driver_status == SENSOR_STATUS_DRIVER_MISSING:
            self._add_menu_item("pawnio", "Prepare verified PawnIO repair...", self.prepare_pawnio_repair, menus["Diagnostics"])
        self.menu.add_separator()
        self.menu.add_command(label="Close HeatMap", command=self.quit)

        # --- Temporary raise from the edge ---
        self.peek_visible = False
        self._peek_monitor_area = None
        self._cursor_was_at_peek_edge = False
        self._peek_poll_after_id = None
        self._monitor_areas = _get_monitor_areas()
        self._poll_screen_change()
        self._poll_peek_edge()
        self.root.after(250, self._poll_desktop_visibility)

        # --- Place on the desktop after window is drawn ---
        self._schedule_embed(100)

        # Publish the fan process before the sensor owner can request its stop.
        self.root.protocol("WM_DELETE_WINDOW", self.quit)
        self._start_enabled_fan_workers()

        # --- Start sensor thread ---
        self.sensor_thread = threading.Thread(target=self.sensor_loop, daemon=True)
        self.sensor_thread.start()
        self.storage_thread = threading.Thread(target=self.storage_loop, daemon=True)
        self.storage_thread.start()
        self.volume_thread = threading.Thread(target=self.volume_loop, daemon=True)
        self.volume_thread.start()

        # --- Start UI update loop ---
        self.update_ui()

    def _start_enabled_fan_workers(self):
        self._fan_deferred_starts = set()
        if getattr(self, "_windows_only", False):
            return
        try:
            self._check_monitor_access(starting=True)
        except HardwareAccessConflict as exc:
            # Pass even a short-lived startup conflict to the sensor owner.
            self._startup_hardware_pause = exc
        for attribute, setting in (("fan_worker", "case_fans_enabled"),
                                   ("gpu_fan_worker", "gpu_fans_enabled")):
            if not self.config.get(setting):
                continue
            if getattr(self, "_hardware_pause_reason", None) or self._fan_control_paused(attribute):
                self._fan_deferred_starts.add(attribute)
            else:
                getattr(self, attribute).start()

    def _new_menu(self, parent):
        return tk.Menu(parent, tearoff=0, bg="#1a1a2e", fg="#cbd5e1", activebackground="#2a2a4e",
                       activeforeground="white", font=("Segoe UI", 10))

    def _add_menu_item(self, key, label, command, menu=None):
        """Add a menu command and track its index by key."""
        menu = menu if menu is not None else self.menu
        menu.add_command(label=label, command=command)
        self._menu_idx[key] = (menu, menu.index("end"))

    def _set_menu_label(self, key, label):
        """Update a menu item's label by its key."""
        menu, index = self._menu_idx[key]
        menu.entryconfig(index, label=label)

    def _cpu_reference_label(self):
        value = self.config.get("cpu_fan_reference_rpm", 0)
        return f"CPU fan % reference: {value} RPM..." if value else "CPU fan % reference: not set..."

    def configure_cpu_reference(self):
        if getattr(self, "_windows_only", False) is True:
            self._show_info_notice("Cooling", "CPU fan calibration is unavailable on this computer.")
            return
        self._settings_dialog_open = True
        try:
            value = simpledialog.askinteger("CPU fan percentage", "Rated maximum RPM for the CPU cooler fans.\n"
                "NH-U12A standard: 2000 RPM; with low-noise adapter: 1700 RPM.\n"
                "Used for display estimates and B850 case assistance when duty is unavailable.\n"
                "Case assistance uses the saved value after restarting HeatMap.\n"
                "0 disables the estimate; missing CPU duty/reference requires full case airflow.",
                initialvalue=self.config.get("cpu_fan_reference_rpm", 0), minvalue=0, maxvalue=10000, parent=self.root)
        except tk.TclError:
            if self.running:
                raise
            return
        finally:
            self._settings_dialog_open = False
        if self.running and value is not None:
            self.config["cpu_fan_reference_rpm"] = value
            self._save_config()
            self._set_menu_label("cpu_reference", self._cpu_reference_label())

    def _make_group(self, title, color, metric=None):
        group = tk.LabelFrame(self.content, text="" if metric else title, bg="#1a1a2e", fg=color,
                              font=("Segoe UI", 8, "bold"), relief="flat", bd=1, padx=4, pady=2)
        group.pack(fill="x", pady=(0, 5))
        if metric:
            self.activity.attach(metric, group, self.rows)
        self.groups[title] = group
        return group

    def _fit_activity_chart(self, chart):
        self._clamp_saved_position_to_visible_screen()
        if chart is not None and self._content_overflow:
            # Reveal the plot even if its header was the last visible row.
            header = self.activity.plots[self.activity.expanded].master
            top = header.winfo_rooty() - self.canvas.winfo_rooty()
            bottom = chart.winfo_rooty() + chart.winfo_height() - self.canvas.winfo_rooty()
            shift = min(0, top) or max(0, bottom - self.canvas.winfo_height())
            if shift:
                self.canvas.yview_moveto(self.canvas.yview()[0] + shift / self.content.winfo_height())

    def _make_summary_row(self, parent, label, prefix):
        row = tk.Frame(parent, bg="#1a1a2e")
        row.pack(fill="x", pady=1)
        self._reading_rows.append(row)
        summary_label = tk.Label(row, text=label, font=("Segoe UI", 9), fg=parent.cget("fg"), bg="#1a1a2e", anchor="w")
        summary_label.pack(side="left")
        if hasattr(self, "summary_labels"):
            self.summary_labels[prefix] = summary_label
        for metric in ("clock", "temp"):
            widget = tk.Label(row, text="--", font=("Segoe UI", 9), fg="#888888", bg="#1a1a2e", anchor="e")
            widget.pack(side="right", padx=(6, 0))
            self.rows[f"{prefix}_{metric}"] = widget

    def _clamp_saved_position_to_visible_screen(self, persist=False, *, fit=True):
        if not hasattr(self, "root"):
            return False
        if getattr(self, "_drag_active", False):
            return False
        if fit:
            if getattr(self, '_ui_refresh_in_progress', False):
                self._request_layout()
                return False
            self._fit_content()
            self._flush_layout()
        x, y = self.config.get("x", 50), self.config.get("y", 50)
        width, height = self.root.winfo_width(), self.root.winfo_height()
        area = _placement_monitor(x, y, width, height, _get_monitor_areas())
        if area is None:
            return False
        x, y = _clamp_overlay_to_monitor_areas(x, y, width, height, (area,))
        if (x, y) == (self.config.get("x", 50), self.config.get("y", 50)):
            return False
        self.config["x"] = x
        self.config["y"] = y
        self.root.geometry(f"+{x}+{y}")
        if persist:
            self._save_config(update_status=False)
        return True

    def _current_runtime_status(self):
        if getattr(self, "_config_read_only", False) is True:
            return STATUS_CONFIG_READ_ONLY
        config_status = getattr(self, "_config_status", None)
        if config_status == STATUS_CONFIG_SAVE_ERROR:
            return config_status
        if getattr(self, "_driver_status", None):
            return self._driver_status
        if config_status:
            return config_status
        status = getattr(self, "_sensor_status", None)
        return None if status == SENSOR_STATUS_WINDOWS_ONLY else status

    def _on_status_click(self, _event):
        if self._current_runtime_status() == SENSOR_STATUS_DRIVER_MISSING:
            self.prepare_pawnio_repair()

    def _refresh_runtime_status(self):
        if not hasattr(self, "status_label"):
            return
        status = self._current_runtime_status()
        if not status:
            if getattr(self, "_status_label_visible", False):
                self.status_label.pack_forget()
                self._status_label_visible = False
            return
        self.status_label.config(
            text=STATUS_TEXT.get(status, ""),
            fg=STATUS_COLOR.get(status, "#facc15"),
            cursor="hand2" if status == SENSOR_STATUS_DRIVER_MISSING else "",
        )
        if not getattr(self, "_status_label_visible", False):
            self.status_label.pack(fill="x", pady=(2, 0))
            self._status_label_visible = True

    def _set_sensor_status(self, status):
        if status not in (
            SENSOR_STATUS_WINDOWS_ONLY,
            SENSOR_STATUS_PSUTIL_FALLBACK,
            SENSOR_STATUS_PARTIAL,
            SENSOR_STATUS_WARMING_UP,
            SENSOR_STATUS_CPU_UNAVAILABLE,
            SENSOR_STATUS_STALE,
        ):
            status = None
        self._sensor_status = status
        self._refresh_runtime_status()

    def _set_config_status(self, status):
        if status not in CONFIG_STATUSES:
            status = None
        self._config_status = status
        self._refresh_runtime_status()

    def _save_config(self, update_status=True):
        if getattr(self, "_config_read_only", False) is True:
            return False, STATUS_TEXT[STATUS_CONFIG_READ_ONLY]
        persisted = self.config
        if getattr(self, "_windows_only", False) is True:
            persisted = dict(self.config, **getattr(self, "_hardware_settings_to_preserve", {}))
        ok, message = save_config(persisted)
        if update_status and getattr(self, "running", False):
            self._set_config_status(None if ok else STATUS_CONFIG_SAVE_ERROR)
        return ok, message

    def open_log_file(self):
        try:
            log_path = os.path.abspath(LOG_PATH)
            log_dir = os.path.dirname(log_path)
            if os.path.exists(log_path):
                target = log_path
            else:
                os.makedirs(log_dir, exist_ok=True)
                target = log_dir
            os.startfile(target)
        except Exception as e:
            log.warning("Failed to open log file location: %s", e, exc_info=True)
            self._show_error_notice("HeatMap Log", f"Failed to open log file:\n{e}\n\nLog path:\n{LOG_PATH}")

    def copy_log_path(self):
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(os.path.abspath(LOG_PATH))
        except Exception as e:
            log.warning("Failed to copy log path: %s", e, exc_info=True)
            self._show_error_notice("HeatMap Log", f"Failed to copy log path:\n{e}\n\nLog path:\n{LOG_PATH}")

    def _cache_sensor_diagnostics(self, computer, data):
        """Capture inventory on the sensor owner's thread, at most every 30 seconds."""
        now = time.monotonic()
        with self.lock:
            snapshot = getattr(self, "_sensor_diagnostics_snapshot", None)
        if snapshot is not None and now - snapshot[0] < 30.0:
            return
        # Hardware objects must never cross into the UI/diagnostics worker.
        detail = build_sensor_diagnostics(computer, data)
        with self.lock:
            self._sensor_diagnostics_snapshot = (now, detail)

    def _show_notice(self, title, message, *, error=False):
        """Show a readable notice without stopping Tk's owner-heartbeat timers."""
        if not self.running:
            return
        dialog = tk.Toplevel(self.root)
        dialog.title(title)
        dialog.configure(bg='#1a1a2e')
        dialog.transient(self.root)
        viewport = tk.Frame(dialog, bg='#1a1a2e')
        viewport.pack(fill='both', expand=True, padx=12, pady=12)
        text = tk.Text(viewport, wrap='word', width=62, height=16,
                       bg='#1a1a2e', fg='#fca5a5' if error else '#e2e8f0',
                       font=('Segoe UI', 10), relief='flat', padx=8, pady=8)
        scrollbar = tk.Scrollbar(viewport, orient='vertical', command=text.yview)
        scrollbar.pack(side='right', fill='y')
        text.pack(side='left', fill='both', expand=True)
        text.configure(yscrollcommand=scrollbar.set)
        text.insert('1.0', message)
        text.configure(state='disabled')
        tk.Button(dialog, text='Close', command=dialog.destroy).pack(pady=(0, 12))
        dialog.protocol('WM_DELETE_WINDOW', dialog.destroy)
        # No native modal loop, wait_window or grab: the main polling chain
        # remains active while the user reads even a long notice.
        return dialog

    def _show_error_notice(self, title, message):
        return self._show_notice(title, message, error=True)

    def _show_info_notice(self, title, message):
        return self._show_notice(title, message)

    def copy_diagnostics(self):
        if not self.running or getattr(self, "_diagnostics_running", False):
            return
        self._diagnostics_running = True
        self._set_menu_label("diagnostics", "Collecting diagnostics...")
        results = queue.Queue(maxsize=1)
        self._diagnostics_results = results
        with self.lock:
            snapshot = getattr(self, "_sensor_diagnostics_snapshot", None)
            data = dict(getattr(self, "sensor_data", {}))
            volume_snapshot = getattr(self, "_volume_snapshot", None)
            pause = getattr(self, "_last_hardware_pause", None)
            pause = dict(pause) if pause is not None else None
        now = time.monotonic()
        volumes = _fresh_volume_data(volume_snapshot, now)
        if volumes is None:
            volume_context = ("\nLatest volume space: unavailable or not current."
                              if volume_snapshot is not None or "volumes" in data or "volume_errors" in data else "")
            data = {key: value for key, value in data.items() if key not in ("volumes", "volume_errors")}
        else:
            volume_context = (f"\nLatest volume space (age: {now - volume_snapshot[0]:.1f}s):\n"
                              + json.dumps(volumes, ensure_ascii=False))
        if snapshot is None:
            cache_context = format_snapshot_age_banner(
                None, None, now, getattr(self, "_hardware_pause_reason", None))
        else:
            cache_context = format_snapshot_age_banner(
                snapshot[0],
                volume_snapshot[0] if volume_snapshot is not None else None,
                now, getattr(self, "_hardware_pause_reason", None))
        messages = getattr(self, "health_messages", [])
        health_context = "\nWarnings at request:\n" + "\n".join(messages) if messages else ""
        if pause is not None:
            health_context += ("\nMost recent hardware-access pause:\n"
                               + json.dumps(pause, ensure_ascii=False))
        health_context += "\nCase fan controller:\n" + json.dumps(
            getattr(self, "_case_fan_status", {"state": "off"}), ensure_ascii=False)
        health_context += "\nGPU fan controller:\n" + json.dumps(
            getattr(self, "_gpu_fan_status", {"state": "off"}), ensure_ascii=False)
        displayed = _gpu_activity_for_display(data, getattr(self, '_gpu_fan_status', {}))
        if displayed.get('gpu_load_source') == 'AMD ADLX':
            health_context += f"\nLatest displayed GPU activity: {displayed['gpu_load']}% (AMD ADLX)"

        def worker():
            result = None
            try:
                if self._stop_event.is_set():
                    return
                detail = snapshot[1] if snapshot is not None else build_sensor_diagnostics(None, data)
                if not self._stop_event.is_set():
                    result = (True, cache_context.lstrip() + "\n\n" + detail + volume_context + health_context)
            except Exception as e:
                log.warning("Failed to collect diagnostics: %s", e, exc_info=True)
                result = (False, str(e))
            if result is not None and not self._stop_event.is_set():
                results.put_nowait(result)

        self._diagnostics_thread = threading.Thread(target=worker, daemon=True)
        try:
            self._diagnostics_thread.start()
        except Exception as e:
            results.put_nowait((False, str(e)))
        self.root.after(100, self._poll_diagnostics)

    def show_cooling_status(self):
        if not self.running:
            return
        existing = getattr(self, "_cooling_dialog", None)
        if existing is not None and existing.winfo_exists():
            existing.lift()
            return
        dialog = tk.Toplevel(self.root)
        self._cooling_dialog = dialog
        dialog.title("HeatMap cooling")
        dialog.configure(bg="#1a1a2e")
        dialog.transient(self.root)
        viewport = tk.Frame(dialog, bg="#1a1a2e")
        viewport.pack(fill="both", expand=True)
        canvas = tk.Canvas(viewport, bg="#1a1a2e", highlightthickness=0)
        scrollbar = tk.Scrollbar(viewport, orient="vertical", command=canvas.yview)
        scrollbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        canvas.configure(yscrollcommand=scrollbar.set)
        label = tk.Label(dialog, bg="#1a1a2e", fg="#e2e8f0", justify="left",
                         anchor="w", font=("Segoe UI", 10), wraplength=460, padx=16, pady=16)
        content = canvas.create_window(0, 0, anchor="nw", window=label)

        def resize_content(event):
            canvas.itemconfigure(content, width=event.width)
            label.configure(wraplength=max(1, event.width - 36))

        canvas.bind("<Configure>", resize_content)
        label.bind("<Configure>", lambda _event: canvas.configure(scrollregion=canvas.bbox("all")))
        for widget in (canvas, label):
            widget.bind("<MouseWheel>", lambda event: canvas.yview_scroll(-1 if event.delta > 0 else 1, "units"))
        callback = None

        def close():
            if callback is not None:
                try:
                    self.root.after_cancel(callback)
                except tk.TclError:
                    pass
            self._cooling_dialog = None
            dialog.destroy()

        def refresh():
            nonlocal callback
            if not self.running or not dialog.winfo_exists():
                return
            status = getattr(self, "_case_fan_status", {})
            gpu_status = getattr(self, "_gpu_fan_status", {})
            ownership = {number: _case_fan_owner(status, f"System Fan #{number}") for number in range(1, 7)}
            owner_names = lambda owner: ", ".join(f"SYS {number}" for number, value in ownership.items() if value == owner) or "None"
            shared_note = (
                "SYS4/5/6 are firmware-owned. The four-fan profile requires successful commissioning.\n"
                if all(ownership[number] == "FW" for number in (4, 5, 6)) else ""
            )
            b850 = self.config.get("case_fans_b850_enabled", False)
            fractions = status.get("fractions", {})
            if b850:
                shared_note = "CPU / CPU OPT / SYS4 stay with the motherboard.\n"
                policy_text = (
                    "The highest CPU/GPU fan fraction or thermal request wins.\n"
                    + "\n".join(f"{name} fan reference: {value.get('percent', '--')}% ({value.get('source', '--')})"
                                 for name, value in fractions.items()) + "\n"
                    "CPU: 100% case airflow at 80°C. GPU: Core 75°C, Hotspot/memory 90°C.\n"
                    "Minimum: 60%. Increases apply on the next sample.\n"
                    "Decreases wait 15 seconds, then up to 2 points/second, with a 3-point deadband.\n"
                    "Missing temperature or fan reference requests 100%.\n"
                    "Full-speed testing runs only during explicit commissioning.\n\n"
                )
            else:
                policy_text = (
                    "The highest CPU / GPU Core / Hotspot / memory demand wins.\n"
                    "Minimum: 60%. Increases apply on the next sample.\n"
                    "Decreases wait 15 seconds, then up to 2 percentage points/second, with a 3-point deadband.\n"
                    "Missing temperatures or a large hot Hotspot gap require 100%.\n"
                    "Rising temperatures project 5 seconds ahead, adding at most 10 percentage points.\n"
                    "A previously running SYS4/5/6 at 0 RPM for 2 seconds under heat requests full case airflow.\n"
                    "Startup verifies full airflow for 15 seconds.\n\n"
                )
            label.configure(text=(
                f"Mode: {_case_fan_mode(status)}\n"
                f"Target: {status.get('demand_pct', '--')}%   Command: {status.get('command_pct', '--')}%\n"
                f"Base curve: {status.get('thermal_demand_pct', '--')}%   With assistance: {status.get('policy_demand_pct', '--')}%\n"
                f"Reason: {status.get('pause_message') or status.get('reason', 'Automatic control is off')}\n"
                f"HeatMap: {owner_names('')}\n"
                f"Firmware: {'CPU / CPU OPT / SYS4' if b850 else owner_names('FW')}\n"
                f"Ownership unconfirmed: {owner_names('?')}\n\n"
                + policy_text +
                "Bare %: controller duty readback. ~%: RPM / reference RPM, not duty.\n"
                "SYS numbers identify motherboard headers, not the connected device.\n"
                + shared_note +
                ("Unused SYS6 is held at 100% while the shared controller is owned.\n" if status.get('unused_channels') else "") +
                "CPU fans remain with firmware. GPU fan control has its own switch.\n\n"
                f"GPU cooling: {gpu_status.get('state', 'off')}\n"
                f"GPU reason: {gpu_status.get('pause_message') or gpu_status.get('reason', 'Driver curve')}\n"
                "GPU: highest Core / Hotspot / Memory speed demand wins.\n"
                "100% at Core 75°C, Hotspot 90°C or Memory 90°C; minimum 30%.\n"
                "GPU targets: Core 60°C; Hotspot and Memory 80°C, with tolerance.\n"
                "Normal rise: 10 points/second; emergency cooling is immediate.\n"
                "Decreases wait 10 seconds, then at most 2 points/second.\n"
                "AUTO N%+ is the requested floor; the driver may run faster.\n"
                "Switching GPU control OFF restores the saved fan curve and Zero RPM state.\n"
                "Clocks, voltage and power limits are not adjusted."
            ))
            callback = self.root.after(1000, refresh)

        dialog.protocol("WM_DELETE_WINDOW", close)
        tk.Button(dialog, text="Close", command=close).pack(side="bottom", before=viewport, pady=(0, 12))
        refresh()
        dialog.update_idletasks()
        area = _select_monitor_for_window(self.root.winfo_x(), self.root.winfo_y(),
                                          self.root.winfo_width(), self.root.winfo_height(), _get_monitor_areas())
        left, top, right, bottom = area[1] if area else (0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight())
        width = min(510, max(1, right - left - 40))
        canvas.configure(width=max(1, width - scrollbar.winfo_reqwidth()),
                         height=min(label.winfo_reqheight(), max(1, bottom - top - 120)))
        dialog.update_idletasks()
        x = max(left, min(self.root.winfo_x(), right - dialog.winfo_reqwidth()))
        y = max(top, min(self.root.winfo_y(), bottom - dialog.winfo_reqheight() - 40))
        dialog.geometry(f"+{x}+{y}")

    def show_sensor_guide(self):
        meanings = (
            "The bold number is the current reading. The graph runs from 60 seconds ago to now.\n"
            "60s peak is the highest reading in that minute. Avg uses available load samples only.\n"
            "The case graph shows the average RPM of visible SYS rows. Gaps mean missing samples.\n"
            "In full view, hover over a graph to read past values. Click to enlarge or close it.\n"
            "Right-click anywhere on HeatMap for settings.\n"
            "Core: ordinary GPU temperature. Hotspot: hottest measured GPU point.\n"
            "Δ: Hotspot minus Core; a persistent large gap needs checking.\n"
            "Memory temp: video memory temperature. VRAM: capacity used.\n"
            "RAM / VRAM: used/total GiB (1024-based units). RAM comes from Windows.\n"
            "CPU GHz max: highest reported core clock, not average effective clock.\n"
            "GPU %: busiest Windows engine; drv marks fallback driver activity.\n"
            "CPU Fan 1 / Fan 2: CPU and CPU Optional headers. SYS numbers identify motherboard headers, not the connected device.\n"
            "0 RPM is a measured stop; -- is unavailable. Bare % is controller duty readback.\n"
            "~% estimates RPM / reference RPM; it can exceed 100%.\n"
            "Fan percentages: orange >=80%, red >=95% indicate speed, not overheating.\n"
            "FW: motherboard control. ?: ownership unconfirmed. --%: no reliable percentage.\n"
            "Set rated RPM under Cooling. This does not change fan speed.\n"
            "AUTO: case fan control passed its startup check.\n\n"
            "Green: below warning. Yellow: elevated. Red: action threshold.\n"
            "Neutral: activity, historical peaks or sensors without a model-specific limit.\n"
            "Gray / --: unavailable. High GPU/CPU load alone is not an alarm.\n\n"
            "Application thresholds (yellow / red):\n"
        )
        limits = "\n".join(f"{label}: {_METRIC_THRESHOLDS[key][0]} / {_METRIC_THRESHOLDS[key][1]}°C" for key, label in (
            ("cpu_temp", "CPU"), ("gpu_temp", "GPU Core"), ("gpu_hotspot_temp", "Hotspot"), ("gpu_memory_temp", "VRAM temp")
        ))
        limits += "\n" + "\n".join(f"{label}: {_METRIC_THRESHOLDS[key][0]} / {_METRIC_THRESHOLDS[key][1]}%" for key, label in (
            ("ram_pct", "RAM capacity"), ("gpu_vram_pct", "VRAM capacity"), ("disk_used", "Disk capacity")))
        samsung_disk = _disk_temperature_thresholds("Samsung SSD 980 PRO")
        generic_disk = _disk_temperature_thresholds("unknown disk")
        limits += (f"\n980 PRO / 860 EVO: {samsung_disk[0]} / {samsung_disk[1]}°C;"
                   f" other disks: {generic_disk[0]} / {generic_disk[1]}°C.")
        limits += (f"\nHotspot Δ: {GPU_GAP_WARN_DELTA} / {GPU_GAP_CRITICAL_DELTA}°C"
                   f" when Hotspot >={GPU_GAP_MIN_HOTSPOT}°C;"
                   f" alarm after {GPU_GAP_PERSISTENCE_SECONDS} seconds.")
        limits += (f"\nFan stall: previously running, then 0 RPM"
                   f" for {TACH_PERSISTENCE_SECONDS} seconds under heat.")
        self._show_info_notice("HeatMap sensor guide", meanings + limits +
                           "\n\nClick the warning panel to copy full diagnostics. Control sound with Alerts in the settings menu (⚙).")

    def _poll_diagnostics(self):
        if not self.running or not getattr(self, "_diagnostics_running", False):
            return
        try:
            ok, detail = self._diagnostics_results.get_nowait()
        except queue.Empty:
            self.root.after(100, self._poll_diagnostics)
            return
        self._diagnostics_running = False
        self._set_menu_label("diagnostics", "Copy diagnostics")
        if ok:
            try:
                self.root.clipboard_clear()
                self.root.clipboard_append(detail)
                return
            except Exception as e:
                log.warning("Failed to copy diagnostics: %s", e, exc_info=True)
                detail = str(e)
        self._show_error_notice("HeatMap Diagnostics", f"Failed to copy diagnostics:\n{detail}")

    def prepare_pawnio_repair(self):
        if not self.running or getattr(self, "_pawnio_repair_running", False):
            return
        self._pawnio_repair_running = True
        self._set_menu_label("pawnio", "Preparing PawnIO repair...")
        self._pawnio_repair_results = queue.Queue(maxsize=1)

        def worker():
            self._pawnio_repair_results.put(prepare_verified_pawnio_installer())

        try:
            threading.Thread(target=worker, daemon=True).start()
        except RuntimeError as exc:
            self._pawnio_repair_results.put_nowait((False, str(exc)))
        self.root.after(100, self._poll_pawnio_repair)

    def _poll_pawnio_repair(self):
        if not self.running:
            return
        try:
            ok, detail = self._pawnio_repair_results.get_nowait()
        except queue.Empty:
            self.root.after(100, self._poll_pawnio_repair)
            return
        self._finish_pawnio_repair(ok, detail)

    def _finish_pawnio_repair(self, ok, detail):
        self._pawnio_repair_running = False
        if not self.running:
            return
        self._set_menu_label("pawnio", "Prepare verified PawnIO repair...")
        if not ok:
            self._show_error_notice("PawnIO repair", f"Could not prepare PawnIO installer:\n{detail}")
            return
        installer_path = os.path.abspath(detail)
        metadata = _pawnio_installer_metadata()
        hash_note = ""
        if metadata is not None:
            changed = _reverify_pawnio_installer(installer_path, metadata)
            if changed is not None:
                self._show_error_notice("PawnIO repair",
                                    f"Installer changed after verification:\n{changed}\n"
                                    "Re-run Prepare verified PawnIO repair.")
                return
            hash_note = (f"\nExpected SHA-256:\n{metadata.get('sha256')}\n"
                         "If time has passed, re-run Prepare to re-verify before running it.\n")
        try:
            os.startfile(os.path.dirname(installer_path))
        except Exception:
            log.warning("Failed to open PawnIO download folder", exc_info=True)
        self._show_info_notice(
            "PawnIO repair ready",
            "Verified PawnIO installer is ready.\n\n"
            f"{installer_path}\n"
            f"{hash_note}"
            "Close HeatMap, run the installer as administrator, restart Windows, "
            "then run: python setup.py --hardware-smoke",
        )

    def _apply_view(self):
        view = self.compact_view if self.compact_enabled else self.content
        self.canvas.itemconfigure(self._content_window, window=view)
        self.canvas.yview_moveto(0)
        self.view_button.configure(text="Expand" if self.compact_enabled else "Compact")

    def _update_view_menu(self):
        self._set_menu_label("compact", "Compact: " + ("ON" if self.compact_enabled else "OFF"))
        self._set_menu_label("details", "Show details" if self.compact_enabled else
                             "Details: " + ("ON" if self.details_enabled else "OFF"))

    def _apply_details_visibility(self):
        native = getattr(self, "groups", {}).get("THERMAL ZONES")
        if native is not None:
            if self.details_enabled:
                native.pack(fill="x", pady=(0, 5))
            else:
                native.pack_forget()
        if self.details_enabled:
            pack_options = {"fill": "x"}
            if hasattr(self, "disk_frame"):
                pack_options["before"] = self.disk_frame
            self.details_frame.pack(**pack_options)
        else:
            self.details_frame.pack_forget()

    def _service_fan_heartbeats(self):
        """Renew owners only from actual UI progress, never a background timer."""
        stop = getattr(self, '_stop_event', None)
        if not getattr(self, 'running', False) or (stop is not None and stop.is_set()):
            return
        for attribute in ('gpu_fan_worker', 'fan_worker'):
            worker = getattr(self, attribute, None)
            heartbeat = getattr(worker, 'heartbeat', None)
            if heartbeat is not None:
                try:
                    heartbeat()
                except (OSError, ValueError):
                    # One failed owner pipe must not starve the other owner.
                    log.debug('Could not renew %s during UI progress', attribute, exc_info=True)

    def _flush_layout(self):
        # A refresh can contain many slow Tk passes. Progress between them is
        # liveness; a single blocked call still gets no heartbeat for 15 seconds.
        self._service_fan_heartbeats()
        started = time.monotonic()
        self.root.update_idletasks()
        self._service_fan_heartbeats()
        elapsed = time.monotonic() - started
        if elapsed > 3:
            log.warning('UI layout flush took %.1f seconds', elapsed)

    def _fit_content(self):
        if getattr(self, '_ui_refresh_in_progress', False):
            self._request_layout()
            return
        # A manual view change supersedes any partly measured sensor refresh.
        if getattr(self, "_layout_iterator", None) is not None:
            self.root.after_cancel(self._layout_after_id)
            self._layout_after_id = None
            self._layout_iterator.close()
            self._layout_iterator = None
        for _ in self._layout_steps():
            self._flush_layout()

    def _request_layout(self):
        if (not self.running or not hasattr(self, 'canvas')
                or getattr(self, '_layout_iterator', None) is not None):
            return
        self._layout_iterator = self._layout_steps()
        self._layout_after_id = self.root.after(10, self._advance_layout)

    def _advance_layout(self):
        self._layout_after_id = None
        steps = getattr(self, '_layout_iterator', None)
        if steps is None:
            return
        if not self.running:
            steps.close()
            self._layout_iterator = None
            return
        try:
            self._service_fan_heartbeats()
            next(steps)
        except StopIteration:
            self._layout_iterator = None
            # Geometry has settled in the event loop since the final yield.
            self._clamp_saved_position_to_visible_screen(persist=True, fit=False)
        except Exception:
            steps.close()
            self._layout_iterator = None
            log.exception('Deferred UI layout failed; next refresh will retry')
        else:
            # A short timer yields to geometry, edge-hover and owner polling.
            # update_idletasks() can drain an unbounded repaint queue under load.
            self._layout_after_id = self.root.after(10, self._advance_layout)

    def _fit_reading_rows(self, width):
        self.activity.fit_width(width)
        available = width - 10
        for row in self._reading_rows:
            if row not in self._wrapped_rows and row.winfo_reqwidth() <= available:
                continue
            # Only wrap rows that actually exceed the available group width.
            label, *values = row.pack_slaves()
            sizes = []
            for value in values:
                pad = value.pack_info()["padx"]
                sizes.append(value.winfo_reqwidth() + (sum(pad) if isinstance(pad, tuple) else 2 * pad))
            remaining = sum(sizes)
            natural = remaining + label.winfo_reqwidth()
            wrap = natural > available
            if wrap != (row in self._wrapped_rows):
                label.pack_configure(side="top" if wrap else "left", anchor="w")
            if wrap:
                self._wrapped_rows[row] = natural + 10
            else:
                self._wrapped_rows.pop(row, None)
            for value, size in zip(values, sizes):
                side = "top" if remaining > available else "right"
                if value.pack_info()["side"] != side:
                    value.pack_configure(side=side, anchor="e")
                remaining -= size

    def _layout_steps(self):
        """Keep the header and health panel visible when metrics exceed the work area."""
        if not hasattr(self, "canvas"):
            return
        # Tk retains an empty frame's last requested size after its disk rows
        # are destroyed. Reset the empty request while preserving pack order
        # with Details, so sensor failures reclaim the old drive-row space.
        if not self.disk_frame.pack_slaves():
            self.disk_frame.configure(width=1, height=1)
        if (hasattr(self, "health_label") and self.health_label.winfo_manager()
                and self.status_label.winfo_manager()):
            self.status_label.pack_configure(before=self.health_label)
        # An empty Tk Frame retains its last requested height; unmap the frame
        # too, otherwise a dismissed warning leaves a blank strip below the rows.
        if self.footer.pack_slaves():
            self.footer.pack(fill="x", padx=6, pady=(0, 4))
        else:
            self.footer.pack_forget()
        yield
        areas = _get_monitor_areas()
        area = _placement_monitor(
            self.config.get("x", 50), self.config.get("y", 50),
            self.root.winfo_width(), self.root.winfo_height(), areas)
        if area is None:
            return
        _monitor, work = area
        work_width, work_height = work[2] - work[0], work[3] - work[1]
        content = self.compact_view if self.compact_enabled else self.content
        detail_values = [] if self.compact_enabled or not self.details_enabled else [
            (key, value) for key, value in self.rows.items() if key.startswith("detail_")]
        for key, value in detail_values:
            _wrap_detail_value(key, value, 260)
        yield
        preferred_width = max(240, content.preferred_width() if self.compact_enabled else content.winfo_reqwidth())
        if not self.compact_enabled:
            preferred_width = max(preferred_width, self.activity.preferred_width(), *self._wrapped_rows.values())
        # Text updates can reach nested Frame requested widths a geometry pass
        # later. Reserve numeric columns from their actual font measurements so
        # a long model and high DPI cannot clip capacity during that interval.
        for key in (() if self.compact_enabled else self.disk_labels):
            values = [self.rows.get(key + suffix) for suffix in ("", "_usage")]
            values = [value for value in values if isinstance(value, tk.Label) and value.winfo_manager()]
            if values:
                font = tkfont.Font(root=values[0], font=values[0].cget("font"))
                reserved = font.measure(" C: …") + 20
                for value in values:
                    metric_font = tkfont.Font(root=value, font=value.cget("font"))
                    reserved += metric_font.measure(value.cget("text")) + 8
                preferred_width = max(preferred_width, reserved)
        for label in (() if self.compact_enabled else self.summary_labels.values()):
            if not isinstance(label, tk.Label):
                continue
            visible = [child for child in label.master.winfo_children() if child.winfo_manager()]
            required = sum(tkfont.Font(root=child, font=child.cget("font")).measure(child.cget("text")) + 10
                           for child in visible if isinstance(child, tk.Label))
            preferred_width = max(preferred_width, required + 10)
        if hasattr(self, "health_label"):
            self.health_label.configure(wraplength=max(100, min(preferred_width, work_width - 24)))
        yield
        footer_height = self.footer.winfo_reqheight() if self.footer.winfo_manager() else 0
        available = max(40, work_height - self.header.winfo_reqheight() - footer_height - 12)
        # Wrapping can introduce overflow; the scrollbar then reduces row width.
        # Reserve that gutter on the second pass before measuring final height.
        overflow = content.winfo_reqheight() > available
        for _ in range(2):
            gutter = self.scrollbar.winfo_reqwidth() if overflow else 0
            width = max(100, min(preferred_width, work_width - 12 - gutter))
            if self.compact_enabled:
                self.compact_view.fit_width(width)
            else:
                self._fit_reading_rows(width)
            for key, value in detail_values:
                label_width = sum(child.winfo_reqwidth() for child in value.master.winfo_children() if child is not value)
                wrap = max(20, min(260, width - label_width - 20))
                if int(value.cget("wraplength")) != wrap:
                    _wrap_detail_value(key, value, wrap)
            self.canvas.itemconfigure(self._content_window, width=width)
            yield
            height = content.winfo_reqheight()
            overflow = height > available
        if overflow:
            self.scrollbar.pack(side="right", fill="y")
        else:
            self.scrollbar.pack_forget()
            self.canvas.yview_moveto(0)
        self.canvas.configure(width=width, height=min(height, available), scrollregion=(0, 0, width, height))
        self._content_overflow = overflow
        yield
        size = (self.root.winfo_reqwidth(), self.root.winfo_reqheight())
        self._content_layout_size = size

    def _scroll_content(self, event):
        if getattr(self, "_content_overflow", False) and event.delta:
            units = max(1, abs(event.delta) // 120)
            self.canvas.yview_scroll(-units if event.delta > 0 else units, "units")
            return "break"

    def _get_hwnd(self):
        """Get the native Windows HWND for the tkinter root window."""
        cached = getattr(self, '_native_hwnd', None)
        if cached and user32.IsWindow(cached):
            return cached
        self._flush_layout()
        frame_id = self.root.wm_frame()
        if frame_id:
            try:
                hwnd = int(frame_id, 16) if isinstance(frame_id, str) else int(frame_id)
            except (ValueError, TypeError):
                hwnd = 0
            if hwnd and hwnd != 0:
                self._native_hwnd = hwnd
                return hwnd
        self._native_hwnd = self.root.winfo_id()
        return self._native_hwnd

    def _can_embed_now(self):
        return (
            self.running
            and not self.topmost
            and not self.peek_visible
            and not getattr(self, "_drag_active", False)
        )

    def _cancel_scheduled_embed(self):
        self._window_transition_generation += 1
        after_id = self._embed_after_id
        self._embed_after_id = None
        if after_id is not None:
            try:
                self.root.after_cancel(after_id)
            except Exception:
                log.debug("Failed to cancel scheduled desktop embed", exc_info=True)

    def _set_window_layer(self, raised):
        """Change only z-order; the desktop widget keeps one permanent HWND."""
        hwnd = self._get_hwnd()
        flags = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
        if raised:
            menus = _native_menu_windows() if getattr(self, "_menu_open", False) else []
            if not user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, flags):
                return False
            # Native Tk menus are not owned dialogs: raising the root can cover
            # them. Restore the existing submenu order above their anchor.
            for menu in reversed(menus):
                user32.SetWindowPos(menu, HWND_TOPMOST, 0, 0, 0, 0, flags)
            return True
        if user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOPMOST:
            if not user32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, flags):
                return False
        if _position_above_desktop(hwnd):
            return True
        return bool(user32.SetWindowPos(hwnd, HWND_BOTTOM, 0, 0, 0, 0, flags))

    def _embed_into_desktop(self, expected_generation=None):
        """Place the independent window above wallpaper, below application windows."""
        if (
            expected_generation is not None
            and expected_generation != self._window_transition_generation
        ):
            return
        self._embed_after_id = None
        if not self._can_embed_now():
            return
        hwnd = self._get_hwnd()
        set_tool_window(hwnd)
        self._desktop_fallback_ready = self._set_window_layer(False)
        self.root.wm_attributes("-alpha", 0.88)
        self._flush_layout()
        self._desktop_fallback_ready = self._set_window_layer(False)
        _show_without_reordering(hwnd)

    def _schedule_embed(self, delay=50):
        """Schedule a generation-guarded embed; stale callbacks become no-ops."""
        self._cancel_scheduled_embed()
        generation = self._window_transition_generation
        self._embed_after_id = self.root.after(
            delay,
            lambda: self._embed_into_desktop(generation),
        )

    def _make_row(self, key, label_text, parent=None, label_fg=None):
        parent = parent or self.content
        if label_fg is None:
            label_fg = parent.cget("fg") if isinstance(parent, tk.LabelFrame) else "#cbd5e1"
        row = tk.Frame(parent, bg="#1a1a2e")
        row.pack(fill="x", pady=1)
        if not key.startswith("detail_"):
            self._reading_rows.append(row)
        tk.Label(
            row, text=label_text, font=("Segoe UI", 9),
            fg=label_fg, bg="#1a1a2e", width=max(6, len(label_text) + 1), anchor="w"
        ).pack(side="left")
        if key in ("gpu_fan", "cpu_fan", "cpu_optional_fan") or key.startswith("case_fan_"):
            if not hasattr(self, "fan_percent_labels"):
                self.fan_percent_labels = {}
            percent = tk.Label(row, text="", font=("Segoe UI", 9), bg="#1a1a2e", fg="#888888", anchor="e")
            percent.pack(side="right")
            self.fan_percent_labels[key] = percent
        val_lbl = tk.Label(
            row, text="--", font=("Segoe UI", 9),
            fg="#888888", bg="#1a1a2e", anchor="e",
            wraplength=260 if key.startswith("detail_") else 0, justify="right",
        )
        val_lbl.pack(side="right")
        self.rows[key] = val_lbl

    def _set_fan_reading(self, key, rpm, control_pct, reference=None, stalled=False, firmware=False, *, owner=None):
        marker = ("FW" if firmware else "") if owner is None else owner
        self.rows[key].config(text=_format_rpm(rpm) + (f" · {marker}" if marker else ""),
                                 fg="#f87171" if stalled else "#4ade80" if rpm else "#888888")
        percent, estimated = _fan_percent(rpm, control_pct, reference)
        self.fan_percent_labels[key].config(
            text=" · " + (f"{'~' if estimated else ''}{round(percent)}%" if percent is not None else "--%"),
            fg=_fan_percent_color(round(percent) if percent is not None else None))

    def _make_disk_row(self, key, disk_name, parent):
        """Create a disk row: orange bold name left, temp middle-right, usage% far-right."""
        row = tk.Frame(parent, bg="#1a1a2e")
        row.pack(fill="x", pady=1)
        # Left: disk name (orange, bold)
        # Far-right: usage % (colored)
        usage_lbl = tk.Label(
            row, text="", font=("Segoe UI", 10),
            fg="#888888", bg="#1a1a2e", anchor="e"
        )
        usage_lbl.pack(side="right")
        # Middle-right: temperature (colored)
        temp_lbl = tk.Label(
            row, text="--", font=("Segoe UI", 10),
            fg="#888888", bg="#1a1a2e", anchor="e"
        )
        temp_lbl.pack(side="right", padx=(0, 4))
        # Reserve the numeric columns first. The model receives only remaining
        # width and cannot increase the overlay width or push capacity offscreen.
        name_label = tk.Label(row, text=f" {disk_name}", width=1,
                              font=("Segoe UI", 10, "bold"), fg=self.DISK_CLR,
                              bg="#1a1a2e", anchor="w", justify="left")
        name_label.pack(side="left", fill="x", expand=True)
        full_name = " " + disk_name
        font = tkfont.Font(root=name_label, font=name_label.cget("font"))
        def fit_name(_event=None):
            available = max(0, name_label.winfo_width() - 4)
            shortened = full_name
            if font.measure(shortened) > available:
                low, high = 0, len(shortened)
                while low < high:
                    mid = (low + high + 1) // 2
                    if font.measure(full_name[:mid] + "…") <= available:
                        low = mid
                    else:
                        high = mid - 1
                shortened = full_name[:low] + "…" if low else ""
            if name_label.cget("text") != shortened:
                name_label.config(text=shortened)
        name_label.bind("<Configure>", fit_name)
        self.rows[key] = temp_lbl
        self.rows[key + "_usage"] = usage_lbl

    def _poll_screen_change(self):
        """React to monitor topology/work-area changes, including equal bounding boxes."""
        if not self.running:
            return
        monitor_areas = _get_monitor_areas()
        if monitor_areas != self._monitor_areas:
            self._drag_active = False
            self._desktop_fallback_ready = False
            self._monitor_areas = monitor_areas
            self._cursor_was_at_peek_edge = False
            if self.peek_visible:
                self._restore_desktop_mode()
            self._clamp_saved_position_to_visible_screen(persist=True)
        if self._can_embed_now():
            if (not getattr(self, "_desktop_fallback_ready", False)
                    and self._embed_after_id is None):
                self._schedule_embed(50)
        self.root.after(5000, self._poll_screen_change)

    def _schedule_peek_poll(self):
        after_id = getattr(self, "_peek_poll_after_id", None)
        if after_id is not None:
            self.root.after_cancel(after_id)
        self._peek_poll_after_id = None
        if self.running and self.peek_enabled and not self.topmost:
            self._peek_poll_after_id = self.root.after(100, self._poll_peek_edge)

    def _poll_desktop_visibility(self):
        """Recover Show Desktop independently of the optional edge polling."""
        if not self.running:
            return
        try:
            if getattr(self, "_drag_active", False):
                # Capture can be lost to a shell transition before Tk receives
                # ButtonRelease. Do not leave drag/Peek suspended indefinitely.
                if user32.GetAsyncKeyState(0x01) & 0x8000:
                    return
                self.end_drag(None)
            if getattr(self, "_embed_after_id", None) is not None:
                return
            hwnd = self._get_hwnd()
            if user32.IsIconic(hwnd) or not user32.IsWindowVisible(hwnd):
                user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
            raised = self.topmost or self.peek_visible
            if (not raised or not user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOPMOST
                    or _foreign_topmost_above(hwnd)):
                self._set_window_layer(raised)
        except tk.TclError:
            log.debug("Desktop visibility changed during window transition", exc_info=True)
        finally:
            if self.running:
                self.root.after(250, self._poll_desktop_visibility)

    def _poll_peek_edge(self):
        self._peek_poll_after_id = None
        if not self.running or not self.peek_enabled or self.topmost:
            return
        point = POINT()
        edge_monitor = None
        if user32.GetCursorPos(ctypes.byref(point)):
            edge_monitor = _exposed_right_edge_monitor(
                point.x, point.y, self._monitor_areas
            )
        at_edge = edge_monitor is not None
        if (
            at_edge
            and not self._cursor_was_at_peek_edge
            and self.peek_enabled
            and not self.topmost
            and not self.peek_visible
            and not getattr(self, "_drag_active", False)
            and not self._is_taskbar_at_cursor()
        ):
            self._peek_show(edge_monitor)
            if not self.peek_visible:
                self._cursor_was_at_peek_edge = False
                self._schedule_peek_poll()
                return
        self._cursor_was_at_peek_edge = at_edge
        self._schedule_peek_poll()

    def _is_taskbar_at_cursor(self):
        """Exclude the real taskbar, including its auto-hide/Show Desktop strip."""
        point = POINT()
        if not user32.GetCursorPos(ctypes.byref(point)):
            return True
        return _window_has_class(user32.WindowFromPoint(point), {"Shell_TrayWnd", "Shell_SecondaryTrayWnd"})

    def _restore_desktop_mode(self, delay=50):
        """Lower the same visible window; no relocation or desktop parenting."""
        if not self._set_window_layer(False):
            return False
        self._cancel_scheduled_embed()
        self._drag_active = False
        self._cursor_was_at_peek_edge = False
        self.peek_visible = False
        self._peek_monitor_area = None
        return True

    def _peek_show(self, monitor_area=None):
        """Temporarily raise the desktop widget at its existing coordinates."""
        if (not self.running or not self.peek_enabled or self.peek_visible
                or self.topmost or getattr(self, "_drag_active", False)):
            return
        if not getattr(self, "_desktop_fallback_ready", True):
            return
        if self._is_taskbar_at_cursor():
            return
        if monitor_area is None:
            point = POINT()
            if user32.GetCursorPos(ctypes.byref(point)):
                monitor_area = _exposed_right_edge_monitor(point.x, point.y, self._monitor_areas)
        if monitor_area is None:
            return
        self._cancel_scheduled_embed()
        if not self._set_window_layer(True):
            log.warning("Could not raise the desktop widget")
            return
        self._peek_monitor_area = monitor_area
        self.peek_visible = True
        generation = self._window_transition_generation
        self.root.after(200, lambda: self._peek_check_mouse(generation))

    def _peek_check_mouse(self, expected_generation=None):
        """Lower when the cursor leaves the widget and its active edge trigger."""
        if expected_generation is None:
            expected_generation = self._window_transition_generation
        if expected_generation != self._window_transition_generation:
            return
        if not self.running or not self.peek_visible:
            return

        def retry():
            self.root.after(200, lambda: self._peek_check_mouse(expected_generation))

        if getattr(self, "_drag_active", False):
            retry()
            return

        pt = POINT()
        if not user32.GetCursorPos(ctypes.byref(pt)):
            retry()
            return
        mx, my = pt.x, pt.y

        # Check if mouse is over the overlay
        try:
            ox = self.root.winfo_rootx()
            oy = self.root.winfo_rooty()
            ow = self.root.winfo_width()
            oh = self.root.winfo_height()
        except tk.TclError:
            # Window in transition (shell change, destroy): re-poll instead of
            # stranding the widget raised with no further checks scheduled.
            log.debug("Peek geometry unavailable during window transition", exc_info=True)
            retry()
            return
        over_overlay = ox <= mx <= ox + ow and oy <= my <= oy + oh

        edge_monitor = _exposed_right_edge_monitor(mx, my, self._monitor_areas, width=10)
        over_trigger = edge_monitor is not None and edge_monitor == self._peek_monitor_area

        try:
            over_settings = self._pointer_over_settings(mx, my)
        except tk.TclError:
            retry()
            return
        if over_overlay or over_trigger or over_settings:
            retry()
        else:
            self._peek_hide()

    def _peek_hide(self):
        """Return to the desktop layer while remaining mapped in the same place."""
        if not self.running or not self.peek_visible:
            return
        self._close_peek_settings()
        if not self._restore_desktop_mode():
            generation = self._window_transition_generation
            self.root.after(200, lambda: self._peek_check_mouse(generation))

    def _settings_windows(self, parent=None):
        """Include nested modal dialogs, but leave ordinary overlay widgets alone."""
        parent = self.root if parent is None else parent
        children = getattr(parent, "winfo_children", lambda: ())()
        windows = []
        for child in children:
            if isinstance(child, tk.Toplevel):
                windows.append(child)
                windows.extend(self._settings_windows(child))
        return windows

    def _pointer_over_settings(self, x, y):
        # Windows Tk menus run a native modal loop: winfo_ismapped/geometry
        # report an unmapped 1x1 Tk placeholder even while the menu is visible.
        if getattr(self, "_menu_open", False):
            hwnd = user32.WindowFromPoint(POINT(x, y))
            pid = ctypes.wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == os.getpid() and _window_has_class(hwnd, {"#32768"}):
                return True
        for window in self._settings_windows():
            if window.winfo_ismapped():
                bounds = ctypes.wintypes.RECT()
                if not user32.GetWindowRect(int(window.wm_frame(), 16), ctypes.byref(bounds)):
                    raise tk.TclError("Settings window bounds unavailable")
                if bounds.left <= x < bounds.right and bounds.top <= y < bounds.bottom:
                    return True
        return False

    def _close_peek_settings(self):
        if getattr(self, "_menu_open", False):
            user32.EndMenu()
        for window in reversed(self._settings_windows()):
            if window.winfo_exists():
                # Use the dialog's Cancel/Close path to release grabs and timers.
                close = window.protocol("WM_DELETE_WINDOW")
                if close:
                    window.tk.call(close)
                else:
                    window.destroy()

    def toggle_peek(self):
        self.peek_enabled = not self.peek_enabled
        self.config["peek_enabled"] = self.peek_enabled
        self._cursor_was_at_peek_edge = False
        if not self.peek_enabled and self.peek_visible:
            self._restore_desktop_mode()
        self._save_config()
        self._set_menu_label("peek",
            "Raise on edge: ON" if self.peek_enabled else "Raise on edge: OFF"
        )
        self._schedule_peek_poll()

    def toggle_topmost(self):
        target_topmost = not self.topmost
        if not self._set_window_layer(target_topmost):
            self._show_error_notice("HeatMap window", "Could not change the window layer. Please try again.")
            return
        self._cancel_scheduled_embed()
        self.topmost = target_topmost
        self.peek_visible = False
        self._peek_monitor_area = None
        self._set_menu_label("topmost", "Always on top: ON" if self.topmost else "Always on top: OFF")
        self._cursor_was_at_peek_edge = False
        self._schedule_peek_poll()

    def start_autostart_check(self, *, read_only=False):
        """Run Scheduler inspection/migration without blocking window creation."""
        thread = getattr(self, "_autostart_thread", None)
        if (not self.running or (thread is not None
                and (getattr(self, "_autostart_pending", False) or thread.is_alive()))):
            return
        self._autostart_pending = True
        if not read_only:
            self._autostart_warning = ""
            self._set_menu_label("autostart", "Autostart: Checking...")
        self._autostart_results = queue.Queue(maxsize=1)
        stop_event, results = self._stop_event, self._autostart_results

        def worker():
            # Once migration starts, complete its fail-closed transaction even if
            # the window closes. The worker never touches Tk or shared UI state.
            try:
                if stop_event.is_set():
                    return
                result = (reconcile_autostart_security(read_only=True) if read_only else
                          reconcile_autostart_security() if _is_admin() else
                          AutostartReconcileResult(False, True, "Read-only autostart check", is_autostart_enabled()))
            except Exception as exc:
                log.exception("Autostart background check failed")
                result = AutostartReconcileResult(False, False, str(exc), None)
            results.put(result)

        # A daemon thread could be killed between disabling and recreating a task.
        self._autostart_thread = threading.Thread(target=worker, name="HeatMap-autostart", daemon=False)
        try:
            self._autostart_thread.start()
        except RuntimeError as exc:
            self._autostart_results.put(AutostartReconcileResult(False, False, str(exc), None))
        self._poll_autostart_check()

    def _poll_autostart_check(self):
        if not self.running or not self._autostart_pending:
            return
        try:
            result = self._autostart_results.get_nowait()
        except queue.Empty:
            self.root.after(100, self._poll_autostart_check)
            return
        self._autostart_pending = False
        self._autostart_warning = "" if result.ok else f"Autostart: {result.message}"
        manual = getattr(self, '_autostart_action', None) == 'toggle'
        self._autostart_action = None
        if not result.ok:
            if manual:
                log.warning('Autostart toggle failed: %s', result.message)
            else:
                log.error("%s", _format_autostart_reconcile_error(result.changed, result.message))
        self._set_menu_label("autostart", "Autostart: ERROR" if not result.ok or result.enabled is None else
                            ("Autostart: ON" if getattr(self, "_windows_only", False) is True else "Autostart: ON (UAC)") if result.enabled else "Autostart: OFF")
        if not result.ok and (manual or not result.changed):
            self.root.after(60000, self._retry_autostart_check)

    def _retry_autostart_check(self):
        if self.running and getattr(self, "_autostart_warning", ""):
            # Reinspect only; never repeat task migration or silently change preferences.
            self.start_autostart_check(read_only=True)

    def toggle_autostart(self):
        if not self.running or getattr(self, "_autostart_pending", False):
            return
        self._autostart_pending = True
        self._autostart_action = 'toggle'
        self._set_menu_label('autostart', 'Autostart: Updating...')
        self._autostart_results = queue.Queue(maxsize=1)
        stop_event, results = self._stop_event, self._autostart_results

        def worker():
            # Scheduler calls can each wait 20 seconds. Keep Tk and its fan
            # heartbeat live; finish a started task transaction even on exit.
            attempted = False
            try:
                if stop_event.is_set():
                    return
                target = not is_autostart_enabled()
                attempted = True
                ok, message = enable_autostart() if target else disable_autostart()
                enabled = is_autostart_enabled() if ok else None
                if ok and enabled != target:
                    ok, message = False, 'Autostart change not confirmed by Task Scheduler'
                result = AutostartReconcileResult(attempted, ok, message, enabled)
            except Exception as exc:
                log.exception('Autostart background toggle failed')
                result = AutostartReconcileResult(attempted, False, str(exc), None)
            results.put(result)

        self._autostart_thread = threading.Thread(target=worker, name='HeatMap-autostart', daemon=False)
        try:
            self._autostart_thread.start()
        except RuntimeError as exc:
            self._autostart_results.put(AutostartReconcileResult(False, False, str(exc), None))
        self._poll_autostart_check()

    def toggle_alerts(self):
        self.alerts_enabled = not self.alerts_enabled
        self.config["alerts_enabled"] = self.alerts_enabled
        self._save_config()
        self._set_menu_label("alerts",
            "Alerts: ON" if self.alerts_enabled else "Alerts: OFF"
        )

    def toggle_compact(self):
        self.compact_enabled = not self.compact_enabled
        self.config["compact_enabled"] = self.compact_enabled
        if self.compact_enabled:
            self.compact_view.render(self.rows, time.monotonic())
        else:
            self.activity.render(time.monotonic())
        self._apply_view()
        self._update_view_menu()
        self._clamp_saved_position_to_visible_screen()
        self._save_config()

    def toggle_details(self):
        self.details_enabled = not self.details_enabled or getattr(self, "compact_enabled", False)
        self.config["details_enabled"] = self.details_enabled
        self._apply_details_visibility()
        if getattr(self, "compact_enabled", False):
            self.toggle_compact()
            return
        self._set_menu_label("details", "Details: " + ("ON" if self.details_enabled else "OFF"))
        self._clamp_saved_position_to_visible_screen()
        self._save_config()

    def toggle_gpu_fans(self):
        if getattr(self, "_windows_only", False) is True:
            self._show_info_notice("Cooling", "Fan control is managed by this computer's firmware on ARM64.")
            return
        enabled = not self.config.get("gpu_fans_enabled", False)
        if enabled:
            with self.lock:
                reason = ("GPU fans: Another monitoring tool leaves control with the driver"
                          if self._fan_control_paused("gpu_fan_worker") else
                          getattr(self, "_hardware_pause_reason", None))
                process = self.gpu_fan_worker.process
                if not reason and process is not None and process.poll() is None and process.stdin.closed:
                    reason = "GPU fans: waiting for saved curve restoration"
                if not reason:
                    getattr(self, "_fan_recovery", {}).pop("gpu_fan_worker", None)
                    self.gpu_fan_worker.start(accept_external=True)
            if reason:
                self._set_health_panel([reason], 2)
                return
        else:
            with self.lock:
                getattr(self, "_fan_pause_stops", {}).pop("gpu_fan_worker", None)
                getattr(self, "_fan_deferred_starts", set()).discard("gpu_fan_worker")
                self.gpu_fan_worker.stop()
        self.config["gpu_fans_enabled"] = enabled
        self._save_config()
        self._set_menu_label("gpu_fans", "Automatic GPU fans: " + ("ON" if enabled else "OFF"))

    def toggle_case_fans(self):
        if getattr(self, "_windows_only", False) is True:
            self._show_info_notice("Cooling", "Fan control is managed by this computer's firmware on ARM64.")
            return
        enabled = not self.config.get("case_fans_enabled", False)
        if enabled:
            # Serialize starting with the sensor owner's pause latch. Otherwise
            # a menu action can start a new child just after that owner stopped it.
            with self.lock:
                reason = getattr(self, "_hardware_pause_reason", None)
                if not reason and self._fan_control_paused("fan_worker"):
                    reason = "Case fans: Another monitoring tool leaves control with firmware"
                supported = (_supported_case_fan_board(True) if self.config.get("case_fans_b850_enabled")
                             else _supported_case_fan_board())
                if not reason and supported is not True:
                    reason = "Case fans: this profile requires its commissioned motherboard"
                severity = 2
                if not reason:
                    process = self.fan_worker.process
                    if process is not None and process.poll() is None and process.stdin.closed:
                        reason, severity = "Case fans: waiting for firmware restore", 1
                    else:
                        getattr(self, "_fan_recovery", {}).pop("fan_worker", None)
                        self.fan_worker.start()
            if reason:
                self._set_health_panel([reason], severity)
                return
        else:
            with self.lock:
                getattr(self, "_fan_pause_stops", {}).pop("fan_worker", None)
                getattr(self, "_fan_deferred_starts", set()).discard("fan_worker")
                self.fan_worker.stop()
        self.config["case_fans_enabled"] = enabled
        self._save_config()
        self._set_menu_label("case_fans", "Automatic case fans: " + ("ON" if enabled else "OFF"))

    def _update_thermal_advice(self, data):
        if not hasattr(self, "advisor"):
            self.advisor = ThermalAdvisor()
        self.thermal_findings = self.advisor.evaluate(
            data, time.monotonic(), _METRIC_THRESHOLDS, _disk_temperature_thresholds
        )
        status = getattr(self, "_case_fan_status", {"state": "off"})
        messages = [item.text for item in self.thermal_findings]
        messages.extend(data.get("storage_errors", []))
        severity = max((item.severity for item in self.thermal_findings), default=0)
        if data.get("storage_errors"):
            severity = max(severity, 1)
        missing = [label for key, label in (("cpu_temp", "CPU"), ("gpu_core_temp", "GPU Core"))
                   if data.get(key) is None]
        if self.config.get("case_fans_enabled", False):
            reported = {item.key for item in self.thermal_findings}
            missing.extend(label for key, label in (("gpu_hotspot_temp", "GPU Hotspot"), ("gpu_memory_temp", "VRAM temp"))
                           if data.get(key) is None and "missing:" + key not in reported)
        if getattr(self, "_windows_only", False) is True:
            if missing:
                messages.append("Temperature unavailable: " + ", ".join(missing))
                severity = max(severity, 1)
            if not data.get("thermal_zones"):
                messages.append("Thermal zone readings unavailable")
                severity = max(severity, 1)
            if data.get("native_telemetry_error"):
                messages.append("Windows telemetry: " + data["native_telemetry_error"])
                severity = max(severity, 1)
        elif missing:
            messages.append("Unavailable: " + ", ".join(missing))
            severity = max(severity, 1)
        pauses = {}
        for label, setting, current in (("Case", "case_fans_enabled", status),
                                        ("GPU", "gpu_fans_enabled", getattr(self, "_gpu_fan_status", {}))):
            if self.config.get(setting) and current.get("pause_message"):
                pauses.setdefault(current["pause_message"], []).append(label)
        for note, names in pauses.items():
            messages.append(f"{' and '.join(names)} fans paused. {note}")
            severity = max(severity, 1)
        if (not status.get("pause_message") and self._fan_control_paused("fan_worker")
                and self.config.get("case_fans_enabled", False)):
            messages.append("Other monitor running: automatic case fan control paused")
            severity = max(severity, 1)
        if status.get("state") == "error":
            messages.insert(0, _case_fan_advice(status))
            severity = 2
        self._set_health_panel(messages, severity)

    def _set_health_panel(self, messages, severity):
        messages = list(messages)
        startup_warning = getattr(self, "_autostart_warning", None)
        if startup_warning and startup_warning not in messages:
            messages.append(startup_warning)
            severity = max(severity, 1)
        gpu_status = getattr(self, "_gpu_fan_status", {})
        if gpu_status.get("state") == "error":
            message = "GPU fans: " + gpu_status.get("display_reason", gpu_status.get("reason", "control unavailable"))
            messages = [message] + [item for item in messages if item != message]
            severity = 2
        for name, status in (("Case fans", getattr(self, "_case_fan_status", {})),
                             ("GPU fans", gpu_status)):
            if (status.get("state") == "checking" and status.get("phase") == "waiting"
                    and (status.get("recovery_pending") or status.get("control_attempted"))):
                context = "Recovery pending. " if status.get("recovery_pending") else ""
                message = f"{name}: waiting for sensors. {context}" + status.get("reason", "")
                if message not in messages:
                    messages.append(message)
                severity = max(severity, 1)
        self.health_messages = messages
        if hasattr(self, "health_label"):
            self.health_label.config(
                text=_health_summary(messages),
                fg=("#4ade80", "#facc15", "#f87171")[severity],
            )
            if messages:
                self.health_label.pack(fill="x", pady=(3, 2))
            else:
                self.health_label.pack_forget()

    def reset_peaks(self):
        self.peaks = _empty_peak_data()
        for key in ("detail_peak_temps", "detail_peak_usage"):
            if key in self.rows:
                self.rows[key].config(text="--", fg="#888888")

    def _check_alerts(self, data):
        """Play a warning beep if any value exceeds critical thresholds."""
        if not self.alerts_enabled:
            return
        now = time.monotonic()
        if self._last_alert_time is not None and now - self._last_alert_time < self._ALERT_COOLDOWN:
            return

        alerts = []
        for key, label, minimum, maximum in (
            ("cpu_temp", "CPU", 1, 150), ("gpu_temp", "GPU Core", 1, 150),
            ("gpu_hotspot_temp", "GPU Hotspot", 1, 150),
            ("gpu_memory_temp", "GPU Memory", 1, 150),
            ("ram_pct", "RAM", 0, 100),
            ("gpu_vram_pct", "VRAM", 0, 100),
        ):
            value = finite(data.get(key), minimum, maximum)
            if value is not None and value >= _METRIC_THRESHOLDS[key][1]:
                unit = "%" if key in ("ram_pct", "gpu_vram_pct") else "°C"
                alerts.append(f"{label} {value}{unit}")

        for disk in data.get("disks", []):
            dtemp = finite(disk.get("temp"), 1, 150)
            if dtemp is not None and dtemp >= _disk_temperature_thresholds(disk["name"])[1]:
                alerts.append(f"{disk['name']} {dtemp}°C")
        for volume in data.get("volumes", []):
            used = finite(volume.get("used_pct"), 0, 100)
            if used is not None and used >= _METRIC_THRESHOLDS["disk_used"][1]:
                alerts.append(f"Volume {volume['name']} {used:.1f}%")

        if any(item.severity == 2 for item in getattr(self, "thermal_findings", [])):
            alerts.append("Thermal health warning")
        if getattr(self, "_case_fan_status", {}).get("state") == "error":
            alerts.append("Case fan controller error")
        if getattr(self, "_gpu_fan_status", {}).get("state") == "error":
            alerts.append("GPU fan controller error")

        if alerts:
            self._last_alert_time = now
            # Beep in a thread to avoid blocking UI
            def _alert_beep():
                try:
                    if not self.running or not self.alerts_enabled:
                        return
                    log.info("Audible alert: %s", "; ".join(alerts))
                    winsound.Beep(1000, 300)
                    time.sleep(0.15)
                    if self.running and self.alerts_enabled:
                        winsound.Beep(1000, 300)
                except Exception:
                    pass  # No audio device or driver issue
            threading.Thread(target=_alert_beep, daemon=True).start()

    def start_drag(self, event):
        self._drag_active = True
        self._cancel_scheduled_embed()
        self._drag_x = event.x
        self._drag_y = event.y
        self._dragged = False

    def on_drag(self, event):
        if not getattr(self, "_drag_active", False):
            return
        self._dragged = True
        x = self.root.winfo_rootx() + event.x - self._drag_x
        y = self.root.winfo_rooty() + event.y - self._drag_y
        self.root.geometry(f"+{x}+{y}")
        self.config["x"], self.config["y"] = x, y

    def end_drag(self, _event):
        if not getattr(self, "_drag_active", False):
            return
        self._drag_active = False
        if self._dragged:
            x, y = _clamp_overlay_to_monitor_areas(
                self.root.winfo_rootx(), self.root.winfo_rooty(),
                self.root.winfo_width(), self.root.winfo_height(), _get_monitor_areas())
            self.root.geometry(f"+{x}+{y}")
            self.config["x"], self.config["y"] = x, y
            self._save_config()
        self._dragged = False
        self._cancel_scheduled_embed()
        self._cursor_was_at_peek_edge = False
        if self.peek_visible:
            self._peek_check_mouse()
        elif self._can_embed_now():
            self._set_window_layer(False)

    def show_menu(self, event):
        self._menu_open = True
        try:
            self.menu.tk_popup(event.x_root, event.y_root)
        finally:
            self._menu_open = False
            if self.running:
                self.menu.grab_release()

    def _remember_fan_stop(self, attribute):
        """Only a live owner with an open pipe can be stopped by this request."""
        process = getattr(getattr(self, attribute, None), "process", None)
        if (process is not None and process.poll() is None
                and process.stdin is not None and not process.stdin.closed):
            if not hasattr(self, "_fan_pause_stops"):
                self._fan_pause_stops = {}
            self._fan_pause_stops[attribute] = process

    def _check_monitor_access(self, *, starting=False):
        """Apply one process scan to the reader and both owners before reading."""
        if not hasattr(self, "_monitor_access"):
            self._monitor_access = MonitorAccess()
        access = self._monitor_access
        tools = []
        try:
            mode = require_hardware_access("monitor", tools)
        except HardwareAccessConflict as exc:
            # An installer may be present alongside an actual competing owner.
            # Retain that lockout, but never count a failed scan as clear.
            with self.lock:
                self._hardware_pause_reason = "Sensors paused: " + str(exc)
                self._fan_resume_sample_time = None
                access.observe(tools, time.monotonic(), HARDWARE_ACCESS_CLEAR_SECONDS, interrupted=True)
            raise
        if mode == "shared" and not tools:
            tools.append("unknown monitor")  # No evidence for a safe retry.
        with self.lock:
            access.observe(tools, time.monotonic(), HARDWARE_ACCESS_CLEAR_SECONDS)
            shared = access.blocked("monitor")
            gpu = access.blocked("gpu_control")
            b850 = getattr(self, "config", {}).get("case_fans_b850_enabled")
            case = access.blocked("independent_case_control" if b850 else "control")
            reader_changed = shared != getattr(self, "_monitor_coexistence", False)
            old_gpu = getattr(self, "_gpu_monitor_coexistence", False)
            old_case = getattr(self, "_case_monitor_coexistence", False)
            if (gpu, case) != (old_gpu, old_case):
                self._fan_resume_sample_time = None
            self._monitor_coexistence = shared
            self._gpu_monitor_coexistence = gpu
            self._case_monitor_coexistence = case
            stop = not starting and not getattr(self, "_hardware_pause_reason", None) and (
                (gpu and not old_gpu) or (case and not old_case))
            if stop:
                if gpu:
                    self._remember_fan_stop("gpu_fan_worker")
                if case:
                    self._remember_fan_stop("fan_worker")
        if stop:
            self._stop_fan_workers_for_monitor()
        return reader_changed

    def _record_hardware_pause(self, conflict):
        reason = "Sensors paused: " + str(conflict)
        kind = getattr(conflict, "kind", None)
        with self.lock:
            self._hardware_pause_reason = reason
            self._last_hardware_pause = {
                "started_at": time.time(), "kind": kind, "reason": str(conflict),
            }
            self._fan_resume_sample_time = None
            if kind in RECOVERABLE_ACCESS_KINDS:
                for attribute in ("fan_worker", "gpu_fan_worker"):
                    self._remember_fan_stop(attribute)
            else:
                self._fan_pause_stops = {}
        log.warning("Sensors paused (%s): %s", kind or "unclassified", conflict)
        return reason

    def _wait_for_hardware_recovery(self):
        """Require continuous verified access and completed controller handback."""
        clear_since = None
        previous_check = None
        while self.running and not self._stop_event.is_set():
            try:
                self._check_monitor_access()
            except HardwareAccessConflict as exc:
                clear_since = None
                with self.lock:
                    self._hardware_pause_reason = "Sensors paused: " + str(exc)
                if exc.kind not in RECOVERABLE_ACCESS_KINDS:
                    return False
            else:
                now = time.monotonic()
                if clear_since is None or not 0 <= now - previous_check <= 5:
                    clear_since = now
                previous_check = now
                if now - clear_since >= HARDWARE_ACCESS_CLEAR_SECONDS:
                    for attribute in ("fan_worker", "gpu_fan_worker"):
                        worker = getattr(self, attribute, None)
                        process = getattr(worker, "process", None)
                        if process is None:
                            continue
                        # A process exit alone does not prove that firmware or
                        # the driver's original curve was restored.
                        if process.poll() is None or not fan_control_released(worker.poll()):
                            with self.lock:
                                self._hardware_pause_reason = (
                                    "Sensors paused: fan restoration is unconfirmed; "
                                    "check Cooling diagnostics before restarting HeatMap")
                            return False
                    with self.lock:
                        self._hardware_pause_reason = None
                        pause = getattr(self, "_last_hardware_pause", None)
                        if pause is not None:
                            self._last_hardware_pause = dict(pause, resumed_at=time.time())
                    log.info("Hardware access stable; resuming sensor monitoring")
                    return True
            self._stop_event.wait(HARDWARE_ACCESS_POLL_SECONDS)
        return False

    def sensor_loop(self):
        if getattr(self, "_windows_only", False):
            return self.windows_sensor_loop()
        # psutil maintains its CPU baseline per thread.
        psutil.cpu_percent(interval=0)
        computer = self.computer
        consecutive_errors = 0
        consecutive_reinit_hints = 0
        next_init_retry = 0
        next_storage_update = 0
        volume_data = {}
        storage_failed = False
        needs_reinit = computer is None
        first_initialization = computer is None
        try:
            while self.running and not self._stop_event.is_set():
                try:
                    while self.running and not self._stop_event.is_set():
                        if getattr(self, "_startup_hardware_pause", None):
                            initial = self._startup_hardware_pause
                            self._startup_hardware_pause = None
                            raise initial
                        if self._check_monitor_access():
                            needs_reinit = computer is not None
                            next_init_retry = 0
                        with self.lock:
                            snapshot = getattr(self, '_volume_snapshot', None)
                        volume_data = _fresh_volume_data(snapshot, time.monotonic()) or {'volumes': [], 'volume_errors': []}
                        if (computer is None or needs_reinit) and time.monotonic() >= next_init_retry:
                            if computer is not None:
                                log.warning("Reinitializing hardware monitor after incomplete sensor samples or read errors")
                            elif not first_initialization:
                                log.warning("Retrying unavailable hardware monitor initialization")
                            with self.lock:
                                self.computer = None
                            # Close/Open can take seconds. Only this worker owns the handle;
                            # never hold the UI data lock during native hardware operations.
                            if not _close_hardware_monitor(computer):
                                raise HardwareAccessConflict(
                                    "Hardware monitor close failed; restart HeatMap before reopening sensors")
                            computer = None
                            if not self.running or self._stop_event.is_set():
                                break
                            options = ({} if not getattr(self, "_isolated_storage", False)
                                       and getattr(self, "config", {}).get("storage_temperatures_enabled", True)
                                       else {"storage_enabled": False})
                            if self._monitor_coexistence:
                                computer = init_hardware_monitor(coexistence=True, **options)
                            else:
                                try:
                                    computer = init_hardware_monitor(**options)
                                except HardwareAccessConflict:
                                    # A monitor can start between this poll and Open's
                                    # stricter guard. Re-enter the loop for fan handback
                                    # and shared initialization instead of latching off.
                                    self._check_monitor_access()
                                    if self._monitor_coexistence:
                                        continue
                                    raise
                            now = time.monotonic()
                            next_init_retry = now + SENSOR_INIT_RETRY_SECONDS
                            next_storage_update = 0
                            if first_initialization:
                                self._sensor_start_time = now
                                first_initialization = False
                            if not self.running or self._stop_event.is_set():
                                break
                            with self.lock:
                                self.computer = computer
                            needs_reinit = False
                            consecutive_errors = consecutive_reinit_hints = 0
                        try:
                            update_storage = time.monotonic() >= next_storage_update
                            data = read_sensors(computer, update_storage=update_storage)
                            data.update(volume_data)
                            if not getattr(self, "config", {}).get("storage_temperatures_enabled", True):
                                data["storage_temperatures_disabled"] = True
                            elif getattr(self, "_isolated_storage", False):
                                numbers = {volume["disk_number"] for volume in volume_data.get("volumes", [])
                                           if type(volume.get("disk_number")) is int}
                                with self.lock:
                                    storage_snapshot = dict(self._storage_snapshot)
                                    numbers.update(getattr(self, "_storage_numbers", set()))
                                data.update(storage_snapshot_data(storage_snapshot, numbers, time.monotonic()))
                            if update_storage:
                                next_storage_update = time.monotonic() + VOLUME_REFRESH_SECONDS
                                storage_failed = bool(data.get(SENSOR_STORAGE_FAILED_KEY))
                            if storage_failed:
                                # Cached LHM reads are not evidence that a failed native
                                # storage update recovered. Hide stale disks until refresh.
                                data["disks"] = []
                                data[SENSOR_STATUS_KEY] = SENSOR_STATUS_PARTIAL
                                data[SENSOR_REINIT_KEY] = True
                            warmup = (
                                computer is not None
                                and time.monotonic() - self._sensor_start_time < SENSOR_WARMUP_SECONDS
                            )
                            if warmup and data.get(SENSOR_REINIT_KEY):
                                data[SENSOR_STATUS_KEY] = SENSOR_STATUS_WARMING_UP
                            elif computer is not None and not warmup and data.get("cpu_temp") is None:
                                data[SENSOR_STATUS_KEY] = SENSOR_STATUS_CPU_UNAVAILABLE
                            native_sample = (computer is not None and "error" not in data
                                             and not data.get(SENSOR_REINIT_KEY)
                                             and any(finite(data.get(key), 1, 150) is not None for key in
                                                     ("cpu_temp", "gpu_core_temp", "gpu_hotspot_temp", "gpu_memory_temp")))
                            with self.lock:
                                self.sensor_data = data
                                self._sensor_sample_time = time.monotonic()
                                self._fan_resume_sample_time = self._sensor_sample_time if native_sample else None
                            try:
                                self._cache_sensor_diagnostics(computer, data)
                            except Exception as exc:
                                # Diagnostic formatting must not trigger native Close/Open.
                                log.warning("Could not cache sensor diagnostics: %s", exc)
                            consecutive_errors = 0
                            if computer is not None and data.get(SENSOR_REINIT_KEY):
                                consecutive_reinit_hints += 1
                                needs_reinit = consecutive_reinit_hints >= (1 if warmup else 3)
                            else:
                                consecutive_reinit_hints = 0
                                needs_reinit = False
                        except Exception as e:
                            consecutive_errors += 1
                            consecutive_reinit_hints = 0
                            log.error("Sensor read error: %s", e, exc_info=True)
                            with self.lock:
                                self.sensor_data = {"error": str(e), **volume_data}
                                self._sensor_sample_time = time.monotonic()
                                self._fan_resume_sample_time = None
                            needs_reinit = consecutive_errors >= 3
                        self._stop_event.wait(2)
                except HardwareAccessConflict as exc:
                    if exc.kind not in RECOVERABLE_ACCESS_KINDS:
                        raise
                    # One owner closes and reopens its own native handle. Never
                    # spawn a replacement reader while an old call is in flight.
                    reason = self._record_hardware_pause(exc)
                    with self.lock:
                        self._hardware_pause_reason = reason
                        self.sensor_data = {"error": self._hardware_pause_reason}
                        self._sensor_sample_time = time.monotonic()
                        self.computer = None
                    self._stop_fan_workers()
                    closed = _close_hardware_monitor(computer)
                    computer = None
                    if not closed:
                        with self.lock:
                            self._hardware_pause_reason = (
                                "Sensors paused: hardware monitor close failed; restart HeatMap")
                        break
                    if not self._wait_for_hardware_recovery():
                        break
                    needs_reinit = True
                    next_init_retry = 0
                    first_initialization = True
        except HardwareAccessConflict as exc:
            # Unknown conflicts and unconfirmed controller handback remain
            # hard failures. Only typed transient guard failures auto-recover.
            reason = self._record_hardware_pause(exc)
            with self.lock:
                self._hardware_pause_reason = reason
                self.sensor_data = {"error": reason}
                self._sensor_sample_time = time.monotonic()
            self._stop_fan_workers()
        finally:
            # The worker closes its own handle once native calls return.
            _close_hardware_monitor(computer)
            with self.lock:
                self.computer = None

    def windows_sensor_loop(self):
        """OS readings and native PDH; never open CLR, drivers or fan owners."""
        psutil.cpu_percent(interval=0)
        telemetry = None
        retry_at = 0
        try:
            while self.running and not self._stop_event.is_set():
                try:
                    data = _apply_psutil_fallbacks(_empty_sensor_data())
                    data[SENSOR_STATUS_KEY] = SENSOR_STATUS_WINDOWS_ONLY
                    try:
                        if telemetry is None and time.monotonic() >= retry_at:
                            telemetry = WindowsTelemetry()
                        if telemetry is not None:
                            data.update(telemetry.sample())
                    except Exception as exc:
                        data["native_telemetry_error"] = str(exc)
                        log.warning("Windows telemetry unavailable: %s", exc)
                        if telemetry is not None:
                            telemetry.close()
                            telemetry = None
                        retry_at = time.monotonic() + 30
                    with self.lock:
                        volume_snapshot = getattr(self, "_volume_snapshot", None)
                    volumes = _fresh_volume_data(volume_snapshot, time.monotonic()) or {}
                    data["disks"] = _native_volume_disks(volumes.get("volumes", []))
                except Exception as exc:
                    log.warning("Windows monitoring sample failed", exc_info=True)
                    data = {"error": str(exc)}
                with self.lock:
                    self.sensor_data = data
                    self._sensor_sample_time = time.monotonic()
                self._stop_event.wait(2)
        finally:
            if telemetry is not None:
                telemetry.close()

    def volume_loop(self):
        """A blocked filesystem or extent query cannot stall other sensor owners."""
        retry_after = {}
        mapping_retry_after = {}

        def cancelled():
            return self._stop_event.is_set() or not self.running

        def publish(data):
            with self.lock:
                self._volume_snapshot = (time.monotonic(), {
                    'volumes': sorted(data['volumes'], key=lambda volume: volume['name']),
                    'volume_errors': list(data['volume_errors'])})

        def read(mount=None):
            try:
                if mount in mapping_retry_after and time.monotonic() < mapping_retry_after[mount][0]:
                    return probe_volume(mount, cancelled, include_identity=False)
                if getattr(self, "_windows_only", False):
                    return probe_volume(mount, cancelled, include_model=True)
                return probe_volume(mount, cancelled)
            except (OSError, ValueError, RuntimeError) as exc:
                return {'error': 'Volume probe failed: ' + str(exc)[:300]}

        while not cancelled():
            inventory = read()
            if inventory is None or cancelled():
                return
            data = {'volumes': [], 'volume_errors': []}
            if 'error' in inventory:
                data['volume_errors'].append('Cannot enumerate local volumes: ' + inventory['error'])
            else:
                mounts = inventory['mounts']
                retry_after = {mount: entry for mount, entry in retry_after.items() if mount in mounts}
                mapping_retry_after = {mount: entry for mount, entry in mapping_retry_after.items() if mount in mounts}
                with self.lock:
                    previous = getattr(self, '_volume_snapshot', None)
                if previous is not None:
                    names = {mount[:2] for mount in mounts}
                    data['volumes'] = [dict(volume, _sample_time=volume.get('_sample_time', previous[0]))
                                       for volume in previous[1].get('volumes', []) if volume.get('name') in names]
                publish(data)
                # Publish each successful read before a later volume can block.
                for mount in mounts:
                    if cancelled():
                        return
                    retry = retry_after.get(mount)
                    if retry and time.monotonic() < retry[0]:
                        data['volumes'] = [volume for volume in data['volumes'] if volume['name'] != mount[:2]]
                        data['volume_errors'].append(mount[:2] + ' ' + retry[1])
                        publish(data)
                        continue
                    result = read(mount)
                    if result is None or cancelled():
                        return
                    data['volumes'] = [volume for volume in data['volumes'] if volume['name'] != mount[:2]]
                    if 'error' in result:
                        retry_after[mount] = (time.monotonic() + 300, result['error'])
                        data['volume_errors'].append(mount[:2] + ' ' + result['error'])
                    else:
                        retry_after.pop(mount, None)
                        identity_error = result.get('identity_error')
                        if identity_error:
                            mapping_retry_after[mount] = (time.monotonic() + 300, identity_error)
                        elif mount in mapping_retry_after and time.monotonic() >= mapping_retry_after[mount][0]:
                            mapping_retry_after.pop(mount, None)
                        if mount in mapping_retry_after:
                            data['volume_errors'].append(mount[:2] + ' ' + mapping_retry_after[mount][1])
                        data['volumes'].append(dict(result['volume'],
                                                  _sample_time=result.get('sample_time', time.monotonic())))
                    publish(data)
            publish(data)
            self._stop_event.wait(VOLUME_REFRESH_SECONDS)

    def storage_loop(self):
        """Keep slow disk identification independent of the CPU/GPU sensor owner."""
        if getattr(self, "_windows_only", False):
            return
        retry_after = {}
        def stopped():
            return self._stop_event.is_set() or not self.running

        def cancelled():
            return stopped() or bool(getattr(self, "_hardware_pause_reason", None))

        while not stopped():
            if cancelled():
                self._stop_event.wait(HARDWARE_ACCESS_POLL_SECONDS)
                continue
            cycle_started = time.monotonic()
            with self.lock:
                volume_snapshot = getattr(self, "_volume_snapshot", None)
            volumes = _fresh_volume_data(volume_snapshot, time.monotonic()) or {}
            numbers = {volume["disk_number"] for volume in volumes.get("volumes", [])
                       if type(volume.get("disk_number")) is int}
            inventory = physical_disk_numbers()
            with self.lock:
                if inventory is not None:
                    self._storage_numbers = inventory
                numbers.update(getattr(self, "_storage_numbers", set()))
            if not numbers or not self.config.get("storage_temperatures_enabled", True):
                self._stop_event.wait(2)
                continue
            # Mounted volumes come first so a slow unmounted disk cannot delay
            # the first useful temperatures for the visible drive rows.
            mounted = {volume["disk_number"] for volume in volumes.get("volumes", [])
                       if type(volume.get("disk_number")) is int}
            for number in sorted(numbers, key=lambda number: (number not in mounted, number)):
                if cancelled():
                    break
                if time.monotonic() < retry_after.get(number, (0, 0))[0]:
                    continue
                probe_started = time.monotonic()
                try:
                    require_hardware_access("monitor")
                    sample = probe_disk(number, cancelled)
                except HardwareAccessConflict:
                    # Keep this owner alive; the sensor owner controls recovery.
                    break
                except (OSError, ValueError) as exc:
                    sample = {"disk_number": number, "error": str(exc)}
                if sample is None or cancelled():
                    break
                if "error" in sample:
                    # One slow call should not suppress readings for five minutes.
                    # Persistent failures still back off to the existing ceiling.
                    delay = min(300, retry_after[number][1] * 2) if number in retry_after else VOLUME_REFRESH_SECONDS
                    retry_after[number] = (cycle_started + delay, delay)
                    log.warning("Disk %s probe failed after %.1fs (backoff %.0fs): %s",
                                number, time.monotonic() - probe_started, delay, sample["error"])
                else:
                    if number in retry_after:
                        log.info("Disk %s temperature probe recovered", number)
                    retry_after.pop(number, None)
                with self.lock:
                    previous = self._storage_snapshot.get(number)
                    if "error" in sample and previous:
                        sample.setdefault("name", previous[1].get("name", f"Disk {number}"))
                    self._storage_snapshot[number] = (sample.get('sample_time', time.monotonic()), sample)
            with self.lock:
                self._storage_snapshot = {number: entry for number, entry in self._storage_snapshot.items()
                                          if number in numbers}
            retry_after = {number: entry for number, entry in retry_after.items() if number in numbers}
            # Query time is part of the poll period, rather than an extra delay
            # that can expire healthy disks while other devices time out.
            self._stop_event.wait(max(0, VOLUME_REFRESH_SECONDS - (time.monotonic() - cycle_started)))

    def _poll_fan_controller(self, attribute, setting):
        worker = getattr(self, attribute)
        status = worker.poll()
        if not hasattr(self, "_fan_recovery"):
            self._fan_recovery = {}
        recovery = self._fan_recovery.setdefault(attribute, {"attempts": 0})
        with self.lock:
            now = time.monotonic()
            stop = getattr(self, "_stop_event", None)
            access = getattr(self, "_monitor_access", None)
            pause_stops = getattr(self, "_fan_pause_stops", {})
            paused_process = pause_stops.get(attribute)
            deferred = (attribute in getattr(self, "_fan_deferred_starts", ())
                        and worker.process is None and status.get("state") == "off")
            released = (fan_control_released(status)
                        and worker.process is not None and worker.process.poll() is not None)
            # A worker can detect a short installer run before the sensor thread
            # notices it, so this path verifies its own uninterrupted clear interval.
            typed_pause = (status.get("state") == "error"
                           and status.get("stop_cause") == "hardware_access_paused"
                           and worker.process is not recovery.get("resumed_process"))
            pause_retry = (released and paused_process is worker.process
                           and (status.get("state") == "stopped" or typed_pause))
            worker_first = released and typed_pause and not pause_retry
            sample_time = getattr(self, "_fan_resume_sample_time", None)
            fresh_sample = sample_time is not None and 0 <= now - sample_time <= SENSOR_STALE_SECONDS
            pause_ready = (deferred or pause_retry or worker_first) and fresh_sample
            # One restart per verified exit. A later owner can independently
            # time out, even if its predecessor already needed a restart.
            watchdog_retry = (
                released and status.get("stop_cause") == "heartbeat_expired"
                and status.get("state") == "error"
                # Only the B550 worker omits the journal field after verified restoration.
                and (status.get("recovery_pending") is False
                     or ("recovery_pending" not in status and attribute == "fan_worker" and worker.b850 is False))
                and worker.process is not recovery.get("resumed_process")
            )
            feedback_retry = (
                attribute == "fan_worker"
                and worker.b850 is True
                and status.get("stop_cause") is None
                and status.get("feedback_retry") is True
                and status.get("recovery_pending") is False
            )
            startup_blocked = (
                attribute == 'gpu_fan_worker'
                and status.get('stop_cause') is None
                and not recovery.get("retried_startup")
                and status.get('startup_access_blocked') is True
                and status.get('control_attempted') is False
                and status.get('recovery_pending') is False
                and status.get('baseline') is None
            )
            eligible = (
                self.running and self.config.get(setting, False)
                and (stop is None or not stop.is_set())
                and not getattr(self, "_hardware_pause_reason", None)
                and not self._fan_control_paused(attribute)
                and (pause_ready or (watchdog_retry and fresh_sample and access is not None)
                     or (status.get("state") == "error" and (feedback_retry or startup_blocked)))
                and (released or deferred)
            )
            scope = ("gpu_control" if attribute == "gpu_fan_worker" else
                     "independent_case_control" if worker.b850 is True else "control")
            if eligible and (startup_blocked or watchdog_retry or pause_ready):
                if access is not None:
                    # The sensor owner already inspected all scopes in one scan.
                    eligible = access.recent(now) and not access.blocked(scope)
                elif startup_blocked or worker_first:
                    try:
                        require_hardware_access(scope)
                    except HardwareAccessConflict:
                        eligible = False
            remaining = None
            if eligible:
                previous_poll = recovery.get("last_poll")
                if (worker.process is not recovery.get("checked_process")
                        or previous_poll is None or not 0 <= now - previous_poll <= 5):
                    recovery["responsive_since"] = now
                recovery["checked_process"] = worker.process
                recovery["last_poll"] = now
                delay = HARDWARE_ACCESS_CLEAR_SECONDS if worker_first else 30 if feedback_retry else 2
                last_restart = recovery.get("last_watchdog_restart")
                if (watchdog_retry and last_restart is not None
                        and recovery["responsive_since"] - last_restart < WATCHDOG_REPEAT_WINDOW_SECONDS):
                    delay = WATCHDOG_REPEAT_DELAY_SECONDS
                remaining = delay - (now - recovery["responsive_since"])
                if remaining <= 0:
                    recovery["attempts"] += 1
                    recovery["previous_stop"] = dict(status)
                    if watchdog_retry:
                        recovery["last_watchdog_restart"] = now
                    if startup_blocked:
                        recovery["retried_startup"] = True
                    if typed_pause or watchdog_retry:
                        recovery["resumed_process"] = worker.process
                    if deferred:
                        self._fan_deferred_starts.discard(attribute)
                    recovery.pop("responsive_since", None)
                    recovery.pop("last_poll", None)
                    recovery.pop("checked_process", None)
                    pause_stops.pop(attribute, None)
                    restart_reason = (
                        "Resuming fan control after hardware-access pause" if pause_ready
                        else "Retrying B850 case fan feedback" if feedback_retry
                        else "Retrying GPU startup after access conflict cleared" if startup_blocked
                        else "Restarting after UI heartbeat timeout")
                    log.warning("Restarting %s after safe controller stop: %s",
                                attribute, status.get("reason"))
                    worker.start()  # GPU recovery must not accept external settings.
                    status = {"state": "checking", "reason": restart_reason}
                elif feedback_retry:
                    status = dict(status, retry_seconds=math.ceil(remaining))
            else:
                recovery.pop("last_poll", None)
                recovery.pop("responsive_since", None)
                recovery.pop("checked_process", None)
            if (self.config.get(setting) and (deferred or pause_retry or worker_first or watchdog_retry)
                    and status.get("state") != "checking"):
                if watchdog_retry and remaining is not None:
                    message = f"Window responding again. Automatic retry in {math.ceil(remaining)}s"
                else:
                    message = _fan_pause_message(access, scope, now, sample_time, remaining if worker_first else None)
                status = dict(status, state="off" if deferred else "stopped", pause_message=message)
        if "previous_stop" in recovery:
            status = dict(status, recovery_attempts=recovery["attempts"], previous_stop=recovery["previous_stop"])
        if self.config.get(setting, False) and status.get("state") == "stopped":
            # Show a pause only with proof of handback or untouched control.
            safe_pause = (
                (pause_retry or worker_first or watchdog_retry or getattr(self, "_hardware_pause_reason", None)
                 or self._fan_control_paused(attribute))
                and fan_control_released(status)
            )
            if safe_pause:
                return status
            # Keep the worker's actual reason intact in Copy diagnostics.
            label = "GPU fans" if attribute == "gpu_fan_worker" else "automatic case fans"
            status = dict(status, state="error",
                          display_reason=f"Controller stopped; toggle {label} OFF then ON")
        return status

    def update_ui(self):
        """Keep the polling chain alive after a recoverable rendering failure."""
        if not self.running:
            return
        started = time.monotonic()
        previous = getattr(self, '_ui_last_update_time', None)
        if previous is not None and started - previous > 5:
            log.warning('UI polling resumed after %.1f seconds', started - previous)
        self._ui_last_update_time = started
        self._ui_refresh_in_progress = True
        try:
            self._update_ui_once()
        except Exception:
            # A single status/render failure must not permanently remove the
            # only callback sending owner heartbeats. Watchdog timing is unchanged.
            failures = getattr(self, '_ui_refresh_failures', 0) + 1
            self._ui_refresh_failures = failures
            if failures <= 3 or failures % 30 == 0:
                log.exception('UI refresh failed (%d consecutive); scheduling retry', failures)
            if self.running:
                try:
                    self.root.after(500 if failures <= 3 else 2000, self.update_ui)
                except (tk.TclError, RuntimeError):
                    log.exception('UI refresh retry could not be scheduled')
        else:
            if getattr(self, '_ui_refresh_failures', 0):
                log.info('UI refresh recovered after %d failures', self._ui_refresh_failures)
            self._ui_refresh_failures = 0
        finally:
            self._ui_refresh_in_progress = False
            elapsed = time.monotonic() - started
            if elapsed > 5:
                log.warning('UI refresh took %.1f seconds', elapsed)

    def _update_ui_once(self):
        if not self.running:
            return

        self._service_fan_heartbeats()

        # Poll both independent owners before touching Tk. A broken GPU label
        # or report must not starve the case owner while the event loop is alive.
        failure = None
        for attribute, setting, status_key in (
                ('gpu_fan_worker', 'gpu_fans_enabled', '_gpu_fan_status'),
                ('fan_worker', 'case_fans_enabled', '_case_fan_status')):
            if hasattr(self, attribute):
                started = time.monotonic()
                try:
                    setattr(self, status_key, self._poll_fan_controller(attribute, setting))
                except Exception as exc:
                    if failure is None:
                        failure = exc
                # Each report can wait on file I/O. Renew both owners between
                # completed polls without masking a single blocked call.
                self._service_fan_heartbeats()
                elapsed = time.monotonic() - started
                if elapsed > 3:
                    log.warning("UI poll for %s took %.1f seconds", attribute, elapsed)
        if failure is not None:
            raise failure

        for key, label, status_key in (("gpu_fans", "GPU", "_gpu_fan_status"),
                                       ("case_fans", "case", "_case_fan_status")):
            if key not in getattr(self, "_menu_idx", {}):
                continue
            enabled = self.config.get(key + "_enabled", False)
            paused = enabled and getattr(self, status_key, {}).get("pause_message")
            value = "PAUSED" if paused else "ON" if enabled else "OFF"
            if not hasattr(self, "_fan_menu_states"):
                self._fan_menu_states = {}
            if self._fan_menu_states.get(key) != value:
                self._set_menu_label(key, f"Automatic {label} fans: {value}")
                self._fan_menu_states[key] = value

        if hasattr(self, "gpu_fan_worker"):
            status = self._gpu_fan_status
            state = status.get("state", "off")
            text = gpu_fan_mode_text(status)
            self.rows["gpu_fan_control"].config(text=text, fg="#f87171" if state == "error" else
                                               "#facc15" if state == "checking" else "#4ade80")

        if hasattr(self, "fan_worker"):
            status = self._case_fan_status
            state = status.get("state", "off")
            reference = full_rpm_reference(status.get("verified_full_rpm"))
            if state == "active" and reference:
                previous = full_rpm_reference(self.config.get("case_fan_full_rpm")) or {}
                # Preserve legacy SYS4 calibration for its firmware-owned display.
                merged = dict(previous, **reference)
                if merged != previous:
                    self.config["case_fan_full_rpm"] = merged
                    self.fan_worker.full_rpm = merged
                    self._save_config()

        with self.lock:
            data = self.sensor_data
            sample_time = getattr(self, "_sensor_sample_time", None)
            volume_snapshot = getattr(self, "_volume_snapshot", None)

        now = time.monotonic()
        volumes = _fresh_volume_data(volume_snapshot, now)
        if not data:
            if volume_snapshot is not None or any(getattr(self, key, {}).get("state") == "error"
                   for key in ("_case_fan_status", "_gpu_fan_status")):
                self._show_sensor_error(text="--", color="#888888", volume_data=volumes)
            else:
                self._set_health_panel([], 0)
                self._fit_content()
            self.root.after(500, self.update_ui)
            return

        if getattr(self, "_hardware_pause_reason", None):
            self._set_sensor_status(None)
            self._show_sensor_error(text="--", color="#888888", volume_data=volumes)
            fan_advice = _case_fan_advice(getattr(self, "_case_fan_status", {}))
            self._set_health_panel(([fan_advice] if fan_advice else []) + [self._hardware_pause_reason]
                                   + [finding.text for finding in getattr(self, 'thermal_findings', [])], 2)
            self._fit_content()
            self._clamp_saved_position_to_visible_screen(persist=False)
            self.root.after(2000, self.update_ui)
            return

        if sample_time is not None and (finite(sample_time, 0, 1e15) is None
                                        or not 0 <= now - sample_time <= SENSOR_STALE_SECONDS):
            self._set_sensor_status(SENSOR_STATUS_STALE)
            # Stale hardware readings must not hide fresh volume capacity:
            # same volume_data path as the error branch below.
            self._show_sensor_error(text="--", color="#888888", volume_data=volumes)
            self.root.after(2000, self.update_ui)
            return

        if "error" in data:
            self._set_sensor_status(None)
            self._show_sensor_error(volume_data=volumes)
            self.root.after(2000, self.update_ui)
            return

        self._set_sensor_status(data.get(SENSOR_STATUS_KEY))
        if getattr(self, "_windows_only", False) is True:
            for component in ("cpu", "gpu"):
                key = component + "_temp"
                if data.get(key) is not None:
                    self.rows[key].pack(side="right", padx=(6, 0))
                else:
                    self.rows[key].pack_forget()
                if component in getattr(self, "summary_labels", {}):
                    label = "Clock"
                    if data.get(key) is not None:
                        label = "Temperature" if component == "gpu" else data.get("cpu_temp_label") or "Temperature"
                    self.summary_labels[component].config(text=label)
        if "native_thermal" in self.rows:
            zones = data.get("thermal_zones", [])
            if zones:
                hottest = max(zones, key=lambda zone: zone["temp"])
                short_name = hottest["name"].split(".")[-1]
                self.rows["native_thermal"].config(text=f"{hottest['temp']:.1f}°C · {short_name}", fg="#cbd5e1")
                low = min(zone["temp"] for zone in zones)
                self.rows["native_thermal_range"].config(
                    text=f"{low:.1f}–{hottest['temp']:.1f}°C · {len(zones)} zones", fg="#cbd5e1")
                if "native_thermal_details" in self.rows:
                    self.rows["native_thermal_details"].config(
                        text="ACPI thermal zones (°C):\n" + "\n".join(
                            f"{zone['name'].split('.')[-1]}: {zone['temp']:.1f}" for zone in zones), fg="#cbd5e1")
            else:
                for key in ("native_thermal", "native_thermal_range"):
                    self.rows[key].config(text="--", fg="#888888")
                if "native_thermal_details" in self.rows:
                    self.rows["native_thermal_details"].config(text="ACPI thermal zones unavailable", fg="#888888")
        volumes = volumes or {}
        data = dict(data, volumes=volumes.get("volumes", []),
                    volume_errors=volumes.get("volume_errors", []))
        if getattr(self, "_windows_only", False) is True:
            # The cached telemetry sample can predate a volume refresh or expiry.
            data["disks"] = _native_volume_disks(data["volumes"])
        data = _gpu_activity_for_display(data, getattr(self, '_gpu_fan_status', {}))
        self._update_thermal_advice(data)
        self._service_fan_heartbeats()

        # CPU: temp + clock + load%
        cpu_temp = data.get("cpu_temp")
        cpu_load = data.get("cpu_load")
        cpu_clock = data.get("cpu_clock")
        self.rows["cpu_temp"].config(
            text=f"{cpu_temp}°C" if cpu_temp is not None else "--",
            fg=temp_color(cpu_temp)
        )
        if cpu_clock is not None:
            ghz = cpu_clock / 1000
            self.rows["cpu_clock"].config(text=f"{ghz:.2f} GHz max", fg="#cbd5e1")
        else:
            self.rows["cpu_clock"].config(text="", fg="#888888")
        self.rows["cpu_load"].config(
            text=f"{cpu_load}%" if cpu_load is not None else "--",
            fg=load_color(cpu_load)
        )

        # Rendering can take longer than the watchdog in aggregate under load.
        # Renew only between completed UI stages; a blocked call still expires.
        self._service_fan_heartbeats()
        # GPU: temp + clock + load%
        gpu_temp = data.get("gpu_temp")
        gpu_load = data.get("gpu_load")
        gpu_clock = data.get("gpu_clock")
        self.rows["gpu_temp"].config(
            text=f"{gpu_temp}°C" if gpu_temp is not None else "--",
            fg=temp_color(gpu_temp, "gpu_temp")
        )
        for key in ("gpu_hotspot_temp", "gpu_memory_temp"):
            value = data.get(key)
            self.rows[key].config(
                text=f"{value}°C" if value is not None else "--",
                fg=temp_color(value, key),
            )
        if "gpu_delta" in self.rows:
            delta = gpu_delta(data)
            self.rows["gpu_delta"].config(
                text=f"Δ {delta:+}°C" if delta is not None else "--",
                fg=("#4ade80", "#facc15", "#f87171")[delta_severity(data)] if delta is not None else "#888888",
            )
        if gpu_clock is not None:
            if gpu_clock >= 1000:
                ghz = gpu_clock / 1000
                self.rows["gpu_clock"].config(text=f"{ghz:.2f} GHz", fg="#cbd5e1")
            else:
                self.rows["gpu_clock"].config(text=f"{gpu_clock} MHz", fg="#cbd5e1")
        else:
            self.rows["gpu_clock"].config(text="", fg="#888888")
        self.rows["gpu_load"].config(
            text=(f"{gpu_load}%" + (" drv" if data.get("gpu_load_source") in ('Driver activity', 'AMD ADLX') else "")) if gpu_load is not None else "--",
            fg=load_color(gpu_load)
        )

        self._service_fan_heartbeats()
        # VRAM capacity is useful in the primary view, independently of Details.
        vram_pct = data.get("gpu_vram_pct")
        vram_gb = _format_vram_gb(data.get("gpu_vram_used_gb"), data.get("gpu_vram_total_gb"))
        vram_text = vram_gb if vram_gb != "--" else ""
        if vram_pct is not None:
            vram_text = (vram_text + " · " if vram_text else "") + f"{vram_pct}%"
        self.rows["vram"].config(text=vram_text or "--", fg=_metric_color(vram_pct, _METRIC_THRESHOLDS["gpu_vram_pct"]))

        stalled_ids = {finding.key for finding in self.thermal_findings if finding.severity == 2}
        for key in ("gpu_fan", "cpu_fan"):
            self._service_fan_heartbeats()
            rpm = data.get(key)
            stalled = (any(fan["id"] in stalled_ids for fan in data.get("gpu_fans", []))
                       if key == "gpu_fan" else data.get("cpu_fan_id") in stalled_ids)
            if key == "cpu_fan":
                self._set_fan_reading(key, rpm, data.get(key + "_pct"), self.config.get("cpu_fan_reference_rpm"), stalled)
            else:
                self.rows[key].config(text=_format_gpu_fans(dict(data, gpu_fan_pct=None)),
                                      fg="#f87171" if stalled else "#4ade80" if rpm else "#888888")
                percent = finite(data.get("gpu_fan_pct"), 0, 100)
                # A single control percentage must not be attributed to several tachometers.
                text = (f" | {round(percent)}% ctl" if percent is not None else " | --% ctl")
                self.fan_percent_labels[key].config(
                    text=text if len(data.get("gpu_fans", [])) <= 1 else "",
                    fg=_fan_percent_color(percent))
        if "cpu_optional_fan" in self.rows:
            self._service_fan_heartbeats()
            rpm = data.get("cpu_optional_fan")
            self._set_fan_reading("cpu_optional_fan", rpm, data.get("cpu_optional_fan_pct"),
                                  self.config.get("cpu_fan_reference_rpm"), data.get("cpu_optional_fan_id") in stalled_ids)
        case_sensors = {fan["name"]: fan for fan in data.get("fans", [])}
        visible_fans = {}
        for number in range(1, 7):
            key = f"case_fan_{number}"
            if key not in self.rows:
                continue
            self._service_fan_heartbeats()
            fan = case_sensors.get(f"System Fan #{number}") or case_sensors.get(f"System Fan #{number} / Pump")
            rpm = fan.get("rpm") if fan else None
            if rpm and hasattr(self, "_seen_case_fans") and number not in self._seen_case_fans:
                # Sensors may appear later; keep SYS rows in header order.
                following = next((self.rows[f"case_fan_{other}"].master
                                  for other in range(number + 1, 7)
                                  if other in self._seen_case_fans), None)
                self.rows[key].master.pack(fill="x", pady=1, **({"before": following} if following else {}))
                self._seen_case_fans.add(number)
            if number in getattr(self, "_seen_case_fans", ()):
                visible_fans[number] = fan
            reference = self.config.get("case_fan_full_rpm", {}).get(fan["name"]) if fan else None
            self._set_fan_reading(key, rpm, fan.get("control_pct") if fan else None, reference,
                                  bool(fan and fan.get("id") in stalled_ids),
                                  owner=_case_fan_owner(getattr(self, "_case_fan_status", {}),
                                                        fan["name"] if fan else f"System Fan #{number}"))

        self._service_fan_heartbeats()
        # RAM: used/total GB + %
        ram_pct = data.get("ram_pct")
        ram_used = data.get("ram_used_gb")
        ram_total = data.get("ram_total_gb")
        if ram_used is not None and ram_total is not None:
            self.rows["ram_gb"].config(
                text=f"{ram_used}/{ram_total} GiB",
                fg=_metric_color(ram_pct, _METRIC_THRESHOLDS["ram_pct"])
            )
        else:
            self.rows["ram_gb"].config(text="--", fg="#888888")
        if ram_pct is not None:
            self.rows["ram_pct"].config(
                text=f"{ram_pct}%", fg=_metric_color(ram_pct, _METRIC_THRESHOLDS["ram_pct"])
            )
        else:
            self.rows["ram_pct"].config(text="--", fg="#888888")

        self._update_storage_rows(data.get("disks", []), volumes)
        self._service_fan_heartbeats()

        self._update_details(data, sample_time, case_fans=visible_fans)
        self._service_fan_heartbeats()
        self._check_alerts(data)

        if hasattr(self, "health_label"):
            self._fit_content()
            if getattr(self, '_ui_refresh_in_progress', False):
                self.root.after(2000, self.update_ui)
                return
            self._flush_layout()
            size = (self.root.winfo_reqwidth(), self.root.winfo_reqheight())
            if size != getattr(self, "_thermal_layout_size", None):
                self._thermal_layout_size = size
                self._clamp_saved_position_to_visible_screen(persist=True)

        self.root.after(2000, self.update_ui)

    def _update_details(self, data, sample_time=None, *, case_fans=None):
        _update_peak_values(self.peaks, data)
        if hasattr(self, "compact_view"):
            now = time.monotonic()
            self.compact_view.history.record(sample_time if sample_time is not None else now, data,
                                             case_fans=case_fans)
            if self.compact_enabled:
                self.compact_view.render(self.rows, now)
            else:
                self.activity.render(now)
        for key, text in _detail_row_values(data, self.peaks).items():
            if key in self.rows:
                self._service_fan_heartbeats()
                # Unrated auxiliary sensors and historical peaks are information,
                # not a green claim that the component is currently healthy.
                color = "#cbd5e1" if text != "--" else "#888888"
                if key == "detail_gpu_temps":
                    colors = [temp_color(data.get(sensor), metric) for sensor, metric in (
                        ("gpu_core_temp", "gpu_temp"),
                        ("gpu_hotspot_temp", "gpu_hotspot_temp"),
                        ("gpu_memory_temp", "gpu_memory_temp"),
                    )]
                    color = max(colors, key=("#888888", "#4ade80", "#facc15", "#f87171").index)
                self.rows[key].config(
                    text=text,
                    fg=color,
                )

    def _update_storage_rows(self, disks, volume_data):
        # Device temperature and filesystem capacity have different identities.
        # Never infer drive letters from device names or LHM enumeration order.
        entries = []
        matched = set()
        for volume in (volume_data or {}).get("volumes", []):
            number = volume.get("disk_number")
            candidates = [(index, disk) for index, disk in enumerate(disks)
                          if type(number) is int and type(disk.get("disk_number")) is int
                          and disk["disk_number"] == number]
            entry, name = dict(volume), volume["name"]
            if not candidates and entry.get("device_name"):
                name += " " + entry["device_name"]
            if len(candidates) == 1:
                index, disk = candidates[0]
                matched.add(index)
                name += " " + disk["name"]
                entry.update(temp=disk.get("temp"), device_name=disk["name"])
            entries.append(("volume", name, entry))
        entries += [("device", disk["name"], disk) for index, disk in enumerate(disks)
                    if index not in matched]
        identities = [(kind, name) for kind, name, _ in entries]
        if identities != self._last_disk_names:
            self._last_disk_names = identities
            for child in list(self.disk_frame.winfo_children()):
                self._service_fan_heartbeats()
                child.destroy()
            for key in self.disk_labels:
                self.rows.pop(key, None)
                self.rows.pop(key + "_usage", None)
            self.disk_labels.clear()
            for index, (_, name, _) in enumerate(entries):
                self._service_fan_heartbeats()
                key = f"disk_{index}"
                self._make_disk_row(key, name, parent=self.disk_frame)
                self.disk_labels.append(key)
        for key, (kind, name, entry) in zip(self.disk_labels, entries):
            self._service_fan_heartbeats()
            temperature = entry.get("temp")
            value = f"{temperature}°C" if temperature is not None else "--"
            color = (disk_temp_color(temperature, entry.get("device_name", name))
                     if temperature is not None else "#888888")
            usage, usage_color = "", "#888888"
            if kind == "volume":
                percent = finite(entry.get("used_pct"), 0, 100)
                usage = f"{percent:.1f}%" if percent is not None else "--"
                usage_color = disk_usage_color(percent) if percent is not None else "#888888"
            self.rows[key].config(text=value, fg=color)
            self.rows[key + "_usage"].config(text=usage, fg=usage_color)

    def _show_sensor_error(self, text="ERR", color="#f87171", volume_data=None):
        if hasattr(self, "advisor"):
            self.advisor.reset()
        # One fresh Windows snapshot serves display, warnings and alerts; old
        # thermal data and the advisor's missing-sensor history stay excluded.
        independent = dict(volume_data or {})
        if getattr(self, "_windows_only", False) is True:
            independent["disks"] = _native_volume_disks(independent.get("volumes", []))
        memory_data = {}
        if "ram_gb" in self.rows and "ram_pct" in self.rows:
            try:
                memory = psutil.virtual_memory()
                percent = finite(memory.percent, 0, 100)
                total = finite(memory.total, 1, 1e18)
                used = finite(memory.used, 0, total if total is not None else 0)
                if percent is not None and total is not None and used is not None:
                    memory_data = {"ram_pct": round(percent),
                        "ram_used_gb": round(used / 1024 ** 3, 1),
                        "ram_total_gb": round(total / 1024 ** 3, 1)}
                    independent.update(memory_data)
            except (OSError, psutil.Error):
                log.warning("Windows memory reading unavailable", exc_info=True)
        self.thermal_findings = ThermalAdvisor().evaluate(independent, time.monotonic(),
            _METRIC_THRESHOLDS, _disk_temperature_thresholds)
        if hasattr(self, "health_label"):
            status = getattr(self, "_case_fan_status", {})
            controller_error = status.get("state") == "error"
            messages = (([_case_fan_advice(status)] if controller_error else [])
                        + [item.text for item in self.thermal_findings] + ["Fresh sensor data unavailable"])
            severity = max(2 if controller_error else 1,
                           max((item.severity for item in self.thermal_findings), default=0))
            self._set_health_panel(messages, severity)
            if severity == 2 or getattr(self, "_gpu_fan_status", {}).get("state") == "error":
                self._check_alerts(independent)
        for key, label in self.rows.items():
            if key != "gpu_fan_control" and not key.startswith(("disk_", "detail_")):
                self._service_fan_heartbeats()
                label.config(text=text, fg=color)
        for label in getattr(self, "fan_percent_labels", {}).values():
            self._service_fan_heartbeats()
            label.config(text=" · --%", fg="#888888")
        if memory_data:
            percent = memory_data["ram_pct"]
            color = _metric_color(percent, _METRIC_THRESHOLDS["ram_pct"])
            self.rows["ram_gb"].config(
                text=f"{memory_data['ram_used_gb']}/{memory_data['ram_total_gb']} GiB", fg=color)
            self.rows["ram_pct"].config(text=f"{percent}%", fg=color)
        self._update_storage_rows(independent.get("disks", []), volume_data)
        if hasattr(self, "peaks"):
            self._update_details(independent)
        self._fit_content()
        if hasattr(self, "canvas"):
            self._clamp_saved_position_to_visible_screen(persist=True)

    def _fan_control_paused(self, attribute):
        if attribute == "gpu_fan_worker":
            return getattr(self, "_gpu_monitor_coexistence",
                           getattr(self, "_monitor_coexistence", False))
        if getattr(self, "config", {}).get("case_fans_b850_enabled"):
            return getattr(self, "_case_monitor_coexistence", True)
        return (getattr(self, "_monitor_coexistence", False)
                or getattr(self, "_case_monitor_coexistence", False))

    def _stop_fan_workers(self, *, keep_gpu=False, keep_case=False):
        for label, attribute in (("GPU", "gpu_fan_worker"), ("Case", "fan_worker")):
            if keep_gpu and attribute == "gpu_fan_worker":
                continue
            if keep_case and attribute == "fan_worker":
                continue
            worker = getattr(self, attribute, None)
            if worker is None:
                continue
            try:
                worker.stop()
            except (OSError, ValueError):
                # Each child must get its restore request even if another pipe
                # fails. Never kill it: its finally block owns restoration.
                log.exception("Failed to close %s controller heartbeat pipe", label)

    def _stop_fan_workers_for_monitor(self):
        """Wait for affected owners' handback before shared LHM monitoring."""
        keep_gpu = getattr(self, "_gpu_monitor_coexistence", True) is False
        keep_case = (getattr(self, "config", {}).get("case_fans_b850_enabled") is True
                     and not self._fan_control_paused("fan_worker"))
        self._stop_fan_workers(keep_gpu=keep_gpu, keep_case=keep_case)
        for attribute in ("gpu_fan_worker", "fan_worker"):
            if keep_gpu and attribute == "gpu_fan_worker":
                continue
            if keep_case and attribute == "fan_worker":
                continue
            worker = getattr(self, attribute, None)
            process = getattr(worker, "process", None)
            if process is None:
                continue
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired as exc:
                raise HardwareAccessConflict(
                    "Another monitoring tool started while fan restoration is still pending; restart Windows before monitoring"
                ) from exc
            status = worker.poll()
            if not fan_control_released(status):
                raise HardwareAccessConflict(
                    "Another monitoring tool started and fan restoration could not be confirmed; restart Windows before monitoring"
                )
            if status.get("state") == "error" and status.get("stop_cause") == "hardware_access_paused":
                # The child may have found the same tool just before this scan.
                # Its verified exit can use the same uninterrupted clear period.
                with self.lock:
                    if not hasattr(self, "_fan_pause_stops"):
                        self._fan_pause_stops = {}
                    self._fan_pause_stops[attribute] = process

    def quit(self):
        if not self.running:
            return
        log.info("HeatMap shutdown requested pid=%s", os.getpid())
        self.running = False
        steps = getattr(self, '_layout_iterator', None)
        self._layout_iterator = None
        if steps is not None:
            steps.close()
        self._stop_event.set()
        self._cancel_scheduled_embed()
        self._stop_fan_workers()
        # Cancel all pending after() callbacks to prevent TclError on destroy
        try:
            for after_id in list(self.root.tk.call('after', 'info') or ()):
                try:
                    self.root.after_cancel(after_id)
                except Exception:
                    log.debug("Failed to cancel after callback", exc_info=True)
        except Exception:
            log.debug("Failed to enumerate after callbacks", exc_info=True)
        # The stationary widget uses one screen-relative position in every mode.
        try:
            position = (self.root.winfo_rootx(), self.root.winfo_rooty())
        except tk.TclError:
            log.debug("Window already gone; keeping saved position", exc_info=True)
        else:
            self.config["x"], self.config["y"] = position
        self.config["peek_enabled"] = self.peek_enabled
        self.config["alerts_enabled"] = self.alerts_enabled
        self.config["details_enabled"] = self.details_enabled
        self._save_config(update_status=False)
        try:
            self.root.withdraw()
        except tk.TclError:
            log.debug("Window already gone before worker cleanup", exc_info=True)
        # Both workers own their monitors; share one deadline for their cleanup.
        deadline = time.monotonic() + 5
        for name, worker in (
            ("Sensor", getattr(self, "sensor_thread", None)),
            ("Storage", getattr(self, "storage_thread", None)),
            ("Volumes", getattr(self, "volume_thread", None)),
            ("Diagnostics", getattr(self, "_diagnostics_thread", None)),
            ("Autostart", getattr(self, "_autostart_thread", None)),
        ):
            if worker is None or not worker.is_alive():
                continue
            try:
                worker.join(timeout=max(0.0, deadline - time.monotonic()))
            except RuntimeError:
                log.debug("Failed to join %s thread", name.lower(), exc_info=True)
            if worker.is_alive():
                log.warning(
                    "%s thread did not stop in time; hardware cleanup remains with the worker",
                    name,
                )
        try:
            self.root.destroy()
        except tk.TclError:
            log.debug("Window already destroyed during shutdown", exc_info=True)
        finally:
            release_single_instance()

    def run(self):
        self.root.mainloop()


def _is_admin():
    """Check if the current process has administrator privileges."""
    try:
        return ctypes.windll.shell32.IsUserAnAdmin() != 0
    except Exception:
        return False


def main():
    dll_errors = [] if windows_only_mode() else _runtime_dll_errors()
    if dll_errors:
        details = "\n".join(f"- {message}" for message in dll_errors[:8])
        if len(dll_errors) > 8:
            details += f"\n- ... and {len(dll_errors) - 8} more"
        _show_error_message(
            "HW Monitor",
            "Hardware monitor runtime is missing or corrupted:\n"
            f"{details}\n\nRun: python setup.py --verify\nThen run: python setup.py",
        )
        sys.exit(1)

    if not acquire_single_instance():
        log.warning("Another HeatMap instance is already running")
        return

    try:
        log.info("HeatMap starting version=%s pid=%s parent_pid=%s", VERSION, os.getpid(), os.getppid())
        if not windows_only_mode() and not _is_admin():
            log.warning("Running without admin privileges — hardware sensors may be unavailable")
        app = OverlayApp(autostart_result=AutostartReconcileResult(False, True, "Checking", None))
        try:
            app.start_autostart_check()
            app.run()
        except KeyboardInterrupt:
            pass
        finally:
            app.quit()
    except Exception:
        log.exception("HeatMap terminated unexpectedly")
        raise
    finally:
        release_single_instance()
        log.info("HeatMap process exit pid=%s", os.getpid())


if __name__ == "__main__":
    LOG_PATH = _configure_logging()
    main()
