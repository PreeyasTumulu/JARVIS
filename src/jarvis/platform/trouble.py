"""Why Jarvis did not start, in a window.

Started from the Start menu or at login it has no console, so what it printed went nowhere: after
a typing mistake in the settings file it was simply gone.
"""

from __future__ import annotations

import ctypes
import subprocess
from pathlib import Path

_OK, _YES_NO, _WARNING, _IN_FRONT = 0x0, 0x4, 0x30, 0x10000
_YES = 6


def show(text: str, file: Path | None = None) -> None:
    """Stays until you have read it. With a file, Yes opens that in Notepad."""
    buttons = _OK if file is None else _YES_NO
    if file is not None:
        text += f"\n\nOpen {file.name} now?"
    pressed = ctypes.windll.user32.MessageBoxW(None, text, "Jarvis", buttons | _WARNING | _IN_FRONT)
    if file is not None and pressed == _YES:
        subprocess.Popen(["notepad.exe", str(file)], close_fds=True)
