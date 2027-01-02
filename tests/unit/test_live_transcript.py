"""Transcribing while you talk: when Whisper starts, what is kept, and what you wait for."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from typing import Any

import numpy as np
import pytest

from jarvis.voice import live
from jarvis.voice.audio import FRAME_MS, FRAME_SAMPLES
from jarvis.voice.live import LiveTranscript
from jarvis.voice.stt import Transcript
from tests.unit.test_voice_session import until

TALK, QUIET, MURMUR = 0.9, 0.02, 0.35


class CountingSTT:
    """Its text says how many frames of speech it was given (each speech frame holds 1000s)."""

    def __init__(self, ending: str = ".") -> None:
        self.jobs: list[int] = []  # frames per job
        self.drafts = 0
        self.ending = ending
        self.gate: threading.Event | None = None
        self.waiting = False  # a job that cannot go on before the test does

    def load(self) -> None: ...

    def transcribe(
        self, audio: Any, *, dictation: bool = False, draft: bool = False, **_: Any
    ) -> Transcript:
        if self.gate is not None:
            self.waiting = True
            assert self.gate.wait(timeout=5)
            self.waiting = False
        frames = len(audio) // FRAME_SAMPLES
        spoken = int((audio[::FRAME_SAMPLES] == 1000).sum())
        if draft:
            self.drafts += 1
        else:
            self.jobs.append(frames)
        return Transcript(f"S{spoken}{self.ending}" if spoken else "", frames * FRAME_MS, 1)


def frame(chance: float) -> Any:
    return np.full(FRAME_SAMPLES, 1000 if chance >= 0.3 else 0, dtype=np.int16)


async def idle(recording: LiveTranscript) -> None:
    """Until it has done all it can with what it has heard, however busy the computer is."""
    async with asyncio.timeout(20):
        while True:
            await asyncio.sleep(0.002)
            worker = recording._worker
            if worker is None or worker.done() or not recording._news.is_set():
                return
            if getattr(recording._stt, "waiting", False):
                return


async def say(recording: LiveTranscript, chance: float, seconds: float) -> None:
    for _ in range(round(seconds * 1000 / FRAME_MS)):
        recording.feed(frame(chance), chance)
        await asyncio.sleep(0)
    await idle(recording)


async def test_the_call_comes_first_and_only_once() -> None:
    heard: list[Any] = []

    class Ear(CountingSTT):
        def transcribe(self, audio: Any, **options: Any) -> Transcript:
            heard.append(audio)
            return Transcript(("Hey, Travis, " if audio[0] == 7 else "") + "open it.", 1000, 1)

    recording = LiveTranscript(Ear(), call=np.full(3 * FRAME_SAMPLES, 7, np.int16))
    await say(recording, TALK, live.KEEP_AFTER_S + 1)
    await say(recording, QUIET, 1)
    await say(recording, TALK, 1)
    assert (await recording.finish()).text == "open it. open it."
    assert [int((audio == 7).sum()) // FRAME_SAMPLES for audio in heard] == [3, 0]
    assert recording.seconds == pytest.approx(live.KEEP_AFTER_S + 3, abs=0.2)  # without the call


async def test_the_text_is_ready_when_you_let_go_after_a_pause() -> None:
    stt = CountingSTT()
    recording = LiveTranscript(stt)
    await say(recording, TALK, 1.6)
    assert stt.jobs == []  # still talking
    await say(recording, QUIET, 0.4)
    assert len(stt.jobs) == 1
    assert recording.settled_text == "S20."
    result = await recording.finish()
    assert result.text == "S20."
    assert len(stt.jobs) == 1  # nothing left to do, so nothing to wait for


async def test_carrying_on_after_a_pause_transcribes_it_whole_again() -> None:
    stt = CountingSTT()
    recording = LiveTranscript(stt)
    await say(recording, TALK, 0.8)
    await say(recording, QUIET, 0.4)
    await say(recording, TALK, 0.8)
    assert recording.settled_text == ""  # what it had is out of date
    result = await recording.finish()
    assert result.text == "S20."


async def test_a_quiet_last_word_counts() -> None:
    stt = CountingSTT()
    recording = LiveTranscript(stt)
    await say(recording, TALK, 0.8)
    await say(recording, QUIET, 0.32)
    await say(recording, MURMUR, 0.16)
    assert (await recording.finish()).text == "S12."


async def test_the_finished_part_of_a_long_dictation_is_never_done_again() -> None:
    stt = CountingSTT()
    recording = LiveTranscript(stt, dictation=True)
    await say(recording, TALK, 9.6)
    await say(recording, QUIET, 0.8)
    await say(recording, TALK, 1.6)
    result = await recording.finish()
    assert result.text == "S120. S20."
    assert max(stt.jobs[1:]) < 40  # only the last sentence was left for the end


async def test_a_short_dictation_stays_whole() -> None:
    """Whisper is better with context, so a few seconds are not cut into sentences."""
    stt = CountingSTT()
    recording = LiveTranscript(stt, dictation=True)
    await say(recording, TALK, 3.2)
    await say(recording, QUIET, 0.8)
    await say(recording, TALK, 1.6)
    assert (await recording.finish()).text == "S60."


async def test_a_pause_in_the_middle_of_a_sentence_is_not_a_cut() -> None:
    stt = CountingSTT(ending=" and")
    recording = LiveTranscript(stt, dictation=True)
    await say(recording, TALK, 9.6)
    await say(recording, QUIET, 0.8)
    await say(recording, TALK, 0.8)
    assert (await recording.finish()).text == "S130 and"


async def test_talking_without_a_pause_is_cut_before_whispers_limit() -> None:
    stt = CountingSTT()
    recording = LiveTranscript(stt, dictation=True)
    await say(recording, TALK, 22.4)
    await say(recording, 0.55, 0.08)  # the quietest moment
    await say(recording, TALK, 8.0)
    result = await recording.finish()
    assert len(recording._kept) == 1
    assert max(stt.jobs) * FRAME_MS / 1000 <= live.SPLIT_AFTER_S
    total = sum(int(part.strip("S.")) for part in result.text.split())
    assert total == round(30.48 * 1000 / FRAME_MS)  # every frame once, none twice


async def test_a_pause_counts_even_when_whisper_was_busy() -> None:
    """On a slow PC the live words can take longer than your pause. The finished part must still
    be kept, or everything is left for the end."""
    stt = CountingSTT()
    stt.gate = threading.Event()

    async def show(text: str) -> None: ...

    recording = LiveTranscript(stt, dictation=True, on_draft=show, clock=lambda: 1e9)
    recording._draft_due = 0.0
    for chance, seconds in ((TALK, 9.6), (QUIET, 0.8), (TALK, 4.0)):
        for _ in range(round(seconds * 1000 / FRAME_MS)):
            recording.feed(frame(chance), chance)
            await asyncio.sleep(0)
    stt.gate.set()
    await asyncio.sleep(0.1)
    recording.feed(frame(TALK), TALK)
    await idle(recording)
    assert recording._kept == ["S120."]
    result = await recording.finish()
    assert result.text == "S120. S51."
    assert stt.jobs[-1] < 60  # only what came after the pause


async def test_a_pause_inside_a_sentence_is_looked_at_once() -> None:
    stt = CountingSTT(ending=" and")
    recording = LiveTranscript(stt, dictation=True)
    for chance, seconds in ((TALK, 9.6), (QUIET, 0.56), (TALK, 1.6)):
        for _ in range(round(seconds * 1000 / FRAME_MS)):
            recording.feed(frame(chance), chance)  # no time for Whisper in between
    await idle(recording)
    await say(recording, TALK, 1.6)
    assert stt.jobs == [127]
    assert (await recording.finish()).text == "S160 and"


async def test_the_silence_before_you_speak_is_left_out() -> None:
    stt = CountingSTT()
    recording = LiveTranscript(stt)
    await say(recording, QUIET, 4.0)
    await say(recording, TALK, 0.8)
    await recording.finish()
    assert stt.jobs == [10 + round(live.LEAD_IN_MS / FRAME_MS)]


async def test_silence_costs_nothing_and_says_nothing() -> None:
    stt = CountingSTT()
    recording = LiveTranscript(stt)
    await say(recording, QUIET, 2.0)
    result = await recording.finish()
    assert (result.text, stt.jobs) == ("", [])
    assert (await LiveTranscript(stt).finish()).text == ""  # not even a frame


async def test_a_whisper_is_still_tried() -> None:
    stt = CountingSTT()
    recording = LiveTranscript(stt)
    await say(recording, 0.2, 1.6)
    await recording.finish()
    assert stt.jobs == [20]


async def test_without_a_detector_everything_is_done_at_the_end() -> None:
    stt = CountingSTT()
    recording = LiveTranscript(stt)
    for _ in range(10):
        recording.feed(frame(TALK))
    await idle(recording)
    assert stt.jobs == []
    assert (await recording.finish()).text == "S10."


async def test_live_words_are_drafts_and_never_the_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(live, "DRAFT_FIRST_S", 0.0)
    monkeypatch.setattr(live, "DRAFT_EVERY_S", 0.0)
    stt = CountingSTT()
    shown: list[str] = []

    async def show(text: str) -> None:
        shown.append(text)

    recording = LiveTranscript(stt, on_draft=show)
    await say(recording, TALK, 0.8)
    assert stt.drafts >= 1
    assert shown
    result = await recording.finish()
    assert result.text == "S10."
    assert stt.jobs == [10]


async def test_a_cancelled_recording_reports_nothing() -> None:
    stt = CountingSTT()
    stt.gate = threading.Event()
    settled: list[str] = []

    async def on_settled(text: str) -> None:
        settled.append(text)

    recording = LiveTranscript(stt, on_settled=on_settled)
    await say(recording, TALK, 0.8)
    await say(recording, QUIET, 0.4)
    recording.cancel()
    stt.gate.set()
    await idle(recording)
    assert settled == []


class Unsure(CountingSTT):
    """Never sure of what it heard, so it always asks whether a careful pass is worth it."""

    def __init__(self) -> None:
        super().__init__()
        self.stopped: list[bool | None] = []  # None: it did not have to ask

    def transcribe(
        self,
        audio: Any,
        *,
        dictation: bool = False,
        draft: bool = False,
        stopped: Callable[[], bool] | None = None,
    ) -> Transcript:
        self.waiting = True
        self.stopped.append(None if stopped is None else stopped())
        self.waiting = False
        return super().transcribe(audio, dictation=dictation, draft=draft)


def told_by_frames(stt: Unsure) -> LiveTranscript:
    """A recording whose clock is what you said so far, and not how busy this computer is."""
    recording = LiveTranscript(stt)
    recording._clock = lambda: recording.seconds
    return recording


async def test_the_end_of_the_name_does_not_keep_the_command_waiting() -> None:
    """ "Hey Jarvis, what's the date?" can start with the last bit of "Jarvis", a short pause,
    and then the command. A careful pass over that bit took three seconds."""
    stt = Unsure()
    recording = told_by_frames(stt)
    await say(recording, TALK, 0.16)
    await say(recording, QUIET, 0.4)
    await say(recording, TALK, 0.8)
    await until(lambda: stt.stopped == [False])
    assert (await recording.finish()).text == "S12."
    assert stt.stopped == [False, True]


async def test_a_real_stop_gets_its_careful_pass_before_the_recording_ends() -> None:
    stt = Unsure()
    recording = told_by_frames(stt)
    await say(recording, TALK, 0.8)
    await say(recording, QUIET, 0.64)
    await until(lambda: recording.settled_text == "S10.")
    assert stt.stopped == [True]


async def test_letting_go_of_the_key_ends_the_wait() -> None:
    stt = Unsure()
    recording = told_by_frames(stt)
    await say(recording, TALK, 0.8)
    await say(recording, QUIET, 0.24)  # still waiting to see whether you go on
    assert stt.stopped == []
    assert (await recording.finish()).text == "S10."
    assert stt.stopped == [True]


async def test_a_part_that_is_kept_gets_its_careful_pass() -> None:
    stt = Unsure()
    recording = LiveTranscript(stt)
    await say(recording, TALK, live.SPLIT_AFTER_S + 1)  # no pause: cut, and that part is final
    assert stt.stopped[0] is None


class Failing(CountingSTT):
    """Whisper runs out of memory on the calls in `bad` (counted from 1)."""

    def __init__(self, *bad: int) -> None:
        super().__init__()
        self.bad = bad
        self.calls = 0

    def transcribe(
        self, audio: Any, *, dictation: bool = False, draft: bool = False, **_: Any
    ) -> Transcript:
        self.calls += 1
        if self.calls in self.bad:
            raise RuntimeError("out of memory")
        return super().transcribe(audio, dictation=dictation, draft=draft)


async def test_a_failure_while_you_talk_costs_nothing() -> None:
    recording = LiveTranscript(Failing(1))
    await say(recording, TALK, 1.6)
    await say(recording, QUIET, 0.4)  # the try that fails
    await say(recording, TALK, 0.8)
    assert (await recording.finish()).text == "S30."


async def test_a_failure_at_the_end_keeps_what_was_finished() -> None:
    recording = LiveTranscript(Failing(2), dictation=True)
    await say(recording, TALK, 9.6)
    await say(recording, QUIET, 0.8)  # this part is finished, and kept
    await say(recording, TALK, 0.8)
    assert (await recording.finish()).text == "S120."


async def test_a_failure_with_nothing_kept_is_reported() -> None:
    recording = LiveTranscript(Failing(1))
    await say(recording, TALK, 1.6)
    with pytest.raises(RuntimeError):
        await recording.finish()


async def test_live_words_wait_longer_on_a_slow_pc() -> None:
    now = [0.0]
    seen: list[str] = []

    async def show(text: str) -> None:
        seen.append(text)

    async def drafts_after(look_s: float, seconds: float) -> int:
        stt = CountingSTT()
        stt.look_s = look_s  # type: ignore[attr-defined]
        now[0] = 0.0
        recording = LiveTranscript(stt, on_draft=show, clock=lambda: now[0])
        for _ in range(round(seconds * 1000 / FRAME_MS)):
            now[0] += FRAME_MS / 1000
            recording.feed(frame(TALK), TALK)
            await asyncio.sleep(0.002)
        recording.cancel()
        return stt.drafts

    assert await drafts_after(0.1, 1.2) >= 1
    assert await drafts_after(0.9, 2.4) == 0  # a short command has nothing to wait for
    assert await drafts_after(0.9, 3.2) >= 1  # and dictation still shows its words
