"""What you mean when you do not say it all: "again", "the second one", "close it", "no, in Chrome",
"make it ten", "call her", "what is this page about" (ADR-148, ADR-149).

Everything here looks things up: in the note of the moment (core/moment.py), in the window you look
at, and in the lists of apps and contacts. What cannot be looked up becomes one short question, or
goes to the model together with the request it belongs to. Nothing is guessed, and a match is only a
proposal: it passes the guard and the policy gate like every other call.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, replace
from datetime import datetime

from jarvis.core.amounts import spoken_minutes, spoken_number
from jarvis.core.everyday import (
    BROWSER,
    reminder_call,
)
from jarvis.core.moment import PLACES, Call, Done, Item, Moment, app_calls, things
from jarvis.core.standing import OWN_MEANING, Standing
from jarvis.core.standing import rule as standing_rule
from jarvis.core.tool_routing import SELECTION_EDIT_COMMAND
from jarvis.tools.calendar.when import NUMBERS
from jarvis.tools.mail.compose import spoken_address, worded
from jarvis.tools.naming import containing, spoken_position
from jarvis.tools.system.pc import SETTINGS_PAGES
from jarvis.tools.web.addresses import ALIASES, SITES
from jarvis.voice.addressee import is_request
from jarvis.voice.phrases import is_stop_command, plain, polite_start, strip_wake_word

MAX_WORDS = 14  # a longer sentence says what it means
OPTIONS = 4


@dataclass(frozen=True)
class Front:
    """The window you look at."""

    app: str
    program: str
    browser: bool = False  # a normal browser window, with tabs
    youtube: bool = False


@dataclass(frozen=True)
class Meant:
    """What a sentence means: calls to make, a question to ask, or the whole request for the
    model."""

    calls: tuple[Call, ...] = ()
    question: str = ""
    options: tuple[str, ...] = ()
    then: Callable[[str], Awaitable[Meant | None]] | None = None  # what the answer means
    request: str = ""  # what the model should read this as, and choose its tools by
    note: str = ""  # and what it should know about it
    reply: str = ""  # only say this
    sure: bool = False  # certain without having heard "Jarvis", right after what it is about
    always: bool = False  # and at any other time too
    whole: bool = False  # nothing can follow, so there is no need to wait for more words
    rest: str = ""  # the second half of the sentence, for when this is done (core/joined.py)
    half: str = ""  # and the first half, which these calls are


@dataclass(frozen=True)
class Known:
    """What the words can be about."""

    moment: Moment
    front: Callable[[], Awaitable[Front | None]]
    command: Callable[[str], Awaitable[Call | None]]  # the other rules: "open notepad"
    app: Callable[[str], Awaitable[str | None]]  # an app by its exact name
    person: Callable[[str], str | None]
    now: Callable[[], datetime]


def do(*calls: Call, sure: bool = True, whole: bool = False) -> Meant:
    return Meant(calls=calls, sure=sure, whole=whole)


# "No"

_STRONG = re.compile(
    r"^(?:no+|nope|nah|not (?:that|this|it)(?: one)?|"
    r"i (?:meant?|said|wanted|didn'?t (?:mean|want|ask for|say) (?:that|this|it)(?: one)?|"
    r"did not (?:mean|want|ask for|say) (?:that|this|it))|"
    r"(?:that's|that is|that was|it's|this is) (?:wrong|not (?:it|right|that|the one|"
    r"what i (?:meant|said|asked for|wanted)))|"
    r"(?:that's |that is |it's )?(?:the )?wrong"
    r"(?: (?:one|app|file|video|song|tab|site|person|page|window|chat|browser))?)"
    r"(?:[\s,.!:;-]+|$)",
    re.I,
)
_NOT_A_NO = re.compile(  # "no one lives forever", "no problem"
    r"^no+,? (?:one|body|problem|worries|thanks|thank you|need|more|way|idea|matter|longer)\b", re.I
)
_WEAK = re.compile(r"^(?:wait|sorry|oops|actually|or rather)(?:[\s,.!:;-]+|$)", re.I)
_FILLER = re.compile(r"^(?:(?:hmm+|uh+|um+|oh|ah)[\s,.!:;-]+)+(?=\w)", re.I)
# They hand over a text and say nothing themselves: the model answers from it.
ONLY_READ = {
    "read_window_text", "read_file", "fetch_page", "read_email", "get_selected_file", "web_search",
}  # fmt: skip


_LEAD_IN = re.compile(r"^(?:(?:yes|yeah|yep|sure|great|alright|now|then|also)[\s,]+)+(?=\w)", re.I)
_WANT = re.compile(  # "I want the last one", "take me to the first result"
    r"^(?:i (?:want|need|would like)|i'd like|let's (?:have|take|see)|let me see|give me|get me|"
    r"bring up|take me to) (?=\w)",
    re.I,
)


def without_no(raw: str) -> tuple[bool, bool, str]:
    """(it corrects something, it says so clearly, what is left of the sentence)."""
    clear = weak = False
    while True:
        raw = _FILLER.sub("", raw)
        strong = None if _NOT_A_NO.match(raw) else _STRONG.match(raw)
        match = strong or _WEAK.match(raw)
        if match is None:
            return clear or weak, clear, raw
        clear, weak = clear or strong is not None, weak or strong is None
        raw = polite_start(raw[match.end() :])


def says_no(text: str) -> bool:
    return without_no(polite_start(strip_wake_word(" ".join(text.split()))))[0]


_TALK = re.compile(r"\b(?:i'?ll|i'?m|i am|i was|you|your|we|we're|he|she|they|us)\b", re.I)


_SOMEBODY = re.compile(r"\b(?:me|my|mine|you|your|him|his|her|us|our|them|their|it|this|that)\b")
_ONLY_NO = re.compile(  # "no, don't", "no, leave it": there is nothing to do instead
    r"^(?:don'?t|do not|leave|forget|cancel|stop|never|wait|hold on|thanks?|later|it's|its|not|"
    r"nothing|no|please|jarvis)\b",
    re.I,
)
SHORT = 8  # words


def corrects(text: str) -> bool:
    """Whether this can only be about what Jarvis is doing or asking now: "no, the other file". It
    changes the task instead of waiting for its end, or being just a no (ADR-149)."""
    raw = polite_start(strip_wake_word(" ".join(text.split())))
    _, clear, rest = without_no(raw)
    if not clear or not rest or len(rest.split()) > SHORT:
        return False
    return _TALK.search(rest) is None and _ONLY_NO.match(rest) is None


# Going on, again, more, back

_GO_ON = re.compile(
    r"^(?:(?:please )?(?:continue|carry on|go on|keep going|resume)"
    r"(?: (?:with )?(?:it|that|this|the task|what you were doing|from there|where you (?:left off|"
    r"stopped|were)))?|(?:finish|complete) (?:it|that|the task|what you were doing|what you "
    r"started)|pick up where (?:you|we) left off|(?:where were we))$"
)
_AGAIN = re.compile(
    r"^(?:(?:(?:do|try|run) )?(?:(?:that|it|this|the same(?: thing)?) )?"
    r"(?:again|once more|once again|one more time|another time)|and again|do the same(?: thing)?|"
    r"same again|repeat(?: (?:that|it|this))?|redo (?:that|it))$"
)
_SAY_AGAIN = re.compile(
    r"^(?:say (?:that|it) again|what did you (?:just )?say|come again|pardon(?: me)?|"
    r"repeat (?:that|it|what you (?:just )?said)|what was that|say that once more)$"
)
_MORE = re.compile(
    r"^(?:(?:and |a |some |even |just )?(?P<much>(?:little |tiny )?bit |little |lot |much )?more|"
    r"(?:go )?further|keep (?:going|scrolling)|(?:go )?a (?P<bit>little|bit) further)$"
)
_LESS = re.compile(
    r"^(?:(?:a )?(?:(?:little |tiny )?bit |little )?less|(?:that's |that is )?(?:a bit |a little )?"
    r"too much|not (?:so|that) much|too far)$"
)
_TOO = re.compile(
    r"^(?:(?:it's|it is|that's|that is|this is|ok|okay|still|now) )*(?:(?:a bit|a little|way|much|"
    r"still) )*too (?P<w>loud|quiet|soft|bright|dark|dim|fast|slow)(?: now)?$"
)
_TOO_WHAT = {
    "loud": ("set_volume", -5), "quiet": ("set_volume", 5), "soft": ("set_volume", 5),
    "bright": ("set_brightness", -5), "dark": ("set_brightness", 5), "dim": ("set_brightness", 5),
    "fast": ("video_control", "slower"), "slow": ("video_control", "faster"),
}  # fmt: skip
_OTHER_WAY = re.compile(
    r"^(?:(?:go )?the other (?:way|direction|side)(?: around)?|the opposite|on the other side|"
    r"(?:the )?(?:reverse|other way round))$"
)
_UNDO = re.compile(
    r"^(?:undo (?:that|it|this|what you (?:just )?did)|(?:put|change|bring|set|take|turn) "
    r"(?:it|that) back|take that back|reverse (?:that|it)|"
    r"(?:(?:go|put it|set it|turn it) )?back to (?:how|what|where) it was(?: before)?)$"
)

STEP = 10
_FLIP = {
    "up": "down", "down": "up", "top": "bottom", "bottom": "top", "left": "right",
    "right": "left", "forward": "back", "back": "forward", "faster": "slower", "slower": "faster",
    "next": "previous", "previous": "next", "captions_on": "captions_off",
    "captions_off": "captions_on", "full_screen": "exit_full_screen",
    "exit_full_screen": "full_screen", "mute": "unmute", "unmute": "mute", "dark": "light",
    "light": "dark", "play": "pause", "pause": "play",
}  # fmt: skip
_WAY = {  # the argument that says which way something goes
    "scroll": "direction", "video_control": "action", "media_control": "action",
    "arrange_window": "place", "set_theme": "mode", "browser_tab": "action",
}  # fmt: skip
_LEVELS = {"set_volume", "set_brightness"}
_STEPS = {*_LEVELS, "scroll", "video_control", "media_control", "browser_tab"}
_UNDO_TAB = {"close": "reopen", "reopen": "close", "new": "close", "next": "previous",
             "previous": "next", "back": "forward", "forward": "back"}  # fmt: skip
_OPENED_A_TAB = {"open_url", "search_site", "play_youtube"}
_LOOKED = {  # nothing changed, so "undo that" is about the app in front
    "find_file", "web_search", "read_mail", "whatsapp_read", "clipboard_history", "list_reminders",
    "claude_sessions", "weather", "calendar_events", "market_data", "crypto_price", "sheet_total",
}  # fmt: skip
_BY_CTRL_Z = {"type_text", "press_keys", "click", "rewrite_selection", "improve_prompt"}
CANNOT_UNDO = "I can't take that back."
# One of these is worth an Undo button by itself: hard to take back by hand. "Volume to 30" is not.
_WORTH_A_BUTTON = {
    "move_files", "rename_file", "sort_files", "start_mode", "sheet_sort", "sheet_highlight",
    "sheet_chart",
}  # fmt: skip


def step(done: Done, size: float) -> Call | None:
    """The same again, `size` times as much. Below zero is the other way."""
    tool, args = done.call
    if tool in _LEVELS:
        if args.get("mute") is not None:
            return None
        return tool, {"change": round((args.get("change") or STEP) * size)}
    if tool == "scroll":
        way = str(args.get("direction"))
        if way not in ("up", "down"):
            return None
        pages = round((args.get("pages") or 1) * abs(size), 2)
        return tool, {**args, "direction": _FLIP[way] if size < 0 else way, "pages": pages}
    if tool in ("video_control", "media_control", "browser_tab"):
        way = str(args.get("action"))
        if way not in ("forward", "back", "faster", "slower", "next", "previous"):
            return None
        changed = {**args, "action": _FLIP[way] if size < 0 else way}
        if args.get("amount"):
            changed["amount"] = round(args["amount"] * abs(size))
        return tool, changed
    return None


def other_way(done: Done) -> Call | None:
    tool, args = done.call
    if tool in _LEVELS and args.get("change"):
        return tool, {"change": -args["change"]}
    name = _WAY.get(tool)
    flipped = _FLIP.get(str(args.get(name))) if name else None
    return (tool, {**args, str(name): flipped}) if flipped else None


def undo(done: Done) -> Meant | None:
    """Take back what Jarvis did. None: it changed a text, and the app's own undo does that."""
    tool, args = done.call
    if tool in _BY_CTRL_Z or tool in ONLY_READ or tool in _LOOKED:
        return None
    if done.error is not None:
        return Meant(reply="That did not work, so there is nothing to undo.")
    call: Call | None = None
    item = things_done(done)
    if tool in _LEVELS:
        was = done.data.get("was") if isinstance(done.data, dict) else None
        if args.get("mute") is not None:
            level = {"level": was} if was is not None else {}  # "volume to 30 and mute it"
            call = tool, {**level, "mute": not args["mute"]}
        elif was is not None:
            call = tool, {"level": was}
        elif args.get("change"):
            call = tool, {"change": -args["change"]}
    elif tool == "arrange_window":
        call = tool, {**args, "place": "restore"}
    elif tool == "browser_tab" and args.get("action") in _UNDO_TAB:
        browser = {"browser": args["browser"]} if args.get("browser") else {}
        call = tool, {"action": _UNDO_TAB[args["action"]], **browser}
    elif tool in ("open_app", "close_app"):
        call = "close_app" if tool == "open_app" else "open_app", {"name": args.get("name", "")}
    elif tool in _OPENED_A_TAB:
        from_the_page = isinstance(done.data, dict) and done.data.get("from") == "the page"
        call = "browser_tab", {"action": "back" if from_the_page else "close"}
    elif item is not None and "cancel" in item.calls:
        call = item.calls["cancel"]
    elif tool == "start_mode":
        call = "end_mode", {}
    elif tool == "focus_start":
        call = "focus_end", {}
    elif tool == "keep_awake" and not args.get("stop"):
        call = tool, {"stop": True}
    elif tool in ("move_files", "rename_file", "sort_files", "make_folder"):
        call = "undo_files", {}
    elif tool in ("sheet_sort", "sheet_highlight", "sheet_chart"):
        call = "undo_sheet", {}
    elif tool == "remember" and args.get("fact"):
        call = "forget", {"what": args["fact"]}
    else:
        call = other_way(done)
    return do(call, whole=True) if call else Meant(reply=CANNOT_UNDO)


def _changes(moment: Moment) -> list[Done]:
    """What the last request changed. Looking something up on the way changed nothing."""
    last = moment.last
    did = moment.request(last) if last is not None else []
    return [done for done in did if done.tool not in ONLY_READ and done.tool not in _LOOKED]


def undo_all(moment: Moment) -> Meant | None:
    """ "Undo that" is about the whole request: everything it did, the last thing first. When one
    of them cannot be taken back, it is about the last thing only."""
    last = moment.last
    if last is None:
        return None
    did = _changes(moment)
    ways = [undo(done) for done in reversed(did)]
    calls = [way.calls for way in ways if way is not None and way.calls]
    if len(did) > 1 and len(calls) == len(did):
        return do(*(call for some in calls for call in some), whole=True)
    return undo(last)


def only_looked(tools: Iterable[str]) -> bool:
    return all(tool in ONLY_READ or tool in _LOOKED for tool in tools)


def can_undo(moment: Moment, steps: int) -> bool:
    """Whether to offer Undo for the request that is just over, which took `steps` tools: only
    when all of it can be taken back, and when that is more work than saying it."""
    did = _changes(moment)
    if not did or any(done.error is not None for done in did):
        return False
    if len(moment.request(did[-1])) != steps:
        return False  # a rule's calls: only the last of them is kept (Moment.over)
    if len(did) == 1 and did[0].tool not in _WORTH_A_BUTTON:
        return False
    ways = [undo(done) for done in did]
    return all(way is not None and way.calls for way in ways)


def things_done(done: Done) -> Item | None:
    moment = Moment(lambda: done.at)
    moment.add(done.said, done.tool, done.args, done.data, done.error)
    return moment.thing()


async def _back_or_more(rest: str, known: Known, corrected: bool) -> Meant | None:
    moment = known.moment
    last = moment.last
    stopped = moment.stopped
    if _GO_ON.match(rest) and stopped is not None:
        note = (
            f'(They mean their request before, "{stopped.said}", which was stopped. What stands '
            "above is done already. Do only the rest of it.)"
        )
        if stopped.call is None and not stopped.more:
            return Meant(reply="I had already started that when you stopped me.", sure=True)
        if stopped.call is None:
            return Meant(request=stopped.said, note=note, sure=True, whole=True)
        rest_of_it = Meant(request=stopped.said, note=note) if stopped.more else Meant()
        return replace(rest_of_it, calls=(stopped.call,), sure=True, whole=True)
    if last is None:
        nothing = _AGAIN.match(rest) and not corrected
        return Meant(question="What should I do again?") if nothing else None
    if _SAY_AGAIN.match(rest) and moment.answer and last.tool not in _STEPS:
        return Meant(reply=moment.answer, sure=True)
    if _AGAIN.match(rest):
        if moment.together(last) > 1:
            note = f'(They want their request before done again: "{last.said}".)'
            return Meant(request=last.said, note=note, sure=True)
        return do(last.call, whole=True)
    more, less = _MORE.match(rest), _LESS.match(rest)
    if more or less:
        much = (more["much"] or more["bit"] or "") if more else ""
        size = -0.5 if less else 2 if re.search(r"lot|much", much) else 0.5 if much else 1
        call = step(last, size)
        return do(call, whole=True) if call else None
    too = _TOO.match(rest)
    if too:
        tool, change = _TOO_WHAT[too["w"]]
        if tool != last.tool:
            return None  # "it's too dark" may be about the room
        return do((tool, {"action" if tool == "video_control" else "change": change}))
    if _OTHER_WAY.match(rest):
        call = other_way(last)
        return do(call, whole=True) if call else None
    return undo_all(moment) if _UNDO.match(rest) or (corrected and rest == "undo") else None


# The second one

_VERBS = {
    "open": "open", "show": "open", "show me": "open", "launch": "open", "start": "open",
    "go to": "open", "switch to": "open", "click": "open", "click on": "open", "select": "first",
    "view": "open", "send me": "send",
    "choose": "first", "pick": "first", "take": "first", "try": "first", "use": "first",
    "play": "play", "watch": "play", "read": "read", "read me": "read", "send": "send",
    "cancel": "cancel", "delete": "cancel", "remove": "cancel", "copy": "copy", "paste": "copy",
}  # fmt: skip
_VERB = rf"(?:(?P<verb>{'|'.join(sorted(_VERBS, key=len, reverse=True))}) )?"
_NOUN = (
    r"(?P<noun>ones?|files?|documents?|docs?|results?|links?|pages?|sites?|e?mails?|messages?|"
    r"chats?|videos?|clips?|songs?|reminders?|timers?|items?|things?|sessions?|options?|pdf|sheet)"
)
_ORDINAL = (
    r"first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|sixth|6th|seventh|7th|eighth|8th|"
    r"ninth|9th|tenth|10th|last|top|bottom"
)
_NUMBER = r"\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten"
_TO_PHONE = r"(?P<phone> (?:to|on) (?:my |the )?(?:phone|mobile))?"
_NTH = re.compile(
    rf"^{_VERB}(?:the )?(?:very )?(?P<n>{_ORDINAL})(?: {_NOUN})?(?: in the list)?{_TO_PHONE}$"
)
_NUMBERED = re.compile(
    rf"^{_VERB}(?:the )?(?:number|option|no|result|link|file) (?P<n>{_NUMBER}){_TO_PHONE}$"
)
_BESIDE = re.compile(
    rf"^{_VERB}(?:the )?(?:(?P<way>next|previous|other) {_NOUN}|(?:one|video|file|link|result) "
    r"(?P<side>below|under|underneath|after|above|over|before)(?: (?:that|it|this)(?: one)?)?)$"
)
_ABOUT = re.compile(
    rf"^{_VERB}(?:the )(?:{_NOUN} (?:(?:that|which)(?: is|'s)? )?(?:about|for|from|called|named|"
    r"with|on|by|of|says) (?P<a>.+)|(?P<b>[\w .'&+-]+?) one)"
    rf"{_TO_PHONE}$"
)
_THAT_ONE = re.compile(rf"^{_VERB}that one$")
_SAYS = re.compile(  # "what does the first one say", "what's in the second one"
    r"^(?:what (?:does|did) (?P<a>.+?) (?:say|want|mean)|(?:what's|what is) in (?P<b>.+))$"
)
_FILE_KINDS = {
    "excel": (".xlsx", ".xls", ".csv"), "spreadsheet": (".xlsx", ".xls", ".csv"),
    "word": (".docx", ".doc"), "powerpoint": (".pptx", ".ppt"),
    "presentation": (".pptx", ".ppt"), "pdf": (".pdf",), "text": (".txt", ".md"),
    "picture": (".png", ".jpg", ".jpeg", ".webp"), "image": (".png", ".jpg", ".jpeg", ".webp"),
    "photo": (".jpg", ".jpeg", ".png"),
}  # fmt: skip
_KIND = re.compile(
    rf"^{_VERB}the (?P<k>{'|'.join(_FILE_KINDS)})(?: (?:one|file|document|doc))?{_TO_PHONE}$"
)
_AFTER = {"next", "below", "under", "underneath", "after"}
_VIDEO = {"video", "videos", "clip", "clips"}


@dataclass(frozen=True)
class _Choice:
    verb: str | None
    noun: str
    position: int | None = None  # 1 is the first, -1 the last
    beside: int | None = None  # 1 is the one after what was taken, -1 the one before it
    other: bool = False
    words: str = ""
    bare: bool = False  # "the second": it needs a list to mean anything


def _choice(rest: str) -> _Choice | None:
    match = _NTH.match(rest) or _NUMBERED.match(rest)
    if match:
        found = match.groupdict()
        bare = match["verb"] is None and match.re is _NTH and not found.get("noun")
        if bare and not rest.startswith("the "):
            return None  # "first", "last"
        verb = "send" if match["phone"] else match["verb"]
        if match["verb"] == "send" and not match["phone"]:
            return None  # to whom is for the model
        if match["verb"] == "go to" and match["n"] in ("top", "bottom") and not found.get("noun"):
            return None  # of the page, that is
        noun, place = found.get("noun") or "one", spoken_position(match["n"])
        return _Choice(verb, noun, position=place, bare=bare)
    if _THAT_ONE.match(rest):
        return _Choice(rest.removesuffix("that one").strip() or None, "one", other=True)
    match = _BESIDE.match(rest)
    if match:
        noun = match["noun"] or "one"
        if match["way"] == "other":
            return _Choice(match["verb"], noun, other=True)
        after = (match["way"] or match["side"]) in _AFTER
        return _Choice(match["verb"], noun, beside=1 if after else -1)
    match = _ABOUT.match(rest)
    if match and not (match["verb"] == "send" and not match["phone"]):
        verb = "send" if match["phone"] else match["verb"]
        return _Choice(verb, match["noun"] or "one", words=match["a"] or match["b"])
    return None


async def _by_name(rest: str, items: list[Item], known: Known) -> Meant | None:
    """ "April", "open Ravi's", "the PDF": words that fit exactly one thing in the list."""
    kind = _KIND.match(rest)
    if kind:
        ends = _FILE_KINDS[kind["k"]]
        found = [item for item in items if item.name.casefold().endswith(ends)]
        choice = _Choice("send" if kind["phone"] else kind["verb"], "one")
    else:
        match = re.match(rf"^{_VERB}(?:the )?(?P<w>.+?)(?:'s)?$", rest)
        if match is None or len(match["w"].split()) > 3 or await known.command(rest) is not None:
            return None
        if match["verb"] is None and is_request(rest):
            return None  # "call the bank" is no email from the bank
        words = set(match["w"].split())
        found = [item for item in items if words <= set(re.findall(r"\w+", item.name.casefold()))]
        choice = _Choice(match["verb"], "one")
    if len(found) != 1:
        return None
    verb = _verb_for(found[0], choice.verb)
    return do(found[0].calls[verb], sure=False) if verb else None


async def _one_of_them(rest: str, known: Known, corrected: bool) -> Meant | None:
    wanted = _WANT.sub("", rest)
    says = _SAYS.match(rest)
    if says:
        wanted = f"read {says['a'] or says['b']}"
    choice = _choice(wanted)
    moment = known.moment
    listed = moment.choices()
    if listed and (choice is None or choice.words):
        named = await _by_name(wanted, listed, known)
        if named is not None:
            return named
    if choice is None or (says and not listed):
        return None
    if choice.words and not corrected and await known.command(rest) is not None:
        return None  # "open the chat with Ravi" is no email from Ravi
    found = await _chosen(choice, known, corrected)
    unsure = wanted != rest or choice.bare
    return replace(found, sure=False) if found is not None and unsure else found


async def _chosen(choice: _Choice, known: Known, corrected: bool) -> Meant | None:
    moment = known.moment
    last = moment.subject
    if last is not None and last.tool == "media_control" and choice.beside is not None:
        return do(("media_control", {"action": "next" if choice.beside > 0 else "previous"}))
    items = moment.choices()
    if items and choice.noun not in _VIDEO:
        return _from_list(items, choice, moment.picked())
    front = await known.front()
    searched = last is not None and last.tool in ("search_site", "search_here")
    videos = (front is not None and front.youtube) or (
        searched and last is not None and last.get("site") == "youtube"
    )
    another = corrected or (videos and not choice.bare)
    if last is not None and last.tool == "play_youtube" and another:
        return _another_video(last, choice, corrected)
    if choice.bare:
        return None
    if videos:
        if choice.words:
            return do(("play_youtube", {"query": choice.words}), sure=False)
        if choice.position:
            return do(("play_youtube", {"position": choice.position}))
        if choice.beside is not None:
            return do(("media_control", {"action": "next" if choice.beside > 0 else "previous"}))
        return Meant(question="Which one?")
    if choice.words or choice.noun not in ("one", "ones") or choice.verb in ("click", "click on"):
        return None  # "open the april file", "click the second link": there are words to go by
    return Meant(question="Which one do you mean?")


def _verb_for(item: Item, verb: str | None) -> str | None:
    wanted = _VERBS.get(verb, "first") if verb else "first"
    return item.first if wanted == "first" else wanted if wanted in item.calls else None


def _from_list(items: list[Item], choice: _Choice, picked: int | None) -> Meant | None:
    if _verb_for(items[0], choice.verb) is None:
        return None

    def take(item: Item, sure: bool = True) -> Meant:
        verb = _verb_for(item, choice.verb)
        assert verb is not None
        return do(item.calls[verb], sure=sure)

    if choice.words:
        found = containing(choice.words, items, lambda item: item.name)
        if len(found) == 1:
            return take(found[0])
        return _which(found, take) if found else None
    place = choice.position
    if choice.other:
        if len(items) != 2 or picked is None:
            return _which([item for n, item in enumerate(items) if n != picked], take)
        place = 2 - picked
    elif choice.beside is not None:
        place = (-1 if picked is None else picked) + 1 + choice.beside
    if place is not None and (place == -1 or 1 <= place <= len(items)):
        return take(items[place - 1 if place > 0 else -1])
    there = "is only one" if len(items) == 1 else f"are only {len(items)}"
    return replace(_which(items, take), question=f"There {there}. Which one?")


def _which(items: list[Item], take: Callable[[Item], Meant]) -> Meant:
    """Two or more fit, so ask. The answer is a place among those that fit, or part of a name."""
    names = tuple(item.name for item in items[:OPTIONS])

    async def then(answer: str) -> Meant | None:
        said = plain(without_no(answer)[2])
        choice = _choice(said) or _Choice(None, "one", spoken_position(said), words=said)
        if choice.position:
            place = choice.position
            fits = place == -1 or place <= len(items)
            return take(items[place - 1 if place > 0 else -1]) if fits else None
        found = containing(choice.words, items, lambda item: item.name)
        return take(found[0]) if len(found) == 1 else None

    return Meant(question="Which one?", options=names, then=then)


def _another_video(last: Done, choice: _Choice, corrected: bool) -> Meant | None:
    """ "No, the second one" is on the list that the wrong one came from. That page may be gone by
    now, so the tool remembers its list (ADR-144)."""
    named = {key: last.args[key] for key in ("query", "browser") if last.args.get(key)}
    on_page = isinstance(last.data, dict) and last.data.get("from") == "the page"
    if on_page:
        named.pop("query", None)
    if choice.words:
        return do(("play_youtube", {**named, "query": choice.words}), sure=False)
    now = last.data.get("position") if isinstance(last.data, dict) else None
    now = int(now or last.args.get("position") or 1)
    place = choice.position
    if choice.beside is not None:
        place = now + choice.beside
    if not place:
        return Meant(question="Which one?")
    same = {"instead": True} if corrected and on_page else {}
    if not corrected and not on_page:
        named.pop("query", None)  # "the second one" is on the page you look at now
    return do(("play_youtube", {**named, "position": place, **same}))


# "It", "this", "her"

_IT = re.compile(
    r"^(?P<verb>open|show(?: me)?|reopen|close|quit|exit|minimi[sz]e|maximi[sz]e|restore|"
    r"read(?: me)?|cancel|switch(?: back)? to|go back to) "
    r"(?P<what>(?:it|that|this|them)|(?:this|that) (?:one|window|app|file|page|reminder|timer)|"
    r"(?:the )?(?:current |active )?window)"
    r"(?: again| back| up| to me| out(?: loud)?)?$"
)
_IT_VERBS = {
    "open": "open", "show": "open", "show me": "open", "reopen": "open", "close": "close",
    "quit": "close", "exit": "close",
    "minimise": "minimize", "minimize": "minimize", "maximise": "maximize",
    "maximize": "maximize", "restore": "restore", "read": "read", "read me": "read",
    "cancel": "cancel", "switch to": "switch", "switch back to": "switch", "go back to": "switch",
}  # fmt: skip
_PUT_IT = re.compile(
    r"^(?:put|move|snap|send|throw) (?P<what>it|that|this|this window|that window)(?: over)? "
    r"(?:to|on|onto|in|at) (?:the |my )?(?P<where>left|right|top|bottom|"
    r"(?:other|next|second) (?:screen|monitor|display))(?: (?:half|side))?(?: of the screen)?$"
)
_SEND_IT = re.compile(r"^(?:send|share|push) (?:it|that|this) to (?:my |the )?(?:phone|mobile)$")
_AT = re.compile(r"^(?:at|from|around|by)\b", re.I)
_TIME = re.compile(rf"\d|noon|midnight|day|tomorrow|tonight|\b(?:{'|'.join(NUMBERS)})\b", re.I)
_SEND_OFF = re.compile(r"^(?:press |click )?send(?: (?:it|this|that|the e?mail))?(?: now)?$")
_SAVE_IT = re.compile(r"^save (?:it|this|that)$")
_FULL = re.compile(r"^make (?:it|that) (?:full ?screen|(?:as )?big(?: as possible)?|bigger)$")
_DROP_IT = re.compile(
    r"^(?:never ?mind|forget(?: about)?|drop|scrap) (?:the|that) (timer|reminder)$"
)
_PERSON = re.compile(
    r"^(?P<verb>call|phone|ring|dial|text|message|whatsapp|tell|write to|open the chat with|"
    r"read the chat with)(?: back)? (?P<who>him|her|them)\b(?P<rest>.*)$",
    re.I,
)


async def _it(rest: str, known: Known) -> Meant | None:
    moment = known.moment
    match, put = _IT.match(rest), _PUT_IT.match(rest)
    if match or put:
        what = (match or put or [""])["what"]  # type: ignore[call-overload]
        where = "other screen" if put and " " in put["where"] else put["where"] if put else ""
        verb = where or _IT_VERBS[match["verb"]] if match else where
        here = what.startswith("this") or what.removeprefix("the ").endswith("window")
        here = here and not what.startswith("that")
        thing = moment.thing()
        a_file = thing is not None and thing.calls.get("read", ("",))[0] == "read_file"
        if "file" in what and (here or not a_file):  # the one you selected; the model goes on
            return do(("get_selected_file", {})) if verb in ("open", "read") else None
        if here and verb == "open":
            return None
        if here and await known.command(rest) is not None:
            return None  # "close this window" says it all, and a rule knows it
        thing = None if here else moment.thing()
        if thing is not None and verb in thing.calls:
            return do(thing.calls[verb])
        last = moment.last
        listed = things(last) if last is not None and not here else []
        if verb in ("open", "read") and len(listed) > 1:
            return _from_list(listed, _Choice(verb, "one", other=True), None)
        if verb == "open":
            shown = match is not None and match["verb"].startswith("show")
            return None if shown else Meant(question="Open what?", then=_say(known, "open"))
        if verb == "cancel":
            return None
        front = await known.front()
        if front is None:
            return (
                Meant(question="Read what?", then=_say(known, "read")) if verb == "read" else None
            )
        if front.browser and verb == "close":
            return do(("browser_tab", {"action": "close"}))  # one tab, not all of them
        if verb == "close" and "window" in what:
            return do(("close_app", {"name": front.app, "this_window": True}))
        return do(app_calls(front.app)[verb], sure=not here or verb != "read")
    thing = moment.thing() if await known.command(rest) is None else None
    for shape, verb in ((_SEND_IT, "send"), (_FULL, "maximize"), (_DROP_IT, "cancel")):
        if shape.match(rest):
            return do(thing.calls[verb]) if thing is not None and verb in thing.calls else None
    if thing is not None and "send off" in thing.calls and _SEND_OFF.match(rest):
        return do(thing.calls["send off"])
    if thing is not None and "save" in thing.calls and _SAVE_IT.match(rest):
        return do(thing.calls["save"])
    if _SAVE_IT.match(rest):
        front = await known.front()
        if front is None or front.browser:
            return None
        return do(("press_keys", {"app": front.app, "keys": "ctrl+s"}))
    return None


async def _her(raw: str, known: Known) -> Meant | None:
    match = _PERSON.match(raw)
    who = known.moment.person() if match else None
    if match is None or who is None:
        return None
    verb = "text" if match["verb"].casefold() == "tell" else match["verb"]
    call = await known.command(f"{verb} {who}{match['rest']}")
    return do(call) if call else None


# What you look at

_THIS = (
    r"(?:(?:this|the)(?: (?:web ?page|page|article|web ?site|video|post|blog(?: post)?|story|"
    r"document|doc|paper|pdf|window|file))|this(?: (?:one|email|thread|text))?|it|that)"
)
_GIST = re.compile(
    rf"^(?:(?:summari[sz]e|sum up|explain|describe|give me (?:a |the )?(?:quick |short )?"
    r"(?:summary|gist|overview|main points|key points) of|"
    r"(?:what's|what is|what are) the (?:gist|point|main points?) of) "
    rf"(?P<a>{_THIS})(?: to me)?|sum (?P<b>{_THIS}) up|"
    rf"(?:what's|what is) (?P<c>{_THIS}) (?:all )?about|what does (?P<d>{_THIS}) "
    r"(?:say|mean|talk about)|"
    rf"(?:what's|what is) (?P<e>this (?:file|document|page|article))|"
    rf"(?:what's|what is) (?P<f>{_THIS}) (?:saying|telling me)|"
    r"(?:give me (?:the |a ))?(?:gist|tldr|tl dr|summary)|"
    r"(?:give me )?the (?:short|quick) version|(?:give me )?the (?:main|key) points)"
    r"(?: (?:in (?:short|brief|simple words|a few words|one line|a sentence)))?$"
)


async def _what_you_see(rest: str, known: Known) -> Meant | None:
    """The page or document in front is read first, and then the model answers from it. Without this
    "what is this video about" was offered tools for files."""
    match = _GIST.match(rest)
    if match is None:
        return None
    named = next((word for word in match.groups() if word), "this")
    thing = known.moment.thing() if named in ("it", "that") else None
    if thing is not None and "read" in thing.calls:
        return do(thing.calls["read"])
    front = await known.front()
    if front is None:
        return None
    if front.program == "explorer" or "file" in named:
        return do(("get_selected_file", {})) if re.search(r"\bfile\b|^this$", named) else None
    return do(("read_window_text", {"app": front.app}))


# "No, in Chrome", "make it ten", "not March, April"

_VALUE = re.compile(
    r"^(?:(?:make|change|set|switch|turn) (?:it|that|this)(?: (?:to|into|for|at|in|on))?|"
    r"i (?:meant?|said|wanted)|use|try|do)\s+",
    re.I,
)
_INSTEAD = re.compile(r"[\s,]+(?:instead|rather)[\s.!]*$", re.I)
_WHAT_ABOUT = re.compile(r"^(?:and|(?:and )?(?:what|how) about)\s+", re.I)
_NOT_THIS = (
    re.compile(r"^not (?:the )?(?P<old>[^,]+?)(?:,| but)\s+(?P<new>.+?)[\s.!]*$", re.I),
    re.compile(
        r"^(?P<new>.+?),? (?:and )?(?:not|instead of|rather than) (?:the )?(?P<old>.+?)[\s.!]*$",
        re.I,
    ),
)
_IN_BROWSER = re.compile(
    rf"^(?:(?:in|on|with|using|into|to) )?(?:the |my )?(?P<b>{BROWSER})(?: browser)?$"
)
_WHEN = re.compile(r"\b(?:week|month|year|hours?|morning|evening|afternoon|night|later|now)\b")
_ON_SITE = re.compile(r"^(?:(?:on|in|from|to) )?(?P<site>[\w ]+?)$")
_DAY = re.compile(
    r"^(?:on |for |at )?(?P<day>today|tomorrow|tonight|(?:this |the )?weekend|"
    r"(?:mon|tues|wednes|thurs|fri|satur|sun)day)$"
)
_SAME_KIND = (  # "no, April" changes the month of "the March report", and nothing else
    [
        "january",
        "february",
        "march",
        "april",
        "may",
        "june",
        "july",
        "august",
        "september",
        "october",
        "november",
        "december",
    ],
    ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"],
    ["first", "second", "third", "fourth", "fifth", "last", "latest"],
)
_FREE = {  # tools with one argument that is your own words
    "search_site": "query", "search_here": "query", "web_search": "query",
    "play_youtube": "query", "play_spotify": "query", "find_file": "query", "open_file": "path",
    "market_data": "query", "crypto_price": "coin",
}  # fmt: skip
_QUESTIONS = {"weather", "calendar_events", "market_data", "crypto_price"}
PEOPLE = {  # the argument that is a person
    "send_whatsapp": "contact", "call_contact": "contact", "whatsapp_open": "chat",
    "whatsapp_read": "chat", "read_notifications": "person", "read_mail": "sender",
}  # fmt: skip
_SAY_AS = {"open_app": "open", "open_url": "open", "focus_app": "switch to", "close_app": "close"}
_WAYS = {"back": "back", "backwards": "back", "forward": "forward", "forwards": "forward",
         "ahead": "forward", "up": "up", "down": "down", "back up": "up", "back down": "down",
         "go up": "up", "go down": "down", "go back up": "up", "go back down": "down",
         "louder": "up", "quieter": "down", "brighter": "up", "dimmer": "down", "next": "next",
         "previous": "previous", "light": "light", "dark": "dark"}  # fmt: skip


_ONLY_FOR = {"louder": "set_volume", "quieter": "set_volume", "brighter": "set_brightness",
             "dimmer": "set_brightness"}  # fmt: skip


def _swap(done: Done, old: str, new: str) -> Call | None:
    """The same call with one word changed."""
    for name, value in done.args.items():
        if isinstance(value, str):
            changed = re.sub(
                rf"(?<!\w){re.escape(old)}(?!\w)", new.replace("\\", r"\\"), value, flags=re.I
            )
            if changed != value:
                return done.tool, {**done.args, name: changed}
    return None


def _same_kind(done: Done, word: str) -> Call | None:
    for kind in _SAME_KIND:
        if word in kind:
            for old in kind:
                if old != word and (call := _swap(done, old, word)):
                    return call
    return None


async def _typed(value: str, done: Done, known: Known) -> tuple[Call, ...] | None:
    """What fits one argument of the last call for certain: a browser, a number, a time, a
    direction, a place on the screen, a person, a site, or an app."""
    tool, args = done.call
    data = done.data if isinstance(done.data, dict) else {}
    browser = _IN_BROWSER.match(value)
    if browser and tool in ("open_url", "search_site", "play_youtube", "browser_tab"):
        name = await known.app(browser["b"]) or browser["b"]
        return ((tool, {**args, "browser": name}),)
    if browser and tool == "search_here":
        site = str(data.get("site") or "google")
        name = await known.app(browser["b"]) or browser["b"]
        return (("search_site", {"site": site, "query": args.get("query"), "browser": name}),)
    way = _WAYS.get(value)
    if _ONLY_FOR.get(value, tool) != tool:
        way = None
    number = spoken_number(re.sub(r"(?:^to )| ?(?:percent|%)$", "", value))
    minutes = spoken_minutes(value)
    if tool in _LEVELS:
        if number is not None and 0 <= number <= 100:
            return ((tool, {"level": round(number)}),)
        return (
            ((tool, {"change": STEP if way == "up" else -STEP}),) if way in ("up", "down") else None
        )
    if tool == "set_timer":
        total = float(args.get("minutes") or 0) * 60 + float(args.get("seconds") or 0)
        wanted = minutes * 60 if minutes else (number or 0) * (60 if total >= 60 else 1)
        label = {"label": args["label"]} if args.get("label") else {}
        return (*_not_that(done), (tool, {"seconds": round(wanted), **label})) if wanted else None
    if tool == "set_reminder":
        for shape in ("{}", "at {}", "in {}"):
            when = f"remind me to {args.get('message')} {shape.format(value)}"
            call = reminder_call(when, known.now())
            if call is not None:
                kept = {k: args[k] for k in ("on_phone", "every") if args.get(k)}
                return (*_not_that(done), (call[0], {**call[1], **kept}))
        return None
    if tool == "video_control":
        if minutes and args.get("action") in ("forward", "back"):
            return ((tool, {**args, "amount": round(minutes * 60)}),)
        if number and args.get("action") == "speed":
            return ((tool, {**args, "amount": number}),)
    name = _WAY.get(tool)
    if name and way:
        fits = _FLIP.get(str(args.get(name))) == way or args.get(name) == way
        return ((tool, {**args, name: way}),) if fits else None
    if tool == "arrange_window":
        side = re.sub(r"^(?:(?:to|on|at) )?(?:the )?| (?:half|side)$", "", value)
        side = "other screen" if re.fullmatch(r"(?:other|next|second) \w+", side) else side
        if side in PLACES:
            return ((tool, {**args, "place": PLACES[side]}),)
        app = await known.app(value)
        return ((tool, {**args, "app": app}),) if app else None
    day = _DAY.match(value)
    if day and tool in ("weather", "calendar_events"):
        when = "today" if day["day"] == "tonight" else day["day"]
        when = "this weekend" if when.endswith("weekend") else when
        return ((tool, {**args, "day": when}),)
    if tool == "weather":
        place = re.sub(r"^(?:in|at|for) ", "", value)
        if _SOMEBODY.search(place) or _WHEN.search(place) or not 1 <= len(place.split()) <= 3:
            return None  # "wait for me downstairs", "what about next week"
        return ((tool, {**args, "place": place}),)
    if tool in PEOPLE:
        to = r"^(?:(?:send|text|message|give|call)(?: (?:it|that|this))? )?(?:(?:to|from|with) )?"
        who = known.person(re.sub(to, "", value))
        return ((tool, {**args, PEOPLE[tool]: who}),) if who else None
    if tool in ("play_spotify", "play_youtube", "search_site") and args.get("query"):
        on = _ON_SITE.match(value)
        site = ALIASES.get(on["site"], on["site"]) if on else ""
        if tool != "search_site":
            other = {"play_spotify": "youtube", "play_youtube": "spotify"}[tool]
            return ((f"play_{other}", {"query": args["query"]}),) if site == other else None
        return ((tool, {**args, "site": site}),) if site in SITES else None
    if tool == "open_settings" and value.removesuffix(" settings") in SETTINGS_PAGES:
        return ((tool, {"page": value.removesuffix(" settings")}),)
    if tool in _SAY_AS:
        call = await known.command(f"{_SAY_AS[tool]} {value}")
        return (call,) if call else None
    return None


def _not_that(done: Done) -> tuple[Call, ...]:
    """The timer or reminder that was wrong goes away before the right one is set."""
    item = things_done(done)
    return (item.calls["cancel"],) if item is not None and "cancel" in item.calls else ()


async def correction(
    raw: str,
    done: Done,
    known: Known,
    *,
    said_no: bool = False,
    answering: bool = False,
    clear: bool = True,
) -> Meant | None:
    """The last call with what you changed about it. `answering`: Jarvis asked, so the words are
    the answer and need no "no" in front. Not `clear`: "wait" or "sorry", which people also say to
    each other, so more than a few words are no correction."""
    for shape in _NOT_THIS:
        swap = shape.match(raw)
        if swap and (call := _swap(done, plain(swap["old"]), swap["new"].strip(" ,.!"))):
            typed = await _typed(plain(swap["new"]), done, known)
            return do(*(typed or (call,)))
    asked = _WHAT_ABOUT.match(raw) if done.tool in _QUESTIONS else None
    words = raw[asked.end() :] if asked else raw
    instead = _INSTEAD.search(words)
    words = _INSTEAD.sub("", words)
    lead = _VALUE.match(words)
    words = words[lead.end() :] if lead else words
    if said_no or answering:
        words = _WANT.sub("", words)
        words = re.sub(r"^(?:the )?(.+?) one[\s.!]*$", r"\1", words, flags=re.I)  # "the April one"
    value = plain(words)
    if said_no and value in ("go back", "go forward"):
        value = value.removeprefix("go ")  # "oops, go back" after a skip, not the page before
    # "Back up" right after scrolling down needs no "no" in front.
    marked = bool(said_no or answering or asked or instead or lead)
    if done.error is not None and not marked:  # after "I can't find that app": just its name
        marked = len(value.split()) <= 3 and not is_request(value)
    marked = marked or (done.tool in _WAY and value in _WAYS)
    if not marked or not value or len(value.split()) > MAX_WORDS:
        return None
    if not said_no and SELECTION_EDIT_COMMAND.match(plain(raw)):
        return None  # "make it shorter" is about the text you selected
    by_itself = not said_no and not answering and done.tool not in _LEVELS
    if by_itself and await known.command(raw) is not None:
        return None  # it says all there is to say: "make it louder" after a scroll
    typed = await _typed(value, done, known)
    if typed:
        return do(*typed)
    if said_no or answering:
        call = await known.command(raw)
        if done.tool in _SAY_AS and (call is None or done.error is not None):
            name = await known.app(value) or await known.app(value.replace(" ", ""))
            if name:  # "no, note pad" is the app, not a note
                call = done.tool if done.tool != "open_url" else "open_app", {"name": name}
        if call is not None:
            return do(call)
    if answering and done.tool == "write_email" and done.error:  # it lacked one of these two
        address = spoken_address(raw)
        text = {"text": worded(raw)} if "say" in done.error else None
        lacked = {"to": address} if address else text
        return do((done.tool, {**done.args, **lacked})) if lacked else None
    if answering and done.tool in ("add_event", "move_event") and done.error and _TIME.search(raw):
        start = raw
        if "what time" in done.error:  # the day was said before
            start = f"{done.args['start']} {'' if _AT.match(raw) else 'at '}{raw}"
        return do((done.tool, {**done.args, "start": start}))
    same = _same_kind(done, value) if said_no or answering or instead else None
    if same is not None:
        return do(same)
    if said_no and not clear and (len(value.split()) > 4 or _TALK.search(value)):
        return None
    slot = _FREE.get(done.tool)
    if slot and (said_no or answering or instead or asked) and not is_request(value):
        kept = {k: v for k, v in done.args.items() if k not in ("position", "instead")}
        return do((done.tool, {**kept, slot: words.strip(" ,.!?")}), sure=False)
    if not said_no and not answering:
        return None
    note = (
        f'(They correct their request before, "{done.said}". Do that request again with this '
        "change.)"
    )
    return Meant(request=f"{done.said}. {raw}", note=note)


_THIS_BROWSER = re.compile(r"\b(?:this|my) browser\b|(?<=use )this(?= for)", re.I)


async def standing(text: str, told: Standing, known: Known) -> Meant | None:
    """Something to do from now on is remembered, and what was remembered before is followed."""
    raw = polite_start(strip_wake_word(" ".join(text.split())))
    do_this = told.phrase(raw)
    if do_this is not None:
        call = await known.command(told.in_your_words(do_this))
        return Meant(calls=(call,), always=True) if call else Meant(request=do_this, always=True)
    gone = told.to_forget(raw)
    if gone is not None:
        return do(("forget", {"what": gone}), sure=False)
    if _THIS_BROWSER.search(raw):
        front = await known.front()
        if front is not None and front.browser:
            raw = _THIS_BROWSER.sub(front.app, raw)
    found = standing_rule(raw)
    if found is not None:
        if found.taken:
            return Meant(reply=OWN_MEANING)
        return do(("remember", {"fact": found.text}), sure=False)
    said = told.in_your_words(raw)
    if said != raw:
        call = await known.command(said)
        if call is not None:
            return Meant(calls=(call,), always=True)
    return None


async def follow_up(text: str, known: Known) -> Meant | None:
    """What a sentence means that leans on what came before or on what you look at, or None when it
    says all there is to say."""
    moment = known.moment
    if moment.talked:  # nothing was done that it could be about
        known = replace(known, moment=Moment())
    found = await _meaning(text, known)
    if found is not None and found.question and (moment.talked or moment.answer.endswith("?")):
        return None  # Jarvis asked something itself, or told you something: the model knows what
    return found


async def _meaning(text: str, known: Known) -> Meant | None:
    raw = polite_start(strip_wake_word(" ".join(text.split())))
    corrected, clear, left = without_no(raw)
    left = _LEAD_IN.sub("", left)
    rest = plain(left)
    if len(rest.split()) > MAX_WORDS or (not corrected and SELECTION_EDIT_COMMAND.match(rest)):
        return None
    if not rest:
        if not clear:
            return None  # "wait", "sorry"
        return Meant(question="What should I do instead?", then=_instead(known))
    for find in (_back_or_more, _one_of_them):
        found = await find(rest, known, clear)
        if found is not None:
            return found
    found = await _it(rest, known) or await _her(left, known) or await _what_you_see(rest, known)
    if found is not None:
        return found
    subject = known.moment.subject
    if subject is not None:
        return await correction(left, subject, known, said_no=corrected, clear=clear)
    stopped = known.moment.stopped
    if clear and stopped is not None:  # stopped before it had done anything
        note = f'(They correct their request before, "{stopped.said}". Do it with this change.)'
        return Meant(request=f"{stopped.said}. {left}", note=note)
    call = await known.command(left) if corrected else None
    return do(call) if call else None


def _say(known: Known, verb: str) -> Callable[[str], Awaitable[Meant | None]]:
    async def then(answer: str) -> Meant | None:
        call = await known.command(f"{verb} {answer}")
        return do(call) if call else None

    return then


def _instead(known: Known) -> Callable[[str], Awaitable[Meant | None]]:
    async def then(answer: str) -> Meant | None:
        return await follow_up(f"no, {answer}", known)

    return then


_NO_ANSWER = re.compile(
    r"^(?:|no+|nope|nothing|none(?: of (?:them|these|those))?|neither|never ?mind|forget it|"
    r"leave it|don't|do nothing|not now)$"
)


def no_answer(answer: str) -> bool:
    """Silence, or "never mind", after a question: then nothing is done."""
    return is_stop_command(answer) or _NO_ANSWER.match(plain(answer)) is not None


# What a tool could not do without asking

_ASK = re.compile(r"\s*\bAsk (?:the user )?(?P<ask>(?:wh|how\b)[^.;(]*)(?:[.;(].*)?$", re.S)
_QUESTION_SHAPES: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern), shape)
    for pattern, shape in (
        (r"(?P<w>which(?: one)?),? or use the number", "Which one?"),
        (r"which(?: one)?(?: they mean)?", "Which one?"),
        (r"(?P<w>wh\w+(?: \w+)?) they (?:mean|want)", "{w} do you mean?"),
        (r"(?P<w>what) they want (?P<x>.+)", "{w} do you want {x}?"),
        (r"(?P<w>wh\w+(?: \w+)?) to (?P<x>[^:,]+)(?:[:,].*)?", "{w} should I {x}?"),
        (r"(?P<w>what) (?P<n>.+?) should (?P<x>\w+)", "{w} should {n} {x}?"),
        (r"(?P<w>whom?|what) (?P<n>the \w+) is (?P<x>\w+)", "{w} is {n} {x}?"),
        (r"(?P<w>which \w+) in (?P<x>.+)", "{w} in {x}?"),
        (r"(?P<w>what) (?P<n>.+'s email address) is", "{w} is {n}?"),
        (r"(?P<w>what time) (?P<n>the .+) is", "{w} is {n}?"),
        (r"(?P<w>whose \w+) to (?P<x>.+)", "{w} should I {x}?"),
        (r"(?P<w>when)\b.*", "When?"),
        (r"(?P<w>which \w+|how \w+)\b.*", "{w}?"),
    )
)


def question_in(error: str) -> str | None:
    """A tool that lacks a detail tells the model "Ask the user which one". When a rule called the
    tool there is no model, so this makes the question of it."""
    match = _ASK.search(error)
    if match is None:
        return None
    before = error[: match.start()].strip()
    for pattern, shape in _QUESTION_SHAPES:
        found = pattern.fullmatch(match["ask"].strip().rstrip(";:,"))
        if found:
            asked = shape.format(**found.groupdict())
            asked = asked[:1].upper() + asked[1:]
            return f"{before} {asked}".strip()
    return f"{before} What do you mean?".strip()
