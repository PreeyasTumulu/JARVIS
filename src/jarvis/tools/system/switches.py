"""Bluetooth, Wi-Fi, the microphone, and a photo with the camera (Phase 59, ADR-186)."""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BeforeValidator

from jarvis.platform import camera, radios, volume
from jarvis.platform.com import run_com
from jarvis.platform.known_folders import known_folder
from jarvis.tools.base import Prepared, Risk, Sensitivity, ToolContext, ToolError, ToolResult
from jarvis.tools.registry import tool

_NAMES: dict[radios.Kind, str] = {"wifi": "Wi-Fi", "bluetooth": "Bluetooth"}


def as_kind(value: Any) -> Any:
    """ "Wi-Fi", "wi fi" and "WLAN" are all the same switch."""
    if not isinstance(value, str):
        return value
    word = "".join(letter for letter in value.casefold() if letter.isalpha())
    return "wifi" if word in ("wifi", "wlan", "wireless", "internet") else word


Which = Annotated[Literal["wifi", "bluetooth"], BeforeValidator(as_kind)]


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, timeout_s=20)
async def set_wireless(ctx: ToolContext, which: Which, on: bool | None = None) -> ToolResult:
    """Turn the PC's Bluetooth or Wi-Fi on or off, or say whether it is on.

    Args:
        which: "bluetooth" or "wifi".
        on: true to turn it on, false to turn it off. Leave it out for "is Bluetooth on?".
    """
    name = _NAMES[which]
    was = await radios.is_on(which)
    if was is None:
        raise ToolError(f"This PC has no {name}.")
    if on is None or on == was:
        already = "" if on is None else "already "
        return ToolResult.success(
            data={"on": was}, speech=f"{name} is {already}{'on' if was else 'off'}."
        )
    try:
        await radios.switch(which, on)
    except radios.RadioError as exc:
        raise ToolError(f"I couldn't switch {name}. {exc}") from exc
    return ToolResult.success(
        data={"on": on, "was": was}, speech=f"{name} is {'on' if on else 'off'}."
    )


@set_wireless.preparer
async def _prepare_wireless(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    name, on = _NAMES[args["which"]], args.get("on")
    if on is None:
        return Prepared(args=args, summary=f"See whether {name} is on")
    if on or args["which"] == "bluetooth":
        return Prepared(args=args, summary=f"Turn {name} {'on' if on else 'off'}")
    return Prepared(
        args=args,
        summary="Turn Wi-Fi off. Downloads, calls, and your phone's link to this PC stop",
        risk=Risk.CONFIRM,
    )


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, timeout_s=10)
async def set_microphone(ctx: ToolContext, on: bool) -> ToolResult:
    """Turn the PC's microphone off for every app, or on again, for "mute my microphone" and
    "turn my mic back on". Not for the loudspeaker: that is set_volume.

    Args:
        on: false to mute it, true to let the apps hear you again.
    """
    try:
        found = await run_com(volume.mute_microphones, not on)
    except Exception as exc:
        raise ToolError(f"I couldn't reach the microphone ({type(exc).__name__}).") from exc
    if not found:
        raise ToolError("I can't find a microphone.")
    if on:
        return ToolResult.success(data={"on": True}, speech="Your microphone is on.")
    return ToolResult.success(
        data={"on": False},
        speech="Your microphone is off, so I can't hear you either. Click the crossed-out "
        'microphone at the top of the screen, or type "microphone on".',
    )


@tool(risk=Risk.CONFIRM, sensitivity=Sensitivity.PRIVATE, timeout_s=40)
async def take_photo(ctx: ToolContext) -> ToolResult:
    """Take a picture with the PC's camera and save it in the Pictures folder, for "take a photo"
    and "take a selfie". Not for a picture of the screen: that is screenshot."""
    path = known_folder("pictures") / f"Jarvis photo {datetime.now():%Y-%m-%d %H-%M-%S}.jpg"
    try:
        if not ctx.services.quiet_speech:
            await ctx.services.tts.speak("Three. Two. One.")
        await camera.take_picture(path)
    except camera.CameraError as exc:
        raise ToolError(str(exc)) from exc
    except OSError as exc:
        raise ToolError(f"The photo failed ({type(exc).__name__}).") from exc
    if not await asyncio.to_thread(path.exists):
        raise ToolError("The camera gave no picture.")
    return ToolResult.success(data={"path": str(path)}, speech="It is in your Pictures folder.")


@take_photo.preparer
async def _prepare_photo(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    return Prepared(args=args, summary="Take a photo with the camera")
