"""Modes: one phrase that sets several things at once, such as "start study mode" (ADR-112).

A mode is a table in the config: apps to open and close, volume, brightness, theme, a focus
session, staying awake. Starting one runs the ordinary tools one after another through the
executor, so each step meets the policy gate by itself: closing an app that is not in
`safe_to_close` still asks. Ending it puts volume, brightness, and theme back as they were.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from typing import Any

from rapidfuzz import fuzz

from jarvis.config import ModeSettings
from jarvis.core.steps import tell
from jarvis.llm.types import ToolCall
from jarvis.tools.base import Risk, Sensitivity, ToolContext, ToolError, ToolResult
from jarvis.tools.registry import tool

MATCH = 82


@dataclass
class ActiveMode:
    name: str
    before: dict[str, Any] = field(default_factory=dict)  # volume, brightness, dark
    focus: bool = False
    awake: bool = False


@dataclass
class Modes:
    """The mode that is on. In memory: after a restart there is nothing left to put back."""

    active: ActiveMode | None = None


def spoken(name: str) -> str:
    return name.replace("_", " ").replace("-", " ")


def find_mode(said: str, modes: dict[str, ModeSettings]) -> str:
    """The mode someone means by name or by one of its other names."""
    if not modes:
        raise ToolError("No modes are set up. Add one under [modes] in config/local.toml.")
    wanted = said.casefold().removesuffix(" mode").strip()
    best, best_score = "", 0.0
    for name, mode in modes.items():
        for label in (spoken(name), *mode.names):
            clean = label.casefold().removesuffix(" mode").strip()
            score = 100.0 if clean == wanted else fuzz.ratio(clean, wanted)
            if score > best_score:
                best, best_score = name, score
    if best_score < MATCH:
        known = ", ".join(spoken(name) for name in modes)
        raise ToolError(f"There is no mode called '{said}'. The modes are: {known}.")
    return best


async def _run(ctx: ToolContext, tool_name: str, /, **args: Any) -> tuple[ToolResult, str]:
    run = ctx.services.run_call
    if run is None:
        raise ToolError("Modes are not available here.")
    outcome = await run(ToolCall(f"mode_{uuid.uuid4().hex[:8]}", tool_name, json.dumps(args)), ctx)
    return outcome.result, str(outcome.decision)


def _steps(mode: ModeSettings) -> list[str]:
    """What starting it will do, in the order it is done."""
    return [
        *(f"Close {app}" for app in mode.close),
        *(f"Open {app}" for app in mode.open),
        *(f"Open {url}" for url in mode.urls),
        *([f"Set the volume to {mode.volume}"] if mode.volume is not None else []),
        *([f"Set the brightness to {mode.brightness}"] if mode.brightness is not None else []),
        *([f"Turn on the {mode.theme} theme"] if mode.theme else []),
        *(["Keep the PC awake"] if mode.keep_awake else []),
        *([f"Focus for {mode.focus_minutes} minutes"] if mode.focus_minutes else []),
    ]


def _problem(what: str, result: ToolResult, decision: str) -> str:
    if decision in ("denied", "timeout"):
        return f"left out: {what}"
    return f"{what} failed: {result.error}"


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, timeout_s=300)
async def start_mode(ctx: ToolContext, name: str) -> ToolResult:
    """Start one of the user's modes, for example "start study mode": it opens and closes apps
    and sets volume, brightness, theme, and a focus session as they set it up.

    Args:
        name: The mode as the user said it, for example "study".
    """
    key = find_mode(name, ctx.settings.modes)
    mode = ctx.settings.modes[key]
    keeper = ctx.services.modes
    if keeper.active is not None:
        if keeper.active.name == key:
            return ToolResult.success(speech=f"{spoken(key).capitalize()} mode is already on.")
        await _undo(ctx, keeper.active)
    active = ActiveMode(key)
    keeper.active = active
    problems: list[str] = []
    done: list[str] = []
    to_do = _steps(mode)

    async def step(what: str, tool_name: str, /, **args: Any) -> bool:
        await tell(ctx, [*done, *to_do], len(done))
        result, decision = await _run(ctx, tool_name, **args)
        now = to_do.pop(0)
        if result.ok:
            done.append(now)
        else:
            problems.append(_problem(what, result, decision))
        return result.ok

    for app in mode.close:
        await step(f"closing {app}", "close_app", name=app)
    for app in mode.open:
        await step(f"opening {app}", "open_app", name=app)
    for url in mode.urls:
        await step(f"opening {url}", "open_url", url=url)
    if mode.volume is not None:
        now, _ = await _run(ctx, "set_volume")
        if await step("the volume", "set_volume", level=mode.volume) and now.ok:
            active.before["volume"] = now.data["level"]
    if mode.brightness is not None:
        now, _ = await _run(ctx, "set_brightness")
        if await step("the brightness", "set_brightness", level=mode.brightness) and now.ok:
            active.before["brightness"] = now.data["level"]
    if mode.theme:
        from jarvis.platform import pc

        was_dark = pc.dark_mode()
        if was_dark == (mode.theme == "dark"):
            to_do.pop(0)
        elif await step("the theme", "set_theme", mode=mode.theme):
            active.before["dark"] = was_dark
    if mode.keep_awake:
        active.awake = await step("staying awake", "keep_awake")
    if mode.focus_minutes:
        active.focus = await step("the focus session", "focus_start", minutes=mode.focus_minutes)
    speech = f"{spoken(key).capitalize()} mode is on."
    if problems:
        speech += " But " + "; ".join(problems) + "."
    await tell(ctx, [] if problems else done, len(done))
    return ToolResult.success(data={"mode": key, "problems": problems}, speech=speech)


async def _undo(ctx: ToolContext, active: ActiveMode) -> None:
    before = active.before
    if "volume" in before:
        await _run(ctx, "set_volume", level=before["volume"])
    if "brightness" in before:
        await _run(ctx, "set_brightness", level=before["brightness"])
    if "dark" in before:
        await _run(ctx, "set_theme", mode="dark" if before["dark"] else "light")
    if active.awake:
        await _run(ctx, "keep_awake", stop=True)
    if active.focus:
        await _run(ctx, "focus_end")
    ctx.services.modes.active = None


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, timeout_s=60)
async def end_mode(ctx: ToolContext) -> ToolResult:
    """End the mode that is on, for "I'm done studying" or "exit this mode": volume, brightness,
    and theme go back to how they were. Apps stay open."""
    active = ctx.services.modes.active
    if active is None:
        return ToolResult.success(speech="No mode is on.")
    await _undo(ctx, active)
    return ToolResult.success(
        data={"mode": active.name}, speech=f"{spoken(active.name).capitalize()} mode is off."
    )
