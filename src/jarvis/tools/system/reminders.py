"""Timers, reminders, and scheduled app actions, stored in SQLite and run by a scheduler.

A scheduled action ("close Spotify in 20 minutes", kind "app") is not announced but run: the
scheduler hands it to `run_action`, which sends it through the agent's policy gate (ADR-087).
An action is never run late: one that fell due while Jarvis was not running is reported as
missed instead.

A reminder can come back (`every`, tools/system/repeat.py): when it has gone off, the next one is
added. An alarm is a reminder that rings until you stop it (ADR-193).

`jarvis chat` and `jarvis voice` run the scheduler. A reminder that falls due while Jarvis is not
running is announced as missed the next time it starts, if it is less than a day late; older ones
are marked missed quietly.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any

from rapidfuzz import fuzz

from jarvis.core.events import EventBus, ReminderDue
from jarvis.storage.db import Database
from jarvis.tools.base import Prepared, Risk, Sensitivity, ToolContext, ToolError, ToolResult
from jarvis.tools.calendar.when import read_time
from jarvis.tools.registry import tool
from jarvis.tools.system.repeat import Every, parse_every, saved_every

log = logging.getLogger(__name__)

MISSED_AFTER_S = 120  # announced as missed when later than this
DROP_AFTER_S = 24 * 3600  # marked missed without a word when later than this
MAX_SLEEP_S = 30.0  # the scheduler re-checks the wall clock at least this often (sleep, DST)
AGAIN_S = 5.0  # after one that failed, for example because the database was locked
MAX_TIMER_S = 24 * 3600
MATCH_SCORE = 80
SAID_TIMES, SAID_PAUSE_S = 3, 4.0  # how often an alarm is said where nothing can ring
JUST_RANG_S = 180  # "stop the alarm" means the one that rang less than this ago
ASLEEP_AFTER_MIN = 30  # a PC nobody uses may be asleep by then, and then no alarm rings

_ALL = {"all", "everything", "all of them", "all reminders", "all timers", "all alarms",
        "everything pending"}  # fmt: skip
_LAST = {"last", "latest", "newest", "last one", "most recent"}
_NEXT = {"next", "next one", "soonest"}
_GENERIC_LABELS = {"timer", "countdown", "alarm", "reminder"}
_ALARM = re.compile(
    r"^(?:(?:the |an? |my )?alarm(?: clock)?|wake(?: me)? up|get(?: me)? up)$", re.I
)


@dataclass(frozen=True)
class Reminder:
    id: int
    kind: str  # "timer", "reminder", "alarm", or "app" (a scheduled action)
    message: str
    due_at: float
    created_at: float
    action: dict[str, Any] | None = None  # for "app": the tool, its arguments, an approval

    @property
    def on_phone(self) -> bool:
        """A reminder that also rings your phone (ADR-098)."""
        return self.kind in ("reminder", "alarm") and bool((self.action or {}).get("phone"))

    @property
    def every(self) -> Every | None:
        """When it comes back, or None for once."""
        return None if self.kind == "app" else saved_every((self.action or {}).get("every"))

    @property
    def due(self) -> datetime:
        return datetime.fromtimestamp(self.due_at)

    def announcement(self, late_s: float) -> str:
        if self.kind == "app":
            when = clock_time(self.due)
            return f"I did not {lowered(self.message)} at {when}: Jarvis was not running then."
        if late_s > MISSED_AFTER_S:
            a = "an" if self.kind == "alarm" else "a"
            what = "" if self.kind == "alarm" else f": {self.message}"
            return f"You missed {a} {self.kind} at {clock_time(self.due)}{what}."
        if self.kind == "alarm":
            return f"It's {clock_time(self.due)}. This is your alarm."
        if self.kind == "timer":
            return f"Timer done: {self.message}."
        return f"Reminder: {self.message}."


def lowered(summary: str) -> str:
    """ "Close Spotify" as it reads inside a sentence: "close Spotify"."""
    return summary[:1].lower() + summary[1:]


def clock_time(moment: datetime) -> str:
    """ "3:05 PM", or "9 AM" on the hour."""
    hour = moment.hour % 12 or 12
    suffix = "AM" if moment.hour < 12 else "PM"
    return f"{hour} {suffix}" if moment.minute == 0 else f"{hour}:{moment.minute:02d} {suffix}"


def spoken_when(moment: datetime, now: datetime) -> str:
    days = (moment.date() - now.date()).days
    if days == 0:
        return clock_time(moment)
    if days == 1:
        return f"tomorrow at {clock_time(moment)}"
    if days < 7:
        return f"{moment:%A} at {clock_time(moment)}"
    return f"{moment.day} {moment:%B} at {clock_time(moment)}"


def said_at(moment: datetime, now: datetime) -> str:
    """ "at 9 AM", "tomorrow at 9 AM", "on Monday at 9 AM", for the end of a sentence."""
    days = (moment.date() - now.date()).days
    return {0: "at ", 1: ""}.get(days, "on ") + spoken_when(moment, now)


def duration_words(seconds: float) -> str:
    total = round(seconds)
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    parts = [
        f"{count} {unit}{'' if count == 1 else 's'}"
        for count, unit in ((hours, "hour"), (minutes, "minute"), (secs, "second"))
        if count
    ]
    return " ".join(parts) or "0 seconds"


def parse_at(text: str, now: datetime) -> datetime:
    """A moment as people say it ("17:30", "tomorrow 9 am", "half past six", "9 tonight"), or an ISO
    date and time, as local time.

    A time without am or pm, like "5:30", means the next 5:30 to come, morning or evening.
    """
    stripped = text.strip()
    try:
        moment = datetime.fromisoformat(stripped)
    except ValueError:
        pass
    else:
        if moment.tzinfo is not None:
            moment = moment.astimezone().replace(tzinfo=None)
        if len(stripped) == 10:  # a date alone means that morning
            moment = moment.replace(hour=9)
        return moment

    try:
        return read_time(stripped, now).at
    except ValueError as exc:
        raise ToolError(
            str(exc)
            if "passed" in str(exc)
            else f"I couldn't understand the time '{text}'. Use a time like 5:30 pm."
        ) from exc


_ADD = (
    "INSERT INTO reminders (kind, message, due_at, created_at, action_json) VALUES (?, ?, ?, ?, ?)"
)


def _written(action: dict[str, Any] | None) -> str | None:
    return json.dumps(action) if action else None


class ReminderStore:
    def __init__(self, db: Database) -> None:
        self._db = db

    def add(
        self,
        kind: str,
        message: str,
        due_at: float,
        now: float,
        action: dict[str, Any] | None = None,
    ) -> Reminder:
        with self._db.transaction() as conn:
            cursor = conn.execute(_ADD, (kind, message, due_at, now, _written(action)))
            reminder_id = int(cursor.lastrowid or 0)
        return Reminder(reminder_id, kind, message, due_at, now, action)

    def pending(self) -> list[Reminder]:
        rows = self._db.execute(
            "SELECT id, kind, message, due_at, created_at, action_json FROM reminders "
            "WHERE status = 'pending' ORDER BY due_at"
        )
        found = []
        for row in rows:
            try:
                action = json.loads(row[5]) if row[5] else None
                found.append(Reminder(row[0], row[1], row[2], row[3], row[4], action))
            except ValueError:  # one that cannot be read must not stop the others
                log.warning("Reminder %d cannot be read", row[0])
        return found

    def finish(
        self, reminder_id: int, status: str, now: float, again: Reminder | None = None
    ) -> None:
        """It is over, and `again` is the next one of a reminder that comes back. Both or neither:
        an error in between would end a daily alarm for good."""
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE reminders SET status = ?, fired_at = ? WHERE id = ?",
                (status, now, reminder_id),
            )
            if again is not None:
                row = (again.kind, again.message, again.due_at, now, _written(again.action))
                conn.execute(_ADD, row)


class Reminders:
    """What the tools use: the store, the clock, and a nudge that wakes the scheduler."""

    def __init__(self, db: Database, clock: Callable[[], float] = time.time) -> None:
        self.store = ReminderStore(db)
        self.clock = clock
        self.changed = asyncio.Event()
        self.running = False  # true while a scheduler is announcing reminders
        self.quiet = False  # a focus session is on: reminders wait, timers still ring (ADR-078)
        self.rang: tuple[Reminder, float] | None = None  # the last one that went off, for "snooze"
        self.ringing = False  # an alarm goes on until this is false

    def add(
        self, kind: str, message: str, due_at: float, action: dict[str, Any] | None = None
    ) -> Reminder:
        reminder = self.store.add(kind, message, due_at, self.clock(), action)
        self.changed.set()
        return reminder

    def pending(self) -> list[Reminder]:
        return self.store.pending()

    def cancel(self, ids: list[int]) -> None:
        for reminder_id in ids:
            self.store.finish(reminder_id, "cancelled", self.clock())
        self.changed.set()

    def quieten(self, which: str) -> str | None:
        """Stop the alarm that rings or has just rung, for "stop the alarm": what to say, or None
        when something else is meant. Tomorrow's alarm stays: only this one is over."""
        if self.rang is None or which.casefold().strip() not in ("alarm", "the alarm", "my alarm"):
            return None
        item, at = self.rang
        if item.kind != "alarm" or self.clock() - at > JUST_RANG_S:
            return None
        self.ringing = False
        ahead = [other for other in self.pending() if other.kind == "alarm"]
        if not ahead:
            return "Okay, it's off."
        first = min(ahead, key=lambda other: other.due_at)
        return f"Okay, it's off. The next one is {said_at(first.due, self.now())}."

    def now(self) -> datetime:
        return datetime.fromtimestamp(self.clock())


# How an alarm sounds: what to say, and whether it is still wanted.
Ring = Callable[[str, Callable[[], bool]], Awaitable[None]]


async def say_often(
    say: Callable[[str], Awaitable[None]], text: str, wanted: Callable[[], bool]
) -> None:
    """An alarm where nothing can ring."""
    for time_left in range(SAID_TIMES - 1, -1, -1):
        if not wanted():
            return
        await say(text)
        if time_left:
            await asyncio.sleep(SAID_PAUSE_S)


class ReminderScheduler:
    def __init__(
        self,
        reminders: Reminders,
        bus: EventBus,
        announce: Callable[[str], Awaitable[None]],
        run_action: Callable[[Reminder], Awaitable[str]] | None = None,
        alert_phone: Callable[[str], Awaitable[object]] | None = None,
        ring: Ring | None = None,
    ) -> None:
        self._reminders = reminders
        self._bus = bus
        self._announce = announce
        self._ring = ring or (lambda text, wanted: say_often(announce, text, wanted))
        self._ringing: set[asyncio.Task[None]] = set()
        self._run_action = run_action
        self._alert_phone = alert_phone

    async def run(self) -> None:
        reminders = self._reminders
        reminders.running = True
        try:
            while True:
                reminders.changed.clear()  # before reading, so a new reminder is never missed
                now = reminders.clock()
                pending = reminders.pending()
                waits = [item.due_at - now for item in pending if item.due_at > now]
                for item in pending:
                    if item.due_at <= now and not (reminders.quiet and item.kind == "reminder"):
                        try:
                            await self._fire(item, now)
                        except Exception:  # the others are still due
                            log.exception("%s %d failed", item.kind.capitalize(), item.id)
                            waits.append(AGAIN_S)
                delay = max(0.05, min([MAX_SLEEP_S, *waits]))
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(reminders.changed.wait(), timeout=delay)
        finally:
            reminders.running = False

    def _over(self, item: Reminder, status: str, now: float) -> None:
        """With the next one of a reminder that comes back, from now on: what was missed while the
        PC was off is not made up for."""
        again = None
        if item.every is not None:
            after = datetime.fromtimestamp(max(now, item.due_at))
            due = item.every.next(after, item.due.time())
            again = replace(item, due_at=due.timestamp())
        self._reminders.store.finish(item.id, status, now, again)
        if again is not None:
            self._reminders.changed.set()

    async def _fire(self, item: Reminder, now: float) -> None:
        late = now - item.due_at
        often = item.every is not None and bool(item.every.minutes)
        if late > DROP_AFTER_S or (often and late > MISSED_AFTER_S):
            self._over(item, "missed", now)
            return
        if item.kind == "app" and (late > MISSED_AFTER_S or self._run_action is None):
            self._reminders.store.finish(item.id, "missed", now)  # never run an action late
            text = item.announcement(late)
        else:
            self._over(item, "done", now)  # first, so it goes off only once
            text = await self._action(item) if item.kind == "app" else item.announcement(late)
        log.info("%s %d is due", item.kind.capitalize(), item.id)
        if item.kind != "app":
            self._reminders.rang = item, now
        await self._bus.publish(ReminderDue(reminder_id=item.id, kind=item.kind, text=text))
        if item.on_phone and self._alert_phone is not None:
            try:
                await self._alert_phone(text)
            except Exception:
                log.warning("Reminder %d could not reach the phone", item.id, exc_info=True)
        if item.kind == "alarm" and late <= MISSED_AFTER_S:
            # On its own, because it goes on for a while and a timer may be due meanwhile.
            ringing = asyncio.create_task(self._ring_out(item, text), name="alarm")
            self._ringing.add(ringing)
            ringing.add_done_callback(self._ringing.discard)
            return
        try:
            await self._announce(text)
        except Exception:
            log.exception("Announcing %s %d failed", item.kind, item.id)

    async def _ring_out(self, item: Reminder, text: str) -> None:
        self._reminders.ringing = True
        try:
            await self._ring(text, lambda: self._reminders.ringing)
        except Exception:
            log.exception("Ringing alarm %d failed", item.id)
        finally:
            self._reminders.ringing = False

    async def _action(self, item: Reminder) -> str:
        assert self._run_action is not None
        try:
            return await self._run_action(item)
        except Exception:
            log.exception("Scheduled action %d failed", item.id)
            return f"I couldn't {lowered(item.message)}. The details are in the log file."


_KINDS = ("timer", "reminder", "alarm")


def match_reminders(
    pending: list[Reminder], which: str, now: datetime | None = None
) -> list[Reminder]:
    text = " ".join(re.sub(r"\b(the|my|a|an|please)\b", " ", which.casefold()).split())
    if text.startswith("id:"):
        wanted = {int(part) for part in re.findall(r"\d+", text)}
        return [item for item in pending if item.id in wanted]
    if text in _ALL:
        kind = next((kind for kind in _KINDS if kind in text), None)
        return [item for item in pending if kind is None or item.kind == kind]
    if text in _LAST and pending:
        return [max(pending, key=lambda item: item.created_at)]
    if text in _NEXT and pending:
        return [min(pending, key=lambda item: item.due_at)]
    if text.rstrip("s") in _KINDS:
        return [item for item in pending if item.kind == text.rstrip("s")]
    said = re.search(r"\b(timer|reminder|alarm)s?\b", text)
    kind = said[1] if said else None
    words = re.sub(r"\b(?:timer|reminder|alarm)s?\b", " ", text)
    words = re.sub(r"^(?:at|for|about|to|called|named) ", "", " ".join(words.split()))
    now = now or datetime.now()
    try:
        by_name = bool(words) and not read_time(words, now).clock
    except ValueError:
        by_name = bool(words)
    same = [item for item in pending if kind is None or item.kind == kind]
    for items in (same, pending):  # you may call a reminder an alarm
        found = _due_then(items, words, now) or [
            item
            for item in items
            if by_name and fuzz.partial_ratio(words, item.message.casefold()) >= MATCH_SCORE
        ]
        if found:
            return found
    return []


def _due_then(items: list[Reminder], words: str, now: datetime) -> list[Reminder]:
    """Those that are due when the words say: "7" is any seven, "tomorrow" all of that day."""
    found = []
    for item in items:
        due = item.due.replace(second=0, microsecond=0)
        for start, early in ((due - timedelta(minutes=1), False), (now, False), (now, True)):
            try:
                named = read_time(words, start, early=early)
            except ValueError:
                continue
            if named.at == due if named.clock else named.at.date() == due.date():
                found.append(item)
                break
    return found


def _not_running_note(ctx: ToolContext) -> str:
    if ctx.services.reminders.running:
        return ""
    return " Keep Jarvis running to hear it."


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, timeout_s=5)
async def set_timer(
    ctx: ToolContext, minutes: float = 0, seconds: float = 0, label: str | None = None
) -> ToolResult:
    """Start a countdown timer that announces when it is done.

    Args:
        minutes: Minutes to count down, for example 5 or 1.5.
        seconds: Extra seconds, for example 30.
        label: Optional name for the timer, for example "pasta".
    """
    total = minutes * 60 + seconds
    if total < 1:
        raise ToolError("A timer needs a duration, for example 5 minutes.")
    if total > MAX_TIMER_S:
        raise ToolError("Timers can run for up to 24 hours. Use a reminder for later times.")
    reminders = ctx.services.reminders
    name = " ".join((label or "").split())
    generic = name.casefold().removeprefix("a ").removeprefix("the ") in _GENERIC_LABELS
    message = duration_words(total) if not name or generic else name
    item = reminders.add("timer", message, reminders.clock() + total)
    data = {"id": item.id, "seconds": round(total), "ends_at": clock_time(item.due)}
    speech = f"Timer set for {duration_words(total)}.{_not_running_note(ctx)}"
    return ToolResult.success(data=data, speech=speech)


def _when_due(
    in_minutes: float | None, at: str | None, every: Every | None, now: datetime
) -> datetime:
    """The first time it goes off. One that comes back takes the next of its days."""
    if in_minutes is not None:
        if in_minutes <= 0:
            raise ToolError("The reminder time must be in the future.")
        return now + timedelta(minutes=in_minutes)
    if at:
        due = parse_at(at, now)
        if every is not None and every.days:
            return every.next(now, due.time())
        return due
    if every is not None and every.minutes:
        return every.next(now, None)
    raise ToolError(
        "Ask the user at what time." if every else
        "Ask the user when: in how many minutes, or at what time."
    )  # fmt: skip


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, timeout_s=5)
async def set_reminder(
    ctx: ToolContext,
    message: str,
    in_minutes: float | None = None,
    at: str | None = None,
    every: str | None = None,
    on_phone: bool = False,
) -> ToolResult:
    """Remind the user about something later, after some minutes or at a clock time, once or again
    and again. For an alarm the message is "Alarm".

    Args:
        message: What to remind the user about, for example "stretch" or "call mom".
        in_minutes: Minutes from now, for "in 10 minutes" (2 hours is 120).
        at: A clock time or date and time, for example "17:30", "5:30 pm", or "2026-10-16 09:00".
        every: Only for one that repeats: "day", "weekday", "monday", "monday and friday",
            "hour", or "30 minutes".
        on_phone: True only when the user asks to be reminded on their phone or to have their
            phone ring ("remind me on my phone", "ring my phone at 7").
    """
    reminders = ctx.services.reminders
    now = datetime.fromtimestamp(reminders.clock())
    again = parse_every(every, now) if every else None
    if every and again is None:
        raise ToolError(
            "I can repeat it every day, on some days of the week, or every few minutes or hours. "
            "Ask the user which."
        )
    due = _when_due(in_minutes, at, again, now)
    text = re.sub(r"^(to|about)\s+", "", " ".join(message.split()), flags=re.I).rstrip(".")
    if not text:
        raise ToolError("Ask the user what the reminder is for.")
    alarm = _ALARM.match(text) is not None
    extra = {
        **({"phone": True} if on_phone else {}),
        **({"every": again.saved()} if again else {}),
    }
    kind = "alarm" if alarm else "reminder"
    item = reminders.add(kind, text, due.timestamp(), extra or None)
    when = _due_words(item, now)
    data = {"id": item.id, "message": text, "due": when, "on_phone": on_phone}
    phone = " Your phone will ring too." if on_phone else ""
    what = f"Alarm set for {when}." if alarm else f"Reminder set for {when}: {text}."
    awake = alarm and due - now > timedelta(minutes=ASLEEP_AFTER_MIN)
    note = _not_running_note(ctx) or (" It rings if the PC is awake then." if awake else "")
    return ToolResult.success(data=data, speech=f"{what}{phone}{note}")


def _due_words(item: Reminder, now: datetime) -> str:
    """ "tomorrow at 9 AM", "9 AM, every day", "every 30 minutes", "2 minutes 10 seconds left"."""
    every = item.every
    if item.kind == "timer":
        return f"{duration_words(max(1, item.due_at - now.timestamp()))} left"
    if every is None:
        return spoken_when(item.due, now)
    return every.words() if every.minutes else f"{clock_time(item.due)}, {every.words()}"


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, timeout_s=5)
async def list_reminders(ctx: ToolContext) -> ToolResult:
    """List the timers and reminders that have not gone off yet."""
    reminders = ctx.services.reminders
    pending = reminders.pending()
    now = datetime.fromtimestamp(reminders.clock())
    if not pending:
        return ToolResult.success(data=[], speech="You have no timers or reminders.")
    items: list[dict[str, Any]] = [
        {
            "kind": "scheduled action" if item.kind == "app" else item.kind,
            "message": item.message,
            "due": _due_words(item, now),
            **({"on_phone": True} if item.on_phone else {}),
        }
        for item in pending
    ]
    first = items[0]
    what = first["due"] if first["kind"] == "alarm" else f"{first['message']}, {first['due']}"
    if len(items) == 1:
        speech = f"One {first['kind']}: {what}."
    else:
        named = f"your alarm, {what}" if first["kind"] == "alarm" else what
        speech = f"You have {len(items)} timers and reminders. The next is {named}."
    return ToolResult.success(data=items, speech=speech)


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, timeout_s=5)
async def cancel_reminder(ctx: ToolContext, which: str) -> ToolResult:
    """Cancel timers or reminders that have not gone off yet.

    Args:
        which: Words from the reminder such as "stretch", or "timer", "alarm", "last", or "all".
    """
    reminders = ctx.services.reminders
    off = reminders.quieten(which)
    if off is not None:
        return ToolResult.success(data={"cancelled": []}, speech=off)
    chosen = match_reminders(reminders.pending(), which, reminders.now())
    if not chosen:
        raise ToolError("That timer or reminder is no longer pending.")
    reminders.cancel([item.id for item in chosen])
    speech = "Cancelled." if len(chosen) == 1 else f"Cancelled {len(chosen)} of them."
    return ToolResult.success(data={"cancelled": [item.message for item in chosen]}, speech=speech)


@cancel_reminder.preparer
async def _prepare_cancel(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    reminders = ctx.services.reminders
    if reminders.quieten(args["which"]) is not None:
        return Prepared(args=args, summary="Stop the alarm that just rang")
    pending = reminders.pending()
    if not pending:
        raise ToolError("There are no timers or reminders to cancel.")
    chosen = match_reminders(pending, args["which"], reminders.now())
    if not chosen:
        names = ", ".join(item.message for item in pending[:3])
        raise ToolError(
            f"No pending timer or reminder matches '{args['which']}'. Pending: {names}."
        )
    exact = {"which": "id:" + ",".join(str(item.id) for item in chosen)}  # what was confirmed
    if len(chosen) == 1:
        item = chosen[0]
        again = f", {item.every.words()}" if item.every else ""
        return Prepared(args=exact, summary=f"Cancel the {item.kind} '{item.message}'{again}")
    names = ", ".join(item.message for item in chosen[:3])
    return Prepared(
        args=exact,
        summary=f"Cancel {len(chosen)} timers and reminders ({names})",
        risk=Risk.CONFIRM,
        reason="this cancels more than one",
    )
