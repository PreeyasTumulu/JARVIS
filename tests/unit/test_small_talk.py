"""What people say around a command (ADR-192)."""

from __future__ import annotations

import json

import pytest

from jarvis.core.small_talk import readings, says_nothing, tidy
from tests.conftest import FakeDesktop, MakeApp
from tests.meant import Said
from tests.unit.test_meant import routed


@pytest.mark.parametrize(
    ("said", "meant"),
    [
        ("Um, open notepad", "open notepad"),
        ("open, uh, notepad", "open notepad"),
        ("open the the notepad app", "open the notepad app"),
        ("search for lofi beats please", "search for lofi beats"),
        ("Search YouTube for lofi beats, please.", "Search YouTube for lofi beats."),
        ("search for how to open a can, thank you jarvis", "search for how to open a can"),
        ("play lofi beats for me", "play lofi beats"),
        ("play lofi beats now", "play lofi beats"),
        ("weather in Berlin bro", "weather in Berlin"),
        ("can you call Ravi?", "can you call Ravi"),
        ("I want you to add a line to notepad", "add a line to notepad"),
        # These words are part of what was said
        ("convert 10 mm to inches", "convert 10 mm to inches"),
        ("play uh huh by jade", "play uh huh by jade"),
        ("play thank you by dido", "play thank you by dido"),
        ("search for restaurants open now", "search for restaurants open now"),
        ("knock knock", "knock knock"),
        # And here they may be for somebody else
        ("text ravi got it, thanks", "text ravi got it, thanks"),
        ("type see you now please", "type see you now please"),
        ("open the chat with ravi and say see you soon bro", None),
        ("message Ravi saying I'm late, please.", "message Ravi saying I'm late."),
        ("text ravi I am late, Jarvis.", "text ravi I am late."),
    ],
)
def test_a_request_without_the_words_around_it(said: str, meant: str | None) -> None:
    assert tidy(said) == (said if meant is None else meant)


def test_a_request_is_read_with_less_and_less_around_it() -> None:
    assert readings("yeah, go ahead and open Notepad?") == [
        "yeah, go ahead and open Notepad?",
        "open Notepad?",
        "open Notepad",
    ]
    assert readings("and again") == ["and again", "again"]
    assert readings("open notepad") == ["open notepad"]
    assert readings("please") == ["please"]
    assert readings("um") == []


@pytest.mark.parametrize("said", ["okay", "yeah and then", "hey Jarvis", "oh wait, sorry"])
def test_words_that_ask_for_nothing(said: str) -> None:
    assert says_nothing(said)
    assert not says_nothing(f"{said} mute")


AROUND = (
    "um, {}", "uh {}", "so, {}", "okay, {}", "hey, {}", "please {}", "{} please", "{}, thanks",
    "can you {}?", "could you please {}?", "can you {} for me?", "I want you to {}",
    "I need you to {}", "just {}", "now {}", "and {}", "then {}", "yeah, {}", "{}?", "{}...",
    "go ahead and {}", "{} bro", "{}, Jarvis", "hey Jarvis, um, {} please",
)  # fmt: skip
COMMANDS = (
    "open notepad", "mute", "volume 30", "set a timer for five minutes", "play lofi on youtube",
    "what time is it", "turn off the wifi", "search youtube for cats", "take a screenshot",
    "call ravi", "what's 18 percent of 2400", "lock the screen",
)  # fmt: skip


@pytest.mark.parametrize("said", COMMANDS)
async def test_a_command_stays_the_same_command(
    said: str, make_app: MakeApp, desktop: FakeDesktop
) -> None:
    """Hesitating cost a trip through the model, and "please" became part of a search."""
    alone, _ = await routed(Said(said, ""), make_app, desktop)
    assert alone is not None
    for words in AROUND:
        found, _ = await routed(Said(words.format(said), ""), make_app, desktop)
        assert found is not None, words
        assert (found.name, found.arguments) == (alone.name, alone.arguments), words


@pytest.mark.parametrize(
    ("said", "message"),
    [
        ("message ravi that I'll be there, thanks", "I'll be there, thanks"),
        ("um, message ravi that I'll be there please", "I'll be there please"),
        ("can you message ravi that I'll be there?", "I'll be there?"),
        ("message ravi that I'm late, Jarvis", "I'm late"),
    ],
)
async def test_a_message_keeps_its_words(
    said: str, message: str, make_app: MakeApp, desktop: FakeDesktop
) -> None:
    found, _ = await routed(Said(said, ""), make_app, desktop)
    assert found is not None
    assert found.name == "send_whatsapp"
    assert f'"message": "{message}"' in found.arguments


@pytest.mark.parametrize(
    ("said", "tool", "slot", "value"),
    [
        ("double click the report now", "click", "target", "report"),
        ("close the second second tab", "browser_tab", "tab", "second"),
        ("now on this page, open the shipping details", "click", "target", "shipping details"),
        ("play duran duran on youtube", "play_youtube", "query", "duran duran"),
        ("search youtube for how to say thank you", "search_site", "query", "how to say thank you"),
        ("phone ravi please for me", "call_contact", "contact", "ravi kumar"),
    ],
)
async def test_what_stands_around_a_name_is_no_part_of_it(
    make_app: MakeApp, desktop: FakeDesktop, said: str, tool: str, slot: str, value: str
) -> None:
    found, _ = await routed(Said(said, "", "article"), make_app, desktop)
    assert found is not None
    assert (found.name, json.loads(found.arguments)[slot].casefold()) == (tool, value)
