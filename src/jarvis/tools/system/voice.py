"""Learning your voice, forgetting it (ADR-172), hearing Hindi (ADR-173), and hearing English
better (ADR-203)."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

import httpx

from jarvis.tools.base import Prepared, Risk, Sensitivity, ToolContext, ToolError, ToolResult
from jarvis.tools.registry import tool

if TYPE_CHECKING:
    from jarvis.voice.hindi import HindiEar
    from jarvis.voice.my_voice import MyVoice
    from jarvis.voice.quick_ear import QuickEar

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


HEARS_HINDI = (
    'Done. You can talk to me in Hindi or Hinglish now, for example "notepad kholo". I answer in '
    'English. Say "stop understanding Hindi" to undo that.'
)


def _ear(ctx: ToolContext) -> HindiEar:
    if ctx.services.hindi is None:
        raise ToolError("I need the microphone for that. Start Jarvis with voice.")
    return ctx.services.hindi


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, timeout_s=300)
async def understand_hindi(ctx: ToolContext, on: bool = True) -> ToolResult:
    """Understand spoken Hindi and Hinglish commands too, or stop doing that: "understand Hindi",
    "stop understanding Hindi". The first time it downloads a small speech model.

    Args:
        on: False to stop understanding Hindi and delete the model.
    """
    ear = _ear(ctx)
    if not on:
        was_on = await asyncio.to_thread(ear.forget)
        speech = "Done, I only listen for English now." if was_on else "Hindi was not on."
        return ToolResult.success(data={"hindi": False}, speech=speech)
    if ear.on:
        speech = "I understand Hindi already. Just say it."
        return ToolResult.success(data={"hindi": True}, speech=speech)
    try:
        await asyncio.to_thread(ear.fetch)
    except (httpx.HTTPError, OSError, ValueError) as exc:
        raise ToolError("I couldn't download the Hindi model. Is the internet there?") from exc
    return ToolResult.success(data={"hindi": True}, speech=HEARS_HINDI)


@understand_hindi.preparer
async def _prepare_hindi(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    on = args.get("on", True)
    if not on or _ear(ctx).on:
        what = "Understand Hindi" if on else "Stop understanding Hindi"
        return Prepared(args=args, summary=what)
    return Prepared(
        args=args,
        summary="Download 32 MB from Hugging Face to understand Hindi",
        risk=Risk.CONFIRM,
        reason="it is a download",
    )


def _quick(ctx: ToolContext) -> QuickEar:
    if ctx.services.quick_ear is None:
        raise ToolError("I need the microphone for that. Start Jarvis with voice.")
    return ctx.services.quick_ear


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, timeout_s=1800)
async def hear_better(ctx: ToolContext, on: bool = True) -> ToolResult:
    """Use a second speech model that hears spoken English commands better and sooner, or stop using
    it: "hear me better", "go back to the old hearing". The first time it downloads the model.

    Args:
        on: False to go back to Whisper alone and delete the model.
    """
    ear = _quick(ctx)
    if not on:
        was_on = await asyncio.to_thread(ear.forget)
        speech = "Done, Whisper does it alone again." if was_on else "It was not on."
        return ToolResult.success(data={"better": False}, speech=speech)
    if not ear.on:
        try:
            await asyncio.to_thread(ear.fetch)
        except (httpx.HTTPError, OSError, ValueError, ImportError) as exc:
            raise ToolError("I couldn't get the better ear. Is the internet there?") from exc
        speech = 'Done. I hear you better now. Say "go back to the old hearing" to undo that.'
    else:
        speech = "The better ear is on already."
    if ctx.services.hindi is not None and ctx.services.hindi.on:
        speech += " It knows no Hindi, so while I listen for Hindi too, Whisper does the work."
    return ToolResult.success(data={"better": True}, speech=speech)


@hear_better.preparer
async def _prepare_better(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    on = args.get("on", True)
    if not on or _quick(ctx).on:
        return Prepared(args=args, summary="Hear you better" if on else "Use Whisper alone again")
    return Prepared(
        args=args,
        summary="Download 489 MB from Hugging Face to hear you better",
        risk=Risk.CONFIRM,
        reason="it is a large download, and takes 1 GB of memory while I run",
    )
