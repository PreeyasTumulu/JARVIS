"""What goes on in the background, and stopping it (ADR-176)."""

from __future__ import annotations

from jarvis.core.lanes import Lane
from jarvis.core.sounds import alike
from jarvis.tools.base import Risk, Sensitivity, ToolContext, ToolError, ToolResult
from jarvis.tools.registry import tool

CLOSE = 72  # how much of the request has to be named for "stop the flights task"


def _since(seconds: float) -> str:
    if seconds < 50:
        return "just started"
    minutes = max(1, round(seconds / 60))
    return f"for {minutes} minute{'s' if minutes > 1 else ''} now"


def _named(lanes: list[Lane], which: str) -> list[Lane]:
    wanted = which.casefold().split()
    scored = []
    for lane in lanes:
        words = lane.words.casefold().replace(",", " ").rstrip(".?!").split()
        fits = [max((alike(want, word) for word in words), default=0.0) for want in wanted]
        scored.append((sum(fits) / max(1, len(fits)), lane))
    best = max((score for score, _ in scored), default=0.0)
    return [lane for score, lane in scored if score >= CLOSE and score > best - 5]


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, timeout_s=5)
async def list_tasks(ctx: ToolContext) -> ToolResult:
    """Say which of your requests are still being worked on in the background, for "what are you
    working on" and "what is running in the background"."""
    lanes = ctx.services.background()
    if not lanes:
        return ToolResult.success(data={"tasks": []}, speech="Nothing in the background.")
    told = [f'"{lane.name}", {_since(lane.seconds)}' for lane in lanes]
    speech = told[0] if len(told) == 1 else f"{len(told)} things: {'; '.join(told)}"
    return ToolResult.success(data={"tasks": [lane.words for lane in lanes]}, speech=f"{speech}.")


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, timeout_s=5)
async def stop_task(ctx: ToolContext, which: str = "") -> ToolResult:
    """Stop a request that is still being worked on in the background.

    Args:
        which: Words of that request, such as "flights". "all" stops everything. Empty when there
            is only one, or for the last one.
    """
    lanes = ctx.services.background()
    if not lanes:
        raise ToolError("Nothing is running in the background.")
    which = which.strip()
    if which.casefold() in ("all", "everything"):
        found = lanes
    elif which.casefold() in ("", "it", "that", "last", "the last one"):
        found = lanes[-1:]
    else:
        found = _named(lanes, which)
        names = "; ".join(f'"{lane.name}"' for lane in lanes)
        if not found:
            raise ToolError(f"No task sounds like {which}. Running: {names}.")
        if len(found) > 1:
            raise ToolError(f"More than one task fits {which}. Running: {names}.")
    for lane in found:
        lane.cancel()
    stopped = f'"{found[0].name}"' if len(found) == 1 else f"all {len(found)} tasks"
    return ToolResult.success(
        data={"stopped": [lane.words for lane in found]}, speech=f"Stopped {stopped}."
    )
