"""What the PC is playing, as microphone-like frames: the other side of a call.

Windows can record its own output (WASAPI loopback). SoundCard (BSD-3-Clause) does that part; it
belongs to the `voice` extra. When you plug in headphones in the middle of a call, the recording
moves to them, as the call does. Everything happens on one thread of its own, because recording
blocks and Windows ties the audio objects to the thread that made them (ADR-118).

Only the notetaker uses this, only while it runs, and the sound itself is never stored.
"""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
import warnings
from collections.abc import Callable
from typing import Any

import numpy as np

from jarvis.voice.audio import FRAME_SAMPLES, SAMPLE_RATE, Audio

log = logging.getLogger(__name__)

START_WAIT_S = 5.0
LOOK_EVERY = 25  # frames (2 s): are these still the speakers Windows uses?
REOPEN_S = 1.0


_windows_audio = threading.local()


def _soundcard() -> Any:
    """SoundCard, ready to use on this thread.

    The order matters. SoundCard sets Windows' COM up on the thread that imports it, and takes it
    for an error when that was done already; every later thread has to do it by itself."""
    import soundcard

    if sys.platform == "win32" and not getattr(_windows_audio, "ready", False):
        ctypes.windll.ole32.CoInitializeEx(None, 0)
        _windows_audio.ready = True
    return soundcard


def _open_default() -> Any:
    """A recorder for whatever the PC plays through its default speakers."""
    soundcard = _soundcard()
    speaker = soundcard.default_speaker()
    source = soundcard.get_microphone(str(speaker.id), include_loopback=True)
    return source.recorder(samplerate=SAMPLE_RATE, channels=1, blocksize=FRAME_SAMPLES)


def _default_id() -> str:
    return str(_soundcard().default_speaker().id)


class SystemAudio:
    """Hands every 80 ms of the PC's sound to `on_frame`, on its own thread."""

    def __init__(
        self, opener: Callable[[], Any] = _open_default, current: Callable[[], str] = _default_id
    ) -> None:
        self._opener = opener
        self._current = current
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._thread: threading.Thread | None = None
        self.error: Exception | None = None

    def start(self, on_frame: Callable[[Audio], None]) -> bool:
        """Blocking, for a moment. False when this PC's sound cannot be recorded; `error` says
        why, and the notes then hold only what the microphone hears."""
        self._thread = threading.Thread(
            target=self._run, args=(on_frame,), name="jarvis-system-audio", daemon=True
        )
        self._thread.start()
        self._ready.wait(START_WAIT_S)
        return self._ready.is_set() and self.error is None

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)

    def _run(self, on_frame: Callable[[Audio], None]) -> None:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")  # "data discontinuity": a gap, not a problem
                while not self._stop.is_set():
                    try:
                        self._record(on_frame)
                    except Exception as exc:
                        if not self._ready.is_set():
                            raise
                        # It worked before: the headphones were unplugged. Others take over.
                        log.info("The PC's sound stopped (%s); opening it again", exc)
                        self._stop.wait(REOPEN_S)
        except Exception as exc:  # no speakers, another format, SoundCard missing
            self.error = exc
            log.warning("The PC's sound cannot be recorded: %s", exc)
        finally:
            self._ready.set()

    def _record(self, on_frame: Callable[[Audio], None]) -> None:
        """Until it is stopped, or Windows plays through something else."""
        speakers = self._current()
        with self._opener() as recorder:
            self._ready.set()
            count = 0
            while not self._stop.is_set():
                samples = recorder.record(numframes=FRAME_SAMPLES)
                mono = np.asarray(samples, dtype=np.float32).reshape(FRAME_SAMPLES, -1)
                frame = np.clip(mono.mean(axis=1), -1.0, 1.0) * 32767
                on_frame(frame.astype(np.int16))
                count += 1
                if count % LOOK_EVERY == 0 and self._current() != speakers:
                    log.info("Windows plays through other speakers now; following them")
                    return
