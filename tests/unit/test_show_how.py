"""Show me how: the orb points, and you press. Jarvis presses nothing (ADR-180)."""

from __future__ import annotations

import json
from typing import Any

import pytest

from jarvis.core.fast_path import teach_call
from jarvis.platform.uia import Control
from jarvis.tools.ui import show_how
from tests.conftest import FakeDesktop, Harness, MakeApp, reply

FORMAT = Control("menu item", "Format")
BOLD = Control("menu item", "Bold")
PAPER = Control("document", "Text editor")


class Orb:
    """Where it was sent, and a user who does something every time it points."""

    def __init__(self, *acts: Any) -> None:
        self.spots: list[tuple[int, int]] = []
        self.acts = list(acts)

    async def point(self, x: int, y: int) -> None:
        self.spots.append((x, y))
        if self.acts:
            self.acts.pop(0)()

    def tap(self) -> None: ...

    def ride(self, x: int, seconds: float) -> None: ...


@pytest.fixture(autouse=True)
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("CHECK_S", "POINT_AGAIN_S", "SETTLE_S"):
        monkeypatch.setattr(show_how, name, 0.01)
    monkeypatch.setattr(show_how, "WAITS_S", 0.4)
    monkeypatch.setattr(show_how, "POINTS_S", 0.05)


def wordpad(desktop: FakeDesktop) -> int:
    window = desktop.add("Document - WordPad", "wordpad.exe")
    desktop.controls[window.hwnd] = [PAPER, FORMAT]
    return window.hwnd


def steps(*made: dict[str, str]) -> Any:
    return reply(json.dumps({"steps": list(made)}))


def pressed(desktop: FakeDesktop) -> list[Any]:
    return [*desktop.pressed, *desktop.keys, *desktop.typed]


async def ask(h: Harness, orb: Orb | None, words: str) -> Any:
    h.app.services.pointer = orb
    return await h.app.agent.run_turn(words)


async def test_it_points_and_you_press(make_app: MakeApp, desktop: FakeDesktop) -> None:
    hwnd = wordpad(desktop)
    opens = lambda: desktop.controls[hwnd].append(BOLD)  # noqa: E731
    chooses = lambda: desktop.controls[hwnd].remove(BOLD)  # noqa: E731
    orb = Orb(opens, chooses)
    plan = steps({"do": "click", "target": "Format"}, {"do": "click", "target": "Bold"})
    h = make_app([plan])
    result = await ask(h, orb, "show me how to make this bold in WordPad")
    assert result.text == "That's all there is to it."
    assert len(orb.spots) >= 2
    assert h.channel.requests == []  # nothing is done, so nothing is asked
    assert pressed(desktop) == []


async def test_it_gives_up_when_nobody_presses(make_app: MakeApp, desktop: FakeDesktop) -> None:
    wordpad(desktop)
    orb = Orb()
    h = make_app([steps({"do": "click", "target": "Format"})])
    result = await ask(h, orb, "teach me how to change the format in WordPad")
    assert "leave it there" in result.text
    assert len(orb.spots) > 2  # it keeps pointing while it waits
    assert pressed(desktop) == []


async def test_typing_waits_for_all_of_it(make_app: MakeApp, desktop: FakeDesktop) -> None:
    hwnd = wordpad(desktop)
    desktop.lines[hwnd] = ["He"]
    h = make_app([steps({"do": "type", "text": "Hello"})])
    result = await ask(h, Orb(), "show me how to write hello in WordPad")
    assert "leave it there" in result.text  # "He" is not all of it


async def test_where_something_is(make_app: MakeApp, desktop: FakeDesktop) -> None:
    wordpad(desktop)
    orb = Orb()
    h = make_app()
    result = await ask(h, orb, "where is the Format menu in WordPad")
    assert result.text == "It's right there."
    assert orb.spots
    assert h.llm.requests == []  # no model
    missing = await ask(h, orb, "where is the Table menu in WordPad")
    assert "can't see table" in missing.text.casefold()


async def test_without_the_notch_it_cannot_point(make_app: MakeApp, desktop: FakeDesktop) -> None:
    wordpad(desktop)
    result = await ask(make_app(), None, "where is the Format menu in WordPad")
    assert "notch" in result.text


@pytest.mark.parametrize(
    ("phrase", "app", "task", "only_point"),
    [
        ("show me how to make this bold in wordpad", "wordpad", "make this bold", False),
        ("teach me how to add a chart in excel", "excel", "add a chart", False),
        ("where is the save button", "front", "save", True),
        ("show me where the save button is", "front", "save", True),
        ("point at the file menu in notepad", "notepad", "file", True),
    ],
)
def test_the_words_for_it(phrase: str, app: str, task: str, only_point: bool) -> None:
    assert teach_call(phrase) == (
        "show_me_how",
        {"app": app, "task": task, "only_point": only_point},
    )


@pytest.mark.parametrize(
    "phrase",
    [
        "show me how to tie a tie",
        "show me the downloads tab",
        "where is my phone",
        "where is the charminar",
        "show me the weather in delhi",
    ],
)
def test_other_questions_are_left_alone(phrase: str) -> None:
    assert teach_call(phrase) is None


async def test_a_place_is_no_app(make_app: MakeApp) -> None:
    h = make_app([reply("You take the train.")])
    result = await ask(h, Orb(), "show me how to get around in Hyderabad")
    assert result.text == "You take the train."
