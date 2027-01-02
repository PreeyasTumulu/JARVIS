"""Piper text to speech (optional extra, GPL-3.0, never bundled; see ADR-006).

Speaks sentence by sentence: the next sentence is synthesized while the current one plays, and
stop() cuts playback within about 20 ms.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import threading
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import numpy as np

from jarvis.core.plain_text import whole
from jarvis.voice.audio import Audio, AudioPlayer
from jarvis.voice.models import ensure_piper_voice

log = logging.getLogger(__name__)

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
_PART_END = re.compile(r"(?<=[;:])\s+")
LONG_PART = 80  # letters, over 5 s of speech


def split_sentences(text: str, min_chars: int = 20) -> list[str]:
    """Split into sentences, merging very short ones so speech does not sound choppy. Inside a
    sentence it is only split after a long part: the next has to be ready when that one ends, and
    on a busy PC that takes over a second."""
    merged: list[str] = []
    for sentence in _SENTENCE_END.split(text.strip()):
        for number, piece in enumerate(_PART_END.split(sentence)):
            enough = LONG_PART if number else min_chars
            if merged and len(merged[-1]) < enough:
                merged[-1] = f"{merged[-1]} {piece}"
            elif piece:
                merged.append(piece)
    return merged


class PiperTTS:
    def __init__(
        self,
        voice: str,
        models_dir: Path,
        *,
        speed: float = 1.0,
        player: AudioPlayer | None = None,
    ) -> None:
        self._voice_name = voice
        self._models_dir = models_dir
        self._speed = speed
        self._player = player or AudioPlayer()
        self._voice: Any = None
        self._load_lock = threading.Lock()
        self._generation = 0  # bumped by stop() so an in-progress speak() gives up

    def load(self) -> None:
        with self._load_lock:
            if self._voice is not None:
                return
            from piper import PiperVoice

            path = ensure_piper_voice(self._models_dir, self._voice_name)
            self._voice = PiperVoice.load(path)

    def synthesize(self, text: str) -> tuple[Audio, int]:
        """Blocking. Returns (int16 samples, sample rate)."""
        self.load()
        from piper import SynthesisConfig

        config = SynthesisConfig(length_scale=1.0 / self._speed)
        chunks = list(self._voice.synthesize(whole(text), syn_config=config))
        if not chunks:
            return np.zeros(0, dtype=np.int16), 22_050
        audio = np.concatenate([chunk.audio_int16_array for chunk in chunks]).astype(np.int16)
        return audio, int(chunks[0].sample_rate)

    async def speak(self, text: str) -> None:
        sentences = split_sentences(text)
        if not sentences:
            return
        generation = self._generation
        pending = asyncio.ensure_future(asyncio.to_thread(self.synthesize, sentences[0]))
        try:
            for index in range(len(sentences)):
                audio, rate = await pending
                if index + 1 < len(sentences):
                    pending = asyncio.ensure_future(
                        asyncio.to_thread(self.synthesize, sentences[index + 1])
                    )
                if generation != self._generation:
                    return
                finished = await asyncio.to_thread(self._player.play, audio, rate)
                if not finished or generation != self._generation:
                    return
        except asyncio.CancelledError:
            self._player.stop()
            raise
        finally:
            if not pending.done():
                pending.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await pending

    async def speak_stream(self, sentences: AsyncIterator[str]) -> float | None:
        """Speak sentences as the model writes them; the time the first audio started.

        One task makes audio from each sentence as it arrives while this one plays the audio
        already made, so the next sentence is usually ready when the current one ends.
        """
        generation = self._generation
        made: asyncio.Queue[tuple[Audio, int] | None] = asyncio.Queue()

        async def make() -> None:
            try:
                async for sentence in sentences:
                    for piece in split_sentences(sentence):
                        if generation != self._generation:
                            return
                        made.put_nowait(await asyncio.to_thread(self.synthesize, piece))
            finally:
                made.put_nowait(None)

        maker = asyncio.ensure_future(make())
        first: float | None = None
        try:
            while (item := await made.get()) is not None:
                if generation != self._generation:
                    break
                if first is None:
                    first = time.perf_counter()
                finished = await asyncio.to_thread(self._player.play, *item)
                if not finished or generation != self._generation:
                    break
        except asyncio.CancelledError:
            self._player.stop()
            raise
        finally:
            if not maker.done():
                maker.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await maker
        return first

    def quieter(self) -> None:
        """Somebody talks as well. It goes on, more quietly, until `louder` or `stop`."""
        self._player.quieter()

    def louder(self) -> None:
        self._player.louder()

    async def stop(self) -> None:
        self._generation += 1
        self._player.stop()
