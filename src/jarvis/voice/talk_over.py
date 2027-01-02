"""Talking over Jarvis (ADR-177): it hears you while it speaks, pauses, and decides.

It listens through a microphone that Windows has taken the PC's own sound out of
(platform/speech_mic.py). When somebody starts to talk, the voice pauses at once, so that the
rest is heard well. "Stop", or something that was meant for Jarvis, ends the talking. Anything
else was not for it, and it goes on a little before where it paused.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
from collections import deque
from collections.abc import AsyncGenerator, Awaitable, Callable
from typing import Any, Protocol

from rapidfuzz.fuzz import partial_ratio

from jarvis.voice.audio import FRAME_MS, Audio
from jarvis.voice.endpoint import Endpoint, Endpointer
from jarvis.voice.phrases import normalize

log = logging.getLogger(__name__)

SETTLES_FRAMES = 6  # half a second in which the echo is learned by whoever takes it out
SURE = 0.6  # chance of speech; more than usual, for what is left of the echo
ONSET, OF = 3, 4  # frames with speech before it pauses: a quarter of a second
LEAD_FRAMES = 8
PAUSE_MS = 500
LONGEST_S = 6.0
OWN_WORDS = 85  # per cent alike
ENOUGH = 2  # pauses for nothing in one answer; then it talks to its end


def echoes(heard: str, saying: str) -> bool:
    """Whether these are only Jarvis's own words, come back through the microphone."""
    words, said = normalize(heard), normalize(saying)
    return words in said or (len(words.split()) > 2 and partial_ratio(words, said) >= OWN_WORDS)


Record = Callable[[str | None, threading.Event, Callable[[Audio], None]], bool]


def _record(name: str | None, stop: threading.Event, give: Callable[[Audio], None]) -> bool:
    from jarvis.platform.speech_mic import record

    return record(name, stop, give)


class Pausable(Protocol):
    def pause(self) -> None: ...

    def resume(self) -> None: ...


class Detector(Protocol):
    def load(self) -> None: ...

    def probability(self, frame: Audio) -> float: ...

    def reset(self) -> None: ...


class SpeechMic:
    """Frames of that microphone for as long as somebody reads them."""

    def __init__(self, name: str | int | None = None, record: Record | None = None) -> None:
        self._name = name
        self._record = record
        self._told = False

    async def frames(self) -> AsyncGenerator[Audio]:
        """Ends at once when this PC leaves the echo in."""
        name = self._name
        if isinstance(name, int):
            return  # a number of the other audio library says nothing here
        record = self._record or _record
        loop, stop = asyncio.get_running_loop(), threading.Event()
        queue: asyncio.Queue[Audio | None] = asyncio.Queue()

        def give(frame: Audio | None) -> None:
            with contextlib.suppress(RuntimeError):  # the program is ending
                loop.call_soon_threadsafe(queue.put_nowait, frame)

        def run() -> None:
            try:
                if not record(name, stop, give) and not self._told:
                    self._told = True
                    log.info("Windows leaves the echo in here, so talking over Jarvis is off")
            except Exception as exc:
                log.debug("No microphone without the echo: %r", exc)
            finally:
                give(None)

        threading.Thread(target=run, name="jarvis-speech-mic", daemon=True).start()
        try:
            while (frame := await queue.get()) is not None:
                yield frame
        finally:
            stop.set()


class TalkOver:
    def __init__(self, mic: SpeechMic, detector: Detector) -> None:
        self._mic = mic
        self._detector = detector

    async def listen(
        self,
        voice: Pausable,
        recording: Callable[[], Any],
        meant: Callable[[Any], Awaitable[bool]],
    ) -> None:
        """Runs while Jarvis speaks, until it is cancelled or `meant` says that the words were for
        Jarvis. `recording` makes what the words are fed to (voice/live.py)."""
        lead: deque[tuple[Audio, float]] = deque(maxlen=LEAD_FRAMES)
        live: Any = None
        ends: Endpointer | None = None
        seen = wrong = 0
        paused = False
        await asyncio.to_thread(self._detector.load)
        self._detector.reset()
        frames = self._mic.frames()
        try:
            async for frame in frames:
                chance = self._detector.probability(frame)
                seen += 1
                if live is None:
                    lead.append((frame, chance))
                    recent = [one >= SURE for _, one in lead][-OF:]
                    if seen <= SETTLES_FRAMES or not recent[-1] or sum(recent) < ONSET:
                        continue
                    voice.pause()
                    paused = True
                    live = recording()
                    ends = Endpointer(
                        FRAME_MS, end_silence_ms=PAUSE_MS, max_ms=int(LONGEST_S * 1000)
                    )
                    for earlier, its_chance in lead:
                        live.feed(earlier, its_chance)
                        ends.feed(its_chance)
                    continue
                assert ends is not None
                live.feed(frame, chance)
                verdict = ends.feed(chance)
                if verdict is Endpoint.CONTINUE:
                    continue
                said, live = live, None
                if verdict is not Endpoint.DONE:
                    said.cancel()  # nobody gives a command that long
                elif await meant(said):
                    paused = False  # and it stays quiet
                    return
                voice.resume()
                paused = False
                wrong += 1
                if wrong >= ENOUGH:
                    return
                lead.clear()
        finally:
            await frames.aclose()
            if live is not None:
                live.cancel()
            if paused:
                voice.resume()
