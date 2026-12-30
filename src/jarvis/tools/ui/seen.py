"""What a window looks like before and after a step: did anything happen? (ADR-153)

"Clicked Save" used to mean that Windows took the click. Now Jarvis looks at the window again: its
title, a dialog that opened, the names and states of its controls, its text, and a few thousand
bytes of its picture. The picture finds what has no name, such as a line in Paint. The controls
find what is too small for it, such as a word that changed.

It can say "nothing changed" with some certainty, but not the other way round: a video that plays
in the window changes it all the time. So a change is never taken as proof of the right one.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from dataclasses import dataclass, replace

from jarvis.platform import ocr, uia
from jarvis.platform import windows as win
from jarvis.platform.com import run_com
from jarvis.tools.base import ToolContext

log = logging.getLogger(__name__)

WAIT_S = 1.2  # an app that has not reacted by then is taken for one that did not
PAGE_WAIT_S = 3.0  # a page that loads takes longer
CHECK_S = 0.12
SLOW_READ_S = 0.7  # reading some pages takes seconds: then only their picture is compared
STRIDE = 97  # one pixel in so many: a few ten thousand in a large window
OWN_EDGE = 14  # pixels around the pressed control that do not count: a button looks pressed
SMALL = 30  # changed pixels that say nothing: a cursor that blinks, the frame of the last button
SMALL_ALONE = 6  # the same when the controls could not be read, and the picture is all there is

Area = tuple[int, int, int, int]


@dataclass(frozen=True)
class Look:
    window: win.WindowInfo
    front: int
    area: Area | None
    pixels: bytes  # one pixel in STRIDE, four bytes each; empty when there is no picture
    width: int
    content: tuple[object, ...] | None  # None: not read, it takes this window too long
    behind: Look | None = None  # of a dialog: the window that opened it, where "Replace All" works


def _picture(area: Area) -> tuple[bytes, int]:
    """Some pixels of the window and how wide it is. Empty when the screen cannot be captured."""
    try:
        raw, width, _height, _left, _top = ocr.grab(area)
    except Exception:
        log.debug("Could not take a picture to see whether it changed", exc_info=True)
        return b"", 0
    picked = memoryview(raw).cast("I")[::STRIDE] if len(raw) % 4 == 0 else memoryview(b"")
    return picked.tobytes(), width


def _summary(content: uia.WindowContent) -> tuple[object, ...]:
    controls = tuple((c.kind, c.name, c.occurrence, c.enabled, c.state) for c in content.controls)
    return controls, tuple(content.lines)


async def _content(hwnd: int, limit: int) -> tuple[object, ...] | None:
    try:
        content, _ = await run_com(uia.read_window, hwnd, limit)
    except uia.UIAError:
        return None
    return _summary(content)


async def look(
    ctx: ToolContext,
    window: win.WindowInfo,
    content: uia.WindowContent | None = None,
    *,
    read: bool = True,
) -> Look:
    """The window as it is now. `content`: what was just read from it, to save the time.
    `read=False`: only its picture, which is quicker."""
    area, pixels, width = None, b"", 0
    with contextlib.suppress(ocr.OcrError):
        area = await asyncio.to_thread(ocr.window_rect, window.hwnd)
        pixels, width = await asyncio.to_thread(_picture, area)
    summary = None
    if content is not None:
        summary = _summary(content)
    elif read:
        began = time.monotonic()
        summary = await _content(window.hwnd, ctx.settings.ui.read_max_chars)
        if time.monotonic() - began > SLOW_READ_S:
            summary = None
    front = await asyncio.to_thread(win.foreground_window)
    behind = None
    opener = await asyncio.to_thread(win.opener, window.hwnd)
    if opener and await asyncio.to_thread(win.is_open, opener):  # many apps own a hidden one
        title = await asyncio.to_thread(win.window_title, opener)
        behind = await look(ctx, replace(window, hwnd=opener, title=title), read=read)
    return Look(window, front, area, pixels, width, summary, behind)


async def changed(
    ctx: ToolContext, before: Look, *, own: Area | None = None, wait_s: float | None = None
) -> bool:
    """Whether the window is different from before, waiting a moment for a slow app. `own`: where
    the pressed control is. That it looks pressed does not count."""
    ends = time.monotonic() + (WAIT_S if wait_s is None else wait_s)
    while True:
        await asyncio.sleep(CHECK_S)
        if why := await _different(ctx, before, own):
            log.info("The window changed: %s", why)
            return True
        if time.monotonic() >= ends:
            return False


async def _different(ctx: ToolContext, before: Look, own: Area | None) -> str:
    """What is different, in a word for the log and never with what is on the screen, or ""."""
    if not await asyncio.to_thread(win.is_open, before.window.hwnd):
        return "it closed"
    if (await asyncio.to_thread(win.with_dialog, before.window)).hwnd != before.window.hwnd:
        return "a dialog opened"
    if await asyncio.to_thread(win.foreground_window) != before.front:
        return "another window is in front"
    if why := await _looks_different(ctx, before, own):
        return why
    if before.behind is not None and (why := await _looks_different(ctx, before.behind, own)):
        return f"behind the dialog, {why}"
    return ""


async def _looks_different(ctx: ToolContext, before: Look, own: Area | None) -> str:
    if await asyncio.to_thread(win.window_title, before.window.hwnd) != before.window.title:
        return "its title"
    area = before.area
    if area is not None and before.pixels:
        with contextlib.suppress(ocr.OcrError):
            area = await asyncio.to_thread(ocr.window_rect, before.window.hwnd)
        if area != before.area:
            return "it moved or has another size"
        pixels, _ = await asyncio.to_thread(_picture, area)
        enough = SMALL_ALONE if before.content is None else SMALL
        if pixels and _pixels_changed(before, pixels, own) > enough:
            return "its picture"
    if before.content is None:
        return ""
    after = await _content(before.window.hwnd, ctx.settings.ui.read_max_chars)
    return "its controls or text" if after is not None and after != before.content else ""


def _pixels_changed(before: Look, after: bytes, own: Area | None) -> int:
    """How many of the compared pixels are different, without those of the pressed control."""
    if len(after) != len(before.pixels):
        return SMALL + 1
    if after == before.pixels:
        return 0
    old, new = memoryview(before.pixels).cast("I"), memoryview(after).cast("I")
    left, top = before.area[:2] if before.area else (0, 0)
    count = 0
    for index, (was, now) in enumerate(zip(old, new, strict=True)):
        if was == now:
            continue
        if own is not None and before.width:
            y, x = divmod(index * STRIDE, before.width)
            if (
                own[0] - OWN_EDGE <= left + x <= own[2] + OWN_EDGE
                and own[1] - OWN_EDGE <= top + y <= own[3] + OWN_EDGE
            ):
                continue
        count += 1
        if count > SMALL:
            break
    return count
