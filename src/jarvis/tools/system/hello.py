"""Showing somebody around (ADR-175)."""

from __future__ import annotations

from jarvis.hello import ABILITIES
from jarvis.tools.base import Risk, Sensitivity, ToolContext, ToolResult
from jarvis.tools.registry import tool

TRY = " Try one: the words are at the top of your screen."


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, timeout_s=10)
async def show_around(ctx: ToolContext, hello: bool = True) -> ToolResult:
    """Say what Jarvis can do and show three things to try, for "what can you do" and "help". With
    hello also play the first greeting again, for "show me around" and "introduce yourself".

    Args:
        hello: False to leave out the greeting on the screen.
    """
    guide = ctx.services.hello
    if guide is None:  # no microphone: nothing to try out loud
        return ToolResult.success(data={"shown": False}, speech=ABILITIES)
    guide.again(hello)
    speech = "Of course." if hello else ABILITIES + TRY
    return ToolResult.success(data={"shown": True}, speech=speech)
