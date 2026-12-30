"""What you say about the screen (ADR-135 to ADR-139): which tool each phrase becomes, keys,
scrolling, and "send it" while typing by voice."""

from __future__ import annotations

import json
from typing import Any

import pytest

from jarvis.core import hands_on
from jarvis.core.hands_on import (
    browse_call,
    claude_call,
    front_call,
    message_call,
    named_place,
    new_window_of,
    spoken_keys,
    whatsapp_call,
)
from jarvis.platform import sendinput
from jarvis.platform.sendinput import scroll_at  # the real one: the fake desktop has its own
from jarvis.platform.uia import Control
from jarvis.tools.base import Risk
from jarvis.tools.ui import guard
from jarvis.tools.ui.keys import parse_keys
from jarvis.voice.typing import until_sent
from tests.conftest import FakeDesktop, Harness, MakeApp, fake_apps

PEOPLE = {"ravi kumar": "Ravi Kumar", "ravi": "Ravi Kumar", "mom": "Amma", "amma": "Amma"}


def known(who: str) -> str | None:
    return PEOPLE.get(who.casefold().strip())


def a_search(query: str, browser: str, site: str = "google") -> tuple[str, dict[str, str]]:
    return "search_site", {"site": site, "query": query, "browser": browser}


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        ("open a new tab and search for flights to Goa.", a_search("flights to Goa", "browser")),
        ("open a new tab in brave and search cricket score", a_search("cricket score", "brave")),
        ("open brave and search for python", a_search("python", "brave")),
        ("open brave, open a new tab and search for tea", a_search("tea", "brave")),
        ("search for pizza near me in a new tab", a_search("pizza near me", "browser")),
        ("search youtube for lofi in a new tab", a_search("lofi", "browser", "youtube")),
        ("google the best tea in brave", a_search("the best tea", "brave")),
        (
            "open youtube in a new tab",
            ("open_url", {"url": "https://www.youtube.com", "browser": "browser"}),
        ),
        ("open a new tab and go to github.com", ("open_url", {"url": "github.com"})),
        (
            "go to youtube and search for lofi beats",
            ("search_site", {"site": "youtube", "query": "lofi beats"}),
        ),
        ("search for a flat in goa", None),  # no browser and no tab: the model decides
        ("open notepad and write a list", None),
        ("open a new tab", None),  # browser_tab, in core/everyday.py
    ],
)
def test_a_tab_and_what_goes_in_it(said: str, expected: Any) -> None:
    call = browse_call(said)
    if expected is None:
        assert call is None
        return
    assert call is not None
    assert call[0] == expected[0]
    assert expected[1].items() <= call[1].items()


def test_only_a_new_window_is_a_second_one() -> None:
    assert new_window_of("open a new brave window") == "brave"
    assert new_window_of("open another notepad") == "notepad"
    assert new_window_of("open a new window in chrome") == "chrome"
    assert new_window_of("open brave") is None


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        ("text ravi I'm on my way", ("Ravi Kumar", "I'm on my way")),
        ("send ravi a message saying happy birthday", ("Ravi Kumar", "Happy birthday")),
        ("send a message to mom saying good night", ("Amma", "Good night")),
        ("open whatsapp and message ravi I'm running late", ("Ravi Kumar", "I'm running late")),
        ("message mom that I reached", ("Amma", "I reached")),
        ("message ravi about the party", None),  # has to be worded first
        ("text ravi he is late", None),
        ("message sanjay hello there", None),  # nobody in the contact book
    ],
)
def test_a_message_to_somebody_you_know(said: str, expected: tuple[str, str] | None) -> None:
    call = message_call(said, PEOPLE)
    if expected is None:
        assert call is None
    else:
        assert call == ("send_whatsapp", {"contact": expected[0], "message": expected[1]})


@pytest.mark.parametrize(
    ("said", "in_front", "expected"),
    [
        ("open the chat with Ravi", False, ("whatsapp_open", {"chat": "Ravi Kumar"})),
        ("open Ravi's chat", False, ("whatsapp_open", {"chat": "Ravi Kumar"})),
        (
            "open whatsapp and open college friends",
            False,
            ("whatsapp_open", {"chat": "college friends"}),
        ),
        ("open the family group on whatsapp", False, ("whatsapp_open", {"chat": "family group"})),
        ("open the chat", False, None),
        ("open the report chat", False, None),  # nobody you know, and WhatsApp was not named
        (
            "open whatsapp, open ravi's chat and type I'll call you later and send it",
            False,
            ("send_whatsapp", {"contact": "Ravi Kumar", "message": "I'll call you later"}),
        ),
        (
            "open the chat with college friends and say I'm in",
            False,
            ("whatsapp_reply", {"chat": "college friends", "message": "I'm in"}),
        ),
        ("what's new on whatsapp", False, ("whatsapp_read", {})),
        ("learn my whatsapp names", False, ("whatsapp_learn_names", {})),
        ("Learn the names of all my chats.", False, ("whatsapp_learn_names", {})),
        ("learn my contacts from WhatsApp", False, ("whatsapp_learn_names", {})),
        ("learn python on whatsapp", False, None),
        ("any new whatsapp messages", False, ("whatsapp_read", {})),
        ("read my chat with ravi", False, ("whatsapp_read", {"chat": "Ravi Kumar"})),
        ("read messages from ravi", False, None),  # what the notifications say opens nothing
        ("read messages from ravi on whatsapp", False, ("whatsapp_read", {"chat": "Ravi Kumar"})),
        ("read this chat", True, ("whatsapp_read", {"chat": "this"})),
        ("read this chat", False, None),
        ("send it", True, ("whatsapp_reply", {})),
        ("send it", False, None),
        ("reply I'll be there", True, ("whatsapp_reply", {"message": "I'll be there"})),
        ("reply that sounds good", True, ("whatsapp_reply", {"message": "Sounds good"})),
        ("reply to ravi", True, None),
    ],
)  # fmt: skip
def test_what_is_said_about_whatsapp(said: str, in_front: bool, expected: Any) -> None:
    assert whatsapp_call(said, known, in_front=in_front) == expected


@pytest.mark.parametrize(
    ("said", "in_front", "expected"),
    [
        ("open claude and start a new session", False, {}),
        ("open claude, switch to jarvis and start a new session", False, {"project": "jarvis"}),
        ("Open Claude. Switch to Jarvis and start a new session.", False, {"project": "Jarvis"}),
        ("start a new claude session in jarvis", False, {"project": "jarvis"}),
        ("new claude session in the portfolio project", False, {"project": "portfolio"}),
        ("start a new claude chat", False, {"chat": True}),
        (
            "open claude, start a new session in jarvis and ask it to fix the failing tests",
            False,
            {"project": "jarvis", "prompt": "fix the failing tests"},
        ),
        ("start a new session", True, {}),
        ("start a new session", False, None),
        ("switch to the jarvis project", True, {"project": "jarvis"}),
        ("open claude", False, None),  # open_app
        ("open the file", True, None),
    ],
)  # fmt: skip
def test_a_new_claude_session(said: str, in_front: bool, expected: Any) -> None:
    call = claude_call(said, in_front=in_front)
    assert call == (None if expected is None else ("claude_new", expected))


@pytest.mark.parametrize(
    ("said", "keys"),
    [
        ("enter", "enter"),
        ("control s", "ctrl+s"),
        ("control shift t", "ctrl+shift+t"),
        ("the escape key", None),  # "the" is taken off before
        ("escape key", "escape"),
        ("tab twice", "tab, tab"),
        ("down 3 times", "down, down, down"),
        ("alt f4", "alt+f4"),
        ("save", None),
        ("windows r", None),  # the Windows key is never pressed
    ],
)
def test_keys_as_they_are_said(said: str, keys: str | None) -> None:
    assert spoken_keys(said) == keys


@pytest.mark.parametrize(
    ("said", "browser", "expected"),
    [
        ("press enter", False, ("press_keys", {"app": "Word", "keys": "enter"})),
        ("press save", False, ("click", {"app": "Word", "target": "save"})),
        ("click on the reply button", False, ("click", {"app": "Word", "target": "reply"})),
        ("click the thing that I was talking about to you yesterday", False, None),
        ("scroll down", False, ("scroll", {"direction": "down", "app": "Word", "pages": 1})),
        ("scroll up a bit", False, ("scroll", {"direction": "up", "app": "Word", "pages": 0.4})),
        ("scroll to the bottom", False, ("scroll", {"direction": "bottom", "app": "Word"})),
        ("go back to the top of the page", False, ("scroll", {"direction": "top", "app": "Word"})),
        ("undo that", False, ("press_keys", {"app": "Word", "keys": "ctrl+z"})),
        ("go back", True, ("browser_tab", {"action": "back", "browser": "Word"})),
        ("go back", False, ("press_keys", {"app": "Word", "keys": "alt+left"})),
        ("what is this", False, None),
    ],
)
def test_the_window_in_front(said: str, browser: bool, expected: Any) -> None:
    assert front_call(said, "Word", browser=browser) == expected


def test_an_app_can_be_named_too() -> None:
    assert named_place("press control s in notepad") == ("press control s", "notepad")
    assert named_place("scroll down in brave") == ("scroll down", "brave")
    assert named_place("click on save") is None
    assert named_place("click sign in") is None


# Through the whole pipeline


async def run(h: Harness, said: str) -> dict[str, Any]:
    """Run one request that needs no model, and return its call as {tool, args}."""
    await h.app.agent.run_turn(said)
    assert h.llm.requests == []
    row = h.audit()[0]
    return {"tool": row["tool"], "decision": row["decision"], "error": row["error"]}


def notepad(desktop: FakeDesktop, *controls: Control) -> int:
    window = desktop.add("Untitled - Notepad", "Notepad")
    desktop.controls[window.hwnd] = [Control("document", "Text editor"), *controls]
    return window.hwnd


async def test_keys_go_to_the_window_you_look_at(make_app: MakeApp, desktop: FakeDesktop) -> None:
    desktop.add("Jarvis chat", "brave")  # its own window is never what you mean
    notepad(desktop)
    h = make_app()
    row = await run(h, "press control s")
    assert row["tool"] == "press_keys"
    assert desktop.keys == [((0x11,), ord("S"))]


async def test_a_click_by_voice(make_app: MakeApp, desktop: FakeDesktop) -> None:
    notepad(desktop, Control("button", "Bold"))
    await run(make_app(), "click bold")
    assert desktop.pressed == ["Bold"]


async def test_a_click_still_asks_where_you_have_not_allowed_it(
    make_app: MakeApp, desktop: FakeDesktop
) -> None:
    window = desktop.add("Spotify", "Spotify")
    desktop.controls[window.hwnd] = [Control("button", "Shuffle")]
    h = make_app()
    await run(h, "click shuffle")
    (asked,) = h.channel.requests
    assert "you have not allowed clicking and typing in Spotify" in (asked.reason or "")


async def test_scrolling_does_not_ask(make_app: MakeApp, desktop: FakeDesktop) -> None:
    desktop.add("Spotify", "Spotify")
    h = make_app()
    row = await run(h, "scroll down")
    assert row["decision"] == "auto"
    await run(h, "scroll to the top")
    assert desktop.scrolled == [-6, 600, 600]  # again, to see that nothing moves any more
    assert h.channel.requests == []


async def test_scrolling_says_when_nothing_moved(make_app: MakeApp, desktop: FakeDesktop) -> None:
    """On the real Notepad the wheel once went to its row of tabs, and Jarvis said "Scrolled"."""
    notepad(desktop)
    result = await make_app().app.agent.run_turn("scroll up")
    assert result.text == "Nothing moved. That may be the end already."


async def test_the_bottom_is_the_bottom(make_app: MakeApp, desktop: FakeDesktop) -> None:
    notepad(desktop)
    h = make_app()
    assert (await h.app.agent.run_turn("scroll to the bottom")).text == "Scrolled to the bottom."
    assert len(desktop.scrolled) == 3  # twice, and once more in which nothing moved
    desktop.scrolled.clear()
    desktop.page = 100_000  # a feed without an end
    result = await h.app.agent.run_turn("scroll to the bottom")
    assert result.text == "Scrolled a long way down. There is more."


def test_the_wheel_turns_in_the_middle_of_the_window(monkeypatch: pytest.MonkeyPatch) -> None:
    """Wherever the pointer rests in the window, and it goes back there afterwards."""
    moves: list[tuple[str, int, int]] = []

    class User32:
        def GetCursorPos(self, point: Any) -> None:
            point._obj.x, point._obj.y = 206, 169  # over the tabs

        def SetCursorPos(self, x: int, y: int) -> None:
            moves.append(("to", x, y))

    monkeypatch.setattr(sendinput, "user32", User32())
    monkeypatch.setattr(sendinput, "WHEEL_PAUSE_S", 0)
    monkeypatch.setattr(sendinput, "_send", lambda items: moves.append(("wheel", 0, len(items))))
    scroll_at((161, 156, 1303, 743), -2)
    assert moves == [("to", 732, 449), ("wheel", 0, 1), ("wheel", 0, 1), ("to", 206, 169)]


async def test_nothing_scrolls_in_a_password_manager(
    make_app: MakeApp, desktop: FakeDesktop
) -> None:
    desktop.add("KeePass", "KeePass")
    row = await run(make_app(), "scroll down")
    assert row["decision"] == "blocked"
    assert desktop.scrolled == []


async def test_keys_that_only_change_the_view_do_not_ask(
    make_app: MakeApp, desktop: FakeDesktop
) -> None:
    desktop.add("Spotify", "Spotify")
    h = make_app()
    await run(h, "zoom in")
    assert h.channel.requests == []
    await run(h, "press enter")
    assert len(h.channel.requests) == 1


def test_only_looking_keys() -> None:
    assert guard.only_looks(parse_keys("pagedown, ctrl+plus"))
    assert not guard.only_looks(parse_keys("pagedown, enter"))


async def test_send_it_in_another_chat_app_presses_enter_and_asks(
    make_app: MakeApp, desktop: FakeDesktop
) -> None:
    desktop.add("general - Discord", "Discord")
    h = make_app()
    row = await run(h, "send it")
    assert row["tool"] == "press_keys"
    assert row["decision"] == "confirmed"  # always asks in an app that sends messages


async def test_an_opened_tab_waits_for_the_rest(make_app: MakeApp, desktop: FakeDesktop) -> None:
    """ "Open a new tab ... and search for flights": the short pause must not cut it in two."""
    notepad(desktop)
    h = make_app()
    h.app.services.apps = fake_apps("Brave", "Claude", "Notepad")
    agent = h.app.agent
    assert await agent.is_instant("open notepad")
    assert await agent.is_instant("scroll down")
    for said in ("open a new tab", "open brave", "open claude", "open the chat with ravi"):
        assert not await agent.is_instant(said)


async def test_two_people_with_one_nickname_are_never_guessed(make_app: MakeApp) -> None:
    h = make_app()
    book = h.app.services.contacts
    book.add("Ravi Kumar", "+91 90000 00001", ["Ravi"])
    book.add("Ravi Teja", "+91 90000 00002", ["Ravi"])
    for said in ("message ravi hello", "message ravi that hello", "call ravi"):
        routed = await h.app.agent._routed(said)
        assert routed is not None
        assert json.loads(routed.arguments)["contact"] == "ravi"  # the tool asks which one


def test_a_command_that_goes_on() -> None:
    assert hands_on.has_more_to_come("open_app", {"name": "Claude"})
    assert not hands_on.has_more_to_come("open_app", {"name": "Notepad"})
    assert not hands_on.has_more_to_come("browser_tab", {"action": "close"})


@pytest.mark.parametrize(
    ("piece", "before"),
    [
        ("Send it.", ""),
        ("I'll be late, send it", "I'll be late"),
        ("See you at six. Send the message.", "See you at six."),
        ("Please send it to me tomorrow.", None),
        ("I will send it", None),  # no pause before it: dictated
    ],
)
def test_send_it_ends_what_you_dictate(piece: str, before: str | None) -> None:
    assert until_sent(piece) == before


def test_enter_apps_are_all_asked_about() -> None:
    assert guard.SENDS_WITH_ENTER - {"claude"} <= guard.ALWAYS_ASK
    from jarvis.config import SafetySettings

    risk, _ = guard.app_ui_risk("Claude", "claude", SafetySettings())
    assert risk is Risk.CONFIRM
