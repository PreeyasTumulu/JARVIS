"""What the steps of a job are called, and telling whoever watches how far it is (ADR-165).

The task runner, the modes, and a request that takes several tools all say their steps the same
way: short, as an order ("Click Save"), and without anything that looks like a password.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

from jarvis.core.events import StepsChanged
from jarvis.tools.secrets import redact_secrets

if TYPE_CHECKING:
    from jarvis.tools.base import ToolContext

MAX_WORDS = 70
NO_STEPS = {"ask_user", "speak"}  # talking to you is not a step of the job
_NAMED = {"open_app", "close_app", "focus_app"}


def short(text: str) -> str:
    flat = " ".join(redact_secrets(text)[0].split())
    return flat if len(flat) <= MAX_WORDS else flat[: MAX_WORDS - 3].rstrip() + "..."


def in_short(tool: str, args: Mapping[str, Any]) -> str:
    """A call that is still to come, or whose tool has no words of its own: "Set volume: 30"."""
    first = next((v for v in args.values() if isinstance(v, str | int) and v not in ("", True)), "")
    if tool in _NAMED:
        return short(f"{tool.split('_')[0].capitalize()} {first}")
    words = tool.replace("_", " ").capitalize()
    return short(f"{words}: {first}" if first != "" else words)


async def tell(ctx: ToolContext, steps: Sequence[str], at: int) -> None:
    """The whole list, and which of them is running. An empty list takes it back."""
    if ctx.services.publish is not None:
        await ctx.services.publish(StepsChanged(ctx.turn_id, tuple(map(short, steps)), at))
