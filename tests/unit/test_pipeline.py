"""The router pipeline (ADR-083): each stage, the order, and the time limit."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import pytest

from jarvis.core import pipeline
from jarvis.core.pipeline import RouteRequest, route
from jarvis.platform.windows import WindowInfo
from jarvis.tools.apps.index import AppEntry, AppIndex
from tests.conftest import FakeDesktop, Harness, MakeApp

STAGES = ["exact_phrase", "arithmetic", "template", "agent"]


async def routed(h: Harness, text: str, stages: list[str] = STAGES) -> Any:
    found, _ = await route(RouteRequest(text, h.app.registry, h.app.services), stages, 1000)
    return None if found is None else (found.stage, found.name, json.loads(found.arguments))


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        ("pause the music", ("exact_phrase", "media_control", {"action": "pause"})),
        ("what's 12 times 7", ("arithmetic", "calculate", {"expression": "12 * 7"})),
        ("open notepad", ("template", "open_app", {"name": "Notepad"})),
        ("Jarvis, open the calculator app", ("template", "open_app", {"name": "Calculator"})),
        ("set the volume to 30", ("template", "set_volume", {"level": 30})),
        ("volume 30 percent", ("template", "set_volume", {"level": 30})),
        ("mute", ("template", "set_volume", {"mute": True})),
        ("note that the bin goes out", ("template", "take_note", {"text": "the bin goes out"})),
        ("jot down buy milk", ("template", "take_note", {"text": "buy milk"})),
        ("make a note: call the bank", ("template", "take_note", {"text": "call the bank"})),
        ("open youtube", ("template", "open_url", {"url": "https://www.youtube.com"})),
        (
            "Hey, can you open Notepad for me, please?",
            ("template", "open_app", {"name": "Notepad"}),
        ),
        (
            "could you please pause the music",
            ("exact_phrase", "media_control", {"action": "pause"}),
        ),
        ("close the calculator", ("template", "close_app", {"name": "Calculator"})),
        ("switch to notepad", ("template", "focus_app", {"name": "Notepad"})),
        (
            "put notepad on the left half",
            ("template", "arrange_window", {"app": "Notepad", "place": "left"}),
        ),
    ],
)
async def test_stages_handle_their_commands(make_app: MakeApp, said: str, expected: Any) -> None:
    assert await routed(make_app(), said) == expected


@pytest.mark.parametrize(
    "said",
    [
        "open my report",
        "volume 300",
        "message mom that I'm late",
        "hi there stranger",
        "add a note to call mom",
        "add a note to the meeting invite",
        "close the deal with ravi",
        "switch to the second tab",
    ],
)
async def test_everything_else_goes_to_the_model(make_app: MakeApp, said: str) -> None:
    assert await routed(make_app(), said) is None


async def test_a_stage_left_out_of_the_pipeline_does_not_run(make_app: MakeApp) -> None:
    assert await routed(make_app(), "open notepad", ["exact_phrase", "agent"]) is None


async def test_a_slow_stage_is_skipped(make_app: MakeApp, monkeypatch: pytest.MonkeyPatch) -> None:
    async def slow(request: RouteRequest) -> tuple[str, str]:
        await asyncio.sleep(5)
        return "calculate", "{}"

    monkeypatch.setitem(pipeline.STAGES, "template", slow)
    h = make_app()
    found, times = await route(
        RouteRequest("open notepad", h.app.registry, h.app.services), STAGES, 50
    )
    assert found is None
    assert times["template"] < 1000


async def test_a_match_for_a_missing_tool_is_ignored(make_app: MakeApp) -> None:
    from jarvis.tools.registry import Registry

    h = make_app()
    request = RouteRequest("what's 12 times 7", Registry(), h.app.services)  # no tools at all
    found, _ = await route(request, STAGES, 1000)
    assert found is None


async def test_the_first_look_at_the_start_menu_holds_nothing_up(
    make_app: MakeApp, desktop: FakeDesktop
) -> None:
    """On a new PC the first scan takes seconds, more than a stage may (ADR-141)."""
    scans = 0

    def slow_scan() -> list[AppEntry]:
        nonlocal scans
        scans += 1
        time.sleep(0.3)
        return [AppEntry(name="Notepad", target="App.Notepad", kind="appsfolder")]

    h = make_app()
    h.app.services.apps = AppIndex(sources=[slow_scan])
    desktop.windows = [WindowInfo(5, "notes.txt - Notepad", 50, "notepad", "Notepad")]

    async def said(text: str) -> str | None:
        found, _ = await route(RouteRequest(text, h.app.registry, h.app.services), STAGES, 50)
        return None if found is None else found.name

    assert await said("what time is it?") == "tell_time"  # needs no app list
    assert scans == 0
    assert await said("scroll down") is None  # needs it, and it is not there yet
    await asyncio.sleep(0.5)
    assert await said("scroll down") == "scroll"
    assert scans == 1  # the first scan was kept
