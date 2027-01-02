"""Your own browser: its tabs, and pages opened in it (ADR-132, ADR-135, ADR-143).

Asked for a new tab, the model had no tool for it, switched to Brave, and called that done. Tabs
are the browser's own keyboard shortcuts, sent only while its window is in front, and the window's
title tells whether something really happened. A tab that is named ("the YouTube tab") is found in
the row of tabs, which Windows lists for every browser window. Titles say what you read and who
writes to you, so none of them is ever part of an answer.
"""

from __future__ import annotations

import asyncio
import logging
import re
import subprocess
import webbrowser
from dataclasses import dataclass
from functools import partial
from operator import attrgetter
from pathlib import Path
from typing import Any, Literal

from jarvis.platform import sendinput, uia, web_page
from jarvis.platform import windows as win
from jarvis.platform.browsers import default_browser, find_brave, find_program
from jarvis.platform.com import run_com
from jarvis.tools.apps import front
from jarvis.tools.apps.front import has_tabs
from jarvis.tools.apps.index import AppEntry
from jarvis.tools.apps.tools import resolve_app, start_and_wait
from jarvis.tools.base import Prepared, Risk, Sensitivity, ToolContext, ToolError, ToolResult
from jarvis.tools.naming import containing, spoken_position
from jarvis.tools.policy import app_risk
from jarvis.tools.registry import tool
from jarvis.tools.ui.guard import BROWSERS
from jarvis.tools.ui.keys import describe, parse_keys
from jarvis.tools.ui.tools import bring_forward, still_in_front
from jarvis.tools.web.addresses import installed_site, site_address

log = logging.getLogger(__name__)

TabAction = Literal[
    "new", "switch", "next", "previous", "reopen", "close", "back", "forward", "refresh", "private"
]
# How each browser is asked for a window that keeps no history.
_PRIVATE = {
    "chrome": "--incognito", "brave": "--incognito", "vivaldi": "--incognito",
    "msedge": "--inprivate", "opera": "--private", "firefox": "-private-window",
}  # fmt: skip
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


def start_with(program: Path, flag: str) -> None:
    subprocess.Popen([str(program), flag], close_fds=True)


async def chosen_browser(ctx: ToolContext, spoken: str) -> tuple[str, str, Risk, str | None]:
    """For a page: the browser's name, its executable, and whether opening it asks. With none named
    it is the one you told Jarvis to use (ADR-150). All empty means your default browser."""
    usual = ctx.services.memory.standing().browser
    if not spoken.strip() and not usual:
        return "", "", Risk.SAFE, None
    try:
        name, entry, exe = await _browser(ctx, spoken.strip() or usual)
    except ToolError:
        if spoken.strip():
            raise
        log.info("The browser for web pages is not installed any more; using the default one")
        return "", "", Risk.SAFE, None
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
    if exe == "claude":
        raise ToolError(
            "Claude has chats, not tabs of a browser. Use claude_chat, or ask the user to say "
            '"open the second chat" or its name.'
        )
    if exe not in BROWSERS:
        raise ToolError(f"{entry.name} is not a browser with tabs that I know.")
    return entry.name, entry, exe


async def _window(exe: str) -> win.WindowInfo | None:
    windows = await asyncio.to_thread(win.list_windows)
    return next((w for w in windows if has_tabs(w) and w.exe.casefold() == exe), None)


async def _title(hwnd: int) -> str | None:
    windows = await asyncio.to_thread(win.list_windows)
    return next((w.title for w in windows if w.hwnd == hwnd), None)


@dataclass(frozen=True)
class OpenTab:
    window: win.WindowInfo
    index: int  # its place in the row, from 0
    name: str
    selected: bool


async def find_tabs(spoken: str, exe: str = "") -> list[OpenTab]:
    """The open tabs that are meant: by part of their title, or by their place in the window you
    look at. The browser windows are searched from the front to the back."""
    windows = [
        w
        for w in await asyncio.to_thread(win.list_windows)
        if has_tabs(w) and exe in ("", w.exe.casefold())
    ]
    place = spoken_position(spoken)
    out: list[OpenTab] = []
    for window in windows[:1] if place else windows:
        try:
            shown = await run_com(web_page.tabs, window.hwnd)
        except uia.UIAError:
            continue
        out += [OpenTab(window, i, tab.name, tab.selected) for i, tab in enumerate(shown)]
    if place:
        index = place - 1 if place > 0 else len(out) - 1
        return out[index : index + 1] if out else []
    return containing(spoken, out, attrgetter("name"))


def _browser_name(window: win.WindowInfo) -> str:
    exe = window.exe.casefold()
    return NAMES.get(exe, exe.capitalize())


async def show_tab(tab: OpenTab) -> None:
    """Bring a tab's window to the front and show the tab. Raises when it does not come up."""
    await bring_forward(tab.window, _browser_name(tab.window))
    if tab.selected:
        return
    try:
        await run_com(web_page.select_tab, tab.window.hwnd, tab.index, tab.name)
        for _ in range(max(1, int(CHANGE_WAIT_S / POLL_S))):
            now = await run_com(web_page.tabs, tab.window.hwnd)
            if tab.index < len(now) and now[tab.index].selected:
                return
            await asyncio.sleep(POLL_S)
    except uia.UIAError as exc:
        raise ToolError(str(exc)) from exc
    raise ToolError(f"I found the tab in {_browser_name(tab.window)}, but it did not come up.")


def _next_of(found: list[OpenTab]) -> OpenTab:
    """The first one, or the one after the tab you look at: said again, it goes through them."""
    looking = next((i for i, tab in enumerate(found) if tab.selected), None)
    if looking is None or found[looking].window != found[0].window:
        return found[0]
    return found[(looking + 1) % len(found)]


def _the_tab(spoken: str) -> str:
    return f"tab {spoken}" if spoken.isdigit() else f"the {spoken.removeprefix('the ')} tab"


async def _switch(ctx: ToolContext, spoken: str, browser: str) -> ToolResult:
    exe = await browser_exe(ctx, browser)
    found = await find_tabs(spoken, exe)
    if found:
        chosen = _next_of(found)
        await show_tab(chosen)
        return ToolResult.success(
            data={"browser": _browser_name(chosen.window), "action": "switch", "tab": spoken},
            speech=f"Here is {_the_tab(spoken)}.",
        )
    address = _site(spoken)
    if address is None:
        raise ToolError(f"I can't find {_the_tab(spoken)}.")
    shown = await open_page(address, exe)
    return ToolResult.success(
        data={"action": "switch", "tab": spoken, "opened": address, "in_front": bool(shown)},
        speech=f"{spoken.capitalize()} was not open, so I opened it.{front.said(shown)}",
    )


def _site(spoken: str) -> str | None:
    return site_address(spoken.casefold()) or installed_site(spoken)


async def _one_to_close(spoken: str, exe: str) -> OpenTab:
    """The one tab that is meant. With several it is the one you look at, or none: a wrong tab
    that closes takes what you typed there with it."""
    found = await find_tabs(spoken, exe)
    if not found:
        raise ToolError(f"I can't find {_the_tab(spoken)}.")
    windows = await asyncio.to_thread(win.list_windows)
    first = next((w.hwnd for w in windows if has_tabs(w) and exe in ("", w.exe.casefold())), 0)
    looking = [tab for tab in found if tab.selected and tab.window.hwnd == first]
    if len(found) > 1 and not looking:
        raise ToolError(
            f"{len(found)} tabs match {spoken}. Go to the one you mean and say: close this tab."
        )
    return (looking or found)[0]


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PUBLIC, timeout_s=30)
async def browser_tab(
    ctx: ToolContext, action: TabAction = "new", tab: str = "", browser: str = ""
) -> ToolResult:
    """Work with the tabs of the user's own browser: open a new empty tab, go to an open tab by its
    name ("go to the YouTube tab"), go to the next or previous one, reopen the one closed last,
    close one, or go back, go forward, or refresh the page: "open a new tab in Brave", "next tab",
    "close this tab", "close the Gmail tab". To open a website or search in a new tab, use open_url
    or search_site, which make a tab of their own.

    Args:
        action: "new", "switch" (to an open tab by name), "next", "previous", "reopen", "close",
            "back", "forward", "refresh", or "private" (an incognito window).
        tab: Only for "switch" and "close": the site or words from the tab's title, for example
            "youtube", or its place, for example "2" or "last". Leave out for the current tab.
        browser: The browser if the user named one, for example "brave". Leave out otherwise.
    """
    if action == "switch":
        return await _switch(ctx, tab, browser)
    if action == "close" and tab:
        chosen = await _one_to_close(tab, await browser_exe(ctx, browser))
        await show_tab(chosen)
        return await _press(chosen.window, _browser_name(chosen.window), action)
    name, entry, exe = await _browser(ctx, browser)
    if action == "private":
        return await _private_window(name, exe)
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
    return await _press(window, name, action)


async def _private_window(name: str, exe: str) -> ToolResult:
    program = await asyncio.to_thread(find_brave if exe == "brave" else partial(find_program, exe))
    flag = _PRIVATE.get(exe)
    if program is None or flag is None:
        raise ToolError(f"I can't open a private window in {name}.")
    before = await front.windows_now()
    await asyncio.to_thread(start_with, program, flag)
    shown = await front.show(before, lambda w: has_tabs(w) and w.exe.casefold() == exe)
    return ToolResult.success(
        data={"browser": name, "action": "private", "in_front": bool(shown)},
        speech=f"Opened a private window in {name}.{front.said(shown)}",
    )


async def _press(window: win.WindowInfo, name: str, action: TabAction) -> ToolResult:
    """The browser's own shortcut for this, sent to its window, which is in front."""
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
    tab = " ".join(str(args.get("tab") or "").split())
    if tab.casefold() in _THIS_TAB:
        tab = ""
    if action == "switch" or (action == "close" and tab):
        return await _prepare_named(ctx, action, tab, str(args.get("browser") or ""))
    name, entry, exe = await _browser(ctx, str(args.get("browser") or ""))
    risk, reason = Risk.SAFE, None
    if await _window(exe) is None:
        if entry is None or action not in ("new", "private"):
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
        "private": f"Open a private window in {name}",
    }[action]
    return Prepared(
        args={"action": action, "browser": name}, summary=what, risk=risk, reason=reason
    )


_THIS_TAB = {"this", "current", "this tab", "current tab", "the current tab", "active", "it"}


async def _prepare_named(ctx: ToolContext, action: str, tab: str, spoken_browser: str) -> Prepared:
    """Before a tab is shown or closed by its name. Only the words that were said are repeated."""
    if not tab:
        raise ToolError("Ask the user which tab.")
    named = {} if spoken_browser.casefold().strip() in _ANY else {"browser": spoken_browser}
    exe = ""
    if named:
        name, _entry, exe = await _browser(ctx, spoken_browser)
        named = {"browser": name}
    args = {"action": action, "tab": tab, **named}
    if action == "switch":
        if not await find_tabs(tab, exe) and _site(tab) is None:
            raise ToolError(f"I can't find {_the_tab(tab)}.")
        return Prepared(args=args, summary=f"Go to {_the_tab(tab)}")
    found = await _one_to_close(tab, exe)
    return Prepared(
        args=args,
        summary=f"Close {_the_tab(tab)} in {_browser_name(found.window)}",
        risk=Risk.CONFIRM,
        reason="what you typed on that page would be lost",
    )
