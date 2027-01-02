"""Microphone input and speaker output.

Input is 16 kHz mono int16 in 80 ms frames (1280 samples), the frame size openWakeWord expects.
sounddevice delivers frames on its own thread; they are handed to asyncio thread-safely.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
import time
from typing import Any

import numpy as np
import numpy.typing as npt

log = logging.getLogger(__name__)

SAMPLE_RATE = 16_000
FRAME_SAMPLES = 1280  # 80 ms
FRAME_MS = FRAME_SAMPLES * 1000 // SAMPLE_RATE

Audio = npt.NDArray[np.int16]

# PortAudio opens, closes, and lists devices one at a time, and listing the devices again frees
# every open stream. Closing one of those afterwards frees it twice, which ends the whole program
# (ADR-140). So Jarvis's streams are opened and closed here, and counted. What Jarvis says does not
# go through PortAudio any more (ADR-204).
_library = threading.Lock()
_streams: list[Any] = []


def _open_stream(kind: str, **settings: Any) -> Any:
    """A running `InputStream`. It ends with `_close_stream`."""
    import sounddevice as sd

    with _library:
        stream = getattr(sd, kind)(**settings)
        try:
            stream.start()
        except Exception:
            with contextlib.suppress(Exception):
                stream.close()
            raise
        _streams.append(stream)
    return stream


def _close_stream(stream: Any) -> None:
    with contextlib.suppress(Exception):
        stream.stop()
    with _library:
        with contextlib.suppress(Exception):
            stream.close()
        if stream in _streams:
            _streams.remove(stream)


class MicStream:
    """The microphone as an async source of frames. Open only while Jarvis needs it."""

    def __init__(self, device: str | int | None = None, max_queued_frames: int = 250) -> None:
        self._device = device
        self._queue: asyncio.Queue[Audio | None] = asyncio.Queue(maxsize=max_queued_frames)
        self._stream: Any = None
        self._loop: asyncio.AbstractEventLoop | None = None

    @property
    def active(self) -> bool:
        return self._stream is not None

    @property
    def delay_s(self) -> float:
        """How late the driver hands sound over, as it says itself."""
        latency = getattr(self._stream, "latency", 0.0)
        return float(latency) if isinstance(latency, int | float) else 0.0

    async def start(self) -> None:
        if self._stream is not None:
            return
        self._loop = asyncio.get_running_loop()
        self.drain()
        self._stream = _open_stream(
            "InputStream",
            samplerate=SAMPLE_RATE,
            channels=1,
            dtype="int16",
            blocksize=FRAME_SAMPLES,
            device=resolve_input_device(self._device),
            callback=self._on_audio,
        )

    async def stop(self) -> None:
        stream, self._stream = self._stream, None
        if stream is not None:
            await asyncio.to_thread(_close_stream, stream)
        self._put(None)  # wakes up any reader so it can exit

    async def restart(self) -> None:
        """Reopen a stream that stopped sending audio (sleep and resume, a device change).

        PortAudio lists devices once, so the list is refreshed first: a microphone that came
        back under a new index, or appeared after login, is found again.
        """
        stream, self._stream = self._stream, None
        if stream is not None:
            await asyncio.to_thread(_close_stream, stream)
        await asyncio.to_thread(refresh_devices)
        await self.start()

    async def read(self) -> Audio | None:
        """The next frame, or None once the stream has stopped."""
        return await self._queue.get()

    def drain(self) -> None:
        while not self._queue.empty():
            self._queue.get_nowait()

    def _on_audio(self, indata: Any, frames: int, time_info: Any, status: Any) -> None:
        if status:
            log.debug("Microphone status: %s", status)
        frame = np.asarray(indata[:, 0], dtype=np.int16).copy()
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._put, frame)

    def _put(self, frame: Audio | None) -> None:
        if self._queue.full():
            self._queue.get_nowait()  # drop the oldest frame rather than block the audio thread
        self._queue.put_nowait(frame)


LOOK_S = 0.02  # how soon it notices that it should stop, or speak more quietly
QUIETER = 0.3
LATE_S = 3.0  # a sound that takes this much longer than it is has lost its speakers


class AudioPlayer:
    """Plays int16 audio, and can be stopped almost instantly.

    Windows gets the whole sound at once (platform/wave_out.py). However busy Jarvis is, nothing
    it does can tear a hole in a sentence (ADR-204)."""

    def __init__(self) -> None:
        self._stop = threading.Event()
        self._quieter = False
        self._lock = threading.Lock()

    def play(self, samples: Audio, sample_rate: int) -> bool:
        """Blocking. Returns False if playback was stopped early."""
        from jarvis.platform.wave_out import WaveOut

        if not len(samples):
            return True
        with self._lock:
            self._stop.clear()
            late = time.monotonic() + len(samples) / sample_rate + LATE_S
            sound, quieter = WaveOut(samples, sample_rate), False
            try:
                while not sound.done:
                    if self._quieter is not quieter:
                        quieter = self._quieter
                        sound.level(QUIETER if quieter else 1.0)
                    if self._stop.wait(LOOK_S):
                        return False
                    if time.monotonic() > late:
                        log.warning("The speakers took the sound and did not play it to its end")
                        return True
            finally:
                sound.close()
        return True

    def stop(self) -> None:
        self._stop.set()
        self._quieter = False

    def quieter(self) -> None:
        """It goes on, more quietly, until `louder` or `stop`."""
        self._quieter = True

    def louder(self) -> None:
        self._quieter = False


def tone(freq_hz: float, ms: int, *, volume: float = 0.2, rate: int = 22_050) -> Audio:
    """A short sine tone with soft edges, used for listening cues."""
    count = int(rate * ms / 1000)
    t = np.arange(count) / rate
    wave = np.sin(2 * np.pi * freq_hz * t) * volume
    fade = min(count // 4, int(rate * 0.01))
    if fade:
        ramp = np.linspace(0.0, 1.0, fade)
        wave[:fade] *= ramp
        wave[-fade:] *= ramp[::-1]
    return (wave * 32767).astype(np.int16)


class Earcons:
    """Tiny sounds that tell you Jarvis started or stopped listening."""

    RATE = 22_050

    def __init__(self, player: AudioPlayer, enabled: bool = True) -> None:
        self._player = player
        self._enabled = enabled
        self._listen = np.concatenate([tone(660, 70), tone(880, 90)])
        self._done = np.concatenate([tone(880, 60), tone(587, 90)])
        two = np.concatenate([tone(784, 160, volume=0.35), tone(1047, 240, volume=0.35)])
        rest = np.zeros(int(self.RATE * 0.16), np.int16)
        self._alarm = np.concatenate([two, rest, two, rest, two])

    async def listening(self) -> None:
        await self._play(self._listen)

    async def cancelled(self) -> None:
        await self._play(self._done)

    async def alarm(self) -> None:
        await self._play(self._alarm, always=True)

    async def _play(self, samples: Audio, *, always: bool = False) -> None:
        if self._enabled or always:
            try:
                await asyncio.to_thread(self._player.play, samples, self.RATE)
            except Exception:
                log.debug("Earcon playback failed", exc_info=True)


SILENT_RMS = 2.0  # a real microphone always picks up some noise; this is digital silence


async def microphone_level(device: str | int | None, seconds: float = 0.6) -> float:
    """Open the microphone briefly and return its loudness (RMS), for a startup check."""
    mic = MicStream(device)
    await mic.start()
    try:
        frames: list[Audio] = []
        for _ in range(max(2, int(seconds * 1000 / FRAME_MS))):
            frame = await asyncio.wait_for(mic.read(), timeout=2)
            if frame is not None:
                frames.append(frame)
    finally:
        await mic.stop()
    return rms(np.concatenate(frames[1:] or frames)) if frames else 0.0


def rms(audio: Audio) -> float:
    if len(audio) == 0:
        return 0.0
    return float(np.sqrt(np.mean(audio.astype(np.float64) ** 2)))


PREFERRED_HOST_API = "MME"  # resamples to 16 kHz for us; WASAPI often rejects that rate


def refresh_devices() -> bool:
    """Make PortAudio list the audio devices again (it caches them when first loaded).

    This closes PortAudio, and with it every stream, so nothing happens while one is open. False
    then.
    """
    import sounddevice as sd

    with _library:
        if _streams:
            log.info("The audio devices are in use; listing them again later")
            return False
        sd._terminate()
        sd._initialize()
    return True


def list_input_devices() -> list[tuple[int, str, bool]]:
    """(index, name, is_default) for microphones, one entry per device (MME host API)."""
    import sounddevice as sd

    apis = sd.query_hostapis()
    default_input = sd.default.device[0]
    return [
        (index, str(device["name"]), index == default_input)
        for index, device in enumerate(sd.query_devices())
        if device["max_input_channels"] > 0
        and apis[device["hostapi"]]["name"] == PREFERRED_HOST_API
    ]


def has_microphone() -> bool:
    """Whether Windows has any at the moment. Not being able to tell counts as yes: then opening it
    says what is wrong."""
    import sounddevice as sd

    try:
        return any(device["max_input_channels"] > 0 for device in sd.query_devices())
    except Exception:
        return True


def resolve_input_device(spec: str | int | None) -> int | None:
    """Turn a config value (index, part of a name, or None for the default) into a device index.

    Every microphone appears once per Windows audio API, so a plain name is ambiguous for
    sounddevice. Prefer the MME entry, which accepts 16 kHz directly.
    """
    if spec is None or isinstance(spec, int):
        return spec
    import sounddevice as sd

    apis = sd.query_hostapis()
    wanted = spec.casefold()
    matches = [
        (apis[device["hostapi"]]["name"] != PREFERRED_HOST_API, index)
        for index, device in enumerate(sd.query_devices())
        if device["max_input_channels"] > 0 and wanted in str(device["name"]).casefold()
    ]
    if not matches:
        raise ValueError(f"No microphone matches '{spec}'. Run: uv run jarvis voice --list-devices")
    return min(matches)[1]
