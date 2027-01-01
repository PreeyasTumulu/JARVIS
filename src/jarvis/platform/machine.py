"""What this PC can run: memory, graphics card, and free disk space (ADR-182)."""

from __future__ import annotations

import ctypes
import logging
import shutil
from dataclasses import dataclass
from pathlib import Path

from jarvis.platform.pc import MEMORYSTATUSEX, kernel32

log = logging.getLogger(__name__)

_CARDS = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
GB = 1024**3


@dataclass(frozen=True)
class Machine:
    memory_gb: float
    card: str  # the graphics card with the most memory of its own, "" when Windows names none
    card_gb: float
    free_gb: float  # where models go

    @property
    def nvidia(self) -> bool:
        return "nvidia" in self.card.casefold()


def _cards() -> list[tuple[float, str]]:
    """Every graphics driver's memory and name, as Windows noted them when it was installed."""
    import winreg

    found = []
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _CARDS) as cards:
        for at in range(winreg.QueryInfoKey(cards)[0]):
            try:
                with winreg.OpenKey(cards, winreg.EnumKey(cards, at)) as card:
                    size = winreg.QueryValueEx(card, "HardwareInformation.qwMemorySize")[0]
                    found.append((int(size) / GB, str(winreg.QueryValueEx(card, "DriverDesc")[0])))
            except (OSError, TypeError, ValueError):
                continue  # "Properties" and virtual displays
    return found


def measure(folder: Path) -> Machine:
    memory = MEMORYSTATUSEX(dwLength=ctypes.sizeof(MEMORYSTATUSEX))
    if not kernel32.GlobalMemoryStatusEx(ctypes.byref(memory)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        size, name = max(_cards(), default=(0.0, ""))
    except OSError:
        log.info("Windows says nothing about graphics cards", exc_info=True)
        size, name = 0.0, ""
    while not folder.exists():
        folder = folder.parent
    free = shutil.disk_usage(folder).free
    return Machine(memory.ullTotalPhys / GB, name, size, free / 1e9)
