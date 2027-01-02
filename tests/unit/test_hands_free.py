"""Hands-free listening, typing by voice, and "improve my prompt": no microphone, no model."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
import yaml

from jarvis.config import DictationSettings, SafetySettings
from jarvis.core.agent import TurnResult, TurnStatus
from jarvis.core.events import (
    Event,
    HandsFreeChanged,
    TranscriptHeard,
    TranscriptPartial,
)
from jarvis.llm.router import CLOUD_TOOLS
from jarvis.llm.types import LLMError
from jarvis.voice.addressee import Addressee, Exchange, Why, shape
from jarvis.voice.dictation import DictationError, Inserter
from jarvis.voice.phrases import is_named
from jarvis.voice.session import STILL_LISTENING, VoiceSession, VoiceState
from jarvis.voice.stt import Transcript
from jarvis.voice.typing import starts_typing, until_the_end, words_to_type
from tests.conftest import FakeDesktop, Hang, Harness, MakeApp, reply
from tests.unit.test_phase35 import front, selection  # noqa: F401 (a fixture)
from tests.unit.test_voice_session import FakeMic, FakeSTT, Scripted, make_session, until

SENTENCES = yaml.safe_load(
    (Path(__file__).parents[1] / "fixtures" / "addressed.yaml").read_text(encoding="utf-8")
)
SPOKEN = [0.9] * 4 + [0.0] * 14  # one sentence and the pause after it, in 80 ms frames


# The gate


class Judge:
    """Says how likely it is that a sentence was for Jarvis, and remembers what it was asked."""

    def __init__(self, chance: float = 0.0) -> None:
        self.chance = chance
        self.asked: list[list[dict[str, Any]]] = []
        self.error: Exception | None = None

    async def __call__(self, messages: list[dict[str, Any]]) -> float:
        self.asked.append(messages)
        if self.error is not None:
            raise self.error
        return self.chance


def commands(*known: str) -> Callable[[str], Awaitable[bool]]:
    async def is_command(text: str) -> bool:
        return text.casefold().rstrip(".") in known

    return is_command


async def test_the_name_or_a_whole_command_needs_no_judge() -> None:
    judge = Judge()
    gate = Addressee(commands("open calculator"), judge)
    assert (await gate.decide("did you eat, Jarvis?")).why is Why.NAMED
    assert (await gate.decide("did you eat", named=True)).why is Why.NAMED
    assert (await gate.decide("Open calculator.")).why is Why.COMMAND
    assert judge.asked == []


@pytest.mark.parametrize(
    "text",
    [
        "did you eat",
        "I think we should leave at six",
        "I showed Jarvis to my friend",
        "can you turn off the fan",
        "send me the photos when you get home",
        "send me when you are free",
        "send me the photos later",
        "open the window it's hot in here",
        "where are my keys",
        "call me when you reach",
    ],
)
async def test_talk_is_dropped_without_asking_the_model(text: str) -> None:
    judge = Judge(1.0)
    verdict = await Addressee(commands(), judge).decide(text)
    assert (verdict.for_jarvis, verdict.why) == (False, Why.TALK)
    assert judge.asked == []


@pytest.mark.parametrize(
    "text",
    [
        "find the letter I sent to the bank",
        "send mom a message that we are late",
        "remind me to call our plumber",
        'create a new Word document and type "Welcome to our company"',
        "edit this document for grammar",
        "what is the capital of Peru",
        "how do you say thank you in French",
        "compose a to-do list",
    ],
)
def test_a_possible_request_is_left_for_the_model(text: str) -> None:
    assert shape(text) is None


@pytest.mark.parametrize(("chance", "taken"), [(0.95, True), (0.6, False), (0.0, False)])
async def test_the_model_has_to_be_sure(chance: float, taken: bool) -> None:
    verdict = await Addressee(commands(), Judge(chance)).decide(
        "find the letter I sent to the bank"
    )
    assert verdict.for_jarvis is taken
    assert verdict.why is (Why.JUDGED if taken else Why.JUDGED_TALK)


async def test_without_an_answer_from_the_model_it_is_not_for_jarvis() -> None:
    judge = Judge(1.0)
    judge.error = LLMError("offline")
    assert (
        await Addressee(commands(), judge).decide("find the letter I sent to the bank")
    ).why is Why.NO_JUDGE
    assert (
        await Addressee(commands(), None).decide("find the letter I sent to the bank")
    ).why is Why.NO_JUDGE


async def test_a_slow_answer_is_not_cancelled(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ollama stops loading the model when the request that needs it is cancelled."""
    monkeypatch.setattr("jarvis.voice.addressee.JUDGE_TIMEOUT_S", 0.05)
    loaded = asyncio.Event()
    asked = 0

    async def judge(messages: list[dict[str, Any]]) -> float:
        nonlocal asked
        asked += 1
        await loaded.wait()
        return 1.0

    gate = Addressee(commands(), judge)
    assert (await gate.decide("find the letter I sent to the bank")).why is Why.NO_JUDGE
    assert (await gate.decide("find my notes")).why is Why.NO_JUDGE
    assert asked == 1  # the first request goes on, and no second one queues behind it
    loaded.set()
    assert (await gate.decide("find the letter I sent to the bank")).for_jarvis


async def test_while_the_pc_plays_something_nothing_is_guessed() -> None:
    judge = Judge(1.0)
    gate = Addressee(commands("next song"), judge)
    assert (await gate.decide("find the letter I sent to the bank", strict=True)).why is Why.PLAYING
    assert (await gate.decide("next song", strict=True)).for_jarvis
    assert (
        await gate.decide("find the letter I sent to the bank", named=True, strict=True)
    ).for_jarvis
    assert judge.asked == []


async def test_short_words_after_an_answer_may_go_on_from_it() -> None:
    judge = Judge(1.0)
    gate = Addressee(commands(), judge)
    recent = Exchange("what's the weather today", "Sunny, 30 degrees.", ago_s=3)
    assert (await gate.decide("and tomorrow", before=recent)).for_jarvis
    assert "Sunny, 30 degrees." in judge.asked[0][-1]["content"]
    long_ago = Exchange("what's the weather today", "Sunny, 30 degrees.", ago_s=60)
    assert (await gate.decide("and tomorrow", before=long_ago)).why is Why.TALK


@pytest.mark.parametrize("part", ["by hand", "written_by_a_model", "never_tuned_on"])
async def test_no_talk_passes_the_rules_by_itself(
    make_app: MakeApp, desktop: FakeDesktop, part: str
) -> None:
    """The model decides what is uncertain; what the rules alone let through must be nothing."""
    h = make_app()
    gate = Addressee(h.app.agent.is_command, None)
    lines = (SENTENCES if part == "by hand" else SENTENCES[part])["talk"]
    assert len(lines) >= 25
    acted_on = [line for line in lines if (await gate.decide(line)).for_jarvis]
    assert acted_on == []
    # Nor while you watch a video, where "play ..." and "look for ..." mean YouTube.
    desktop.add("Rain sounds - YouTube - Brave", "brave")
    acted_on = [line for line in lines if (await gate.decide(line)).for_jarvis]
    assert acted_on == []


async def test_a_film_does_not_control_its_own_player(
    make_app: MakeApp, desktop: FakeDesktop
) -> None:
    """`strict`: the PC is playing something, so only whole commands count."""
    desktop.add("Rain sounds - YouTube - Brave", "brave")
    gate = Addressee(make_app().app.agent.is_command, Judge(0.99))
    for line in (
        "slow down",
        "faster",
        "start over",
        "look for the keys",
        "play with your sister",
        "search the house",
        "play the second one",
    ):
        assert (await gate.decide(line, strict=True)).why is Why.PLAYING, line
        assert (await gate.decide(line)).why is not Why.COMMAND, line  # nor certain in silence
    for line in (
        "go back 30 seconds",
        "slow down the video",
        "full screen",
        "turn on captions",
        "could you play the second video please",
        "next video",
        "play lofi beats on YouTube",
        "search this site for rain",
        "Jarvis, slow down",
    ):
        assert (await gate.decide(line, strict=True)).for_jarvis, line


@pytest.mark.parametrize(
    ("text", "named"),
    [
        ("Hey Jarvis, open the calculator", True),
        ("Open the calculator, Jarvis.", True),
        ("Jarvis?", True),
        ("I showed Jarvis to my friend", False),
        ("Open the calculator", False),
    ],
)
def test_being_called_by_name(text: str, named: bool) -> None:
    assert is_named(text) is named


# Typing by voice: the words


def test_the_words_that_start_and_end_typing() -> None:
    assert starts_typing("Type.")
    assert starts_typing("Start dictation")
    assert not starts_typing("type buy a pen")
    assert words_to_type("Type buy a pen.") == "buy a pen."
    assert words_to_type("please type out hello there") == "hello there"
    assert words_to_type("type of cable") is None
    assert words_to_type("type that") is None
    assert words_to_type("type a short email to Ravi") is None
    assert words_to_type("type that I am late") == "that I am late"
    assert words_to_type("what type is it") is None
    assert until_the_end("See you at six. Stop typing.") == ("See you at six.", True)
    assert until_the_end("Stop typing") == ("", True)
    assert until_the_end("Bye. I'm done typing.") == ("Bye.", True)
    assert until_the_end("I'll call when I'm done typing.")[1] is False
    assert until_the_end("She said stop typing so loud") == ("She said stop typing so loud", False)


# The session


class Typist:
    def __init__(self) -> None:
        self.inserted: list[tuple[str, int | None]] = []
        self.refuse: str | None = None
        self.moved = False

    def place(self) -> int:
        if self.refuse is not None:
            raise DictationError(self.refuse)
        return 7

    def insert(self, text: str, window: int | None = None) -> str:
        if self.moved and window is not None:
            raise DictationError("You switched windows, so I stopped typing.")
        self.inserted.append((text, window))
        return "typed"


class NamedSTT(FakeSTT):
    """Whisper with the name already taken off, as voice/stt.py does."""

    def transcribe(
        self, audio: Any, *, dictation: bool = False, draft: bool = False, **_: Any
    ) -> Transcript:
        heard = super().transcribe(audio, dictation=dictation, draft=draft)
        named = heard.text.startswith("Jarvis, ") or heard.text == "Jarvis"
        text = heard.text.removeprefix("Jarvis").lstrip(", ") if named else heard.text
        return Transcript(text, heard.audio_ms, heard.stt_ms, named)


@asynccontextmanager
async def listening(
    h: Harness, *texts: str, judge: Judge | None = None, **options: Any
) -> AsyncIterator[tuple[VoiceSession, FakeMic, list[Event]]]:
    """A running hands-free session. Each `say` below makes the next of `texts` heard."""
    events: list[Event] = []
    h.app.bus.subscribe(events.append)
    options.setdefault("vad", Scripted([]))
    options.setdefault("hands_free", True)
    gate = Addressee(h.app.agent.is_command, judge or Judge())
    session, mic, _, _ = make_session(h, NamedSTT(*texts), addressee=gate, **options)
    runner = asyncio.create_task(session.run())
    try:
        await until(lambda: session.state is VoiceState.IDLE and mic.active)
        yield session, mic, events
    finally:
        runner.cancel()
        await asyncio.gather(runner, return_exceptions=True)


def say(session: VoiceSession, mic: FakeMic) -> None:
    vad: Any = session._vad
    vad.values += SPOKEN
    mic.push(len(SPOKEN))


async def settled(session: VoiceSession, mic: FakeMic) -> None:
    """Everything said so far was heard and decided."""
    await until(lambda: mic.queue.empty() and session._live is None)
    await asyncio.sleep(0.05)
    await until(lambda: not session._judging.locked())


async def test_a_command_needs_no_name_and_no_key(make_app: MakeApp, launched: list) -> None:
    h = make_app()
    async with listening(h, "Open notepad.") as (session, mic, events):
        say(session, mic)
        await until(lambda: [entry.name for entry in launched] == ["Notepad"])
        await until(lambda: session.state is VoiceState.IDLE)
        assert mic.active  # it goes on listening
        assert HandsFreeChanged(True) in events
        assert [e.text for e in events if isinstance(e, TranscriptHeard)] == ["Open notepad."]
    assert h.llm.requests == []


async def test_talk_leaves_no_trace(make_app: MakeApp, caplog: pytest.LogCaptureFixture) -> None:
    h = make_app()
    judge = Judge(0.2)
    talk = ["did you talk to the landlord", "open the window please"]
    with caplog.at_level(logging.DEBUG):
        async with listening(h, *talk, judge=judge) as (session, mic, events):
            for _ in talk:
                say(session, mic)
                await settled(session, mic)
            assert session.state is VoiceState.IDLE
            assert not [e for e in events if isinstance(e, TranscriptHeard | TranscriptPartial)]
    assert h.llm.requests == []
    assert h.tts.spoken == []
    assert h.app.history.recent() == []
    assert "not for me" in caplog.text
    assert "landlord" not in caplog.text
    assert "window please" not in caplog.text


async def test_off_means_nothing_is_even_transcribed(make_app: MakeApp, launched: list) -> None:
    h = make_app()
    stt = NamedSTT("open notepad")
    gate = Addressee(h.app.agent.is_command, Judge())
    session, mic, _, _ = make_session(
        h, stt, addressee=gate, vad=Scripted([]), wake=Scripted([]), hands_free=False
    )
    runner = asyncio.create_task(session.run())
    try:
        await until(lambda: mic.active)
        say(session, mic)
        await until(mic.queue.empty)
        await asyncio.sleep(0.05)
        assert stt.calls == 0
        assert launched == []
    finally:
        runner.cancel()
        await asyncio.gather(runner, return_exceptions=True)


async def test_switching_it_on_and_off_by_voice(make_app: MakeApp) -> None:
    h = make_app()
    async with listening(h, "stop listening") as (session, mic, events):
        h.app.services.set_hands_free = session.set_hands_free
        say(session, mic)
        await until(lambda: not session.hands_free)
        await until(lambda: not mic.active)  # nothing else needs the microphone
        assert events.count(HandsFreeChanged(False)) == 1
        await until(lambda: session.state is VoiceState.IDLE)
        await h.app.agent.run_turn("start listening")
        assert session.hands_free
        assert mic.active


async def test_a_second_command_waits_for_the_first(make_app: MakeApp, launched: list) -> None:
    h = make_app([Hang()])
    judge = Judge(1.0)
    async with listening(h, "find the letter I sent to the bank", "open notepad", judge=judge) as (
        session,
        mic,
        _,
    ):
        say(session, mic)
        await until(lambda: h.app.agent.busy)
        say(session, mic)
        await until(lambda: bool(session._waiting))
        await settled(session, mic)
        assert h.app.agent.busy  # the first one was not cancelled
        assert launched == []
        h.app.agent.cancel()  # as if it were done
        await until(lambda: [entry.name for entry in launched] == ["Notepad"])


async def test_stop_ends_what_runs_and_what_waits(make_app: MakeApp, launched: list) -> None:
    h = make_app([Hang()])
    said = ("find the letter I sent to the bank", "open notepad", "stop")
    async with listening(h, *said, judge=Judge(1.0)) as (session, mic, _):
        say(session, mic)
        await until(lambda: h.app.agent.busy)
        say(session, mic)
        await until(lambda: bool(session._waiting))
        say(session, mic)
        await until(lambda: not h.app.agent.busy and not session._waiting)
        await asyncio.sleep(0.05)
        assert launched == []
        assert session.hands_free  # "stop" ends the work, "stop listening" the listening


async def test_stop_said_to_somebody_else_does_nothing(make_app: MakeApp) -> None:
    h = make_app()
    async with listening(h, "stop") as (session, mic, events):
        before = len(events)
        say(session, mic)
        await settled(session, mic)
        assert len(events) == before


async def test_what_the_pc_plays_is_not_guessed_at(make_app: MakeApp) -> None:
    h = make_app()
    judge = Judge(1.0)

    async def playing() -> bool:
        return True

    async with listening(
        h, "find the letter I sent to the bank", judge=judge, pc_plays=playing
    ) as (session, mic, _):
        say(session, mic)
        await settled(session, mic)
    assert judge.asked == []
    assert h.llm.requests == []


async def test_only_the_name_makes_it_listen_to_you(make_app: MakeApp) -> None:
    h = make_app()
    async with listening(h, "Jarvis") as (session, mic, _):
        say(session, mic)
        await until(lambda: session.state is VoiceState.LISTENING)


async def test_a_long_monologue_is_dropped_with_its_end(make_app: MakeApp) -> None:
    h = make_app(overrides={"voice": {"max_utterance_s": 1.5}})
    async with listening(h, "open notepad") as (session, mic, _):
        vad: Any = session._vad
        vad.values += [0.9] * 40 + [0.0] * 14
        mic.push(54)
        await until(mic.queue.empty)
        await asyncio.sleep(0.05)
        stt: Any = session._stt
        assert h.app.history.recent() == []
        assert session.state is VoiceState.IDLE
        say(session, mic)  # after the pause it listens again
        stt.texts = ["open notepad"]
        await until(lambda: bool(h.app.history.recent()))


HEAVY = "compare rust and go for a web backend in detail"


@pytest.mark.parametrize(("said", "cloud"), [(HEAVY, False), (f"Jarvis, {HEAVY}", True)])
async def test_a_sentence_without_the_name_stays_on_this_pc(
    make_app: MakeApp, monkeypatch: pytest.MonkeyPatch, said: str, cloud: bool
) -> None:
    h = make_app([reply("Rust is faster.")] * 2)
    asked: list[str] = []

    class Router:
        def __getattr__(self, name: str) -> Any:
            return None

        def wants_cloud(self, text: str) -> bool:
            asked.append(text)
            return False

    monkeypatch.setattr(h.app.agent, "router", Router(), raising=False)
    async with listening(h, said, judge=Judge(1.0)) as (session, mic, _):
        say(session, mic)
        await until(lambda: bool(h.app.history.recent()))
    assert bool(asked) is cloud


async def test_a_question_from_jarvis_is_answered_without_a_key(
    make_app: MakeApp, launched: list
) -> None:
    from jarvis.voice.channel import VoiceChannel

    channel = VoiceChannel()
    h = make_app(
        [reply("", ("open_app", {"name": "spotify"})), reply("Done.")],
        channel=channel,  # type: ignore[arg-type]
    )
    said = ("could you put spotify on", "yes")
    async with listening(h, *said, judge=Judge(1.0)) as (session, mic, _):
        channel.attach(session)
        say(session, mic)
        await until(lambda: h.tts.spoken == ["Should I open Spotify? Say yes or no."])
        await until(lambda: session.state is VoiceState.LISTENING)
        say(session, mic)
        await until(lambda: bool(launched))


# Typing by voice: the session


async def test_type_writes_what_you_say_until_stop_typing(make_app: MakeApp) -> None:
    h = make_app()
    typist = Typist()
    said = ("Type.", "Dear Ravi, thanks for the notes.", "See you at six. Stop typing.")
    async with listening(h, *said, dictation=typist) as (session, mic, events):
        say(session, mic)
        await until(lambda: session.state is VoiceState.LISTENING)
        say(session, mic)
        await until(lambda: len(typist.inserted) == 1)
        say(session, mic)
        await until(lambda: session.state is VoiceState.IDLE)
        assert typist.inserted == [
            ("Dear Ravi, thanks for the notes.", 7),
            ("See you at six.", 7),
        ]
        heard = [e.text for e in events if isinstance(e, TranscriptHeard)]
        assert heard == ["Type."]  # what you dictate is not Jarvis's business
        assert session.hands_free
    assert h.llm.requests == []


async def test_send_it_ends_typing_and_asks_before_it_sends(
    make_app: MakeApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ "Type", the message, "send it": in WhatsApp that reads the message back and waits."""
    h = make_app()
    typist = Typist()
    turns: list[str] = []

    async def run_turn(text: str, **_: Any) -> TurnResult:
        turns.append(text)
        return TurnResult("t", "", TurnStatus.OK, 0, 0)

    async def is_command(text: str) -> bool:
        return text == "send it"  # WhatsApp is in front

    monkeypatch.setattr(h.app.agent, "is_command", is_command)
    monkeypatch.setattr(h.app.agent, "run_turn", run_turn)
    async with listening(h, "Type.", "I'll be late. Send it.", dictation=typist) as (
        session,
        mic,
        _,
    ):
        say(session, mic)
        await until(lambda: session.state is VoiceState.LISTENING)
        say(session, mic)
        await until(lambda: turns == ["send it"])
        assert typist.inserted == [("I'll be late.", 7)]


async def test_send_it_is_only_words_in_an_app_that_sends_nothing(make_app: MakeApp) -> None:
    h = make_app()
    typist = Typist()
    async with listening(h, "Type.", "Print it. Send it.", dictation=typist) as (session, mic, _):
        say(session, mic)
        await until(lambda: session.state is VoiceState.LISTENING)
        say(session, mic)
        await until(lambda: typist.inserted == [("Print it. Send it.", 7)])


async def test_type_with_words_types_just_those(make_app: MakeApp) -> None:
    h = make_app()
    typist = Typist()
    said = "type buy a pen"
    async with listening(h, said, judge=Judge(1.0), dictation=typist) as (session, mic, _):
        say(session, mic)
        await until(lambda: typist.inserted == [("buy a pen", 7)])
        await until(lambda: session.state is VoiceState.IDLE)


async def test_typing_stops_when_you_switch_windows(make_app: MakeApp) -> None:
    h = make_app()
    typist = Typist()
    said = ("type", "this is private")
    async with listening(h, *said, dictation=typist) as (session, mic, _):
        say(session, mic)
        await until(lambda: session.state is VoiceState.LISTENING)
        typist.moved = True
        say(session, mic)
        await until(lambda: h.tts.spoken == ["You switched windows, so I stopped typing."])
        await until(lambda: session.state is VoiceState.IDLE)
        assert typist.inserted == []


async def test_typing_ends_by_itself_after_a_while(
    make_app: MakeApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("jarvis.voice.session.TYPING_QUIET_S", 1.0)
    h = make_app()
    async with listening(h, "type", dictation=Typist()) as (session, mic, _):
        say(session, mic)
        await until(lambda: session.state is VoiceState.LISTENING)
        mic.push(14)
        await until(lambda: session.state is VoiceState.IDLE)


class AppMic:
    """An app that writes down what you say with its own microphone."""

    def __init__(self) -> None:
        self.on = False
        self.stays_on = False
        self.ended: list[str] = []

    async def begin(self, text: str) -> int | None:
        self.on = starts_typing(text)
        return 7 if self.on else None

    async def listening(self, window: int) -> bool:
        return self.on

    async def end(self, window: int, command: str = "") -> bool:
        self.on = self.stays_on
        self.ended.append(command)
        return not self.on


async def test_an_app_can_write_with_its_own_microphone(make_app: MakeApp) -> None:
    """ "Type" in Claude (ADR-168): Jarvis writes nothing, says nothing, and only waits for the
    end, which it hands on so that the app forgets those words."""
    h = make_app()
    typist, app = Typist(), AppMic()
    said = ("Type.", "Write a poem about rain.", "Make it short. Stop typing.")
    async with listening(h, *said, dictation=typist, other_mic=app) as (session, mic, events):
        say(session, mic)
        await until(lambda: app.on and session.state is VoiceState.LISTENING)
        say(session, mic)
        say(session, mic)
        await until(lambda: session.state is VoiceState.IDLE)
        assert (app.on, app.ended) == (False, [" Stop typing."])
        heard = [e.text for e in events if isinstance(e, TranscriptHeard)]
        assert heard == ["Type."]
    assert (typist.inserted, h.tts.spoken, h.llm.requests) == ([], [], [])


async def test_the_apps_microphone_never_stays_on_behind_something_else(make_app: MakeApp) -> None:
    h = make_app()
    app = AppMic()
    async with listening(h, "type", "type", dictation=Typist(), other_mic=app) as (session, mic, _):
        say(session, mic)
        await until(lambda: app.on and session.state is VoiceState.LISTENING)
        await session.set_muted(True)
        await until(lambda: not app.on)
        await session.set_muted(False)
        await until(lambda: session.state is VoiceState.IDLE and mic.active)
        say(session, mic)
        await until(lambda: app.on and session.state is VoiceState.LISTENING)
        app.stays_on = True
        await session.stop()
        await until(lambda: h.tts.spoken == [STILL_LISTENING])


async def test_an_app_that_stopped_listening_by_itself(
    make_app: MakeApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("jarvis.voice.session.OTHER_MIC_CHECK_S", 0.01)
    h = make_app()
    app = AppMic()
    async with listening(h, "type", dictation=Typist(), other_mic=app) as (session, mic, _):
        say(session, mic)
        await until(lambda: app.on and session.state is VoiceState.LISTENING)
        app.on = False
        await until(lambda: session.state is VoiceState.IDLE)
        assert app.ended == [""]


async def test_a_place_that_must_not_be_typed_into(make_app: MakeApp) -> None:
    h = make_app()
    typist = Typist()
    typist.refuse = "I don't type there."
    async with listening(h, "type", dictation=typist) as (session, mic, _):
        say(session, mic)
        await until(lambda: h.tts.spoken == ["I don't type there."])
        await until(lambda: session.state is VoiceState.IDLE)


@pytest.mark.parametrize(
    ("exe", "allowed"), [("Notepad", True), ("WindowsTerminal", False), ("1Password", False)]
)
def test_where_typing_by_voice_goes(
    monkeypatch: pytest.MonkeyPatch, exe: str, allowed: bool
) -> None:
    monkeypatch.setattr("jarvis.platform.windows.foreground_window", lambda: 7)
    monkeypatch.setattr("jarvis.platform.windows.window_pid", lambda hwnd: 1)
    monkeypatch.setattr("jarvis.platform.windows.process_name", lambda pid: f"{exe}.exe")
    monkeypatch.setattr("jarvis.platform.sendinput.is_elevated", lambda pid: False)
    inserter = Inserter(DictationSettings(), SafetySettings())
    if allowed:
        assert inserter.place() == 7
    else:
        with pytest.raises(DictationError):
            inserter.place()


# Commands


async def test_a_sum_goes_into_calculator_when_you_look_at_it(
    make_app: MakeApp, desktop: FakeDesktop
) -> None:
    h = make_app()
    agent = h.app.agent
    assert (await agent._routed("10 plus 10")).name == "calculate"  # type: ignore[union-attr]
    front(desktop, "Calculator", "ApplicationFrameHost")
    routed = await agent._routed("10 plus 10")
    assert routed is not None
    assert routed.name == "calculator_show"


@pytest.mark.parametrize(
    ("said", "app", "text"),
    [
        ("in notepad, type buy a pen", "Notepad", "buy a pen"),
        ("Type buy a pen in notepad.", "Notepad", "buy a pen"),
    ],
)
async def test_type_in_an_app(make_app: MakeApp, said: str, app: str, text: str) -> None:
    import json

    routed = await make_app().app.agent._routed(said)
    assert routed is not None
    assert routed.name == "type_text"
    assert json.loads(routed.arguments) == {"app": app, "text": text}


@pytest.mark.parametrize(
    "said", ["type that in notepad", "in notepad, type a poem about rain", "type it in notepad"]
)
async def test_words_that_mean_something_else_are_for_the_model(
    make_app: MakeApp, said: str
) -> None:
    routed = await make_app().app.agent._routed(said)
    assert routed is None or routed.name != "type_text"


async def test_type_in_something_that_is_no_app(make_app: MakeApp) -> None:
    routed = await make_app().app.agent._routed("type I live in a small town")
    assert routed is None or routed.name != "type_text"


BETTER = "Write a short email to Ravi that asks for the June report by Friday."


async def test_improve_my_prompt_replaces_the_whole_box(
    make_app: MakeApp,
    desktop: FakeDesktop,
    selection: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    front(desktop, "Claude", "claude")
    h = make_app([reply(BETTER)])
    prompt, selection["selected"] = "mail ravi june report friday", None
    from jarvis.platform import sendinput

    press = sendinput.press_combo

    def press_combo(mods: list[int], vk: int) -> None:
        if vk == 0x41:  # Ctrl+A selects the prompt
            selection["selected"] = prompt
        press(mods, vk)

    monkeypatch.setattr("jarvis.platform.sendinput.press_combo", press_combo)
    result = await h.app.agent.run_turn("improve my prompt")
    assert selection["pasted"] == BETTER
    assert "Read it before you send it" in result.text
    assert desktop.clipboard == "what I copied before"
    assert prompt in h.llm.requests[0][-1]["content"]
    assert (0x0D not in [vk for _, vk in desktop.keys]) is True  # it never presses Enter


@pytest.mark.parametrize("exe", ["WindowsTerminal", "explorer"])
async def test_improve_my_prompt_leaves_terminals_and_folders_alone(
    make_app: MakeApp,
    desktop: FakeDesktop,
    selection: dict[str, Any],  # noqa: F811
    exe: str,
) -> None:
    front(desktop, "somewhere", exe)
    h = make_app()
    await h.app.agent.run_turn("improve my prompt")
    assert "pasted" not in selection
    assert desktop.keys == []
    assert h.llm.requests == []


def test_nothing_of_this_is_for_the_cloud() -> None:
    assert not {"improve_prompt", "hands_free", "type_text"} & set(CLOUD_TOOLS)
