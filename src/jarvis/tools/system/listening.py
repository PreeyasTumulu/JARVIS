"""Hands-free listening on and off (ADR-127)."""

from __future__ import annotations

from jarvis.tools.base import Risk, Sensitivity, ToolContext, ToolError, ToolResult
from jarvis.tools.registry import tool


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, timeout_s=10)
async def hands_free(ctx: ToolContext, on: bool) -> ToolResult:
    """Listen for commands without a key or "Hey Jarvis", for "start listening" or "hands free
    mode", or go back to waiting for them, for "stop listening".

    Args:
        on: True to start listening hands-free, False to stop.
    """
    switch = ctx.services.set_hands_free
    if switch is None:
        raise ToolError("Hands-free listening needs the microphone. Start Jarvis with voice.")
    try:
        await switch(on)
    except RuntimeError as exc:
        raise ToolError(str(exc)) from exc
    speech = (
        "I'm listening. Just say what you need, and say stop listening when you want me to stop."
        if on
        else "Okay, I stopped listening."
    )
    return ToolResult.success(data={"on": on}, speech=speech)
