"""The app of a longer request opens while you are still talking (ADR-179)."""

from __future__ import annotations

import asyncio

import pytest

from jarvis.core.head_start import HeadStart, first_app
from jarvis.voice.known_voice import Heard
from jarvis.voice.session import VoiceState
from tests.conftest import MakeApp
from tests.unit.test_voice_session import FakeSTT, Scripted, make_session, until


async def you() -> bool:
    return True


async def somebody() -> bool:
    return False


@pytest.mark.parametrize(
    ("words", "app"),
    [
        ("open notepad and wri", "notepad"),
        ("Jarvis, please open Notepad, and then type hello", "notepad"),
        ("launch visual studio code then open", "visual studio code"),
        ("In Notepad, write that", "notepad"),
        ("open notepad", ""),  # a whole command: that one starts by itself at the next pause
        ("open notepad and", ""),  # nothing follows yet
        ("open the report and send it", "report"),  # no app is called that
        ("remind me to open notepad and write", ""),
        ("close notepad and open paint", ""),
        ("", ""),
    ],
)
def test_the_first_app_of_a_longer_request(words: str, app: str) -> None:
    assert first_app(words)[0] == app


async def test_it_opens_once_two_looks_agree(make_app: MakeApp, launched: list) -> None:
    h = make_app()
    early = HeadStart(h.app.agent)
    assert not await early._opened("open note", you)
    assert not await early._opened("open notepad and wr", you)
    assert await early._opened("open notepad and write that", you)
    assert not await early._opened("open notepad and write that I am late", you)
    assert [entry.name for entry in launched] == ["Notepad"]
    early.begin()
    assert not await early._opened("open notepad and wr", you)  # a new request, one look


async def test_one_look_is_enough_when_the_sentence_has_moved_on(
    make_app: MakeApp, launched: list
) -> None:
    """A slow PC gets only one or two looks at a whole sentence."""
    h = make_app()
    early = HeadStart(h.app.agent)
    assert await early._opened("open notepad and write that the meeting", you)
    assert [entry.name for entry in launched] == ["Notepad"]


async def test_words_that_change_open_nothing(make_app: MakeApp, launched: list) -> None:
    h = make_app()
    early = HeadStart(h.app.agent)
    for words in ("open notes and wr", "open notepad and wr", "open note and write"):
        assert not await early._opened(words, you)
    assert launched == []


async def test_what_needs_a_yes_waits_for_the_end(make_app: MakeApp, launched: list) -> None:
    h = make_app()
    early = HeadStart(h.app.agent)
    h.app.settings.safety.app_allowlist = ["Calculator"]
    for _ in range(3):
        assert not await early._opened("open notepad and delete", you)
    assert launched == []
    assert h.channel.requests == []  # nobody was asked while they were talking


async def test_it_does_not_cut_in_while_something_runs(
    make_app: MakeApp, launched: list, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = make_app()
    monkeypatch.setattr(type(h.app.agent), "busy", property(lambda _: True))
    early = HeadStart(h.app.agent)
    for _ in range(3):
        assert not await early._opened("open notepad and write", you)
    assert launched == []


async def test_the_request_itself_waits_for_the_app(make_app: MakeApp, launched: list) -> None:
    """Said to its end while the app still starts: one after the other, never both at once."""
    h = make_app()
    early = HeadStart(h.app.agent)
    await early._opened("open notepad and wr", you)
    opening = asyncio.create_task(early._opened("open notepad and write", you))
    await asyncio.sleep(0)
    result = await h.app.agent.run_turn("what time is it")
    assert await opening
    assert result.text
    assert [entry.name for entry in launched] == ["Notepad"]


async def test_another_voice_opens_nothing_early(make_app: MakeApp, launched: list) -> None:
    h = make_app()
    early = HeadStart(h.app.agent)
    for _ in range(3):
        assert not await early._opened("open notepad and write", somebody)
    assert launched == []
    assert await early._opened("open notepad and write", you)  # enough speech to tell by now


class Voice:
    """A voice that Jarvis knows, and whose voice it hears."""

    known = True

    def __init__(self, you: bool) -> None:
        self.you = you

    def load(self) -> None: ...

    def check(self, speech: object) -> Heard:
        return Heard(self.you, 0.9, 2.0)


@pytest.mark.parametrize("yours", [True, False])
async def test_from_the_microphone(make_app: MakeApp, launched: list, yours: bool) -> None:
    """The wake word, and you go on talking: the app is there before you stop."""
    h = make_app()
    h.app.settings.voice.end_silence_ms = h.app.settings.voice.max_utterance_s = 600_000
    session, mic, _, _ = make_session(
        h,
        FakeSTT(*["open notepad and write that"] * 400),
        wake=Scripted([0.9]),
        vad=Scripted([0.9] * 100_000),
        voice=Voice(yours),
        head_start=HeadStart(h.app.agent),
    )
    task = asyncio.create_task(session.run())
    await until(lambda: mic.active)
    mic.push(1)
    await until(lambda: session.state is VoiceState.LISTENING)
    ends = asyncio.get_running_loop().time() + (10 if yours else 2.5)
    while not launched and asyncio.get_running_loop().time() < ends:
        mic.push(1)
        await asyncio.sleep(0.04)  # as fast as a microphone, or nothing is ever only on its way
    assert [entry.name for entry in launched] == (["Notepad"] if yours else [])
    assert session.state is VoiceState.LISTENING
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
