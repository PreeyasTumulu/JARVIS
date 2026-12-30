"""Put what Jarvis just opened in front of the user (ADR-131).

Windows keeps a window that a background program opens behind the one in use, and Jarvis is always
a background program: "open File Explorer" opened it where nobody could see it. So every tool that
opens something notes the windows before, opens it, and then brings the new one forward.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable

from jarvis.platform import windows as win
from jarvis.tools.ui.guard import BROWSERS

SHOW_S = 4.0  # how long to look for the window of what was opened
SAME_S = 1.5  # nothing new or changed this soon: it was open already, so show that
RENAMED_S = 0.4  # a new window counts at once, one with a new title only after this
POLL_S = 0.1
BEHIND = " Windows kept it behind your other windows."

CHAT_TITLE = "Jarvis chat"  # of server/ui/chat.html, and the whole title when it runs as an app

Belongs = Callable[[win.WindowInfo], bool]
Before = dict[int, str]  # window handle to title


def has_tabs(window: win.WindowInfo) -> bool:
    """A normal browser window. A site opened as an app, like Jarvis's own chat window, runs in the
    same program but has no tabs, and its title does not end with the browser's name."""
    exe = window.exe.casefold()
    name = {"msedge": "edge"}.get(exe, exe)
    return exe in BROWSERS and (name == "arc" or name in window.title.casefold().split(" - ")[-1])


def runs_alone(site: str) -> bool:
    """Whether a site is open in a window of its own, as an app that a browser made of it."""
    return any(
        window.exe.casefold() in BROWSERS
        and not has_tabs(window)
        and site.casefold() in window.title.casefold().split(" - ")
        for window in win.list_windows()
    )


def in_front() -> win.WindowInfo | None:
    """The window you are looking at: the first one that is not Jarvis's own chat."""
    return next((w for w in win.list_windows() if not w.title.startswith(CHAT_TITLE)), None)


async def windows_now() -> Before:
    return {w.hwnd: w.title for w in await asyncio.to_thread(win.list_windows)}


async def bring(window: win.WindowInfo) -> bool:
    return await asyncio.to_thread(win.focus_window, window.hwnd)


async def show(
    before: Before, belongs: Belongs, *, any_new: bool = False, wait_s: float | None = None
) -> bool | None:
    """Find the window of what was just opened and bring it to the front. True when it is there,
    False when Windows refused, None when no window appeared.

    A browser or an editor opens a page or a file in a window it already has, so a window that
    changed its title counts too. `any_new`: take any new window, for a file whose app is unknown.
    """
    started = time.perf_counter()
    limit = SHOW_S if wait_s is None else wait_s
    while True:
        windows = await asyncio.to_thread(win.list_windows)
        waited = time.perf_counter() - started
        mine = [w for w in windows if belongs(w)]
        new = [w for w in mine if w.hwnd not in before]
        if not new and any_new:
            new = [w for w in windows if w.hwnd not in before]
        if not new and waited >= min(RENAMED_S, limit):
            new = [w for w in mine if before.get(w.hwnd) != w.title]
        if not new and waited >= min(SAME_S, limit):
            new = mine
        if new:
            return await bring(new[0])
        if waited >= limit:
            return None
        await asyncio.sleep(POLL_S)


def said(shown: bool | None) -> str:
    """What to add to the answer: nothing, unless Windows kept the window in the background."""
    return BEHIND if shown is False else ""
