"""Turning a recording into text while you are still talking.

Waiting for you to finish and then transcribing everything wastes the time you spent talking. So
as soon as you pause, Whisper starts on what you have said so far. If you were done, the text is
ready, or nearly, when you let go of the key. If you carry on, that result is thrown away, which
costs nothing you would notice. In a long dictation the finished part is kept and never done
again, so the wait at the end depends on your last sentence and not on the whole recording
(ADR-116).

One job runs at a time, in a worker thread; `feed` only notes the frame and never blocks. Without
a speech detector nothing is known about pauses, and everything is transcribed at the end.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from typing import Protocol

import numpy as np

from jarvis.voice.audio import FRAME_MS, Audio
from jarvis.voice.phrases import after_call
from jarvis.voice.stt import Transcript

log = logging.getLogger(__name__)

SPEECH = 0.5  # probability that counts as speech
MAYBE_SPEECH = 0.3  # a trailing word can be quiet; text without it would be wrong
SETTLED_MS = 240  # a pause this long: start on what there is
STOPPED_MS = 560  # and this long: you are done, and not only between "Hey Jarvis" and the rest
LEAD_IN_MS = 400  # keep this much before the first speech; the start of a word can be soft
KEEP_PAUSE_MS = 560  # and this long, in a long recording: that part is finished
KEEP_AFTER_S = 8.0  # shorter recordings stay whole, because Whisper does better with context
KEEP_ANYWAY_S = 14.0  # Whisper leaves out a full stop now and then; from here a pause is enough
SPLIT_AFTER_S = 24.0  # talking without a pause: cut at the quietest moment, before Whisper's 30 s
SPLIT_LOOK_BACK_S = 5.0
DRAFT_FIRST_S = 0.7  # live words: how much to hear before the first try
DRAFT_EVERY_S = 0.8  # and then at most this often; a slow PC spaces itself out
DRAFT_BACKOFF = 3.0  # wait this many times what the last try took, also before the first: a
# short command must not wait at its end for words that were only for show
_ENDINGS = (".", "?", "!")

TextHandler = Callable[[str], Awaitable[None]]


class SpeechToText(Protocol):
    def load(self) -> None: ...
    def transcribe(
        self,
        audio: Audio,
        *,
        dictation: bool = False,
        draft: bool = False,
        stopped: Callable[[], bool] | None = None,
    ) -> Transcript: ...


@dataclass(frozen=True)
class _Job:
    end: int  # frames from the start of the tail up to here
    draft: bool = False
    keep: bool = False  # keep the result whatever comes after (a forced split)
    part: bool = False  # up to an earlier pause, while you talk on: kept if a sentence ended there


def _frames(ms: float) -> int:
    return max(1, round(ms / FRAME_MS))


def spoken(frames: Sequence[Audio], chances: Sequence[float]) -> Audio:
    kept = [f for f, chance in zip(frames, chances, strict=True) if chance >= MAYBE_SPEECH]
    return np.concatenate(kept) if kept else np.empty(0, dtype=np.int16)


class LiveTranscript:
    """One recording. `feed` it frames, then `finish` for the text."""

    def __init__(
        self,
        stt: SpeechToText,
        *,
        dictation: bool = False,
        call: Audio | None = None,
        on_draft: TextHandler | None = None,
        on_settled: TextHandler | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._stt = stt
        self._dictation = dictation
        # The "Hey Jarvis" before this recording. Without it, the recording begins with the end of
        # the name, and Whisper makes a word of that ("Next, open Notepad") or has to look twice
        # (ADR-196).
        self._call = call
        self._on_draft = on_draft  # words so far, only to show
        self._on_settled = on_settled  # what you said up to this pause
        self._clock = clock
        self._frames: list[Audio] = []
        self._chances: list[float] = []  # how likely each frame is speech
        self._start = 0  # the tail begins here; everything before it is in _kept
        self._speech_end = 0  # just after the last frame that may be speech
        self._speech_start: int | None = None  # the tail's first frame that may be speech
        self._heard = False  # the tail has something that surely is speech
        self._knows_pauses = False
        self._kept: list[str] = []
        self._named = False  # some part of it called Jarvis by name
        self._tail_text = ""
        self._tail_end = 0  # what _tail_text covers, up to this frame
        self._pause = 0  # just after the latest real pause
        self._tried = 0  # the pause before which it was already looked at
        self._draft_end = 0
        look_s = float(getattr(stt, "look_s", 0.0))  # what one look at a recording costs here
        self._draft_due = clock() + max(DRAFT_FIRST_S, look_s * DRAFT_BACKOFF)
        self._closing = False
        self._broken = False  # Whisper failed while you talked: nothing more until the end
        self._gone = False
        self._news = asyncio.Event()
        self._worker: asyncio.Task[None] | None = None

    # While you talk

    def feed(self, frame: Audio, chance: float | None = None) -> None:
        """The next 80 ms, and how likely it is speech (None without a detector)."""
        self._frames.append(frame)
        self._chances.append(1.0 if chance is None else chance)
        self._knows_pauses = self._knows_pauses or chance is not None
        if chance is None or chance >= MAYBE_SPEECH:
            self._speech_end = len(self._frames)
            if self._speech_start is None:
                self._speech_start = self._speech_end - 1
        elif len(self._frames) - self._speech_end == _frames(KEEP_PAUSE_MS):
            self._pause = len(self._frames)
        self._heard = self._heard or chance is None or chance >= SPEECH
        if self._worker is None:
            self._worker = asyncio.create_task(self._work(), name="live-transcript")
        self._news.set()

    @property
    def quiet_ms(self) -> int:
        """How long it has been quiet."""
        return (len(self._frames) - self._speech_end) * FRAME_MS

    @property
    def settled_text(self) -> str:
        """Everything said, when it is all transcribed already; empty while it is not."""
        if self._tail_end < self._speech_end or not self._tail_text:
            return ""
        return self._joined()

    @property
    def seconds(self) -> float:
        return len(self._frames) * FRAME_MS / 1000

    @property
    def sound(self) -> Audio:
        """The recording, from just before the first word."""
        first = next((i for i, c in enumerate(self._chances) if c >= MAYBE_SPEECH), 0)
        kept = self._frames[max(0, first - _frames(LEAD_IN_MS)) :]
        return np.concatenate(kept) if kept else np.empty(0, dtype=np.int16)

    @property
    def speech(self) -> Audio:
        """Only the parts with somebody talking, for telling who it is."""
        return spoken(self._frames, self._chances)

    async def finish(self) -> Transcript:
        """The text of the whole recording. `stt_ms` is how long you waited for it."""
        started = time.perf_counter()
        if not self._heard and not self._kept and max(self._chances, default=0.0) > 0.1:
            self._speech_end, self._heard = (
                len(self._frames),
                True,
            )  # very quiet: let Whisper decide
        self._closing = True
        self._news.set()
        if self._worker is None and self._frames:
            self._worker = asyncio.create_task(self._work(), name="live-transcript")
        if self._worker is not None:
            try:
                await self._worker
            except Exception:
                if not self._kept:
                    raise
                log.exception("The end of a recording could not be transcribed; keeping the rest")
        waited = int((time.perf_counter() - started) * 1000)
        return Transcript(self._joined(), len(self._frames) * FRAME_MS, waited, self._named)

    def cancel(self) -> None:
        """Nobody wants the text any more. A job already running ends by itself, unread."""
        self._gone = True
        self._news.set()

    # The worker

    def _joined(self) -> str:
        return " ".join(text for text in (*self._kept, self._tail_text) if text)

    async def _work(self) -> None:
        while not self._gone:
            job = self._next_job()
            if job is not None:
                try:
                    await self._run(job)
                except Exception:
                    if self._closing and not job.draft:
                        raise
                    # What you say after this is still recorded, and the end gets its own try.
                    log.exception("Transcribing while you talk failed")
                    self._broken = True
            elif self._closing:
                return
            else:
                self._news.clear()
                await self._news.wait()

    def _next_job(self) -> _Job | None:
        self._keep_finished_part()
        here = len(self._frames)
        if self._speech_end <= self._start or not self._heard:
            return None  # nothing said since the part already kept
        covered = self._tail_end >= self._speech_end
        if self._closing:
            return None if covered else _Job(here)
        if self._broken:
            return None
        if not self._knows_pauses:
            return self._draft_job(here)
        if (here - self._start) * FRAME_MS >= SPLIT_AFTER_S * 1000 and not covered:
            return _Job(self._quietest(here), keep=True)
        if not covered and here - self._speech_end >= _frames(SETTLED_MS):
            return _Job(here)
        if (
            self._pause > max(self._start, self._tried, self._tail_end)
            and (self._pause - self._start) * FRAME_MS >= KEEP_AFTER_S * 1000
        ):
            # You paused and went on while Whisper was busy. That pause still counts: without it
            # the unfinished part would only grow, and with it the wait at the end.
            return _Job(self._pause, part=True)
        return None if covered else self._draft_job(here)

    def _draft_job(self, here: int) -> _Job | None:
        if self._on_draft is None or self._clock() < self._draft_due or here <= self._draft_end:
            return None
        return _Job(here, draft=True)

    def _keep_finished_part(self) -> None:
        """A long recording, a real pause, and a sentence that is over: that part is done."""
        long_s = (self._tail_end - self._start) * FRAME_MS / 1000
        if (
            self._tail_text
            and self._tail_end >= self._speech_end > self._start
            and long_s >= (KEEP_AFTER_S if self._tail_text.endswith(_ENDINGS) else KEEP_ANYWAY_S)
            and len(self._frames) - self._speech_end >= _frames(KEEP_PAUSE_MS)
        ):
            self._keep(self._tail_end)

    def _keep(self, end: int) -> None:
        self._kept.append(self._tail_text)
        self._start = self._tail_end = end
        self._tail_text = ""
        after = self._chances[end:]  # usually empty: this happens in a pause
        first = next((i for i, chance in enumerate(after) if chance >= MAYBE_SPEECH), None)
        self._speech_start = None if first is None else end + first
        self._heard = any(chance >= SPEECH for chance in after)

    def _quietest(self, here: int) -> int:
        back = min(here - self._start - 1, int(SPLIT_LOOK_BACK_S * 1000 / FRAME_MS))
        recent = self._chances[here - back : here]
        return here - back + int(np.argmin(recent)) + 1

    def _has_stopped(self, end: int) -> bool:
        """Whether nothing more was said after `end`. Runs in Whisper's thread, and waits until the
        pause is long enough to tell. The end of the word "Jarvis" is often still in the recording,
        and Whisper cannot be sure of half a word: the careful pass over it kept the command that
        came right after waiting for up to three seconds."""
        latest = self._clock() + (STOPPED_MS - SETTLED_MS) / 1000
        while self._clock() < latest and self.quiet_ms < STOPPED_MS:
            if self._closing or self._gone or self._speech_end > end:
                break
            time.sleep(0.01)
        return self._speech_end <= end and not self._gone

    async def _run(self, job: _Job) -> None:
        begin = self._start
        if self._speech_start is not None:  # not the silence before you started
            begin = max(begin, self._speech_start - _frames(LEAD_IN_MS))
        called = self._call is not None and self._start == 0
        before = [self._call] if called and self._call is not None else []
        audio = np.concatenate([*before, *self._frames[begin : job.end]])
        began = self._clock()
        if job.draft:
            self._draft_end = job.end
            result = await asyncio.to_thread(
                self._stt.transcribe, audio, dictation=self._dictation, draft=True
            )
        else:
            kept = job.keep or job.part  # its text stays, whatever you say next
            result = await asyncio.to_thread(
                self._stt.transcribe,
                audio,
                dictation=self._dictation,
                stopped=None if kept else lambda: self._has_stopped(job.end),
            )
        if self._gone:
            return
        if called and not result.named:
            result = replace(result, text=after_call(result.text))
        took = self._clock() - began
        self._draft_due = self._clock() + max(DRAFT_EVERY_S, took * DRAFT_BACKOFF)
        if job.draft:
            text = " ".join(filter(None, (*self._kept, result.text)))
            if text and self._on_draft is not None and not self._closing:
                await self._on_draft(text)
            return
        if job.part:
            self._tried = job.end
            long_s = (job.end - self._start) * FRAME_MS / 1000
            if not result.text.endswith(_ENDINGS) and long_s < KEEP_ANYWAY_S:
                return  # in the middle of a sentence: leave it whole
        self._tail_text, self._tail_end = result.text, job.end
        self._named = self._named or result.named
        if job.keep or job.part:
            self._keep(job.end)
            return
        if self._closing or self._speech_end > job.end or not result.text:
            return
        if self._on_draft is not None:
            await self._on_draft(self._joined())
        if self._on_settled is not None:
            await self._on_settled(self._joined())
