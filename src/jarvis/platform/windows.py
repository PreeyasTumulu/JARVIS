"""Top-level windows through Win32: list them in z-order, bring one to the front, ask one to close.

Closing sends WM_CLOSE, the same as clicking X, so apps still ask about unsaved work. Nothing
here force-kills a process. Desktop and taskbar windows are never returned, so they cannot be
closed by accident (closing "Program Manager" would open the shut down dialog).
"""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")
wtsapi32 = ctypes.WinDLL("wtsapi32", use_last_error=True)
shlwapi = ctypes.WinDLL("shlwapi")

WTS_CURRENT_SESSION = wintypes.DWORD(0xFFFFFFFF)
WTS_SESSION_INFO_EX = 25
WTS_FLAGS_INDEX = 4  # SessionFlags, counted in 4-byte values
WTS_SESSIONSTATE_LOCK, WTS_SESSIONSTATE_UNLOCK = 0, 1

EM_GETSEL, SMTO_ABORTIFHUNG = 0x00B0, 0x0002

_EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = [_EnumProc, wintypes.LPARAM]
user32.EnumChildWindows.argtypes = [wintypes.HWND, _EnumProc, wintypes.LPARAM]
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetWindow.restype = wintypes.HWND
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongW.restype = wintypes.LONG
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetForegroundWindow.restype = wintypes.HWND
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.IsIconic.argtypes = [wintypes.HWND]
user32.GetLastActivePopup.argtypes = [wintypes.HWND]
user32.GetLastActivePopup.restype = wintypes.HWND
user32.IsWindowEnabled.argtypes = [wintypes.HWND]
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetAncestor.restype = wintypes.HWND
user32.SendMessageTimeoutW.argtypes = [
    wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM, wintypes.UINT, wintypes.UINT,
    ctypes.POINTER(ctypes.c_size_t),
]  # fmt: skip
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t]
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.LPWSTR,
    ctypes.POINTER(wintypes.DWORD),
]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
shlwapi.AssocQueryStringW.argtypes = [
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.LPCWSTR,
    wintypes.LPCWSTR,
    wintypes.LPWSTR,
    ctypes.POINTER(wintypes.DWORD),
]
dwmapi.DwmGetWindowAttribute.argtypes = [
    wintypes.HWND,
    wintypes.DWORD,
    ctypes.c_void_p,
    wintypes.DWORD,
]

GW_OWNER = 4
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
DWMWA_CLOAKED = 14
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
SW_RESTORE = 9
SW_SHOW = 5
WM_CLOSE = 0x0010
VK_MENU = 0x12
KEYEVENTF_KEYUP = 0x0002
ASSOCF_IGNORE_UNKNOWN = 0x400
ASSOCSTR_EXECUTABLE = 2
SHELL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}


@dataclass(frozen=True)
class WindowInfo:
    hwnd: int
    title: str
    pid: int
    exe: str  # executable name without extension, for example "Code" or "chrome"
    class_name: str


def list_windows() -> list[WindowInfo]:
    """Visible, titled, top-level app windows, front to back."""
    found: list[tuple[int, str, int, str]] = []

    def visit(hwnd: int, _lparam: int) -> bool:
        if not hwnd or not user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, GW_OWNER):
            return True
        if user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW or _is_cloaked(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length == 0:
            return True
        title = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, title, length + 1)
        class_name = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, class_name, 256)
        if class_name.value in SHELL_CLASSES:
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        found.append((int(hwnd), title.value, int(pid.value), class_name.value))
        return True

    user32.EnumWindows(_EnumProc(visit), 0)
    exe_names: dict[int, str] = {}
    return [
        WindowInfo(hwnd, title, pid, exe_names.setdefault(pid, process_name(pid)), class_name)
        for hwnd, title, pid, class_name in found
    ]


def child_classes(hwnd: int) -> set[str]:
    """The class names of the windows inside this one, for example an embedded web page."""
    found: set[str] = set()

    def visit(child: int, _lparam: int) -> bool:
        name = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(child, name, 256)
        found.add(name.value)
        return True

    user32.EnumChildWindows(hwnd, _EnumProc(visit), 0)
    return found


TOO_SMALL = 12  # pixels: shadows and markers, not menus
_TOOLTIPS = {"tooltips_class32", "SysShadow", "IME", "MSCTFIME UI"}


def popups(hwnd: int) -> list[int]:
    """The menus and lists this window's program has open: windows without a title."""
    pid = window_pid(hwnd)
    found: list[int] = []

    def visit(other: int, _lparam: int) -> bool:
        if other == hwnd or not user32.IsWindowVisible(other) or window_pid(other) != pid:
            return True
        rect = wintypes.RECT()
        user32.GetWindowRect(other, ctypes.byref(rect))
        small = min(rect.right - rect.left, rect.bottom - rect.top) < TOO_SMALL
        titled = user32.GetWindowTextLengthW(other) > 0
        if not (small or titled or class_name(other) in _TOOLTIPS or _is_cloaked(other)):
            found.append(int(other))
        return True

    user32.EnumWindows(_EnumProc(visit), 0)
    return found


def is_open(hwnd: int) -> bool:
    return bool(user32.IsWindowVisible(hwnd))


GA_ROOTOWNER = 3


def same_family(one: int, other: int) -> bool:
    """Whether two windows belong together, as a dialog does to the window that opened it."""
    if one == other:
        return True
    root = user32.GetAncestor(one, GA_ROOTOWNER)
    return bool(root) and root == user32.GetAncestor(other, GA_ROOTOWNER)


def class_name(hwnd: int) -> str:
    name = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, name, 256)
    return name.value


def process_name(pid: int) -> str:
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(1024)
        buffer = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return Path(buffer.value).stem
        return ""
    finally:
        kernel32.CloseHandle(handle)


def foreground_window() -> int:
    return int(user32.GetForegroundWindow() or 0)


def session_locked() -> bool:
    """Whether this Windows session is locked. Raises OSError if Windows cannot say.

    Read from WTSINFOEXW: a level, padding to 8 bytes, then SessionId, SessionState, SessionFlags.
    """
    info = ctypes.POINTER(ctypes.c_long)()
    size = wintypes.DWORD()
    if not wtsapi32.WTSQuerySessionInformationW(
        None, WTS_CURRENT_SESSION, WTS_SESSION_INFO_EX, ctypes.byref(info), ctypes.byref(size)
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        flags = int(info[WTS_FLAGS_INDEX])
    finally:
        wtsapi32.WTSFreeMemory(info)
    if flags not in (WTS_SESSIONSTATE_LOCK, WTS_SESSIONSTATE_UNLOCK):
        raise OSError(f"Windows reported an unknown lock state: {flags}")
    return flags == WTS_SESSIONSTATE_LOCK


def edit_selection(hwnd: int) -> tuple[int, int]:
    """Where the marked text of an old Windows edit field starts and ends, (0, 0) for none. It
    cannot say so for a place after the first 65,535 characters."""
    answer = ctypes.c_size_t()
    if not user32.SendMessageTimeoutW(
        hwnd, EM_GETSEL, 0, 0, SMTO_ABORTIFHUNG, 500, ctypes.byref(answer)
    ):
        return 0, 0
    start, end = answer.value & 0xFFFF, answer.value >> 16 & 0xFFFF
    return (start, end) if start < end else (0, 0)


def window_pid(hwnd: int) -> int:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def focus_window(hwnd: int) -> bool:
    """Restore and bring a window to the front. Returns True if Windows allowed it."""
    user32.ShowWindow(hwnd, SW_RESTORE if user32.IsIconic(hwnd) else SW_SHOW)
    if user32.SetForegroundWindow(hwnd) and foreground_window() == hwnd:
        return True
    # Foreground lock: a synthetic Alt press lets this process change the foreground window.
    user32.keybd_event(VK_MENU, 0, 0, 0)
    user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.05)
    return foreground_window() == hwnd


def with_dialog(window: WindowInfo) -> WindowInfo:
    """The dialog that belongs to this window ("Save as", "Replace"), when it is what you see: the
    window behind it waits for an answer, or the dialog is in front. Otherwise the window.

    Only the app's own. A sign-in or administrator prompt may sit on a window too, but it belongs
    to Windows, and is none of Jarvis's business."""
    popup = int(user32.GetLastActivePopup(window.hwnd) or 0)
    if popup in (0, window.hwnd) or not user32.IsWindowVisible(popup):
        return window
    waiting = not user32.IsWindowEnabled(window.hwnd)
    if window_pid(popup) != window.pid or not (waiting or foreground_window() == popup):
        return window
    title = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(popup, title, 256)
    class_name = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(popup, class_name, 256)
    return WindowInfo(popup, title.value, window.pid, window.exe, class_name.value)


def default_program(suffix: str) -> str:
    """The executable that opens files like ".pdf", lowercase and without .exe, or "" when Windows
    does not say (Store apps have none)."""
    path = ctypes.create_unicode_buffer(1024)
    size = wintypes.DWORD(len(path))
    found = shlwapi.AssocQueryStringW(
        ASSOCF_IGNORE_UNKNOWN, ASSOCSTR_EXECUTABLE, suffix, None, path, ctypes.byref(size)
    )
    return PureWindowsPath(path.value).stem.casefold() if suffix and found == 0 else ""


def is_minimized(hwnd: int) -> bool:
    return bool(user32.IsIconic(hwnd))


def close_window(hwnd: int) -> None:
    """Politely ask the window to close (like clicking X)."""
    user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)


def _is_cloaked(hwnd: int) -> bool:
    cloaked = ctypes.c_int(0)
    result = dwmapi.DwmGetWindowAttribute(
        hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)
    )
    return result == 0 and cloaked.value != 0


# Moving windows


class MONITORINFO(ctypes.Structure):
    _fields_ = (
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),  # without the taskbar
        ("dwFlags", wintypes.DWORD),
    )


_MonitorProc = ctypes.WINFUNCTYPE(
    wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM
)
user32.EnumDisplayMonitors.argtypes = [
    wintypes.HDC,
    ctypes.c_void_p,
    _MonitorProc,
    wintypes.LPARAM,
]
user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.MonitorFromWindow.restype = wintypes.HMONITOR
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.SetWindowPos.argtypes = [
    wintypes.HWND,
    wintypes.HWND,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.UINT,
]
SW_MAXIMIZE, SW_MINIMIZE = 3, 6
SWP_NOZORDER, SWP_NOACTIVATE = 0x0004, 0x0010
MONITOR_DEFAULTTONEAREST = 2
DWMWA_EXTENDED_FRAME_BOUNDS = 9

Area = tuple[int, int, int, int]  # left, top, right, bottom
HALVES = ("left", "right", "top", "bottom")


def half(work: Area, place: str) -> Area:
    """The left, right, top, or bottom half of a screen's free area."""
    left, top, right, bottom = work
    middle_x, middle_y = (left + right) // 2, (top + bottom) // 2
    return {
        "left": (left, top, middle_x, bottom),
        "right": (middle_x, top, right, bottom),
        "top": (left, top, right, middle_y),
        "bottom": (left, middle_y, right, bottom),
    }[place]


def carry_over(window: Area, old: Area, new: Area) -> Area:
    """A window's place on another screen: the same spot and size, as shares of the screen."""
    old_w, old_h = max(1, old[2] - old[0]), max(1, old[3] - old[1])
    new_w, new_h = new[2] - new[0], new[3] - new[1]

    def across(x: int) -> int:
        return new[0] + round((x - old[0]) / old_w * new_w)

    def down(y: int) -> int:
        return new[1] + round((y - old[1]) / old_h * new_h)

    return across(window[0]), down(window[1]), across(window[2]), down(window[3])


def _monitors() -> list[tuple[int, Area]]:
    found: list[tuple[int, Area]] = []

    def visit(handle: int, _dc: int, _rect: object, _data: int) -> bool:
        info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
        if user32.GetMonitorInfoW(handle, ctypes.byref(info)):
            work = info.rcWork
            found.append((int(handle), (work.left, work.top, work.right, work.bottom)))
        return True

    user32.EnumDisplayMonitors(None, None, _MonitorProc(visit), 0)
    return found


def _borders(hwnd: int) -> tuple[Area, Area]:
    """The window's rectangle, and its invisible border on each side. Windows 10 and 11 count a
    few see-through pixels as part of a window; ignoring them leaves gaps between halves."""
    outer, seen = wintypes.RECT(), wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(outer))
    rect = (outer.left, outer.top, outer.right, outer.bottom)
    if dwmapi.DwmGetWindowAttribute(
        hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(seen), ctypes.sizeof(seen)
    ):
        return rect, (0, 0, 0, 0)
    return rect, (
        seen.left - outer.left,
        seen.top - outer.top,
        outer.right - seen.right,
        outer.bottom - seen.bottom,
    )


def _put(hwnd: int, area: Area) -> None:
    user32.ShowWindow(hwnd, SW_RESTORE)
    _, (left, top, right, bottom) = _borders(hwnd)
    x, y = area[0] - left, area[1] - top
    width, height = area[2] + right - x, area[3] + bottom - y
    if not user32.SetWindowPos(hwnd, None, x, y, width, height, SWP_NOZORDER | SWP_NOACTIVATE):
        raise OSError("Windows did not move that window")


def arrange(hwnd: int, place: str) -> None:
    """minimize, maximize, restore, left, right, top, bottom, or next_screen."""
    if place in ("minimize", "maximize", "restore"):
        command = {"minimize": SW_MINIMIZE, "maximize": SW_MAXIMIZE, "restore": SW_RESTORE}[place]
        user32.ShowWindow(hwnd, command)
        return
    screens = _monitors()
    here = int(user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST) or 0)
    index = next((i for i, (handle, _) in enumerate(screens) if handle == here), 0)
    if not screens:
        raise OSError("Windows did not name any screens")
    work = screens[index][1]
    if place in HALVES:
        _put(hwnd, half(work, place))
        return
    if len(screens) < 2:
        raise OSError("There is only one screen")
    rect, _ = _borders(hwnd)
    _put(hwnd, carry_over(rect, work, screens[(index + 1) % len(screens)][1]))
