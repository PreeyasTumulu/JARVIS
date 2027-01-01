"""Jarvis's own new versions, by voice (ADR-183)."""

from __future__ import annotations

from typing import Any

from jarvis import __version__
from jarvis.tools.base import Prepared, Risk, Sensitivity, ToolContext, ToolError, ToolResult
from jarvis.tools.registry import tool
from jarvis.updates import UpdateError, Updates


def _updates(ctx: ToolContext) -> Updates:
    updates = ctx.services.updates
    if updates is None:
        raise ToolError("This Jarvis runs from its project folder, so git brings new versions.")
    return updates


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, timeout_s=40)
async def check_for_update(ctx: ToolContext) -> ToolResult:
    """Say which version of Jarvis this is and whether there is a newer one, for "are you up to
    date" and "is there an update for you"."""
    if ctx.services.updates is None:
        return ToolResult.success(
            data={"version": __version__},
            speech=f"I am version {__version__}, from the project folder. Git brings new ones.",
        )
    try:
        release = await _updates(ctx).look()
    except UpdateError as exc:
        raise ToolError(str(exc)) from exc
    if release is None:
        return ToolResult.success(
            data={"version": __version__}, speech=f"I am version {__version__}, the newest."
        )
    return ToolResult.success(
        data={"version": __version__, "newest": release.version},
        speech=f'Version {release.version} is there. Say "update yourself" to install it.',
    )


@tool(risk=Risk.CONFIRM, sensitivity=Sensitivity.PRIVATE, timeout_s=900)
async def update_jarvis(ctx: ToolContext) -> ToolResult:
    """Install the newest version of Jarvis. It leaves for a minute or two and comes back."""
    try:
        version = await _updates(ctx).install()
    except UpdateError as exc:
        raise ToolError(str(exc)) from exc
    return ToolResult.success(
        data={"version": version}, speech=f"I'll be back in a minute, as version {version}."
    )


@update_jarvis.preparer
async def _prepare_update_jarvis(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    updates = _updates(ctx)
    try:
        release = updates.newest or await updates.look()
    except UpdateError as exc:
        raise ToolError(str(exc)) from exc
    if release is None:
        raise ToolError(f"I am version {__version__}, the newest.")
    return Prepared(args=args, summary=f"Install Jarvis {release.version} and start again")
