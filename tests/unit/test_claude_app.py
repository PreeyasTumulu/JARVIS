"""The Claude desktop app by voice (ADR-167, ADR-168): its modes, its chats, Remote Control, and
its own microphone. A scripted Claude stands in for the real one, and nothing listens."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from jarvis.config import ClaudeSettings
from jarvis.core.hands_on import claude_call
from jarvis.llm.types import ToolCall
from jarvis.platform import claude_ui as ui
from jarvis.platform import uia
from jarvis.platform.claude_ui import (
    BAR,
    BUTTON,
    ITEM,
    LINK,
    RADIO,
    TEXT,
    Chat,
    Limit,
    Look,
    Mic,
    Part,
)
from jarvis.tools.base import Risk, ToolContext, ToolError
from jarvis.tools.catalog import build_registry
from jarvis.tools.dev import claude_app
from jarvis.tools.dev.claude_app import choose
from jarvis.voice import claude_mic
from jarvis.voice.claude_mic import ClaudeMic, wants_it, without
from tests.conftest import FakeDesktop, Harness, MakeApp

# Reading the window


def line(top: int, title: str, kind: int = LINK, before: str = "") -> list[Part]:
    """A chat in the list: its line, and the button at the end of it."""
    return [
        Part(kind, before + title, "", (10, top, 319, top + 41)),
        Part(BUTTON, f"More options for {title}", "closed", (283, top + 5, 314, top + 36)),
    ]


def heading(top: int, name: str, state: str = "open") -> list[Part]:
    return [
        Part(BUTTON, name, state, (17, top, 243, top + 36)),
        Part(BUTTON, "Group and sort", "closed", (247, top + 2, 279, top + 34)),
    ]


def modes(on: str) -> list[Part]:
    return [
        Part(RADIO, name, "selected" if name == on else "", (235 + 44 * i, 11, 279 + 44 * i, 45))
        for i, name in enumerate(("Claude", "Code"))
    ]


def numbered(*groups: list[Part]) -> list[Part]:
    parts = [part for group in groups for part in group]
    return [Part(p.kind, p.name, p.state, p.area, at) for at, p in enumerate(parts)]


TOP_BAR = [
    Part(BUTTON, "The tax form, rename session", "", (342, 10, 568, 46)),
    Part(BUTTON, "More options for The tax form", "closed", (559, 10, 596, 46)),
]


def test_which_mode_is_on() -> None:
    assert ui.look(numbered(modes("Claude"))).mode == "chat"
    assert ui.look(numbered(modes("Code"))).mode == "code"
    assert ui.look(numbered(modes("Code"))).modes == ("chat", "code")
    older = [Part(RADIO, n, "", (i, 0, i + 1, 1)) for i, n in enumerate(("Chat", "Cowork", "Code"))]
    assert ui.look(older).modes == ("chat", "cowork", "code")
    assert ui.look([]).modes == ()


def test_the_switch_is_known_when_a_session_waits_for_you() -> None:
    """The button was called "Code, awaiting your input" then, and no mode was seen at all."""
    parts = [
        Part(RADIO, "Claude", "selected", (235, 11, 279, 45)),
        Part(RADIO, "Code, awaiting your input", "", (278, 11, 322, 45)),
    ]
    assert (ui.look(parts).mode, ui.look(parts).modes) == ("chat", ("chat", "code"))
    assert ui.look([Part(RADIO, "Codex", "selected", (0, 0, 9, 9))] * 2).modes == ()


def test_the_chats_are_read_under_their_headings() -> None:
    """In chat mode a line is a list item with a link in it. A project above the first heading
    has the same button and is no chat: with it, "the second chat" was the first one."""
    parts = numbered(
        modes("Claude"),
        line(368, "Garden project"),
        heading(436, "Pinned"),
        [Part(ITEM, "Trip to Goa", "", (10, 477, 319, 518))],
        line(477, "Trip to Goa"),
        line(520, "Tax form"),
        heading(718, "Recents"),
        line(759, "Soup recipe"),
        line(802, "Tax form"),
        TOP_BAR,
    )
    look = ui.look(parts)
    assert [(c.title, c.section, c.pinned) for c in look.chats] == [
        ("Trip to Goa", "Pinned", True),
        ("Tax form", "Pinned", True),
        ("Soup recipe", "Recents", False),
        ("Tax form", "Recents", False),
    ]
    assert parts[look.chats[0].at].kind == LINK  # pressing the list item does nothing


def test_a_session_says_what_it_is_doing_before_its_title() -> None:
    parts = numbered(
        modes("Code"),
        heading(436, "Pinned", "closed"),
        heading(482, "shop", "closed"),
        heading(530, "jarvis"),
        line(1208, "Fix the login", before="Running "),
        line(1251, "Add a test"),
    )
    look = ui.look(parts)
    assert [(c.title, c.section) for c in look.chats] == [
        ("Fix the login", "jarvis"),
        ("Add a test", "jarvis"),
    ]
    assert look.folded == ("Pinned", "shop")
    assert not look.sidebar_hidden
    assert ui.look([Part(BUTTON, "Show sidebar", "", (55, 10, 92, 46))]).sidebar_hidden


class COMError(Exception):
    """What comtypes raises for a part of the page that is gone."""


def test_a_page_that_changes_is_read_again(monkeypatch: pytest.MonkeyPatch) -> None:
    """Right after a chat opened, "new tab" said that Claude had changed (seen on the real app)."""
    reads: list[int] = []

    def part(element: Any, at: int) -> Part:
        reads.append(at)
        if len(reads) < 3:
            raise COMError
        return button("New")

    monkeypatch.setattr(ui, "_elements", lambda hwnd: ["new"])
    monkeypatch.setattr(ui, "_part", part)
    monkeypatch.setattr(ui.time, "sleep", lambda seconds: None)
    assert ui._read(1) == (["new"], [button("New")])
    reads.clear()
    monkeypatch.setattr(ui, "READ_S", 0.0)
    with pytest.raises(uia.UIAError, match="changed"):
        ui.shown(1)
    assert reads == [0]


def button(name: str, state: str = "") -> Part:
    return Part(BUTTON, name, state, (0, 0, 36, 36))


@pytest.mark.parametrize(
    ("buttons", "on", "pressed"),
    [
        ([button("Dictate", "off")], False, "Dictate"),
        ([button("Dictate", "on")], True, "Dictate"),
        ([button("Dictate")], False, "Dictate"),  # chat mode says nothing about its state
        ([button("Stop dictation")], True, "Stop dictation"),
        ([button("Cancel dictation"), button("Finish dictation")], True, "Finish dictation"),
        ([button("Cancel dictation")], True, None),  # that would throw your words away
        ([button("Send")], None, None),
    ],
)
def test_whether_claudes_microphone_is_on(
    buttons: list[Part], on: bool | None, pressed: str | None
) -> None:
    found, part = ui.mic(buttons)
    assert found.on is on
    assert (part.name if part else None) == pressed


def test_a_chat_about_dictation_is_no_microphone() -> None:
    """Without the button, as on a settings page, such a chat's own menu would have been opened."""
    chats = [
        *line(520, "Dictation notes"),
        Part(BUTTON, "Dictation notes, rename session", "", (342, 10, 568, 46)),
    ]
    assert ui.mic(numbered(chats)) == (Mic(None), None)
    box = Part(ui.EDIT, "", "", (491, 939, 1402, 968))
    heading_of_a_project = Part(BUTTON, "Recording studio", "open", (17, 600, 243, 636))
    earlier = Part(BUTTON, "Listening test", "closed", (491, 500, 700, 530))
    dictate = Part(BUTTON, "Dictate", "on", (1319, 936, 1356, 973))
    around = [*chats, heading_of_a_project, earlier, box]
    assert ui.mic(numbered(around)) == (Mic(None), None)
    found, part = ui.mic(numbered([*around, dictate]))
    assert (found.on, part.name if part else "") == (True, "Dictate")


def test_the_buttons_by_what_they_do() -> None:
    parts = numbered(
        [button("New"), button("New session in shop"), button("Search"), button("Projects New")],
        [button("Stop"), button("Copy"), button("Model: Opus"), button("Stop")],
    )
    found = {what: ui.named(parts, what) for what in ("new", "search", "projects", "stop")}
    assert {what: part.at for what, part in found.items() if part} == {
        "new": 0, "search": 2, "projects": 3, "stop": 7,
    }  # fmt: skip
    assert ui.named(parts, "hang_up") is None


def test_the_side_menu_with_its_badges() -> None:
    """Claude writes "New" and "Beta" behind some names, and chats can be called the same."""
    parts = numbered(
        [button("Projects New"), button("Create project"), button("Your library")],
        [button("Scheduled"), button("Explore Beta"), button("Plugins")],
        [button("More navigation items", "closed")],
        line(500, "Explore the old town"),
        line(541, "Usage of the word whom"),
        [button("Usage: Weekly \u00b7 all models: 85%, Resets Thu 3:30 PM", "closed")],
    )
    places = {"projects": 0, "library": 2, "scheduled": 3, "explore": 4, "plugins": 5, "more": 6,
              "usage": 11}  # fmt: skip
    for what, at in places.items():
        part = ui.named(parts, what)
        assert (part.at if part else None) == at, what
    assert ui.named(line(500, "Explore the old town"), "explore") is None


def bar(name: str, says: str) -> Part:
    return Part(BAR, name, says, (306, 907, 754, 913))


def text(name: str) -> Part:
    return Part(TEXT, name, "", (306, 879, 393, 902))


def test_the_limits_as_claude_shows_them() -> None:
    week = "Weekly \u00b7 all models"
    shown = [
        text("Plan usage limits"), text("5-hour limit"), button("2x usage until Jan 3", "closed"),
        text("Resets at 3:50 PM"), bar("5-hour limit", "61% used"),
        text(week), text("Resets Thu 3:30 PM"), bar(week, "85% used"),
        bar("Extra", "20% left"), bar("Loading", ""),
    ]  # fmt: skip
    assert ui.limits(shown) == (
        Limit("5-hour limit", 61, "Resets at 3:50 PM"),
        Limit(week, 85, "Resets Thu 3:30 PM"),
        Limit("Extra", 80, ""),
    )
    assert ui.limits([]) == ()


@pytest.mark.parametrize(
    ("limit", "said"),
    [
        (Limit("5-hour limit", 61, "Resets at 3:50 PM"),
         "5-hour limit: 39 percent left, resets at 3:50 PM."),
        (Limit("Weekly \u00b7 all models", 85, "Resets Thu 3:30 PM"),
         "Weekly limit: 15 percent left, resets on Thursday at 3:30 PM."),
        (Limit("Weekly \u00b7 Opus", 100, "Resets Jan 3"),
         "Weekly limit for Opus: nothing left, resets Jan 3."),
        (Limit("5-hour limit", 0, ""), "5-hour limit: 100 percent left."),
    ],
)  # fmt: skip
def test_what_is_left_in_words(limit: Limit, said: str) -> None:
    assert claude_app._left(limit) == said


# Which chat is meant

PINS = [Chat("Trip to Goa", "Pinned", 1), Chat("Tax form", "Pinned", 2)]
REST = [Chat("Soup recipe", "Recents", 3), Chat("Exam plan", "Recents", 4),
        Chat("Exam timetable", "Recents", 5)]  # fmt: skip


@pytest.mark.parametrize(
    ("which", "pinned", "title"),
    [
        ("2", False, "Exam plan"),  # the pinned ones are not counted
        ("2", True, "Tax form"),
        ("last", False, "Exam timetable"),
        ("next", False, "Exam timetable"),
        ("previous", False, "Soup recipe"),
        ("trip to goa", False, "Trip to Goa"),
        ("the soup", False, "Soup recipe"),
        ("exam plan", False, "Exam plan"),
    ],
)
def test_the_chat_that_is_meant(which: str, pinned: bool, title: str) -> None:
    assert choose([*PINS, *REST], which, pinned=pinned, now="Exam plan").title == title


@pytest.mark.parametrize(
    ("chats", "which", "pinned", "says"),
    [
        ([*PINS, *REST], "3", True, "only 2 pinned chats"),
        ([*PINS, *REST], "0", False, "only 3 chats"),
        (REST, "1", True, "no pinned chats"),
        ([], "1", False, "no chats"),
        ([*PINS, *REST], "quantum physics", False, "Search in Claude"),
        ([*PINS, *REST], "exam", False, "Ask the user which one"),
        (PINS, "next", False, "can't tell which chat is open"),
    ],
)
def test_a_chat_that_is_not_clear_is_not_opened(
    chats: list[Chat], which: str, pinned: bool, says: str
) -> None:
    with pytest.raises(ToolError, match=says):
        choose(chats, which, pinned=pinned, now="something else")


# What people say


@pytest.mark.parametrize(
    ("said", "action"),
    [
        ("open chat mode", "chat_mode"),
        ("go to chat mode", "chat_mode"),
        ("switch to code mode", "code_mode"),
        ("go to the core mode", "code_mode"),  # how "code" is often heard
        ("open claude and go to chat mode", "chat_mode"),
        ("open claude code", "code_mode"),
        ("turn on remote control mode", "remote_control_on"),
        ("turn on remote control in claude", "remote_control_on"),
        ("switch remote control off", "remote_control_off"),
        ("disable remote control", "remote_control_off"),
    ],
)
@pytest.mark.parametrize("in_front", [True, False])
def test_claudes_own_words_need_no_claude_in_front(said: str, action: str, in_front: bool) -> None:
    assert claude_call(said, in_front=in_front) == ("claude_app", {"action": action})


@pytest.mark.parametrize(
    ("said", "call"),
    [
        ("open the second chat", ("claude_chat", {"which": "2"})),
        ("open the pinned second chat", ("claude_chat", {"which": "2", "pinned": True})),
        ("open the second pinned chat", ("claude_chat", {"which": "2", "pinned": True})),
        ("open the 3rd session", ("claude_chat", {"which": "3"})),
        ("open chat number two", ("claude_chat", {"which": "2"})),
        ("next chat", ("claude_chat", {"which": "next"})),
        ("open the chat about the trip", ("claude_chat", {"which": "the trip"})),
        ("switch to new tab", ("claude_app", {"action": "new_chat"})),
        ("open the chat tab", ("claude_app", {"action": "chat_mode"})),
        ("hide the sidebar", ("claude_app", {"action": "hide_sidebar"})),
        ("stop the answer", ("claude_app", {"action": "stop_answer"})),
        ("turn on the microphone", ("claude_app", {"action": "dictate"})),
        ("stop typing", ("claude_app", {"action": "stop_dictating"})),
    ],
)
def test_the_rest_is_about_the_window_in_front(said: str, call: Any) -> None:
    assert claude_call(said, in_front=True) == call
    assert claude_call(said, in_front=False) is None


@pytest.mark.parametrize(
    ("said", "action"),
    [
        ("Open Projects tab.", "projects"),  # these four were said on 2026-12-30
        ("Open plug-ins tab", "plugins"),
        ("Close Activity panel.", "close_activity_panel"),
        ("Switch to chat more.", "chat_mode"),
        ("open the project tab", "projects"),
        ("click the search button", "search"),
        ("open, click the search button", "search"),
        ("open search", "search"),
        ("open your library", "library"),
        ("open my library", "library"),
        ("open my scheduled", "scheduled"),
        ("click on scheduled", "scheduled"),
        ("open the explore tab", "explore"),
        ("click the more button", "more"),
        ("click new", "new_chat"),
        ("open the activity panel", "open_activity_panel"),
        ("show me the activities panel", "open_activity_panel"),
        ("hide the activity panel", "close_activity_panel"),
        ("close the panel", "close_activity_panel"),
        ("open the side panel", "open_side_panel"),
        ("close the side panel", "close_side_panel"),
        ("close this dialog box", "close_dialog"),
        ("close search", "close_dialog"),
        ("check my usage", "usage"),
        ("what's my limit", "usage"),
    ],
)
def test_the_side_menu_and_the_panels(said: str, action: str) -> None:
    assert claude_call(said, in_front=True) == ("claude_app", {"action": action})
    assert claude_call(said, in_front=False) is None
    assert claude_call(f"in claude, {said}", in_front=False) == ("claude_app", {"action": action})


@pytest.mark.parametrize("in_front", [True, False])
@pytest.mark.parametrize(
    "said",
    ["How much usage is left?", "how much usage do I have left", "what's my 5-hour limit",
     "what is my weekly limit", "tell me my five hour limit and also my weekly limit",
     "how much of my weekly limit is left", "how much Claude do I have left", "Claude usage"],
)  # fmt: skip
def test_the_limits_are_asked_for_anywhere(said: str, in_front: bool) -> None:
    assert claude_call(said, in_front=in_front) == ("claude_app", {"action": "usage"})


@pytest.mark.parametrize(
    "said",
    ["Turnoff Remote Control", "turn of remote control", "close remote control",
     "end remote control", "Remote Control off", "switched off remote control"],
)  # fmt: skip
def test_off_is_never_taken_for_on(said: str) -> None:
    """ "Turnoff", heard as one word, turned it on after a yes on 2026-12-30."""
    for in_front in (True, False):
        call = claude_call(said, in_front=in_front)
        assert call == ("claude_app", {"action": "remote_control_off"})
    assert claude_call("of remote control", in_front=True) is None


@pytest.mark.parametrize(
    ("said", "args"),
    [
        ("Open Resistance, second tab.", {"which": "2"}),  # how "recents" was heard
        ("Click the recent chat mode, second one.", {"which": "2"}),
        ("open the resistance tab", {"which": "resistance"}),
        ("open the plugins chat", {"which": "plugins"}),
        ("Open Recent, second tab.", {"which": "2"}),  # these two were said on 2026-12-30
        ("Open Moon landing tab.", {"which": "Moon landing"}),
        ("open the second tab in recents", {"which": "2"}),
        ("open pinned, second tab", {"which": "2", "pinned": True}),
        ("open the third tab from the pinned section", {"which": "3", "pinned": True}),
        ("go to the soup recipe chat", {"which": "soup recipe"}),
        ("open soup recipe from the tabs", {"which": "soup recipe"}),
        ("open the pinned tax form chat", {"which": "tax form", "pinned": True}),
        ("open tab 3", {"which": "3"}),
        ("open chat one", {"which": "1"}),
        ("the second one", {"which": "2"}),
        ("open the most recent chat", {"which": "1"}),
        ("next tab", {"which": "next"}),
        ("previous tab", {"which": "previous"}),
    ],
)
def test_a_chat_is_a_tab_too(said: str, args: dict[str, Any]) -> None:
    assert claude_call(said, in_front=True) == ("claude_chat", args)
    assert claude_call(said, in_front=False) is None  # then it is a tab of your browser


@pytest.mark.parametrize(
    ("said", "on"),
    [
        ("Chrome, Remote Control.", True),  # how "turn on Remote Control" was heard
        ("Remote control", True),
        ("Turn on.", True),  # what Claude's own button says
        ("what's remote control", False),
        ("no remote control", False),
        ("turn on bluetooth", False),
        ("turn it on", False),
    ],
)
def test_remote_control_as_it_is_heard(said: str, on: bool) -> None:
    call = claude_call(said, in_front=True)
    assert call == (("claude_app", {"action": "remote_control_on"}) if on else None)
    assert claude_call(said, in_front=False) is None


@pytest.mark.parametrize(
    "said",
    ["how much battery is left", "data usage left", "cpu usage", "what's the speed limit",
     "how much is left", "open file explorer", "show me more", "what's on my schedule",
     "close the window", "open the recent chat mode",
     "open the youtube tab", "go to the gmail tab", "open the other tab", "open two chats",
     "open the ravi chat on whatsapp", "open the invoice tab in brave", "close the second tab",
     "turn on dark mode", "open remote desktop", "open the second link", "close the tab",
     "what's a good chat app", "open notepad", "select the second paragraph"],
)  # fmt: skip
def test_other_requests_are_left_alone(said: str) -> None:
    assert claude_call(said, in_front=True) is None


@pytest.mark.parametrize(
    ("said", "args"),
    [
        ("I want a fresh claude session for my portfolio project", {"project": "portfolio"}),
        ("I need a new claude session in shop", {"project": "shop"}),
        ("I'd like to start a new claude session", {}),
        ("give me a fresh claude chat", {"chat": True}),
        ("can I have a new claude session for shop?", {"project": "shop"}),
    ],
)
def test_a_new_session_in_other_words(said: str, args: dict[str, Any]) -> None:
    """With two more tools to choose from, the model opened Claude Code in a terminal instead."""
    assert claude_call(said, in_front=False) == ("claude_new", args)


@pytest.mark.parametrize("said", ["I want a new job", "can I have a new claude mug",
                                  "I want to know what claude is"])  # fmt: skip
def test_other_wishes_are_not_for_claude(said: str) -> None:
    assert claude_call(said, in_front=False) is None


async def test_what_is_said_goes_straight_to_the_tool(claude: tuple[Harness, Claude]) -> None:
    """Without the model."""
    h, app = claude
    await h.app.agent.run_turn("go to chat mode", source="test")
    await h.app.agent.run_turn("switch to new tab", source="test")
    assert (app.mode, app.presses) == ("chat", ["new"])
    assert h.llm.requests == []


# The tools, on a scripted Claude


class Claude:
    """What Claude shows, and what was pressed."""

    def __init__(self, desktop: FakeDesktop) -> None:
        self.window = desktop.add("Exam plan - Claude", "claude")
        self.desktop = desktop
        desktop.foreground = self.window.hwnd
        self.mode = "code"
        self.modes: tuple[str, ...] = ("chat", "code")
        self.chats = [*PINS, *REST]
        self.folded: list[str] = []
        self.hidden = False
        self.stuck = False  # presses do nothing
        self.presses: list[str] = []
        self.opened: list[Chat] = []
        self.remote: bool | None = False
        self.asks = False  # Claude asks "Turn on remote control for this session?" first
        self.asking = False  # and its page is hidden behind that question
        self.answered = 0
        self.question = ""  # a dialog in front of the page
        self.leaves = True  # and it has a button to close it
        self.asked_in: list[str] = []  # the modes in which the limits were looked for
        self.panels: dict[str, bool] = {ui.PANEL: True, ui.SIDE_PANEL: False}
        self.limits: tuple[Limit, ...] = (
            Limit("5-hour limit", 61, "Resets at 3:50 PM"),
            Limit("Weekly \u00b7 all models", 85, "Resets Thu 3:30 PM"),
        )
        self.mic: bool | None = False
        self.mic_needs_keys = False
        self.box = ""

    def install(self, patch: pytest.MonkeyPatch) -> None:
        patch.setattr(claude_app.win, "window_title", lambda hwnd: self.window.title)
        for name in ("shown", "select_mode", "press", "unfold", "open_chat", "microphone",
                     "press_microphone", "written", "focus_box", "remote_control",
                     "show_remote_control", "press_remote_control",
                     "confirm_remote_control", "asking", "close_dialog", "panel", "press_panel",
                     "usage"):  # fmt: skip
            patch.setattr(ui, name, getattr(self, "asking_what" if name == "asking" else name))
        for module in (claude_app, claude_mic):
            patch.setattr(module, "run_com", self.run)
            patch.setattr(module, "POLL_S", 0.001)
        patch.setattr(claude_app, "CHANGE_S", 0.02)
        patch.setattr(claude_app, "REMOTE_S", 0.02)
        patch.setattr(claude_app, "MIC_S", 0.02)
        patch.setattr(claude_app, "START_S", 0.05)
        patch.setattr(claude_app, "_press_keys", self.keys)
        patch.setattr(claude_mic, "STILL_S", 0.01)
        patch.setattr(claude_mic.sendinput, "press_combo", self.key)

    @staticmethod
    async def run(fn: Any, *args: Any) -> Any:
        return fn(*args)

    def shown(self, hwnd: int) -> Look:
        if self.asking or self.question:
            return Look("", (), (), (), False)
        chats = [c for c in self.chats if c.section not in self.folded]
        listed = () if self.hidden else tuple(chats)
        return Look(self.mode, self.modes, listed, tuple(self.folded), self.hidden)

    def select_mode(self, hwnd: int, mode: str) -> bool:
        if mode in self.modes and not self.stuck:
            self.mode = mode
        return mode in self.modes

    def press(self, hwnd: int, what: str) -> bool:
        self.presses.append(what)
        self.hidden = self.hidden and what != "show_sidebar"
        return what != "stop"

    def unfold(self, hwnd: int, section: str) -> bool:
        self.folded.remove(section)
        return True

    def open_chat(self, hwnd: int, chat: Chat) -> bool:
        self.opened.append(chat)
        return True

    def microphone(self, hwnd: int) -> Mic:
        return Mic(self.mic, "shift+f10")

    def press_microphone(self, hwnd: int, on: bool) -> bool:
        if not self.mic_needs_keys:
            self.mic = on
        return self.mic is not None

    def asking_what(self, hwnd: int) -> str:
        return self.question

    def close_dialog(self, hwnd: int) -> bool | None:
        if not self.question:
            return None
        self.question = "" if self.leaves else self.question
        return self.leaves

    def panel(self, hwnd: int, name: str) -> bool | None:
        return self.panels.get(name)

    def press_panel(self, hwnd: int, name: str, on: bool) -> None:
        self.panels[name] = self.panels[name] if self.stuck else on

    def usage(self, hwnd: int) -> tuple[Limit, ...]:
        self.asked_in.append(self.mode)
        if self.hidden or self.question or self.mode != "code":
            return ()  # the ring is in the sidebar of code mode
        self.desktop.foreground = self.window.hwnd  # the real one comes up when this opens
        return self.limits

    def keys(self, keys: str) -> None:
        self.presses.append(keys)
        if keys == "escape":
            self.question = ""
            return
        self.mic = self.mic is False

    def key(self, modifiers: Any, vk: int) -> None:
        if vk == claude_mic.VK_BACK:
            self.box = self.box[:-1]

    def written(self, hwnd: int) -> str:
        return self.box

    def focus_box(self, hwnd: int) -> None:
        self.presses.append("box")

    def remote_control(self, hwnd: int) -> bool | None:
        return None if self.asking else self.remote

    def show_remote_control(self, hwnd: int) -> bool:
        return self.remote is not None

    def press_remote_control(self, hwnd: int, on: bool) -> None:
        self.asking = on and self.asks
        self.remote = self.remote if self.stuck or self.asking else on

    def confirm_remote_control(self, hwnd: int) -> bool:
        if not self.asking:
            return False
        self.asking, self.remote = False, True
        self.answered += 1
        return True


@pytest.fixture
def claude(
    make_app: MakeApp, desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch
) -> tuple[Harness, Claude]:
    h = make_app()
    app = Claude(desktop)
    app.install(monkeypatch)
    return h, app


async def call(h: Harness, name: str, **args: Any) -> Any:
    ctx = ToolContext(h.app.settings, h.channel, h.app.services, "s", "t")
    return await h.app.agent.executor.run(ToolCall("c1", name, json.dumps(args)), ctx)


async def test_changing_the_mode_is_looked_at(claude: tuple[Harness, Claude]) -> None:
    h, app = claude
    outcome = await call(h, "claude_app", action="chat_mode")
    assert (app.mode, outcome.result.speech) == ("chat", "Chat mode.")
    outcome = await call(h, "claude_app", action="chat_mode")
    assert outcome.result.speech == "Chat mode is on already."
    app.stuck = True
    outcome = await call(h, "claude_app", action="code_mode")
    assert "did not go to code mode" in outcome.result.error
    outcome = await call(h, "claude_app", action="cowork_mode")
    assert "no cowork mode" in outcome.result.error
    assert h.channel.requests == []


async def test_a_new_chat_in_the_mode_that_is_on(claude: tuple[Harness, Claude]) -> None:
    h, app = claude
    assert (await call(h, "claude_app", action="new_chat")).result.speech == "A new session."
    app.mode = "chat"
    assert (await call(h, "claude_app", action="new_chat")).result.speech == "A new chat."
    outcome = await call(h, "claude_app", action="stop_answer")
    assert "not answering" in outcome.result.error
    assert app.presses == ["new", "new", "stop"]


async def test_an_item_of_the_side_menu(claude: tuple[Harness, Claude]) -> None:
    h, app = claude
    for said in ("open the projects tab", "click the search button", "open explore"):
        await h.app.agent.run_turn(said, source="test")
    assert app.presses == ["projects", "search", "explore"]
    assert h.llm.requests == []
    app.hidden, app.presses = True, []
    outcome = await call(h, "claude_app", action="plugins")
    assert (app.presses, outcome.result.speech) == (
        ["show_sidebar", "plugins"],
        "Claude's plugins.",
    )


async def test_the_activity_panel_is_looked_at(claude: tuple[Harness, Claude]) -> None:
    h, app = claude
    outcome = await call(h, "claude_app", action="close_activity_panel")
    assert (app.panels[ui.PANEL], outcome.result.speech) == (False, "The activity panel is closed.")
    outcome = await call(h, "claude_app", action="close_activity_panel")
    assert outcome.result.speech == "The activity panel is closed already."
    await call(h, "claude_app", action="open_activity_panel")
    await call(h, "claude_app", action="open_side_panel")
    assert app.panels == {ui.PANEL: True, ui.SIDE_PANEL: True}
    app.stuck = True
    outcome = await call(h, "claude_app", action="close_side_panel")
    assert "is not closed" in outcome.result.error
    app.panels.clear()  # as on the page of your projects
    outcome = await call(h, "claude_app", action="open_activity_panel")
    assert "Open a chat first" in outcome.result.error


async def test_how_much_usage_is_left(claude: tuple[Harness, Claude], desktop: FakeDesktop) -> None:
    """Both limits, and the window you are in stays in front."""
    h, app = claude
    other = desktop.add("notes.txt - Notepad", "notepad")
    desktop.foreground = other.hwnd
    turn = await h.app.agent.run_turn("How much usage is left?", source="test")
    assert turn.text == (
        "5-hour limit: 39 percent left, resets at 3:50 PM. "
        "Weekly limit: 15 percent left, resets on Thursday at 3:30 PM."
    )
    assert (desktop.foreground, app.presses, h.llm.requests) == (other.hwnd, [], [])
    app.hidden = True  # the ring is in the sidebar
    outcome = await call(h, "claude_app", action="usage")
    assert outcome.result.data["limits"][0]["used_percent"] == 61
    assert app.presses == ["show_sidebar", "hide_sidebar"]
    app.limits = ()
    outcome = await call(h, "claude_app", action="usage")
    assert "can't see your limits" in outcome.result.error


async def test_the_limits_from_chat_mode(claude: tuple[Harness, Claude]) -> None:
    """Chat mode has no ring (seen on the real app). What you are writing there is left alone."""
    h, app = claude
    app.mode = "chat"
    outcome = await call(h, "claude_app", action="usage")
    assert outcome.result.speech.startswith("5-hour limit: 39 percent left")
    assert (app.asked_in, app.mode) == (["chat", "code"], "chat")
    app.box = "a question I have not sent"
    outcome = await call(h, "claude_app", action="usage")
    assert "you are writing something" in outcome.result.error
    assert (app.asked_in, app.mode) == (["chat", "code", "chat"], "chat")


async def test_a_dialog_in_front_is_named_and_closed(claude: tuple[Harness, Claude]) -> None:
    """Claude's page of projects opened "Finish GitHub setup", and nothing worked behind it."""
    h, app = claude
    app.question = "Finish GitHub setup"
    outcome = await call(h, "claude_app", action="library")
    assert "asking something first: Finish GitHub setup" in outcome.result.error
    assert app.presses == []
    await h.app.agent.run_turn("close the dialog", source="test")
    assert (app.question, app.presses) == ("", [])
    app.question, app.leaves = "Search", False
    outcome = await call(h, "claude_app", action="close_dialog")
    assert (outcome.result.speech, app.presses) == ("Closed.", ["escape"])
    outcome = await call(h, "claude_app", action="close_dialog")
    assert "no dialog open" in outcome.result.error


async def test_the_second_pinned_chat(claude: tuple[Harness, Claude]) -> None:
    h, app = claude
    app.folded = ["Pinned", "shop"]
    await call(h, "claude_chat", which="2", pinned=True)
    assert app.opened == [PINS[1]]
    assert app.folded == ["shop"]  # only what was meant is opened up
    app.hidden = True
    await call(h, "claude_chat", which="2")
    assert app.presses == ["show_sidebar"]
    assert app.opened[-1].title == "Exam plan"


async def test_a_tab_that_is_no_chat_is_looked_for_in_the_browser(
    claude: tuple[Harness, Claude], monkeypatch: pytest.MonkeyPatch
) -> None:
    h, app = claude
    shown: list[Any] = []
    there: list[Any] = ["a tab"]

    async def find(name: str, exe: str = "") -> list[Any]:
        return there

    async def show(tab: Any) -> None:
        shown.append(tab)

    monkeypatch.setattr(claude_app.tabs, "find_tabs", find)
    monkeypatch.setattr(claude_app.tabs, "show_tab", show)
    await h.app.agent.run_turn("open the electricity bill tab", source="test")
    assert (shown, app.opened) == (["a tab"], [])
    await h.app.agent.run_turn("open the soup recipe tab", source="test")
    assert (shown, [c.title for c in app.opened]) == (["a tab"], ["Soup recipe"])
    outcome = await call(h, "claude_chat", which="electricity bill")  # nobody said "tab"
    assert "No chat in Claude's list" in outcome.result.error


async def test_it_says_which_chat_opened(claude: tuple[Harness, Claude]) -> None:
    h, _ = claude
    assert (await call(h, "claude_chat", which="exam plan")).result.speech == "Exam plan."
    outcome = await call(h, "claude_chat", which="1")
    assert "still loading" in outcome.result.speech  # the title says another chat


async def test_remote_control_asks_before_it_goes_on(claude: tuple[Harness, Claude]) -> None:
    h, app = claude
    app.mode = "chat"
    h.channel._confirm = False
    await call(h, "claude_app", action="remote_control_on")
    assert (app.remote, app.mode) == (False, "chat")
    assert len(h.channel.requests) == 1
    h.channel._confirm = True
    outcome = await call(h, "claude_app", action="remote_control_on")
    assert (app.remote, app.mode, outcome.result.speech) == (True, "code", "Remote Control is on.")
    asked = len(h.channel.requests)
    outcome = await call(h, "claude_app", action="remote_control_off")
    assert (app.remote, len(h.channel.requests)) == (False, asked)  # off never asks


async def test_claudes_own_question_is_answered_too(claude: tuple[Harness, Claude]) -> None:
    """You said yes to Jarvis, and Claude asked the same again in a dialog (seen 2026-12-30)."""
    h, app = claude
    app.asks = True
    h.channel._confirm = False
    await call(h, "claude_app", action="remote_control_on")
    assert (app.asking, app.answered) == (False, 0)  # without your yes nothing is pressed
    h.channel._confirm = True
    outcome = await call(h, "claude_app", action="remote_control_on")
    assert (app.remote, app.answered) == (True, 1)
    assert outcome.result.speech == "Remote Control is on."


async def test_a_question_that_is_open_already_is_answered(claude: tuple[Harness, Claude]) -> None:
    """You see Claude's dialog and say "turn on". Behind it no mode and no switch can be seen."""
    h, app = claude
    app.asking = True
    await h.app.agent.run_turn("turn on", source="test")
    assert (app.remote, app.answered, len(h.channel.requests)) == (True, 1, 1)
    app.asking, app.remote = True, False
    outcome = await call(h, "claude_app", action="chat_mode")
    assert "may be asking something" in outcome.result.error
    assert app.answered == 1  # only Remote Control answers it


async def test_remote_control_that_did_not_come_on(claude: tuple[Harness, Claude]) -> None:
    h, app = claude
    app.stuck = True
    outcome = await call(h, "claude_app", action="remote_control_on")
    assert "is not on" in outcome.result.error
    app.remote = None  # a cloud session has no switch
    outcome = await call(h, "claude_app", action="remote_control_on")
    assert "don't see a Remote Control switch" in outcome.result.error


async def test_claude_can_be_switched_off_in_the_settings(make_app: MakeApp) -> None:
    h = make_app()
    h.app.settings.claude.enabled = False
    for name, args in (("claude_app", {"action": "chat_mode"}), ("claude_chat", {"which": "1"})):
        assert "is off" in (await call(h, name, **args)).result.error


def test_neither_tool_shows_your_chats_to_a_cloud_model() -> None:
    registry = build_registry()
    for name in ("claude_app", "claude_chat"):
        spec = registry.get(name)
        assert (spec.risk, spec.sensitivity.value) == (Risk.SAFE, "private")


# Claude's own microphone


@pytest.mark.parametrize(
    ("written", "command", "kept"),
    [
        ("Write a poem. Stop typing.", "Stop typing.", "Write a poem."),
        ("Write a poem stop typing", ". Stop typing.", "Write a poem"),
        ("Write a poem, hey Jarvis, stop typing", "stop typing", "Write a poem"),
        ("Fix it. Send it", "send it", "Fix it."),
        ("Stop typing", "stop typing", ""),
        ("Write a poem", "stop typing", "Write a poem"),  # Claude did not hear it
        ("Write a poem", "", "Write a poem"),
        ("", "stop typing", ""),
    ],
)
def test_the_command_is_taken_back(written: str, command: str, kept: str) -> None:
    assert without(written, command) == kept


def test_the_words_for_claudes_microphone() -> None:
    for said in ("type", "Start typing.", "use Claude's mic", "dictate mode", "turn on the mic"):
        assert wants_it(said), said
    for said in ("type buy a pen", "turn off the mic", "what mic is this"):
        assert not wants_it(said), said


async def test_type_turns_on_claudes_microphone(claude: tuple[Harness, Claude]) -> None:
    _, app = claude
    mic = ClaudeMic(ClaudeSettings())
    window = await mic.begin("type")
    assert (window, app.mic) == (app.window.hwnd, True)
    assert await mic.listening(app.window.hwnd)
    app.box = "Write a poem. Stop typing."
    assert await mic.end(app.window.hwnd, "Stop typing.")
    assert (app.mic, app.box) == (False, "Write a poem.")


async def test_the_shortcut_when_the_button_does_nothing(claude: tuple[Harness, Claude]) -> None:
    _, app = claude
    app.mic_needs_keys = True
    mic = ClaudeMic(ClaudeSettings())
    assert await mic.begin("type") == app.window.hwnd
    assert await mic.end(app.window.hwnd)
    assert app.presses == ["shift+f10", "shift+f10"]


async def test_jarvis_types_itself_everywhere_else(claude: tuple[Harness, Claude]) -> None:
    _h, app = claude
    assert await ClaudeMic(ClaudeSettings(microphone="jarvis")).begin("type") is None
    assert await ClaudeMic(ClaudeSettings()).begin("open notepad") is None
    app.mic = None  # no microphone button
    assert await ClaudeMic(ClaudeSettings()).begin("type") is None
    app.mic = False
    app.desktop.foreground = app.desktop.add("Untitled - Notepad", "Notepad").hwnd
    assert await ClaudeMic(ClaudeSettings()).begin("type") is None
    assert app.mic is False
    assert await ClaudeMic(ClaudeSettings()).begin("use claude's mic") == app.window.hwnd


async def test_no_letter_is_deleted_in_another_window(claude: tuple[Harness, Claude]) -> None:
    """You switch to another window while Jarvis takes "stop typing" back."""
    _, app = claude
    app.mic, app.box = True, "Write a poem. Stop typing."
    other = app.desktop.add("Untitled - Notepad", "Notepad").hwnd
    pressed = app.key

    def key(modifiers: Any, vk: int) -> None:
        pressed(modifiers, vk)
        if app.box.endswith("Stop typ"):
            app.desktop.foreground = other

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(claude_mic.sendinput, "press_combo", key)
        await ClaudeMic(ClaudeSettings()).end(app.window.hwnd, "Stop typing.")
    assert app.box == "Write a poem. Stop typ"


async def test_another_window_ends_it(claude: tuple[Harness, Claude]) -> None:
    _h, app = claude
    mic = ClaudeMic(ClaudeSettings())
    await mic.begin("type")
    app.desktop.foreground = app.desktop.add("Untitled - Notepad", "Notepad").hwnd
    assert not await mic.listening(app.window.hwnd)
    assert await mic.end(app.window.hwnd)
    await asyncio.sleep(0)
    assert app.mic is False


@pytest.mark.parametrize(
    ("said", "call"),
    [
        ("switch to jarvis and start a new session", ("claude_new", {"project": "jarvis"})),
        ("switch to the shop project", ("claude_new", {"project": "shop"})),
        ("switch to Moon landing tab", ("claude_chat", {"which": "Moon landing"})),
        ("open claude and go to the soup recipe tab", ("claude_chat", {"which": "soup recipe"})),
    ],
)
def test_a_chats_name_is_not_a_project(said: str, call: Any) -> None:
    assert claude_call(said, in_front=True) == call
