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
user32.GetParent.argtypes = [wintypes.HWND]
user32.GetParent.restype = wintypes.HWND
user32.GetDlgCtrlID.argtypes = [wintypes.HWND]
user32.WindowFromPoint.argtypes = [wintypes.POINT]
user32.WindowFromPoint.restype = wintypes.HWND
user32.ScreenToClient.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
user32.GetMenu.argtypes = [wintypes.HWND]
user32.GetMenu.restype = wintypes.HMENU
user32.GetSubMenu.argtypes = [wintypes.HMENU, ctypes.c_int]
user32.GetSubMenu.restype = wintypes.HMENU
user32.GetMenuItemCount.argtypes = [wintypes.HMENU]
user32.GetMenuState.argtypes = [wintypes.HMENU, wintypes.UINT, wintypes.UINT]
user32.GetMenuState.restype = ctypes.c_int
user32.GetMenuStringW.argtypes = [
    wintypes.HMENU, wintypes.UINT, wintypes.LPWSTR, ctypes.c_int, wintypes.UINT,
]  # fmt: skip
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
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.WaitForSingleObject.restype = wintypes.DWORD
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
GA_ROOT = 2
GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
DWMWA_CLOAKED = 14
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
SYNCHRONIZE = 0x00100000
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


def window_title(hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    title = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, title, length + 1)
    return title.value


def list_windows() -> list[WindowInfo]:
    """Visible, titled, top-level app windows, front to back."""
    found: list[tuple[int, str, int, str]] = []

    def visit(hwnd: int, _lparam: int) -> bool:
        if not hwnd or not user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, GW_OWNER):
            return True
        if user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW or _is_cloaked(hwnd):
            return True
        title = window_title(hwnd)
        if not title:
            return True
        class_name = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, class_name, 256)
        if class_name.value in SHELL_CLASSES:
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        found.append((int(hwnd), title, int(pid.value), class_name.value))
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


_CB_GETCOUNT, _CB_GETLBTEXT, _CB_GETLBTEXTLEN, _CB_SETCURSEL = 0x146, 0x148, 0x149, 0x14E
_CB_SHOWDROPDOWN = 0x14F
_CBN_SELCHANGE, _WM_COMMAND = 1, 0x111
_ABORT_IF_HUNG, _ANSWER_MS = 2, 500


def _ask(hwnd: int, message: int, wparam: int = 0, lparam: int = 0) -> int:
    """A window message with a time limit, so that an app that hangs does not hang Jarvis."""
    answer = ctypes.c_size_t()
    sent = user32.SendMessageTimeoutW(
        hwnd, message, wparam, lparam, _ABORT_IF_HUNG, _ANSWER_MS, ctypes.byref(answer)
    )
    return ctypes.c_int(answer.value & 0xFFFFFFFF).value if sent else -1


def list_entries(hwnd: int) -> list[str]:
    """What a classic drop-down list offers. Older apps do not tell UI Automation."""
    if "combobox" not in class_name(hwnd).casefold():
        return []
    entries = []
    for index in range(min(max(_ask(hwnd, _CB_GETCOUNT), 0), 500)):
        text = ctypes.create_unicode_buffer(max(_ask(hwnd, _CB_GETLBTEXTLEN, index), 0) + 1)
        _ask(hwnd, _CB_GETLBTEXT, index, ctypes.addressof(text))
        entries.append(text.value.strip())
    return entries


def choose_entry(hwnd: int, index: int) -> None:
    """Choose an entry of such a list, and tell its app, as Windows does after a click."""
    _ask(hwnd, _CB_SHOWDROPDOWN, 0)
    _ask(hwnd, _CB_SETCURSEL, index)
    told = (_CBN_SELCHANGE << 16) | (user32.GetDlgCtrlID(hwnd) & 0xFFFF)
    _ask(user32.GetParent(hwnd), _WM_COMMAND, told, hwnd)


_BM_CLICK, _WM_MOUSEMOVE, _WM_LBUTTONDOWN, _WM_LBUTTONUP = 0xF5, 0x200, 0x201, 0x202


def press_button(hwnd: int) -> None:
    """Press a classic button. It is only told to: the answer would come after its dialog."""
    user32.PostMessageW(hwnd, _BM_CLICK, 0, 0)


def click_as_message(hwnd: int, x: int, y: int) -> bool:
    """Click a point of this window's program without moving the mouse. False when another
    program is there."""
    spot = wintypes.POINT(x, y)
    under = user32.WindowFromPoint(spot)
    if not under or window_pid(under) != window_pid(hwnd):
        return False
    user32.ScreenToClient(under, ctypes.byref(spot))
    place = ((spot.y & 0xFFFF) << 16) | (spot.x & 0xFFFF)
    for message, buttons in ((_WM_MOUSEMOVE, 0), (_WM_LBUTTONDOWN, 1), (_WM_LBUTTONUP, 0)):
        user32.PostMessageW(under, message, buttons, place)
    return True


_BY_POSITION, _MF_CHECKED = 0x400, 0x8


def has_menu_bar(hwnd: int) -> bool:
    """Whether a window has a classic menu, which Windows itself draws."""
    return bool(user32.GetMenu(hwnd))


def ticked(hwnd: int) -> set[str]:
    """The items with a check mark in a window's classic menu, by name, open or not."""
    found: set[str] = set()

    def visit(menu: int, depth: int) -> None:
        for index in range(min(max(user32.GetMenuItemCount(menu), 0), 100)):
            if user32.GetMenuState(menu, index, _BY_POSITION) & _MF_CHECKED:
                name = ctypes.create_unicode_buffer(128)
                user32.GetMenuStringW(menu, index, name, 128, _BY_POSITION)
                found.add(name.value.split("\t")[0].replace("&", "").strip())
            inside = user32.GetSubMenu(menu, index)
            if inside and depth < 3:
                visit(inside, depth + 1)

    menu = user32.GetMenu(hwnd)
    if menu:
        visit(menu, 0)
    return found - {""}


def window_area(hwnd: int) -> tuple[int, int, int, int]:
    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return rect.left, rect.top, rect.right, rect.bottom


def is_open(hwnd: int) -> bool:
    return bool(user32.IsWindowVisible(hwnd))


def same_family(one: int, other: int) -> bool:
    """Whether two windows belong together, as a dialog does to the window that opened it."""
    return one == other or _opened_first(one) == _opened_first(other)


def root_of(hwnd: int) -> int:
    """The window or dialog that a part of it, such as a box, is in."""
    return int(user32.GetAncestor(hwnd, GA_ROOT) or hwnd)


def reaches(hwnd: int, x: int, y: int) -> bool:
    """Whether a click at this point lands in this window or in a menu or dialog of its program,
    and not in another program's window that lies on top of it."""
    under = root_of(int(user32.WindowFromPoint(wintypes.POINT(x, y)) or 0))
    if not under:
        return False
    if user32.GetWindowLongW(under, GWL_EXSTYLE) & WS_EX_TRANSPARENT:
        return True  # clicks go through it, as through the orb that shows where Jarvis presses
    return window_pid(under) == window_pid(hwnd) or same_family(under, hwnd)


def _opened_first(hwnd: int) -> int:
    """The window at the start of a row of dialogs. GetAncestor(GA_ROOTOWNER) should say this, but
    it only knows the owner of a window in the "popup" style, which .NET's dialogs are not."""
    first = root_of(hwnd)
    while before := opener(first):
        first = before
    return first


def opener(hwnd: int) -> int:
    """The window that opened this dialog, or 0."""
    return int(user32.GetWindow(hwnd, GW_OWNER) or 0)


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


class _ThreadState(ctypes.Structure):  # GUITHREADINFO
    _fields_ = (
        ("size", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("active", wintypes.HWND),
        ("focus", wintypes.HWND),
        ("capture", wintypes.HWND),
        ("menu", wintypes.HWND),
        ("moving", wintypes.HWND),
        ("caret", wintypes.HWND),
        ("spot", wintypes.RECT),
    )


user32.GetGUIThreadInfo.argtypes = [wintypes.DWORD, ctypes.POINTER(_ThreadState)]


def text_cursor(hwnd: int) -> tuple[int, int, int] | None:
    """The left, top, and bottom of the blinking text cursor in this window, as Windows knows it.
    Only for apps that use Windows' own: old edit fields do, browsers do not."""
    state = _ThreadState(size=ctypes.sizeof(_ThreadState))
    thread = user32.GetWindowThreadProcessId(hwnd, None)
    if not user32.GetGUIThreadInfo(thread, ctypes.byref(state)) or not state.caret:
        return None
    top, bottom = wintypes.POINT(state.spot.left, state.spot.top), state.spot.bottom
    if bottom <= state.spot.top or not user32.ClientToScreen(state.caret, ctypes.byref(top)):
        return None
    return top.x, top.y, top.y + bottom - state.spot.top


def window_pid(hwnd: int) -> int:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def wait_for_exit(pid: int, timeout_s: float) -> bool:
    """Whether that process is gone, now or within the time."""
    handle = kernel32.OpenProcess(SYNCHRONIZE, False, pid)
    if not handle:
        return True
    try:
        return int(kernel32.WaitForSingleObject(handle, round(timeout_s * 1000))) == 0
    finally:
        kernel32.CloseHandle(handle)


def focus_window(hwnd: int) -> bool:
    """Restore and bring a window to the front. Returns True if Windows allowed it."""
    if foreground_window() == hwnd and not user32.IsIconic(hwnd):
        return True  # asking again could close the menu it has open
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
    in_use = not user32.IsWindowEnabled(window.hwnd) or foreground_window() == popup
    if window_pid(popup) != window.pid or not in_use:
        return window
    class_name = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(popup, class_name, 256)
    return WindowInfo(popup, window_title(popup), window.pid, window.exe, class_name.value)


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
