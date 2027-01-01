"""A window with per-pixel transparency that floats above everything (Win32 layered windows).

Used by the notch and by the pointer Jarvis shows while it works in an app. A picture goes in,
Windows blends it with whatever is behind. The window never takes the keyboard focus, never
appears in the taskbar or Alt+Tab, and lets clicks through unless it is told to take them.

pywebview was tried for this in Phase 18 and stayed opaque; GLFW worked but needed two more
packages (ADR-070). This needs only Windows and the Pillow Jarvis already has (ADR-110).

Every method must be called on the thread that created the window: Windows delivers a window's
messages only there.
"""

from __future__ import annotations

import ctypes
import logging
from collections.abc import Callable
from ctypes import wintypes

from PIL import Image

from jarvis.platform.pixels import pixels

log = logging.getLogger(__name__)

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32")

WS_POPUP = 0x80000000
WS_EX_TOPMOST = 0x00000008
WS_EX_TRANSPARENT = 0x00000020  # clicks go to the window below
WS_EX_TOOLWINDOW = 0x00000080  # not in the taskbar or Alt+Tab
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
GWL_EXSTYLE = -20
SW_HIDE, SW_SHOWNOACTIVATE = 0, 4
WM_MOUSEACTIVATE = 0x0021
WM_LBUTTONDOWN, WM_LBUTTONUP, WM_LBUTTONDBLCLK = 0x0201, 0x0202, 0x0203
WM_CAPTURECHANGED = 0x0215
WM_TABLET_QUERYSYSTEMGESTURESTATUS = 0x02CC
TABLET_DISABLE_PRESSANDHOLD = 0x00000001
MA_NOACTIVATE = 3
PM_REMOVE = 1
ULW_ALPHA = 2
AC_SRC_OVER, AC_SRC_ALPHA = 0, 1
WDA_NONE, WDA_EXCLUDEFROMCAPTURE = 0x00, 0x11
IDC_ARROW = 32512
SM_CXSCREEN, SM_CYSCREEN = 0, 1
MONITOR_DEFAULTTOPRIMARY = 1
DPI_PER_MONITOR_V2 = -4
# SHQueryUserNotificationState: something fills the screen (a film in a browser, for example),
# a full-screen game is running, or a presentation is.
QUNS_BUSY, QUNS_RUNNING_D3D_FULL_SCREEN, QUNS_PRESENTATION_MODE = 2, 3, 4
SPI_GETCLIENTAREAANIMATION = 0x1042
VREFRESH = 116

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(
    LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
)


class WNDCLASSW(ctypes.Structure):
    _fields_ = (
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HANDLE),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HANDLE),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    )


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = (
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    )


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = (
        ("BlendOp", ctypes.c_ubyte),
        ("BlendFlags", ctypes.c_ubyte),
        ("SourceConstantAlpha", ctypes.c_ubyte),
        ("AlphaFormat", ctypes.c_ubyte),
    )


# Handles are pointers: without these declarations ctypes would cut them to 32 bits.
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
user32.LoadCursorW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
user32.LoadCursorW.restype = wintypes.HANDLE
user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
user32.RegisterClassW.restype = wintypes.ATOM
user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD,
    wintypes.LPCWSTR,
    wintypes.LPCWSTR,
    wintypes.DWORD,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.HWND,
    wintypes.HMENU,
    wintypes.HINSTANCE,
    wintypes.LPVOID,
]
user32.CreateWindowExW.restype = wintypes.HWND
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongW.restype = wintypes.LONG
user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.LONG]
user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
user32.MonitorFromPoint.restype = wintypes.HMONITOR
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.UpdateLayeredWindow.argtypes = [
    wintypes.HWND,
    wintypes.HDC,
    ctypes.POINTER(wintypes.POINT),
    ctypes.POINTER(wintypes.SIZE),
    wintypes.HDC,
    ctypes.POINTER(wintypes.POINT),
    wintypes.COLORREF,
    ctypes.POINTER(BLENDFUNCTION),
    wintypes.DWORD,
]
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
user32.SetCapture.argtypes = [wintypes.HWND]
user32.SetCapture.restype = wintypes.HWND
user32.SystemParametersInfoW.argtypes = [
    wintypes.UINT,
    wintypes.UINT,
    wintypes.LPVOID,
    wintypes.UINT,
]
gdi32.GetDeviceCaps.argtypes = [wintypes.HDC, ctypes.c_int]
user32.PeekMessageW.argtypes = [
    ctypes.POINTER(wintypes.MSG),
    wintypes.HWND,
    wintypes.UINT,
    wintypes.UINT,
    wintypes.UINT,
]
user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.restype = LRESULT
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.CreateDIBSection.argtypes = [
    wintypes.HDC,
    ctypes.POINTER(BITMAPINFOHEADER),
    wintypes.UINT,
    ctypes.POINTER(ctypes.c_void_p),
    wintypes.HANDLE,
    wintypes.DWORD,
]
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HANDLE]
gdi32.SelectObject.restype = wintypes.HANDLE
gdi32.DeleteObject.argtypes = [wintypes.HANDLE]


def make_thread_dpi_aware() -> None:
    """Real pixels on this thread, so the window is sharp and lands where it was put."""
    try:
        user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(DPI_PER_MONITOR_V2))
    except AttributeError:  # before Windows 10 1607
        log.debug("This Windows has no per-thread DPI awareness")


def screen_scale() -> float:
    """1.0 at 100 percent scaling, 1.5 at 150, for the main screen as it is now.

    GetDpiForSystem would keep the value from when you signed in, whatever screen you plug in."""
    try:
        across, down = wintypes.UINT(), wintypes.UINT()
        main = wintypes.HMONITOR(
            user32.MonitorFromPoint(wintypes.POINT(0, 0), MONITOR_DEFAULTTOPRIMARY)
        )
        shcore = ctypes.windll.shcore
        if shcore.GetDpiForMonitor(main, 0, ctypes.byref(across), ctypes.byref(down)) == 0:
            return max(0.5, int(across.value) / 96)
        return max(0.5, int(user32.GetDpiForSystem()) / 96)
    except (AttributeError, OSError, TypeError, ValueError):
        return 1.0


def screen_width() -> int:
    return int(user32.GetSystemMetrics(SM_CXSCREEN))


def screen_height() -> int:
    return int(user32.GetSystemMetrics(SM_CYSCREEN))


def screen_use() -> str:
    """ "game" for a full-screen game or a presentation, which only questions may cover; "film"
    when anything else fills the screen; "" for an ordinary desktop."""
    state = ctypes.c_int(0)
    if shell32.SHQueryUserNotificationState(ctypes.byref(state)) != 0:
        return ""
    if state.value in (QUNS_RUNNING_D3D_FULL_SCREEN, QUNS_PRESENTATION_MODE):
        return "game"
    return "film" if state.value == QUNS_BUSY else ""


def animations_on() -> bool:
    """Windows' own switch: Settings, Accessibility, Visual effects, Animation effects."""
    on = wintypes.BOOL(True)
    if not user32.SystemParametersInfoW(SPI_GETCLIENTAREAANIMATION, 0, ctypes.byref(on), 0):
        return True
    return bool(on.value)


def refresh_rate() -> int:
    """How many pictures a second the main screen shows; 60 when Windows does not say."""
    screen = user32.GetDC(None)
    try:
        rate = int(gdi32.GetDeviceCaps(screen, VREFRESH))
    finally:
        user32.ReleaseDC(None, screen)
    return rate if rate >= 24 else 60  # 0 and 1 stand for "the default"


class LayeredWindow:
    def __init__(
        self,
        name: str,
        width: int,
        height: int,
        *,
        on_mouse: Callable[[str, int, int], None] | None = None,
        hide_from_capture: bool = True,
    ) -> None:
        self.width, self.height = width, height
        self._on_mouse = on_mouse  # "down", "up", or "lost", and where in the window
        self._corner = (0, 0)
        self._alpha = 255
        self._name = name
        self._instance = kernel32.GetModuleHandleW(None)
        # Kept on the object: Windows calls it for as long as the window lives, and ctypes would
        # free it as soon as nothing in Python pointed to it.
        self._proc = WNDPROC(self._message)
        self._class = WNDCLASSW(
            lpfnWndProc=self._proc,
            hInstance=self._instance,
            hCursor=user32.LoadCursorW(None, IDC_ARROW),
            lpszClassName=name,
        )
        if not user32.RegisterClassW(ctypes.byref(self._class)):
            raise ctypes.WinError(ctypes.get_last_error())
        self._extended = (
            WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TRANSPARENT
        )
        self.hwnd = user32.CreateWindowExW(
            self._extended,
            name,
            name,
            WS_POPUP,
            0,
            0,
            width,
            height,
            None,
            None,
            self._instance,
            None,
        )
        if not self.hwnd:
            error = ctypes.get_last_error()
            user32.UnregisterClassW(name, self._instance)
            raise ctypes.WinError(error)
        self.hidden_from_capture = bool(
            hide_from_capture and user32.SetWindowDisplayAffinity(self.hwnd, WDA_EXCLUDEFROMCAPTURE)
        )
        if hide_from_capture and not self.hidden_from_capture:
            log.warning("Windows did not keep %s out of screen captures", name)
        self._shown = False
        self._clickable = False
        self._make_bitmap()

    def _make_bitmap(self) -> None:
        header = BITMAPINFOHEADER(
            biSize=ctypes.sizeof(BITMAPINFOHEADER),
            biWidth=self.width,
            biHeight=-self.height,  # negative: the first row is the top one, like Pillow's
            biPlanes=1,
            biBitCount=32,
        )
        self._bits = ctypes.c_void_p()
        self._dc = gdi32.CreateCompatibleDC(None)
        self._bitmap = gdi32.CreateDIBSection(
            self._dc, ctypes.byref(header), 0, ctypes.byref(self._bits), None, 0
        )
        if not self._bitmap or not self._bits:
            raise ctypes.WinError(ctypes.get_last_error())
        self._before = gdi32.SelectObject(self._dc, self._bitmap)

    def _message(self, hwnd: int, message: int, wparam: int, lparam: int) -> int:
        if message == WM_MOUSEACTIVATE:
            return MA_NOACTIVATE  # a click must not take the focus from the app you are using
        if message == WM_TABLET_QUERYSYSTEMGESTURESTATUS:
            # A finger that stays down is holding a button, not asking for a right click.
            return TABLET_DISABLE_PRESSANDHOLD
        kinds = {
            WM_LBUTTONDOWN: "down",
            WM_LBUTTONDBLCLK: "down",
            WM_LBUTTONUP: "up",
            WM_CAPTURECHANGED: "lost",
        }
        if message in kinds and self._on_mouse is not None:
            kind = kinds[message]
            try:
                # The low and high halves are signed: the mouse can be left of or above the window.
                x, y = ctypes.c_short(lparam & 0xFFFF), ctypes.c_short((lparam >> 16) & 0xFFFF)
                self._on_mouse(kind, x.value, y.value)
                if kind == "down":
                    user32.SetCapture(hwnd)  # so that letting go elsewhere is noticed too
                elif kind == "up":
                    user32.ReleaseCapture()
            except Exception:
                log.exception("A click on %s failed", self._name)
            return 0
        return int(user32.DefWindowProcW(hwnd, message, wparam, lparam))

    def show(self, image: Image.Image | bytes, x: int, y: int) -> None:
        """Put a picture of exactly the window's size on the screen, its corner at x, y. Bytes are
        pixels as `pixels()` makes them."""
        if isinstance(image, bytes):
            if len(image) != self.width * self.height * 4:
                raise ValueError(f"{len(image)} bytes are not {(self.width, self.height)}")
            data = image
        else:
            if image.size != (self.width, self.height):
                raise ValueError(f"the picture is {image.size}, not {(self.width, self.height)}")
            data = pixels(image)
        ctypes.memmove(self._bits, data, len(data))
        self._corner = (x, y)
        self._put()
        if not self._shown:
            user32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE)
            self._shown = True

    def fade(self, share: float) -> None:
        """How much of its picture shows, now and later: 0 is nothing, 1 is all."""
        alpha = round(255 * min(1.0, max(0.0, share)))
        if alpha != self._alpha:
            self._alpha = alpha
            self._put()

    def _put(self) -> None:
        x, y = self._corner
        place, size, origin = (
            wintypes.POINT(x, y),
            wintypes.SIZE(self.width, self.height),
            wintypes.POINT(0, 0),
        )
        blend = BLENDFUNCTION(AC_SRC_OVER, 0, self._alpha, AC_SRC_ALPHA)
        screen = user32.GetDC(None)
        try:
            done = user32.UpdateLayeredWindow(
                self.hwnd,
                screen,
                ctypes.byref(place),
                ctypes.byref(size),
                self._dc,
                ctypes.byref(origin),
                0,
                ctypes.byref(blend),
                ULW_ALPHA,
            )
        finally:
            user32.ReleaseDC(None, screen)
        if not done:
            raise ctypes.WinError(ctypes.get_last_error())

    def hide(self) -> None:
        if self._shown:
            user32.ShowWindow(self.hwnd, SW_HIDE)
            self._shown = False

    def set_clickable(self, clickable: bool) -> None:
        """Take clicks on the picture's solid parts, or let every click through."""
        if clickable == self._clickable:
            return
        self._clickable = clickable
        style = self._extended & ~WS_EX_TRANSPARENT if clickable else self._extended
        user32.SetWindowLongW(self.hwnd, GWL_EXSTYLE, ctypes.c_int32(style).value)

    def cursor(self) -> tuple[int, int] | None:
        """Where the mouse is in the window, or None when it is elsewhere."""
        spot = wintypes.POINT()
        if not user32.GetCursorPos(ctypes.byref(spot)):
            return None
        x, y = spot.x - self._corner[0], spot.y - self._corner[1]
        return (x, y) if 0 <= x < self.width and 0 <= y < self.height else None

    def pump(self) -> None:
        """Handle the messages Windows has waiting for this window."""
        message = wintypes.MSG()
        while user32.PeekMessageW(ctypes.byref(message), None, 0, 0, PM_REMOVE):
            user32.TranslateMessage(ctypes.byref(message))
            user32.DispatchMessageW(ctypes.byref(message))

    def close(self) -> None:
        if not self.hwnd:
            return
        gdi32.SelectObject(self._dc, self._before)
        gdi32.DeleteObject(self._bitmap)
        gdi32.DeleteDC(self._dc)
        user32.DestroyWindow(self.hwnd)
        user32.UnregisterClassW(self._name, self._instance)
        self.hwnd = 0
