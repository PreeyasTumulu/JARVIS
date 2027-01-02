"""The recycle bin: how much is in it, and emptying it, through the shell's own functions."""

from __future__ import annotations

import ctypes
from ctypes import wintypes

_NO_QUESTION, _NO_WINDOW, _NO_SOUND = 0x1, 0x2, 0x4
_EMPTY_ALREADY = 0x8000FFFF - (1 << 32)  # E_UNEXPECTED, which is how an empty bin answers


class _Info(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("i64Size", ctypes.c_int64),
        ("i64NumItems", ctypes.c_int64),
    ]


def holds() -> tuple[int, int]:
    """(how many files and folders, how many bytes), over all drives."""
    info = _Info()
    info.cbSize = ctypes.sizeof(_Info)
    result = ctypes.windll.shell32.SHQueryRecycleBinW(None, ctypes.byref(info))
    if result != 0:
        raise OSError(f"Windows did not say what is in the recycle bin ({result & 0xFFFFFFFF:#x})")
    return int(info.i64NumItems), int(info.i64Size)


def empty() -> None:
    flags = _NO_QUESTION | _NO_WINDOW | _NO_SOUND  # Jarvis has asked already
    result = ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, flags)
    if result not in (0, _EMPTY_ALREADY):
        raise OSError(f"Windows did not empty the recycle bin ({result & 0xFFFFFFFF:#x})")
