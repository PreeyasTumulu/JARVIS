"""Five sentences, and Jarvis knows your voice (ADR-172).

You read them from the screen, one after each beep, in the way you talk to Jarvis anyway. Four begin
with "Hey Jarvis", which also teaches the wake word how you say it (voice/wake_training.py). The
fifth says "yes" three times: the word that allows something risky is short, and a short word is
told apart far better when it was among the recordings (docs/benchmarks/voice-check.md).

A sentence that was too quiet, was something else, or came from somebody else is asked for again.
Nothing changes before all five are there, and saying "stop" ends it.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from typing import TYPE_CHECKING

import numpy as np
from rapidfuzz import fuzz

from jarvis.core.events import Event, ReadAloud
from jarvis.voice.audio import SAMPLE_RATE, Audio, rms
from jarvis.voice.known_voice import KnownVoice
from jarvis.voice.phrases import normalize, strip_wake_word

if TYPE_CHECKING:
    from jarvis.voice.session import Answer, VoiceSession

log = logging.getLogger(__name__)

SENTENCES = (
    "Hey Jarvis, what is the weather like tomorrow morning?",
    "Hey Jarvis, open the chat with Karthik and read the last message.",
    "Hey Jarvis, remind me to call the bank at half past five.",
    "Hey Jarvis, play some music and turn the volume down.",
    "Yes. Yes, please. Yes, go ahead, that is what I want.",
)
TRIES = 3
ENOUGH_S = 1.0
QUIET_RMS = 150.0  # the speech in it; below this it is mostly the room
RIGHT_WORDS = 60  # out of 100; Whisper does not get every word of everybody right

INTRO = "Read the sentence on the screen after the beep, the way you normally talk. There are five."
NO_MODEL = (
    "I could not get the voice model. It is 26 megabytes and I need it once, so please check the "
    "internet connection and try again."
)
UNHEARD = "I didn't hear you. Once more, after the beep."
TOO_QUIET = "That was very quiet. Come a little closer, and once more."
OTHER_WORDS = "That was something else. Please read the sentence on the screen."
OTHER_VOICE = "That sounded like somebody else. Once more, please."


class NotLearned(RuntimeError):
    """In words to say. What was known before is still known."""


class MyVoice:
    def __init__(
        self,
        session: VoiceSession,
        voice: KnownVoice,
        publish: Callable[[Event], Awaitable[None]],
        *,
        teach_wake_word: Callable[[Sequence[Audio]], None] | None = None,
        aloud: bool = False,
    ) -> None:
        self._session = session
        self._voice = voice
        self._publish = publish
        self._teach = teach_wake_word  # blocking, some seconds
        self._aloud = aloud  # nothing shows the sentence: say it first
        self._teaching: asyncio.Task[None] | None = None

    @property
    def known(self) -> bool:
        return self._voice.known

    async def learn(self) -> None:
        """Raises NotLearned, with everything as it was."""
        try:
            await asyncio.to_thread(self._voice.get_model)
        except Exception as exc:
            log.warning("The voice model could not be fetched: %s", exc)
            raise NotLearned(NO_MODEL) from exc
        said: list[Answer] = []
        prints: list[np.ndarray] = []
        try:
            for number, sentence in enumerate(SENTENCES, start=1):
                await self._publish(ReadAloud(sentence, number, len(SENTENCES)))
                answer, row = await self._read(sentence, prints, INTRO if number == 1 else "")
                said.append(answer)
                prints.append(row)
        finally:
            await self._publish(ReadAloud("", 0, 0))
        await asyncio.to_thread(self._voice.learn, [one.sound for one in said], prints)
        if self._teach is not None:
            work = asyncio.to_thread(self._teach, [one.sound for one in said])
            self._teaching = asyncio.create_task(work, name="teach-wake-word")

    async def forget(self) -> bool:
        return await asyncio.to_thread(self._voice.forget)

    async def _read(
        self, sentence: str, before: list[np.ndarray], prompt: str
    ) -> tuple[Answer, np.ndarray]:
        for _ in range(TRIES):
            if self._aloud:
                prompt = f"{prompt} Say: {sentence}".strip()
            answer = await self._session.listen(prompt, now=True)
            prompt, row = await self._look_at(answer, sentence, before)
            if row is not None:
                return answer, row
        raise NotLearned(f"{prompt.split('.')[0]}. I stopped there, and nothing has changed.")

    async def _look_at(
        self, answer: Answer, sentence: str, before: list[np.ndarray]
    ) -> tuple[str, np.ndarray | None]:
        """What is wrong with it, or its voice print."""
        if not answer.text or not len(answer.speech):
            return UNHEARD, None
        if rms(answer.speech) < QUIET_RMS:
            return TOO_QUIET, None
        alike = fuzz.ratio(normalize(strip_wake_word(sentence)), normalize(answer.text))
        if alike < RIGHT_WORDS or len(answer.speech) < ENOUGH_S * SAMPLE_RATE:
            return OTHER_WORDS, None
        row = await asyncio.to_thread(self._voice.embed, answer.speech)
        return ("", row) if self._voice.same_person(row, before) else (OTHER_VOICE, None)
