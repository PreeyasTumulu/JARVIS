"""Everyday PC controls: arrange windows, light or dark, stay awake, how the PC is doing, open a
Settings page, and sleep, restart, or shut down (ADR-112)."""

from __future__ import annotations

import asyncio
import os
from datetime import datetime
from typing import Any, Literal

from rapidfuzz import fuzz, process

from jarvis.platform import pc
from jarvis.platform import windows as win
from jarvis.tools.apps import front
from jarvis.tools.apps.tools import app_windows, maybe_resolve
from jarvis.tools.base import Prepared, Risk, Sensitivity, ToolContext, ToolError, ToolResult
from jarvis.tools.registry import tool
from jarvis.tools.system.reminders import Reminder, duration_words, parse_at, said_at

POWER_DELAY_S = 20  # time to say "cancel the shutdown"
LOW_BATTERY = 20
MAX_AWAKE_MINUTES = 24 * 60
MAX_LATER_S = 24 * 3600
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


def status_words(now: pc.Status, only: str | None = None) -> str:
    single = {
        "processor": f"The processor is {now.cpu} percent busy.",
        "memory": f"Memory is {now.memory} percent full.",
        "disk": f"{now.disk_free_gb:.0f} GB of disk are free.",
    }
    asked = (only or "").casefold().strip()
    if asked in single:
        return single[asked]
    if asked == "battery" and now.battery is None:
        return "I see no battery in this PC."
    parts = []
    if now.battery is not None:
        power = "charging" if now.plugged_in and now.battery < 100 else ""
        if not now.plugged_in and now.battery_left_s:
            minutes = round(now.battery_left_s / 60 / 5) * 5  # Windows' guess is not to the minute
            power = f"about {duration_words(max(5, minutes) * 60)} left"
        parts.append(f"The battery is at {now.battery} percent" + (f", {power}" if power else ""))
        if now.battery <= LOW_BATTERY and not now.plugged_in:
            parts[-1] += ", so plug it in soon"
        if asked == "battery":
            return parts[0] + "."
    parts.append(
        f"The processor is {now.cpu} percent busy, memory is {now.memory} percent full, and "
        f"{now.disk_free_gb:.0f} GB of disk are free"
    )
    return ". ".join(parts) + "."


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PUBLIC, timeout_s=10)
async def pc_status(ctx: ToolContext, only: str | None = None) -> ToolResult:
    """How the PC is doing: battery, processor, memory, and free disk space.

    Args:
        only: Only when one of them was asked for: battery, processor, memory, or disk.
    """
    try:
        now = await asyncio.to_thread(pc.status)
    except OSError as exc:
        raise ToolError(f"Windows did not say ({exc}).") from exc
    return ToolResult.success(data=vars(now), speech=status_words(now, only))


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


_ENDS = {
    "sleep": "Put the PC to sleep",
    "restart": "Restart the PC",
    "shut_down": "Shut down",
    "sign_out": "Sign out of Windows",
}


def _later_s(ctx: ToolContext, in_minutes: float | None, at: str | None) -> float:
    """In how many seconds, or 0 for now."""
    now = ctx.services.reminders.clock()
    wait = 0.0
    if in_minutes:
        wait = in_minutes * 60
    elif at:
        wait = parse_at(at, datetime.fromtimestamp(now)).timestamp() - now
    if wait < 0 or wait > MAX_LATER_S:
        raise ToolError("Give a time within the next 24 hours.")
    return wait


def _counting(ctx: ToolContext) -> list[Reminder]:
    """Sleeping or signing out later: Windows only counts down to a restart or a shutdown."""
    pending = ctx.services.reminders.pending()
    return [item for item in pending if (item.action or {}).get("tool") == "power"]


async def _cancel_power(ctx: ToolContext) -> ToolResult:
    later = _counting(ctx)
    ctx.services.reminders.cancel([item.id for item in later])
    try:
        await asyncio.to_thread(pc.cancel_shutdown)
    except OSError as exc:
        if not later:
            raise ToolError("No restart or shutdown is counting down.") from exc
    return ToolResult.success(speech="Cancelled. The PC stays on.")


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PUBLIC, timeout_s=20)
async def power(
    ctx: ToolContext,
    action: Literal["sleep", "restart", "shut_down", "sign_out", "cancel"],
    in_minutes: float | None = None,
    at: str | None = None,
) -> ToolResult:
    """Put the PC to sleep, restart it, shut it down, or sign out of Windows, now or later, or
    cancel one that is counting down.

    Args:
        action: What to do. Use cancel for "don't shut down".
        in_minutes: Only for later: minutes from now, for "in an hour" (60).
        at: Only for later: a clock time, for example "11 pm".
    """
    if action == "cancel":
        return await _cancel_power(ctx)
    wait = _later_s(ctx, in_minutes, at)
    try:
        if action in ("sleep", "sign_out"):
            if wait:
                return _plan(ctx, action, wait)
            await asyncio.to_thread(pc.sleep if action == "sleep" else pc.sign_out)
            return ToolResult.success(speech="Good night." if action == "sleep" else "Goodbye.")
        run = pc.restart if action == "restart" else pc.shut_down
        await asyncio.to_thread(run, round(wait) or POWER_DELAY_S)
    except OSError as exc:
        raise ToolError(f"{exc}") from exc
    word = "Restarting" if action == "restart" else "Shutting down"
    when = f"in {duration_words(wait or POWER_DELAY_S)}"
    return ToolResult.success(
        data={"in_seconds": round(wait) or POWER_DELAY_S},
        speech=f'{word} {when}. Say "cancel the shutdown" to stop it.',
    )


def _plan(ctx: ToolContext, action: str, wait: float) -> ToolResult:
    """Run past the gate with your yes, which goes with the plan (ADR-087)."""
    reminders = ctx.services.reminders
    now = reminders.clock()
    inner = _rated({"action": action, "in_minutes": None, "at": None}, 0)  # as the gate sees it
    plan = {"tool": "power", "args": inner.args, "approved": inner.digest}
    item = reminders.add("app", inner.summary, now + wait, plan)
    when = said_at(item.due, datetime.fromtimestamp(now))
    note = "" if reminders.running else " Keep Jarvis running for it to happen."
    does = f"{inner.summary[:1].lower()}{inner.summary[1:]}"
    return ToolResult.success(
        data={"id": item.id, "in_seconds": round(wait)}, speech=f"I'll {does} {when}.{note}"
    )


def _rated(args: dict[str, Any], wait: float) -> Prepared:
    action = args["action"]
    unsaved = " Apps with unsaved work can still stop it." if action != "sleep" else ""
    later = f" in {duration_words(wait)}" if wait else ""
    return Prepared(
        args=args,
        summary=f"{_ENDS[action]}{later}",
        risk=Risk.CONFIRM,
        reason=f"it ends what you are doing.{unsaved}",
    )


@power.preparer
async def _prepare_power(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    if args["action"] == "cancel":
        return Prepared(args=args, summary="Cancel the restart or shutdown")
    return _rated(args, _later_s(ctx, args.get("in_minutes"), args.get("at")))
