"""More of what people ask all day, each with one meaning (ADR-193).

481 everyday requests were written down without looking at the rules first. 265 of them went to
the model, which takes seconds: "shut down", "set an alarm for 7", "mute the sound", "cancel the
timer", and "hello". What is added to a shape has to follow the rules in core/everyday.py.

Three kinds are kept apart, because hands-free listening hears the whole room:
- a request that can be nothing else ("cancel the timer"): `all_day_call`
- a hint, which is a request when you talk to Jarvis ("it's too loud"): `hint`
- small talk, which needs an answer and no tool ("thank you"): `small_answer`
"""

from __future__ import annotations

import random
import re
from datetime import datetime
from typing import Any

from jarvis.core.amounts import as_digits, clock_words, spoken_minutes, spoken_number
from jarvis.tools.base import ToolError
from jarvis.tools.calendar.when import PARTS, read_time, split_time
from jarvis.tools.data.units import unit_of
from jarvis.tools.system.repeat import EVERY

Call = tuple[str, dict[str, Any]]

STEP = 10  # percent, for "louder" and "dimmer"

_BIT = r"(?: (?:a (?:little|bit|tad)(?: bit)?(?: more)?|slightly|some(?: more)?|more))?"
_A_BIT = r"(?:a (?:little|bit|tad)(?: bit)? |slightly |even |much )?"
_SOUND = r"(?:the |my )?(?:volume|sound|audio|music|speakers?)"
_IT = rf"(?:it|that|this|{_SOUND})"
_PC = r"(?:my |the |this )?(?:computer|pc|laptop|system|machine)"
_SCREEN = r"(?:my |the |this )?(?:screen|display|monitor)"
_LIST = r"(?:reminders?|timers?|alarms?)"
_MINE = r"(?:the |my |all my |all the |all )?"

PHRASES: list[tuple[re.Pattern[str], Call]] = [
    (re.compile(pattern), call)
    for pattern, call in (
        # Sound
        (rf"(?:make {_IT} )?{_A_BIT}louder|(?:turn|bring|crank) {_IT} up{_BIT}|"
         rf"turn up {_SOUND}{_BIT}|volume up{_BIT}|(?:increase|raise) {_SOUND}{_BIT}|"
         rf"(?:a (?:little|bit) )?more volume", ("set_volume", {"change": STEP})),
        (rf"(?:make {_IT} )?{_A_BIT}(?:quieter|softer)|(?:turn|bring) {_IT} down{_BIT}|"
         rf"turn down {_SOUND}{_BIT}|volume down{_BIT}|(?:decrease|lower|reduce) {_SOUND}{_BIT}|"
         rf"(?:a (?:little|bit) )?less volume", ("set_volume", {"change": -STEP})),
        (rf"(?:mute|silence) (?:{_SOUND}|{_PC}|everything)|(?:turn|switch) off {_SOUND}|"
         rf"(?:turn|switch) {_SOUND} off|(?:sound|volume|audio) off",
         ("set_volume", {"mute": True})),
        (rf"un ?mute (?:{_SOUND}|{_PC}|everything)|(?:turn|switch) (?:back )?on {_SOUND}|"
         rf"(?:turn|switch) {_SOUND} (?:back )?on|(?:sound|volume|audio) (?:back )?on",
         ("set_volume", {"mute": False})),
        # Screen
        (rf"make {_SCREEN} {_A_BIT}(?:brighter|lighter)|brighten(?: up)? {_SCREEN}{_BIT}|"
         rf"brighten {_SCREEN} up{_BIT}|turn (?:the |my )?(?:screen )?brightness up{_BIT}|"
         rf"turn up (?:the |my )?(?:screen )?brightness{_BIT}|brightness up{_BIT}",
         ("set_brightness", {"change": STEP})),
        (rf"make {_SCREEN} {_A_BIT}(?:darker|dimmer)|(?:dim|darken) {_SCREEN}{_BIT}|"
         rf"turn (?:the |my )?(?:screen )?brightness down{_BIT}|"
         rf"turn down (?:the |my )?(?:screen )?brightness{_BIT}|brightness down{_BIT}",
         ("set_brightness", {"change": -STEP})),
        # The PC
        (rf"(?:shut ?down|power off|switch off)(?: {_PC})?|power {_PC} off|shut it down",
         ("power", {"action": "shut_down"})),
        (rf"(?:restart|reboot)(?: {_PC})?|restart it", ("power", {"action": "restart"})),
        (rf"put {_PC} to sleep|sleep mode|make {_PC} sleep", ("power", {"action": "sleep"})),
        (rf"(?:log|sign)(?: me)? (?:off|out)(?: (?:of|from))? (?:windows|{_PC})|log off",
         ("power", {"action": "sign_out"})),
        (r"(?:cancel|stop|abort) (?:the |my )?(?:shut ?down|restart|reboot)|"
         rf"(?:don't|do not) (?:shut ?down|restart)(?: {_PC})?", ("power", {"action": "cancel"})),
        (r"lock (?:it|everything|up)", ("lock_screen", {})),
        # "Take out the trash" is what people say to each other.
        (r"(?:empty|clear|clean(?: out)?) (?:the |my )?(?:recycle bin|recycling bin|trash)",
         ("empty_recycle_bin", {})),
        (rf"(?:don't|do not) let (?:{_SCREEN}|{_PC}|it) (?:go to sleep|sleep|turn off|switch off|"
         rf"lock)|keep {_SCREEN} (?:awake|on)|stay awake", ("keep_awake", {})),
        (rf"(?:let|you can let) (?:{_SCREEN}|{_PC}|it) (?:go to sleep|sleep|turn off)(?: again)?|"
         rf"(?:stop keeping|don't keep) (?:{_SCREEN}|{_PC}|it) (?:awake|on)(?: any ?more)?",
         ("keep_awake", {"stop": True})),
        (r"(?:how much|how many gb of|how much free) (?:disk |storage |free |hard ?disk |ssd )?"
         r"(?:space|storage) (?:do i have|have i got|is(?: there)?|is free)(?: left| free)*|"
         r"disk usage", ("pc_status", {"only": "disk"})),
        (r"(?:is (?:it|my laptop|the laptop|my battery|the battery)|am i) charging",
         ("pc_status", {"only": "battery"})),
        (r"how much (?:ram|memory) is (?:being )?(?:used|free|left|in use)|(?:ram|memory) usage",
         ("pc_status", {"only": "memory"})),
        (r"cpu usage", ("pc_status", {"only": "processor"})),
        (rf"(?:how's|how is) {_PC}(?: doing)?|{_PC} status",
         ("pc_status", {})),
        # Time and date
        (r"time|(?:what )?time (?:is it )?(?:right )?now|(?:do )?you (?:have|know) the time|"
         r"(?:the )?current time|what time do you have|what time do we have|got the time",
         ("tell_time", {})),
        (r"(?:the |today's |what |current )?date(?: today)?|what's today|which day is (?:it|today)|"
         r"what day of the week is (?:it|today)", ("tell_time", {"date": True})),
        # Timers, alarms, and reminders
        (rf"(?:what are|what|show(?: me)?|list|read(?: me| out)?|check|tell me|open) {_MINE}"
         rf"{_LIST}(?: do i have| have i set| are set)?|(?:do i have|are there|have i set) "
         rf"(?:any|an?) {_LIST}(?: set| left| running)?|any {_LIST}(?: set)?|"
         r"how (?:much (?:time|longer)|long|many minutes)(?: is| do i have)?(?: left)?"
         r" (?:on|for|in) (?:the|my) timer|how (?:much time|long) is left|how much time left|"
         r"(?:what about|check) (?:the|my) timer", ("list_reminders", {})),
        # What you wrote down
        (r"(?:show|see|open|open up)(?: me)? (?:my|the|today's) notes(?: from today)?",
         ("open_notes", {})),
        (r"(?:show|see|open|open up)(?: me)? (?:yesterday's notes|my notes from yesterday)",
         ("open_notes", {"day": "yesterday"})),
        # The news Jarvis reads
        (r"(?:(?:give|tell|read)(?: me)?|what's|what is|show(?: me)?|any)? ?(?:the )?"
         r"(?:latest |today's |new )?(?:ai|a i|tech|technology) news(?: today| of today)?",
         ("ai_news", {})),
        (r"(?:what are|show(?: me)?) the (?:words|lyrics)(?: of this song| to this song)?|lyrics",
         ("show_lyrics", {})),
    )
]  # fmt: skip

# What Windows lets only you switch: its page opens, with the switch on it. And what people ask
# for by another name than the page has.
_SWITCH = r"(?:(?:turn|switch) (?:on|off)|enable|disable|open|set up)"
_PAGES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(pattern), page)
    for pattern, page in (
        (rf"{_SWITCH} (?:the )?(?:airplane|aeroplane|flight) mode", "airplane mode"),
        (rf"{_SWITCH} (?:the )?(?:night light|night mode|blue light filter)", "night light"),
        (rf"{_SWITCH} (?:the |my )?(?:mobile )?hotspot", "hotspot"),
        (rf"{_SWITCH} (?:the )?(?:battery|energy|power) saver(?: mode)?", "battery"),
        (rf"{_SWITCH} do not disturb(?: mode)?", "focus"),
        (rf"{_SWITCH} (?:the |my |all )?notifications", "notifications"),
        (rf"{_SWITCH} (?:the |my )?vpn|connect to (?:the |my )?vpn", "vpn"),
        (r"(?:connect|switch) to (?:the |my |a |another |a different )?"
         r"(?:wi ?fi|internet|network)(?: network)?|show(?: me)? (?:the )?wi ?fi networks", "wifi"),
        (r"(?:connect|pair)(?: to)? (?:my |the |a )?(?:blue ?tooth )?(?:headphones?|headset|"
         r"earbuds|ear ?phones|airpods|speakers?|blue ?tooth device|new device)", "bluetooth"),
        (r"(?:change|set)(?: up)? (?:my |the |a new )?(?:desktop )?(?:wall ?paper|background)",
         "background"),
        (r"check for (?:windows |system )?updates|update windows|is windows up to date",
         "updates"),
        (r"(?:uninstall|remove) (?:an? |some )?(?:apps?|programs?)", "apps"),
        (r"change (?:the |my )?(?:screen )?resolution", "display"),
        (r"add (?:a|the|my) printer", "printers"),
        (r"change (?:the |my )?(?:mouse|cursor|pointer) speed", "mouse"),
        (r"change (?:the |my )?lock screen(?: picture| photo)?", "lock screen"),
        (r"(?:change|set) (?:the |my )?(?:keyboard|display|windows) language", "language"),
    )
]  # fmt: skip

# A day, as the weather and the calendar take it.
_WEEKDAY = r"(?:mon|tues|wednes|thurs|fri|satur|sun)day"
_DAY = (
    rf"(?:today|tonight|tomorrow|the day after tomorrow|(?:on |this |next )?{_WEEKDAY}|"
    r"(?:this |on the |over the |at the )?weekend)"
)
_PART = r"(?:right now|now|this (?:morning|afternoon|evening)|later(?: today)?|at the moment)"
_WHEN = rf"(?: (?P<d{{}}>{_DAY}|{_PART}|(?:tomorrow|today) (?:morning|afternoon|evening|night)))?"
_KIND = r"(?:hot|cold|warm|sunny|windy|cloudy|humid|nice|cool|chilly|foggy|stormy|clear)"
_WEATHER = re.compile(
    r"^(?:(?:will|is) it (?:going to |gonna |supposed to )?(?:rain|snow|storm|drizzle)(?:ing)?|"
    rf"(?:will|is) it (?:going to be |gonna be |be )?{_KIND}|"
    r"(?:do|will|should) i (?:need|take|carry|bring|wear)(?: an?| my)? "
    r"(?:umbrella|jacket|coat|raincoat|sweater)|"
    r"(?:what's|what is|how's|how is|what will|tell me|check) (?:the )?"
    r"(?:temperature|forecast|weather forecast|weather)(?: be| like)?|"
    rf"how {_KIND} (?:is it|will it be|is it going to be)|(?:the )?(?:temperature|forecast)|"
    r"what will the weather be(?: like)?|any (?:chance of )?rain)"
    r"(?: outside| out)?"
    + _WHEN.format(1)
    + r"(?: (?:in|at) (?P<place>(?!my\b|the\b)[a-z][a-z .'-]{1,40}?))?"
    + _WHEN.format(2)
    + "$"
)
_CALENDAR = re.compile(
    rf"^(?:(?:do i have|have i got|are there|is there) (?:any(?:thing)?|an?|some)?\s*"
    rf"(?:(?:meetings?|events?|appointments?|calls?|plans)(?: on)?|on(?: my calendar)?|planned|"
    rf"scheduled)|(?:what's|what is|how's|how is|show(?: me)?|tell me) my "
    rf"(?:schedule|agenda|calendar|day)(?: look(?:ing)?)?(?: like)?(?: for)?|"
    rf"what (?:meetings|events|appointments) do i have|what do i have(?: to do| on| planned)?|"
    rf"am i (?:free|busy)|(?:my )?(?:schedule|agenda)(?: for)?)"
    rf"(?: (?:for )?(?P<day>{_DAY}|this week|next week))?$"
)
_CANCEL = re.compile(
    rf"^(?:stop|cancel|delete|remove|clear|turn off|switch off|end|dismiss|kill) "
    rf"(?P<all>all )?(?:of )?(?:the |my |that |this )?"
    rf"(?P<which>last |latest |next |[\w ]{{2,30}} )?"
    rf"(?P<kind>{_LIST})(?: (?:about|to|for|at|called|named) (?P<about>.+))?$"
)
_LATER = re.compile(
    r"^(?P<what>shut ?down|turn off|power off|restart|reboot|sleep|go to sleep)"
    rf"(?: {_PC})? (?P<how>in|after|at) (?P<in>.+)$|"
    rf"^(?:shut|turn|switch) {_PC} (?:down|off) (?P<how2>in|after|at) (?P<in2>.+)$|"
    rf"^put {_PC} to sleep (?P<how3>in|after|at) (?P<in3>.+)$"
)
_ALARM = re.compile(
    r"^(?:(?:set|make|create|put|start|give me|i need|add|schedule)(?: me)?"
    r"(?: (?:an?|the|my|another))? )?alarm (?P<when>(?:for|at|in|to) .+)$"
)
_WAKE = re.compile(r"^(?:wake|get) me up (?P<when>.+)$")
_PRICE = re.compile(
    r"^(?:(?:what's|what is|how's|how is|check|show me|tell me) )?(?:the )?(?:(?:price|rate) of )?"
    r"(?:(?P<a>[\w&. ]{2,30}?) (?:stock|share|shares)(?: price| prices)?|"
    r"(?:stock|share) price of (?P<b>[\w&. ]{2,30}?))(?: today| now| doing(?: today)?)?$"
)
_KNOWN = (
    r"gold|silver|crude oil|bank nifty|nifty(?: 50| fifty)?|sensex|nasdaq|dow(?: jones)?|"
    r"s (?:and )?p 500"
)
_INDEX = re.compile(
    r"^(?:(?:what's|what is|how's|how is|check|show me|tell me|how much is) )?(?:the )?"
    rf"(?:(?:price|rate) of )?(?P<name>{_KNOWN})(?: price| rate)?"
    r"(?: doing| at)?(?: today| now| right now)?$"
)
_NUMBER = r"-?\d[\d,]*(?:\.\d+)?|an?|one|half an?|half|[a-z]+(?:[ -][a-z]+)?"
_UNIT = r"[a-z\u00b0][\w\u00b0 /.]{0,24}?"
_UNITS = re.compile(
    r"^(?:(?:convert|calculate|change|turn|what(?:'s| is| are)|how (?:much|many) (?:is|are)|"
    r"how long is|"
    rf"how far is) )?(?P<n>{_NUMBER})?\s?(?P<from>{_UNIT}) (?:to|in|into|as) (?P<to>{_UNIT})$"
)
_HOW_MANY = re.compile(
    rf"^how (?:many|much) (?P<to>{_UNIT}) (?:are |is )?(?:there )?(?:in|make|are|is) "
    rf"(?P<n>{_NUMBER}) ?(?P<from>{_UNIT})$"
)
_TALL = re.compile(  # "5 feet 9 inches in cm", "5'9 in cm"
    r"^(?:(?:convert|what(?:'s| is)|how (?:much|tall) is) )?(?P<ft>\d{1,2}) ?(?:feet|foot|ft|') ?"
    r"(?:and )?(?P<inch>\d{1,2}(?:\.\d+)?) ?(?:inch(?:es)?|in|\"|'')? "
    r"(?:to|in|into) (?P<to>[a-z ]+)$"
)
_CITY_TIME = re.compile(
    r"^(?:what(?:'s| is) the (?:current |local )?time|what time is it|(?:the )?(?:current |local )?"
    r"time|tell me the time)(?: right now| now)? (?:in|at) (?P<place>[a-z][a-z .'-]{1,40}?)"
    r"(?: right now| now)?$"
)
_WHICH_DAY = re.compile(
    r"^(?:what|which) (?:day|date)(?: of the week)? (?:is|was|will be|does|is it)(?: it)? "
    r"(?:on )?(?P<a>.+?)(?: on| fall on| be)?$|"
    r"^(?:how many (?:more )?days|how long|how much longer)(?: is it| are there| is there|"
    r" do we have| are left| left)? (?:until|till|to|before|for) (?P<b>.+)$|"
    r"^when is (?P<c>.+)$|"
    r"^(?:what's|what is|what will be) the (?:date|day) (?:on |for )?(?P<d>.+)$"
)
_FOLDERS = r"downloads?|documents?|desktop|pictures|photos|music|videos"
_FOLDER = re.compile(
    rf"^(?:open(?: up)?|show(?: me)?|go to|take me to|bring up) (?:my |the )?"
    rf"(?P<name>{_FOLDERS})(?P<folder> folder| directory)?$"
)
_FILE = re.compile(
    r"^open(?: up)? (?:the |my )?(?:(?:file|document|pdf|spreadsheet|presentation)"
    r"(?: (?:called|named))? (?P<a>[\w' .()-]{2,60})|(?P<b>[\w' ()-]{1,60}\."
    r"(?:pdf|docx?|xlsx?|pptx?|txt|md|csv|png|jpe?g|mp4|mp3|zip|json|py|html?)))$",
    re.I,
)
_FIND = re.compile(
    r"^(?:find|locate|search for|look for|where(?:'s| is|'re| are)) (?:me )?(?:the |my |a )?"
    r"(?P<kind>file|document|folder|pdf|spreadsheet|presentation)s?"
    r"(?: (?:called|named|with the name))? (?P<name>[\w' .()-]{2,60}?)[.?!]?$",
    re.I,
)
# These are only ever files, so they need no "the file called".
_PAPERS = re.compile(
    r"^(?P<verb>find|locate|open(?: up)?|show(?: me)?|where(?:'s| is)) (?:me )?(?P<what>"
    r"(?:my |the )?(?:(?:latest|old|new|updated|last) )?(?:resume|cv|cover letter|passport|"
    r"aadhaa?r(?: card)?|pan card|mark ?sheets?|offer letter|report card|birth certificate|"
    r"payslips?|salary slips?|driving licen[cs]e|visa|boarding pass|hall ticket|admit card|"
    r"rent agreement|bank statement|tax return))(?: file| pdf| document)?$"
)
_NEWEST = re.compile(
    r"^(?:open|show(?: me)?|find) (?P<what>(?:(?:the |my )?(?:last|latest|newest|most recent) "
    r"(?:(?:file|document|pdf|picture|photo|image|video|zip) )?(?:(?:that )?i (?:just )?downloaded|"
    r"download(?:ed)?(?: file| document| pdf| picture)?|(?:file |document )?(?:in|from) "
    r"(?:my |the )?downloads?(?: folder)?)|(?:the |my )?(?:file|document|pdf|picture|photo|image|"
    r"video|zip|thing) (?:that )?i (?:just|last) downloaded|what i (?:just|last) downloaded|"
    r"(?:the |my )?(?:last|latest|newest|most recent) screen ?shot(?: (?:that )?i took)?))$"
)
_TAKE_NOTE = re.compile(
    r"^(?:(?:take|make) a (?:quick )?note(?:[,:.]\s*|\s+(?!of\b|about\b|for\b|in\b|on\b|with\b|"
    r"from\b|to\b|that\b|saying\b))|(?:take|make) a (?:quick )?note saying(?: that)?[,:]?\s+|"
    r"(?:write|note|jot) (?:this|that|it) down[,:.]?\s+|(?:write|note|jot) down this[,:.]?\s+)"
    r"(?P<text>\S.{1,1999})$",
    re.I | re.S,
)
_REMEMBER = re.compile(
    r"^(?:remember|don't forget|keep in mind) (?:that )?"
    r"(?P<fact>(?:my|i|i'm|i've|our)\b.{3,400})$",
    re.I,
)
# "Remember I have a call" and "remember my name" are not facts to keep as they stand.
_IS_A_FACT = re.compile(
    r"\b(?:is|are|was|were|am|i'm|live|like|love|hate|prefer|work|study|park|parked|have|use|"
    r"drive|speak|need|want|lives?|works?)\b",
    re.I,
)
_REMIND_WHEN = re.compile(r"^remind me (?P<when>.+?),? (?:to|that|about) (?P<what>.+?)[.!]?$", re.I)
_REMIND_WHAT = re.compile(r"^remind me (?:to|that|about) (?P<rest>.+?)[.!]?$", re.I)
_EVERY_WHAT = re.compile(rf"^(?P<what>.+?),? (?P<every>{EVERY})(?: at (?P<at>.+))?$", re.I)
_EVERY_WHEN = re.compile(rf"^(?P<every>{EVERY})(?: at (?P<at>.+))?$", re.I)
_EVERY_FIRST = re.compile(
    rf"^(?P<every>{EVERY})(?: at (?P<at>[\w: ]+?))?,? remind me (?:to|that|about) "
    r"(?P<what>.+?)[.!]?$",
    re.I,
)


def all_day_call(phrase: str, raw: str, now: datetime) -> Call | None:
    """The tool and arguments for one of these requests. `phrase` has nothing around it, and `raw`
    is as you said it."""
    for pattern, call in PHRASES:
        if pattern.fullmatch(phrase):
            return call
    for pattern, page in _PAGES:
        if pattern.fullmatch(phrase):
            return "open_settings", {"page": page}
    for read in (_cancel, _power_later, _weather, _calendar, _the_time, _alarm, _price):
        found = read(phrase, now)
        if found is not None:
            return found
    return _units(raw) or _folder(phrase) or _written(raw) or remind_call(raw, now)


def _cancel(phrase: str, now: datetime) -> Call | None:
    match = _CANCEL.match(phrase)
    if match is None:
        return None
    kind, about = match["kind"].rstrip("s"), (match["about"] or "").strip()
    which = (match["which"] or "").strip()
    if about:  # "the timer for pasta", "my alarm for 7"
        return "cancel_reminder", {"which": about if kind == "reminder" else f"{about} {kind}"}
    if match["all"] or match["kind"].endswith("s"):
        return "cancel_reminder", {"which": f"all {kind}s"}
    if which in ("last", "latest", "next"):
        return "cancel_reminder", {"which": which}
    if which:  # "the pasta timer", "my 7 am alarm"
        return "cancel_reminder", {"which": which if kind != "alarm" else f"{which} alarm"}
    return "cancel_reminder", {"which": kind}


def _power_later(phrase: str, now: datetime) -> Call | None:
    match = _LATER.match(phrase)
    if match is None:
        return None
    what = match["what"] or ("sleep" if match["in3"] else "shut down")
    action = "sleep" if "sleep" in what else "restart" if what.startswith("re") else "shut_down"
    when = match["in"] or match["in2"] or match["in3"]
    if (match["how"] or match["how2"] or match["how3"]) == "at":
        at = _at(when, now)
        return ("power", {"action": action, "at": at}) if at else None
    minutes = spoken_minutes(when)
    return ("power", {"action": action, "in_minutes": minutes}) if minutes else None


def _plain_day(said: str | None) -> str:
    """ "tomorrow morning" as "tomorrow", "right now" as "today", "on friday" as "friday"."""
    text = re.sub(r"^(?:on|this) ", "", said or "today")
    for day in ("day after tomorrow", "tomorrow", "weekend"):
        if day in text:
            return day
    return text if re.search(r"day$|week$", text) else "today"


def _weather(phrase: str, now: datetime) -> Call | None:
    match = _WEATHER.match(phrase)
    if match is None or (match["d1"] and match["d2"]):
        return None
    place = match["place"]
    args: dict[str, Any] = {"day": _plain_day(match["d1"] or match["d2"])}
    return "weather", {**args, "place": place} if place else args


def _calendar(phrase: str, now: datetime) -> Call | None:
    match = _CALENDAR.match(phrase)
    if match is None:
        return None
    if not match["day"] and re.match(r"what do i have$|am i (?:free|busy)$", phrase):
        return None  # right now? today? that depends
    if "weekend" in (match["day"] or ""):
        return None  # the calendar knows days and weeks
    return "calendar_events", {"day": _plain_day(match["day"])}


def _the_time(phrase: str, now: datetime) -> Call | None:
    from jarvis.tools.system.clock import day_named, zone_of

    city = _CITY_TIME.match(phrase)
    if city:
        place = re.sub(r"^the ", "", city["place"])
        return ("tell_time", {"place": place}) if zone_of(place) is not None else None
    match = _WHICH_DAY.match(phrase)
    if match is None:
        return None
    named = re.sub(r"^(?:it |it's )", "", match[match.lastgroup or "a"]).strip()
    if day_named(named, now) is None:
        return None
    return "tell_time", {"date": True, "day": named}


def _alarm(phrase: str, now: datetime) -> Call | None:
    alarm, wake = _ALARM.match(phrase), _WAKE.match(phrase)
    match = alarm or wake
    if match is None:
        return None
    when = match["when"]
    message = "Wake up" if wake else "Alarm"
    minutes = spoken_minutes(re.sub(r"^(?:in|for) ", "", when))
    if minutes:
        return "set_reminder", {"message": message, "in_minutes": minutes}
    every = re.search(rf"\b(?P<every>{EVERY})\b", when)
    clock = re.sub(r"^(?:for|at|to|by|around) ", "", when)
    if every:
        clock = " ".join(re.sub(rf"\b{re.escape(every[0])}\b", "", clock).split())
        at = _at(re.sub(r"^(?:for|at) ", "", clock), now, early=True)
        again = {"every": _said_every(every["every"])}
        return ("set_reminder", {"message": message, "at": at, **again}) if at else None
    at = _at(clock, now, early=True)
    return ("set_reminder", {"message": message, "at": at}) if at else None


def _at(said: str, now: datetime, *, early: bool = False) -> str | None:
    """A moment as `set_reminder` takes it. `early`: for an alarm, "7" is in the morning unless you
    say otherwise, and it needs a time."""
    from jarvis.tools.system.reminders import parse_at

    try:
        named = read_time(said, now, early=early)
    except ValueError:
        return None
    if early and not named.clock:
        return None
    short = re.sub(r"^(?:at|for|on|by|around) |\s*o'?clock", "", clock_words(said)).strip(" ,.")
    for words in (short, f"{short} am"):
        try:
            if parse_at(words, now) == named.at:
                return words
        except (ToolError, ValueError):
            continue
    return f"{named.at:%Y-%m-%d %H:%M}"


def _units(raw: str) -> Call | None:
    """Read as it was said: `plain` drops the point in "5.5 miles"."""
    said = " ".join(raw.casefold().replace("\u2019", "'").split()).strip(" ?!.,")
    said = re.sub(r"(?<!a )\bhalf of an? ", "a half ", said.replace("quartz", "quarts"))
    said = as_digits(said, parts=True)
    said = re.sub(r"\b(?:minus|negative) (?=\d)", "-", said)
    said = re.sub(r"(?<=\d) of an? (?=[a-z])", " ", said)  # "two thirds of a cup"
    tall = _TALL.match(said)
    if tall and (unit := unit_of(tall["to"])) is not None and unit.kind == "length":
        feet = int(tall["ft"]) + float(tall["inch"]) / 12
        return "convert_units", {
            "amount": round(feet, 4), "from_unit": "feet", "to_unit": tall["to"]
        }  # fmt: skip
    match = _HOW_MANY.match(said) or _UNITS.match(said)
    if match is None:
        return None
    count, one, other = (match["n"] or "").replace(",", ""), match["from"].strip(), match["to"]
    if count and not count[-1].isdigit() and unit_of(one) is None:  # "square feet", no number
        count, one = "", f"{count} {one}"
    digits = re.fullmatch(r"-?\d+(?:\.\d+)?", count) is not None
    amount = float(count) if digits else spoken_number(count or "a")
    kinds = unit_of(one), unit_of(other.strip())
    if amount is None or kinds[0] is None or kinds[1] is None or kinds[0].kind != kinds[1].kind:
        return None
    return "convert_units", {"amount": amount, "from_unit": one, "to_unit": other.strip()}


_NO_SHARE = re.compile(
    r"^(?:my|our|his|her|their|your|this|that|a|an|the|some|any|in|out of|fair|lion's)\b|^stock$"
)


def _price(phrase: str, now: datetime) -> Call | None:
    index = _INDEX.match(phrase)
    if index and phrase not in ("gold", "silver", "dow"):
        name = "s and p 500" if index["name"].endswith("p 500") else index["name"]
        return "market_data", {"query": name}
    match = _PRICE.match(phrase)
    name = (match["a"] or match["b"]).strip() if match else ""
    if match is None or _NO_SHARE.search(name):
        return None
    return "market_data", {"query": name}


def _folder(phrase: str) -> Call | None:
    newest = _NEWEST.match(phrase)
    if newest:
        return "open_file", {"path": newest["what"]}
    paper = _PAPERS.match(phrase)
    if paper:
        what = re.sub(r"^(?:my|the) ", "", paper["what"])
        if paper["verb"].startswith(("open", "show")):
            return "open_file", {"path": what}
        return "find_file", {"query": what, "kind": "file"}
    match = _FOLDER.match(phrase)
    if match is None:
        return None
    name = match["name"]
    if not match["folder"]:
        if name in ("music", "videos", "desktop", "document", "download"):
            return None  # "open my music" may be Spotify, and the desktop is behind the windows
        if name == "photos":
            return None  # an app
    name = {"photos": "pictures", "document": "documents", "download": "downloads"}.get(name, name)
    return "open_file", {"path": name}


def _written(raw: str) -> Call | None:
    """What keeps your own words: a note, a fact, a file's name."""
    note = _TAKE_NOTE.match(raw)
    if note:
        return "take_note", {"text": note["text"].strip()}
    fact = _REMEMBER.match(raw)
    if fact and _IS_A_FACT.search(fact["fact"]):
        return "remember", {"fact": fact["fact"].strip(" .!")}
    file = _FILE.match(raw.rstrip(".?! "))
    if file:
        return "open_file", {"path": (file["a"] or file["b"]).strip()}
    find = _FIND.match(raw)
    if find:
        kind = "folder" if find["kind"].casefold() == "folder" else "file"
        words = find["name"].strip()
        if find["kind"].casefold() == "pdf":
            words += " pdf"
        return "find_file", {"query": words, "kind": kind}
    return None


def _said_every(text: str) -> str:
    """ "every single Monday" as "monday", the way `set_reminder` takes it."""
    return re.sub(r"^(?:every|each|on)(?: single)?\s+", "", text.casefold()).rstrip()


_EVERY_PART = re.compile(r"^(?:every |each )?(?P<part>morning|afternoon|evening|night)s?$")


def remind_call(raw: str, now: datetime) -> Call | None:
    """Reminders that core/everyday.py does not know: on a day, in the morning, or again and
    again."""
    if re.search(r"\b(?:my|the) phone\b", raw, re.I):
        return None
    first = _EVERY_FIRST.match(raw)
    if first:
        return _again(first["what"], first["every"], first["at"], now)
    said = _REMIND_WHEN.match(raw)
    if said:
        every = _EVERY_WHEN.match(said["when"])
        if every:
            return _again(said["what"], every["every"], every["at"], now)
        at = _at(said["when"], now)
        if at:
            return "set_reminder", {"message": said["what"].strip(" ,"), "at": at}
    what = _REMIND_WHAT.match(raw)
    if what is None:
        return None
    every = _EVERY_WHAT.match(what["rest"])
    if every:
        return _again(every["what"], every["every"], every["at"], now)
    found = split_time(what["rest"], now)
    if found is None:
        return None
    message = found[0]
    tail = what["rest"].rstrip(" .!?")[len(message) :]
    return "set_reminder", {"message": message, "at": _at(tail.strip(" ,"), now)}


def _again(what: str, every: str, at: str | None, now: datetime) -> Call | None:
    part = _EVERY_PART.match(every.casefold())
    args: dict[str, Any] = {"message": what.strip(" ,"), "every": _said_every(every)}
    if part:
        args["every"] = "day"
    # "Every night at 10" is not at ten in the morning.
    clock = _at(f"{at} {part['part']}" if part else at, now) if at else None
    if at and clock is None:
        return None
    if part and not at:
        clock = f"{PARTS[part['part']]:02}:00"
    return "set_reminder", {**args, "at": clock} if clock else args


# "Snooze", "five more minutes", "remind me again in an hour", right after something went off.
_SNOOZE = re.compile(
    r"^(?:snooze(?: (?:it|that|this|(?:the |my )?(?:alarm|reminder|timer)))?(?: for (?P<a>.+))?|"
    r"(?:just |give me |i need )?(?P<b>.+? )(?:more )?(?P<unit>minutes?|hours?)(?: more)?|"
    r"(?:remind|wake|tell) me again(?: (?:in|after) (?P<c>.+?)| later)?)$"
)
SNOOZE_MIN = 10
SNOOZE_WITHIN_S = 10 * 60


def snooze_call(phrase: str, rang: tuple[str, str, float] | None) -> Call | None:
    """`rang`: the kind and the words of what went off last, and how many seconds ago."""
    match = _SNOOZE.match(phrase)
    if match is None or rang is None or rang[2] > SNOOZE_WITHIN_S:
        return None
    length = match["a"] or match["c"] or (match["b"] or "") + (match["unit"] or "")
    if match["b"] and not re.search(r"\bmore\b", phrase):
        return None  # "ten minutes" alone is an answer to something else
    minutes = spoken_minutes(length.replace("more ", "")) if length else float(SNOOZE_MIN)
    if not minutes:
        return None
    kind, words, _ = rang
    if kind == "timer":
        label = {} if spoken_minutes(words) else {"label": words}
        return "set_timer", {"seconds": round(minutes * 60), **label}
    return "set_reminder", {"message": words, "in_minutes": minutes}


# A command with its most important part left out: what to ask, and how the answer completes it.
_A = r"(?:an?|the|another|a new)"
_MISSING: list[tuple[re.Pattern[str], str, str]] = [
    (re.compile(pattern), question, whole)
    for pattern, question, whole in (
        (rf"(?:set|start|create|make)(?: me| up)?(?: {_A})? timer", "For how long?",
         "set a timer for {}"),
        (rf"(?:set|create|make)(?: me| up)?(?: {_A})? alarm|wake me(?: up)?", "For what time?",
         "set an alarm for {}"),
        (rf"(?:set(?: me)?(?: {_A})? alarm for|wake me(?: up)?(?: on)?) (?P<day>tomorrow|"
         rf"(?:on |next )?{_WEEKDAY})(?: morning)?", "For what time?",
         "set an alarm for {day} at {}"),
        (rf"(?:set|create|make|add)(?: me| up)?(?: {_A})? reminder|"
         r"remind me(?: about something| of something| something)?", "What about, and when?",
         "remind me to {}"),
        (r"(?:take|make|write|add|create)(?: me)? (?:a|another)(?: new| quick)? note|"
         r"(?:note|write|jot) (?:this|something) down|(?:note|jot|write) down(?: something| this)?",
         "What should I write down?", "note that {}"),
        (r"(?:open|start|launch) (?:an?|another|some) (?:app|application|program)", "Which one?",
         "open {}"),
        (r"(?:make|create|add) (?:a |an )?(?:new |empty |new empty )?folder",
         "What should it be called?", "make a folder called {}"),
        (r"(?:call|phone|ring) (?:someone|somebody)|make a (?:phone )?call", "Whom?", "call {}"),
    )
]  # fmt: skip
_JOINER = re.compile(r"^(?:(?:set|make) it )?(?:for|to|at|in|about|called|it's|that)\s+", re.I)


def missing(phrase: str) -> tuple[str, str] | None:
    """The question for what was left out ("set a timer": for how long?), and the sentence that
    the answer makes, with {} where it goes."""
    for pattern, question, whole in _MISSING:
        match = pattern.fullmatch(phrase)
        if match:
            return question, whole.replace("{day}", match.groupdict().get("day") or "")
    return None


def completed(whole: str, answer: str) -> str:
    """ "For ten minutes" in "set a timer for {}"."""
    words = answer.strip()
    if not whole.startswith("note"):  # a note keeps your own words
        words = _JOINER.sub("", words.rstrip(" .!?"))
    return whole.replace("{}", words)


# What is a request only when it is said to Jarvis.

_TOO = r"(?:it's|it is|that's|that is|this is|the (?:sound|volume|music|video|screen) is) "
_TOO += r"(?:way |far |much |a bit |a little |still )?too "
_HINTS: list[tuple[re.Pattern[str], Call]] = [
    (re.compile(pattern), call)
    for pattern, call in (
        (_TOO + r"loud", ("set_volume", {"change": -STEP})),
        (_TOO + r"(?:quiet|soft|low)|i (?:can't|cannot|can not) hear (?:it|this|you|anything|"
         r"a thing|"
         r"the (?:song|music|video|sound|audio))(?: well| properly)?|(?:speak|talk)(?: a (?:bit|"
         r"little))? (?:louder|up)", ("set_volume", {"change": STEP})),
        (r"(?:speak|talk)(?: a (?:bit|little))? (?:quieter|softer|more (?:quietly|softly))",
         ("set_volume", {"change": -STEP})),
        (r"next(?: one)?|skip(?: it| this(?: one)?)?", ("media_control", {"action": "next"})),
        (r"(?:go to )?sleep", ("power", {"action": "sleep"})),
        (r"(?:sign|log)(?: me)? out", ("power", {"action": "sign_out"})),
        (_TOO + r"bright", ("set_brightness", {"change": -STEP})),
        (_TOO + r"(?:dark|dim)|i (?:can't|cannot) see the screen",
         ("set_brightness", {"change": STEP})),
    )
]  # fmt: skip


_MY_NAME = re.compile(
    r"^my name(?: is|'s) (?!(?:not|none|no|what|on|in|the|a|an|too|very|so|spelled|written|"
    r"pronounced|missing|wrong)\b)(?P<name>[^\W\d_][\w'.-]*(?: [^\W\d_][\w'.-]*){0,2})$",
    re.I,
)


def hint(phrase: str, raw: str = "") -> Call | None:
    name = _MY_NAME.match(raw.strip(" .!"))
    if name:
        return "remember", {"fact": f"my name is {name['name']}"}
    return next((call for pattern, call in _HINTS if pattern.fullmatch(phrase)), None)


# Small talk. The model answered it well, and after seconds.

WHAT_CAN_I_DO = " What can I do for you?"

_HELLO = re.compile(
    r"(?:hello|hi|hey|hiya|howdy|namaste|good (?:afternoon|evening))(?: there| jarvis| again)*"
)
_THANKS = re.compile(
    r"(?:(?:ok|okay|great|perfect|nice|cool|awesome) )*(?:thanks|thank you|thank u|thx|cheers|"
    r"many thanks)(?: (?:so|very) much| a lot| again| jarvis| buddy| man| bro)*"
)
_PRAISE = re.compile(
    r"(?:(?:that's|that is|that was|you're|you are|it's|it is) )?(?:very |so |really |pretty )?"
    r"(?:good (?:job|work|one|boy|bot)|great (?:job|work)|well done|nice (?:work|job|one)|awesome|"
    r"amazing|perfect|excellent|brilliant|fantastic|wonderful|the best|great|cool|nice)(?: jarvis)?"
)
_BYE = re.compile(
    r"(?:good ?bye|bye(?: bye)?|see you(?: later| soon| tomorrow)?|see ya)(?: jarvis)?"
)
_NIGHT = re.compile(r"good ?night(?: jarvis)?")
_HOW = re.compile(
    r"(?:how (?:are you|are things|is it going|are you doing|have you been)|how's (?:it going|"
    r"everything|life)|what's up|you (?:ok|okay|good))(?: today| doing| jarvis)*"
)
_WHO = re.compile(
    r"(?:who|what) are you|(?:what's|what is) your name|who is jarvis|introduce yourself|"
    r"tell me about yourself|what are you called"
)
_MAKER = re.compile(r"who (?:made|created|built|wrote|developed|programmed|designed) you")
_THERE = re.compile(
    r"(?:are )?you (?:there|awake|listening|online|up)|can you hear me|do you hear me|"
    r"(?:is )?anybody (?:there|home)|you still there|still there"
)
# When nothing is being said or done that could be stopped
_NEVER_MIND = re.compile(
    r"(?:no )?(?:stop(?: it| that| talking)?|never ?mind|cancel(?: that| it)?|forget (?:it|"
    r"about it)|"
    r"leave it|(?:be )?quiet|shut up|hush|shush|(?:that's |that is )?enough|nothing|"
    r"(?:that's|that is) (?:all|it)|i'm (?:done|good|fine))(?: jarvis| thanks| thank you| please|"
    r" now)*"
)
_SPELL = re.compile(
    r"(?:how (?:do you|do i|would you|to|is)|can you|please)? ?(?:spell|spelled|spelling of)"
    r"(?: the word)? (?P<word>[^\W\d_]{2,30})(?: spelled)?|"
    r"how is (?P<other>[^\W\d_]{2,30}) spell(?:ed|t)"
)
_COIN = re.compile(r"(?:flip|toss|throw) a coin|heads or tails")
_DICE = re.compile(r"(?:roll|throw) (?P<n>a|the|two|2)? ?(?:dice|die)")
_ANY_NUMBER = re.compile(
    r"(?:(?:pick|choose|give me|tell me|say|think of) )?(?:a |any )?(?:random )?number "
    r"(?:between|from) (?P<a>\d{1,7}) (?:and|to) (?P<b>\d{1,7})"
)
_WORDS = ("one", "two", "three", "four", "five", "six")


def small_answer(phrase: str) -> str | None:
    """What to answer to small talk, or None. Nothing is done, so no tool is called."""
    if _HELLO.fullmatch(phrase):
        return f"Hello.{WHAT_CAN_I_DO}"
    if _THANKS.fullmatch(phrase):
        return random.choice(("You're welcome.", "Any time.", "Gladly."))
    if _PRAISE.fullmatch(phrase):
        return "Glad that helped."
    if _BYE.fullmatch(phrase):
        return "Goodbye."
    if _NIGHT.fullmatch(phrase):
        return "Good night. Sleep well."
    if _HOW.fullmatch(phrase):
        return f"All good here, thank you.{WHAT_CAN_I_DO}"
    if _WHO.fullmatch(phrase):
        return 'I\'m Jarvis, an assistant that runs on your own PC. Ask me "what can you do".'
    if _MAKER.fullmatch(phrase):
        return "I'm an open-source project, so you can read how every part of me is made."
    if _THERE.fullmatch(phrase):
        return "I'm here."
    if _NEVER_MIND.fullmatch(phrase):
        return "Okay."
    spell = _SPELL.fullmatch(phrase)
    if spell and (spell["word"] or spell["other"]) not in ("it", "that", "this", "my", "the"):
        return ", ".join((spell["word"] or spell["other"]).upper()) + "."
    if _COIN.fullmatch(phrase):
        return random.choice(("Heads.", "Tails."))
    dice = _DICE.fullmatch(phrase)
    if dice:
        one, other = random.randint(1, 6), random.randint(1, 6)
        if dice["n"] in ("two", "2"):
            return (
                f"{_WORDS[one - 1].capitalize()} and {_WORDS[other - 1]}, {one + other} together."
            )
        return f"{_WORDS[one - 1].capitalize()}."
    number = _ANY_NUMBER.fullmatch(phrase)
    if number:
        low, high = sorted((int(number["a"]), int(number["b"])))
        return f"{random.randint(low, high)}."
    return None
