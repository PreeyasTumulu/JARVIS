"""Everyday PC controls: arrange windows, light or dark, stay awake, how the PC is doing, open a
Settings page, and sleep, restart, or shut down (ADR-112)."""

from __future__ import annotations

import asyncio
import os
from typing import Any, Literal

from rapidfuzz import fuzz, process

from jarvis.platform import pc
from jarvis.platform import windows as win
from jarvis.tools.apps import front
from jarvis.tools.apps.tools import app_windows, maybe_resolve
from jarvis.tools.base import Prepared, Risk, Sensitivity, ToolContext, ToolError, ToolResult
from jarvis.tools.registry import tool
from jarvis.tools.system.reminders import duration_words

POWER_DELAY_S = 20  # time to say "cancel the shutdown"
LOW_BATTERY = 20
MAX_AWAKE_MINUTES = 24 * 60
EVERYTHING = {"everything", "all", "all windows", "every window", "desktop", "the desktop"}

Place = Literal["minimize", "maximize", "restore", "left", "right", "top", "bottom", "next_screen"]
PLACED = {
    "minimize": "Minimized {app}.",
    "maximize": "{app} fills the screen.",
    "restore": "Put {app} back to its normal size.",
    "left": "{app} is on the left half.",
    "right": "{app} is on the right half.",
    "top": "{app} is on the top half.",
    "bottom": "{app} is on the bottom half.",
    "next_screen": "Moved {app} to the other screen.",
}

# Spoken words to Windows' own addresses for its Settings pages.
SETTINGS_PAGES = {
    "home": "ms-settings:",
    "bluetooth": "ms-settings:bluetooth",
    "wifi": "ms-settings:network-wifi",
    "network": "ms-settings:network-status",
    "hotspot": "ms-settings:network-mobilehotspot",
    "airplane mode": "ms-settings:network-airplanemode",
    "vpn": "ms-settings:network-vpn",
    "display": "ms-settings:display",
    "night light": "ms-settings:nightlight",
    "sound": "ms-settings:sound",
    "notifications": "ms-settings:notifications",
    "focus": "ms-settings:quiethours",
    "battery": "ms-settings:batterysaver",
    "power": "ms-settings:powersleep",
    "storage": "ms-settings:storagesense",
    "about": "ms-settings:about",
    "apps": "ms-settings:appsfeatures",
    "default apps": "ms-settings:defaultapps",
    "startup apps": "ms-settings:startupapps",
    "colors": "ms-settings:colors",
    "background": "ms-settings:personalization-background",
    "lock screen": "ms-settings:lockscreen",
    "taskbar": "ms-settings:taskbar",
    "mouse": "ms-settings:mousetouchpad",
    "touchpad": "ms-settings:devices-touchpad",
    "keyboard": "ms-settings:keyboard",
    "printers": "ms-settings:printers",
    "date and time": "ms-settings:dateandtime",
    "language": "ms-settings:regionlanguage",
    "updates": "ms-settings:windowsupdate",
    "privacy": "ms-settings:privacy",
    "microphone privacy": "ms-settings:privacy-microphone",
    "camera privacy": "ms-settings:privacy-webcam",
    "accessibility": "ms-settings:easeofaccess",
    "accounts": "ms-settings:yourinfo",
}


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PUBLIC, timeout_s=15)
async def arrange_window(ctx: ToolContext, app: str, place: Place) -> ToolResult:
    """Minimize, maximize, restore, or move an app's window: to half of the screen or to the
    other screen. "Show the desktop" is app "everything" with minimize.

    Args:
        app: The app as the user said it, for example "notepad", or "everything".
        place: Where it goes: left and right are halves of the screen.
    """
    if app.casefold().strip() in EVERYTHING:
        if place != "minimize":
            raise ToolError("I can only minimize everything at once. Ask which app to move.")
        windows = await asyncio.to_thread(win.list_windows)
        for window in windows:
            await asyncio.to_thread(win.arrange, window.hwnd, "minimize")
        return ToolResult.success(data={"windows": len(windows)}, speech="There's your desktop.")
    entry, error = await maybe_resolve(ctx, app)
    windows = await app_windows(ctx, entry, app)
    name = entry.name if entry else app
    if not windows:
        raise error if entry is None and error else ToolError(f"{name} is not open.")
    try:
        await asyncio.to_thread(win.arrange, windows[0].hwnd, place)
    except OSError as exc:
        raise ToolError(f"{exc}.") from exc
    return ToolResult.success(
        data={"app": name, "place": place}, speech=PLACED[place].format(app=name)
    )


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PUBLIC, timeout_s=10)
async def set_theme(ctx: ToolContext, mode: Literal["dark", "light", "switch"]) -> ToolResult:
    """Turn Windows' dark mode on or off.

    Args:
        mode: dark, light, or switch to change to the other one.
    """
    try:
        dark = mode == "dark"
        if mode == "switch":
            dark = not await asyncio.to_thread(pc.dark_mode)
        await asyncio.to_thread(pc.set_dark_mode, dark)
    except OSError as exc:
        raise ToolError(f"Windows did not let me change the theme ({exc}).") from exc
    return ToolResult.success(
        data={"dark": dark}, speech=f"{'Dark' if dark else 'Light'} mode is on."
    )


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PUBLIC, timeout_s=10)
async def keep_awake(
    ctx: ToolContext, minutes: float | None = None, stop: bool = False
) -> ToolResult:
    """Keep the PC and its screen from going to sleep, for a while or until told to stop.

    Args:
        minutes: How long. Leave out for "until I say so".
        stop: true for "you can sleep again".
    """
    awake = ctx.services.awake
    if stop:
        was = await asyncio.to_thread(awake.stop)
        return ToolResult.success(
            speech="The PC can sleep again." if was else "Nothing was keeping it awake."
        )
    if minutes is not None and not 0 < minutes <= MAX_AWAKE_MINUTES:
        raise ToolError("Give a time between a minute and a day, or no time at all.")
    await asyncio.to_thread(awake.start, None if minutes is None else minutes * 60)
    until = (
        "until you tell me to stop" if minutes is None else f"for {duration_words(minutes * 60)}"
    )
    return ToolResult.success(data={"minutes": minutes}, speech=f"I'll keep the PC awake {until}.")


def status_words(now: pc.Status) -> str:
    parts = []
    if now.battery is not None:
        power = "charging" if now.plugged_in and now.battery < 100 else ""
        if not now.plugged_in and now.battery_left_s:
            minutes = round(now.battery_left_s / 60 / 5) * 5  # Windows' guess is not to the minute
            power = f"about {duration_words(max(5, minutes) * 60)} left"
        parts.append(f"The battery is at {now.battery} percent" + (f", {power}" if power else ""))
        if now.battery <= LOW_BATTERY and not now.plugged_in:
            parts[-1] += ", so plug it in soon"
    parts.append(
        f"The processor is {now.cpu} percent busy, memory is {now.memory} percent full, and "
        f"{now.disk_free_gb:.0f} GB of disk are free"
    )
    return ". ".join(parts) + "."


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PUBLIC, timeout_s=10)
async def pc_status(ctx: ToolContext) -> ToolResult:
    """How the PC is doing: battery, processor, memory, and free disk space."""
    try:
        now = await asyncio.to_thread(pc.status)
    except OSError as exc:
        raise ToolError(f"Windows did not say ({exc}).") from exc
    return ToolResult.success(data=vars(now), speech=status_words(now))


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PUBLIC, timeout_s=10)
async def open_settings(ctx: ToolContext, page: str = "home") -> ToolResult:
    """Open a page of Windows Settings, for example bluetooth, wifi, display, sound, updates,
    battery, or storage. It only opens the page and changes nothing.

    Args:
        page: The page as the user said it. Leave out for the start page.
    """
    wanted = page.casefold().removesuffix(" settings").replace("wi-fi", "wifi").strip() or "home"
    found = wanted if wanted in SETTINGS_PAGES else None
    if found is None:
        names = list(SETTINGS_PAGES)
        close = process.extractOne(wanted, names, scorer=fuzz.WRatio)
        if close is None or close[1] < 80:
            raise ToolError(
                f"I don't know a Settings page called '{page}'. Some I do: bluetooth, wifi, "
                "display, sound, battery, updates."
            )
        found = str(close[0])
    try:
        before = await front.windows_now()
        await asyncio.to_thread(os.startfile, SETTINGS_PAGES[found])
    except OSError as exc:
        raise ToolError(f"Windows did not open Settings ({exc}).") from exc
    shown = await front.show(
        before,
        lambda w: w.exe.casefold() == "systemsettings" or w.title.casefold() == "settings",
        any_new=True,
    )
    return ToolResult.success(
        data={"page": found}, speech=f"Here are the {found} settings.{front.said(shown)}"
    )


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PUBLIC, timeout_s=20)
async def power(
    ctx: ToolContext, action: Literal["sleep", "restart", "shut_down", "cancel"]
) -> ToolResult:
    """Put the PC to sleep, restart it, or shut it down, or cancel a restart or shutdown that is
    counting down.

    Args:
        action: What to do. Use cancel for "don't shut down".
    """
    try:
        if action == "cancel":
            await asyncio.to_thread(pc.cancel_shutdown)
            return ToolResult.success(speech="Cancelled. The PC stays on.")
        if action == "sleep":
            await asyncio.to_thread(pc.sleep)
            return ToolResult.success(speech="Good night.")
        run = pc.restart if action == "restart" else pc.shut_down
        await asyncio.to_thread(run, POWER_DELAY_S)
    except OSError as exc:
        raise ToolError(f"{exc}") from exc
    word = "Restarting" if action == "restart" else "Shutting down"
    return ToolResult.success(
        data={"in_seconds": POWER_DELAY_S},
        speech=f'{word} in {POWER_DELAY_S} seconds. Say "cancel the shutdown" to stop it.',
    )


@power.preparer
async def _prepare_power(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    action = args["action"]
    if action == "cancel":
        return Prepared(args=args, summary="Cancel the restart or shutdown")
    words = {"sleep": "Put the PC to sleep", "restart": "Restart the PC", "shut_down": "Shut down"}
    unsaved = " Apps with unsaved work can still stop it." if action != "sleep" else ""
    return Prepared(
        args=args,
        summary=words[action],
        risk=Risk.CONFIRM,
        reason=f"it ends what you are doing.{unsaved}",
    )
