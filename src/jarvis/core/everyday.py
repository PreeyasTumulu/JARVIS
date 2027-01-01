"""Everyday requests that need no thinking: "set a timer for ten minutes", "close Spotify".

A trip through the local model takes about 3 seconds, and most of what people ask an assistant
all day has one obvious meaning. These shapes turn such a request into its tool call in well
under a millisecond (ADR-121). The rules for adding one:

- It matches the whole request or nothing. "Set a timer for the pasta" goes to the model.
- A name must be exactly an app, site, or Settings page Jarvis knows. "Close enough" is the
  model's job.
- It only proposes a call. The policy gate still decides, and what needs a yes still asks.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import datetime
from typing import Any

from jarvis.core.fast_path import exact_call
from jarvis.tools.base import ToolError
from jarvis.tools.data.crypto import COIN_ALIASES
from jarvis.tools.data.currency import currency_code
from jarvis.tools.system.pc import SETTINGS_PAGES
from jarvis.tools.system.reminders import parse_at
from jarvis.tools.web.addresses import ALIASES, SITES
from jarvis.voice.phrases import is_stop_command, plain, polite_start, strip_wake_word

Call = tuple[str, dict[str, Any]]

STEP = 10  # percent, for "louder" and "dimmer"

_ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
_ONES += "fifteen sixteen seventeen eighteen nineteen"
_NUMBERS = {word: value for value, word in enumerate(_ONES.split())}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "ninety": 90}
_MINUTES = {"second": 1 / 60, "minute": 1.0, "min": 1.0, "hour": 60.0}


def spoken_number(text: str) -> float | None:
    """ "10", "1.5", "ten", "twenty five", "a", "half a"."""
    words = text.replace("-", " ").split()
    if not words:
        return None
    if words in (["a"], ["an"]):
        return 1.0
    if words[0] == "half" and words[1:] in ([], ["a"], ["an"]):
        return 0.5
    if len(words) == 1 and re.fullmatch(r"\d{1,4}(\.\d+)?", words[0]):
        return float(words[0])
    if len(words) == 1:
        value = _NUMBERS.get(words[0], _TENS.get(words[0]))
        return None if value is None else float(value)
    if len(words) == 2 and words[0] in _TENS and 0 < _NUMBERS.get(words[1], 0) < 10:
        return float(_TENS[words[0]] + _NUMBERS[words[1]])
    return None


_PART = re.compile(r"^(?P<n>.+?)(?P<half> and a half)? (?P<unit>second|minute|min|hour)s?$")


def spoken_minutes(text: str) -> float | None:
    """ "ten minutes", "an hour and a half", "1 hour and 20 minutes", "30 seconds" as minutes."""
    text = " ".join(text.casefold().split()).removeprefix("for ")
    extra = 0.0
    late_half = re.fullmatch(r"(.+ (second|minute|hour)s?) and a half", text)
    if late_half:
        text, extra = late_half[1], _MINUTES[late_half[2]] / 2
    total = 0.0
    for piece in re.split(r"(?<=[a-z]) and (?!a half)|, ", text):
        part = _PART.match(piece)
        number = spoken_number(part["n"]) if part else None
        if part is None or number is None:
            return None
        total += (number + (0.5 if part["half"] else 0.0)) * _MINUTES[part["unit"]]
    return round(total + extra, 4) if total > 0 else None


# "Set the brightness to forty", "turn the volume up to 50", "volume down by ten percent", "half
# volume". What is above 100 goes to the model.

_LEVELS = {"full": 100, "max": 100, "the max": 100, "maximum": 100, "the maximum": 100, "half": 50}
_LEVELS |= {"hundred": 100, "a hundred": 100, "one hundred": 100, "minimum": 0, "the minimum": 0}
_KNOB = r"(?P<knob>volume|sound|(?:screen )?brightness)"
_TO = r"(?: (?P<by>to|at|by))? (?P<n>[\w ]{1,20}?)(?: percent)?$"
_KNOBS = (
    re.compile(
        rf"^(?:(?:set|put|turn|change|bring|make|keep) )?(?:the |my )?{_KNOB}(?: (?P<way>up|down))?"
        + _TO
    ),
    re.compile(
        r"^(?P<way>increase|raise|turn up|bring up|lower|reduce|decrease|turn down|bring down) "
        rf"(?:the |my )?{_KNOB}" + _TO
    ),
    re.compile(rf"^(?:go )?(?P<n>full|max|maximum|half) {_KNOB}$"),
)
_MORE = {"up", "increase", "raise", "turn up", "bring up"}


def _level(phrase: str) -> Call | None:
    for shape in _KNOBS:
        match = shape.match(phrase)
        if match is None:
            continue
        found = match.groupdict()
        number = spoken_number(found["n"])
        level = _LEVELS.get(found["n"], None if number is None else round(number))
        if level is None or level > 100 or found["n"] in ("a", "an"):
            return None
        tool = "set_brightness" if found["knob"].endswith("brightness") else "set_volume"
        way = found.get("way")
        if found.get("by") == "by" or (way and not found.get("by")):
            return (tool, {"change": level if way in _MORE else -level}) if way else None
        return tool, {"level": level}
    return None


# Whole phrases

_PC = r"(?:my |the |this )?(?:computer|pc|laptop|screen)"
_MIC = r"(?:my |the )?(?:mic|mike|microphone)"
_BT, _WIFI = r"(?:the |my )?blue ?tooth", r"(?:the |my )?(?:wi ?fi|wlan)"
_WIRELESS: list[tuple[str, Call]] = [
    (
        rf"(?:turn|switch) {word} {name}|(?:turn|switch) {name} {word}|{verb} {name}|{name} {word}",
        ("set_wireless", {"which": which, "on": word == "on"}),
    )
    for name, which in ((_BT, "bluetooth"), (_WIFI, "wifi"))
    for word, verb in (("on", "enable"), ("off", "disable"))
]
_EXACT: list[tuple[re.Pattern[str], Call]] = [
    (re.compile(pattern), call)
    for pattern, call in (
        (r"(?:take |capture )?(?:a |the )?screen ?shot", ("screenshot", {})),
        (rf"lock(?: {_PC})?", ("lock_screen", {})),
        (r"(?:volume up|(?:make it )?louder|turn (?:it|the volume|the sound) up|turn up the "
         r"(?:volume|sound)|(?:increase|raise) the volume)", ("set_volume", {"change": STEP})),
        (r"(?:volume down|(?:make it )?(?:quieter|softer)|turn (?:it|the volume|the sound) down|"
         r"turn down the (?:volume|sound)|(?:decrease|lower|reduce) the volume)",
         ("set_volume", {"change": -STEP})),
        (r"(?:brightness up|(?:make it |make the screen )?brighter|turn (?:the brightness up|up "
         r"the brightness)|(?:increase|raise) the brightness)",
         ("set_brightness", {"change": STEP})),
        (r"(?:brightness down|(?:make it |make the screen )?dimmer|dim the screen|turn (?:the "
         r"brightness down|down the brightness)|(?:decrease|lower|reduce) the brightness)",
         ("set_brightness", {"change": -STEP})),
        (r"(?:switch to |turn on |enable |use |go )?dark (?:mode|theme)(?: on)?",
         ("set_theme", {"mode": "dark"})),
        (r"(?:switch to |turn on |enable |use |go )?light (?:mode|theme)(?: on)?|"
         r"turn off dark mode", ("set_theme", {"mode": "light"})),
        (rf"is {_BT} (?:on|off)", ("set_wireless", {"which": "bluetooth"})),
        (rf"is {_WIFI} (?:on|off)", ("set_wireless", {"which": "wifi"})),
        (rf"mute {_MIC}|(?:turn|switch) off {_MIC}|(?:turn|switch) {_MIC} off|{_MIC} off",
         ("set_microphone", {"on": False})),
        (rf"un ?mute {_MIC}|(?:turn|switch) (?:back )?on {_MIC}|"
         rf"(?:turn|switch) {_MIC} (?:back )?on|{_MIC} (?:back )?on",
         ("set_microphone", {"on": True})),
        (r"take (?:a |my |another )?(?:photo|picture|selfie)(?: of me| with the camera)?",
         ("take_photo", {})),
        (r"(?:show(?: me)?|turn on|display) (?:the )?lyrics(?: of this song| for this song)?|"
         r"lyrics on", ("show_lyrics", {})),
        (r"(?:hide|turn off|stop showing(?: me)?|no more) (?:the )?lyrics|lyrics off",
         ("show_lyrics", {"on": False})),
        (r"(?:show(?: me)? |go to )?(?:the |my )?desktop|minimi[sz]e (?:everything|all windows)",
         ("arrange_window", {"app": "everything", "place": "minimize"})),
        (r"(?:how much battery (?:do i have|have i got|is|is there)(?: left)?|(?:what's |what is )?"
         r"(?:my |the )?battery(?: level| status| percentage| life)?|how's my battery)",
         ("pc_status", {})),
        (r"(?:what time is it|what's the time|what is the time|tell me the time|the time)",
         ("tell_time", {})),
        # Whisper writes "today" as "to date" now and then. The model then looked for a date on the
        # web and read out one from 2023.
        (r"(?:what(?:'s| is) (?:the (?:date|day)(?: today| to date| to day)?|today's (?:date|day)|"
         r"today)|what day is (?:it|today)(?: today| to day)?|"
         r"what date is it(?: today| to date| to day)?)",
         ("tell_time", {"date": True})),
        (r"(?:read|check|show)(?: me)? my (?:new )?(?:notifications|messages)|(?:are there |do i "
         r"have )?any (?:new |unread )?(?:notifications|messages)", ("read_notifications", {})),
        (r"read(?: out)? (?:my|the) screen(?: to me| out| aloud| out loud)?", ("read_screen", {})),
        (r"(?:check|read) my (?:e ?mail|mail|inbox)|(?:do i have |is there )?any (?:new |unread )?"
         r"(?:e ?mails?|mail)", ("read_mail", {})),
        (r"(?:what's|what is|when's|when is) my next (?:meeting|event|call|appointment)",
         ("calendar_events", {"day": "next"})),
        (rf"(?:restart|reboot) {_PC}", ("power", {"action": "restart"})),
        (rf"(?:shut ?down|turn off) {_PC}|shut {_PC} down|turn {_PC} off",
         ("power", {"action": "shut_down"})),
        (r"cancel the (?:shut ?down|restart)", ("power", {"action": "cancel"})),
        (r"open (?:the )?(?:windows )?settings", ("open_settings", {})),
        (r"open my notes", ("open_notes", {})),
        (r"(?:read(?: me)? my notes|what did i note(?: down)? today)", ("read_notes", {})),
        (r"(?:read(?: me)? my notes from yesterday|what did i note(?: down)? yesterday)",
         ("read_notes", {"day": "yesterday"})),
        (r"(?:what's new in ai(?: today)?|any (?:ai|tech) news(?: today)?|the ai news)",
         ("ai_news", {})),
        (r"(?:how long is left in|how much time is left in|how long is left of) my focus session",
         ("focus_status", {})),
        (r"what do you (?:remember|know) about me", ("list_memories", {})),
    )
]  # fmt: skip

BROWSER = r"(?:google )?chrome|(?:microsoft )?edge|brave|firefox|(?:the |my )?(?:web )?browser"
_WHERE = rf"(?: (?:in|on) (?:the |my )?(?P<b>{BROWSER})(?: browser)?)?"
_FIRST = rf"(?:(?:in|on|open|go to|switch to) (?P<a>{BROWSER})(?: and(?: then)?)? )?"
_TABS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(rf"^{_FIRST}(?:{shape}){_WHERE}$"), action)
    for shape, action in (
        (r"(?:(?:open|add|create|make|start|give me|get me)(?: up)? )?(?:a |one |the )?"
         r"(?:(?:brand )?new|another|one more|blank|empty|fresh)(?: new| blank| empty)? tab|"
         r"(?:open|add|create)(?: up)? (?:a )?tab", "new"),
        (r"(?:(?:go|move|switch|change) to |show(?: me)? |open )?(?:the )?next tab", "next"),
        (r"(?:(?:go|move|switch|change)(?: back)? to |show(?: me)? |open )?(?:the )?previous tab|"
         r"go back (?:a|one) tab", "previous"),
        (r"(?:re-?open|bring back|restore|open) (?:the |my )?(?:last )?closed tab(?: again)?|"
         r"re-?open (?:the |that |my )?(?:last )?tab", "reopen"),
        (r"close (?:(?:this|the|that|my) )?(?:current |open )?tab", "close"),
        (r"go back (?:a|one) page|go (?:back )?to the previous page", "back"),
        (r"go forward (?:a|one) page|go to the next page", "forward"),
        (r"(?:refresh|reload) (?:the |this |that )?(?:page|tab|website|site)", "refresh"),
    )
]  # fmt: skip
_DAY = r"today|tonight|tomorrow|(?:on )?(?:mon|tues|wednes|thurs|fri|satur|sun)day"
_TIMER = re.compile(
    r"^(?:(?:set|start)(?: me)? )?(?:a |an )?(?:timer (?:for )?(?P<a>.+)|(?P<b>.+?) timer)$"
)
_WEATHER = re.compile(
    rf"^(?:(?:what's|what is|how's|how is|tell me|check) )?(?:the )?weather(?: like)?"
    rf"(?: (?P<d1>{_DAY}))?(?: (?:in|at) (?P<place>[a-z][a-z .'-]{{1,40}}?))?(?: (?P<d2>{_DAY}))?$"
)
_COUNTRIES = {"uk", "usa", "us", "india", "canada", "australia", "uae", "france", "germany"}
_CALENDAR = re.compile(
    rf"^(?:what's|what is|show me what's) on (?:(?:my |the )?(?:calendar|schedule|agenda)"
    rf"(?: (?:for )?(?P<a>{_DAY}))?|(?P<b>today|tomorrow))$"
)
_SETTINGS = re.compile(r"^open (?:the |my )?(?P<page>[\w -]{2,30}?) settings$")
_REMIND = (
    re.compile(r"^remind me (?:to|that|about) (?P<what>.+?) in (?P<in>[^,]+?)[.!]?$", re.I),
    re.compile(r"^remind me in (?P<in>.+?),? (?:to|that|about) (?P<what>.+?)[.!]?$", re.I),
    re.compile(
        r"^remind me (?:to|that|about) (?P<what>.+?) (?P<at>(?:tomorrow |tonight |today )?at "
        r"[\w:. ]{1,20}?(?: tomorrow| tonight| today)?)[.!]?$",
        re.I,
    ),
)
_SEARCH = (
    re.compile(r"^search (?:on )?(?P<site>[\w ]+?) for (?P<query>.+?)[.!?]?$", re.I),
    re.compile(
        r"^(?:search for|look up|find|search) (?P<query>.+) on (?P<site>[\w ]+?)[.!?]?$", re.I
    ),
)
_FOCUS = re.compile(
    r"^(?:start (?:a |an )?(?P<a>.+?) focus session|(?:start a focus session|focus) for (?P<b>.+))$"
)
_AWAKE = re.compile(rf"^keep {_PC} (?:awake|on)(?: for (?P<time>.+))?$")
_SIGNS = {"$": "usd", "\u20ac": "eur", "\u00a3": "gbp", "\u20b9": "inr"}
_MONEY = re.compile(
    r"^(?:convert |how much (?:is|are) |what(?:'s| is) )?(?P<amount>.+?) (?:to|in|into) "
    r"(?P<to>[a-z ]+?)[?.!]?$",
    re.I,
)
_COIN = re.compile(
    r"^(?:(?:what's|what is) )?(?:the )?(?:price of (?P<a>[a-z ]+?)|(?P<b>[a-z ]+?) price)"
    r"(?: in (?P<in>[a-z ]+))?$"
)
_ADDRESS = re.compile(
    r"^(?:open|go to) (?P<url>(?:https?://)?[\w-]+(?:\.[\w-]+)*\."
    r"(?:com|org|net|in|io|dev|ai|co|app|edu|gov)(?:/\S*)?)$",
    re.I,
)
_SPOTIFY = re.compile(
    r"^(?:(?:play|put(?: on)?(?! (?:it|this|that)\b)) (?P<a>.+?) (?:on|in) spotify|"
    r"(?:open|go to|in|on) spotify(?:,| and)?(?: then)? play (?P<b>.+?))[.!]?$",
    re.I,
)
# Jarvis's own browser, or your own things: not a results page.
_NOT_A_SITE_SEARCH = re.compile(r"\b(browser|my (notes|files|documents|mail|inbox))\b", re.I)


def _place(text: str | None) -> str | None:
    """ "london uk" as "london, uk": speech has no commas, and the place search needs one."""
    if text is None:
        return None
    city, _, last = text.rpartition(" ")
    return f"{city}, {last}" if city and last in _COUNTRIES else text


def _day(text: str | None) -> str | None:
    if text is None:
        return None
    return {"tonight": "today"}.get(text, text.removeprefix("on "))


def _clock_words(text: str) -> str:
    """ "at five" as "at 5", "at five thirty pm" as "at 5:30 pm"."""
    words = [str(_NUMBERS.get(word, _TENS.get(word, word))) for word in text.casefold().split()]
    joined = " ".join(words).removeprefix("at ").replace(" at ", " ")
    return re.sub(r"\b(\d{1,2}) (\d{2})\b", r"\1:\2", joined)


def reminder_call(raw: str, now: datetime) -> Call | None:
    if re.search(r"\b(phone|every|daily|weekly|each)\b", raw, re.I):
        return None  # on the phone, or again and again: more than one meaning
    for shape in _REMIND:
        match = shape.match(raw)
        if match is None:
            continue
        what = match["what"].strip(" ,")
        found = match.groupdict()
        if found.get("in"):
            minutes = spoken_minutes(found["in"])
            if minutes:
                return "set_reminder", {"message": what, "in_minutes": minutes}
        elif found.get("at"):
            at = _clock_words(found["at"])
            try:
                parse_at(at, now)
            except (ToolError, ValueError):
                return None
            return "set_reminder", {"message": what, "at": at}
    return None


def _amount(text: str) -> tuple[float, str] | None:
    """ "$100", "1,500 rupees", or "one hundred dollars" as a number and what it is of."""
    text = text.casefold()
    sign = _SIGNS.get(text[:1])
    words = text[1:].split() if sign else text.split()
    for size in range(min(3, len(words)), 0, -1):
        number = " ".join(words[:size]).replace(",", "")
        rest = " ".join(words[size:])
        hundreds = number.endswith(" hundred")
        value = (
            float(number)
            if re.fullmatch(r"\d+(\.\d+)?", number)
            else spoken_number(number.removesuffix(" hundred"))
        )
        if value is not None and bool(sign) != bool(rest):  # "$100" or "100 dollars", not both
            return value * (100 if hundreds else 1), sign or rest
    return None


def _money(raw: str) -> Call | None:
    match = _MONEY.match(raw)
    amount = _amount(match["amount"]) if match else None
    if match is None or amount is None:
        return None
    try:
        base, target = currency_code(amount[1]), currency_code(match["to"])
    except ToolError:
        return None
    return "convert_currency", {"amount": amount[0], "from_currency": base, "to_currency": target}


def _coin(phrase: str) -> Call | None:
    match = _COIN.match(phrase)
    coin = (match["a"] or match["b"]).strip() if match else ""
    if match is None or coin not in COIN_ALIASES:
        return None
    if not match["in"]:
        return "crypto_price", {"coin": coin}
    try:
        return "crypto_price", {"coin": coin, "currency": currency_code(match["in"])}
    except ToolError:
        return None


def search_call(raw: str) -> Call | None:
    if _NOT_A_SITE_SEARCH.search(raw):
        return None
    spotify = _SPOTIFY.match(raw)
    if spotify:
        return "play_spotify", {"query": spotify["a"] or spotify["b"]}
    for shape in _SEARCH:
        match = shape.match(raw)
        if match:
            site = match["site"].casefold().strip()
            site = ALIASES.get(site, site)
            if site in SITES and site != "google":  # "search google for" wants an answer
                return "search_site", {"site": site, "query": match["query"].strip()}
    return None


def _tab(phrase: str) -> Call | None:
    """ "open a new tab in brave", "go to chrome and open a new tab", "close this tab"."""
    for pattern, action in _TABS:
        match = pattern.match(phrase)
        if match:
            named = re.sub(r"^(?:the |my )", "", match["b"] or match["a"] or "")
            if named and "browser" not in named:
                return "browser_tab", {"action": action, "browser": named}
            return "browser_tab", {"action": action}
    return None


def fixed_phrase(text: str) -> bool:
    """Whether this is, word for word, something with one meaning and nothing in it to mishear: no
    number, name, or time. Not a yes either: that has to be heard for certain."""
    phrase = plain(text)
    return (
        is_stop_command(text)
        or exact_call(text) is not None
        or any(pattern.fullmatch(phrase) for pattern, _ in _EXACT)
    )


def everyday_call(text: str, now: datetime) -> Call | None:
    """The tool and arguments for a request with one meaning, or None for the model."""
    phrase = plain(text)
    for pattern, call in _EXACT:
        if pattern.fullmatch(phrase):
            return call
    tab = _tab(phrase) or _level(phrase)
    if tab is not None:
        return tab
    timer = _TIMER.match(phrase)
    if timer:
        minutes = spoken_minutes(timer["a"] or timer["b"])
        if minutes:
            return "set_timer", {"seconds": round(minutes * 60)}
    weather = _WEATHER.match(phrase)
    if weather and not (weather["d1"] and weather["d2"]):
        place = _place(weather["place"])
        args: dict[str, Any] = {"day": _day(weather["d1"] or weather["d2"]) or "today"}
        return "weather", {**args, "place": place} if place else args
    calendar = _CALENDAR.match(phrase)
    if calendar:
        return "calendar_events", {"day": _day(calendar["a"] or calendar["b"]) or "today"}
    page = _SETTINGS.match(phrase)
    if page and page["page"] in SETTINGS_PAGES:
        return "open_settings", {"page": page["page"]}
    focus = _FOCUS.match(phrase)
    if focus and (minutes := spoken_minutes(focus["a"] or focus["b"])):
        return "focus_start", {"minutes": minutes}
    awake = _AWAKE.match(phrase)
    if awake:
        minutes = spoken_minutes(awake["time"]) if awake["time"] else None
        if minutes or not awake["time"]:
            return "keep_awake", {"minutes": minutes} if minutes else {}
    # These hold your own words, or signs that `plain` drops, so they are read as you said them.
    raw = polite_start(strip_wake_word(" ".join(text.split())))
    address = _ADDRESS.match(raw)
    if address:
        return "open_url", {"url": address["url"]}
    return reminder_call(raw, now) or search_call(raw) or _coin(phrase) or _money(raw)


# Requests about a person. The caller looks the name up: only an exact contact is taken, and
# the policy gate then shows the message, or the name, and asks.

_MESSAGE = re.compile(
    r"^(?:message|text|msg|whatsapp|tell) (?P<who>.+?)(?: on whatsapp)? (?:that|saying) "
    r"(?P<text>.+)$",
    re.I,
)
_CALL = re.compile(r"^(?:call|phone|dial|ring)(?: up)? (?P<who>.+?)(?: on whatsapp)?[.!]?$", re.I)
# "Tell mom that she should rest" has to become "you should rest": work for the model.
_OTHERS = re.compile(r"\b(she|he|they|her|him|them|his|hers|their|theirs)\b", re.I)


def person_request(text: str) -> tuple[str, Callable[[str], Call]] | None:
    raw = polite_start(strip_wake_word(" ".join(text.split())))
    message = _MESSAGE.match(raw)
    if message:
        words = message["text"].strip()
        if _OTHERS.search(words):
            return None
        words = words[0].upper() + words[1:]
        return message["who"], lambda who: ("send_whatsapp", {"contact": who, "message": words})
    call = _CALL.match(raw)
    if call:
        return call["who"], lambda who: ("call_contact", {"contact": who})
    return None


# Requests about an app. The caller looks the name up: only an exact app is taken.

AppCall = Callable[[str], Call]
_APPS: list[tuple[re.Pattern[str], AppCall]] = [
    (
        re.compile(r"^(?:close|quit|exit)(?: the)? (?P<app>[\w .+#-]{2,40}?)(?: app| window)?$"),
        lambda app: ("close_app", {"name": app}),
    ),
    (
        re.compile(
            r"^(?:(?:switch|go|change|jump)(?: over| back)? to|bring up|focus)(?: the)? "
            r"(?P<app>[\w .+#-]{2,40}?)(?: app| window)?$"
        ),
        lambda app: ("focus_app", {"name": app}),
    ),
    (
        re.compile(r"^minimi[sz]e(?: the)? (?P<app>[\w .+#-]{2,40}?)(?: app| window)?$"),
        lambda app: ("arrange_window", {"app": app, "place": "minimize"}),
    ),
    (
        re.compile(r"^maximi[sz]e(?: the)? (?P<app>[\w .+#-]{2,40}?)(?: app| window)?$"),
        lambda app: ("arrange_window", {"app": app, "place": "maximize"}),
    ),
    (
        re.compile(
            r"^(?:put|move|snap)(?: the)? (?P<app>[\w .+#-]{2,40}?) (?:on|to) the left"
            r"(?: half| side)?$"
        ),
        lambda app: ("arrange_window", {"app": app, "place": "left"}),
    ),
    (
        re.compile(
            r"^(?:put|move|snap)(?: the)? (?P<app>[\w .+#-]{2,40}?) (?:on|to) the right"
            r"(?: half| side)?$"
        ),
        lambda app: ("arrange_window", {"app": app, "place": "right"}),
    ),
]
_EXACT += [(re.compile(pattern), call) for pattern, call in _WIRELESS]


def app_request(phrase: str) -> tuple[str, AppCall] | None:
    """The app a request is about, and the call to make when there is such an app."""
    for pattern, call in _APPS:
        match = pattern.match(phrase)
        if match:
            return match["app"].strip(), call
    return None


def as_json(call: Call) -> tuple[str, str]:
    return call[0], json.dumps(call[1], ensure_ascii=False)
