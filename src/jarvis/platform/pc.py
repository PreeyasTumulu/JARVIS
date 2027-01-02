"""The PC itself: battery and load, light or dark theme, staying awake, sleep and shut down."""

from __future__ import annotations

import ctypes
import shutil
import subprocess
import threading
import time
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)
powrprof = ctypes.WinDLL("powrprof", use_last_error=True)

_NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW
ES_CONTINUOUS, ES_SYSTEM_REQUIRED, ES_DISPLAY_REQUIRED = 0x80000000, 0x1, 0x2
NO_BATTERY = 128
UNKNOWN = 255
HWND_BROADCAST, WM_SETTINGCHANGE, SMTO_ABORTIFHUNG = 0xFFFF, 0x001A, 0x0002
_PERSONALIZE = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"


class SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = (
        ("ACLineStatus", ctypes.c_ubyte),
        ("BatteryFlag", ctypes.c_ubyte),
        ("BatteryLifePercent", ctypes.c_ubyte),
        ("SystemStatusFlag", ctypes.c_ubyte),
        ("BatteryLifeTime", wintypes.DWORD),
        ("BatteryFullLifeTime", wintypes.DWORD),
    )


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = (
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    )


@dataclass(frozen=True)
class Status:
    battery: int | None  # percent; None without a battery
    plugged_in: bool
    battery_left_s: int | None  # Windows' own guess, None while charging or unknown
    cpu: int  # percent over a short moment
    memory: int  # percent in use
    disk_free_gb: float
    disk_total_gb: float


def _cpu_times() -> tuple[int, int]:
    """(idle, total) time since start, in Windows' 100 ns units."""
    idle, kernel, user = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
    if not kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
        raise ctypes.WinError(ctypes.get_last_error())

    def ticks(value: wintypes.FILETIME) -> int:
        return (int(value.dwHighDateTime) << 32) | int(value.dwLowDateTime)

    return ticks(idle), ticks(kernel) + ticks(user)  # kernel time includes idle time


def status(sample_s: float = 0.4) -> Status:
    """Blocking for `sample_s`: how busy a processor is can only be measured over time."""
    power = SYSTEM_POWER_STATUS()
    if not kernel32.GetSystemPowerStatus(ctypes.byref(power)):
        raise ctypes.WinError(ctypes.get_last_error())
    memory = MEMORYSTATUSEX(dwLength=ctypes.sizeof(MEMORYSTATUSEX))
    if not kernel32.GlobalMemoryStatusEx(ctypes.byref(memory)):
        raise ctypes.WinError(ctypes.get_last_error())
    idle0, total0 = _cpu_times()
    time.sleep(sample_s)
    idle1, total1 = _cpu_times()
    busy = 1 - (idle1 - idle0) / max(1, total1 - total0)
    disk = shutil.disk_usage(Path.home().anchor or "/")
    has_battery = not power.BatteryFlag & NO_BATTERY and power.BatteryLifePercent != UNKNOWN
    left = int(power.BatteryLifeTime)
    return Status(
        battery=int(power.BatteryLifePercent) if has_battery else None,
        plugged_in=power.ACLineStatus == 1,
        battery_left_s=left if has_battery and left != 0xFFFFFFFF else None,
        cpu=max(0, min(100, round(busy * 100))),
        memory=int(memory.dwMemoryLoad),
        disk_free_gb=round(disk.free / 1e9, 1),
        disk_total_gb=round(disk.total / 1e9, 1),
    )


def dark_mode() -> bool:
    """Whether apps use the dark theme."""
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _PERSONALIZE) as key:
            return int(winreg.QueryValueEx(key, "AppsUseLightTheme")[0]) == 0
    except OSError:
        return False  # Windows writes the value the first time it is changed


def set_dark_mode(dark: bool) -> None:
    """The same two switches as Settings, Personalization, Colors: apps and Windows itself."""
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _PERSONALIZE) as key:
        for name in ("AppsUseLightTheme", "SystemUsesLightTheme"):
            winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, 0 if dark else 1)
    # Tell running apps, or they keep the old colours until they restart.
    user32.SendMessageTimeoutW(
        HWND_BROADCAST, WM_SETTINGCHANGE, 0, "ImmersiveColorSet", SMTO_ABORTIFHUNG, 200, None
    )


class KeepAwake:
    """Holds off sleep and the screen turning off, for a time or until told to stop.

    Windows ties the request to the thread that made it, so one small thread holds it. If Jarvis
    ends, Windows forgets the request by itself.
    """

    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.until: float | None = None  # time.monotonic(), None for no end

    @property
    def active(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, seconds: float | None) -> None:
        self.stop()
        self.until = None if seconds is None else time.monotonic() + seconds
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._hold, args=(self._stop, seconds), name="jarvis-awake", daemon=True
        )
        self._thread.start()

    def stop(self) -> bool:
        """True when it was on."""
        was = self.active
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None
        return was

    @staticmethod
    def _hold(stop: threading.Event, seconds: float | None) -> None:
        kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED)
        try:
            stop.wait(seconds)
        finally:
            kernel32.SetThreadExecutionState(ES_CONTINUOUS)


def _shutdown_exe(*args: str) -> None:
    done = subprocess.run(
        ["shutdown.exe", *args],
        capture_output=True,
        text=True,
        timeout=15,
        creationflags=_NO_WINDOW,
    )
    if done.returncode != 0:
        first = (done.stderr.strip().splitlines() or ["Windows refused"])[0]
        raise OSError(first)


def shut_down(delay_s: int) -> None:
    """Without /f: an app with unsaved work can still stop it, as when you use the Start menu."""
    _shutdown_exe("/s", "/t", str(delay_s))


def restart(delay_s: int) -> None:
    _shutdown_exe("/r", "/t", str(delay_s))


def sign_out() -> None:
    _shutdown_exe("/l")


def cancel_shutdown() -> None:
    _shutdown_exe("/a")


def sleep() -> None:
    if not powrprof.SetSuspendState(False, False, False):
        raise OSError("Windows refused to sleep")
