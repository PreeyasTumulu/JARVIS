"""Talking over Jarvis (ADR-177): it pauses, decides, and stops or goes on. No sound anywhere."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from typing import Any

import numpy as np
import pytest

from jarvis.voice import audio
from jarvis.voice.addressee import Verdict
from jarvis.voice.audio import FRAME_SAMPLES, Audio, AudioPlayer
from jarvis.voice.known_voice import Heard
from jarvis.voice.session import VoiceState
from jarvis.voice.stt import Transcript
from jarvis.voice.talk_over import SETTLES_FRAMES, SpeechMic, TalkOver, echoes
from tests.conftest import FakeTTS, MakeApp
from tests.unit.test_voice_session import FakeSTT, Scripted, make_session, until

STORY = "Chess came from India around the sixth century."
QUIET, WORDS, PAUSE = [0.0], [0.9] * 8, [0.0] * 8


class Player(FakeTTS):
    """Speaks until it is told to stop, and can be paused."""

    def __init__(self) -> None:
        super().__init__()
        self.over = asyncio.Event()
        self.log: list[str] = []

    async def speak(self, text: str) -> None:
        self.spoken.append(text)
        self.over.clear()
        await self.over.wait()

    async def stop(self) -> None:
        self.log.append("stop")
        self.over.set()

    def pause(self) -> None:
        self.log.append("pause")

    def resume(self) -> None:
        self.log.append("resume")


def heard_from(count: int, clear: bool = True) -> SpeechMic:
    """A microphone that hands over so many frames and then stays open."""

    def record(name: str | None, stop: threading.Event, give: Callable[[Audio], None]) -> bool:
        if not clear:
            return False
        for _ in range(count):
            give(np.full(FRAME_SAMPLES, 900, np.int16))
        stop.wait(5)
        return True

    return SpeechMic(None, record)


class Asked:
    """Stands in for the judge of hands-free sentences."""

    def __init__(self, for_jarvis: bool = True) -> None:
        self.for_jarvis = for_jarvis
        self.asked: list[str] = []

    async def decide(self, text: str, **_: Any) -> Verdict:
        self.asked.append(text)
        return Verdict(self.for_jarvis, "test")


def talking(
    make_app: MakeApp,
    said: str,
    chances: list[float],
    *,
    judge: Asked | None = None,
    clear: bool = True,
    **options: Any,
) -> tuple[Any, Any, Player]:
    h = make_app()
    tts = Player()
    over = TalkOver(heard_from(len(chances), clear), Scripted(chances))
    options = {"hands_free": True, "addressee": judge or Asked()} | options
    session, _, _, _ = make_session(
        h,
        FakeSTT(said),
        tts=tts,
        vad=Scripted([]),
        talk_over=over,
        **options,
    )
    return h, session, tts


def speaks(session: Any) -> None:
    session._spawn(session.announce(STORY))


SPOKEN = QUIET * SETTLES_FRAMES + WORDS + PAUSE


async def test_stop_said_over_it_stops_it(make_app: MakeApp) -> None:
    _, session, tts = talking(make_app, "stop", SPOKEN)
    speaks(session)
    await until(lambda: session.state is VoiceState.IDLE and bool(tts.spoken))
    assert tts.spoken == [STORY]
    assert tts.log[0] == "pause"
    assert "stop" in tts.log
    assert "resume" not in tts.log  # not one more word


async def test_a_command_said_over_it_is_done(make_app: MakeApp) -> None:
    judge = Asked()
    said = "what is running in the background"
    h, session, tts = talking(make_app, said, SPOKEN, judge=judge)
    speaks(session)
    await until(lambda: len(tts.spoken) == 2)
    assert judge.asked == [said]
    assert tts.spoken[1] == "Nothing in the background."
    await until(lambda: len(h.app.history.recent()) == 1)
    tts.over.set()
    await until(lambda: session.state is VoiceState.IDLE)


@pytest.mark.parametrize(
    ("said", "why"),
    [("", "no words"), ("dinner is ready", "not for it"), ("around the sixth century", "echo")],
)
async def test_what_was_not_for_it_only_pauses_it(make_app: MakeApp, said: str, why: str) -> None:
    h, session, tts = talking(make_app, said, SPOKEN, judge=Asked(for_jarvis=False))
    speaks(session)
    await until(lambda: tts.log == ["pause", "resume"])
    assert session.state is VoiceState.SPEAKING
    tts.over.set()
    await until(lambda: session.state is VoiceState.IDLE)
    assert h.app.history.recent() == []


async def test_after_two_wrong_pauses_it_talks_to_its_end(make_app: MakeApp) -> None:
    _, session, tts = talking(make_app, "", QUIET * SETTLES_FRAMES + (WORDS + PAUSE) * 4)
    speaks(session)
    await until(lambda: len(tts.log) >= 4)
    await asyncio.sleep(0.05)
    assert tts.log == ["pause", "resume"] * 2


class Voices:
    """Your voice is known, and this is somebody else's."""

    known = True

    def __init__(self, you: bool) -> None:
        self.you = you

    def load(self) -> None:
        return None

    def check(self, sound: Any) -> Heard:
        return Heard(self.you, 0.9 if self.you else 0.1, 1.0)

    def add(self, heard: Heard) -> None:
        return None


@pytest.mark.parametrize("you", [True, False])
async def test_only_your_voice_gives_it_something_to_do(make_app: MakeApp, you: bool) -> None:
    said = "what is running in the background"
    _, session, tts = talking(make_app, said, SPOKEN, voice=Voices(you))
    speaks(session)
    await until(lambda: len(tts.spoken) == 2 if you else tts.log == ["pause", "resume"])
    await session.stop()


async def test_only_called_by_its_name_it_listens(make_app: MakeApp) -> None:
    class OnlyTheName(FakeSTT):
        def transcribe(self, audio: Any, **_: Any) -> Transcript:
            return Transcript("", 1000, 5, named=True)

    tts = Player()
    vad = Scripted([0.0] * SETTLES_FRAMES + WORDS + PAUSE)
    session, *_ = make_session(
        make_app(),
        OnlyTheName(),
        tts=tts,
        vad=Scripted([]),
        wake=Scripted([]),
        talk_over=TalkOver(heard_from(SETTLES_FRAMES + 16), vad),
    )
    talk = asyncio.create_task(session._speak(STORY))
    await until(lambda: session.state is VoiceState.LISTENING)
    assert tts.log == ["pause", "stop"]
    await talk
    assert session.state is VoiceState.LISTENING


async def test_with_the_wake_word_it_has_to_be_called(make_app: MakeApp) -> None:
    said = "what is running in the background"
    options: dict[str, Any] = {"hands_free": False, "wake": Scripted([])}
    _, session, tts = talking(make_app, said, SPOKEN, **options)
    speaks(session)
    await until(lambda: tts.log == ["pause", "resume"])
    await session.stop()


@pytest.mark.parametrize("off", ["echo stays in", "keys only", "no pause"])
async def test_where_it_does_not_listen(make_app: MakeApp, off: str) -> None:
    options: dict[str, Any] = {"hands_free": False} if off == "keys only" else {}
    _, session, tts = talking(make_app, "stop", SPOKEN, clear=off != "echo stays in", **options)
    if off == "no pause":  # the voice that is built into Windows
        session._tts = plain = FakeTTS()
        speaks(session)
        await until(lambda: plain.spoken == [STORY])
        return
    speaks(session)
    await until(lambda: bool(tts.spoken))
    await asyncio.sleep(0.05)
    assert tts.log == []
    await session.stop()


async def test_a_failure_does_not_leave_it_paused() -> None:
    tts = Player()

    class Live:
        def feed(self, *_: Any) -> None:
            return None

    async def broken(_: Any) -> bool:
        raise RuntimeError("Whisper failed")

    over = TalkOver(heard_from(len(SPOKEN)), Scripted(list(SPOKEN)))
    with pytest.raises(RuntimeError):
        await over.listen(tts, Live, broken)
    assert tts.log == ["pause", "resume"]


def test_its_own_words() -> None:
    assert echoes("the sixth century", STORY)
    assert echoes("came from India around the six century", STORY)
    assert not echoes("stop", STORY)
    assert not echoes("open notepad", STORY)


def test_the_player_pauses_and_goes_on_a_little_before(monkeypatch: pytest.MonkeyPatch) -> None:
    written: list[int] = []
    player = AudioPlayer()

    class Out:
        def write(self, block: Audio) -> None:
            written.append(int(block[0]))
            if len(written) == 10:
                player.pause()
                threading.Timer(0.05, player.resume).start()

    monkeypatch.setattr(audio, "_open_stream", lambda *_, **__: Out())
    monkeypatch.setattr(audio, "_close_stream", lambda _: None)
    sound = np.repeat(np.arange(20, dtype=np.int16), 100)  # twenty blocks of 50 ms
    assert player.play(sound, 2000) is True
    assert written == [*range(10), *range(4, 20)]


def test_a_paused_player_can_be_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    class Out:
        def write(self, _: Audio) -> None:
            player.pause()
            threading.Timer(0.05, player.stop).start()

        def abort(self) -> None:
            return None

    player = AudioPlayer()
    monkeypatch.setattr(audio, "_open_stream", lambda *_, **__: Out())
    monkeypatch.setattr(audio, "_close_stream", lambda _: None)
    assert player.play(np.zeros(4000, np.int16), 2000) is False
