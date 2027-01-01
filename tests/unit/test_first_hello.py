"""The first minute (ADR-175): the hello on the screen, three things to try, and asking for it."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest

from jarvis import hello as first
from jarvis.config import NotchSettings
from jarvis.core.events import (
    Event,
    GuideChanged,
    ToolCallFinished,
    TurnFinished,
    TurnStarted,
    VoiceStateChanged,
)
from jarvis.core.fast_path import exact_call
from jarvis.hello import ABILITIES, ALL_DONE, FIRST, GREETING, TRIES, FirstHello, how_to_talk
from jarvis.notch.hello import OVER, Hello, darkness
from jarvis.notch.model import NotchModel
from jarvis.notch.presence import Notch, NotchChannel
from tests.conftest import MakeApp
from tests.unit.test_notch import FakeCanvas, FakeWindow


def done(tool: str, ok: bool = True) -> ToolCallFinished:
    return ToolCallFinished("t", "c", tool, "allow", ok, "", 5)


class Prefs(dict[str, Any]):
    def set(self, key: str, value: Any) -> None:
        self[key] = value


class Greeter:
    def __init__(self, seen: bool = True) -> None:
        self.seen, self.times = seen, 0

    async def greet(self) -> bool:
        self.times += 1
        return self.seen


class Minute:
    """A FirstHello, what it showed, and what it said."""

    def __init__(self, *, seen: bool = True, free: bool = True, shown: bool = False) -> None:
        self.shown: list[GuideChanged] = []
        self.said: list[str] = []
        self.greeter = Greeter(seen)
        self.prefs = Prefs({first.SHOWN: True} if shown else {})
        self.hello = FirstHello(
            self._publish,
            self._say,
            lambda: "Say",
            greeter=self.greeter,
            prefs=self.prefs,  # type: ignore[arg-type]
            free=lambda: free,
        )

    async def _publish(self, event: Event) -> None:
        assert isinstance(event, GuideChanged)
        self.shown.append(event)

    async def _say(self, text: str) -> None:
        self.said.append(text)

    async def shows(self, text: str) -> None:
        for _ in range(200):
            if self.shown and self.shown[-1].text == text:
                return
            await asyncio.sleep(0.01)
        raise AssertionError(f"{text!r} never came; the last was {self.shown[-1:]}")


@pytest.fixture(autouse=True)
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(first, "VOICE_AFTER_S", 0.01)


# What it does


async def test_hello_then_three_things_that_are_ticked_off_as_they_happen() -> None:
    minute = Minute()
    running = asyncio.create_task(minute.hello.first())
    await minute.shows("What time is it?")
    assert minute.said == [GREETING, FIRST]
    assert (minute.shown[-1].at, minute.shown[-1].of) == (1, 3)
    minute.hello.on_event(done("set_volume"))  # something else entirely
    minute.hello.on_event(done("tell_time", ok=False))  # it did not work
    await asyncio.sleep(0.02)
    assert len(minute.shown) == 1
    minute.hello.on_event(done("tell_time"))
    await minute.shows("Open YouTube")
    minute.hello.on_event(done("set_timer"))  # the third before the second is fine
    minute.hello.on_event(done("open_url"))
    assert await running is True
    assert minute.shown[-1].text == ""
    assert minute.said[-1] == ALL_DONE
    assert minute.prefs[first.SHOWN] is True


async def test_it_comes_once_and_never_in_the_middle_of_something() -> None:
    for minute in (Minute(shown=True), Minute(free=False)):
        assert await minute.hello.first() is True
        assert minute.greeter.times == 0
        assert minute.said == minute.shown == []


async def test_behind_a_film_it_waits_for_another_day() -> None:
    minute = Minute(seen=False)
    assert await minute.hello.first() is True
    assert minute.said == []
    assert first.SHOWN not in minute.prefs


async def test_skip_ends_it_and_nothing_else_is_asked() -> None:
    minute = Minute()
    running = asyncio.create_task(minute.hello.first())
    await minute.shows("What time is it?")
    minute.hello.skip()
    assert await running is False
    assert minute.shown[-1].text == ""
    assert ALL_DONE not in minute.said


async def test_when_nobody_tries_anything_it_goes_by_itself(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(first, "WAITS_S", 0.05)
    minute = Minute()
    assert await minute.hello.first() is True
    assert minute.shown[-1].text == ""
    assert ALL_DONE not in minute.said


async def test_again_when_you_ask_and_only_once_at_a_time() -> None:
    minute = Minute(shown=True)
    minute.hello.again(greet=False)
    minute.hello.again(greet=False)
    await minute.shows("What time is it?")
    await asyncio.sleep(0.3)
    assert [event.text for event in minute.shown if event.text] == ["What time is it?"]
    assert minute.greeter.times == 0
    minute.hello.stop()
    await minute.shows("")
    minute.hello.again(greet=True)
    await minute.shows("What time is it?")
    assert minute.greeter.times == 1
    minute.hello.stop()


def test_how_to_talk_is_what_works_here() -> None:
    assert how_to_talk("ctrl+alt+j", wake=False, hands_free=False) == "Hold Ctrl + Alt + J and say"
    assert how_to_talk("ctrl+alt+j", wake=True, hands_free=False) == 'Say "Hey Jarvis", then'
    assert how_to_talk("ctrl+alt+j", wake=True, hands_free=True) == "Just say"


# Asking for it


@pytest.mark.parametrize("one", TRIES, ids=lambda one: one.say)
async def test_each_of_the_three_works_without_a_language_model(
    make_app: MakeApp, launched: list[Any], one: first.Try
) -> None:
    """At the first start the model may still be loading, or not be there at all."""
    h = make_app()
    result = await h.app.agent.run_turn(one.say)
    assert h.llm.requests == []
    assert {outcome.call.name for outcome in result.outcomes} <= one.tools
    assert result.outcomes


@pytest.mark.parametrize(
    ("said", "greets"),
    [
        ("Show me around", True),
        ("Introduce yourself again.", True),
        ("What can you do?", False),
        ("Help", False),
        ("what can I say", False),
    ],
)
async def test_you_can_ask_for_it(make_app: MakeApp, said: str, greets: bool) -> None:
    h = make_app()
    asked: list[bool] = []

    class Guide:
        def again(self, greet: bool) -> None:
            asked.append(greet)

    h.app.services.hello = Guide()  # type: ignore[assignment]
    result = await h.app.agent.run_turn(said)
    assert asked == [greets]
    assert (ABILITIES in result.text) is not greets
    assert h.llm.requests == []


async def test_without_a_microphone_it_only_says_what_it_can_do(make_app: MakeApp) -> None:
    h = make_app()
    result = await h.app.agent.run_turn("what can you do")
    assert result.text == ABILITIES


def test_a_longer_request_for_help_is_not_the_tour() -> None:
    for said in (
        "help me write an email",
        "show me around the settings",
        "what can you do in Excel",
    ):
        assert exact_call(said) is None


# In the notch


def test_the_notch_shows_what_to_say_while_nothing_else_is_going_on() -> None:
    now = [100.0]
    model = NotchModel(lambda: now[0])
    model.on_event(GuideChanged("Open YouTube", 2, 3, "Hold Ctrl + Alt + J and say"))
    view = model.view(0)
    assert view.label == "Hold Ctrl + Alt + J and say (2 of 3)"
    assert view.text == '"Open YouTube"'
    assert [button.id for button in view.buttons] == ["skip"]
    assert model.pressed("skip") is None  # it has only just appeared
    now[0] += 1
    assert model.pressed("skip") == ("guide", "skip")
    model.on_event(VoiceStateChanged("listening"))
    assert "Open YouTube" not in model.view(0).text  # now it listens to you
    model.on_event(VoiceStateChanged("idle"))
    model.on_event(TurnStarted("t", "open youtube", "voice"))
    assert "skip" not in [button.id for button in model.view(0).buttons]
    model.on_event(TurnFinished("t", "ok", 5))
    now[0] += 60
    assert model.view(0).text == '"Open YouTube"'
    model.on_event(GuideChanged("", 0, 0, ""))
    assert not model.view(0).visible
    assert model.pressed("skip") is None


# On the screen


def play(hello: Hello, until: float) -> None:
    for _ in range(round(until * 60)):
        hello.step(1 / 60)


def test_it_goes_dark_says_hello_flies_home_and_leaves() -> None:
    hello = Hello((1920, 1080), 1.0)
    assert hello.dark == 0
    play(hello, 0.7)
    assert hello.dark == 1
    assert len(hello.scene().marks) == 1  # one dot, asleep
    play(hello, 1.2)
    assert [word.text for word in hello.scene().words] == ["Hello."]
    big = [mark.y for mark in hello.scene().marks]
    assert len(big) > 50
    play(hello, 2.0)
    assert [word.text for word in hello.scene().words][:2] == ["I'm", "Jarvis."]
    play(hello, 0.9)
    assert hello.home
    assert max(mark.y for mark in hello.scene().marks) < min(big)
    play(hello, 1)
    assert hello.over
    assert hello.dark == 0


@pytest.mark.parametrize(
    ("screen", "scale"), [((1366, 768), 1.0), ((1920, 1080), 1.5), ((3840, 2160), 2.5)]
)
def test_it_fits_every_screen(screen: tuple[int, int], scale: float) -> None:
    hello = Hello(screen, scale)
    assert hello.size[0] <= screen[0]
    assert hello.size[1] <= screen[1]
    play(hello, 3.6)
    scene = hello.scene()
    assert all(0 < word.x * scale < hello.size[0] for word in scene.words)
    assert all((word.y + word.px) * scale < hello.size[1] for word in scene.words)


def test_without_animations_nothing_moves() -> None:
    hello = Hello((1920, 1080), 1.0, calm=True)
    play(hello, 2.0)
    before = [(mark.x, mark.y) for mark in hello.scene().marks]
    play(hello, 2.4)
    assert [(mark.x, mark.y) for mark in hello.scene().marks] == before


def test_you_come_first() -> None:
    hello = Hello((1920, 1080), 1.0)
    play(hello, 1.5)
    hello.leave()
    play(hello, OVER - 4.7)
    assert hello.over


def test_the_dark_is_see_through_and_one_colour() -> None:
    data = darkness((4, 2))
    assert len(data) == 4 * 2 * 4
    assert data == data[:4] * 8
    assert 200 < data[3] < 255


class Desk:
    """A notch with fake windows, on a screen that shows `use`."""

    def __init__(self, use: str = "", *, broken: bool = False) -> None:
        self.windows: dict[str, FakeWindow] = {}

        def window(name: str, size: tuple[int, int], mouse: object, hide: bool) -> FakeWindow:
            if broken and name == "JarvisHello":
                raise OSError("no more windows")
            self.windows[name] = FakeWindow(size, mouse, hide)
            return self.windows[name]

        self.model = NotchModel(time.monotonic)
        self.notch = Notch(
            NotchSettings(fps=60, lip=False, edge_light=False),
            self.model,
            NotchChannel(self.model),
            window_factory=window,
            screen=lambda: (1920, 1.0),
            height=lambda: 1080,
            screen_use=lambda: use,
            canvas_factory=lambda size, scale, chip: FakeCanvas(size, None),
        )


async def test_the_notch_plays_it_and_cleans_up() -> None:
    desk = Desk()
    assert await asyncio.to_thread(desk.notch.start)
    try:
        shows = asyncio.create_task(desk.notch.greet())
        for _ in range(100):
            await asyncio.sleep(0.02)
            if "JarvisHello" in desk.windows and desk.windows["JarvisHello"].visible:
                break
        assert desk.windows["JarvisDark"].size == (1920, 1080)
        assert await desk.notch.greet() is False  # one at a time
        desk.notch.on_event(VoiceStateChanged("listening"))  # you do not have to wait for it
        assert await asyncio.wait_for(shows, 3) is True
        assert desk.windows["JarvisDark"].closed
        assert desk.windows["JarvisHello"].closed
    finally:
        await asyncio.to_thread(desk.notch.close)


@pytest.mark.parametrize("use", ["film", "game"])
async def test_not_over_a_film_or_a_game(use: str) -> None:
    desk = Desk(use)
    assert await asyncio.to_thread(desk.notch.start)
    try:
        assert await asyncio.wait_for(desk.notch.greet(), 3) is False
        assert "JarvisDark" not in desk.windows
    finally:
        await asyncio.to_thread(desk.notch.close)


async def test_a_hello_that_breaks_leaves_no_dark_screen() -> None:
    desk = Desk(broken=True)
    assert await asyncio.to_thread(desk.notch.start)
    try:
        assert await asyncio.wait_for(desk.notch.greet(), 3) is False
        assert desk.windows["JarvisDark"].closed
        assert desk.notch.greet  # and the notch goes on
        assert not desk.windows["JarvisNotch"].closed
    finally:
        await asyncio.to_thread(desk.notch.close)


async def test_no_notch_no_hello() -> None:
    assert await Desk().notch.greet() is False
