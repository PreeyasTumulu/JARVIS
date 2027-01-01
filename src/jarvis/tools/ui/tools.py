"""Generic UI automation tools: type, click, press keys, and read a window or the screen.

These are for apps without a dedicated tool. Each call names the app; Jarvis finds its window,
brings it to the front, and checks that it is still in front before every burst of typing, so text
never lands in whatever window you happen to click on meanwhile. Window reading and control lookup
use UI Automation on the COM thread (platform/uia.py); keystrokes use SendInput. Where UI
Automation sees nothing, Windows OCR reads the pixels (platform/ocr.py, ADR-067): reading falls
back to it by itself, and a click on text found only that way always asks first.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass, replace
from operator import attrgetter
from typing import Any, Literal

from jarvis.platform import ocr, sendinput, uia, web_page
from jarvis.platform import windows as win
from jarvis.platform.com import run_com
from jarvis.tools.apps import front
from jarvis.tools.apps.index import AppEntry
from jarvis.tools.apps.tools import app_windows, maybe_resolve, start_and_wait
from jarvis.tools.base import (
    Prepared,
    Risk,
    SeenError,
    Sensitivity,
    ToolContext,
    ToolError,
    ToolResult,
)
from jarvis.tools.naming import clean, pick, spoken_position
from jarvis.tools.policy import app_risk
from jarvis.tools.registry import tool
from jarvis.tools.secrets import hide_secrets
from jarvis.tools.ui import guard, seen
from jarvis.tools.ui.keys import describe, parse_keys

log = logging.getLogger(__name__)

CHUNK_CHARS = 24  # focus is re-checked between bursts this long
MAX_TEXT_CHARS = 2000  # typing runs at about 75 characters a second (sendinput.py)
LISTED_CONTROLS = 40
READBACK_DELAY_S = 0.3  # let the app show what was typed before reading it back
FIELD_KINDS = {"field", "document", "combo box"}
PASSWORD_REASON = "that is a password field, and Jarvis never types into those"
# How the window you look at is named, when no app is.
IN_FRONT = {"", "front", "this", "this app", "this window", "the window in front", "current"}
IN_FRONT |= {"active window", "the active window", "current window", "the current window", "here"}
NOTCHES_A_PAGE = 6
ALL_THE_WAY = 600  # browsers take these at once, Notepad a few lines at a time, so again and again
FAR_ROUNDS = 5  # about six seconds
VIEW_STEP = 389  # compare every so many bytes of a window's picture: quick, and every color
VIEW_CHANGED = 4  # a blinking cursor changes one or two of them
SCROLL_SHOWS_S = 0.15
OCR_PREFIX = "ocr:"  # a click target found by reading the screen, not by UI Automation
PAGE_LISTS_S = 4.0
BOX_CHARS = 200  # more than that is not a box in a form, and is not replaced
FRONT_WAIT_S = 0.6  # Windows says for a moment that no window is in front while the focus moves
NOT_THERE = "There is nothing called"  # after a rule, the task runner looks further (core/graph.py)
CLICKED = {"left": "clicked", "right": "right-clicked", "double": "double-clicked"}
SWITCHES = {"on", "off"}
# These change something you cannot see, so a window that stays the same says nothing.
QUIET_KEYS = {"Ctrl+C", "Ctrl+S", "Ctrl+A", "Ctrl+Insert", "Escape"}
# These only move the cursor, which is a line one pixel wide.
_CURSOR_KEYS = {"Home", "End", "Up", "Down", "Left", "Right", "Page Up", "Page Down", "Tab"}


@dataclass(frozen=True)
class Target:
    app: str  # display name: the installed app's name, or what the user said
    window: win.WindowInfo | None  # front-most window, None when the app has to be started
    entry: AppEntry | None


async def find_target(ctx: ToolContext, spoken: str, *, may_start: bool) -> Target:
    if spoken.casefold().strip() in IN_FRONT:
        window = await asyncio.to_thread(front.in_front)
        if window is None:
            raise ToolError("No window is open.")
        spoken = await ctx.services.apps.window_name(window.title, window.exe)
    entry, error = await maybe_resolve(ctx, spoken)
    windows = await app_windows(ctx, entry, spoken)
    display = entry.name if entry else spoken
    if windows:
        return Target(display, await asyncio.to_thread(win.with_dialog, windows[0]), entry)
    if entry is None:
        raise error or ToolError(f"{spoken} is not open.")
    if not may_start:
        raise ToolError(f"{display} is not open. Open it first with open_app.")
    return Target(display, None, entry)


def ui_rating(ctx: ToolContext, target: Target) -> tuple[Risk, str | None]:
    exe = target.window.exe if target.window else ""
    if not exe and target.entry is not None:
        exe = ctx.services.apps.process_name(target.entry, target.app) or ""
    granted = ctx.grant is not None and ctx.grant.covers(target.app, exe)
    rating = guard.app_ui_risk(target.app, exe, ctx.settings.safety, granted=granted)
    if target.window is None:
        rating = guard.combine(rating, app_risk(target.app, ctx.settings.safety))
    return rating


async def live_window(ctx: ToolContext, app: str, *, start: bool = False) -> win.WindowInfo:
    """The app's front-most window at run time (it may have changed since the confirmation), or
    the dialog it has open."""
    entry = await ctx.services.apps.get(app)
    windows = await app_windows(ctx, entry, app)
    if windows:
        return await asyncio.to_thread(win.with_dialog, windows[0])
    if start and entry is not None:
        return await start_and_wait(ctx, entry, app, ctx.settings.ui.window_wait_s)
    raise ToolError(f"{app} is no longer open.")


async def bring_forward(window: win.WindowInfo, app: str) -> None:
    if await asyncio.to_thread(sendinput.out_of_reach, window.pid):
        raise ToolError(
            f"{app} is running as administrator, so Windows does not let Jarvis control it."
        )
    if not await asyncio.to_thread(win.focus_window, window.hwnd):
        raise ToolError(f"Windows did not let me bring {app} to the front, so I did nothing.")


async def still_in_front(window: win.WindowInfo, app: str, done: str) -> None:
    """While the cursor moves within a dialog, Windows names the window behind it for a moment, or
    none. That is waited for. A window of another program in front ends it at once."""
    ends = time.monotonic() + FRONT_WAIT_S
    while (front := await asyncio.to_thread(win.foreground_window)) != window.hwnd:
        own = front and await asyncio.to_thread(win.same_family, front, window.hwnd)
        if (front and not own) or time.monotonic() >= ends:
            log.info("%s should be in front, but a %r is", app, win.class_name(front))
            raise ToolError(f"{app} stopped being the active window{done}, so I stopped there.")
        await asyncio.sleep(0.05)


async def not_covered(window: win.WindowInfo, name: str, spot: tuple[int, int]) -> None:
    """The mouse presses whatever lies at a point, also a window that always stays on top."""
    if not await asyncio.to_thread(win.reaches, window.hwnd, *spot):
        raise ToolError(f"Another window covers {name}, so I did not click there.")


async def front_after_focus(window: win.WindowInfo, app: str) -> win.WindowInfo:
    """The window that has the keys once a field was focused: this one, or its own dialog. A field
    of the Replace dialog is a part of Notepad's window for UI Automation, and putting the cursor
    there brings the dialog forward. Jarvis took that for another program and stopped. Until then
    Windows can name the window behind the dialog, so the one with the cursor is waited for."""
    ends = time.monotonic() + FRONT_WAIT_S
    while True:
        front = await asyncio.to_thread(win.foreground_window)
        own = front and await asyncio.to_thread(win.same_family, front, window.hwnd)
        late = time.monotonic() >= ends
        if own and (late or await run_com(uia.window_with_cursor) in (0, front)):
            return replace(window, hwnd=front)
        if late:
            other = await asyncio.to_thread(win.process_name, win.window_pid(front))
            log.info("%s should be in front, but %r is", app, other)
            raise ToolError(f"{app} stopped being the active window, so I stopped there.")
        await asyncio.sleep(0.05)


async def read_window_lines(ctx: ToolContext, window: win.WindowInfo) -> list[str]:
    try:
        content, _ = await run_com(uia.read_window, window.hwnd, ctx.settings.ui.read_max_chars)
    except uia.UIAError as exc:
        raise ToolError(str(exc)) from exc
    return content.lines


def step_risk(ctx: ToolContext, target: Target, *, enter: bool) -> tuple[Risk, str | None]:
    """An extra check for the steps of operate_app: an Enter that could submit something."""
    if ctx.grant is None or not enter or target.window is None:
        return Risk.SAFE, None
    return guard.enter_risk(target.window.exe)


_whole_page: list[tuple[int, str]] = []  # the last page that a browser had listed to its end


async def page_shows(window: win.WindowInfo) -> None:
    """Wait a moment for a browser to list its page, all of it when the page is new: the rest that
    came after a click was taken for what the click did. After that, what is there is read."""
    if not is_browser(window.exe):
        return
    page, before = (window.hwnd, window.title), 0
    ends = time.monotonic() + PAGE_LISTS_S
    while time.monotonic() < ends:
        now = 0
        with contextlib.suppress(uia.UIAError):
            now = await run_com(web_page.listed, window.hwnd)
        if now and (now == before or page in _whole_page):
            break
        before = now
        await asyncio.sleep(0.2)
    _whole_page[:] = [page]


async def read_content(ctx: ToolContext, window: win.WindowInfo) -> uia.WindowContent:
    await page_shows(window)
    try:
        content, _ = await run_com(uia.read_window, window.hwnd, ctx.settings.ui.read_max_chars)
    except uia.UIAError as exc:
        raise ToolError(str(exc)) from exc
    return content


async def read_controls(ctx: ToolContext, window: win.WindowInfo) -> list[uia.Control]:
    return (await read_content(ctx, window)).controls


_JOINS = {"in", "of", "for", "to", "on", "from", "under", "with", "my", "this", "that", "and"}


def name_words(text: str) -> set[str]:
    """The words that tell a control apart, without "the", "button", or "in"."""
    return set(re.findall(r"[\w%]+", clean(text))) - _JOINS


def placed(controls: Sequence[uia.Control], wanted: str) -> list[uia.Control]:
    """The controls that these words name together with what they belong to: "save the work
    address" is the Save button of Work address, "add the blue mug to the basket" the Add to
    basket button of the blue mug."""
    words = name_words(wanted)
    found = []
    for control in controls:
        own = name_words(control.name)
        rest = words - own
        if control.where and own and own <= words and rest and rest <= name_words(control.where):
            found.append(control)
    return found


class SeveralError(SeenError):
    """The name fits more than one control, so the user has to say which."""


class NotFoundError(SeenError):
    """No control has that name."""


def match_control(
    controls: list[uia.Control], wanted: str, app: str, *, fields: bool = False
) -> uia.Control:
    """The control the user means: by its name, by its name and what it belongs to, or by its
    place among several ("the second Save"). Exact names win; otherwise a clear fuzzy best. With
    several of the same name it asks, and does not take the first (ADR-154)."""
    pool = [c for c in controls if (c.kind in FIELD_KINDS if fields else c.kind != "list")]
    known = placed(pool, wanted)
    if len(known) == 1 and not any(clean(c.name) == clean(wanted) for c in pool):
        return known[0]
    first, _, rest = wanted.strip().removeprefix("the ").partition(" ")
    place = spoken_position(first) if rest and not first.isdigit() else None
    if place is not None:
        same = [c for c in pool if clean(c.name) == clean(rest)]
        if len(same) >= abs(place):
            return same[place if place < 0 else place - 1]
    if not any(clean(c.name) == clean(wanted) for c in pool):
        # "Word Wrap in the Format menu", with only one Word Wrap: where it is adds nothing.
        for cut in re.finditer(r"\s(?:in|on|of|from|under)\s", wanted):
            same = [c for c in pool if clean(c.name) == clean(wanted[: cut.start()])]
            if len(same) == 1:
                return same[0]
    best, rival = pick(wanted, pool, attrgetter("name"))
    if best is not None:
        same = [c for c in pool if c.kind == best.kind and clean(c.name) == clean(best.name)]
        same = [c for c in same if c.enabled] or same
        places = list(dict.fromkeys(c.where for c in same if c.where))
        if len(same) > 1 and len(places) > 1:
            some = ", ".join(f"'{best.name} in {where}'" for where in places[:5])
            raise SeveralError(
                f"There are {len(same)} called '{best.name}' in {app}: {some}. Ask the user "
                "which one, or name it like that if they said which."
            )
        best = same[0] if rival is None else best
    if best is None:
        what = "field" if fields else "control"
        some = ", ".join([c.name for c in pool if c.name][:8]) or "nothing with a name"
        raise NotFoundError(
            f"There is no {what} called '{wanted}' in {app}. Some that are: {some}."
        )
    if rival is not None:
        raise SeveralError(
            f"'{wanted}' could be the {best.label} or the {rival.label} in {app}. "
            "Ask the user which one."
        )
    return best


def match_box(
    controls: list[uia.Control], wanted: str, app: str, exe: str, said: str = ""
) -> uia.Control:
    """The box to type in. When there is only one, that is the one, also when the model made up a
    name for it: it wanted the field "Done" of Notepad. `said`: your words. A box that you named
    yourself has to be there."""
    try:
        return match_control(controls, wanted, app, fields=True)
    except NotFoundError:
        boxes = [c for c in controls if c.kind in FIELD_KINDS]
        made_up = bool(said) and not set(clean(wanted).split()) & set(clean(said).split())
        only = len(boxes) == 1 and (made_up or boxes[0].kind == "document")
        if only and not is_browser(exe):
            return boxes[0]
        raise


def is_browser(exe: str) -> bool:
    return exe.casefold().removesuffix(".exe") in guard.BROWSERS


async def ocr_window(window: win.WindowInfo, app: str) -> list[ocr.Line]:
    """The window's text as Windows OCR reads it; the window is brought to the front first,
    because whatever covers it is what gets read."""
    await bring_forward(window, app)
    await asyncio.sleep(0.15)  # let it repaint in front
    try:
        rect = await asyncio.to_thread(ocr.window_rect, window.hwnd)
        return await ocr.read(rect)
    except ocr.OcrError as exc:
        raise ToolError(str(exc)) from exc


def ocr_spot(lines: list[ocr.Line], wanted: str, app: str) -> ocr.Spot:
    best, rival = ocr.find(lines, wanted)
    if best is None:
        raise ToolError(
            f"I couldn't find '{wanted}' anywhere in {app}, even by reading the screen."
        )
    if rival is not None:
        raise ToolError(
            f"'{wanted}' appears more than once in {app}. Ask the user which one (top, bottom, "
            "left, or right)."
        )
    return best


def _preview(text: str, limit: int = 80) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 3] + "..."


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PUBLIC, timeout_s=60)
async def type_text(ctx: ToolContext, app: str, text: str, field: str | None = None) -> ToolResult:
    """Type text into an app, for example "type hello world in Notepad". Types at the cursor and
    starts the app if it is not open. It does not press Enter or Send.

    Args:
        app: The app to type in, as the user said it, for example "notepad".
        text: The exact text to type.
        field: Only if the user named one: the box to type in, for example "Search" or "To".
    """
    window = await live_window(ctx, app, start=True)
    await bring_forward(window, app)
    wanted = None
    if field:
        wanted = match_box(await read_controls(ctx, window), field, app, window.exe, ctx.said)
    elif ctx.grant is not None:
        await _one_place(ctx, window)
    target, area = await _cursor_in(ctx, window, wanted)
    front = await front_after_focus(window, app)
    before = await seen.look(ctx, window, read=False)
    had = await text_in_focus(window)
    flat = text.replace("\r\n", "\n").replace("\r", "\n")
    _along(ctx, area, flat)
    for start in range(0, len(flat), CHUNK_CHARS):
        done = f" after {start} characters" if start else ""
        await still_in_front(front, app, done)
        await asyncio.to_thread(sendinput.type_unicode, flat[start : start + CHUNK_CHARS])
    # Read the field back: some apps drop characters (sendinput.py), and saying so beats guessing.
    await asyncio.sleep(READBACK_DELAY_S)
    now = await text_in_focus(window)
    data: dict[str, Any] = {"app": app, "typed_chars": len(flat), "into": target.label}
    data["checked"] = bool(now)  # some apps do not expose their text
    if (now == had if now else before.pixels) and not await seen.changed(ctx, before):
        data["changed"] = False
        return ToolResult.success(
            data=data, speech=f"I typed it in {app}, but I see no change there. Have a look."
        )
    if not now:
        return ToolResult.success(data=data, speech=f"Typed it in {app}.")
    if _lines(flat) not in _lines(now):
        data["matches"] = False
        return ToolResult.success(
            data=data,
            speech=f"I typed it in {app}, but the text there doesn't match, so the app may have "
            "dropped some characters. Please check it.",
        )
    return ToolResult.success(data=data, speech=f"Typed it in {app}.")


async def _show_at(ctx: ToolContext, area: tuple[int, int, int, int] | None) -> None:
    """Send the orb to what is about to be pressed. Only a picture: your own mouse stays put."""
    if ctx.services.pointer is not None and area is not None:
        await ctx.services.pointer.point(*middle(area))


def _tap(ctx: ToolContext) -> None:
    if ctx.services.pointer is not None:
        ctx.services.pointer.tap()


LEAD = 22  # the orb goes ahead of the text, not on top of it
LETTER = 0.4  # how wide a letter is, as a share of its line's height


async def _cursor_in(
    ctx: ToolContext, window: win.WindowInfo, field: uia.Control | None
) -> tuple[uia.Control, tuple[int, int, int, int] | None]:
    """Put the cursor in a box, never one for a password, and send the orb there. The flight takes
    up to half a second, long enough for you to click somewhere else, so it is made sure again."""

    async def put() -> uia.Control:
        try:
            target = await run_com(uia.focus_field, window.hwnd, field)
        except uia.UIAError as exc:
            raise ToolError(str(exc)) from exc
        if target.password:
            raise ToolError(f"Blocked: {PASSWORD_REASON}.")
        return target

    target = await put()
    area = await _to_the_text(ctx, window)
    return (target if area is None else await put()), area


async def _to_the_text(
    ctx: ToolContext, window: win.WindowInfo
) -> tuple[int, int, int, int] | None:
    """Send the orb to where the text will appear, when the app says where that is."""
    if ctx.services.pointer is None:
        return None
    area = await run_com(uia.typing_area, window.hwnd)
    if area is not None:
        await ctx.services.pointer.point(area[0] + LEAD, middle(area)[1])
    return area


def _along(ctx: ToolContext, area: tuple[int, int, int, int] | None, text: str) -> None:
    """The orb rides along with the first line of what is typed."""
    if ctx.services.pointer is None or area is None:
        return
    letters = len(text.split("\n", 1)[0])
    end = min(area[2], area[0] + round(letters * (area[3] - area[1]) * LETTER))
    ctx.services.pointer.ride(end + LEAD, letters * sendinput.CHAR_PAUSE_S)


async def _one_place(ctx: ToolContext, window: win.WindowInfo) -> None:
    """In a task nobody watches where the cursor is. With several boxes and none of them chosen,
    the text would land in the first one, which in a browser is the address."""
    with contextlib.suppress(uia.UIAError):
        now = await run_com(uia.focused_control, window.hwnd)
        if now is not None and now.kind in FIELD_KINDS:
            return
    controls = await read_controls(ctx, window)
    boxes = [c.name for c in controls if c.kind == "field" and c.name and not c.password]
    # Notepad's text is a document too. A web page is one that nobody can write in.
    editor = not is_browser(window.exe) and any(c.kind == "document" for c in controls)
    if len(boxes) > 1 and not editor:
        raise SeenError(f"There are several boxes: {', '.join(boxes[:6])}. Say which one.")


async def text_in_focus(window: win.WindowInfo) -> str | None:
    """What the box with the cursor shows, or None when the app does not say."""
    try:
        return await run_com(uia.focused_text, window.hwnd)
    except uia.UIAError:
        return None


def _lines(text: str) -> str:
    """Text as apps hand it back: any newline style, no outer whitespace."""
    return " ".join(text.replace("\r\n", "\n").replace("\r", "\n").split())


@type_text.preparer
async def _prepare_type_text(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    text: str = args["text"]
    if not text:
        raise ToolError("There is no text to type.")
    if len(text) > MAX_TEXT_CHARS:
        raise ToolError(f"That is more than {MAX_TEXT_CHARS} characters to type.")
    target = await find_target(ctx, args["app"], may_start=True)
    risk, reason = guard.combine(
        ui_rating(ctx, target), step_risk(ctx, target, enter="\n" in text or "\r" in text)
    )
    field = args.get("field") or None
    where = f"the {field} field of {target.app}" if field else target.app
    if target.window is not None:
        try:
            if field:
                controls = await read_controls(ctx, target.window)
                exe = target.window.exe
                spot: uia.Control | None = match_box(controls, field, target.app, exe, ctx.said)
            else:
                spot = await run_com(uia.focused_control, target.window.hwnd)
        except uia.UIAError as exc:
            raise ToolError(str(exc)) from exc
        if spot is not None and spot.password:
            risk, reason = Risk.BLOCKED, PASSWORD_REASON
        if field and spot is not None:
            field = named_for_later(spot)
            place = f" in {spot.where}" if spot.where else ""
            where = f"the {spot.name} field{place} of {target.app}"
    opening = "" if target.window else f" (opening {target.app} first)"
    return Prepared(
        args={"app": target.app, "text": text, "field": field},
        summary=f'Type "{_preview(text)}" in {where}{opening}',
        risk=risk,
        reason=reason,
    )


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PUBLIC, timeout_s=30)
async def click(
    ctx: ToolContext, app: str, target: str, how: Literal["left", "right", "double"] = "left"
) -> ToolResult:
    """Click a button, menu, tab, link, or checkbox in an open app by its visible name, for
    example "click File in Notepad". Also a right click or a double click. Call read_window_text
    first if you do not know the names.

    Args:
        app: The app, as the user said it, for example "notepad", or "front" if none was named.
        target: The visible name of what to click, for example "Save" or "File". If there are
            several, with what it belongs to: "Save in Work address".
        how: "left" for a normal click, "right" for a right click, "double" for a double click.
    """
    window = await live_window(ctx, app)
    if target.startswith(OCR_PREFIX):
        # Found by reading the screen and confirmed: find it again where it is now.
        wanted = target.removeprefix(OCR_PREFIX)
        spot = ocr_spot(await ocr_window(window, app), wanted, app)
        await still_in_front(window, app, "")
        before = await seen.look(ctx, window)
        x, y = spot.center
        await _show_at(ctx, (x, y, x, y))
        await not_covered(window, spot.text, (x, y))
        _tap(ctx)
        await asyncio.to_thread(sendinput.click_at, x, y, how)
        moved = await seen.changed(ctx, before, own=(x - 40, y - 12, x + 40, y + 12))
        data = {"app": app, "clicked": spot.text, "how": "by its place on screen (OCR)"}
        return _clicked(app, spot.text, how, {**data, "changed": moved})
    content = await read_content(ctx, window)
    control = match_control(content.controls, target, app)
    await bring_forward(window, app)
    area = await run_com(uia.control_area, window.hwnd, control)
    await _show_at(ctx, area)
    before = await seen.look(ctx, window, content)
    _tap(ctx)
    if how == "left":
        try:
            pressed = await run_com(uia.press, window.hwnd, control)
        except uia.UIAError as exc:
            raise ToolError(str(exc)) from exc
    else:
        if area is None:
            raise ToolError(f"I can't see where {control.name} is in {app}.")
        pressed = CLICKED[how]
        await not_covered(window, control.name, middle(area))
        await asyncio.to_thread(sendinput.click_at, *middle(area), how)
    data = {"app": app, "control": control.label, "action": pressed}
    if control.kind in FIELD_KINDS and how == "left":  # all it does is put the cursor there
        return ToolResult.success(data=data, speech=f"Clicked {control.name}.")
    chosen = control.state == "selected"  # a tab or an entry that is chosen already
    slow = control.kind == "link" or window.exe.casefold().removesuffix(".exe") in guard.BROWSERS
    moved = await seen.changed(ctx, before, own=area, wait_s=seen.PAGE_WAIT_S if slow else None)
    if chosen and not moved and how == "left":
        return ToolResult.success(
            data={**data, "changed": False, "already": True},
            speech=f"{control.name} was already selected.",
        )
    if control.state in SWITCHES and moved:
        now = await state_of(ctx, window, control)
        if now in SWITCHES:
            return ToolResult.success(
                data={**data, "changed": True, "state": now}, speech=f"{control.name} is now {now}."
            )
    return _clicked(app, control.name, how, {**data, "changed": moved})


def middle(area: tuple[int, int, int, int]) -> tuple[int, int]:
    return (area[0] + area[2]) // 2, (area[1] + area[3]) // 2


def _clicked(app: str, name: str, how: str, data: dict[str, Any]) -> ToolResult:
    if data["changed"]:
        return ToolResult.success(data=data, speech=f"{CLICKED[how].capitalize()} {name}.")
    return ToolResult.success(
        data=data, speech=f"I {CLICKED[how]} {name}, but I see no change in {app}."
    )


async def state_of(ctx: ToolContext, window: win.WindowInfo, control: uia.Control) -> str | None:
    """What a control shows now. None when it is gone."""
    try:
        controls = await read_controls(ctx, window)
    except ToolError:
        return None
    same = (control.kind, control.name, control.occurrence)
    return next((c.state for c in controls if (c.kind, c.name, c.occurrence) == same), None)


def named_for_later(control: uia.Control) -> str:
    """What finds this control again when the tool runs."""
    return f"{control.name} in {control.where}" if control.where else control.name


@click.preparer
async def _prepare_click(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    found = await find_target(ctx, args["app"], may_start=False)
    assert found.window is not None
    wanted = str(args["target"]).removeprefix(OCR_PREFIX).strip()
    how = args.get("how") or "left"
    try:
        control = match_control(await read_controls(ctx, found.window), wanted, found.app)
    except ToolError as exc:
        if not ctx.settings.ui.ocr_fallback or isinstance(exc, SeveralError):
            raise
        return await _prepare_ocr_click(ctx, found, wanted, how)
    rating = guard.target_risk(control.name, kind=control.kind, exe=found.window.exe)
    if how == "right":
        rating = (Risk.SAFE, None)  # it opens a menu, and what is in there is rated by itself
    risk, reason = guard.combine(
        ui_rating(ctx, found), rating, guard.mouse_risk(how, found.window.exe)
    )
    return Prepared(
        args={"app": found.app, "target": named_for_later(control), "how": how},
        summary=f"{_PRESSES[how]} the {control.full} in {found.app}",
        risk=risk,
        reason=reason,
        final=guard.final_words(control.name, rating),
    )


_PRESSES = {"left": "Click", "right": "Right-click", "double": "Double-click"}


async def _prepare_ocr_click(
    ctx: ToolContext, found: Target, wanted: str, how: str = "left"
) -> Prepared:
    """UI Automation has no such control: look for the text on screen. A click by position is
    less certain than pressing a control, so it always asks (ADR-067)."""
    assert found.window is not None
    spot = ocr_spot(await ocr_window(found.window, found.app), wanted, found.app)
    target = guard.target_risk(spot.text)
    rating = guard.combine(ui_rating(ctx, found), target)
    risk, reason = guard.combine(rating, (Risk.CONFIRM, "a click found by reading the screen"))
    return Prepared(
        args={"app": found.app, "target": f"{OCR_PREFIX}{spot.text}", "how": how},
        summary=f'{_PRESSES[how]} "{spot.text}" in {found.app} (found by reading the screen)',
        risk=risk,
        reason=reason,
        final=guard.final_words(spot.text, target) if how != "right" else "",
    )


@dataclass(frozen=True)
class Setting:
    """A control and what it should show: a switch that is on, an entry of a list, a number."""

    control: uia.Control
    value: str
    press: bool = False  # the value is a button of its own: "Large" of "Text size"
    fill: bool = False  # a box to write in: the value takes the place of what is there


def find_setting(controls: list[uia.Control], target: str, value: str, app: str) -> Setting:
    """The control that "turn on X", "choose Y as X", or "set X to Y" is about."""
    if value.casefold().strip() in SWITCHES:
        switches = [c for c in controls if c.state in SWITCHES]
        try:
            return Setting(match_control(switches, target, app), value.casefold().strip())
        except NotFoundError:
            control = _any_control(controls, target, app)
        if control.kind == "menu item":  # one without a check mark is off, or only a command
            return Setting(control, value.casefold().strip())
        if control.kind in ("radio button", "tab", "list item") and value.casefold() == "on":
            return Setting(control, "selected", press=True)
        raise ToolError(f"{app} does not say whether {control.name} is on, so I left it alone.")
    lists = [c for c in controls if c.kind in ("combo box", "slider")]
    if target.strip():
        best, rival = pick(target, lists, attrgetter("name"))
        if best is not None and rival is None:
            return Setting(best, value)
    both = placed([c for c in controls if c.kind in PRESSED_TO_CHOOSE], f"{value} {target}")
    if len(both) == 1:
        return Setting(both[0], "selected", press=True)
    words = name_words(f"{value} {target}")  # "Express delivery": the entry and its list in one
    for control in lists:
        own = name_words(control.name)
        if own and own < words:
            return Setting(control, " ".join(w for w in value.split() if name_words(w) - own))
    if target.strip():
        boxes = [c for c in controls if c.kind == "field"]
        with contextlib.suppress(NotFoundError):
            return Setting(match_control(boxes, target, app), value, fill=True)
    choices = [c for c in controls if c.kind in PRESSED_TO_CHOOSE]
    best, rival = pick(value, choices, attrgetter("name"))
    if best is not None and rival is None:
        return Setting(best, "selected", press=True)
    raise ToolError(f"{NOT_THERE} '{target or value}' to set in {app}.")


PRESSED_TO_CHOOSE = {"radio button", "list item", "tab"}


def _any_control(controls: list[uia.Control], target: str, app: str) -> uia.Control:
    try:
        return match_control(controls, target, app)
    except NotFoundError:
        raise ToolError(f"{NOT_THERE} '{target}' to set in {app}.") from None


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PUBLIC, timeout_s=30)
async def set_control(ctx: ToolContext, app: str, target: str, value: str) -> ToolResult:
    """Set a switch, checkbox, drop-down list, slider, or text box in an open app, for example
    "turn on dark mode in Settings" or "set the language to Hindi". It looks first: what is on
    already stays on. In a text box the value takes the place of what is there.

    Args:
        app: The app, as the user said it, or "front" for the window they are looking at.
        target: The name of the switch or list, for example "Dark mode" or "Language".
        value: "on", "off", the entry to choose, a number for a slider, or the text for a box.
    """
    window = await live_window(ctx, app)
    content = await read_content(ctx, window)
    setting = find_setting(content.controls, target, value, app)
    control, wanted = setting.control, setting.value
    name = control.name or target
    data: dict[str, Any] = {"app": app, "control": control.label, "value": wanted}
    if control.state.casefold() == wanted.casefold():
        speech = f"{name} is already {wanted}."
        return ToolResult.success(data={**data, "changed": False, "already": True}, speech=speech)
    unmarked = control.kind == "menu item" and not control.state
    if unmarked and wanted == "off":
        speech = f"{name} has no check mark, so it is off already."
        return ToolResult.success(data={**data, "changed": False, "already": True}, speech=speech)
    await bring_forward(window, app)
    area = await run_com(uia.control_area, window.hwnd, control)
    if setting.fill:
        speech = await _fill(ctx, window, control, wanted, app)
        return ToolResult.success(data=data, speech=speech)
    await _show_at(ctx, area)
    _tap(ctx)
    try:
        if setting.press or wanted in SWITCHES:
            await run_com(uia.press, window.hwnd, control)
        elif control.kind == "slider":
            await run_com(uia.set_number, window.hwnd, control, _number(wanted))
        else:
            offered = await run_com(uia.options, window.hwnd, control)
            best, rival = pick(wanted, offered, str)
            if best is None or rival is not None:
                some = ", ".join(offered[:8]) or "nothing I can read"
                raise SeenError(f"{name} does not offer '{wanted}'. It offers: {some}.")
            data["value"] = wanted = best
            await run_com(uia.choose, window.hwnd, control, best)
    except uia.UIAError as exc:
        raise ToolError(str(exc)) from exc
    now = await _settled(ctx, window, control, wanted)
    if now != wanted and unmarked:  # its menu is closed again, or it was a command after all
        speech = f"I clicked {name}, but I can't see whether it is on now."
        return ToolResult.success(data={**data, "changed": True}, speech=speech)
    if now is None or now.casefold() == wanted.casefold():
        if wanted in SWITCHES:
            return ToolResult.success(
                data={**data, "changed": True}, speech=f"{name} is now {wanted}."
            )
        chose = name if setting.press else f"{wanted} for {name}"
        return ToolResult.success(data={**data, "changed": True}, speech=f"Chose {chose}.")
    shows = f"it is still {now}" if now else "nothing changed"
    raise ToolError(f"I tried to set {name} to {wanted} in {app}, but {shows}.")


def _quiet(label: str) -> bool:
    """Whether these keys show nothing even when they work."""
    return label in QUIET_KEYS or label.rpartition("+")[2] in _CURSOR_KEYS


async def _fill(
    ctx: ToolContext, window: win.WindowInfo, control: uia.Control, value: str, app: str
) -> str:
    """Write in a box in place of what is there, read it back, and say how it went."""
    _, area = await _cursor_in(ctx, window, control)
    front = await front_after_focus(window, app)
    before = await seen.look(ctx, window, read=False)
    had = (await text_in_focus(window) or "").strip()
    if len(had) > BOX_CHARS or "\n" in had or "\r" in had:
        # The whole page of an old Notepad is a "field" too. Nobody asked to lose that.
        raise ToolError(f"{control.name} holds a longer text, so I did not replace it.")
    (everything,) = parse_keys("ctrl+a")
    await still_in_front(front, app, "")
    await asyncio.to_thread(sendinput.press_combo, everything.modifier_vks, everything.vk)
    await still_in_front(front, app, "")
    _along(ctx, area, value)
    await asyncio.to_thread(sendinput.type_unicode, value)
    await asyncio.sleep(READBACK_DELAY_S)
    now = await text_in_focus(window)
    if now is None:  # the app does not say what stands there
        if before.pixels and not await seen.changed(ctx, before):
            raise ToolError(f"I typed {value} into {control.name}, but I see no change there.")
        return f"I typed {value} into {control.name}. Have a look, I can't read that box."
    if _lines(now) != _lines(value):
        raise ToolError(
            f"I wrote {value} into {control.name} in {app}, but it shows something else."
        )
    return f"{control.name} is now {value}."


def _number(value: str) -> float:
    match = re.search(r"-?\d+(?:\.\d+)?", value)
    if match is None:
        raise ToolError(f"'{value}' is not a number.")
    return float(match[0])


async def _settled(
    ctx: ToolContext, window: win.WindowInfo, control: uia.Control, wanted: str
) -> str | None:
    """What the control shows once it had a moment to change."""
    now: str | None = None
    ends = time.monotonic() + seen.WAIT_S
    while True:
        await asyncio.sleep(seen.CHECK_S)
        now = await state_of(ctx, window, control)
        if now is None or now.casefold() == wanted.casefold() or time.monotonic() >= ends:
            return now


@set_control.preparer
async def _prepare_set_control(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    found = await find_target(ctx, args["app"], may_start=False)
    assert found.window is not None
    # On one line: a line break would press Enter, and that can send a form.
    target, value = str(args["target"]).strip(), " ".join(str(args["value"]).split())
    if not value:
        raise ToolError("Ask the user what it should be set to.")
    controls = await read_controls(ctx, found.window)
    setting = find_setting(controls, target, value, found.app)
    control = setting.control
    rating = guard.target_risk(control.name, kind=control.kind, exe=found.window.exe)
    if control.password:
        rating = (Risk.BLOCKED, PASSWORD_REASON)
    risk, reason = guard.combine(ui_rating(ctx, found), rating)
    if setting.value in SWITCHES:
        summary = f"Turn {setting.value} {control.full} in {found.app}"
    elif setting.press:
        summary = f"Choose {control.full} in {found.app}"
    else:
        summary = f"Set {control.full} to {setting.value} in {found.app}"
    return Prepared(
        args={"app": found.app, "target": target, "value": value},
        summary=summary,
        risk=risk,
        reason=reason,
    )


def match_end(controls: list[uia.Control], wanted: str, app: str) -> uia.Control:
    """Where something is dragged from or to. A list counts here, and only here."""
    name = re.sub(r"\s+list$", "", wanted.strip(), flags=re.I)
    lists = [c for c in controls if c.kind == "list" and clean(c.name) == clean(name)]
    if lists and (
        name != wanted.strip()
        or not any(clean(c.name) == clean(name) for c in controls if c.kind != "list")
    ):
        return lists[0]
    return match_control(controls, wanted, app)


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PUBLIC, timeout_s=30)
async def drag(ctx: ToolContext, app: str, source: str, target: str) -> ToolResult:
    """Drag something onto something else inside one open app, for example "drag Milk to the Done
    list".

    Args:
        app: The app, as the user said it, or "front" for the window they are looking at.
        source: The visible name of what to drag.
        target: The visible name of where to drop it.
    """
    window = await live_window(ctx, app)
    content = await read_content(ctx, window)
    ends = [match_end(content.controls, name, app) for name in (source, target)]
    await bring_forward(window, app)
    areas = [await run_com(uia.control_area, window.hwnd, end) for end in ends]
    if areas[0] is None or areas[1] is None:
        raise ToolError(f"I can't see where both of them are in {app}.")
    await _show_at(ctx, areas[0])
    before = await seen.look(ctx, window, content)
    await still_in_front(window, app, "")
    start, end = middle(areas[0]), middle(areas[1])
    await not_covered(window, ends[0].name, start)
    await not_covered(window, ends[1].name, end)
    # The orb goes along while it is dragged, so there is no wait between the look and the drag.
    dragging = asyncio.to_thread(sendinput.drag_to, start, end)
    await asyncio.gather(dragging, _show_at(ctx, areas[1]))
    moved = await seen.changed(ctx, before)
    data = {"app": app, "dragged": ends[0].label, "to": ends[1].label, "changed": moved}
    if moved:
        return ToolResult.success(data=data, speech=f"Dragged {ends[0].name} to {ends[1].name}.")
    return ToolResult.success(
        data=data,
        speech=f"I dragged {ends[0].name} to {ends[1].name}, but I see no change in {app}.",
    )


@drag.preparer
async def _prepare_drag(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    found = await find_target(ctx, args["app"], may_start=False)
    assert found.window is not None
    controls = await read_controls(ctx, found.window)
    ends = [match_end(controls, str(args[name]), found.app) for name in ("source", "target")]
    risk, reason = guard.combine(
        ui_rating(ctx, found),
        *(guard.target_risk(end.name, kind=end.kind, exe=found.window.exe) for end in ends),
        guard.mouse_risk("drag", found.window.exe),
    )
    return Prepared(
        args={"app": found.app, "source": args["source"], "target": args["target"]},
        summary=f"Drag {ends[0].full} to {ends[1].full} in {found.app}",
        risk=risk,
        reason=reason,
    )


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PUBLIC, timeout_s=30)
async def press_keys(ctx: ToolContext, app: str, keys: str) -> ToolResult:
    """Press keyboard keys or shortcuts in an open app, for example "ctrl+s", "enter", or
    "ctrl+a, delete".

    Args:
        app: The app, as the user said it, for example "notepad", or "front" if none was named.
        keys: Keys joined with "+" for combinations and commas between presses, e.g. "ctrl+s".
    """
    combos = parse_keys(keys)
    window = await live_window(ctx, app)
    await bring_forward(window, app)
    # Inside a task the next step depends on it, so there it looks whether something happened.
    checks = ctx.grant is not None and not all(_quiet(combo.label) for combo in combos)
    before = await seen.look(ctx, window) if checks else None
    for index, combo in enumerate(combos):
        await still_in_front(window, app, f" after {index} key presses" if index else "")
        _tap(ctx)
        await asyncio.to_thread(sendinput.press_combo, combo.modifier_vks, combo.vk)
    data: dict[str, Any] = {"app": app, "pressed": describe(combos)}
    if before is not None:
        data["changed"] = await seen.changed(ctx, before)
        if not data["changed"]:
            return ToolResult.success(
                data=data, speech=f"I pressed {describe(combos)}, but I see no change in {app}."
            )
    return ToolResult.success(data=data, speech=f"Pressed {describe(combos)}.")


@press_keys.preparer
async def _prepare_press_keys(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    combos = parse_keys(args["keys"])
    found = await find_target(ctx, args["app"], may_start=False)
    enter = any(combo.vk == sendinput.VK_RETURN for combo in combos)
    assert found.window is not None
    in_app = ui_rating(ctx, found)
    if guard.only_looks(combos):
        in_app = guard.app_ui_risk(found.app, found.window.exe, ctx.settings.safety, granted=True)
    risk, reason = guard.combine(
        in_app, guard.keys_risk(combos), step_risk(ctx, found, enter=enter)
    )
    return Prepared(
        args={"app": found.app, "keys": describe(combos)},
        summary=f"Press {describe(combos)} in {found.app}",
        risk=risk,
        reason=reason,
        final=guard.keys_final(combos),
    )


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PUBLIC, timeout_s=20)
async def scroll(
    ctx: ToolContext,
    direction: Literal["up", "down", "top", "bottom"],
    app: str = "front",
    pages: float = 1,
) -> ToolResult:
    """Scroll a window: "scroll down", "scroll up a bit", "go to the top of the page".

    Args:
        direction: "up", "down", "top" for the very beginning, or "bottom" for the end.
        app: The app if the user named one, or "front" for the window they are looking at.
        pages: How far for up and down: 1 is about a screen, 0.4 a bit, 4 a lot.
    """
    window = await live_window(ctx, app)
    await bring_forward(window, app)
    far = direction in ("top", "bottom")
    notches = ALL_THE_WAY if far else max(1, round(min(pages, 50) * NOTCHES_A_PAGE))
    if direction in ("down", "bottom"):
        notches = -notches
    try:
        area = await asyncio.to_thread(ocr.window_rect, window.hwnd)
    except ocr.OcrError as exc:
        raise ToolError(str(exc)) from exc
    moved = False
    more = True  # for all I know the window goes on
    for _ in range(FAR_ROUNDS if far else 1):
        await still_in_front(window, app, "")
        before = await asyncio.to_thread(_view, area)
        await asyncio.to_thread(sendinput.scroll_at, area, notches)
        await asyncio.sleep(SCROLL_SHOWS_S)
        after = await asyncio.to_thread(_view, area)
        more = not _same_view(before, after)
        moved = moved or more
        if not more:
            break
    data = {"app": app, "scrolled": direction, "moved": moved}
    if not moved:
        return ToolResult.success(data=data, speech="Nothing moved. That may be the end already.")
    if not far:
        return ToolResult.success(data=data, speech=f"Scrolled {direction}.")
    if more:
        way = "up" if direction == "top" else "down"
        return ToolResult.success(data=data, speech=f"Scrolled a long way {way}. There is more.")
    return ToolResult.success(data=data, speech=f"Scrolled to the {direction}.")


def _same_view(before: bytes, after: bytes) -> bool:
    """Whether nothing moved. Without two pictures nobody can say, so then it counts as moved."""
    if not before or not after:
        return False
    return sum(a != b for a, b in zip(before, after, strict=False)) <= VIEW_CHANGED


def _view(area: ocr.Rect) -> bytes:
    """A few thousand bytes of what the window shows, only to see whether it moved. Empty when
    the screen cannot be captured, which says nothing either way."""
    try:
        return ocr.grab(area)[0][::VIEW_STEP]
    except Exception:
        log.debug("Could not capture the window to see whether it moved", exc_info=True)
        return b""


@scroll.preparer
async def _prepare_scroll(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    """Scrolling changes only what you see, so it does not ask, except where nothing is allowed."""
    found = await find_target(ctx, str(args.get("app") or ""), may_start=False)
    assert found.window is not None
    rating = guard.app_ui_risk(found.app, found.window.exe, ctx.settings.safety, granted=True)
    blocked = rating if rating[0] is Risk.BLOCKED else (Risk.SAFE, None)
    return Prepared(
        args={**args, "app": found.app},
        summary=f"Scroll {args['direction']} in {found.app}",
        risk=blocked[0],
        reason=blocked[1],
    )


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, untrusted=True, timeout_s=20)
async def read_window_text(ctx: ToolContext, app: str) -> ToolResult:
    """Read the text and the buttons shown in an open app's window, for example to answer "what
    does Notepad say" or to find what to click.

    Args:
        app: The app, as the user said it, for example "notepad", or "front" for the window
            the user is looking at.
    """
    found = await find_target(ctx, app, may_start=False)
    window = found.window
    assert window is not None
    minimized = await asyncio.to_thread(win.is_minimized, window.hwnd)
    try:
        content, truncated = await run_com(
            uia.read_window, window.hwnd, ctx.settings.ui.read_max_chars, not minimized
        )
    except uia.UIAError as exc:
        raise ToolError(str(exc)) from exc
    data: dict[str, Any] = {
        "app": found.app,
        "window": window.title,
        "text": "\n".join(content.lines),
        "controls": [c.label for c in content.controls[:LISTED_CONTROLS]],
    }
    if truncated:
        data["truncated"] = True
    cfg = ctx.settings.ui
    if await asyncio.to_thread(win.foreground_window) == window.hwnd:
        chosen = await run_com(uia.selected_text, window.hwnd, cfg.read_max_chars)
        if chosen:  # "explain this" is about what you marked
            data["selected"] = hide_secrets({"text": chosen}, "text")["text"]
    seen = sum(len(line) for line in content.lines) + sum(len(c.name) for c in content.controls)
    if cfg.ocr_fallback and not minimized and seen < cfg.ocr_min_chars:
        # The app shows UI Automation little or nothing: read its pixels instead.
        lines = await ocr_window(window, found.app)
        if lines:
            text = "\n".join(line.text for line in lines)
            data["text"] = text[: cfg.read_max_chars]
            data["read_by"] = "OCR (the app exposes no text, so its pixels were read)"
            data["truncated"] = len(text) > cfg.read_max_chars
            return ToolResult.success(data=hide_secrets(data, "text"))
    if not content.lines and not content.controls:
        data["note"] = "The window shows no readable text (some apps do not expose any)."
    return ToolResult.success(data=hide_secrets(data, "text"))


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, untrusted=True, timeout_s=30)
async def read_screen(ctx: ToolContext) -> ToolResult:
    """Read all the text on the user's screen with OCR, for "what's on my screen" or "read my
    screen". For one app's window use read_window_text instead."""
    try:
        lines = await ocr.read(None)
    except ocr.OcrError as exc:
        raise ToolError(str(exc)) from exc
    limit = ctx.settings.ui.read_max_chars
    text = "\n".join(line.text for line in lines)
    data: dict[str, Any] = {"text": text[:limit], "lines": len(lines)}
    if len(text) > limit:
        data["truncated"] = True
    if not lines:
        data["note"] = "No text was found on the screen."
    return ToolResult.success(
        data=hide_secrets(data, "text"),
        hint="Say what is on the screen in one or two sentences unless asked for all of it.",
    )


@read_window_text.preparer
async def _prepare_read_window_text(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    found = await find_target(ctx, args["app"], may_start=False)
    exe = found.window.exe if found.window else ""
    if exe.casefold() in guard.BLOCKED:
        return Prepared(
            args={"app": found.app},
            summary=f"Read the {found.app} window",
            risk=Risk.BLOCKED,
            reason=f"reading {guard.BLOCKED[exe.casefold()]} is not allowed",
        )
    return Prepared(args={"app": found.app}, summary=f"Read the {found.app} window")
