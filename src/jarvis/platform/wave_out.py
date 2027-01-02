"""Sound to the speakers, a whole sentence at a time (ADR-204).

Windows gets all of the sentence at once and plays it to its end by itself. Handed over in pieces
of 50 ms, every piece had to wait for its turn among everything else Jarvis does, and while an app
was opening some came too late: the voice broke in the middle of a word.

One `WaveOut` is one sound, used by the one thread that made it.
"""

from __future__ import annotations

import ctypes
from ctypes import POINTER, Structure, byref, c_void_p, sizeof, wintypes
from typing import Any, ClassVar

import numpy as np
import numpy.typing as npt

WHATEVER_WINDOWS_USES = 0xFFFFFFFF  # also when that changes in the middle: headphones plugged in
PCM, DONE, IN_SAMPLES = 1, 0x1, 0x2
FADE_S = 0.3  # Windows has the next 0.1 to 0.15 s already, so a change begins somewhere in this


class _Format(Structure):
    _pack_ = 1
    _fields_: ClassVar = [
        ("tag", wintypes.WORD),
        ("channels", wintypes.WORD),
        ("rate", wintypes.DWORD),
        ("bytes_per_s", wintypes.DWORD),
        ("align", wintypes.WORD),
        ("bits", wintypes.WORD),
        ("extra", wintypes.WORD),
    ]


class _Header(Structure):
    _fields_: ClassVar = [
        ("data", c_void_p),
        ("length", wintypes.DWORD),
        ("recorded", wintypes.DWORD),
        ("user", c_void_p),
        ("flags", wintypes.DWORD),
        ("loops", wintypes.DWORD),
        ("next", c_void_p),
        ("reserved", c_void_p),
    ]


class _Time(Structure):
    _fields_: ClassVar = [("kind", wintypes.UINT), ("value", wintypes.DWORD * 2)]


def _library() -> Any:
    winmm = ctypes.WinDLL("winmm")
    handle = wintypes.HANDLE
    winmm.waveOutOpen.argtypes = [
        POINTER(handle), wintypes.UINT, POINTER(_Format), c_void_p, c_void_p, wintypes.DWORD,
    ]  # fmt: skip
    for name in ("waveOutPrepareHeader", "waveOutWrite", "waveOutUnprepareHeader"):
        getattr(winmm, name).argtypes = [handle, POINTER(_Header), wintypes.UINT]
    winmm.waveOutGetPosition.argtypes = [handle, POINTER(_Time), wintypes.UINT]
    for name in ("waveOutReset", "waveOutClose"):
        getattr(winmm, name).argtypes = [handle]
    return winmm


def _checked(result: int) -> None:
    if result:
        raise OSError(f"Windows could not play the sound (waveOut error {result})")


class WaveOut:
    """Starts to play at once. `close` ends it, wherever it is."""

    def __init__(self, samples: npt.NDArray[np.int16], sample_rate: int) -> None:
        self._winmm = _library()
        self._sound = np.ascontiguousarray(samples, dtype=np.int16)
        self._playing = self._sound.copy()  # what Windows reads, until it is done
        self._rate = sample_rate
        self._level = 1.0
        self._handle = wintypes.HANDLE()
        form = _Format(PCM, 1, sample_rate, 2 * sample_rate, 2, 16, 0)
        _checked(
            self._winmm.waveOutOpen(
                byref(self._handle), WHATEVER_WINDOWS_USES, byref(form), None, None, 0
            )
        )
        self._header = _Header(self._playing.ctypes.data, self._playing.nbytes)
        try:
            for step in (self._winmm.waveOutPrepareHeader, self._winmm.waveOutWrite):
                _checked(step(self._handle, byref(self._header), sizeof(_Header)))
        except OSError:
            self.close()
            raise

    @property
    def done(self) -> bool:
        return bool(self._header.flags & DONE)

    def _played(self) -> int:
        at = _Time(IN_SAMPLES)
        failed = self._winmm.waveOutGetPosition(self._handle, byref(at), sizeof(_Time))
        return 0 if failed or at.kind != IN_SAMPLES else int(at.value[0])

    def level(self, wanted: float) -> None:
        """Louder or quieter from here on, without a gap: what is not played yet is changed where
        it lies."""
        start = self._played()
        rest = self._sound[start:]
        change = np.full(len(rest), wanted, np.float32)
        fade = min(len(rest), int(FADE_S * self._rate))
        change[:fade] = np.linspace(self._level, wanted, fade, dtype=np.float32)
        self._playing[start:] = (rest * change).astype(np.int16)
        self._level = wanted

    def close(self) -> None:
        self._winmm.waveOutReset(self._handle)
        self._winmm.waveOutUnprepareHeader(self._handle, byref(self._header), sizeof(_Header))
        self._winmm.waveOutClose(self._handle)
