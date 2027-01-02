"""App control tools: open, focus (switch to), and close apps by spoken name, now or later.

Opening an app that is open already switches to its window; a second one only comes with "a new
window" (ADR-135). Otherwise it waits for the app's window, brings it to the front, and says how
long it took (`[apps] open_wait_s`).
`schedule_app` opens or closes an app later ("close Spotify in 20 minutes"); the scheduler
runs it through the policy gate when it falls due (ADR-087).
"""

from __future__ import annotations

import asyncio
import re
import time
from datetime import datetime
from typing import Any, Literal

from rapidfuzz import fuzz

from jarvis.platform import windows as win
from jarvis.tools.apps import front
from jarvis.tools.apps.index import AppEntry, launch, looks_unsaved, normalize, title_parts
from jarvis.tools.base import Prepared, Risk, Sensitivity, ToolContext, ToolError, ToolResult
from jarvis.tools.policy import app_risk
from jarvis.tools.registry import tool
from jarvis.tools.system.reminders import parse_at, said_at
from jarvis.tools.web.addresses import installed_site

ALREADY_OPEN_S = 2.0  # an app that shows no new window this soon was already running

TITLE_MATCH = 90


async def resolve_app(ctx: ToolContext, spoken: str) -> AppEntry:
    """The installed app the user most likely means. Raises ToolError with options if unclear."""
    match = await ctx.services.apps.match(spoken)
    if match.entry is None:
        if match.candidates:
            closest = ", ".join(name for name, _ in match.candidates[:3])
            raise ToolError(
                f"No installed app clearly matches '{spoken}'. Closest: {closest}. "
                "Ask the user which one they mean."
            )
        raise ToolError(f"No installed app matches '{spoken}'.")
    if match.ambiguous:
        options = " or ".join(name for name, _ in match.candidates[:3])
        raise ToolError(f"'{spoken}' could mean {options}. Ask the user which one.")
    return match.entry


def owns(ctx: ToolContext, entry: AppEntry | None, spoken: str) -> front.Belongs:
    """Whether a window belongs to the app."""
    apps = ctx.services.apps
    exe = (apps.process_name(entry, spoken) or "").casefold()
    names = {normalize(n) for n in (spoken, apps.canonical(spoken), entry.name if entry else "")}
    names.discard("")

    def belongs(window: win.WindowInfo) -> bool:
        if (exe and window.exe.casefold() == exe) or normalize(window.exe) in names:
            return window.title != front.CHAT_TITLE  # it runs in your browser, but is Jarvis
        return any(
            fuzz.ratio(part, name) >= TITLE_MATCH
            for part in title_parts(window.title)
            for name in names
        )

    return belongs


async def app_windows(
    ctx: ToolContext, entry: AppEntry | None, spoken: str
) -> list[win.WindowInfo]:
    """Open windows that belong to the app, front to back."""
    belongs = owns(ctx, entry, spoken)
    return [w for w in await asyncio.to_thread(win.list_windows) if belongs(w)]


async def maybe_resolve(ctx: ToolContext, spoken: str) -> tuple[AppEntry | None, ToolError | None]:
    """Like resolve_app, but hands back the error instead of raising (the app may still be open
    under a name the index does not know)."""
    try:
        return await resolve_app(ctx, spoken), None
    except ToolError as exc:
        return None, exc


_THE_APP = re.compile(r"\s+app$", re.I)


async def _meant(ctx: ToolContext, spoken: str) -> tuple[AppEntry, str | None]:
    """The app that is meant, and the address to open in its place when it is a site.

    A browser can put a site in the Start menu as an app. Asked for by its name, it is a page, and
    belongs in the browser you use: "open YouTube" started Chrome here, with Brave the default
    (ADR-142). "The YouTube app" is still that app."""
    app = _THE_APP.sub("", spoken)
    entry = await ctx.services.apps.get(spoken)
    if entry is None and app != spoken:
        return await resolve_app(ctx, app), None
    entry = entry or await resolve_app(ctx, spoken)
    return entry, installed_site(entry.name) if entry.web_app else None


def _approved(entry: AppEntry, address: str | None) -> str:
    """The name to run with after approval: one that `_meant` reads the same way again."""
    return f"{entry.name} app" if entry.web_app and address is None else entry.name


async def own_windows(
    ctx: ToolContext, entry: AppEntry | None, spoken: str
) -> list[win.WindowInfo]:
    """The app's windows without your browser's: with YouTube in the tab you look at, the window's
    title says YouTube, and closing "YouTube" must not close the browser with all its tabs."""
    apps = ctx.services.apps
    exe = (apps.process_name(entry, spoken) or "").casefold()
    names = {normalize(n) for n in (spoken, apps.canonical(spoken), entry.name if entry else "")}

    def the_browser_itself(window: win.WindowInfo) -> bool:
        called = [*title_parts(window.title)[-1:], normalize(window.exe)]
        return window.exe.casefold() == exe or any(
            fuzz.ratio(part, name) >= TITLE_MATCH for part in called for name in names if name
        )

    windows = await app_windows(ctx, entry, spoken)
    return [w for w in windows if not front.has_tabs(w) or the_browser_itself(w)]


async def start_and_wait(
    ctx: ToolContext, entry: AppEntry, spoken: str, wait_s: float
) -> win.WindowInfo:
    """Start an app and wait for its first window."""
    await asyncio.to_thread(launch, entry)
    for _ in range(max(1, int(wait_s / 0.25))):
        await asyncio.sleep(0.25)
        windows = await app_windows(ctx, entry, spoken)
        if windows:
            return windows[0]
    raise ToolError(f"{entry.name} did not open a window within {wait_s:.0f} seconds.")


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PUBLIC, timeout_s=30)
async def open_app(ctx: ToolContext, name: str, new_window: bool = False) -> ToolResult:
    """Open an installed application program, for example Notepad, VS Code, Docker Desktop,
    or WhatsApp. If it is open already, this switches to it. Not for files, folders, documents,
    or websites, which open_url opens.

    Args:
        name: The app name as the user said it, for example "notepad", "vs code" or "docker".
        new_window: True only for "a new window" or "another one" of an app that is open.
    """
    entry, address = await _meant(ctx, name)
    if address is not None:
        return await _open_site(entry.name, address)
    there = await own_windows(ctx, entry, entry.name)
    if there and not new_window:
        shown = await front.bring(there[0])
        return ToolResult.success(
            data={"opened": entry.name, "already_open": True, "in_front": shown},
            speech=f"Switched to {entry.name}."
            if shown
            else f"{entry.name} is open.{front.BEHIND}",
        )
    before = {w.hwnd for w in there}
    started = time.perf_counter()
    await asyncio.to_thread(launch, entry)
    wait_s = ctx.settings.apps.open_wait_s
    while (elapsed := time.perf_counter() - started) < wait_s:
        await asyncio.sleep(front.POLL_S)
        windows = await own_windows(ctx, entry, entry.name)
        new = next((w for w in windows if w.hwnd not in before), None)
        if new is not None:
            seconds = round(time.perf_counter() - started, 1)
            shown = await front.bring(new)
            return ToolResult.success(
                data={"opened": entry.name, "seconds": seconds, "in_front": shown},
                speech=f"{entry.name} is open, in {seconds:g} seconds.{front.said(shown)}",
            )
        if before and windows and elapsed >= ALREADY_OPEN_S:
            shown = await front.bring(windows[0])
            return ToolResult.success(
                data={"opened": entry.name, "already_running": True, "in_front": shown},
                speech=f"{entry.name} was already open.{front.said(shown)}",
            )
    if wait_s == 0:
        return ToolResult.success(data={"opened": entry.name}, speech=f"Opening {entry.name}.")
    return ToolResult.success(
        data={"opened": entry.name, "seconds": None},
        speech=f"Opening {entry.name}. It has not shown a window after {wait_s:g} seconds.",
    )


@open_app.preparer
async def _prepare_open_app(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    entry, address = await _meant(ctx, args["name"])
    new = bool(args.get("new_window"))
    if address is None and not new and await own_windows(ctx, entry, entry.name):
        # Nothing new is started.
        return Prepared({"name": _approved(entry, address)}, f"Switch to {entry.name}")
    return _starting(ctx, entry, address, new)


def _starting(
    ctx: ToolContext, entry: AppEntry, address: str | None, new_window: bool = False
) -> Prepared:
    if address is not None:  # a page, like open_url, and no program of its own
        return Prepared({"name": entry.name}, f"Open {address} in the browser")
    risk, reason = app_risk(entry.name, ctx.settings.safety)
    name = _approved(entry, address)
    if new_window:
        args: dict[str, Any] = {"name": name, "new_window": True}
        return Prepared(args, f"Open a new {entry.name} window", risk, reason)
    return Prepared({"name": name}, f"Open {entry.name}", risk, reason)


async def _open_site(name: str, address: str) -> ToolResult:
    from jarvis.tools.web.tabs import open_page  # which needs this module

    shown = await open_page(address)
    return ToolResult.success(
        data={"opened": name, "address": address, "in_front": bool(shown)},
        speech=f"Opening {name} in your browser.{front.said(shown)}",
    )


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PUBLIC, timeout_s=30)
async def focus_app(ctx: ToolContext, name: str) -> ToolResult:
    """Switch to an app ("switch to", "go to", "bring up"): brings its open window to the front,
    or starts the app if it is not running.

    Args:
        name: The app name as the user said it, for example "vs code" or "whatsapp".
    """
    if _LAST_WINDOW.match(name):
        window = await _last_window()
        called = await ctx.services.apps.window_name(window.title, window.exe)
        if await asyncio.to_thread(win.focus_window, window.hwnd):
            return ToolResult.success(data={"focused": called}, speech=f"Switched to {called}.")
        raise ToolError(f"Windows did not let me bring {called} to the front.")
    entry = await ctx.services.apps.get(name)
    windows = await _to_switch_to(ctx, entry, name)
    if windows:
        if await asyncio.to_thread(win.focus_window, windows[0].hwnd):
            return ToolResult.success(
                data={"focused": windows[0].title}, speech=f"Switched to {name}."
            )
        raise ToolError(f"Windows did not let me bring {name} to the front.")
    if entry is None:
        raise ToolError(f"{name} is not open and is not an installed app I can start.")
    address = installed_site(entry.name) if entry.web_app else None
    if address is not None:
        return await _open_site(entry.name, address)
    before = await front.windows_now()
    await asyncio.to_thread(launch, entry)
    shown = await front.show(before, owns(ctx, entry, name), wait_s=ctx.settings.apps.open_wait_s)
    return ToolResult.success(
        data={"opened": entry.name, "in_front": bool(shown)},
        speech=f"{entry.name} wasn't open, so I'm opening it.{front.said(shown)}",
    )


_LAST_WINDOW = re.compile(r"^(?:the |my )?(?:last|previous|other) (?:window|app)$", re.I)


async def _last_window() -> win.WindowInfo:
    """The window you were in before the one in front: Windows keeps them in that order."""
    windows = [
        window
        for window in await asyncio.to_thread(win.list_windows)
        if not window.title.startswith(front.CHAT_TITLE)
    ][1:]
    for window in windows:
        if not await asyncio.to_thread(win.is_minimized, window.hwnd):
            return window
    if windows:
        return windows[0]
    raise ToolError("There is no other window open.")


async def _to_switch_to(
    ctx: ToolContext, entry: AppEntry | None, spoken: str
) -> list[win.WindowInfo]:
    """The app's own windows, or else the browser window that shows its site."""
    own = await own_windows(ctx, entry, spoken)
    return own or await app_windows(ctx, entry, spoken)


@focus_app.preparer
async def _prepare_focus_app(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    spoken = args["name"]
    if _LAST_WINDOW.match(spoken):
        window = await _last_window()
        called = await ctx.services.apps.window_name(window.title, window.exe)
        return Prepared(args={"name": "the last window"}, summary=f"Switch to {called}")
    entry, error = await maybe_resolve(ctx, spoken)
    windows = await _to_switch_to(ctx, entry, spoken)
    display = entry.name if entry else spoken
    if windows:
        return Prepared(args={"name": display}, summary=f"Switch to {display}")
    if entry is None:
        raise error or ToolError(f"{spoken} is not open.")
    if entry.web_app and (address := installed_site(entry.name)) is not None:
        return Prepared({"name": entry.name}, f"Open {address} in the browser")
    risk, reason = app_risk(entry.name, ctx.settings.safety)
    return Prepared(
        args={"name": entry.name},
        summary=f"Open {entry.name} (not running)",
        risk=risk,
        reason=reason,
    )


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PUBLIC, timeout_s=30)
async def close_app(ctx: ToolContext, name: str, this_window: bool = False) -> ToolResult:
    """Close an open app (like clicking its X button). Apps still ask about unsaved work.

    Args:
        name: The app name as the user said it, for example "notepad" or "calculator".
        this_window: True only for "close this window": the one in front, and not the app's others.
    """
    entry = await ctx.services.apps.get(name)
    windows = await own_windows(ctx, entry, name)
    if this_window:
        windows = windows[:1]
    if not windows:
        return ToolResult.success(data={"closed": 0}, speech=f"{name} is already closed.")
    for window in windows:
        await asyncio.to_thread(win.close_window, window.hwnd)
    remaining = windows
    for _ in range(8):  # up to 2 seconds for the windows to go away
        await asyncio.sleep(0.25)
        there = {window.hwnd for window in await own_windows(ctx, entry, name)}
        remaining = [window for window in windows if window.hwnd in there]
        if not remaining:
            break
    if remaining:
        return ToolResult.success(
            data={
                "closed": len(windows) - len(remaining),
                "still_open": [w.title for w in remaining],
            },
            speech=f"{name} is still open. It may be asking whether to save.",
        )
    return ToolResult.success(data={"closed": len(windows)}, speech=f"Closed {name}.")


@close_app.preparer
async def _prepare_close_app(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    spoken = args["name"]
    entry, error = await maybe_resolve(ctx, spoken)
    windows = await own_windows(ctx, entry, spoken)
    if not windows:
        if await app_windows(ctx, entry, spoken):
            raise ToolError(
                f"{spoken} is a tab in the browser, not a window of its own. Close the tab with "
                f"browser_tab, action close and tab '{spoken}'."
            )
        raise error or ToolError(f"{spoken} does not seem to be open.")
    display = entry.name if entry else spoken
    only = bool(args.get("this_window")) and len(windows) > 1
    windows = windows[:1] if only else windows
    count = f" ({len(windows)} windows)" if len(windows) > 1 else ""
    unsaved = [w.title for w in windows if looks_unsaved(w.title)]
    safe_list = {n.casefold() for n in ctx.settings.safety.safe_to_close}
    if unsaved:
        risk, reason = Risk.CONFIRM, f"Unsaved changes: {unsaved[0]}"
    elif display.casefold() in safe_list:
        risk, reason = Risk.SAFE, None
    else:
        risk, reason = (
            Risk.CONFIRM,
            "Closing apps asks first unless they are in safety.safe_to_close",
        )
    if only:
        args, count = {"name": display, "this_window": True}, " (only the window in front)"
    else:
        args = {"name": display}
    return Prepared(args=args, summary=f"Close {display}{count}", risk=risk, reason=reason)


async def _action_prepared(ctx: ToolContext, action: str, name: str) -> Prepared:
    """What the open or close will be when it runs, rated as if it ran now."""
    if action == "open":  # rated as a start, also when it is open now: it may not be by then
        return _starting(ctx, *await _meant(ctx, name))
    try:
        return await _prepare_close_app(ctx, {"name": name})
    except ToolError:
        entry = await resolve_app(ctx, name)  # not open yet: it may be by then
    safe = entry.name.casefold() in {n.casefold() for n in ctx.settings.safety.safe_to_close}
    return Prepared(
        args={"name": entry.name},
        summary=f"Close {entry.name}",
        risk=Risk.SAFE if safe else Risk.CONFIRM,
        reason=None if safe else "Closing apps asks first unless they are in safety.safe_to_close",
    )


def _due(ctx: ToolContext, in_minutes: float | None, at: str | None) -> float:
    now = ctx.services.reminders.clock()
    if in_minutes is not None:
        if in_minutes <= 0:
            raise ToolError("The time must be in the future.")
        return now + in_minutes * 60
    if at:
        later = _RELATIVE.match(" ".join(at.casefold().split()))
        if later is not None:  # the live test saw at="in 20 minutes"
            minutes = float(later["count"]) * (60 if later["unit"].startswith("h") else 1)
            return now + minutes * 60
        return parse_at(at, datetime.fromtimestamp(now)).timestamp()
    raise ToolError("Ask the user when: in how many minutes, or at what time.")


_RELATIVE = re.compile(
    r"^(?:in\s+)?(?P<count>\d+(?:\.\d+)?)\s*(?P<unit>minutes?|mins?|hours?|hrs?)(?:\s+from now)?$"
)


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, timeout_s=15)
async def schedule_app(
    ctx: ToolContext,
    action: Literal["open", "close"],
    name: str,
    in_minutes: float | None = None,
    at: str | None = None,
) -> ToolResult:
    """Open or close an app later, for "close Spotify in 20 minutes" or "open VS Code at 9".
    For right now, use open_app or close_app.

    Args:
        action: "open" or "close".
        name: The app name as the user said it, for example "spotify".
        in_minutes: Minutes from now, for "in 20 minutes" (an hour is 60).
        at: A clock time, for example "9 am", "17:30", or "tomorrow 9 am".
    """
    reminders = ctx.services.reminders
    due_at = _due(ctx, in_minutes, at)
    inner = await _action_prepared(ctx, action, name)
    # This call ran past the gate, so a confirm-level action has your yes for these exact
    # arguments; the scheduler hands that to the gate when the action runs (ADR-087).
    approved = inner.digest if inner.risk is Risk.CONFIRM else None
    plan = {"tool": f"{action}_app", "args": inner.args, "approved": approved}
    item = reminders.add("app", inner.summary, due_at, plan)
    when = said_at(item.due, reminders.now())
    note = "" if reminders.running else " Keep Jarvis running for it to happen."
    return ToolResult.success(
        data={"id": item.id, "action": inner.summary, "due": when},
        speech=f"I'll {inner.summary[:1].lower()}{inner.summary[1:]} {when}.{note}",
    )


@schedule_app.preparer
async def _prepare_schedule_app(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    due_at = _due(ctx, args.get("in_minutes"), args.get("at"))
    inner = await _action_prepared(ctx, args["action"], args["name"])
    when = said_at(datetime.fromtimestamp(due_at), ctx.services.reminders.now())
    return Prepared(
        args={**args, "name": inner.args["name"]},
        summary=f"{inner.summary} {when}",
        risk=inner.risk,
        reason=inner.reason,
    )
