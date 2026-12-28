"""Your own browser: its tabs, and pages opened in it (ADR-132, ADR-135).

Asked for a new tab, the model had no tool for it, switched to Brave, and called that done. Tabs
are the browser's own keyboard shortcuts, sent only while its window is in front, and the window's
title tells whether something really happened.
"""

from __future__ import annotations

import asyncio
import re
import subprocess
import webbrowser
from typing import Any, Literal

from jarvis.platform import sendinput
from jarvis.platform import windows as win
from jarvis.platform.browsers import default_browser, find_brave, find_program
from jarvis.tools.apps import front
from jarvis.tools.apps.index import AppEntry
from jarvis.tools.apps.tools import resolve_app, start_and_wait
from jarvis.tools.base import Prepared, Risk, Sensitivity, ToolContext, ToolError, ToolResult
from jarvis.tools.policy import app_risk
from jarvis.tools.registry import tool
from jarvis.tools.ui.guard import BROWSERS
from jarvis.tools.ui.keys import describe, parse_keys
from jarvis.tools.ui.tools import bring_forward, still_in_front

TabAction = Literal["new", "next", "previous", "reopen", "close", "back", "forward", "refresh"]
KEYS: dict[str, str] = {
    "new": "ctrl+t",
    "next": "ctrl+tab",
    "previous": "ctrl+shift+tab",
    "reopen": "ctrl+shift+t",
    "close": "ctrl+w",
    "back": "alt+left",
    "forward": "alt+right",
    "refresh": "f5",
}
DONE: dict[str, str] = {
    "new": "Opened a new tab in {}.",
    "next": "Next tab in {}.",
    "previous": "Previous tab in {}.",
    "reopen": "Reopened the tab in {}.",
    "close": "Closed the tab in {}.",
    "back": "Went back in {}.",
    "forward": "Went forward in {}.",
    "refresh": "Refreshed the page in {}.",
}
NAMES = {"brave": "Brave", "chrome": "Google Chrome", "msedge": "Microsoft Edge"}
CHANGE_WAIT_S = 2.0
POLL_S = 0.05
_BLANK = re.compile(r"^new (?:private |incognito |inprivate )?tab\b", re.I)
_ANY = {"", "browser", "the browser", "my browser", "web browser", "default browser"}


def has_tabs(window: win.WindowInfo) -> bool:
    """A normal browser window. A site opened as an app, like Jarvis's own chat window, runs in the
    same program but has no tabs, and its title does not end with the browser's name."""
    exe = window.exe.casefold()
    name = {"msedge": "edge"}.get(exe, exe)
    return exe in BROWSERS and (name == "arc" or name in window.title.casefold().split(" - ")[-1])


async def open_page(url: str, exe: str = "") -> bool | None:
    """Open a page in a tab of its own and bring the browser to the front (see front.show). It is
    the browser you named, or your default; one that runs gets a tab, not a second window."""
    before = await front.windows_now()
    name = await asyncio.to_thread(default_browser)
    if exe and exe != name:
        await asyncio.to_thread(open_in, exe, url)
        name = exe
    else:
        await asyncio.to_thread(webbrowser.open, url)
    return await front.show(before, lambda w: has_tabs(w) and name in (None, w.exe.casefold()))


def open_in(exe: str, url: str) -> None:
    program = find_brave() if exe == "brave" else find_program(exe)
    if program is None:
        raise ToolError(f"I can't find where {NAMES.get(exe, exe)} is installed.")
    if not url.startswith(("https://", "http://")):  # the browser would read it as a setting
        raise ToolError("Only http and https web addresses can be opened.")
    subprocess.Popen([str(program), url], close_fds=True)


async def chosen_browser(ctx: ToolContext, spoken: str) -> tuple[str, str, Risk, str | None]:
    """For a page: the browser's name, its executable, and whether opening it asks. All empty when
    none was named, which means your default browser."""
    if not spoken.strip():
        return "", "", Risk.SAFE, None
    name, entry, exe = await _browser(ctx, spoken)
    if entry is None or await _window(exe) is not None:
        return name, exe, Risk.SAFE, None
    return name, exe, *app_risk(entry.name, ctx.settings.safety)


async def browser_exe(ctx: ToolContext, name: str) -> str:
    """The executable for a browser that `chosen_browser` named before the call was approved."""
    return (await _browser(ctx, name))[2] if name else ""


async def _browser(ctx: ToolContext, spoken: str) -> tuple[str, AppEntry | None, str]:
    """The browser that is meant: what to call it, its app, and its executable's name. With no name
    it is the one in front, and with none open your default."""
    entry: AppEntry | None
    if spoken.casefold().strip() in _ANY:
        windows = [w for w in await asyncio.to_thread(win.list_windows) if has_tabs(w)]
        exe = windows[0].exe.casefold() if windows else None
        exe = exe or await asyncio.to_thread(default_browser) or "msedge"
        name = NAMES.get(exe, exe.capitalize())
        return name, await ctx.services.apps.get(name), exe
    entry = await resolve_app(ctx, spoken)
    exe = (ctx.services.apps.process_name(entry, spoken) or "").casefold()
    if exe not in BROWSERS:
        raise ToolError(f"{entry.name} is not a browser with tabs that I know.")
    return entry.name, entry, exe


async def _window(exe: str) -> win.WindowInfo | None:
    windows = await asyncio.to_thread(win.list_windows)
    return next((w for w in windows if has_tabs(w) and w.exe.casefold() == exe), None)


async def _title(hwnd: int) -> str | None:
    windows = await asyncio.to_thread(win.list_windows)
    return next((w.title for w in windows if w.hwnd == hwnd), None)


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PUBLIC, timeout_s=30)
async def browser_tab(ctx: ToolContext, action: TabAction = "new", browser: str = "") -> ToolResult:
    """Open a new empty tab in the user's own browser, go to the next or previous tab, reopen the
    one closed last, close the current one, or go back, go forward, or refresh the page: "open a
    new tab in Brave", "next tab", "close this tab". To open a website or search in a new tab, use
    open_url or search_site, which make a tab of their own.

    Args:
        action: "new", "next", "previous", "reopen", "close", "back", "forward", or "refresh".
        browser: The browser if the user named one, for example "brave". Leave out otherwise.
    """
    name, entry, exe = await _browser(ctx, browser)
    window = await _window(exe)
    if window is None:
        if entry is None or action != "new":
            raise ToolError(f"{name} is not open.")
        window = await start_and_wait(ctx, entry, name, ctx.settings.apps.open_wait_s)
        if _BLANK.match(window.title):  # a browser that starts empty shows a new tab already
            shown = await front.bring(window)
            return ToolResult.success(
                data={"browser": name, "action": action, "started": True},
                speech=f"{name} is open with a new tab.{front.said(shown)}",
            )
    await bring_forward(window, name)
    before = await _title(window.hwnd)
    combos = parse_keys(KEYS[action])
    for combo in combos:
        await still_in_front(window, name, "")
        await asyncio.to_thread(sendinput.press_combo, combo.modifier_vks, combo.vk)
    changed = await _changed(window.hwnd, before) if action != "refresh" else False
    # A new tab next to an empty one has the same title, so there the title proves nothing.
    unknown = action == "refresh" or (action == "new" and _BLANK.match(before or ""))
    if not changed and not unknown:
        only = " There may be only one tab." if action in ("next", "previous") else ""
        if action in ("back", "forward"):
            only = " There may be no page to go to."
        raise ToolError(
            f"I pressed {describe(combos)} in {name}, but the tab did not change.{only}"
        )
    return ToolResult.success(
        data={"browser": name, "action": action, "checked": changed},
        speech=DONE[action].format(name),
    )


async def _changed(hwnd: int, before: str | None) -> bool:
    """Whether the window shows something else now. Closing the last tab closes the window."""
    for _ in range(max(1, int(CHANGE_WAIT_S / POLL_S))):
        if await _title(hwnd) != before:
            return True
        await asyncio.sleep(POLL_S)
    return False


@browser_tab.preparer
async def _prepare_browser_tab(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    action = str(args.get("action") or "new")
    name, entry, exe = await _browser(ctx, str(args.get("browser") or ""))
    risk, reason = Risk.SAFE, None
    if await _window(exe) is None:
        if entry is None or action != "new":
            raise ToolError(f"{name} is not open.")
        risk, reason = app_risk(entry.name, ctx.settings.safety)
    elif action == "close":
        risk, reason = Risk.CONFIRM, "what you typed on that page would be lost"
    what = {
        "new": f"Open a new tab in {name}",
        "next": f"Go to the next tab in {name}",
        "previous": f"Go to the previous tab in {name}",
        "reopen": f"Reopen the last closed tab in {name}",
        "close": f"Close the current tab in {name}",
        "back": f"Go back a page in {name}",
        "forward": f"Go forward a page in {name}",
        "refresh": f"Refresh the page in {name}",
    }[action]
    return Prepared(
        args={"action": action, "browser": name}, summary=what, risk=risk, reason=reason
    )
