"""A page that Jarvis filled in for you, and the one button that sends or saves it (ADR-159).

Gmail and Google Calendar open a new message or event with its fields filled in when their address
says so. Nothing is sent or saved by that. What counts afterwards is the page and not what Jarvis
wrote: you may have changed it, so the page is read, read out, and after your yes read again. Only
when it still says the same is its button pressed.
"""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit

from jarvis.platform import uia, web_page
from jarvis.platform import windows as win
from jarvis.platform.com import run_com
from jarvis.platform.web_page import Part
from jarvis.tools.apps.front import has_tabs
from jarvis.tools.base import ToolError
from jarvis.tools.ui.tools import bring_forward, still_in_front

PAGE_WAIT_S = 25.0  # Gmail takes its time, above all the first one of the day
GONE_WAIT_S = 12.0  # for a page that was sent or saved to go away
POLL_S = 0.4
SIGN_IN = "accounts.google.com"
MAX_ADDRESS = 2000  # Windows opens no longer one


@dataclass(frozen=True)
class PageForm:
    """What a page has when it is the one that is meant."""

    site: str
    host: str
    needs: dict[str, re.Pattern[str]]  # the fields that have to be there, by their label
    button: re.Pattern[str]
    may: dict[str, re.Pattern[str]]  # and those that are read when they are


@dataclass(frozen=True)
class Filled:
    window: win.WindowInfo
    values: dict[str, str]
    parts: tuple[Part, ...]

    def before(self, label: re.Pattern[str]) -> list[Part]:
        """The parts of the page above the field with this label."""
        end = next(i for i, part in enumerate(self.parts) if _is_field(part, label))
        return list(self.parts[:end])


def _is_field(part: Part, label: re.Pattern[str]) -> bool:
    return part.kind in ("field", "combo box", "document") and bool(label.search(part.name))


async def _browser_window() -> win.WindowInfo | None:
    return next((w for w in await asyncio.to_thread(win.list_windows) if has_tabs(w)), None)


async def shown(form: PageForm) -> Filled | None:
    """The page as it stands in the browser window you look at, or None when it is another one."""
    window = await _browser_window()
    if window is None:
        return None
    try:
        address = await run_com(web_page.address, window.hwnd)
        if urlsplit(address).hostname == SIGN_IN:
            raise ToolError(
                f"{form.site} wants you to sign in first. Do that on the page that is open, "
                "then say it again."
            )
        if urlsplit(address).hostname != form.host:
            return None
        parts = await run_com(web_page.parts, window.hwnd)
    except uia.UIAError:
        return None
    values: dict[str, str] = {}
    for name, label in {**form.needs, **form.may}.items():
        found = next((part for part in parts if _is_field(part, label)), None)
        if found is not None:
            values[name] = " ".join(found.value.split())
        elif name in form.needs:
            return None
    if not any(part.kind == "button" and form.button.search(part.name) for part in parts):
        return None
    return Filled(window, values, tuple(parts))


async def wait_for(form: PageForm, right: Callable[[Filled], bool]) -> Filled | None:
    """The page once it is there and shows what it should. None when that does not happen."""
    ends = time.monotonic() + PAGE_WAIT_S
    while True:
        found = await shown(form)
        if found is not None and right(found):
            return found
        if time.monotonic() >= ends:
            return None
        await asyncio.sleep(POLL_S)


async def looked_at(form: PageForm, what: str) -> Filled:
    """The page you are asked about. It has to be the one in front of the browser."""
    window = await _browser_window()
    if window is not None:
        await bring_forward(window, "the browser")
    found = await wait_for_a_moment(form)
    if found is None:
        raise ToolError(f"I can't see {what} in your browser, so I did nothing.")
    return found


async def wait_for_a_moment(form: PageForm) -> Filled | None:
    """A browser lists its page only a moment after it was brought to the front."""
    for _ in range(4):
        found = await shown(form)
        if found is not None:
            return found
        await asyncio.sleep(POLL_S)
    return None


async def press(form: PageForm, page: Filled) -> bool:
    """Press the page's button. True when the page went away, which is what being sent looks
    like; False when it is still there and somebody has to look."""
    await still_in_front(page.window, form.site, "")
    try:
        await run_com(web_page.press_button, page.window.hwnd, form.button)
    except uia.UIAError as exc:
        raise ToolError(f"I couldn't press the button in {form.site}: {exc}") from exc
    ends, gone = time.monotonic() + GONE_WAIT_S, 0
    while time.monotonic() < ends:
        await asyncio.sleep(POLL_S)
        gone = gone + 1 if await _left(form, page.window) else 0
        if gone == 2:  # not only while the page is being drawn anew
            return True
    return False


async def _left(form: PageForm, window: win.WindowInfo) -> bool:
    """Whether the window shows something else now. A page that cannot be read says nothing."""
    try:
        address = await run_com(web_page.address, window.hwnd)
        parts = await run_com(web_page.parts, window.hwnd)
    except uia.UIAError:
        return False
    if urlsplit(address).hostname != form.host:
        return bool(address)
    return bool(parts) and not all(
        any(_is_field(part, label) for part in parts) for label in form.needs.values()
    )
