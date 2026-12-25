"""What time and what day it is, from the PC's own clock."""

from __future__ import annotations

from datetime import datetime

from jarvis.tools.base import Risk, Sensitivity, ToolContext, ToolResult
from jarvis.tools.registry import tool


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PUBLIC, timeout_s=5)
async def tell_time(ctx: ToolContext, date: bool = False) -> ToolResult:
    """The current time, for "what time is it", or today's date and weekday.

    Args:
        date: true for the date or the day of the week, false for the time.
    """
    now = datetime.fromtimestamp(ctx.services.reminders.clock())
    if date:
        speech = f"It's {now:%A}, {now.day} {now:%B %Y}."
    else:
        speech = f"It's {now.hour % 12 or 12}:{now:%M} {now:%p}."
    return ToolResult.success(data={"now": f"{now:%A %Y-%m-%d %H:%M}"}, speech=speech)
