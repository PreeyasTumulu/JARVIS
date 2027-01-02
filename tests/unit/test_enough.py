"""A tool's own sentence ends the turn, without a second round of the model (ADR-198)."""

from __future__ import annotations

from typing import Any

import pytest

from jarvis.core.enough import DOES, OPENS, said_it_all
from jarvis.core.executor import CallOutcome, Decision
from jarvis.core.joined import NOT_FIRST
from jarvis.llm.types import ToolCall
from jarvis.tools.base import ToolResult
from tests.conftest import FakeChannel, MakeApp, reply


def did(
    name: str,
    args: dict[str, Any] | None = None,
    *,
    decision: Decision = Decision.AUTO,
    result: ToolResult | None = None,
) -> CallOutcome:
    result = result or ToolResult.success(speech="Done.")
    return CallOutcome(ToolCall("1", name, "{}"), decision, result, 1, args=args or {})


@pytest.mark.parametrize(
    ("request_", "name", "args"),
    [
        ("give me ten minutes on the clock", "set_timer", {"minutes": 10}),
        ("make it a bit quieter, around 30", "set_volume", {"level": 30}),
        ("shuffle", "media_control", {"action": "shuffle"}),
        ("open my thesis", "open_file", {"path": "C:/thesis.docx"}),
        ("can you please open the calculator thing", "open_app", {"name": "Calculator"}),
        ("go to sleep", "power", {"action": "sleep"}),
        # An "and" in your own words is no second request.
        (
            "tell Ravi I am late and bring the charger",
            "send_whatsapp",
            {"contact": "Ravi", "message": "I am late and bring the charger"},
        ),
        ("add milk and eggs to my shopping list", "take_note", {"text": "milk and eggs"}),
        ("show me how to change my wallpaper", "show_me_how", {"what": "wallpaper"}),
        ("how do I change my wallpaper", "show_me_how", {"what": "wallpaper"}),
    ],
)
def test_what_was_asked_for_is_done(request_: str, name: str, args: dict[str, Any]) -> None:
    assert said_it_all(request_, [did(name, args)])


@pytest.mark.parametrize(
    ("request_", "name", "args"),
    [
        # The first half of it
        ("open Notepad and write a haiku", "open_app", {"name": "Notepad"}),
        ("set a timer for five minutes, then open the recipe", "set_timer", {"minutes": 5}),
        ("turn it down. What song is this?", "set_volume", {"level": 30}),
        # A step on the way
        ("play my song in Spotify", "open_app", {"name": "Spotify"}),
        ("find the cheapest laptop on Amazon", "search_site", {"site": "amazon"}),
        ("open my resume and tell me what is missing", "open_file", {"path": "C:/cv.docx"}),
        ("save this page", "press_keys", {"keys": "ctrl+s"}),
        # It has to be judged, or looked through
        ("should I take an umbrella", "weather", {}),
        ("when is my next meeting", "calendar_events", {}),
        ("what was the locker code again", "recall", {"query": "locker"}),
        ("split 2400 by three with a tip", "calculate", {"expression": "2400/3"}),
        ("what happens when I mute it", "set_volume", {"action": "mute"}),
    ],
)
def test_the_model_goes_on(request_: str, name: str, args: dict[str, Any]) -> None:
    assert not said_it_all(request_, [did(name, args)])


def test_what_went_wrong_or_needs_words_is_for_the_model() -> None:
    assert not said_it_all("louder", [])
    assert not said_it_all("louder", [did("set_volume", result=ToolResult.failure("No sound."))])
    assert not said_it_all("louder", [did("set_volume", result=ToolResult.success(data=1))])
    hinted = ToolResult.success(speech="One.", hint="(Say it in one sentence.)")
    assert not said_it_all("note it", [did("take_note", result=hinted)])


def test_as_many_calls_as_requests() -> None:
    two = "get me a timer for five minutes and one for ten"
    assert not said_it_all(two, [did("set_timer", {"minutes": 5})])
    assert said_it_all(two, [did("set_timer", {"minutes": 5}), did("set_timer", {"minutes": 10})])


def test_reading_is_never_the_end() -> None:
    assert not (DOES | OPENS) & (
        NOT_FIRST - {"remember", "forget", "schedule_app", "work_across_apps"}
    )


async def test_the_timer_says_it_and_the_model_is_asked_once(make_app: MakeApp) -> None:
    h = make_app([reply("", ("set_timer", {"minutes": 10})), reply("I set it, sir.")])
    result = await h.app.agent.run_turn("give me ten minutes on the clock")
    assert len(h.llm.requests) == 1
    assert result.text.startswith("Timer set for 10 minutes")
    assert h.app.agent.messages[-1] == {"role": "assistant", "content": result.text}
    assert not result.spoken  # nothing was said yet, so it is spoken now


async def test_a_request_with_two_parts_goes_back_to_the_model(make_app: MakeApp) -> None:
    h = make_app(
        [
            reply("", ("set_timer", {"minutes": 5})),
            reply("", ("set_volume", {"level": 20})),
            reply("Both are done."),
        ]
    )
    await h.app.agent.run_turn("give me five minutes on the clock and hush the speakers")
    assert len(h.llm.requests) == 3


async def test_your_no_ends_it(make_app: MakeApp) -> None:
    channel = FakeChannel(confirm=False)
    note = {"contact": "Ravi", "message": "late"}
    h = make_app([reply("", ("send_whatsapp", note)), reply("As you wish.")], channel=channel)
    book = h.app.services.contacts
    assert book is not None
    book.add("Ravi", "+91 90000 00001")
    result = await h.app.agent.run_turn("Ravi should know that I am late")
    assert channel.requests
    assert len(h.llm.requests) == 1
    assert result.text == "Okay, I won't."
