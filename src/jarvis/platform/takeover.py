"""Notices when you take the mouse or keyboard back while Jarvis works in an app.

Windows keeps one time stamp for the last input of any kind, Jarvis's own included. So Jarvis
marks the moment after each of its actions, and any newer input is yours. Small mouse movements
(a bumped desk) do not count; a key, a click, or a real movement does. No keyboard hook is used:
this sees that something was pressed, never what.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)

NUDGE_PX = 24


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = (("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD))


def last_input() -> int:
    """The tick of the last keyboard or mouse input in this session."""
    info = LASTINPUTINFO(cbSize=ctypes.sizeof(LASTINPUTINFO))
    if not user32.GetLastInputInfo(ctypes.byref(info)):
        raise ctypes.WinError(ctypes.get_last_error())
    return int(info.dwTime)


def pointer_position() -> tuple[int, int]:
    point = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(point))
    return int(point.x), int(point.y)


class Takeover:
    def __init__(self) -> None:
        self._tick = 0
        self._spot = (0, 0)
        self.mark()

    def mark(self) -> None:
        """Everything up to now was Jarvis, or you answering its question."""
        self._tick = last_input()
        self._spot = pointer_position()

    def taken(self) -> bool:
        tick = last_input()
        if tick == self._tick:
            return False
        x, y = pointer_position()
        moved = max(abs(x - self._spot[0]), abs(y - self._spot[1]))
        if 0 < moved < NUDGE_PX:
            self._tick = tick  # a nudge; keep measuring from where the pointer was
            return False
        return True  # a real movement, or input without movement: a key, a click, the wheel
