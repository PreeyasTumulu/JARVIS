"""What you mean, scored against tests/fixtures/meant.yaml (ADR-151): every sentence that a rule has
to understand, with the window in front and what came before."""

from __future__ import annotations

from typing import Any

import pytest

from jarvis.core.pipeline import Routed, RouteRequest, route
from jarvis.tools.base import ToolContext
from jarvis.tools.web import tabs
from jarvis.voice.phrases import is_stop_command
from tests.conftest import FakeDesktop, MakeApp, fake_apps
from tests.meant import WINDOWS, Said, as_args, load, note

LIST = load("meant")
LATER = load("meant_new", "meant_unseen")  # written after the rules
STAGES = ["exact_phrase", "arithmetic", "follow_up", "template", "agent"]
APPS = (
    "Notepad", "Visual Studio Code", "Spotify", "Calculator", "Google Chrome", "Brave", "Word",
    "Settings",
)  # fmt: skip


async def routed(said: Said, make_app: MakeApp, desktop: FakeDesktop) -> tuple[Routed | None, Any]:
    h = make_app()
    cfg, services = h.app.settings.apps, h.app.services
    services.apps = fake_apps(
        *APPS,
        aliases=cfg.aliases,
        process_names=cfg.process_names,
        sounds_like=cfg.sounds_like,
    )
    services.contacts.add("Amma", "+910000000001", ["mom"])
    services.contacts.add("Ravi Kumar", "+910000000002", ["ravi"])
    services.reminders.clock = lambda: 1798540000.0  # 29 December 2026, 15:56 in Hyderabad
    for fact in said.standing:
        services.memory.add(fact, "standing")
    if said.front:
        desktop.foreground = desktop.add(*WINDOWS[said.front]).hwnd
    if said.before:
        note(h.app.agent.moment, said.before)
    request = RouteRequest(said.text, h.app.registry, services, moment=h.app.agent.moment)
    return (await route(request, STAGES, 5000))[0], h


async def understood(said: Said, found: Routed | None, h: Any) -> bool:
    if said.wanted == "stop":
        return is_stop_command(said.text)
    if found is None:
        return False
    if said.wanted == "ask":
        return found.meant is not None and bool(found.meant.question)
    calls = found.meant.calls if found.meant else ((found.name, as_args(found.arguments)),)
    if said.standing and calls[0][0] in ("open_url", "search_site"):  # they fill in the browser
        ctx = ToolContext(
            settings=h.app.settings,
            channel=h.channel,
            services=h.app.services,
            session_id="s",
            turn_id="t",
        )
        calls = tuple([(name, await prepared(h, ctx, name, args)) for name, args in calls])
    wanted = said.calls
    return len(calls) == len(wanted) and all(
        want.fits(*call) for want, call in zip(wanted, calls, strict=True)
    )


async def prepared(h: Any, ctx: ToolContext, name: str, args: dict[str, Any]) -> dict[str, Any]:
    tool = h.app.registry.get(name)
    return dict((await tool.prepare(ctx, tool.validate(args))).args)


@pytest.fixture(autouse=True)
def brave_is_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tabs, "default_browser", lambda: "brave")


RULES = [said for said in LIST if not said.tools]


@pytest.mark.parametrize("said", RULES, ids=lambda said: said.name)
async def test_a_rule_knows_what_you_mean(
    said: Said, make_app: MakeApp, desktop: FakeDesktop
) -> None:
    found, h = await routed(said, make_app, desktop)
    shown = None if found is None else (found.name, found.arguments, found.meant)
    assert await understood(said, found, h), f"wanted {said.wanted}, got {shown}"


@pytest.mark.parametrize("said", [said for said in LIST if said.tools], ids=lambda said: said.name)
async def test_what_needs_a_model_goes_to_it(
    said: Said, make_app: MakeApp, desktop: FakeDesktop
) -> None:
    """No rule may take these for something else. The right tool is among those offered, unless a
    later step of the plan is what makes it possible."""
    found, _ = await routed(said, make_app, desktop)
    if found is not None:
        assert found.name in said.tools or (found.meant is not None and found.meant.request), (
            f"{found.name} {found.arguments}, wanted {said.wanted}"
        )


async def test_what_was_written_later(make_app: MakeApp, desktop: FakeDesktop) -> None:
    """Most of it a rule knows. The rest goes to the model or is asked about, and nothing is done
    that was not meant."""
    right, wrong = 0, []
    expected = [said for said in LATER if not said.tools]
    for said in LATER:
        desktop.windows.clear()
        desktop.foreground = 0
        found, h = await routed(said, make_app, desktop)
        passed_on = found is None or (found.meant is not None and not found.meant.calls)
        if said.tools:
            fits = passed_on or (found is not None and found.name in said.tools)
        else:
            fits = await understood(said, found, h)
            right += fits
        if not fits and not passed_on:
            wrong.append((said.name, said.wanted, found))
    assert wrong == []
    assert right >= 0.9 * len(expected), f"{right} of {len(expected)}"
