"""What Jarvis knows about single apps (config/apps, ADR-202): the files, what is said, and what
is pressed, typed, or opened then. The desktop is a pretend one: nothing here opens an app."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from jarvis.core.pipeline import STAGES, RouteRequest, route
from jarvis.platform.uia import Control
from jarvis.platform.web_page import Tab
from jarvis.platform.windows import WindowInfo
from jarvis.tools.apps import commands, packs
from jarvis.tools.apps.packs import Command, Pack, Packs
from jarvis.tools.base import Risk, ToolContext
from jarvis.tools.web import tabs
from tests.conftest import FakeDesktop, Harness, MakeApp, ToolCall

CTRL = 0x11
ENTER = 0x0D

# A window of every app, as Windows lists it.
WINDOWS = {
    "Word": ("Report.docx - Word", "winword"),
    "Google Docs": ("My plan - Google Docs - Brave", "brave"),
    "PowerPoint": ("Deck.pptx - PowerPoint", "powerpnt"),
    "Google Slides": ("Deck - Google Slides - Brave", "brave"),
    "Excel": ("Budget.xlsx - Excel", "excel"),
    "Google Sheets": ("Budget - Google Sheets - Brave", "brave"),
    "YouTube": ("lofi beats - YouTube - Brave", "brave"),
    "Gmail": ("Inbox (3) - someone@example.com - Gmail - Brave", "brave"),
    "Google Maps": ("Google Maps - Brave", "brave"),
    "Google Meet": ("Meet - abc-defg-hij - Brave", "brave"),
    "Zoom": ("Zoom Meeting", "Zoom"),
    "Microsoft Teams": ("Standup | Microsoft Teams", "ms-teams"),
    "VS Code": ("app.py - jarvis - Visual Studio Code", "Code"),
    "Spotify": ("Spotify Premium", "Spotify"),
    "File Explorer": ("Downloads - File Explorer", "explorer"),
}
ALL = packs.load()
EXAMPLES = {"{words}": "blue whales", "{n}": "12"}


def filled(sentence: str) -> str:
    for slot, example in EXAMPLES.items():
        sentence = sentence.replace(slot, example)
    return sentence


def context(h: Harness) -> ToolContext:
    return ToolContext(h.app.settings, h.channel, h.app.services, "s", "t")


async def run(h: Harness, app: str, command: str, words: str = "") -> Any:
    args = {"app": app, "command": command} | ({"words": words} if words else {})
    call = ToolCall("c", "app_command", json.dumps(args))
    return await h.app.agent.executor.run(call, context(h))


async def heard(h: Harness, text: str) -> tuple[str, dict[str, Any]] | None:
    request = RouteRequest(text, h.app.registry, h.app.services)
    found, _ = await route(request, [*STAGES, "agent"], 20_000)
    return (found.name, json.loads(found.arguments)) if found else None


@pytest.fixture
def app(make_app: MakeApp, monkeypatch: pytest.MonkeyPatch) -> Harness:
    monkeypatch.setattr(tabs, "default_browser", lambda: "brave")
    return make_app()


def in_front(desktop: FakeDesktop, name: str) -> WindowInfo:
    window = desktop.add(*WINDOWS[name])
    desktop.focus(window.hwnd)
    return window


# The files


def test_every_app_file_can_be_read() -> None:
    names = {packs.read_pack(path, yours=False).name for path in packs.FOLDER.glob("*.toml")}
    assert names == set(WINDOWS)


@pytest.mark.parametrize("pack", ALL.packs, ids=lambda pack: pack.name)
def test_every_sentence_in_a_file_reaches_its_own_command(pack: Pack) -> None:
    """With the app in front. Two commands for one sentence: the first in the file would win."""
    wrong = []
    for name, command in pack.commands.items():
        for template in command.say:
            for sentence in packs.spoken(template):
                hits = [hit for hit in ALL.meant(filled(sentence)) if hit.pack is pack]
                if not hits or hits[0].command != name:
                    wrong.append((sentence, name, hits[0].command if hits else None))
    assert wrong == []


@pytest.mark.parametrize("pack", ALL.packs, ids=lambda pack: pack.name)
def test_its_window_is_known(pack: Pack) -> None:
    title, exe = WINDOWS[pack.name]
    assert pack.shows(exe, title, browser=True)
    others = [
        name for name, (title, exe) in WINDOWS.items() if pack.shows(exe, title, browser=True)
    ]
    assert others == [pack.name]


def test_what_a_page_is_called_does_not_make_it_the_app() -> None:
    meet = ALL.named("google meet")
    assert meet is not None
    assert not meet.shows("brave", "How to use Google Meet well - Some blog - Brave", browser=True)
    assert meet.shows("brave", "Meet \u2013 abc-defg-hij - Brave", browser=True)


@pytest.mark.parametrize(
    ("given", "says"),
    [
        ({"say": ["go"]}, "it does nothing"),
        ({"say": ["go"], "open": "file:///c:/x.exe"}, "it may only open"),
        ({"say": ["go"], "open": "ms-msdt:/id"}, "it may only open"),
        ({"say": ["go"], "open": "http://example.com"}, "it may only open"),
        ({"say": ["go"], "keys": "win+r"}, "Windows key"),
        ({"say": ["go"], "keys": "ctrl+nothing"}, "nothing"),
        ({"say": ["go to {n}"], "keys": "ctrl+g"}, "do not agree"),
        ({"say": ["go"], "keys": "ctrl+g", "type": "{n}"}, "do not agree"),
        ({"say": ["go to {place}"], "keys": "ctrl+g"}, "neither"),
        ({"say": ["go"], "keys": "ctrl+g", "run": "cmd"}, "Extra inputs"),
    ],
)
def test_a_wrong_file_says_what_is_wrong(given: dict[str, Any], says: str) -> None:
    with pytest.raises(ValueError, match=says):
        Command.model_validate(given)


def test_keys_need_a_window_to_go_to() -> None:
    with pytest.raises(ValueError, match="no programs or pages"):
        Pack.model_validate({"name": "X", "commands": {"a": {"say": ["a"], "keys": "a"}}})


def test_the_small_language() -> None:
    assert list(packs.spoken("[make] (this|it) bold")) == [
        "make this bold",
        "make it bold",
        "this bold",
        "it bold",
    ]
    assert list(packs.spoken("go to {n}")) == ["go to {n}"]


# What is said


@pytest.mark.parametrize(
    ("front", "said", "name", "command", "words"),
    [
        ("Word", "make this bold", "Word", "bold", ""),
        ("Google Docs", "make this bold", "Google Docs", "bold", ""),
        ("Google Docs", "Make it bold, please.", "Google Docs", "bold", ""),
        ("Word", "go to page twelve", "Word", "go_to_page", "12"),
        ("PowerPoint", "next slide", "PowerPoint", "next_slide", ""),
        ("PowerPoint", "go to slide five", "PowerPoint", "go_to_slide", "5"),
        ("VS Code", "go to line one hundred and twenty", "VS Code", "go_to_line", "120"),
        ("VS Code", "search the project for Login", "VS Code", "find_in_project", "Login"),
        ("Google Meet", "mute me", "Google Meet", "mute", ""),
        ("Zoom", "raise my hand", "Zoom", "raise_hand", ""),
        ("Spotify", "turn on shuffle", "Spotify", "shuffle", ""),
        ("File Explorer", "go up one folder", "File Explorer", "up", ""),
        (None, "directions to Charminar", "Google Maps", "directions", "Charminar"),
        (None, "route from Hyderabad to Pune", "Google Maps", "directions_between",
         "Hyderabad to Pune"),
        (None, "how do I get to the airport by bus", "Google Maps", "transit", "the airport"),
        (None, "find petrol pumps near me", "Google Maps", "near_me", "petrol pumps"),
        (None, "restaurants near me", "Google Maps", "food_near_me", ""),
        (None, "open a new google doc", "Google Docs", "new_document", ""),
        (None, "start a google meet", "Google Meet", "new_meeting", ""),
        (None, "show my sent mail", "Gmail", "sent", ""),
        (None, "find mail from Ravi", "Gmail", "search_from", "Ravi"),
        (None, "show my watch later list", "YouTube", "watch_later", ""),
    ],
)  # fmt: skip
async def test_what_is_meant(
    app: Harness,
    desktop: FakeDesktop,
    front: str | None,
    said: str,
    name: str,
    command: str,
    words: str,
) -> None:
    if front:
        in_front(desktop, front)
    wanted = {"app": name, "command": command} | ({"words": words} if words else {})
    assert await heard(app, said) == ("app_command", wanted)


@pytest.mark.parametrize(
    "said",
    [
        "make this bold",
        "next slide",
        "go to line 40",
        "how do I get to the settings page",
        "how can I get to sleep",
        "navigate to github.com",
        "what's the weather near me",
        "how long does it take to get to know someone",
        "find the file near me",
        "new folder",
    ],
)
async def test_not_without_the_app(app: Harness, desktop: FakeDesktop, said: str) -> None:
    desktop.focus(desktop.add("Untitled - Notepad", "notepad").hwnd)
    found = await heard(app, said)
    assert found is None or found[0] != "app_command"


async def test_an_app_that_is_named_and_open_behind_another(
    app: Harness, desktop: FakeDesktop
) -> None:
    in_front(desktop, "Word")
    in_front(desktop, "Google Docs")
    for said, wanted in (
        ("make this bold in Word", {"app": "Word", "command": "bold"}),
        ("in word, go to page 3", {"app": "Word", "command": "go_to_page", "words": "3"}),
    ):
        assert await heard(app, said) == ("app_command", wanted)


async def test_mute_me_reaches_the_meeting_from_everywhere(
    app: Harness, desktop: FakeDesktop
) -> None:
    """Without a meeting it is the microphone of the PC, as before."""
    found = await heard(app, "mute my microphone")
    assert found is not None
    assert found[0] == "set_microphone"
    in_front(desktop, "Zoom")
    in_front(desktop, "Word")
    wanted = {"app": "Zoom", "command": "mute"}
    assert await heard(app, "mute my microphone") == ("app_command", wanted)


async def test_a_meeting_in_a_tab_behind_the_one_shown(app: Harness, desktop: FakeDesktop) -> None:
    window = desktop.add("News - Brave", "brave")
    desktop.focus(window.hwnd)
    desktop.tabs[window.hwnd] = [Tab("News", True), Tab("Meet - abc-defg-hij", False)]
    desktop.controls[window.hwnd] = [Control("button", "Turn off microphone")]
    wanted = {"app": "Google Meet", "command": "mute"}
    assert await heard(app, "mute me") == ("app_command", wanted)
    done = await run(app, "Google Meet", "mute")
    assert done.result.ok
    assert desktop.pressed == ["Turn off microphone"]
    assert [tab.selected for tab in desktop.tabs[window.hwnd]] == [False, True]


# What it does


async def test_keys_go_to_the_app(app: Harness, desktop: FakeDesktop) -> None:
    window = in_front(desktop, "Word")
    in_front(desktop, "Google Docs")
    done = await run(app, "Word", "bold")
    assert done.result.ok
    assert done.result.speech == "Bold."
    assert desktop.keys == [((CTRL,), ord("B"))]
    assert desktop.foreground == window.hwnd


async def test_nothing_changed_is_said(app: Harness, desktop: FakeDesktop) -> None:
    in_front(desktop, "Word")
    desktop.reacts = False
    done = await run(app, "Word", "bold")
    assert "no change" in done.result.speech


async def test_words_go_into_the_box_that_opened(app: Harness, desktop: FakeDesktop) -> None:
    window = in_front(desktop, "VS Code")
    desktop.field[window.hwnd] = Control("field", "editor")

    def opens(vk: int) -> None:
        if vk == ord("G"):
            desktop.field[window.hwnd] = Control("field", "line number")

    desktop.on_key = opens
    done = await run(app, "VS Code", "go_to_line", "40")
    assert done.result.speech == "Line 40."
    assert desktop.typed == ["40"]
    assert desktop.keys == [((CTRL,), ord("G")), ((), ENTER)]


async def test_no_box_and_nothing_is_typed(
    app: Harness, desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The words would land in the text itself, over what is selected there."""
    monkeypatch.setattr(commands, "OPENS_S", 0.1)
    window = in_front(desktop, "VS Code")
    desktop.field[window.hwnd] = Control("field", "editor")
    done = await run(app, "VS Code", "go_to_line", "40")
    assert not done.result.ok
    assert "typed nothing" in str(done.result.error)
    assert desktop.typed == []


@pytest.mark.parametrize(
    ("command", "first"), [("new_file", [((CTRL,), ord("1"))]), ("new_terminal", [])]
)
async def test_out_of_the_terminal_first(
    app: Harness, desktop: FakeDesktop, command: str, first: list[tuple[tuple[int, ...], int]]
) -> None:
    """With the cursor in VS Code's terminal, Ctrl+N went to the shell (seen on 2027-01-02)."""
    window = in_front(desktop, "VS Code")
    desktop.field[window.hwnd] = Control("field", "Terminal 1, pwsh")
    await run(app, "VS Code", command)
    assert desktop.keys[:-1] == first
    desktop.keys.clear()
    desktop.field[window.hwnd] = Control("field", "fruit.py")
    await run(app, "VS Code", command)
    assert len(desktop.keys) == 1


def test_a_box_to_leave_needs_a_way_out(tmp_path: Path) -> None:
    path = tmp_path / "editor.toml"
    path.write_text('not_in = "Terminal"\n' + OWN, encoding="utf-8")
    with pytest.raises(ValueError, match="belong together"):
        packs.read_pack(path, yours=True)


async def test_never_into_a_password(app: Harness, desktop: FakeDesktop) -> None:
    window = in_front(desktop, "VS Code")

    def opens(vk: int) -> None:
        desktop.field[window.hwnd] = Control("field", "secret", password=True)

    desktop.on_key = opens
    done = await run(app, "VS Code", "go_to_line", "40")
    assert not done.result.ok
    assert desktop.typed == []


@pytest.mark.parametrize(
    ("button", "pressed", "speech"),
    [
        ("Turn off microphone (ctrl + d)", ["Turn off microphone (ctrl + d)"], "You are muted."),
        ("Turn on microphone (ctrl + d)", [], "You are muted already."),
    ],
)
async def test_a_button_tells_how_it_is_now(
    app: Harness, desktop: FakeDesktop, button: str, pressed: list[str], speech: str
) -> None:
    window = in_front(desktop, "Google Meet")
    desktop.controls[window.hwnd] = [Control("button", button)]
    done = await run(app, "Google Meet", "mute")
    assert done.result.speech == speech
    assert desktop.pressed == pressed
    assert desktop.keys == []


async def test_a_switch_it_cannot_see_is_not_claimed(app: Harness, desktop: FakeDesktop) -> None:
    """Meet in another language: the key changes it, and nobody knows from what to what."""
    in_front(desktop, "Google Meet")
    done = await run(app, "Google Meet", "mute")
    assert desktop.keys == [((CTRL,), ord("D"))]
    assert "can't see what it did" in done.result.speech


async def test_an_address_gets_the_words_as_words(app: Harness, desktop: FakeDesktop) -> None:
    done = await run(app, "Google Maps", "directions", "Charminar & key=1#x")
    assert done.result.ok
    assert desktop.urls[-1].endswith("destination=Charminar%20%26%20key%3D1%23x")


async def test_an_app_that_is_not_open(app: Harness, desktop: FakeDesktop) -> None:
    done = await run(app, "Word", "bold")
    assert "not open" in str(done.result.error)
    assert desktop.keys == []


@pytest.mark.parametrize(
    ("name", "command", "words"),
    [("Word", "fly", ""), ("Nothing", "bold", ""), ("Word", "go_to_page", "many")],
)
async def test_what_it_does_not_know(app: Harness, name: str, command: str, words: str) -> None:
    done = await run(app, name, command, words)
    assert not done.result.ok


# Safety


async def prepared(h: Harness, name: str, command: str, words: str = "") -> Any:
    tool = h.app.registry.get("app_command")
    assert tool is not None
    return await tool.prepare(context(h), {"app": name, "command": command, "words": words})


@pytest.mark.parametrize(
    ("name", "command"),
    [
        ("File Explorer", "delete"),
        ("Zoom", "record"),
        ("VS Code", "run"),
        ("VS Code", "start_debugging"),
        ("Gmail", "report_spam"),
    ],
)
async def test_what_is_hard_to_take_back_asks(app: Harness, name: str, command: str) -> None:
    assert (await prepared(app, name, command)).risk is Risk.CONFIRM


def test_nothing_in_a_file_sends_or_runs_without_a_question() -> None:
    """The keys that send, close, or run something somewhere, in every file of Jarvis's own."""
    dangerous = {"ctrl+enter", "ctrl+f5", "f5", "ctrl+d", "alt+f4", "shift+delete", "delete"}
    harmless = {  # the same keys mean something else there
        ("Word", "page_break"), ("Google Docs", "page_break"), ("PowerPoint", "start_show"),
        ("Google Slides", "start_from_here"), ("Google Slides", "duplicate_slide"),
        ("File Explorer", "refresh"), ("Google Meet", "mute"), ("Google Meet", "unmute"),
        ("Google Sheets", "fill_down"), ("Excel", "fill_down"),
    }  # fmt: skip
    free = {
        (pack.name, name)
        for pack in ALL.packs
        for name, command in pack.commands.items()
        if not command.asks and {command.keys, command.then} & dangerous
    }
    assert free <= harmless


OWN = """
name = "Notepad"
programs = ["notepad"]

[commands.signature]
say = ["sign it"]
keys = "ctrl+end"
type = "Yours, Me"

[commands.send]
say = ["send it off"]
press = ["Send"]
"""


def test_your_own_file(tmp_path: Path) -> None:
    (tmp_path / "notepad.toml").write_text(OWN, encoding="utf-8")
    (tmp_path / "broken.toml").write_text("name = ", encoding="utf-8")
    (tmp_path / "word.toml").write_text(
        'name = "word"\nprograms = ["winword"]\n[commands.mine]\nsay = ["mine"]\nkeys = "f9"\n',
        encoding="utf-8",
    )
    mine = packs.load(tmp_path)
    notepad, word = mine.named("notepad"), mine.named("Word")
    assert notepad is not None
    assert notepad.yours
    assert word is not None
    assert list(word.commands) == ["mine"]  # yours takes its place
    assert len(mine.packs) == len(ALL.packs) + 1


async def test_your_own_file_keeps_the_rules_for_clicking_and_typing(
    app: Harness, tmp_path: Path
) -> None:
    (tmp_path / "notepad.toml").write_text(OWN, encoding="utf-8")
    app.app.services.packs = packs.load(tmp_path)
    assert (await prepared(app, "Notepad", "send")).risk is Risk.CONFIRM


# The model


async def offered(h: Harness, said: str) -> dict[str, str]:
    h.app.agent.conversation[:] = [{"role": "user", "content": said}]
    schemas = await h.app.agent.tool_schemas()
    return {s["function"]["name"]: s["function"]["description"] for s in schemas}


async def test_the_model_gets_the_commands_of_the_app_that_is_named(app: Harness) -> None:
    tools = await offered(app, "make the heading in Word a bit nicer, bold or so")
    assert "go_to_page (words: a number)" in tools["app_command"]
    assert "next_slide" not in tools["app_command"]


async def test_the_model_is_not_offered_it_for_something_else(
    app: Harness, desktop: FakeDesktop
) -> None:
    in_front(desktop, "Word")
    assert "app_command" not in await offered(app, "will it rain tomorrow")
    assert "app_command" not in await offered(app, "what does this word mean")


def test_names_that_are_only_words_do_not_count() -> None:
    assert ALL.mentioned("put a table in Word") is not None
    for said in ("what does this word mean", "call Ravi about the meeting", "read my mail"):
        assert ALL.mentioned(said) is None


def test_apps_can_share_a_name() -> None:
    hits = Packs(ALL.packs).meant("mute me in the meeting")
    named = {hit.pack.name for hit in hits if hit.named}
    assert named == {"Google Meet", "Zoom", "Microsoft Teams"}
    assert not any(hit.surely for hit in hits)
