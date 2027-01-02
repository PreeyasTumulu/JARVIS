"""When a reminder comes back: "every day at 9", "every Monday", "every 30 minutes" (ADR-193)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from datetime import time as clock
from typing import Any

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_NAMES = "|".join(WEEKDAYS)
MIN_MINUTES = 5  # more often than that is no reminder any more
MAX_MINUTES = 24 * 60

# How people say it. Also used to notice that a request says so.
EVERY = (
    rf"(?:(?:every|each)(?: single)? (?:day|morning|afternoon|evening|night|weekday|weekend|week|"
    rf"hour|half hour|(?:{_NAMES})(?:(?:, | and |, and )(?:{_NAMES}))*|"
    rf"(?:\d{{1,3}}|two|three|four|five|six|ten|fifteen|twenty|thirty|forty five|ninety) "
    rf"(?:minutes?|mins?|hours?))|daily|hourly|on (?:weekdays|weekends|(?:{_NAMES})s))"
)
SAYS_AGAIN = re.compile(
    rf"\b(?:{EVERY}|(?:every|each) (?:month|year|other day|second day)|weekly|monthly|yearly)\b",
    re.I,
)
_COUNTS = {
    "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "ten": 10, "fifteen": 15, "twenty": 20,
    "thirty": 30, "forty five": 45, "ninety": 90,
}  # fmt: skip


@dataclass(frozen=True)
class Every:
    """Some days of the week, at a time, or else every so many minutes."""

    days: tuple[int, ...] = ()
    minutes: int = 0

    def next(self, after: datetime, at: clock | None) -> datetime:
        if self.minutes:
            return after + timedelta(minutes=self.minutes)
        assert at is not None
        for ahead in range(8):
            day = after.date() + timedelta(days=ahead)
            moment = datetime.combine(day, at)
            if moment.weekday() in self.days and moment > after:
                return moment
        raise AssertionError("a week has every day")

    def words(self) -> str:
        """ "every day", "every Monday and Friday", "every 30 minutes"."""
        if self.minutes:
            hours, rest = divmod(self.minutes, 60)
            if rest:
                return f"every {self.minutes} minutes"
            return "every hour" if hours == 1 else f"every {hours} hours"
        if len(self.days) == 7:
            return "every day"
        if self.days == (0, 1, 2, 3, 4):
            return "on weekdays"
        if self.days == (5, 6):
            return "on weekends"
        names = [WEEKDAYS[day].capitalize() for day in self.days]
        return "every " + (" and ".join(names) if len(names) < 3 else
                           f"{', '.join(names[:-1])}, and {names[-1]}")  # fmt: skip

    def saved(self) -> dict[str, Any]:
        return {"minutes": self.minutes} if self.minutes else {"days": list(self.days)}


def saved_every(data: Any) -> Every | None:
    """From the database. What makes no sense counts as a reminder for one time."""
    if not isinstance(data, dict):
        return None
    minutes, days = data.get("minutes"), data.get("days")
    if isinstance(minutes, int) and MIN_MINUTES <= minutes <= MAX_MINUTES:
        return Every(minutes=minutes)
    if isinstance(days, list) and days and all(day in range(7) for day in days):
        return Every(days=tuple(sorted(set(days))))
    return None


def parse_every(text: str, now: datetime) -> Every | None:
    """ "day", "weekday", "monday and thursday", "week", "30 minutes", "hour", or None."""
    said = re.sub(r"^(?:every|each|on)(?: single)?\s+", "", " ".join(text.casefold().split()))
    if said in ("day", "daily", "days", "morning", "afternoon", "evening", "night"):
        return Every(days=tuple(range(7)))
    if said in ("weekday", "weekdays", "workday", "working day"):
        return Every(days=(0, 1, 2, 3, 4))
    if said in ("weekend", "weekends"):
        return Every(days=(5, 6))
    if said in ("week", "weekly"):
        return Every(days=(now.weekday(),))
    if said in ("hour", "hourly", "half hour"):
        return Every(minutes=30 if said == "half hour" else 60)
    lengths = re.fullmatch(r"(?P<n>[a-z ]+?|\d{1,4}) ?(?P<unit>minute|min|hour)s?", said)
    if lengths:
        count = _COUNTS.get(lengths["n"]) or (int(lengths["n"]) if lengths["n"].isdigit() else 0)
        minutes = count * (60 if lengths["unit"] == "hour" else 1)
        return Every(minutes=minutes) if MIN_MINUTES <= minutes <= MAX_MINUTES else None
    names = [word.removesuffix("s") for word in re.split(r",? and |, | ", said) if word]
    if names and all(name in WEEKDAYS for name in names):
        return Every(days=tuple(sorted({WEEKDAYS.index(name) for name in names})))
    return None
