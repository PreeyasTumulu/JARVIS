"""New events and events that move, on Google Calendar's own page in your browser (ADR-159).

`add_event` opens an event with everything filled in, `move_event` opens one of yours and changes
its day and time. `save_event` reads the page, reads it out, asks, and presses Save. Nobody is
invited: that sends mail to other people, and is left to you.
"""

from __future__ import annotations

import asyncio
import re
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote, urlencode

from jarvis.platform import sendinput, uia, web_page
from jarvis.platform.com import run_com
from jarvis.tools.apps import front
from jarvis.tools.base import Prepared, Risk, Sensitivity, ToolContext, ToolError, ToolResult
from jarvis.tools.calendar.feed import CalendarError, Event
from jarvis.tools.calendar.when import (
    DAY,
    WEEKDAYS,
    NotATime,
    When,
    fits,
    hinted,
    in_shape,
    parse_when,
    written_as,
)
from jarvis.tools.messaging.contacts import key
from jarvis.tools.naming import containing
from jarvis.tools.registry import tool
from jarvis.tools.ui.keys import parse_keys
from jarvis.tools.ui.tools import still_in_front
from jarvis.tools.web import filled
from jarvis.tools.web.filled import Filled, PageForm
from jarvis.tools.web.tabs import browser_exe, chosen_browser, open_page

NEW = "https://calendar.google.com/calendar/render"
EDIT = "https://calendar.google.com/calendar/u/0/r/eventedit/{}"
START_DAY, START_TIME = re.compile(r"^start date$", re.I), re.compile(r"^start time$", re.I)
GOOGLE = PageForm(
    site="Google Calendar",
    host="calendar.google.com",
    needs={"title": re.compile(r"^(?:add )?title$", re.I), "day": START_DAY},
    button=re.compile(r"^save$", re.I),
    may={
        "from": START_TIME,
        "to": re.compile(r"^end time$", re.I),
        "last day": re.compile(r"^end date$", re.I),
        "place": re.compile(r"^(?:add )?location$", re.I),
    },
)
LOOK_AHEAD_DAYS = 60
SETTLE_S = 0.5  # the page works out the end after a new start
_EVERY = re.compile(
    rf"\b(?:every|each)\s+(?:other\s+|second\s+)?(?:(?:week|work)?days?|weeks?|months?|years?|"
    rf"mornings?|evenings?|{'|'.join(WEEKDAYS)})\b",
    re.I,
)
_OFTEN = re.compile(r"\b(?:daily|weekly|monthly|yearly)\b", re.I)
_TIMED = re.compile(  # nobody has these for a whole day
    r"\b(?:meeting|call|appointment|interview|lunch|dinner|breakfast|brunch|coffee|review|"
    r"stand-?up|demo|session|class|haircut)\b",
    re.I,
)
_KIND = re.compile(r"\b(?:meeting|appointment|event|call|session|slot)\b", re.I)


def _read_out(page: Filled) -> str:
    """ "Dec 30, 2026, 4:00pm to 5:00pm, at Main Street", in the page's own words."""
    said = page.values
    until = f" to {said['to']}" if said.get("to") else ""
    when = f"{said['day']}, {said['from']}{until}" if said.get("from") else said["day"]
    last = said.get("last day", "")
    when += f" (until {last})" if last and last != said["day"] else ""
    return when + (f", at {said['place']}" if said.get("place") else "")


def _shows(page: Filled, when: When) -> bool:
    if written_as(page.values["day"], when.start) is None:
        return False
    return when.all_day or written_as(page.values.get("from", ""), when.start) is not None


def _understood(start: str, end: str, now: datetime, keep: When | None = None) -> When:
    try:
        return parse_when(start, end, now, keep=keep)
    except NotATime as exc:
        raise ToolError(f"{exc} Ask the user when it is.") from exc


def _iso(when: When) -> dict[str, str]:
    if when.all_day:
        return {"start": when.start.date().isoformat(), "end": when.end.date().isoformat()}
    return {
        "start": when.start.isoformat(timespec="minutes"),
        "end": when.end.isoformat(timespec="minutes"),
    }


def _spoken(when: When) -> str:
    day = f"{when.start:%A} {when.start.day} {when.start:%B}"
    if when.all_day:
        return f"{day}, all day"
    return f"{day}, {in_shape(when.start, '%I:%M%p')} to {in_shape(when.end, '%I:%M%p')}"


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, timeout_s=75, egress=True)
async def add_event(
    ctx: ToolContext, title: str, start: str, end: str = "", place: str = ""
) -> ToolResult:
    """Put a new event in the user's Google Calendar: "schedule a meeting tomorrow at 4". It is
    read out and saved only after a yes. For "remind me to ..." use set_reminder.

    Args:
        title: What it is, for example "Lunch with Ravi".
        start: Day and time as the user said them: "friday at 10:30", or "3 january" for the day.
        end: Until when or how long: "5 pm", "2 hours". Leave out if the user did not say.
        place: Where it is. Leave out if the user did not say.
    """
    when = parse_when(start, end, datetime.now())
    browser, *_ = await chosen_browser(ctx, "")
    opened = await open_page(_new_address(title, when, place), await browser_exe(ctx, browser))
    page = await filled.wait_for(GOOGLE, lambda p: p.values["title"] == title)
    data = {"title": title, "when": _spoken(when), "saved": False}
    if page is None or not _shows(page, when):
        return ToolResult.success(
            data={**data, "readable": False},
            speech=f"{title} is open in Google Calendar, but I can't check the page. Look at it "
            f"and press Save yourself.{front.said(opened)}",
        )
    return ToolResult.success(
        data={**data, "next": {}}, speech=f"{title} is open in Google Calendar."
    )


@add_event.preparer
async def _prepare_add_event(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    title = " ".join(str(args["title"]).split())
    if not title:
        raise ToolError("Ask the user what the event is called.")
    title = title[0].upper() + title[1:]
    said = f"{title} {args['start']}"
    if _EVERY.search(said) or (_OFTEN.search(title) and not DAY.search(str(args["start"]))):
        raise ToolError(
            "I can only add single events, not one that repeats. Say it for one day, and choose "
            "the repeat on the page that opens."
        )
    timed = _TIMED.search(title)
    when = _understood(str(args["start"]), str(args.get("end") or ""), datetime.now())
    if when.all_day and timed and not re.search(r"\d{4}-|\ball day\b", said, re.I):
        raise ToolError(f"Ask the user what time the {timed[0].casefold()} is.")
    place = " ".join(str(args.get("place") or "").split())
    return Prepared(
        args={"title": title, **_iso(when), "place": place},
        summary=f'Open "{title}" in Google Calendar: {_spoken(when)}',
    )


def _new_address(title: str, when: When, place: str) -> str:
    if when.all_day:  # the day after the last one, as calendars count
        dates = f"{when.start:%Y%m%d}/{when.end + timedelta(days=1):%Y%m%d}"
    else:
        dates = f"{when.start:%Y%m%dT%H%M%S}/{when.end:%Y%m%dT%H%M%S}"
    said = {"action": "TEMPLATE", "text": title, "dates": dates}
    said.update({"location": place} if place else {})
    return f"{NEW}?{urlencode(said, quote_via=quote)}"


def _exactly(event: Event) -> str:
    """One event and no other: several can have the same title."""
    return f"{event.title} ({event.start:%Y-%m-%dT%H:%M})"


async def _event(ctx: ToolContext, spoken: str) -> Event:
    """The next event with this name. A name that fits several different ones is asked about."""
    now = datetime.now().astimezone()
    try:
        coming = await ctx.services.calendar.events(now, now + timedelta(days=LOOK_AHEAD_DAYS))
    except CalendarError as exc:
        raise ToolError(
            f"I can't look for the event: {exc} Without it, open the event and say: change the "
            "start time to 5 pm."
        ) from exc
    exact = [event for event in coming if _exactly(event) == spoken]
    if exact:
        return exact[0]
    name = re.sub(r"^(?:my|the|our)\s+", "", spoken.strip(), flags=re.I)
    bare, hint = hinted(name)
    # A day or an hour can be a part of the title itself: "Friday review".
    found = [e for e in coming if key(name) in key(e.title)] if hint else []
    if not found:
        found = containing(bare, coming, lambda e: e.title)
        found = found or containing(_KIND.sub(" ", bare).strip(), coming, lambda e: e.title)
        there = datetime.now()
        found = [e for e in found if not hint or fits(e.start.replace(tzinfo=None), hint, there)]
    if not found:
        raise ToolError(f"I see no event called {name} in the next {LOOK_AHEAD_DAYS} days.")
    titles = list(dict.fromkeys(event.title for event in found))
    if len(titles) > 1:
        raise ToolError(f"That fits {', '.join(titles[:4])}. Ask the user which one.")
    if not found[0].edit_id:
        raise ToolError(f"{titles[0]} is not in your own Google Calendar, so I can't move it.")
    return min(found, key=lambda e: e.start)


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, timeout_s=90, egress=True)
async def move_event(ctx: ToolContext, event: str, start: str, end: str = "") -> ToolResult:
    """Give an event in the user's Google Calendar another day or time: "move the dentist to
    Friday at 5". It is read out and saved only after a yes.

    Args:
        event: The event's name, as the user said it.
        start: The new day, the new time, or both, as the user said them.
        end: The new end, if the user named one. Otherwise it stays as long as it was.
    """
    found = await _event(ctx, event)
    was, when = _as_when(found), parse_when(start, end, datetime.now())
    browser, *_ = await chosen_browser(ctx, "")
    opened = await open_page(EDIT.format(found.edit_id), await browser_exe(ctx, browser))
    page = await filled.wait_for(GOOGLE, lambda p: _shows(p, was))
    data = {"title": found.title, "when": _spoken(when), "saved": False}
    if page is not None and await _rewrite(page, was, when):
        return ToolResult.success(data={**data, "next": {}}, speech=f"I moved {found.title}.")
    return ToolResult.success(
        data={**data, "readable": False},
        speech=f"{found.title} is open in Google Calendar, but I couldn't change its time there. "
        f"Set it to {_spoken(when)} yourself and press Save.{front.said(opened)}",
    )


@move_event.preparer
async def _prepare_move_event(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    found = await _event(ctx, str(args["event"]))
    when = _understood(
        str(args["start"]), str(args.get("end") or ""), datetime.now(), _as_when(found)
    )
    return Prepared(
        args={"event": _exactly(found), **_iso(when)},
        summary=f'Open "{found.title}" in Google Calendar and move it to {_spoken(when)}',
    )


def _as_when(event: Event) -> When:
    start, end = event.start.replace(tzinfo=None), event.end.replace(tzinfo=None)
    return When(start, end - timedelta(days=1) if event.all_day else end, event.all_day)


async def _rewrite(page: Filled, was: When, now: When) -> bool:
    """Type the new day and time in the page's own way of writing them, and look."""
    if was.all_day != now.all_day:
        return False
    fields = [(START_DAY, "day"), (START_TIME, "from")][: 1 if now.all_day else 2]
    for label, name in fields:
        shape = written_as(page.values.get(name, ""), was.start)
        if shape is None:
            return False
        if in_shape(was.start, shape) == in_shape(now.start, shape):
            continue
        try:
            await run_com(web_page.focus_field, page.window.hwnd, label)
        except uia.UIAError:
            return False
        for keys, text in (("ctrl+a", in_shape(now.start, shape)), ("tab", "")):
            await still_in_front(page.window, GOOGLE.site, "")
            (combo,) = parse_keys(keys)
            await asyncio.to_thread(sendinput.press_combo, combo.modifier_vks, combo.vk)
            if text:
                await asyncio.to_thread(sendinput.type_unicode, text)
        await asyncio.sleep(SETTLE_S)
    after = await filled.wait_for_a_moment(GOOGLE)
    return after is not None and _shows(after, now)


@tool(risk=Risk.CONFIRM, sensitivity=Sensitivity.PRIVATE, timeout_s=60)
async def save_event(ctx: ToolContext, title: str = "", when: str = "") -> ToolResult:
    """Save the event that is open in Google Calendar, after add_event or move_event or when the
    user says "save the event". Jarvis reads it from the page and saves it only after a yes.

    Args:
        title: Leave out: it is read from the page.
        when: Leave out: it is read from the page.
    """
    page = await filled.looked_at(GOOGLE, "an event")
    if (page.values["title"], _read_out(page)) != (title, when):
        raise ToolError("The event changed after you said yes, so I did not save it.")
    if await filled.press(GOOGLE, page):
        return ToolResult.success(
            data={"title": title, "when": when, "saved": True},
            speech=f"{title} is in your calendar: {when}.",
        )
    return ToolResult.success(
        data={"title": title, "saved": None, "checked": False},
        speech=f"I pressed Save, but {title} is still open. Google Calendar may be asking "
        "something, so have a look.",
    )


@save_event.preparer
async def _prepare_save_event(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    page = await filled.looked_at(GOOGLE, "an event")
    title, when = page.values["title"], _read_out(page)
    if not title:
        raise ToolError("The event that is open has no title yet, so I did not save it.")
    return Prepared(
        args={"title": title, "when": when},
        summary=f'Save "{title}" in Google Calendar: {when}',
        risk=Risk.CONFIRM,
        reason="your calendar changes only after a yes",
    )
