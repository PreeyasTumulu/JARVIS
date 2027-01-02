"""The voice loop end to end with fake audio and models: no microphone, speakers, or Ollama."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from typing import Any

import numpy as np
import pytest

from jarvis.voice.audio import FRAME_SAMPLES
from jarvis.voice.channel import VoiceChannel
from jarvis.voice.session import VoiceSession, VoiceState
from jarvis.voice.stt import Transcript
from tests.conftest import FakeTTS, Hang, Harness, MakeApp, reply


class FakeMic:
    def __init__(self) -> None:
        self.active = False
        self.queue: asyncio.Queue[Any] = asyncio.Queue()
        self.restarts = 0
        self.restart_error: Exception | None = None
        self.start_error: Exception | None = None
        self.opening_s = 0.0
        self.delay_s = 0.0

    async def start(self) -> None:
        if self.start_error is not None:
            raise self.start_error
        if self.opening_s:
            await asyncio.sleep(self.opening_s)
        self.active = True

    async def stop(self) -> None:
        self.active = False
        self.queue.put_nowait(None)

    async def read(self) -> Any:
        return await self.queue.get()

    async def restart(self) -> None:
        self.restarts += 1
        if self.restart_error is not None:
            self.active = False  # as the real one: the old stream is closed by now
            raise self.restart_error
        self.active = True

    def drain(self) -> None:
        while not self.queue.empty():
            self.queue.get_nowait()

    def push(self, count: int = 1) -> None:
        for _ in range(count):
            self.queue.put_nowait(np.full(FRAME_SAMPLES, 1000, dtype=np.int16))


class FakeSTT:
    def __init__(self, *texts: str) -> None:
        self.texts = list(texts)
        self.calls = 0
        self.dictation: list[bool] = []

    def load(self) -> None:
        return None

    def transcribe(
        self, audio: Any, *, dictation: bool = False, draft: bool = False, **_: Any
    ) -> Transcript:
        self.calls += 1
        self.dictation.append(dictation)
        text = self.texts.pop(0) if self.texts else ""
        return Transcript(text, audio_ms=len(audio) * 1000 // 16000, stt_ms=5)


class Scripted:
    """Returns scripted values per call, then a default."""

    def __init__(self, values: list[float], default: float = 0.0) -> None:
        self.values = list(values)
        self.default = default
        self.calls = 0
        self.resets = 0

    def load(self) -> None:
        return None

    def _next(self) -> float:
        self.calls += 1
        return self.values.pop(0) if self.values else self.default

    def score(self, frame: Any) -> float:
        return self._next()

    def probability(self, frame: Any) -> float:
        return self._next()

    def reset(self) -> None:
        self.resets += 1


class FakeCues:
    def __init__(self) -> None:
        self.listen = 0
        self.cancel = 0
        self.rung = 0

    async def listening(self) -> None:
        self.listen += 1

    async def cancelled(self) -> None:
        self.cancel += 1

    async def alarm(self) -> None:
        self.rung += 1


class BlockingTTS(FakeTTS):
    """Speaks until stop() is called, like a long reply being interrupted."""

    def __init__(self) -> None:
        super().__init__()
        self.stopped = asyncio.Event()

    async def speak(self, text: str) -> None:
        self.spoken.append(text)
        self.stopped.clear()
        await self.stopped.wait()

    async def stop(self) -> None:
        self.stopped.set()


async def until(condition: Callable[[], bool], limit_s: float = 3.0) -> None:
    """Poll a condition. Fine in tests, where the session exposes no event for every state."""
    async with asyncio.timeout(limit_s):
        while not condition():  # noqa: ASYNC110
            await asyncio.sleep(0.01)


def make_session(
    h: Harness,
    stt: FakeSTT,
    *,
    tts: FakeTTS | None = None,
    wake: Scripted | None = None,
    vad: Scripted | None = None,
    dictation: Any = None,
    is_locked: Callable[[], bool] | None = None,
    **options: Any,
) -> tuple[VoiceSession, FakeMic, FakeCues, FakeTTS]:
    mic, cues = FakeMic(), FakeCues()
    voice_tts = tts or h.tts
    session = VoiceSession(
        agent=h.app.agent,
        bus=h.app.bus,
        settings=h.app.settings,
        mic=mic,
        stt=stt,
        tts=voice_tts,
        cues=cues,
        wake=wake,
        vad=vad,
        dictation=dictation,
        is_locked=is_locked,
        **options,
    )
    return session, mic, cues, voice_tts


async def push_to_talk(session: VoiceSession, mic: FakeMic, frames: int = 8) -> None:
    session.on_hotkey("ptt", "down")
    await until(lambda: session.state is VoiceState.LISTENING)
    mic.push(frames)
    session.on_hotkey("ptt", "up")


async def test_push_to_talk_runs_a_command_and_speaks(make_app: MakeApp, launched: list) -> None:
    h = make_app([reply("", ("open_app", {"name": "notepad"})), reply("Notepad is open.")])
    session, mic, cues, tts = make_session(h, FakeSTT("could you get notepad up"))

    await push_to_talk(session, mic)
    await until(lambda: tts.spoken == ["Notepad is open."])
    await until(lambda: session.state is VoiceState.IDLE)

    assert [entry.name for entry in launched] == ["Notepad"]
    assert cues.listen == 1
    assert mic.active is False  # push-to-talk only opens the microphone while you talk
    (row,) = h.app.history.recent()
    assert row["source"] == "voice"
    timings = json.loads(row["timings_json"])
    assert {"stt_ms", "audio_ms", "pre_turn_ms", "first_tool_ms", "llm_ms"} <= timings.keys()
    assert len(session.heard_to_action_ms) == 1


async def test_stop_word_never_reaches_the_model(make_app: MakeApp) -> None:
    h = make_app()
    session, mic, cues, _ = make_session(h, FakeSTT("Stop."))
    await push_to_talk(session, mic)
    await until(lambda: cues.cancel == 1)
    assert h.llm.requests == []
    assert session.state is VoiceState.IDLE


async def test_empty_transcript_goes_back_to_idle(make_app: MakeApp) -> None:
    h = make_app()
    session, mic, cues, _ = make_session(h, FakeSTT(""))
    await push_to_talk(session, mic)
    await until(lambda: cues.cancel == 1)
    assert h.llm.requests == []


@pytest.mark.parametrize(("answer", "opened"), [("Yes, go ahead.", True), ("no", False)])
async def test_voice_confirmation(
    make_app: MakeApp, launched: list, answer: str, opened: bool
) -> None:
    channel = VoiceChannel()
    h = make_app(
        [reply("", ("open_app", {"name": "spotify"})), reply("Done.")],
        channel=channel,  # type: ignore[arg-type]
    )
    session, mic, _, tts = make_session(h, FakeSTT("could you put spotify on", answer))
    channel.attach(session)

    await push_to_talk(session, mic)
    await until(lambda: session.state is VoiceState.AWAITING_ANSWER)
    assert tts.spoken == ["Should I open Spotify? Say yes or no."]

    await push_to_talk(session, mic)  # answering does not cancel the running command
    await until(lambda: tts.spoken[-1] == "Done.")

    assert bool(launched) is opened
    (row,) = h.audit()
    assert row["decision"] == ("confirmed" if opened else "denied")
    if opened:
        assert row["confirmed_via"] == "voice"


async def test_push_to_talk_interrupts_speech(make_app: MakeApp) -> None:
    h = make_app([reply("A very long answer.")])
    tts = BlockingTTS()
    session, mic, _, _ = make_session(h, FakeSTT("tell me a story"), tts=tts)

    await push_to_talk(session, mic)
    await until(lambda: session.state is VoiceState.SPEAKING)
    session.on_hotkey("ptt", "down")
    await until(lambda: tts.stopped.is_set())
    await until(lambda: session.state is VoiceState.LISTENING)


async def test_stop_hotkey_cancels_a_slow_command(make_app: MakeApp) -> None:
    h = make_app([Hang()])
    session, mic, _, tts = make_session(h, FakeSTT("what is the meaning of life"))

    await push_to_talk(session, mic)
    await until(lambda: h.app.agent.busy)
    session.on_hotkey("stop", "down")
    await until(lambda: bool(h.app.history.recent()))

    assert h.app.history.recent()[0]["status"] == "cancelled"
    assert tts.spoken == []
    await until(lambda: session.state is VoiceState.IDLE)


async def test_wake_word_then_endpointing(make_app: MakeApp, launched: list) -> None:
    h = make_app([reply("", ("open_app", {"name": "notepad"})), reply("Opened.")])
    wake = Scripted([0.1, 0.95])
    vad = Scripted([0.9] * 4 + [0.1] * 12)
    session, mic, _cues, tts = make_session(
        h, FakeSTT("could you get notepad up"), wake=wake, vad=vad
    )
    runner = asyncio.create_task(session.run())
    try:
        await until(lambda: mic.active)
        mic.push(2)  # second frame scores above the threshold
        await until(lambda: session.state is VoiceState.LISTENING)
        mic.push(16)  # four frames of speech, then silence
        await until(lambda: tts.spoken == ["Opened."])
        assert [entry.name for entry in launched] == ["Notepad"]
        assert wake.resets >= 1
        assert mic.active is True  # wake word mode keeps listening
    finally:
        runner.cancel()
        await asyncio.gather(runner, return_exceptions=True)
    assert mic.active is False


async def test_wake_word_with_no_speech_returns_to_idle(make_app: MakeApp) -> None:
    h = make_app(overrides={"voice": {"no_speech_timeout_s": 0.6}})
    stt = FakeSTT("should not be used")
    session, mic, cues, _ = make_session(
        h, stt, wake=Scripted([0.95]), vad=Scripted([], default=0.05)
    )
    runner = asyncio.create_task(session.run())
    try:
        await until(lambda: mic.active)
        mic.push(1)
        await until(lambda: session.state is VoiceState.LISTENING)
        mic.push(10)
        await until(lambda: cues.cancel == 1)
        assert stt.calls == 0
        assert session.state is VoiceState.IDLE
    finally:
        runner.cancel()
        await asyncio.gather(runner, return_exceptions=True)


@pytest.mark.parametrize(
    ("says", "asks", "score", "heard"),
    [
        ("It will rain in the evening.", False, 0.95, True),
        ("It will rain in the evening.", False, 0.25, True),  # less is enough: two voices at once
        ("It will rain in the evening.", False, 0.15, False),
        ("I'm Jarvis. What can I do for you?", False, 0.95, False),  # its own voice says the name
        ("Should I send it?", True, 0.95, False),  # listened to when it was asked in full
    ],
)
async def test_hey_jarvis_while_it_talks(
    make_app: MakeApp, says: str, asks: bool, score: float, heard: bool
) -> None:
    h = make_app()
    tts = BlockingTTS()
    wake = Scripted([0.0, score])
    session, mic, _, _ = make_session(h, FakeSTT(), tts=tts, wake=wake, vad=Scripted([]))
    runner = asyncio.create_task(session.run())
    try:
        await until(lambda: mic.active)
        talk = asyncio.create_task(session.ask_and_listen(says) if asks else session._speak(says))
        await until(lambda: session.state is VoiceState.SPEAKING)
        mic.push(3)
        await asyncio.sleep(0.1)
        assert (session.state is VoiceState.LISTENING, tts.stopped.is_set()) == (heard, heard)
        assert bool(wake.calls) is (heard or score < 0.2)
    finally:
        await tts.stop()
        talk.cancel()
        runner.cancel()
        await asyncio.gather(talk, runner, return_exceptions=True)


@pytest.mark.parametrize("talking", [False, True])
async def test_the_call_belongs_to_the_recording(make_app: MakeApp, talking: bool) -> None:
    """From where "Hey" began, and with nothing that somebody said before the last pause."""
    vad = Scripted([0.9, 0.9, 0.0, 0.0, 0.0, 0.0, 0.9, 0.2, 0.9, 0.9])
    session, *_ = make_session(make_app(), FakeSTT(), wake=Scripted([]), vad=vad)
    session._before_wake.extend(np.full(FRAME_SAMPLES, i, np.int16) for i in range(10))
    session._state = VoiceState.SPEAKING if talking else VoiceState.IDLE
    call, voice = session._said_call()
    assert call is not None
    assert call[::FRAME_SAMPLES].tolist() == [5, 6, 7, 8, 9]
    assert voice is None  # Jarvis knows nobody's voice here
    assert not session._before_wake


ALARM = "It's 7 AM. This is your alarm."


@pytest.fixture
def quick_rings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("jarvis.voice.session.RING_PAUSE_S", 0.1)


@pytest.mark.usefixtures("quick_rings")
@pytest.mark.parametrize("how", ["the stop key", "talking", "the chat window"])
async def test_an_alarm_rings_until_you_stop_it(make_app: MakeApp, how: str) -> None:
    h = make_app()
    session, _, cues, tts = make_session(h, FakeSTT(""))
    wanted = [True]
    ringing = asyncio.create_task(session.ring(ALARM, lambda: wanted[0]))
    await until(lambda: cues.rung >= 2)
    assert tts.spoken[0] == ALARM
    if how == "the stop key":
        await session.stop()
    elif how == "talking":
        session.on_hotkey("ptt", "down")
        await until(lambda: session.state is VoiceState.LISTENING)
        session.on_hotkey("ptt", "up")
    else:
        wanted[0] = False
    async with asyncio.timeout(3):
        await ringing
    rung = cues.rung
    await asyncio.sleep(0.2)
    assert cues.rung == rung < 10


@pytest.mark.usefixtures("quick_rings")
async def test_an_alarm_nobody_hears_ends_by_itself(make_app: MakeApp) -> None:
    session, _, cues, _ = make_session(make_app(), FakeSTT(""))
    async with asyncio.timeout(5):
        await session.ring(ALARM)
    assert cues.rung == 10


@pytest.mark.usefixtures("quick_rings")
async def test_an_alarm_rings_on_a_locked_pc_until_it_is_unlocked(make_app: MakeApp) -> None:
    session, _, cues, tts = make_session(make_app(), FakeSTT(""))
    await session.set_locked(True)
    ringing = asyncio.create_task(session.ring(ALARM))
    await until(lambda: cues.rung >= 2)
    assert ALARM in tts.spoken
    await session.set_locked(False)
    async with asyncio.timeout(3):
        await ringing
    assert cues.rung < 10


async def test_announcements_wait_until_jarvis_is_idle(make_app: MakeApp) -> None:
    h = make_app([Hang()])
    session, mic, _, tts = make_session(h, FakeSTT("what is the meaning of life"))
    await push_to_talk(session, mic)
    await until(lambda: session.state is VoiceState.THINKING)
    announcing = asyncio.create_task(session.announce("Reminder: stretch."))
    await asyncio.sleep(0.05)
    assert tts.spoken == []  # not while a command is running
    await session.stop()
    await until(lambda: tts.spoken == ["Reminder: stretch."])
    await announcing


class SlowNo:
    name = "web"

    async def confirm(self, request: Any) -> bool:
        await asyncio.sleep(0.05)
        return False

    async def ask(self, question: str, options: Any = None) -> str:
        await asyncio.sleep(0.05)
        return ""


async def test_a_page_answer_puts_voice_back_to_idle(make_app: MakeApp) -> None:
    from jarvis.core.channel import FirstAnswerChannel

    voice = VoiceChannel()
    h = make_app(
        [reply("", ("open_app", {"name": "spotify"})), reply("Not opened.")],
        channel=FirstAnswerChannel(voice, SlowNo()),  # type: ignore[arg-type]
    )
    session, _, _, tts = make_session(h, FakeSTT())
    voice.attach(session)
    await h.app.agent.run_turn("open spotify", source="web")  # typed in the page
    assert tts.spoken == ["Should I open Spotify? Say yes or no."]
    assert h.audit()[0]["decision"] == "denied"
    assert session.state is VoiceState.IDLE  # not stuck waiting for a spoken answer


async def test_muting_closes_the_microphone_and_ignores_push_to_talk(make_app: MakeApp) -> None:
    h = make_app()
    session, mic, _, _ = make_session(
        h, FakeSTT("open notepad"), wake=Scripted([]), vad=Scripted([])
    )
    await session._open_mic()
    await session.set_muted(True)
    assert (session.state, session.muted, mic.active) == (VoiceState.MUTED, True, False)
    session.on_hotkey("ptt", "down")
    await asyncio.sleep(0.05)
    assert session.state is VoiceState.MUTED
    await session.set_muted(False)
    assert (session.state, mic.active) == (VoiceState.IDLE, True)  # wake word listens again


async def test_a_muted_voice_lets_the_page_answer(make_app: MakeApp) -> None:
    from jarvis.core.channel import FirstAnswerChannel

    voice = VoiceChannel()
    h = make_app(
        [reply("", ("open_app", {"name": "spotify"})), reply("Not opened.")],
        channel=FirstAnswerChannel(voice, SlowNo()),  # type: ignore[arg-type]
    )
    session, _, _, tts = make_session(h, FakeSTT())
    voice.attach(session)
    await session.set_muted(True)
    await h.app.agent.run_turn("open spotify", source="web")
    assert tts.spoken == []  # muted voice does not ask aloud
    assert h.audit()[0]["decision"] == "denied"


class FakeLock:
    def __init__(self, locked: bool = False) -> None:
        self.locked = locked
        self.error: OSError | None = None
        self.checks = 0

    def __call__(self) -> bool:
        self.checks += 1
        if self.error is not None:
            raise self.error
        return self.locked


@pytest.fixture
def fast_lock_checks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("jarvis.voice.session.LOCK_CHECK_S", 0.01)


@pytest.mark.usefixtures("fast_lock_checks")
async def test_locking_the_pc_stops_listening_until_it_is_unlocked(make_app: MakeApp) -> None:
    h = make_app()
    lock = FakeLock()
    wake = Scripted([], default=0.95)
    session, mic, _, _ = make_session(
        h, FakeSTT(), wake=wake, vad=Scripted([], default=0.1), is_locked=lock
    )
    runner = asyncio.create_task(session.run())
    try:
        await until(lambda: mic.active)
        lock.locked = True
        await until(lambda: not mic.active)
        assert session.state is VoiceState.MUTED
        assert session.muted is False  # the tray's own setting is untouched
        session.on_hotkey("ptt", "down")
        await asyncio.sleep(0.05)
        assert session.state is VoiceState.MUTED
        lock.locked = False
        await until(lambda: mic.active)
        assert session.state is VoiceState.IDLE
        mic.push()  # the wake word works again
        await until(lambda: session.state is VoiceState.LISTENING)
    finally:
        runner.cancel()
        await asyncio.gather(runner, return_exceptions=True)


@pytest.mark.usefixtures("fast_lock_checks")
async def test_starting_on_a_locked_pc_leaves_the_microphone_closed(make_app: MakeApp) -> None:
    h = make_app()
    lock = FakeLock(locked=True)
    session, mic, _, _ = make_session(
        h, FakeSTT(), wake=Scripted([]), vad=Scripted([]), is_locked=lock
    )
    runner = asyncio.create_task(session.run())
    try:
        await until(lambda: lock.checks >= 3)
        assert (mic.active, session.state) == (False, VoiceState.MUTED)
    finally:
        runner.cancel()
        await asyncio.gather(runner, return_exceptions=True)


async def test_locking_during_a_recording_drops_it(make_app: MakeApp) -> None:
    h = make_app()
    stt = FakeSTT("open notepad")
    session, mic, _, _ = make_session(h, stt, wake=Scripted([]), vad=Scripted([]))
    await session._open_mic()
    session.on_hotkey("ptt", "down")
    await until(lambda: session.state is VoiceState.LISTENING)
    mic.push(4)
    await session.set_locked(True)
    session.on_hotkey("ptt", "up")
    await asyncio.sleep(0.05)
    assert stt.calls == 0
    assert (mic.active, session.state) == (False, VoiceState.MUTED)


async def test_locking_counts_a_waiting_question_as_no(make_app: MakeApp, launched: list) -> None:
    voice = VoiceChannel()
    h = make_app(
        [reply("", ("open_app", {"name": "spotify"})), reply("Not opened.")], channel=voice
    )
    session, _, _, _ = make_session(h, FakeSTT())
    voice.attach(session)
    turn = asyncio.create_task(h.app.agent.run_turn("open spotify", source="web"))
    await until(lambda: session.state is VoiceState.AWAITING_ANSWER)
    await session.set_locked(True)
    await turn
    assert h.audit()[0]["decision"] == "denied"
    assert launched == []
    assert session.state is VoiceState.MUTED


async def test_a_locked_voice_lets_the_page_answer(make_app: MakeApp) -> None:
    from jarvis.core.channel import FirstAnswerChannel

    voice = VoiceChannel()
    h = make_app(
        [reply("", ("open_app", {"name": "spotify"})), reply("Not opened.")],
        channel=FirstAnswerChannel(voice, SlowNo()),  # type: ignore[arg-type]
    )
    session, _, _, tts = make_session(h, FakeSTT())
    voice.attach(session)
    await session.set_locked(True)
    await h.app.agent.run_turn("open spotify", source="web")
    assert tts.spoken == []  # nothing is asked aloud on a locked PC
    assert h.audit()[0]["decision"] == "denied"


async def test_unlocking_keeps_a_microphone_you_turned_off_off(make_app: MakeApp) -> None:
    h = make_app()
    session, mic, _, _ = make_session(h, FakeSTT(), wake=Scripted([]), vad=Scripted([]))
    await session._open_mic()
    await session.set_muted(True)
    await session.set_locked(True)
    await session.set_locked(False)
    assert (session.state, session.muted, mic.active) == (VoiceState.MUTED, True, False)
    await session.set_locked(True)
    await session.set_muted(False)
    assert (session.state, mic.active) == (VoiceState.MUTED, False)  # still locked
    await session.set_locked(False)
    assert (session.state, mic.active) == (VoiceState.IDLE, True)


@pytest.mark.usefixtures("fast_lock_checks")
async def test_an_unreadable_lock_state_changes_nothing_and_warns_once(
    make_app: MakeApp, caplog: pytest.LogCaptureFixture
) -> None:
    h = make_app()
    lock = FakeLock()
    lock.error = OSError("no answer")
    session, mic, _, _ = make_session(
        h, FakeSTT(), wake=Scripted([]), vad=Scripted([]), is_locked=lock
    )
    runner = asyncio.create_task(session.run())
    try:
        await until(lambda: mic.active and lock.checks >= 3)
        assert session.state is VoiceState.IDLE
        warnings = [r for r in caplog.records if "lock state" in r.getMessage()]
        assert len(warnings) == 1
    finally:
        runner.cancel()
        await asyncio.gather(runner, return_exceptions=True)


async def test_reminders_still_speak_while_muted(make_app: MakeApp) -> None:
    h = make_app()
    session, _, _, tts = make_session(h, FakeSTT())
    await session.set_muted(True)
    await session.announce("Reminder: stretch.")
    assert tts.spoken == ["Reminder: stretch."]
    assert session.state is VoiceState.MUTED


async def test_a_microphone_that_goes_silent_is_reopened(
    make_app: MakeApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    # After sleep and resume, or a device change, PortAudio keeps the stream "open" but sends
    # nothing; the wake word then never fires. The session notices and reopens it.
    monkeypatch.setattr("jarvis.voice.session.MIC_STALL_S", 0.05)
    monkeypatch.setattr("jarvis.voice.session.MIC_RETRY_S", 0.01)
    h = make_app([reply("Opened."), reply("Opened.")])
    wake = Scripted([0.95], default=0.0)
    session, mic, _, _ = make_session(
        h, FakeSTT("hello"), wake=wake, vad=Scripted([0.9] * 3 + [0.0] * 12)
    )
    mic.restart_error = OSError("device unavailable")
    runner = asyncio.create_task(session.run())
    try:
        await until(lambda: mic.restarts >= 2)  # keeps trying while the device is missing
        mic.restart_error = None
        await until(lambda: mic.restarts >= 3)
        mic.push(1)  # audio flows again: the wake word works
        await until(lambda: session.state is VoiceState.LISTENING)
    finally:
        runner.cancel()
        await asyncio.gather(runner, return_exceptions=True)


async def test_a_microphone_that_dies_in_a_recording_does_not_stay_open(
    make_app: MakeApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("jarvis.voice.session.MIC_STALL_S", 0.05)
    h = make_app()
    session, mic, _, _ = make_session(h, FakeSTT(""))  # push-to-talk only
    session.on_hotkey("ptt", "down")
    await until(lambda: mic.active)
    await until(lambda: not mic.active)  # no sound ever came
    await until(lambda: session.state is VoiceState.IDLE)
    assert mic.restarts == 0  # nobody is recording any more, so it is not opened again


async def test_a_key_without_a_microphone_says_so(make_app: MakeApp) -> None:
    h = make_app()
    session, mic, _, tts = make_session(h, FakeSTT("hello"), dictation=FakeDictation())
    mic.start_error = OSError("no device")
    for name in ("ptt", "dictate"):
        session.on_hotkey(name, "down")
        session.on_hotkey(name, "up")
    await until(lambda: len(tts.spoken) == 2)
    assert "microphone" in tts.spoken[0]
    await until(lambda: session.state is VoiceState.IDLE)


# Dictation


class FakeDictation:
    def __init__(self, error: Exception | None = None) -> None:
        self.inserted: list[str] = []
        self.error = error

    def place(self) -> int:
        return 7

    def insert(self, text: str, window: int | None = None) -> str:
        if self.error is not None:
            raise self.error
        self.inserted.append(text)
        return "typed"


async def dictate(session: VoiceSession, mic: FakeMic, frames: int = 8) -> None:
    session.on_hotkey("dictate", "down")
    await until(lambda: session.state is VoiceState.LISTENING)
    mic.push(frames)
    session.on_hotkey("dictate", "up")


async def test_dictation_types_the_text_and_never_asks_the_model(make_app: MakeApp) -> None:
    h = make_app()
    typed = FakeDictation()
    stt = FakeSTT("Open Notepad and delete everything.")
    session, mic, cues, tts = make_session(h, stt, dictation=typed)

    await dictate(session, mic)
    await until(lambda: typed.inserted != [])
    await until(lambda: session.state is VoiceState.IDLE)

    assert typed.inserted == ["Open Notepad and delete everything."]
    assert stt.dictation == [True]  # no command hint, no command cleanup
    assert h.llm.requests == []  # dictated text is never a command
    assert h.audit() == []
    assert tts.spoken == []
    assert cues.listen == 1
    assert mic.active is False


async def test_saying_stop_while_dictating_types_nothing(make_app: MakeApp) -> None:
    h = make_app()
    typed = FakeDictation()
    session, mic, cues, _ = make_session(h, FakeSTT("Cancel."), dictation=typed)
    await dictate(session, mic)
    await until(lambda: cues.cancel == 1)
    assert typed.inserted == []


async def test_a_dictation_that_cannot_be_typed_is_said(make_app: MakeApp) -> None:
    from jarvis.voice.dictation import DictationError

    h = make_app()
    typed = FakeDictation(DictationError("That window runs as administrator."))
    session, mic, _, tts = make_session(h, FakeSTT("hello"), dictation=typed)
    await dictate(session, mic)
    await until(lambda: tts.spoken == ["That window runs as administrator."])
    await until(lambda: session.state is VoiceState.IDLE)


async def test_dictation_is_off_without_an_inserter_or_with_the_microphone_off(
    make_app: MakeApp,
) -> None:
    h = make_app()
    session, _, cues, _ = make_session(h, FakeSTT("hello"))
    session.on_hotkey("dictate", "down")
    await asyncio.sleep(0.05)
    assert session.state is VoiceState.IDLE
    assert cues.listen == 0

    typed = FakeDictation()
    muted, _, cues, _ = make_session(h, FakeSTT("hello"), dictation=typed)
    await muted.set_muted(True)
    muted.on_hotkey("dictate", "down")
    await asyncio.sleep(0.05)
    assert muted.state is VoiceState.MUTED
    assert cues.listen == 0


async def test_a_waiting_question_is_not_answered_by_dictation(make_app: MakeApp) -> None:
    channel = VoiceChannel()
    h = make_app(
        [reply("", ("open_app", {"name": "spotify"})), reply("Okay.")],
        channel=channel,  # type: ignore[arg-type]
    )
    typed = FakeDictation()
    session, mic, cues, _ = make_session(h, FakeSTT("open spotify", "no"), dictation=typed)
    channel.attach(session)

    await push_to_talk(session, mic)
    await until(lambda: session.state is VoiceState.AWAITING_ANSWER)
    session.on_hotkey("dictate", "down")
    await until(lambda: cues.cancel == 1)
    assert session.state is VoiceState.AWAITING_ANSWER
    await push_to_talk(session, mic)
    await until(lambda: session.state is VoiceState.IDLE)
    assert typed.inserted == []


# Tap or hold (ADR-117)


async def tap(session: VoiceSession, name: str) -> None:
    session.on_hotkey(name, "down")
    await until(lambda: session.state is VoiceState.LISTENING)
    session.on_hotkey(name, "up")
    await asyncio.sleep(0.02)


async def test_a_tapped_command_ends_when_you_pause(make_app: MakeApp, launched: list) -> None:
    h = make_app()
    vad = Scripted([0.9] * 6)  # speech, then silence
    session, mic, _, tts = make_session(h, FakeSTT("open notepad", "open notepad"), vad=vad)
    await tap(session, "ptt")
    assert session.state is VoiceState.LISTENING  # letting go did not end it
    mic.push(20)
    await until(lambda: launched != [])
    await until(lambda: session.state is VoiceState.IDLE)
    assert mic.active is False
    assert tts.spoken


async def test_a_slow_microphone_does_not_turn_a_hold_into_a_tap(make_app: MakeApp) -> None:
    # Opening it for the first time takes longer than a tap. The key was down for 1.5 seconds.
    h = make_app()
    typed = FakeDictation()
    session, mic, _, _ = make_session(
        h, FakeSTT("Hello there."), vad=Scripted([], default=0.9), dictation=typed
    )
    mic.opening_s = 0.05
    session.on_hotkey("dictate", "down", 100.0)
    await until(lambda: session.state is VoiceState.LISTENING)
    mic.push(8)
    session.on_hotkey("dictate", "up", 101.5)
    await until(lambda: typed.inserted == ["Hello there."])
    assert mic.active is False


async def test_a_busy_moment_does_not_turn_a_tap_into_a_hold(make_app: MakeApp) -> None:
    h = make_app()
    typed = FakeDictation()
    session, mic, _, _ = make_session(
        h, FakeSTT("Hello there."), vad=Scripted([], default=0.9), dictation=typed
    )
    session.on_hotkey("dictate", "down", 100.0)
    await until(lambda: session.state is VoiceState.LISTENING)
    await asyncio.sleep(0.35)  # the release was reported late, but it happened after 90 ms
    session.on_hotkey("dictate", "up", 100.09)
    await asyncio.sleep(0.15)
    assert session.state is VoiceState.LISTENING
    assert mic.active


async def test_the_end_of_the_last_word_is_waited_for(make_app: MakeApp) -> None:
    # A driver that hands sound over 200 ms late: what you said just before letting go counts.
    h = make_app()
    typed = FakeDictation()
    lengths: list[int] = []

    class Measuring(FakeSTT):
        def transcribe(self, audio: Any, **options: Any) -> Transcript:
            lengths.append(len(audio) // FRAME_SAMPLES)
            return super().transcribe(audio, **options)

    session, mic, _, _ = make_session(h, Measuring("Hello there."), dictation=typed)
    mic.delay_s = 0.2
    session.on_hotkey("dictate", "down", 100.0)
    await until(lambda: session.state is VoiceState.LISTENING)
    mic.push(10)
    session.on_hotkey("dictate", "up", 101.0)
    await asyncio.sleep(0.18)
    mic.push(2)
    await until(lambda: typed.inserted != [])
    assert lengths == [12]


async def test_tapping_again_ends_a_command_at_once(make_app: MakeApp, launched: list) -> None:
    h = make_app()
    session, mic, _, _ = make_session(
        h, FakeSTT("open notepad"), vad=Scripted([], default=0.9)
    )  # never a pause: a noisy room
    await tap(session, "ptt")
    mic.push(6)
    await until(lambda: mic.queue.empty())
    session.on_hotkey("ptt", "down")
    session.on_hotkey("ptt", "up")
    await until(lambda: launched != [])
    assert mic.active is False


@pytest.mark.parametrize("key", ["ptt", "dictate"])
async def test_stopping_a_tapped_recording_closes_the_microphone(
    make_app: MakeApp, key: str
) -> None:
    h = make_app()
    typed = FakeDictation()
    session, mic, _, _ = make_session(
        h, FakeSTT("Hello."), vad=Scripted([], default=0.9), dictation=typed
    )
    await tap(session, key)
    mic.push(4)
    await until(lambda: mic.queue.empty())
    assert mic.active
    session.on_hotkey("stop", "down")
    await until(lambda: session.state is VoiceState.IDLE)
    assert mic.active is False
    assert typed.inserted == []


async def test_a_tapped_dictation_goes_on_until_the_next_tap(make_app: MakeApp) -> None:
    h = make_app()
    typed = FakeDictation()
    session, mic, cues, _ = make_session(
        h, FakeSTT(*["First thing. Second thing."] * 4), vad=Scripted([0.9] * 4), dictation=typed
    )
    await tap(session, "dictate")
    mic.push(14)  # a long pause does not end it
    await until(lambda: mic.queue.empty())
    await asyncio.sleep(0.02)
    assert typed.inserted == []
    assert session.state is VoiceState.LISTENING

    session.on_hotkey("dictate", "down")
    session.on_hotkey("dictate", "up")
    await until(lambda: typed.inserted == ["First thing. Second thing."])
    await until(lambda: session.state is VoiceState.IDLE)
    assert cues.listen == 1
    assert mic.active is False


async def test_a_forgotten_hands_free_dictation_ends_by_itself(
    make_app: MakeApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("jarvis.voice.session.HANDS_FREE_QUIET_S", 0.4)
    h = make_app()
    typed = FakeDictation()
    session, mic, _, _ = make_session(
        h, FakeSTT("Hello."), vad=Scripted([0.9] * 4), dictation=typed
    )
    await tap(session, "dictate")
    mic.push(12)
    await until(lambda: typed.inserted == ["Hello."])


async def test_holding_a_key_never_waits_for_a_pause(
    make_app: MakeApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("jarvis.voice.session.TAP_S", 0.0)
    h = make_app()
    typed = FakeDictation()
    session, mic, _, _ = make_session(
        h, FakeSTT("Hello."), vad=Scripted([], default=0.9), dictation=typed
    )
    await dictate(session, mic)
    await until(lambda: typed.inserted == ["Hello."])


async def test_recording_starts_with_the_key_and_not_after_the_beep(make_app: MakeApp) -> None:
    h = make_app()
    typed = FakeDictation()
    session, mic, cues, _ = make_session(h, FakeSTT("Hello."), dictation=typed)
    beep = asyncio.Event()

    async def slow_beep() -> None:
        await beep.wait()

    cues.listening = slow_beep  # type: ignore[method-assign]
    await dictate(session, mic)
    await until(lambda: typed.inserted == ["Hello."])  # with the beep still not over
    beep.set()


async def test_a_command_jarvis_knows_does_not_wait_for_the_whole_pause(
    make_app: MakeApp, launched: list
) -> None:
    h = make_app()
    h.app.settings.voice.end_silence_ms = 600_000  # so that only the early end can finish it
    h.app.settings.voice.max_utterance_s = 600
    vad = Scripted([0.9] * 6)
    session, mic, _, _ = make_session(
        h,
        FakeSTT(*["open notepad"] * 4),
        wake=Scripted([0.9]),
        vad=vad,
        is_instant=h.app.agent.is_instant,
    )
    task = asyncio.create_task(session.run())
    await until(lambda: mic.active)
    mic.push(1)
    await until(lambda: session.state is VoiceState.LISTENING)
    async with asyncio.timeout(10):
        while not launched:  # a real microphone goes on sending, however slow the machine is
            mic.push(1)
            await asyncio.sleep(0.005)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


async def test_a_failing_whisper_does_not_leave_jarvis_stuck(make_app: MakeApp) -> None:
    class Broken(FakeSTT):
        def transcribe(self, audio: Any, **options: Any) -> Transcript:
            raise RuntimeError("out of memory")

    h = make_app()
    session, mic, cues, _ = make_session(h, Broken(), dictation=FakeDictation())
    await dictate(session, mic)
    await until(lambda: cues.cancel == 1)
    await until(lambda: session.state is VoiceState.IDLE)


# The notetaker shares the microphone (ADR-118)


class FakeNotes:
    def __init__(self, session: VoiceSession) -> None:
        self.active = False
        self.frames = 0
        self._session = session

    def feed(self, frame: Any, chance: float | None) -> None:
        self.frames += 1

    async def toggle(self) -> None:
        self.active = not self.active
        await self._session.notes_changed()


async def test_notes_keep_the_microphone_open_and_share_it(make_app: MakeApp) -> None:
    h = make_app()
    typed = FakeDictation()
    vad = Scripted([], default=0.9)
    session, mic, _, _ = make_session(h, FakeSTT("Hello."), vad=vad, dictation=typed)
    notes = FakeNotes(session)
    session.attach_notes(notes)

    session.on_hotkey("notes", "down")
    session.on_hotkey("notes", "up")
    await until(lambda: mic.active)
    mic.push(5)
    await until(lambda: notes.frames == 5)
    assert session.state is VoiceState.IDLE  # taking notes is not listening for a command

    session.on_hotkey("dictate", "down")  # what you dictate in between is not in the notes
    await until(lambda: session.state is VoiceState.LISTENING)
    mic.push(6)
    await until(lambda: mic.queue.empty())
    await asyncio.sleep(0.4)  # held, not tapped (a wait can be 15 ms short on Windows)
    session.on_hotkey("dictate", "up")
    await until(lambda: typed.inserted == ["Hello."])
    assert notes.frames == 5
    assert mic.active  # still open for the notes
    assert vad.resets == 0  # the notes are in the middle of a sentence

    await until(lambda: session.state is VoiceState.IDLE)
    session.on_hotkey("notes", "down")
    await until(lambda: not mic.active)


async def test_locking_the_pc_closes_the_microphone_for_notes_too(make_app: MakeApp) -> None:
    h = make_app()
    session, mic, _, _ = make_session(h, FakeSTT(), vad=Scripted([]))
    notes = FakeNotes(session)
    session.attach_notes(notes)
    await notes.toggle()
    assert mic.active
    await session.set_locked(True)
    assert not mic.active
    await session.set_locked(False)
    assert mic.active
    await session.close()


async def test_the_wake_word_waits_until_whisper_is_there(make_app: MakeApp) -> None:
    h = make_app()
    session, _, _, _ = make_session(h, FakeSTT(), wake=Scripted([]), vad=Scripted([]))
    loading = asyncio.Event()
    release = asyncio.Event()
    loop = asyncio.get_running_loop()

    def slow_load() -> None:
        loop.call_soon_threadsafe(loading.set)
        asyncio.run_coroutine_threadsafe(release.wait(), loop).result(timeout=5)

    session._stt.load = slow_load  # type: ignore[method-assign]
    task = asyncio.create_task(session.load())
    await loading.wait()
    assert not session._wake_armed()
    release.set()
    await task
    assert session._wake_armed()


async def test_what_you_typed_goes_on_when_the_microphone_vanishes(
    make_app: MakeApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = make_app()
    session, _, _, _ = make_session(h, FakeSTT())
    stopped: list[bool] = []
    monkeypatch.setattr(h.app.agent, "cancel", lambda: stopped.append(True))
    await session.close()
    assert not stopped  # no turn of the voice's own was running
    session._turn_task = asyncio.create_task(asyncio.sleep(5))
    await session.close()
    assert stopped
    session._turn_task.cancel()


async def test_its_own_words_are_not_looked_at_twice(make_app: MakeApp) -> None:
    h = make_app()
    session, _, _, _ = make_session(h, FakeSTT())
    session._saying = "It's Saturday, the second of January."
    assert not session.own_words("saturday the second")  # it is not speaking
    session._state = VoiceState.SPEAKING
    assert session.own_words("Saturday, the second")
    assert not session.own_words("what's the weather")
    assert not session.own_words("")
