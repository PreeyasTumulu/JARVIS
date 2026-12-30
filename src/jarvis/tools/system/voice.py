"""Learning your voice, and forgetting it (ADR-172)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from jarvis.tools.base import Prepared, Risk, Sensitivity, ToolContext, ToolError, ToolResult
from jarvis.tools.registry import tool

if TYPE_CHECKING:
    from jarvis.voice.my_voice import MyVoice

LEARNED = (
    "Done, I know your voice now. Without the talk key I only listen to you, and I get better at "
    'it as you use me. Say "forget my voice" to undo that.'
)


def _mine(ctx: ToolContext) -> MyVoice:
    if ctx.services.my_voice is None:
        raise ToolError("I need the microphone for that. Start Jarvis with voice.")
    return ctx.services.my_voice


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, timeout_s=300)
async def learn_my_voice(ctx: ToolContext) -> ToolResult:
    """Learn how the user sounds, from five sentences they read aloud, so that without a key Jarvis
    listens only to them: "learn my voice", "recognise my voice". Takes under a minute."""
    mine = _mine(ctx)
    try:
        await mine.learn()
    except RuntimeError as exc:
        raise ToolError(str(exc)) from exc
    return ToolResult.success(data={"known": True}, speech=LEARNED)


@learn_my_voice.preparer
async def _prepare_learn(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    if not _mine(ctx).known:
        return Prepared(args=args, summary="Learn your voice")
    # Or anybody in the room could take your place.
    return Prepared(
        args=args,
        summary="Learn a voice in place of the one I know",
        risk=Risk.CONFIRM,
        reason="I would listen to that voice instead",
        final="The voice I know now is lost",
    )


@tool(risk=Risk.CONFIRM, sensitivity=Sensitivity.PRIVATE, timeout_s=30)
async def forget_my_voice(ctx: ToolContext) -> ToolResult:
    """Delete what Jarvis knows of the user's voice, with its recordings, for "forget my voice".
    After that Jarvis listens to everybody again."""
    if not await _mine(ctx).forget():
        return ToolResult.success(data={"known": False}, speech="I don't know your voice yet.")
    return ToolResult.success(
        data={"known": False},
        speech="Done. Your voice and its recordings are gone, and I listen to everybody again.",
    )


@forget_my_voice.preparer
async def _prepare_forget(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    return Prepared(
        args=args,
        summary="Forget your voice and listen to everybody",
        risk=Risk.CONFIRM,
        reason="anybody in the room could give commands",
        final="The recordings are lost",
    )
