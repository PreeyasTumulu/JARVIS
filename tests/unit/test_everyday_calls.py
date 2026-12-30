"""Requests with one obvious meaning skip the model, and everything else does not."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pytest

from jarvis.core.everyday import app_request, everyday_call, person_request, spoken_minutes
from jarvis.voice.phrases import plain
from tests.conftest import MakeApp

NOW = datetime(2026, 12, 25, 16, 0)


@pytest.mark.parametrize(
    ("text", "minutes"),
    [
        ("ten minutes", 10),
        ("10 minutes", 10),
        ("a minute", 1),
        ("half an hour", 30),
        ("an hour and a half", 90),
        ("one and a half hours", 90),
        ("1 hour and 20 minutes", 80),
        ("twenty five minutes", 25),
        ("90 seconds", 1.5),
        ("1.5 hours", 90),
        ("two days", None),
        ("a while", None),
        ("the pasta", None),
        ("", None),
    ],
)
def test_durations(text: str, minutes: float | None) -> None:
    assert spoken_minutes(text) == minutes


@pytest.mark.parametrize(
    ("said", "tool", "args"),
    [
        ("Take a screenshot.", "screenshot", {}),
        ("lock my computer", "lock_screen", {}),
        ("Can you turn the volume up a bit?", None, None),  # a bit: how much is that?
        ("louder", "set_volume", {"change": 10}),
        ("dim the screen", "set_brightness", {"change": -10}),
        ("switch to dark mode", "set_theme", {"mode": "dark"}),
        ("show me the desktop", "arrange_window", {"app": "everything", "place": "minimize"}),
        ("How much battery do I have?", "pc_status", {}),
        ("what time is it", "tell_time", {}),
        ("what day is it today", "tell_time", {"date": True}),
        ("What's the date to date?", "tell_time", {"date": True}),  # how Whisper heard "today"
        ("what date is it to day", "tell_time", {"date": True}),
        ("read my screen to me", "read_screen", {}),
        ("what's the day today", "tell_time", {"date": True}),
        ("read my notifications", "read_notifications", {}),
        ("any new email", "read_mail", {}),
        ("what's my next meeting", "calendar_events", {"day": "next"}),
        ("restart the computer", "power", {"action": "restart"}),
        ("cancel the shutdown", "power", {"action": "cancel"}),
        ("open bluetooth settings", "open_settings", {"page": "bluetooth"}),
        ("Set a timer for ten minutes.", "set_timer", {"seconds": 600}),
        ("set a 5 minute timer", "set_timer", {"seconds": 300}),
        ("timer for an hour and a half", "set_timer", {"seconds": 5400}),
        ("what's the weather", "weather", {"day": "today"}),
        (
            "What's the weather like in Delhi tomorrow?",
            "weather",
            {"day": "tomorrow", "place": "delhi"},
        ),
        ("weather in london uk", "weather", {"day": "today", "place": "london, uk"}),
        ("how's the weather on friday", "weather", {"day": "friday"}),
        ("what's on my calendar tomorrow", "calendar_events", {"day": "tomorrow"}),
        ("what's on today", "calendar_events", {"day": "today"}),
        (
            "remind me to stretch in 20 minutes",
            "set_reminder",
            {"message": "stretch", "in_minutes": 20},
        ),
        (
            "Remind me in half an hour to call Ravi.",
            "set_reminder",
            {"message": "call Ravi", "in_minutes": 30},
        ),
        (
            "remind me to call the bank at five",
            "set_reminder",
            {"message": "call the bank", "at": "5"},
        ),
        (
            "remind me to leave at 5:30 pm tomorrow",
            "set_reminder",
            {"message": "leave", "at": "5:30 pm tomorrow"},
        ),
        (
            "Search YouTube for Lofi Music",
            "search_site",
            {"site": "youtube", "query": "Lofi Music"},
        ),
        (
            "look up Alan Turing on Wikipedia",
            "search_site",
            {"site": "wikipedia", "query": "Alan Turing"},
        ),
        ("play lofi beats on spotify", "play_spotify", {"query": "lofi beats"}),
        ("open my notes", "open_notes", {}),
        ("what did I note yesterday", "read_notes", {"day": "yesterday"}),
        ("start a 50 minute focus session", "focus_start", {"minutes": 50}),
        ("keep the pc awake for two hours", "keep_awake", {"minutes": 120}),
        ("open github.com", "open_url", {"url": "github.com"}),
        (
            "Convert $100 to rupees.",
            "convert_currency",
            {"amount": 100, "from_currency": "USD", "to_currency": "INR"},
        ),
        (
            "how much is 1,500 rupees in dollars?",
            "convert_currency",
            {"amount": 1500, "from_currency": "INR", "to_currency": "USD"},
        ),
        (
            "convert one hundred dollars to rupees",
            "convert_currency",
            {"amount": 100, "from_currency": "USD", "to_currency": "INR"},
        ),
        ("bitcoin price in rupees", "crypto_price", {"coin": "bitcoin", "currency": "INR"}),
        ("what's the price of ethereum", "crypto_price", {"coin": "ethereum"}),
    ],
)
def test_one_meaning(said: str, tool: str | None, args: dict[str, Any] | None) -> None:
    assert everyday_call(said, NOW) == (None if tool is None else (tool, args))


@pytest.mark.parametrize(
    "said",
    [
        "set a timer for the pasta",
        "set a timer for ten minutes and open notepad",
        "remind me to take my pills every day at 9",
        "remind me on my phone to call mom at 7",
        "remind me to pay rent in two days",
        "remind me to meet him at the station",
        "what's the weather going to do to my cricket match",
        "is the weather bad because of the cyclone",
        "search amazon for earbuds in your browser",
        "search google for the tallest building",
        "search my downloads for the invoice",
        "find my notes on wikipedia articles",
        "what time is it in New York",
        "what time is my flight",
        "how much battery does my phone have",
        "open the settings file",
        "restart the postgres container",
        "lock the document",
        "any new email from Ravi",
        "read my notifications and answer them",
        "brighter colours in the logo please",
        "what's on my screen",
        "tell me the time complexity of quicksort",
        "dark mode css",
        "price of Reliance shares",
        "convert 5 miles to kilometers",
        "convert this to hindi",
        "what's 5 in rupees",
        "how much is a cup of tea in london",
        "open github.com in your browser so I can sign in",
        "open readme.md",
    ],
)
def test_anything_else_is_for_the_model(said: str) -> None:
    assert everyday_call(said, NOW) is None


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        ("Message Mom that I'll be late.", ("Mom", "send_whatsapp", "I'll be late.")),
        (
            "tell Ravi on WhatsApp that the meeting moved to 5",
            ("Ravi", "send_whatsapp", "The meeting moved to 5"),
        ),
        ("call Mom", ("Mom", "call_contact", None)),
        ("could you ring up Ravi please", ("Ravi please", "call_contact", None)),
        ("tell mom that she should rest", None),
        ("remind me to call mom", None),
    ],
)
def test_people(said: str, expected: Any) -> None:
    found = person_request(said)
    if expected is None:
        assert found is None
        return
    assert found is not None
    who, call = found
    tool, args = call(who)
    assert (who, tool, args.get("message")) == expected


async def test_a_message_goes_to_an_exact_contact_and_only_after_a_yes(make_app: MakeApp) -> None:
    from tests.conftest import FakeChannel

    h = make_app(channel=FakeChannel(confirm=False))
    h.app.services.contacts.add("Ravi Kumar", "+919876543210", ["Ravi"])
    result = await h.app.agent.run_turn("message Ravi that I'll be late")
    assert result.text == "Okay, I won't."
    (request,) = h.channel.requests
    assert "Ravi Kumar" in request.summary
    assert "I'll be late" in request.summary
    assert h.llm.requests == []


def test_politeness_changes_nothing() -> None:
    for said in (
        "open notepad",
        "Open Notepad.",
        "Hey Jarvis, open Notepad",
        "Can you please open Notepad for me?",
        "okay, could you open notepad now, thanks",
    ):
        assert plain(said) == "open notepad"
    assert plain("please") == "please"  # nothing left would match anything
    assert plain("would you rather have tea") == "rather have tea"


def test_apps_are_looked_up_not_guessed() -> None:
    found = app_request("minimize vs code")
    assert found is not None
    name, call = found
    assert name == "vs code"
    assert call("Visual Studio Code") == (
        "arrange_window",
        {"app": "Visual Studio Code", "place": "minimize"},
    )
    assert app_request("closed captions on") is None


async def test_an_instant_command_never_reaches_the_model(make_app: MakeApp) -> None:
    h = make_app()
    result = await h.app.agent.run_turn("Hey, what time is it?")
    assert result.text.startswith("It's ")
    assert h.llm.requests == []
    assert [row["tool"] for row in h.audit()] == ["tell_time"]  # gated and logged all the same


async def test_what_needs_a_yes_still_asks(make_app: MakeApp) -> None:
    from tests.conftest import FakeChannel

    h = make_app(channel=FakeChannel(confirm=False))
    result = await h.app.agent.run_turn("restart the computer")
    assert len(h.channel.requests) == 1
    assert result.text == "Okay, I won't."


async def test_which_commands_end_a_pause_early(make_app: MakeApp) -> None:
    agent = make_app().app.agent
    assert await agent.is_instant("next song")
    assert await agent.is_instant("open notepad")
    assert await agent.is_instant("take a screenshot")
    for longer in ("note that the plumber", "set a timer for an hour", "what's the weather", "hi"):
        assert not await agent.is_instant(longer)
