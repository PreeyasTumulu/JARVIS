"""Show me how: the orb points, and you press (ADR-180).

The same plan as for operate_app, carried out by your hands. Jarvis sends the orb to the control of
the next step, writes the step in the notch, and waits. When the window shows that it has happened,
or you clicked there, it goes on. Nothing in this module clicks, types, or presses a key, so there
is nothing to ask first, and the next time you can do it without Jarvis.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from jarvis.core.steps import tell
from jarvis.platform import takeover, uia
from jarvis.platform.com import run_com
from jarvis.tools.base import Prepared, Risk, Sensitivity, ToolContext, ToolError, ToolResult
from jarvis.tools.registry import tool
from jarvis.tools.ui import guard
from jarvis.tools.ui.operate import (
    CLICKS,
    MAX_TASK_CHARS,
    Plan,
    Session,
    Step,
    describe,
    look,
    make_plan,
    name_there,
    next_step,
    say_step,
)
from jarvis.tools.ui.tools import (
    bring_forward,
    find_target,
    live_window,
    match_control,
    middle,
    read_content,
    read_controls,
)

log = logging.getLogger(__name__)

CHECK_S = 0.4
POINT_AGAIN_S = 1.2  # the orb flies home when nobody needs it, and its ring says "here"
SETTLE_S = 0.5  # a menu needs a moment to open
WAITS_S = 90.0  # for one step
POINTS_S = 6.0  # at a single thing
MAX_STEPS = 12
NEAR_PX = 12

Area = tuple[int, int, int, int]


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, untrusted=True, timeout_s=1200)
async def show_me_how(
    ctx: ToolContext, app: str, task: str, only_point: bool = False
) -> ToolResult:
    """Teach the user to do something in an app themselves: points at what to press, step by step,
    and presses nothing. For "show me how to make this bold" and "where is the Save button".

    Args:
        app: The app, as the user said it, or "front" if none was named.
        task: What the user wants to learn, in their words, or the name of the thing to find.
        only_point: True to point at one thing that is called `task`.
    """
    if ctx.services.pointer is None:
        raise ToolError("I point with the notch, and it is turned off.")
    window = await live_window(ctx, app, start=True)
    await bring_forward(window, app)
    if only_point:
        return await _point_at(ctx, app, task)
    session = Session(app=app, task=task, exe=window.exe)
    await tell(ctx, ["Work out the steps"], 0)
    plan = await make_plan(ctx, session, await look(ctx, app))
    lost = 0
    while len(session.shown) < MAX_STEPS:
        step = plan.steps.popleft() if plan.steps else None
        if step is None and plan.whole:
            break
        if step is None:
            step = await next_step(ctx, session, await look(ctx, app))
        if step is None or step.do == "stuck":
            raise ToolError(f"I don't know how to do that in {app}.")
        if step.do in ("done", "wait", "ask"):
            break
        area, missing = await _where(ctx, app, step)
        if missing:
            lost += 1
            if lost > 2:
                raise ToolError(f"I can't find {step.name} in {app}.")
            session.done.append(f"wanted to click '{step.name}', but it is not there")
            plan = Plan()  # look at the window, then decide
            continue
        session.shown.append(say_step(step))
        ahead = [say_step(later) for later in plan.steps]
        await tell(ctx, [*session.shown, *ahead], len(session.shown) - 1)
        if not await _until_done(ctx, app, step, area):
            await tell(ctx, [], 0)
            return ToolResult.success(
                data={"app": app, "steps": session.shown, "finished": False},
                speech="I'll leave it there. Ask me again whenever you like.",
            )
        session.done.append(f"the user {describe(step)}")
    if not session.shown:
        raise ToolError(f"I don't know how to do that in {app}.")
    await tell(ctx, session.shown, len(session.shown))
    return ToolResult.success(
        data={"app": app, "steps": session.shown, "finished": True},
        speech="That's all there is to it.",
    )


async def _point_at(ctx: ToolContext, app: str, name: str) -> ToolResult:
    area, missing = await _where(ctx, app, Step(do="click", target=name))
    if missing or area is None:
        raise ToolError(f"I can't see {name} in {app}.")
    ends = time.monotonic() + POINTS_S
    while time.monotonic() < ends:
        await _show(ctx, area)
        await asyncio.sleep(POINT_AGAIN_S)
    return ToolResult.success(data={"app": app, "shown": name}, speech="It's right there.")


async def _where(ctx: ToolContext, app: str, step: Step) -> tuple[Area | None, bool]:
    """(where on the screen this step is done, whether it should be there and is not). Keys and
    typing where the cursor is have no place."""
    wanted = step.field if step.do == "type" else step.target
    if not wanted:
        return None, False
    window = await live_window(ctx, app)
    there, _ = await name_there(ctx, app, step.name if step.target else wanted)
    if there is None:
        return None, step.do != "type"
    control = match_control(await read_controls(ctx, window), there, app)
    return await run_com(uia.control_area, window.hwnd, control), False


async def _show(ctx: ToolContext, area: Area | None) -> None:
    pointer = ctx.services.pointer
    if pointer is not None and area is not None:
        await pointer.point(*middle(area))
        pointer.tap()


async def _shows(ctx: ToolContext, app: str) -> tuple[int, str]:
    """What the window says now. Its picture would not do: the orb is in it."""
    window = await live_window(ctx, app)
    content = await read_content(ctx, window)
    states = [f"{c.kind} {c.name} {c.state}" for c in content.controls]
    return window.hwnd, "\n".join([window.title, *content.lines, *states])


async def _until_done(ctx: ToolContext, app: str, step: Step, area: Area | None) -> bool:
    """Wait for your hand. False when nothing happened for a long time."""
    before = await _shows(ctx, app)
    yours = takeover.Takeover()
    ends, again = time.monotonic() + WAITS_S, 0.0
    while time.monotonic() < ends:
        if time.monotonic() >= again:
            await _show(ctx, area)
            again = time.monotonic() + POINT_AGAIN_S
        await asyncio.sleep(CHECK_S)
        now = await _shows(ctx, app)
        if step.do == "type":  # letter by letter: wait for all of it
            if _plain(step.text) in _plain(now[1]) and now != before:
                return True
            continue
        if now != before or (step.do in CLICKS and area and yours.taken() and _inside(area)):
            await asyncio.sleep(SETTLE_S)
            return True
    return False


def _inside(area: Area) -> bool:
    x, y = takeover.pointer_position()
    across = area[0] - NEAR_PX <= x <= area[2] + NEAR_PX
    return across and area[1] - NEAR_PX <= y <= area[3] + NEAR_PX


def _plain(text: str) -> str:
    return " ".join(text.casefold().split())


@show_me_how.preparer
async def _prepare_show_me_how(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    task = " ".join(str(args["task"]).split())
    if not task or len(task) > MAX_TASK_CHARS:
        raise ToolError("Ask the user what they want to learn, in one sentence.")
    found = await find_target(ctx, args["app"], may_start=True)
    if found.window is not None:
        risk, reason = guard.operate_risk(found.app, found.window.exe)
        if risk is Risk.BLOCKED:
            return Prepared(args, f"Show how to {task}", risk, reason)
    only = bool(args.get("only_point"))
    what = f"Point at {task}" if only else f"Show how to {task}"
    return Prepared(
        args={"app": found.app, "task": task, "only_point": only}, summary=f"{what} in {found.app}"
    )
