"""Two requests in one sentence (ADR-192)."""

from __future__ import annotations

import json
from typing import Any

import pytest

from jarvis.core import joined
from jarvis.core.follow_up import ONLY_READ
from jarvis.core.graph import DONE
from tests.conftest import FakeChannel, FakeDesktop, Harness, MakeApp, reply
from tests.meant import WINDOWS, Said, as_args, read, want
from tests.unit.test_meant import routed

LIST = read("joined")
WAIT = {"apps": {"open_wait_s": 1.0}}  # for the window of what is opened


def test_every_tool_the_rules_speak_of_exists(make_app: MakeApp) -> None:
    registry = make_app().app.registry
    named = joined.CLOSED | joined.CONTENT | joined.NOT_FIRST | joined.ANSWERS | joined.ON_SCREEN
    assert sorted(name for name in named if registry.get(name) is None) == []
    assert not joined.CLOSED & (joined.CONTENT | joined.NOT_FIRST)
    assert joined.NOT_FIRST >= ONLY_READ  # the model puts these into words, and then it is over


@pytest.mark.parametrize(("said", "wanted"), LIST["two"].items())
async def test_the_first_of_two(
    said: str, wanted: str, make_app: MakeApp, desktop: FakeDesktop
) -> None:
    call, _, rest = wanted.partition(" | ")
    found, _ = await routed(Said(said, ""), make_app, desktop)
    assert found is not None
    assert want(call).fits(found.name, as_args(found.arguments)), found
    assert found.meant is not None
    assert found.meant.rest == rest


@pytest.mark.parametrize(("said", "wanted"), LIST["one"].items())
async def test_what_is_one_request(
    said: str, wanted: str, make_app: MakeApp, desktop: FakeDesktop
) -> None:
    found, _ = await routed(Said(said, ""), make_app, desktop)
    assert found is not None
    assert want(wanted).fits(found.name, as_args(found.arguments)), found
    assert found.meant is None or not found.meant.rest


@pytest.mark.parametrize("said", LIST["model"])
async def test_what_only_the_model_can_tell(
    said: str, make_app: MakeApp, desktop: FakeDesktop
) -> None:
    found, _ = await routed(Said(said, ""), make_app, desktop)
    assert found is None


# Through the whole agent


def ran(h: Harness) -> list[tuple[str, dict[str, Any]]]:
    """What was done, in order, with the arguments that were given."""
    given = [(row["tool"], json.loads(row["args_json"])) for row in h.audit()]
    return [(name, {k: v for k, v in args.items() if v is not None}) for name, args in given]


async def test_both_halves_are_done_without_the_model(make_app: MakeApp) -> None:
    h = make_app()
    result = await h.app.agent.run_turn("set the volume to 30 and what's 20 percent of 50")
    assert [tool for tool, _ in ran(h)] == ["set_volume", "calculate"]
    assert h.llm.requests == []
    assert "30" in result.text
    assert result.text.rstrip(".").endswith("10")
    spoken = [m["content"] for m in h.app.agent.messages if m["role"] == "assistant"]
    assert spoken[-1] == result.text  # and the model knows later what you were told


async def test_three_in_one_sentence(make_app: MakeApp) -> None:
    h = make_app()
    await h.app.agent.run_turn("volume 30, then brightness 40, and then mute")
    assert ran(h) == [
        ("set_volume", {"level": 30}),
        ("set_brightness", {"level": 40}),
        ("set_volume", {"mute": True}),
    ]
    assert h.llm.requests == []


async def test_the_second_half_is_about_the_window_that_just_opened(
    make_app: MakeApp, desktop: FakeDesktop
) -> None:
    desktop.foreground = desktop.add(*WINDOWS["article"]).hwnd  # you were reading something
    h = make_app(overrides=WAIT)
    await h.app.agent.run_turn("open notepad and type hello world")
    assert [tool for tool, _ in ran(h)] == ["open_app", "type_text"]
    assert ran(h)[1][1]["app"].casefold() == "notepad"
    assert h.llm.requests == []


async def test_nothing_is_typed_when_the_window_stayed_behind(
    make_app: MakeApp, desktop: FakeDesktop
) -> None:
    desktop.foreground = desktop.add(*WINDOWS["article"]).hwnd
    desktop.refuse_focus = True
    h = make_app([reply("Notepad is behind your browser.")], overrides=WAIT)
    result = await h.app.agent.run_turn("open notepad and type hello world")
    assert [tool for tool, _ in ran(h)] == ["open_app"]
    assert len(h.llm.requests) == 1  # which sees what happened, and can bring it forward
    assert result.text == "Notepad is behind your browser."


async def test_a_no_ends_the_sentence(make_app: MakeApp) -> None:
    h = make_app(channel=FakeChannel(confirm=False))
    h.app.services.contacts.add("Ravi Kumar", "+910000000002", ["ravi"])
    result = await h.app.agent.run_turn("message ravi that I'm late, then volume 30")
    assert result.text == "Okay, I won't."
    assert "set_volume" not in [tool for tool, _ in ran(h)]
    assert h.llm.requests == []


async def test_what_no_rule_knows_goes_on_with_the_model(make_app: MakeApp) -> None:
    h = make_app([reply("Rain falls on the town.")])
    result = await h.app.agent.run_turn("what's 20 percent of 50 and write a poem about rain")
    assert [tool for tool, _ in ran(h)] == ["calculate"]
    (request,) = h.llm.requests
    roles = [m["role"] for m in request]
    assert roles[-4:] == ["user", "assistant", "tool", "user"]
    assert "write a poem about rain" in request[-1]["content"]
    assert result.text.endswith("Rain falls on the town.")
    assert "10" in result.text  # the answer to the first half is not lost
    assert "poem" not in h.app.agent.messages[-1]["content"]  # the nudge is not remembered


async def test_the_second_half_can_lean_on_the_first(make_app: MakeApp) -> None:
    h = make_app()
    await h.app.agent.run_turn("brightness 40 and turn it up")  # which means the volume otherwise
    assert ran(h) == [("set_brightness", {"level": 40}), ("set_brightness", {"change": 10})]
    assert h.llm.requests == []


async def test_undo_takes_back_both(make_app: MakeApp) -> None:
    h = make_app()
    await h.app.agent.run_turn("volume up and brightness up")
    await h.app.agent.run_turn("undo that")
    assert ran(h)[2:] == [("set_brightness", {"level": 50}), ("set_volume", {"level": 40})]
    assert h.llm.requests == []


async def test_it_says_done_once(make_app: MakeApp, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("jarvis.core.graph._own_words", lambda outcome: DONE)
    h = make_app()
    result = await h.app.agent.run_turn("volume up and brightness up")
    assert result.text == DONE


@pytest.mark.parametrize(
    ("said", "instant", "command"),
    [
        ("mute and lock", True, True),
        ("open notepad and mute", True, True),
        ("open notepad and play lofi", False, True),  # "... beats on YouTube" may follow
    ],
)
async def test_how_soon_voice_may_act_on_it(
    said: str, instant: bool, command: bool, make_app: MakeApp
) -> None:
    agent = make_app().app.agent
    assert await agent.is_instant(said) is instant
    assert await agent.is_command(said) is command


async def test_a_task_in_one_window_stays_whole(make_app: MakeApp, desktop: FakeDesktop) -> None:
    """The first half was a click, and the second went to the model, which said "Done." """
    desktop.add("Shopping - Notepad", "notepad")
    said = "in notepad, go to the Notes tab and write call the bank"
    found, _ = await routed(Said(said, ""), make_app, desktop)
    assert found is not None
    assert found.name == "operate_app"
    assert as_args(found.arguments)["task"] == "go to the Notes tab and write call the bank"


async def test_a_note_for_a_tab_of_an_app_is_no_note_for_jarvis(
    make_app: MakeApp, desktop: FakeDesktop
) -> None:
    said = Said("jot down buy stamps on the Notes tab of Notepad", "")
    desktop.add("Shopping - Notepad", "notepad")
    found, _ = await routed(said, make_app, desktop)
    assert found is not None
    assert found.name == "operate_app"
    assert as_args(found.arguments)["task"] == "jot down buy stamps on the Notes tab"
    plain, _ = await routed(Said("jot down buy stamps", ""), make_app, desktop)
    assert plain is not None
    assert plain.name == "take_note"
