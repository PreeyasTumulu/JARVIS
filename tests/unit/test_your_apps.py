"""App names heard right, switching to what is open, and the apps you allow (ADR-134 to 137)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from jarvis.config import SafetySettings, load_settings
from jarvis.llm.types import ToolCall
from jarvis.storage.db import Database
from jarvis.storage.repositories import Preferences
from jarvis.tools.apps.allowed import AllowedApps
from jarvis.tools.apps.index import AppEntry
from jarvis.tools.base import Risk, ToolContext
from jarvis.tools.policy import app_risk
from jarvis.tools.web import tabs
from jarvis.voice.heard import app_names
from tests.conftest import REPO, FakeChannel, FakeDesktop, Harness, MakeApp, fake_apps
from tests.unit.test_chat_ui import PAGE, UI, served, tab

SOUNDS = load_settings(REPO / "config", include_local=False).apps.sounds_like


async def call(h: Harness, tool: str, **args: Any) -> Any:
    ctx = ToolContext(h.app.settings, h.channel, h.app.services, "s", "t")
    return await h.app.agent.executor.run(ToolCall("c1", tool, json.dumps(args)), ctx)


# Heard right


@pytest.mark.parametrize(
    ("heard", "meant"),
    [
        ("Open cloud.", "Open Claude."),
        ("Jarvis, open cloud and start a session", "Jarvis, open Claude and start a session"),
        ("switch to Clod", "switch to Claude"),
        ("start a new session in cloud", "start a new session in Claude"),
        ("Open rave.", "Open Brave."),
        ("save it to the cloud", "save it to the cloud"),
        ("keep a copy in cloud storage", "keep a copy in cloud storage"),
        ("what is a cloud", "what is a cloud"),
        ("open cloudflare", "open cloudflare"),
        ("open iCloud", "open iCloud"),
    ],
)  # fmt: skip
def test_app_names_that_are_misheard(heard: str, meant: str) -> None:
    assert app_names(SOUNDS)(heard) == meant


async def test_open_cloud_opens_claude_and_never_icloud(
    make_app: MakeApp, launched: list[AppEntry]
) -> None:
    h = make_app(overrides={"safety": {"app_allowlist": ["Claude"]}})
    h.app.services.apps = fake_apps("iCloud", "Claude", sounds_like=SOUNDS)
    await h.app.agent.run_turn("open cloud")
    assert [entry.name for entry in launched] == ["Claude"]


async def test_the_name_of_a_window_finds_it_again() -> None:
    apps = fake_apps("Spotify", "Notepad", process_names={"Spotify": "Spotify"})
    assert await apps.window_name("Some Song - Some Band", "Spotify") == "Spotify"
    assert await apps.window_name("notes.txt - Notepad", "Notepad") == "Notepad"
    assert await apps.window_name("Zeta Viewer", "zeta") == "zeta"


# Switch, never a second copy


async def test_an_open_app_is_switched_to_without_asking(
    make_app: MakeApp, desktop: FakeDesktop, launched: list[AppEntry]
) -> None:
    window = desktop.add("Some Song - Some Band", "Spotify")
    h = make_app(channel=FakeChannel(confirm=False))
    result = await h.app.agent.run_turn("open spotify")
    assert result.text == "Switched to Spotify."
    assert desktop.foreground == window.hwnd
    assert launched == []
    assert h.channel.requests == []


async def test_a_new_window_is_a_start_and_asks_like_one(
    make_app: MakeApp, desktop: FakeDesktop, launched: list[AppEntry]
) -> None:
    desktop.add("Spotify", "Spotify")
    h = make_app()
    await h.app.agent.run_turn("open a new spotify window")
    assert [r.summary for r in h.channel.requests] == ["Open a new Spotify window"]
    assert len(launched) == 1


async def test_opening_it_later_is_rated_as_a_start(
    make_app: MakeApp, desktop: FakeDesktop
) -> None:
    desktop.add("Spotify", "Spotify")  # open now, perhaps not in an hour
    h = make_app()
    await call(h, "schedule_app", action="open", name="spotify", in_minutes=60)
    assert len(h.channel.requests) == 1


# A page in the browser that is open


@pytest.fixture
def two_browsers(make_app: MakeApp, monkeypatch: pytest.MonkeyPatch) -> Harness:
    monkeypatch.setattr(tabs, "default_browser", lambda: "msedge")
    h = make_app(overrides={"safety": {"app_allowlist": ["Brave", "Google Chrome"]}})
    names = h.app.settings.apps.process_names
    h.app.services.apps = fake_apps("Brave", "Google Chrome", process_names=names)
    return h


async def test_a_search_in_a_new_tab_goes_to_the_open_browser(
    two_browsers: Harness, desktop: FakeDesktop
) -> None:
    desktop.add("News - Brave", "brave")
    await two_browsers.app.agent.run_turn("open a new tab and search for flights to goa")
    assert two_browsers.llm.requests == []
    ((exe, url),) = desktop.pages
    assert exe == "brave"
    assert url == "https://www.google.com/search?q=flights+to+goa"
    assert desktop.urls == []  # not in the default browser


async def test_a_named_browser_is_used(two_browsers: Harness, desktop: FakeDesktop) -> None:
    await two_browsers.app.agent.run_turn("open github in chrome")
    assert desktop.pages == [("chrome", "https://github.com")]


def test_only_web_addresses_reach_a_browser(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.undo()  # the real open_in, with a program that is never started
    from jarvis.tools.base import ToolError

    monkeypatch.setattr(tabs, "find_program", lambda exe: tmp_path / "chrome.exe")
    started: list[Any] = []
    monkeypatch.setattr(tabs.subprocess, "Popen", lambda *a, **k: started.append(a))
    with pytest.raises(ToolError):
        tabs.open_in("chrome", "--load-extension=C:/evil")
    assert started == []


# The apps you allow


@pytest.fixture
def allowed() -> tuple[AllowedApps, SafetySettings, Preferences]:
    safety = SafetySettings(app_allowlist=["Notepad", "Brave"], trusted_ui_apps=["Notepad"])
    prefs = Preferences(Database(":memory:"))
    runs_as = {"WhatsApp": "WhatsApp.Root"}
    apps = fake_apps("Notepad", "Brave", "Spotify", "WhatsApp", process_names=runs_as)
    return AllowedApps(safety, prefs, apps), safety, prefs


async def test_a_switch_counts_at_once_and_after_a_restart(
    allowed: tuple[AllowedApps, SafetySettings, Preferences],
) -> None:
    apps, safety, prefs = allowed
    assert app_risk("Spotify", safety)[0] is Risk.CONFIRM
    assert await apps.switch("spotify", "open", True) == "Spotify"
    assert app_risk("Spotify", safety)[0] is Risk.SAFE
    await apps.switch("Brave", "open", False)  # what config allows can be switched off
    assert app_risk("Brave", safety)[0] is Risk.CONFIRM
    again = SafetySettings(app_allowlist=["Notepad", "Brave"], trusted_ui_apps=["Notepad"])
    AllowedApps(again, prefs, fake_apps("Notepad", "Brave", "Spotify"))
    assert sorted(again.app_allowlist) == ["Notepad", "Spotify"]
    assert again.trusted_ui_apps == ["Notepad"]


async def test_apps_that_always_ask_cannot_be_switched_on(
    allowed: tuple[AllowedApps, SafetySettings, Preferences],
) -> None:
    apps, safety, _ = allowed
    with pytest.raises(ValueError, match="always asks"):
        await apps.switch("WhatsApp", "control", True)
    assert "WhatsApp" not in safety.trusted_ui_apps
    row = next(r for r in await apps.listing() if r["name"] == "WhatsApp")
    assert row["locked"]
    assert row["control"] is False


async def test_only_apps_there_are(
    allowed: tuple[AllowedApps, SafetySettings, Preferences],
) -> None:
    apps, safety, _ = allowed
    before = list(safety.app_allowlist)
    with pytest.raises(ValueError, match="no app called"):
        await apps.switch("evil", "open", True)
    assert safety.app_allowlist == before


async def test_all_open_freely_and_back_to_config(
    allowed: tuple[AllowedApps, SafetySettings, Preferences],
) -> None:
    apps, safety, _ = allowed
    assert await apps.open_all() == 4
    assert all(r["open"] for r in await apps.listing())
    assert safety.trusted_ui_apps == ["Notepad"]  # opening is all it allows
    apps.reset()
    assert sorted(safety.app_allowlist) == ["Brave", "Notepad"]


def test_the_page_lists_and_switches(make_app: MakeApp) -> None:
    with served(make_app) as (client, h), tab(client, UI, PAGE) as ws:
        assert ws.receive_json()["type"] == "hello"
        ws.send_json({"type": "apps"})
        listed = ws.receive_json()
        assert listed["type"] == "apps"
        assert {"name": "Spotify", "open": False, "control": False, "locked": None} in listed[
            "apps"
        ]
        ws.send_json({"type": "app_allow", "name": "Spotify", "what": "open", "on": True})
        changed = ws.receive_json()
        assert changed["note"] == "Spotify opens without asking."
        assert app_risk("Spotify", h.app.settings.safety)[0] is Risk.SAFE
        for bad in ({"what": "everything"}, {"what": "open", "name": "nothing like it"}):
            ws.send_json({"type": "app_allow", "name": "Spotify", "on": True, **bad})
            assert ws.receive_json()["error"] is True


def test_the_model_has_no_way_to_allow_an_app(make_app: MakeApp) -> None:
    names = make_app().app.agent.registry.names()
    assert not [name for name in names if "allow" in name]
