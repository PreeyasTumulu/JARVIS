"""Talking over Jarvis (ADR-177, ADR-204): it decides, and stops or talks on. No sound anywhere."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from typing import Any

import numpy as np
import pytest

from jarvis.voice.addressee import Verdict
from jarvis.voice.audio import FRAME_SAMPLES, Audio
from jarvis.voice.known_voice import Heard
from jarvis.voice.session import VoiceState
from jarvis.voice.stt import Transcript
from jarvis.voice.talk_over import EVEN_FRAMES, SETTLES_FRAMES, SpeechMic, TalkOver, echoes
from tests.conftest import FakeTTS, MakeApp
from tests.unit.test_voice_session import FakeSTT, Scripted, make_session, until

STORY = "Chess came from India around the sixth century."
QUIET, WORDS, PAUSE = [0.0], [0.9] * 8, [0.0] * 8


class Player(FakeTTS):
    """Speaks until it is told to stop, and can be made quieter."""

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

    def quieter(self) -> None:
        self.log.append("quieter")

    def louder(self) -> None:
        self.log.append("louder")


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
LATER = QUIET * EVEN_FRAMES + WORDS + PAUSE


async def test_stop_said_over_it_stops_it(make_app: MakeApp) -> None:
    _, session, tts = talking(make_app, "stop", SPOKEN)
    speaks(session)
    await until(lambda: session.state is VoiceState.IDLE and bool(tts.spoken))
    assert tts.spoken == [STORY]
    assert tts.log[0] == "stop"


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
@pytest.mark.parametrize("when", [SPOKEN, LATER], ids=["at the start", "later"])
async def test_what_was_not_for_it_never_breaks_its_voice(
    make_app: MakeApp, said: str, why: str, when: list[float]
) -> None:
    h, session, tts = talking(make_app, said, when, judge=Asked(for_jarvis=False))
    speaks(session)
    await until(lambda: tts.log.count("louder") == 1)
    assert tts.log == (["louder"] if when is SPOKEN else ["quieter", "louder"])
    assert session.state is VoiceState.SPEAKING
    tts.over.set()
    await until(lambda: session.state is VoiceState.IDLE)
    assert h.app.history.recent() == []


async def test_mistaken_twice_it_stays_as_loud_as_it_is(make_app: MakeApp) -> None:
    """Where its own voice comes back through the microphone, that is not to be heard."""
    _, session, tts = talking(make_app, "", QUIET * EVEN_FRAMES + (WORDS + PAUSE) * 8)
    speaks(session)
    await until(lambda: tts.log.count("louder") == 6)
    await asyncio.sleep(0.05)
    assert tts.log == ["quieter", "louder"] * 2 + ["louder"] * 4  # and then it only talks
    assert session.state is VoiceState.SPEAKING


async def test_who_talks_on_over_its_beginning_is_heard_better_then() -> None:
    tts = Player()

    class Live:
        seconds = 1.0

        def feed(self, *_: Any) -> None:
            return None

    async def meant(_: Any) -> bool:
        return True

    chances = QUIET * SETTLES_FRAMES + WORDS * 4 + PAUSE
    await TalkOver(heard_from(len(chances)), Scripted(list(chances))).listen(tts, Live, meant)
    assert tts.log == ["quieter", "louder"]  # the stop comes from whoever it was meant for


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
    await until(lambda: len(tts.spoken) == 2 if you else tts.log == ["louder"])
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
    assert tts.log == ["stop"]
    await talk
    assert session.state is VoiceState.LISTENING


async def test_with_the_wake_word_it_has_to_be_called(make_app: MakeApp) -> None:
    said = "what is running in the background"
    options: dict[str, Any] = {"hands_free": False, "wake": Scripted([])}
    _, session, tts = talking(make_app, said, SPOKEN, **options)
    speaks(session)
    await until(lambda: tts.log == ["louder"])
    await session.stop()


@pytest.mark.parametrize("off", ["echo stays in", "keys only", "no quieter"])
async def test_where_it_does_not_listen(make_app: MakeApp, off: str) -> None:
    options: dict[str, Any] = {"hands_free": False} if off == "keys only" else {}
    _, session, tts = talking(make_app, "stop", SPOKEN, clear=off != "echo stays in", **options)
    if off == "no quieter":  # the voice that is built into Windows
        session._tts = plain = FakeTTS()
        speaks(session)
        await until(lambda: plain.spoken == [STORY])
        return
    speaks(session)
    await until(lambda: bool(tts.spoken))
    await asyncio.sleep(0.05)
    assert tts.log == []
    await session.stop()


async def test_a_failure_does_not_leave_it_quiet() -> None:
    tts = Player()

    class Live:
        def feed(self, *_: Any) -> None:
            return None

    async def broken(_: Any) -> bool:
        raise RuntimeError("Whisper failed")

    over = TalkOver(heard_from(len(LATER)), Scripted(list(LATER)))
    with pytest.raises(RuntimeError):
        await over.listen(tts, Live, broken)
    assert tts.log == ["quieter", "louder"]


def test_its_own_words() -> None:
    assert echoes("the sixth century", STORY)
    assert echoes("came from India around the six century", STORY)
    assert not echoes("stop", STORY)
    assert not echoes("open notepad", STORY)
