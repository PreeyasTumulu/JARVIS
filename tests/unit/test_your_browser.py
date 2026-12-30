"""Sites open in your own browser, its tabs go by name, and the site you look at is searched with
its own search box (ADR-142, ADR-143, ADR-146)."""

from __future__ import annotations

import json
from typing import Any

import pytest

from jarvis.core.watching import search_here_call, tab_call
from jarvis.platform.web_page import Link, Tab, tab_title
from jarvis.platform.windows import WindowInfo
from jarvis.tools.apps.index import AppEntry
from jarvis.tools.base import ToolContext
from jarvis.tools.naming import containing, spoken_position
from jarvis.tools.web import tabs
from jarvis.tools.web.addresses import installed_site, site_shown
from tests.conftest import (
    FakeChannel,
    FakeDesktop,
    Harness,
    MakeApp,
    ToolCall,
    fake_apps,
    web_app,
)

CTRL, W, A, ENTER = 0x11, 0x57, 0x41, 0x0D
YOUTUBE = "https://www.youtube.com"


async def call(h: Harness, tool: str, **args: Any) -> Any:
    ctx = ToolContext(h.app.settings, h.channel, h.app.services, "s", "t")
    return await h.app.agent.executor.run(ToolCall("c1", tool, json.dumps(args)), ctx)


def with_sites(h: Harness) -> Harness:
    """A laptop like the user's: Chrome put YouTube and Gmail in the Start menu, Brave is the
    default browser."""
    cfg = h.app.settings.apps
    h.app.services.apps = fake_apps(
        "Brave",
        "Google Chrome",
        "Notepad",
        web_app("YouTube"),
        web_app("Gmail"),
        web_app("Docs"),
        web_app("Some Shop"),
        aliases=cfg.aliases,
        process_names=cfg.process_names,
    )
    return h


@pytest.fixture(autouse=True)
def brave(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tabs, "default_browser", lambda: "brave")


@pytest.fixture
def app(make_app: MakeApp) -> Harness:
    return with_sites(make_app())


@pytest.fixture
def three_tabs(desktop: FakeDesktop) -> WindowInfo:
    window = desktop.add("News - Brave", "brave")
    desktop.foreground = window.hwnd
    desktop.tabs[window.hwnd] = [
        Tab("News", True),
        Tab("Lofi beats - YouTube"),
        Tab("Inbox (3) - Gmail"),
    ]
    return window


def shown(desktop: FakeDesktop, window: WindowInfo) -> str:
    return next(tab.name for tab in desktop.tabs[window.hwnd] if tab.selected)


# A site that Chrome installed as an app


@pytest.mark.parametrize("said", ["open youtube", "Open YouTube.", "launch youtube"])
async def test_open_youtube_is_a_tab_in_your_default_browser(
    app: Harness, desktop: FakeDesktop, launched: list[AppEntry], said: str
) -> None:
    result = await app.app.agent.run_turn(said)
    assert desktop.urls == [YOUTUBE]  # what webbrowser.open gets: your default browser
    assert launched == []
    assert app.llm.requests == []
    assert "youtube" in result.text.casefold()


async def test_the_app_opens_when_you_say_app(
    app: Harness, desktop: FakeDesktop, launched: list[AppEntry]
) -> None:
    await app.app.agent.run_turn("open the youtube app")
    assert [entry.name for entry in launched] == ["YouTube"]
    assert desktop.urls == []


async def test_the_model_opening_the_app_gets_the_page_too(
    app: Harness, desktop: FakeDesktop, launched: list[AppEntry]
) -> None:
    outcome = await call(app, "open_app", name="YouTube")
    assert outcome.result.ok, outcome.result.error
    assert desktop.urls == [YOUTUBE]
    assert launched == []


async def test_a_site_jarvis_does_not_know_still_opens_as_its_app(
    app: Harness, desktop: FakeDesktop, launched: list[AppEntry]
) -> None:
    await call(app, "open_app", name="Some Shop")
    assert [entry.name for entry in launched] == ["Some Shop"]


async def test_close_never_takes_the_whole_browser_for_one_tab(
    app: Harness, desktop: FakeDesktop
) -> None:
    desktop.add("Lofi beats - YouTube - Brave", "brave")
    outcome = await call(app, "close_app", name="YouTube")
    assert not outcome.result.ok
    assert desktop.closed == []


def test_only_an_app_called_docs_is_google_docs() -> None:
    assert installed_site("Docs") == "https://docs.google.com"
    assert installed_site("YouTube") == YOUTUBE
    assert installed_site("Some Shop") is None


@pytest.mark.parametrize(
    ("title", "site"),
    [
        ("YouTube - Brave", "youtube"),
        ("(3) lofi beats - YouTube - Brave", "youtube"),
        ("Wikipedia, the free encyclopedia - Google Chrome", None),
        ("Rain - Wikipedia - Google Chrome", "wikipedia"),
        ("Inbox (3) - someone@example.com - Gmail - Brave", "gmail"),
        ("YouTube is down - News - Brave", None),
        ("New Tab - Brave", None),
    ],
)
def test_the_site_in_a_title(title: str, site: str | None) -> None:
    assert site_shown(title) == site


# Names and places


def test_places_as_people_say_them() -> None:
    said = ["first", "the 2nd", "number three", "4", "last", "youtube", "0"]
    assert [spoken_position(s) for s in said] == [1, 2, 3, 4, -1, None, None]


def test_part_of_a_name_finds_everything_that_has_it() -> None:
    names = ["Lofi beats to study to", "Lo-fi rain", "News"]
    assert containing("lofi beats", names, str) == names[:1]
    assert (
        containing("lofi", names, str) == names[:2] or containing("lofi", names, str) == names[:1]
    )
    assert containing("weather", names, str) == []


def test_what_the_browser_adds_to_a_tab_is_left_out() -> None:
    assert tab_title("Lofi - YouTube - Audio playing - Memory usage - 56 MB") == "Lofi - YouTube"
    assert tab_title("News") == "News"


# Tabs by name


async def test_a_tab_by_part_of_its_name(
    app: Harness, three_tabs: WindowInfo, desktop: FakeDesktop
) -> None:
    result = await app.app.agent.run_turn("go to the gmail tab")
    assert shown(desktop, three_tabs) == "Inbox (3) - Gmail"
    assert result.text == "Here is the gmail tab."
    assert app.llm.requests == []


async def test_go_to_youtube_is_the_tab_that_is_open(
    app: Harness, three_tabs: WindowInfo, desktop: FakeDesktop
) -> None:
    await app.app.agent.run_turn("go to youtube")
    assert shown(desktop, three_tabs) == "Lofi beats - YouTube"
    assert desktop.urls == []


async def test_a_site_with_no_tab_is_opened(
    app: Harness, three_tabs: WindowInfo, desktop: FakeDesktop
) -> None:
    outcome = await call(app, "browser_tab", action="switch", tab="wikipedia")
    assert [url.split("/")[2] for url in desktop.urls] == ["en.wikipedia.org"]
    assert "was not open, so I opened it" in outcome.result.speech
    outcome = await call(app, "browser_tab", action="switch", tab="my thesis")
    assert outcome.result.error == "I can't find the my thesis tab."


async def test_a_tab_by_its_place(
    app: Harness, three_tabs: WindowInfo, desktop: FakeDesktop
) -> None:
    await call(app, "browser_tab", action="switch", tab="2")
    assert shown(desktop, three_tabs) == "Lofi beats - YouTube"
    await call(app, "browser_tab", action="switch", tab="last")
    assert shown(desktop, three_tabs) == "Inbox (3) - Gmail"
    outcome = await call(app, "browser_tab", action="switch", tab="7")
    assert outcome.result.error == "I can't find tab 7."


async def test_said_again_it_goes_to_the_next_match(app: Harness, desktop: FakeDesktop) -> None:
    window = desktop.add("One - YouTube - Brave", "brave")
    desktop.foreground = window.hwnd
    desktop.tabs[window.hwnd] = [Tab("One - YouTube", True), Tab("News"), Tab("Two - YouTube")]
    await call(app, "browser_tab", action="switch", tab="youtube")
    assert shown(desktop, window) == "Two - YouTube"
    await call(app, "browser_tab", action="switch", tab="youtube")
    assert shown(desktop, window) == "One - YouTube"


async def test_the_title_of_a_tab_is_never_in_an_answer(
    app: Harness, three_tabs: WindowInfo
) -> None:
    outcome = await call(app, "browser_tab", action="switch", tab="lofi")
    assert "beats" not in json.dumps(outcome.result.data) + outcome.result.speech


async def test_closing_a_tab_by_name_asks_and_closes_that_one(
    app: Harness, three_tabs: WindowInfo, desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch
) -> None:
    closed: list[str] = []

    def press(mods: Any, vk: int) -> None:
        desktop.keys.append((tuple(mods), vk))
        closed.append(shown(desktop, three_tabs))
        desktop.retitle(three_tabs.hwnd, "News - Brave")

    monkeypatch.setattr("jarvis.platform.sendinput.press_combo", press)
    outcome = await call(app, "browser_tab", action="close", tab="gmail")
    assert [r.summary for r in app.channel.requests] == ["Close the gmail tab in Brave"]
    assert desktop.keys == [((CTRL,), W)]
    assert closed == ["Inbox (3) - Gmail"]
    assert outcome.result.speech == "Closed the tab in Brave."


async def test_a_no_closes_nothing(
    make_app: MakeApp, three_tabs: WindowInfo, desktop: FakeDesktop
) -> None:
    h = with_sites(make_app(channel=FakeChannel(confirm=False)))
    await call(h, "browser_tab", action="close", tab="gmail")
    assert desktop.keys == []
    assert shown(desktop, three_tabs) == "News"


async def test_two_matches_close_only_the_one_you_look_at(
    app: Harness, desktop: FakeDesktop
) -> None:
    window = desktop.add("News - Brave", "brave")
    desktop.foreground = window.hwnd
    row = [Tab("News", True), Tab("One - YouTube"), Tab("Two - YouTube")]
    desktop.tabs[window.hwnd] = row
    outcome = await call(app, "browser_tab", action="close", tab="youtube")
    assert outcome.result.error.startswith("2 tabs match youtube.")
    assert desktop.keys == []
    desktop.tabs[window.hwnd] = [Tab("News"), Tab("One - YouTube", True), Tab("Two - YouTube")]
    await call(app, "browser_tab", action="close", tab="youtube")
    assert desktop.keys == [((CTRL,), W)]


@pytest.mark.parametrize(
    ("said", "in_browser", "expected"),
    [
        ("go to the youtube tab", False, {"action": "switch", "tab": "youtube"}),
        ("switch to my gmail tab in brave", False,
         {"action": "switch", "tab": "gmail", "browser": "brave"}),
        ("close the youtube tab", False, {"action": "close", "tab": "youtube"}),
        ("go to the last tab", True, {"action": "switch", "tab": "last"}),
        ("go to tab 3", True, {"action": "switch", "tab": "3"}),
        ("show me the flight prices tab", True, {"action": "switch", "tab": "flight prices"}),
        ("go to the home tab", False, None),  # Word has one too
        ("open a new tab", True, None),
        ("go to the next tab", True, None),
        ("close this tab", True, None),
        ("close all tabs", True, None),
        ("reopen the closed tab", True, None),
        ("open youtube in a new tab", True, None),
        ("open brave and open a new tab", True, None),
        ("go to chrome and open a new tab", True, None),
    ],
)  # fmt: skip
def test_what_you_say_about_a_tab(
    said: str, in_browser: bool, expected: dict[str, str] | None
) -> None:
    wanted = None if expected is None else ("browser_tab", expected)
    assert tab_call(said, browser=in_browser) == wanted


def test_a_new_tab_with_a_site() -> None:
    assert tab_call("open a new youtube tab", browser=False) == ("open_url", {"url": YOUTUBE})
    assert tab_call("open a gmail tab in brave", browser=False) == (
        "open_url",
        {"url": "https://mail.google.com", "browser": "brave"},
    )


# The search box of the site in front


@pytest.fixture
def site(desktop: FakeDesktop) -> WindowInfo:
    window = desktop.add("YouTube - Brave", "brave")
    desktop.foreground = window.hwnd
    desktop.addresses[window.hwnd] = YOUTUBE + "/"
    desktop.search_boxes.add(window.hwnd)
    return window


async def test_search_for_uses_the_box_of_the_page(
    app: Harness, site: WindowInfo, desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch
) -> None:
    def press(mods: Any, vk: int) -> None:
        desktop.keys.append((tuple(mods), vk))
        if vk == ENTER:
            desktop.addresses[site.hwnd] = YOUTUBE + "/results?search_query=lofi+beats"

    monkeypatch.setattr("jarvis.platform.sendinput.press_combo", press)
    result = await app.app.agent.run_turn("search for lofi beats")
    assert app.llm.requests == []
    assert desktop.typed == ["lofi beats"]
    assert desktop.keys == [((CTRL,), A), ((), ENTER)]
    assert desktop.urls == []  # the same tab
    assert result.text == "Here is lofi beats on YouTube."


async def test_the_old_videos_are_gone_when_the_search_is_done(
    app: Harness, site: WindowInfo, desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch
) -> None:
    """YouTube shows them for a while under the new address, and "play the first video" said then
    would play one of them (2.4 s on GitHub's machine)."""

    def shown(*ids: str) -> list[Link]:
        return [Link(f"{v} 4 minutes", f"{YOUTUBE}/watch?v={v}", "video-title") for v in ids]

    old, new = shown("oldoldold01", "oldoldold02"), shown("newnewnew01", "oldoldold01")
    afterwards = [old, [], old, new, new]

    def page_links(hwnd: int) -> list[Link]:
        return afterwards.pop(0) if "jazz" in desktop.addresses[hwnd] else old

    def press(mods: Any, vk: int) -> None:
        if vk == ENTER:
            desktop.addresses[site.hwnd] = YOUTUBE + "/results?search_query=jazz"

    monkeypatch.setattr("jarvis.platform.sendinput.press_combo", press)
    monkeypatch.setattr("jarvis.platform.web_page.links", page_links)
    outcome = await call(app, "search_here", query="jazz")
    assert outcome.result.speech == "Here is jazz on YouTube."
    assert afterwards == [new]  # it waited for the new list, and no longer


async def test_a_page_that_does_not_change_is_not_called_done(
    app: Harness, site: WindowInfo
) -> None:
    outcome = await call(app, "search_here", query="lofi")
    assert outcome.result.data["checked"] is False
    assert "the page has not changed" in outcome.result.speech


async def test_without_a_box_a_known_site_opens_its_results(
    app: Harness, site: WindowInfo, desktop: FakeDesktop
) -> None:
    desktop.search_boxes.clear()
    await call(app, "search_here", query="lofi")
    assert desktop.typed == []
    assert desktop.urls == [YOUTUBE + "/results?search_query=lofi"]
    desktop.retitle(site.hwnd, "My blog - Brave")
    outcome = await call(app, "search_here", query="lofi")
    assert outcome.result.error == "I can't find a search box on this page."


async def test_nothing_is_typed_into_another_window(
    app: Harness, site: WindowInfo, desktop: FakeDesktop
) -> None:
    desktop.steal_focus_after = 1  # another window takes over once the words are typed
    outcome = await call(app, "search_here", query="lofi")
    assert not outcome.result.ok
    assert ((), ENTER) not in desktop.keys


async def test_a_search_needs_a_website_in_front(app: Harness, desktop: FakeDesktop) -> None:
    desktop.add("Notes - Notepad", "notepad")
    outcome = await call(app, "search_here", query="lofi")
    assert (
        outcome.result.error == "You are not looking at a website. Name one, for example YouTube."
    )


@pytest.mark.parametrize(
    ("said", "site", "query"),
    [
        ("search for lofi beats", "youtube", "lofi beats"),
        ("Search lofi beats.", "youtube", "lofi beats"),
        ("look for red shoes", "amazon", "red shoes"),
        ("search for lofi beats", None, None),  # the web, as before
        ("search for lofi beats", "gmail", None),  # your mail, as before
        ("search this site for red shoes", None, "red shoes"),
        ("search for red shoes on this website", None, "red shoes"),
        ("find the word price on this page", "amazon", None),
        ("type red shoes in the search box", None, "red shoes"),
        ("search google for lofi", "youtube", None),
        ("search the web for lofi", "youtube", None),
        ("search my files for lofi", "youtube", None),
        ("search wikipedia for rain", "youtube", None),
        ("what is lofi", "youtube", None),
        ("search amazon.in for earbuds in your browser", "youtube", None),
        ("search jira for login bug", "youtube", None),
        ("search my downloads for the invoice", "youtube", None),
        ("search for pizza near me in a new tab", "youtube", None),
        ("search for it", "youtube", None),
        ('Search for the file "Budget.xlsx".', "youtube", None),
        ("Search for and open my Word document", "youtube", None),
        ('Search for "happy music".', "youtube", "happy music"),
        ("search amazon", "youtube", None),
    ],
)
def test_what_you_say_to_search_a_site(said: str, site: str | None, query: str | None) -> None:
    expected = None if query is None else ("search_here", {"query": query})
    assert search_here_call(said, site) == expected
