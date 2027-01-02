"""What time and what day it is, here and in other places, and how long until a day (ADR-193)."""

from __future__ import annotations

import re
from datetime import date as calendar_date
from datetime import datetime, timedelta
from functools import cache
from zoneinfo import ZoneInfo, available_timezones

from jarvis.tools.base import Risk, Sensitivity, ToolContext, ToolError, ToolResult
from jarvis.tools.calendar.when import DAY, MONTHS, NotATime, day_in
from jarvis.tools.registry import tool

# The time zones are called after one city each. These are other places people ask for. A country
# with several times is called by the place most of its people live in, and the answer names it.
_PLACES = {
    "America/New_York": "new york city|nyc|washington|washington dc|boston|miami|atlanta|"
    "philadelphia|charlotte|orlando|pittsburgh|new jersey|florida|georgia usa|virginia|ohio|"
    "north carolina|east coast|the east coast|eastern time|est",
    "America/Chicago": "houston|dallas|austin|san antonio|texas|minneapolis|kansas city|"
    "new orleans|nashville|st louis|central time|cst",
    "America/Denver": "salt lake city|colorado|utah|mountain time|mst",
    "America/Los_Angeles": "san francisco|sf|la|seattle|san diego|san jose|las vegas|portland|"
    "california|silicon valley|sacramento|west coast|the west coast|pacific time|pst|redmond",
    "America/Phoenix": "arizona",
    "America/Toronto": "ottawa|montreal|ontario|quebec",
    "America/Vancouver": "british columbia",
    "America/Edmonton": "calgary|alberta",
    "America/Sao_Paulo": "sao paulo|rio|rio de janeiro|brasilia|brazil",
    "America/Mexico_City": "mexico",
    "America/Argentina/Buenos_Aires": "argentina",
    "Europe/London": "uk|the uk|united kingdom|england|britain|great britain|scotland|wales|"
    "manchester|birmingham|edinburgh|glasgow|liverpool|cambridge|oxford|leeds|gmt|greenwich",
    "Europe/Dublin": "ireland",
    "Europe/Paris": "france|lyon|marseille|nice",
    "Europe/Berlin": "germany|munich|frankfurt|hamburg|cologne|stuttgart|dusseldorf",
    "Europe/Madrid": "spain|barcelona|valencia|seville",
    "Europe/Rome": "italy|milan|naples|venice|florence|turin",
    "Europe/Amsterdam": "netherlands|the netherlands|holland|rotterdam|the hague",
    "Europe/Brussels": "belgium",
    "Europe/Zurich": "switzerland|geneva|bern|basel",
    "Europe/Vienna": "austria",
    "Europe/Stockholm": "sweden",
    "Europe/Oslo": "norway",
    "Europe/Copenhagen": "denmark",
    "Europe/Helsinki": "finland",
    "Europe/Warsaw": "poland|krakow",
    "Europe/Prague": "czech republic|czechia",
    "Europe/Lisbon": "portugal|porto",
    "Europe/Athens": "greece",
    "Europe/Istanbul": "turkey|ankara",
    "Europe/Moscow": "russia|st petersburg",
    "Europe/Kyiv": "ukraine|kiev",
    "Asia/Kolkata": "india|mumbai|bombay|delhi|new delhi|bangalore|bengaluru|hyderabad|chennai|"
    "madras|calcutta|pune|ahmedabad|jaipur|kochi|goa|lucknow|surat|nagpur|indore|visakhapatnam|"
    "vizag|vijayawada|ist",
    "Asia/Dubai": "uae|the uae|abu dhabi|sharjah|united arab emirates",
    "Asia/Riyadh": "saudi|saudi arabia|jeddah|mecca|medina",
    "Asia/Qatar": "doha",
    "Asia/Kuwait": "kuwait city",
    "Asia/Singapore": "singapore city",
    "Asia/Shanghai": "china|beijing|shenzhen|guangzhou|wuhan",
    "Asia/Hong_Kong": "hong kong",
    "Asia/Tokyo": "japan|osaka|kyoto",
    "Asia/Seoul": "korea|south korea|busan",
    "Asia/Taipei": "taiwan",
    "Asia/Bangkok": "thailand|phuket",
    "Asia/Jakarta": "indonesia",
    "Asia/Makassar": "bali",
    "Asia/Kuala_Lumpur": "malaysia",
    "Asia/Manila": "philippines|the philippines",
    "Asia/Ho_Chi_Minh": "vietnam|hanoi|ho chi minh city|saigon",
    "Asia/Karachi": "pakistan|lahore|islamabad",
    "Asia/Dhaka": "bangladesh",
    "Asia/Colombo": "sri lanka",
    "Asia/Kathmandu": "nepal",
    "Asia/Tehran": "iran",
    "Asia/Jerusalem": "israel|tel aviv",
    "Australia/Sydney": "australia|canberra|new south wales",
    "Australia/Melbourne": "victoria",
    "Pacific/Auckland": "new zealand|wellington",
    "Africa/Johannesburg": "south africa|cape town|durban|pretoria",
    "Africa/Cairo": "egypt",
    "Africa/Nairobi": "kenya",
    "Africa/Lagos": "nigeria|abuja",
    "UTC": "utc|universal time",
}
# One country, several times: which place the answer is about.
_WIDE = {"america", "usa", "the usa", "us", "the us", "the united states", "united states",
         "the states", "canada"}  # fmt: skip


@cache
def _zones() -> dict[str, str]:
    zones = {}
    for zone in sorted(available_timezones()):
        region, _, city = zone.rpartition("/")
        if region.split("/")[0] in ("Africa", "America", "Asia", "Australia", "Europe", "Pacific"):
            zones[city.replace("_", " ").casefold()] = zone
    for zone, places in _PLACES.items():
        zones.update(dict.fromkeys(places.split("|"), zone))
    return zones


def zone_of(place: str) -> str | None:
    """The time zone of a city or country that is known without the internet."""
    words = " ".join(place.casefold().replace(".", "").split())
    return _zones().get(words) or _zones().get(words.partition(",")[0])


def _clock_words(moment: datetime) -> str:
    return f"{moment.hour % 12 or 12}:{moment:%M} {moment:%p}"


def _elsewhere(place: str, now: datetime) -> ToolResult:
    name = " ".join(place.split())
    if name.casefold() in _WIDE:
        raise ToolError(
            f"There are several times in {name}. Ask the user which city, for example "
            f"{'Toronto' if name.casefold() == 'canada' else 'New York or Los Angeles'}."
        )
    zone = zone_of(name)
    if zone is None:
        raise ToolError(f"I don't know the time zone of {name}. Try the biggest city near it.")
    there = now.astimezone(ZoneInfo(zone))
    days = (there.date() - now.date()).days
    day = {0: "", 1: ", tomorrow", -1: ", yesterday"}.get(days, "")
    name = name if name != name.casefold() else name.title()
    return ToolResult.success(
        data={"place": name, "zone": zone, "now": f"{there:%A %Y-%m-%d %H:%M}"},
        speech=f"It's {_clock_words(there)}{day} in {name}.",
    )


_FIXED = {
    "christmas": (12, 25), "christmas day": (12, 25), "xmas": (12, 25), "christmas eve": (12, 24),
    "new year": (1, 1), "new years": (1, 1), "new year's": (1, 1), "new year's day": (1, 1),
    "new years day": (1, 1), "the new year": (1, 1), "new year's eve": (12, 31),
    "new years eve": (12, 31), "valentine's day": (2, 14), "valentines day": (2, 14),
    "halloween": (10, 31), "republic day": (1, 26), "gandhi jayanti": (10, 2),
    "women's day": (3, 8), "labour day": (5, 1), "may day": (5, 1), "april fools day": (4, 1),
    "april fool's day": (4, 1), "earth day": (4, 22),
}  # fmt: skip
_MONTH = re.compile(rf"(?:the (?P<part>start|beginning|end) of )?(?P<month>{'|'.join(MONTHS)})")


def _easter(year: int) -> calendar_date:
    """Gauss's way, as it is written down for the calendar we use."""
    a, b, c = year % 19, year // 100, year % 100
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    rest = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    m = (a + 11 * h + 22 * rest) // 451
    month, day = divmod(h + rest - 7 * m + 114, 31)
    return calendar_date(year, month, day + 1)


def day_named(text: str, now: datetime) -> tuple[calendar_date, str] | None:
    """The next day that is called this, and its name when it is not just a date: "christmas",
    "the 15th", "20 march", "friday", "the end of june"."""
    words = " ".join(text.casefold().replace("\u2019", "'").split()).strip(" ,.?!")
    words = re.sub(r"^(?:this|next) (?=christmas|easter|new year|halloween)", "", words)
    today = now.date()
    if words in ("easter", "easter sunday"):
        sundays = (_easter(today.year), _easter(today.year + 1))
        return next(sunday for sunday in sundays if sunday >= today), "Easter"
    if words in _FIXED:
        month, day = _FIXED[words]
        found = calendar_date(today.year, month, day)
        name = words.removeprefix("the ")
        title = " ".join(part[:1].upper() + part[1:] for part in name.split())
        return (found if found >= today else found.replace(year=today.year + 1)), title
    month_only = _MONTH.fullmatch(words)
    if month_only:
        month = MONTHS.index(month_only["month"]) + 1
        first = calendar_date(today.year, month, 1)
        if month_only["part"] == "end":
            last = (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)
            return (last if last >= today else last.replace(year=today.year + 1)), ""
        return (first if first >= today else first.replace(year=today.year + 1)), ""
    try:
        return calendar_date.fromisoformat(words), ""
    except ValueError:
        pass
    year = re.search(r",? (1[5-9]\d\d|2[01]\d\d)$", words)
    match = DAY.fullmatch(words[: year.start()].strip() if year else words)
    if match is None or (year and not (match["m1"] or match["m2"])):
        return None
    leap = re.search(r"\b29(?:th)?\b", words) and re.search(r"\bfeb", words)
    starts = [datetime(int(year[1]), 1, 1)] if year else [now]
    if leap and not year:  # the next one that there is
        starts += [datetime(today.year + ahead, 1, 1) for ahead in range(1, 9)]
    for start in starts:
        try:
            return day_in(match, start), ""
        except NotATime:
            continue
    return None


def _that_day(text: str, now: datetime) -> ToolResult:
    named = day_named(text, now)
    if named is None:
        raise ToolError(f"I don't know which day '{text}' is. Try a date such as 15 March.")
    day, name = named
    away = (day - now.date()).days
    told = f"{day:%A}, {day.day} {day:%B}" + (f" {day.year}" if day.year != now.year else "")
    told = f"{name} is on {told}" if name else told
    lasts = {0: "today", 1: "tomorrow", -1: "yesterday"}.get(
        away, f"{away:,} days from today" if away > 0 else f"{-away:,} days ago"
    )
    return ToolResult.success(
        data={"day": day.isoformat(), "weekday": f"{day:%A}", "days_away": away},
        speech=f"{told}, {lasts}." if name else f"That's {told}, {lasts}.",
    )


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PUBLIC, timeout_s=5)
async def tell_time(
    ctx: ToolContext, date: bool = False, place: str | None = None, day: str | None = None
) -> ToolResult:
    """The current time, here or in another city, or today's date and weekday, or which weekday
    another day is and how many days away ("how many days until Christmas").

    Args:
        date: true for the date or the day of the week, false for the time.
        place: Only when another place was named: its city, for example "London".
        day: Only when another day was named: that day, for example "christmas" or "15 march".
    """
    now = datetime.fromtimestamp(ctx.services.reminders.clock())
    if day and day.casefold().strip() not in ("today", "now"):
        return _that_day(day, now)
    if place and place.strip():
        return _elsewhere(place, now.astimezone())
    speech = f"It's {now:%A}, {now.day} {now:%B %Y}." if date else f"It's {_clock_words(now)}."
    return ToolResult.success(data={"now": f"{now:%A %Y-%m-%d %H:%M}"}, speech=speech)
