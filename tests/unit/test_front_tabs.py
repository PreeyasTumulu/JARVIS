"""What Jarvis opens comes to the front (ADR-131), and tabs in the user's own browser (ADR-132)."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from jarvis.config import load_settings
from jarvis.core.everyday import everyday_call
from jarvis.core.tool_routing import select_tools
from jarvis.llm.types import ToolCall
from jarvis.platform.windows import WindowInfo, default_program
from jarvis.tools.apps import front
from jarvis.tools.apps.front import CHAT_TITLE
from jarvis.tools.apps.index import AppEntry
from jarvis.tools.base import ToolContext
from jarvis.tools.web import tabs
from tests.conftest import REPO, FakeChannel, FakeDesktop, Harness, MakeApp, fake_apps

T, TAB, W = 0x54, 0x09, 0x57
CTRL, SHIFT = 0x11, 0x10


async def call(h: Harness, tool: str, **args: Any) -> Any:
    app = h.app
    ctx = ToolContext(app.settings, h.channel, app.services, "s", "t")
    return await app.agent.executor.run(ToolCall("c1", tool, json.dumps(args)), ctx)


@pytest.fixture(autouse=True)
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tabs, "CHANGE_WAIT_S", 0.1)
    monkeypatch.setattr(tabs, "default_browser", lambda: "brave")


@pytest.fixture
def browser_app(make_app: MakeApp) -> Callable[..., Harness]:
    def build(**kwargs: Any) -> Harness:
        h = make_app(**kwargs)
        cfg = h.app.settings.apps
        h.app.services.apps = fake_apps(
            "Brave",
            "Google Chrome",
            "Notepad",
            "File Explorer",
            aliases=cfg.aliases,
            process_names={**cfg.process_names, "Notepad": "notepad"},
        )
        return h

    return build


def retitle(desktop: FakeDesktop, hwnd: int, title: str) -> None:
    desktop.windows = [replace(w, title=title) if w.hwnd == hwnd else w for w in desktop.windows]


def keys_change_the_title(
    desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch, title: str
) -> None:
    """A browser that answers a shortcut by showing another tab."""

    def press(mods: Any, vk: int) -> None:
        desktop.keys.append((tuple(mods), vk))
        retitle(desktop, desktop.foreground, title)

    monkeypatch.setattr("jarvis.platform.sendinput.press_combo", press)


# To the front


async def test_an_opened_app_comes_to_the_front(
    browser_app: Callable[..., Harness], desktop: FakeDesktop
) -> None:
    desktop.foreground = 5
    outcome = await call(browser_app(), "open_app", name="file explorer")
    assert desktop.foreground == desktop.windows[-1].hwnd
    assert outcome.result.data["in_front"] is True
    assert re.fullmatch(r"File Explorer is open, in [\d.]+ seconds\.", outcome.result.speech)


async def test_an_app_that_was_open_comes_to_the_front_too(
    browser_app: Callable[..., Harness], desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("jarvis.tools.apps.tools.ALREADY_OPEN_S", 0.2)
    window = desktop.add("Untitled - Notepad", "notepad")
    desktop.launch_shows_window = False
    outcome = await call(browser_app(), "open_app", name="notepad")
    assert desktop.focused == [window.hwnd]
    assert outcome.result.speech == "Switched to Notepad."


async def test_it_says_so_when_windows_keeps_it_behind(
    browser_app: Callable[..., Harness], desktop: FakeDesktop
) -> None:
    desktop.refuse_focus = True
    outcome = await call(browser_app(), "open_app", name="notepad")
    assert outcome.result.ok
    assert outcome.result.speech.endswith("Windows kept it behind your other windows.")


async def test_a_page_brings_the_browser_that_shows_it(
    browser_app: Callable[..., Harness], desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch
) -> None:
    chat = desktop.add(CHAT_TITLE, "brave")
    desktop.add("Something - Google Chrome", "chrome")
    first = desktop.add("News - Brave", "brave")
    second = desktop.add("Mail - Brave", "brave")
    monkeypatch.setattr(
        "webbrowser.open", lambda url: retitle(desktop, second.hwnd, "Example - Brave")
    )
    outcome = await call(browser_app(), "open_url", url="https://example.com")
    assert desktop.focused == [second.hwnd]  # the window that changed, not the first one
    assert outcome.result.speech == "Opening example.com."
    assert chat.hwnd not in desktop.focused
    assert first.hwnd not in desktop.focused


async def test_a_file_brings_the_window_with_its_name(
    make_app: MakeApp, desktop: FakeDesktop, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    desktop.add("Something else - Paint", "mspaint")
    monkeypatch.setattr(
        "os.startfile",
        lambda path: desktop.add("march invoice.txt - Editor", "editor"),
        raising=False,
    )
    h = make_app()
    file = tmp_path / "files" / "march invoice.txt"
    file.write_text("x", "utf-8")
    outcome = await call(h, "open_file", path=str(file))
    assert outcome.result.ok, outcome.result.error
    assert desktop.focused == [desktop.windows[0].hwnd]  # the one in front is listed first


async def test_show_prefers_a_new_window_over_a_changed_title(desktop: FakeDesktop) -> None:
    old = desktop.add("One - Editor", "editor")
    before = await front.windows_now()
    retitle(desktop, old.hwnd, "Two - Editor")
    new = desktop.add("Three - Editor", "editor")
    assert await front.show(before, lambda w: w.exe == "editor", wait_s=1) is True
    assert desktop.focused == [new.hwnd]


async def test_show_never_takes_a_window_of_another_app(desktop: FakeDesktop) -> None:
    other = desktop.add("Building", "windowsterminal")
    before = await front.windows_now()
    retitle(desktop, other.hwnd, "Building.")  # a spinner in somebody else's title
    desktop.add("Popup", "updater")
    assert await front.show(before, lambda w: w.exe == "editor") is None
    assert desktop.focused == []


def test_windows_names_the_program_for_a_file_type() -> None:
    assert default_program("") == ""
    assert default_program(".no-such-type-here") == ""


# Tabs


def test_a_site_opened_as_an_app_has_no_tabs() -> None:
    def window(title: str, exe: str) -> WindowInfo:
        return WindowInfo(1, title, 1, exe, "Chrome_WidgetWin_1")

    assert tabs.has_tabs(window("New Tab - Brave", "brave"))
    assert tabs.has_tabs(window("Mail - Personal - Microsoft\u200b Edge", "msedge"))
    assert tabs.has_tabs(window("Docs - Google Chrome", "chrome"))
    assert not tabs.has_tabs(window(CHAT_TITLE, "brave"))
    assert not tabs.has_tabs(window("Brave notes - Notepad", "notepad"))


async def test_a_new_tab_in_the_browser_that_was_named(
    browser_app: Callable[..., Harness], desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch
) -> None:
    desktop.add("Docs - Google Chrome", "chrome")
    brave = desktop.add("News - Brave", "brave")
    keys_change_the_title(desktop, monkeypatch, "New Tab - Brave")
    h = browser_app()
    outcome = await call(h, "browser_tab", action="new", browser="brave")
    assert desktop.focused == [brave.hwnd]
    assert desktop.keys == [((CTRL,), T)]
    assert outcome.result.speech == "Opened a new tab in Brave."
    assert outcome.decision == "auto"
    assert h.channel.requests == []


async def test_with_no_name_it_is_the_browser_in_front(
    browser_app: Callable[..., Harness], desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch
) -> None:
    desktop.add(CHAT_TITLE, "brave")
    chrome = desktop.add("Docs - Google Chrome", "chrome")
    desktop.add("News - Brave", "brave")
    keys_change_the_title(desktop, monkeypatch, "New Tab - Google Chrome")
    outcome = await call(browser_app(), "browser_tab")
    assert desktop.focused == [chrome.hwnd]
    assert outcome.result.speech == "Opened a new tab in Google Chrome."


async def test_a_tab_that_did_not_open_is_not_called_done(
    browser_app: Callable[..., Harness], desktop: FakeDesktop
) -> None:
    desktop.add("News - Brave", "brave")
    outcome = await call(browser_app(), "browser_tab", action="new")
    assert not outcome.result.ok
    assert "the tab did not change" in outcome.result.error
    outcome = await call(browser_app(), "browser_tab", action="next")
    assert "There may be only one tab" in outcome.result.error


async def test_a_second_empty_tab_looks_the_same_as_the_first(
    browser_app: Callable[..., Harness], desktop: FakeDesktop
) -> None:
    desktop.add("New Tab - Brave", "brave")
    outcome = await call(browser_app(), "browser_tab", action="new")
    assert outcome.result.ok
    assert outcome.result.data["checked"] is False


async def test_no_browser_open_starts_yours(
    browser_app: Callable[..., Harness],
    desktop: FakeDesktop,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def launch(entry: AppEntry) -> None:
        desktop.add("New Tab - Brave", "brave")

    monkeypatch.setattr("jarvis.tools.apps.tools.launch", launch)
    h = browser_app()
    outcome = await call(h, "browser_tab", action="new")
    assert outcome.result.speech == "Brave is open with a new tab."
    assert desktop.keys == []  # it started with one
    assert desktop.foreground == desktop.windows[-1].hwnd
    assert h.channel.requests == []


async def test_an_unlisted_browser_still_asks_before_it_starts(
    browser_app: Callable[..., Harness], launched: list
) -> None:
    h = browser_app(channel=FakeChannel(confirm=False), overrides={"safety": {"app_allowlist": []}})
    outcome = await call(h, "browser_tab", action="new")
    assert outcome.decision == "denied"
    assert launched == []


async def test_closing_a_tab_asks_and_the_others_do_not(
    browser_app: Callable[..., Harness], desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch
) -> None:
    desktop.add("News - Brave", "brave")
    keys_change_the_title(desktop, monkeypatch, "Mail - Brave")
    h = browser_app(channel=FakeChannel(confirm=True))
    outcome = await call(h, "browser_tab", action="close")
    assert [r.summary for r in h.channel.requests] == ["Close the current tab in Brave"]
    assert outcome.result.speech == "Closed the tab in Brave."
    retitle(desktop, desktop.windows[0].hwnd, "Again - Brave")
    await call(h, "browser_tab", action="previous")
    assert len(h.channel.requests) == 1
    assert desktop.keys == [((CTRL,), W), ((CTRL, SHIFT), TAB)]


async def test_the_other_actions_need_an_open_browser(
    browser_app: Callable[..., Harness], desktop: FakeDesktop
) -> None:
    outcome = await call(browser_app(), "browser_tab", action="next")
    assert outcome.result.error == "Brave is not open."
    outcome = await call(browser_app(), "browser_tab", action="new", browser="notepad")
    assert "not a browser" in outcome.result.error
    assert desktop.keys == []


@pytest.mark.parametrize(
    ("said", "args"),
    [
        ("Open new tab in Brave", {"action": "new", "browser": "brave"}),
        ("Open new tab.", {"action": "new"}),
        ("Add new tab.", {"action": "new"}),
        ("hey jarvis, open a new tab please", {"action": "new"}),
        ("open brave and open a new tab", {"action": "new", "browser": "brave"}),
        ("open a new tab in my browser", {"action": "new"}),
        ("next tab", {"action": "next"}),
        ("go back to the previous tab", {"action": "previous"}),
        ("reopen the closed tab", {"action": "reopen"}),
        ("close this tab", {"action": "close"}),
        ("press tab", None),
        ("close all tabs", None),
        ("open youtube in a new tab", None),
        ("open a new tab in notepad", None),
        ("what is a new tab", None),
    ],
)
def test_what_you_say_about_tabs(said: str, args: dict[str, str] | None) -> None:
    expected = None if args is None else ("browser_tab", args)
    assert everyday_call(said, datetime(2026, 12, 28, 12)) == expected


async def test_your_words_open_a_tab_without_the_model(
    browser_app: Callable[..., Harness], desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch
) -> None:
    desktop.add("News - Brave", "brave")
    keys_change_the_title(desktop, monkeypatch, "New Tab - Brave")
    h = browser_app()  # no replies prepared: the model would fail the test
    result = await h.app.agent.run_turn("Open new tab in Brave")
    assert result.text == "Opened a new tab in Brave."
    assert h.audit()[0]["tool"] == "browser_tab"


def test_the_model_is_not_offered_switching_apps_for_a_tab(make_app: MakeApp) -> None:
    registry = make_app().app.agent.registry
    names = {tool.name for tool in select_tools("put a new tab there for me in brave", registry)}
    assert "browser_tab" in names
    assert not names & {"focus_app", "open_app"}
    keys = {tool.name for tool in select_tools("press the tab key in notepad", registry)}
    assert "press_keys" in keys
    sheet = {tool.name for tool in select_tools("add a new tab to my budget sheet", registry)}
    assert "add_sheet_row" in sheet


def test_brave_opens_without_asking_like_the_other_browsers() -> None:
    safety = load_settings(REPO / "config", include_local=False).safety
    assert {"Brave", "Google Chrome", "Microsoft Edge"} <= set(safety.app_allowlist)
    assert "Brave" not in safety.trusted_ui_apps  # typing and clicking on pages still asks
