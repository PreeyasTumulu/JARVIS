"""Days and times as people say them for an event: "tomorrow at 4", "friday from 3 to 4:30",
"3 january at 10 am for 2 hours". Pure functions.

A reminder takes the next five o'clock to come. A meeting at "4" is in the afternoon and one at
"10" in the morning, so an hour without am or pm is read as one between 8 and 8. Whatever comes out
is read back from the calendar's own page before anything is saved.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
MONTHS = (
    "january", "february", "march", "april", "may", "june", "july", "august", "september",
    "october", "november", "december",
)  # fmt: skip
_WORDS = "one two three four five six seven eight nine ten eleven twelve"
NUMBERS = {word: n for n, word in enumerate(_WORDS.split(), start=1)}
_DAYNAME = "|".join(WEEKDAYS)
_MONTH = "|".join(rf"{name}|{name[:3]}" for name in MONTHS)
_HOUR = rf"(?:\d{{1,2}}(?:[:.]\d{{2}}|\s\d{{2}})?|{'|'.join(NUMBERS)})(?:\s?o'?clock)?"
_HALF = r"(?:\s*[ap]\.?m\b\.?)"
_CLOCK = (
    rf"(?:noon|midnight|(?:half past|quarter past|quarter to)\s+{_HOUR}{_HALF}?|{_HOUR}{_HALF}?)"
)
_SURE = rf"(?:noon|midnight|\d{{1,2}}[:.]\d{{2}}{_HALF}?|{_HOUR}{_HALF})"  # says that it is a time
DAY = re.compile(
    rf"\b(?:on\s+)?(?:(?P<near>today|tonight|day after tomorrow|the day after tomorrow|tomorrow)|"
    rf"(?P<week>this|next|coming|the coming)?\s*(?P<name>{_DAYNAME})|"
    rf"(?:the\s+)?(?P<d1>\d{{1,2}})(?:st|nd|rd|th)?(?:\s+of)?\s+(?P<m1>{_MONTH})|"
    rf"(?P<m2>{_MONTH})\s+(?:the\s+)?(?P<d2>\d{{1,2}})(?:st|nd|rd|th)?)\b",
    re.I,
)
PART = re.compile(r"\b(?:in the |this |at )?(?P<part>morning|afternoon|evening|night)\b", re.I)
FROM = re.compile(rf"\b(?:(?:at|from|around|by)\s+(?P<a>{_CLOCK})|(?P<b>{_SURE}))(?!\w)", re.I)
TO = re.compile(rf"\b(?:to|till|until)\s+(?P<c>{_CLOCK})(?!\w)", re.I)
FOR = re.compile(
    r"\bfor\s+(?P<long>(?:\d+(?:\.5)?|an?|one|two|three|four|half an?|\d+ and a half)\s*"
    r"(?:hours?|hrs?|minutes?|mins?)(?:\s+and\s+a\s+half)?)\b",
    re.I,
)
ALL_DAY = re.compile(r"\b(?:all day|the whole day)\b", re.I)
_PIECES = (DAY, ALL_DAY, FOR, TO, FROM, PART)
WORKDAY = 8  # the first hour that "at 8" means the morning


@dataclass(frozen=True)
class When:
    start: datetime
    end: datetime
    all_day: bool = False


class NotATime(ValueError):
    """The words name no day and no time. The message is for whoever asked."""


def split_when(text: str) -> tuple[str, str]:
    """ "lunch with Ravi on friday at 1" as ("lunch with Ravi", "on friday at 1"). The second is
    empty when the sentence does not end with a day or a time."""
    rest, cut = text.rstrip(" ,.!?"), len(text)
    while True:
        end = len(rest.rstrip(" ,"))
        pieces = [m for p in _PIECES for m in p.finditer(rest) if m.end() == end]
        if not pieces:
            break
        cut = min(m.start() for m in pieces)
        rest = rest[:cut].rstrip(" ,")
    return (rest.strip(" ,"), text[cut:].strip(" ,.!?")) if cut < len(text) else (text.strip(), "")


def _clock(text: str, part: str = "", after: time | None = None) -> time:
    said = " ".join(text.casefold().replace(".m", "m").replace("m.", "m").split())
    if said in ("noon", "midnight"):
        return time(12 if said == "noon" else 0)
    shift = 0
    for words, minutes in (("half past ", 30), ("quarter past ", 15), ("quarter to ", -15)):
        if said.startswith(words):
            said, shift = said.removeprefix(words), minutes
    for word, n in NUMBERS.items():
        said = re.sub(rf"^{word}\b", str(n), said)
    match = re.match(r"(\d{1,2})(?:[:. ](\d{2}))?(?:\s?o'?clock)?\s*([ap])?m?$", said)
    if match is None:
        raise NotATime(f"I couldn't understand the time '{text}'.")
    hour, minute, half = int(match[1]), int(match[2] or 0), match[3]
    if hour > 23 or minute > 59 or (half and not 1 <= hour <= 12):
        raise NotATime(f"'{text}' is not a time.")
    if half:
        hour = hour % 12 + (12 if half == "p" else 0)
    elif 1 <= hour <= 12:
        if part in ("afternoon", "evening", "night"):
            hour = hour % 12 + 12
        elif part != "morning" and hour < WORKDAY:
            hour += 12
        if after is not None and time(hour, minute) <= after and hour < 12:
            hour += 12  # "from 10 to 1"
    moment = datetime(2000, 1, 2, hour, minute) + timedelta(minutes=shift)
    return moment.time()


def _day(match: re.Match[str], now: datetime) -> date:
    today = now.date()
    if match["near"]:
        near = match["near"].casefold()
        return today + timedelta(days=2 if "after" in near else 1 if near == "tomorrow" else 0)
    if match["name"]:
        ahead = (WEEKDAYS.index(match["name"].casefold()) - today.weekday()) % 7
        if ahead == 0 and (match["week"] or "").casefold() == "next":
            ahead = 7
        return today + timedelta(days=ahead)
    month = next(
        n
        for n, name in enumerate(MONTHS, start=1)
        if name.startswith((match["m1"] or match["m2"]).casefold()[:3])
    )
    try:
        day = date(today.year, month, int(match["d1"] or match["d2"]))
        return day if day >= today else day.replace(year=today.year + 1)
    except ValueError as exc:
        raise NotATime(f"There is no day like '{match[0].strip()}'.") from exc


def minutes_in(text: str) -> float | None:
    """ "2 hours", "half an hour", "90 minutes", "an hour and a half" in minutes."""
    said = " ".join(text.casefold().removeprefix("for ").split())
    match = re.match(
        r"(?P<half>half an?|half)?\s*(?P<n>\d+(?:\.\d+)?|an?|one|two|three|four)?"
        r"(?P<more> and a half)?\s*(?P<unit>hours?|hrs?|minutes?|mins?)(?P<late> and a half)?$",
        said,
    )
    if match is None:
        return None
    count = 1.0
    if match["n"]:
        count = float(NUMBERS.get(match["n"], 1 if match["n"][0] == "a" else 0) or match["n"])
    if match["half"]:
        count = 0.5
    count += 0.5 if match["more"] or match["late"] else 0
    return count * (60 if match["unit"].startswith("h") else 1)


def parse_when(start: str, end: str, now: datetime, *, keep: When | None = None) -> When:
    """The start and the end that the words mean. `end` is a time or a length; without one an event
    takes an hour. `keep`: the event as it is, for what the words leave out."""
    try:
        first = datetime.fromisoformat(start.strip())
    except ValueError:
        pass
    else:
        if len(start.strip()) == 10:
            last = date.fromisoformat(end.strip()) if end.strip() else first.date()
            return When(first, datetime.combine(last, time()), all_day=True)
        last_moment = datetime.fromisoformat(end) if end.strip() else first + timedelta(hours=1)
        return When(first, last_moment)

    said = f"{start} {end}" if re.match(r"\s*(?:to|till|until|for)\b", end) else start
    length = minutes_in(end) or None
    told_day, told_part = DAY.search(said), PART.search(said)
    without_day = DAY.sub(" ", said)
    lasts = FOR.search(without_day)
    if lasts:
        length, without_day = minutes_in(lasts["long"]), FOR.sub(" ", without_day)
    until = TO.search(without_day)
    begins = FROM.search(TO.sub(" ", without_day))
    part = told_part["part"].casefold() if told_part else ""
    if told_day and (told_day["near"] or "").casefold() == "tonight":
        part = part or "night"
    bare = None if begins or told_day else re.fullmatch(rf"\s*(?:to\s+)?({_CLOCK})\s*", said, re.I)
    clock_said = (begins["a"] or begins["b"]) if begins else bare[1] if bare else ""
    if not clock_said and not told_day:
        raise NotATime("I don't know when that is.")
    if not clock_said and (keep is None or keep.all_day):
        day = _day(told_day, now) if told_day else now.date()
        return When(datetime.combine(day, time()), datetime.combine(day, time()), all_day=True)
    clock = _clock(clock_said, part) if clock_said or keep is None else keep.start.time()
    if told_day:
        day = _day(told_day, now)
    elif keep is not None:
        day = keep.start.date()
    else:
        day = now.date() if datetime.combine(now.date(), clock) > now else now.date() + ONE_DAY
    begin = datetime.combine(day, clock)
    if begin <= now and told_day and told_day["name"]:  # "friday at 9", said on Friday at ten
        begin += timedelta(days=7)
    if begin <= now:
        raise NotATime("That time has already passed.")
    if until or (end.strip() and length is None):
        finish = datetime.combine(begin.date(), _clock(until["c"] if until else end, part, clock))
        if finish <= begin:
            finish += ONE_DAY
    elif length:
        finish = begin + timedelta(minutes=length)
    else:
        finish = begin + (keep.end - keep.start if keep else timedelta(hours=1))
    return When(begin, finish)


ONE_DAY = timedelta(days=1)

# What a calendar page writes, in English. Which of them it is shows when it gives the known day.
_DATES = (
    "%b %d, %Y", "%d %b %Y", "%B %d, %Y", "%d %B %Y", "%a, %b %d, %Y", "%a, %d %b %Y",
    "%A, %B %d, %Y", "%A, %d %B %Y", "%A, %B %d", "%A, %d %B", "%a, %b %d", "%a, %d %b",
    "%d/%m/%Y", "%m/%d/%Y", "%Y-%m-%d", "%d.%m.%Y", "%d-%m-%Y",
)  # fmt: skip
_CLOCKS = ("%I:%M%p", "%I:%M %p", "%H:%M", "%I%p")


def written_as(shown: str, moment: datetime) -> str | None:
    """The way in which the page writes this day or time, or None when it shows another one."""
    said = " ".join(shown.replace("\u202f", " ").split()).casefold()
    for shape in (*_DATES, *_CLOCKS):
        if in_shape(moment, shape).casefold() == said or moment.strftime(shape).casefold() == said:
            return shape
    return None


def in_shape(moment: datetime, shape: str) -> str:
    """Written that way, without the zeros in front that a page leaves out: "Jan 3", "4:00pm"."""
    text = re.sub(r"(?<![\d:/.-])0(\d)", r"\1", moment.strftime(shape))
    return text.replace("AM", "am").replace("PM", "pm") if shape in _CLOCKS else text
