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

from jarvis.core.amounts import digits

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
_SURE = (  # says that it is a time: "3 pm", "10:30", "11 30"
    rf"(?:noon|midnight|\d{{1,2}}(?:[:.]\d{{2}}|\s[0-5]\d){_HALF}?|{_HOUR}{_HALF})"
)
DAY = re.compile(
    rf"\b(?:on\s+)?(?:(?P<near>today|tonight|day after tomorrow|the day after tomorrow|tomorrow)|"
    rf"(?P<week>this|next|coming|the coming)?\s*(?P<name>{_DAYNAME})|"
    rf"(?:the\s+)?(?P<d1>\d{{1,2}})(?:st|nd|rd|th)?(?:\s+of)?\s+(?P<m1>{_MONTH})|"
    rf"(?P<m2>{_MONTH})\s+(?:the\s+)?(?P<d2>\d{{1,2}})(?:st|nd|rd|th)?|"
    r"(?:the\s+)?(?P<d3>\d{1,2})(?:st|nd|rd|th))\b",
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
_YEAR = re.compile(r"\b20\d\d\b")
_FILLER = re.compile(
    r"\b(?:on|at|the|in|from|for|around|about|by|and|till|until|to|of|starting|it|is|make|please|"
    r"o'?clock|sharp)\b|[\s,.;:!?-]+",
    re.I,
)
_LEAD = re.compile(  # "tomorrow's standup", "the 4 o'clock meeting"
    rf"^(?P<when>(?:today|tonight|tomorrow|(?:next\s+)?(?:{_DAYNAME}))(?:'s)?|{_CLOCK})\s+"
    r"(?P<rest>\D.*)$",
    re.I,
)
LENGTH = (
    r"(?:\d+(?:\.5)?|an?|one|two|three|four|half an?)[\s-]*(?:hours?|hrs?|minutes?|mins?)"
    r"(?:\s+and\s+a\s+half)?"
)
_SHIFT = re.compile(rf"^(?:by\s+)?(?P<long>{LENGTH})\s+(?P<way>later|earlier)$", re.I)
WORKDAY = 8  # the first hour that "at 8" means the morning


@dataclass(frozen=True)
class When:
    start: datetime
    end: datetime
    all_day: bool = False


class NotATime(ValueError):
    """The words name no day and no time. The message is for whoever asked."""


# One moment, as people say it. Every word has to be known, because a time that is half understood
# is a wrong time: "half past six tomorrow" once rang at nine (ADR-193).

# When only the part of the day is said, and when only the day is.
PARTS = {"morning": 9, "afternoon": 14, "evening": 18, "night": 20}
_PART_HOURS = {"morning": range(12), "afternoon": range(12, 18), "evening": range(15, 24)}
_MERIDIEM = re.compile(r"(?<=\d)\s*([ap])\s?m\b|\b([ap]) m\b")
_BY = re.compile(r"^(?:at|by|for|around|about|on|in)\s+|\s+(?:at|on)$|^,|,$")
_TOLD = re.compile(
    r"(?:(?P<n>half|a quarter|quarter|\d{1,2})(?: minutes?| mins?)? (?P<way>past|after|to|till) )?"
    r"(?P<h>\d{1,2})(?:[:. ](?P<m>\d{2}))?(?: ?(?P<half>[ap])m)?"
)
_RUN_TOGETHER = re.compile(r"(?P<h>\d{1,2})(?P<m>[0-5]\d)(?: ?(?P<half>[ap])m| hours)?")


@dataclass(frozen=True)
class Named:
    """A moment that words name. `clock`: whether they said a time and not only a day."""

    at: datetime
    clock: bool


def _hour(told: re.Match[str], part: str) -> tuple[int, int, bool] | None:
    """The hour, the minute, and whether it is clear which half of the day it is in."""
    hour, minute, half = int(told["h"]), int(told["m"] or 0), told["half"]
    if hour > 23 or minute > 59 or (half and not 1 <= hour <= 12):
        return None
    sure = bool(half) or hour == 0 or hour > 12 or told["h"].startswith("0")
    if half:
        hour = hour % 12 + (12 if half == "p" else 0)
    elif not sure and part:
        if part == "night":
            hour = 0 if hour == 12 else hour + 12 if hour >= 6 else hour
        elif part == "morning":
            hour %= 12
        elif hour != 12:
            hour += 12
        sure = True
    if part in _PART_HOURS and hour not in _PART_HOURS[part]:
        return None  # "11 in the afternoon"
    return hour, minute, sure


def read_time(text: str, now: datetime, *, early: bool = False, next_one: bool = True) -> Named:
    """The moment that these words name: "half past six tomorrow", "9 tonight", "on the 5th".

    An hour that may be in either half of the day is, without a day, the next one to come
    (`next_one`), and else one between 8 and 8. `early`, for an alarm: 3 to 11 are in the morning.
    Raises `NotATime` for anything else, also for a moment that has passed.
    """
    said = " ".join(text.casefold().replace("\u2019", "'").split())
    unknown = NotATime(f"I don't know when '{text.strip()}' is.")
    said = re.sub(r"\b([ap])\.\s?m\b\.?", r"\1m", said)
    said = re.sub(r"\s*o'?\s?clock\b|\b(?:sharp|exactly|on the dot)\b", " ", said)
    said = re.sub(r"\bmidday\b", "noon", said).strip(" .!?")
    days = list(DAY.finditer(said))
    if len(days) > 1:
        raise unknown
    day = day_in(days[0], now) if days else None
    near = (days[0]["near"] or "") if days else ""
    rest = DAY.sub(" ", said)
    parts = list(PART.finditer(rest))
    if len(parts) > 1:
        raise unknown
    part = parts[0]["part"] if parts else "night" if near == "tonight" else ""
    this = bool(parts) and "this" in parts[0][0]
    rest = digits(PART.sub(" ", rest))
    rest = re.sub(r"(\d) (?:oh|o|0) (\d)\b", r"\1:0\2", rest)
    rest = _MERIDIEM.sub(lambda m: f" {m[1] or m[2]}m", rest)
    rest = " ".join(rest.split())
    while rest != (shorter := _BY.sub("", rest).strip()):
        rest = shorter
    if rest in ("at", "on", "in", "by", "for"):
        rest = ""
    today = day is None or day == now.date()
    if not rest:
        if not days and not parts:
            raise unknown
        at = datetime.combine(day or now.date(), time(PARTS[part] if part else 9))
        if at <= now and today and not part:  # "friday", said on a Friday at noon
            if near or not days or not days[0]["name"]:
                raise NotATime("That time has already passed.")
            at += timedelta(days=7)
        elif at <= now and day is None and not this and part != "night":
            at += ONE_DAY  # "in the morning", said at noon
        elif at <= now:
            raise NotATime("That time has already passed.")
        return Named(at, clock=False)
    if rest in ("noon", "midnight"):
        if rest == "midnight" and not today:
            raise unknown  # the one before that day, or the one after it?
        at = datetime.combine(day or now.date(), time(12 if rest == "noon" else 0))
        if at <= now and (rest == "midnight" or day is None):
            at += ONE_DAY
        if at <= now:
            raise NotATime("That time has already passed.")
        return Named(at, clock=True)
    told = _TOLD.fullmatch(rest)
    if told is None:
        together = _RUN_TOGETHER.fullmatch(rest)  # "set an alarm for 630"
        if together is None or 19 <= int(together["h"]) <= 20:  # a year, more likely
            raise unknown
        half = f" {together['half']}m" if together["half"] else ""
        rest = f"{together['h']}:{together['m']}{half}"
        told = _TOLD.fullmatch(rest)
        assert told is not None
    # In a calendar "10 to 1" is three hours, and "20 to 5" can only be twenty minutes before five.
    span = not next_one and told["way"] == "to" and told["n"] in {str(n) for n in range(1, 13)}
    found = None if span or (told["n"] and told["m"]) else _hour(told, part)
    if found is None:
        raise unknown
    hour, minute, sure = found
    shift = {"half": 30, "quarter": 15, "a quarter": 15}.get(told["n"] or "", 0)
    if told["n"] and not shift:
        shift = int(told["n"])
        if shift > 59:
            raise unknown
    if (told["way"] or "").startswith("t"):
        shift = -shift
    usual = hour + 12 if not sure and hour < WORKDAY else hour
    hours = [hour % 12, hour % 12 + 12] if not sure and today and next_one else [usual]
    if not sure and early and 3 <= hour <= 11 and near != "today":
        hours, usual = [hour], hour
    late = part == "night" and sure and hour < 6  # "2 at night" comes after the evening of a day
    first = (day or now.date()) + (ONE_DAY if late and day is not None else timedelta())
    later = [0, 1] if day is None else [0, 7] if days[0]["name"] and not days[0]["week"] else [0]
    for ahead in later:
        for option in hours if not ahead or day is None else [usual]:
            moved = timedelta(days=ahead, minutes=shift)
            at = datetime.combine(first, time(option, minute)) + moved
            if at > now:
                return Named(at, clock=True)
    raise NotATime("That time has already passed.")


_SAYS_WHEN = re.compile(
    r"^(?:at|by|around|on|in the|this|today|tonight|tomorrow|the day after|noon|midnight|"
    rf"next (?:{_DAYNAME})|(?:{_DAYNAME})|half past|quarter (?:past|to)|"
    r"(?:the )?\d{1,2}(?:st|nd|rd|th)\b)|"
    r"\b(?:[ap]\.?\s?m|o'?clock|tonight|tomorrow|morning|evening|afternoon)\b",
    re.I,
)


# "Text dad about the 5th": the day belongs to what it is about.
_BELONGS = {
    "about", "for", "of", "from", "to", "until", "till", "than", "since", "before", "after",
    "with", "and", "or", "the", "a", "my", "good",
}  # fmt: skip


def split_time(text: str, now: datetime) -> tuple[str, Named] | None:
    """ "call mom at 7 in the morning" as ("call mom", tomorrow at 7): the longest end of the
    sentence that names a moment. None when there is none."""
    words = text.rstrip(" ,.!?").split()
    for start in range(1, len(words)):
        tail = " ".join(words[start:])
        if not _SAYS_WHEN.search(tail) or words[start - 1].casefold() in _BELONGS:
            continue  # "read chapter 7", "say good morning"
        try:
            return " ".join(words[:start]).strip(" ,"), read_time(tail, now)
        except (NotATime, ValueError):
            continue
    return None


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


def hinted(name: str) -> tuple[str, str]:
    """An event as people name it, without the day or time in it: "tomorrow's standup" as
    ("standup", "tomorrow"), "meeting with Ravi on friday" as ("meeting with Ravi", "on friday")."""
    lead = _LEAD.match(name.strip())
    if lead:
        return lead["rest"], re.sub(r"'s$", "", lead["when"])
    return split_when(name)


def fits(start: datetime, hint: str, now: datetime) -> bool:
    """Whether an event starts on the day and at the hour of such a hint."""
    day = DAY.search(hint)
    try:
        if day and day_in(day, now) != start.date():
            return False
        rest = DAY.sub(" ", hint)
        found = FROM.search(rest)
        said = (found["a"] or found["b"]) if found else rest.strip()
        if not said:
            return True
        clock = _clock(said)
    except NotATime:
        return False
    return (clock.hour % 12, clock.minute) == (start.hour % 12, start.minute)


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


def day_in(match: re.Match[str], now: datetime) -> date:
    """The day that `DAY` found."""
    today = now.date()
    if match["near"]:
        near = match["near"].casefold()
        return today + timedelta(days=2 if "after" in near else 1 if near == "tomorrow" else 0)
    if match["name"]:
        ahead = (WEEKDAYS.index(match["name"].casefold()) - today.weekday()) % 7
        if ahead == 0 and (match["week"] or "").casefold() == "next":
            ahead = 7
        return today + timedelta(days=ahead)
    if match["d3"]:  # "the 5th": the next one that there is
        for ahead in range(62):
            day = today + timedelta(days=ahead)
            if day.day == int(match["d3"]):
                return day
        raise NotATime(f"There is no day like '{match[0].strip()}'.")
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


def _nothing_left(said: str) -> None:
    """Words that say something else about the time, such as "next week at 4", are not passed
    over: the day would be a wrong one."""
    rest = _YEAR.sub(" ", said)
    for piece in (DAY, ALL_DAY, FOR, TO, FROM, PART):
        rest = piece.sub(" ", rest)
    rest = re.sub(rf"^[\s,]*{_CLOCK}[\s,]*$", "", rest, flags=re.I)
    if _FILLER.sub("", rest):
        raise NotATime(f"I don't know when '{said.strip()}' is.")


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

    shift = _SHIFT.match(start.strip()) if keep is not None and not keep.all_day else None
    if shift is not None and keep is not None:  # "an hour later"
        by = timedelta(minutes=minutes_in(shift["long"].replace("-", " ")) or 0)
        by = -by if shift["way"].casefold() == "earlier" else by
        if keep.start + by <= now:
            raise NotATime("That time has already passed.")
        return When(keep.start + by, keep.end + by)
    length = minutes_in(end) or None
    if keep is None and (length or not end.strip()):
        try:
            one = read_time(start, now, next_one=False)
        except NotATime:
            pass  # from one time to another, or the whole day, or nothing at all
        else:
            if one.clock:
                return When(one.at, one.at + timedelta(minutes=length or 60))
    said = f"{start} {end}" if re.match(r"\s*(?:to|till|until|for)\b", end) else start
    days = list(DAY.finditer(said))  # "Friday, 1 January": the date says more
    told_day = next((m for m in days if not (m["near"] or m["name"])), days[0] if days else None)
    told_part = PART.search(said)
    _nothing_left(said)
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
    if not begins and bare is None:  # "friday 10 to 1"
        left = PART.sub(" ", TO.sub(" ", without_day))
        bare = re.fullmatch(rf"[\s,]*({_CLOCK})[\s,]*", left, re.I)
    clock_said = (begins["a"] or begins["b"]) if begins else bare[1] if bare else ""
    if not clock_said and not told_day:
        raise NotATime("I don't know when that is.")
    if not clock_said and (keep is None or keep.all_day):
        day = day_in(told_day, now) if told_day else now.date()
        return When(datetime.combine(day, time()), datetime.combine(day, time()), all_day=True)
    clock = _clock(clock_said, part) if clock_said or keep is None else keep.start.time()
    if told_day:
        day = day_in(told_day, now)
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
