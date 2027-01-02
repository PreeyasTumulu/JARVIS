"""Requests about what is on the screen: a page in your browser, a chat in WhatsApp, a session in
Claude, and the window in front (ADR-135 to ADR-139).

These are said many times a day, often two at once ("open a new tab and search for flights"), and
have one meaning, so they need no model. The rules are those of core/everyday.py: the whole
request matches or nothing does, and what comes out is only a proposed call.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from jarvis.core.everyday import BROWSER, Call, search_call
from jarvis.core.watching import play_call
from jarvis.tools.base import ToolError
from jarvis.tools.ui.guard import SENDS_WITH_ENTER
from jarvis.tools.ui.keys import parse_keys
from jarvis.tools.web.addresses import site_address

# Between two parts of one request: ", ", " and ", " and then ", or nothing but a space.
_JOIN = r"(?:\s*,?\s*(?:and\s+then|and|then|&)\s+|\s*[,.]\s*|\s+)"
_END = r"[\s.!?]*$"

# A page in your own browser

_NEW_TAB = (
    r"(?:(?:open|create|make|start|get|add)(?: me)?(?: up)? )?"
    r"(?:(?:a |an |the |one )?(?:new|blank|fresh|empty|another|separate)(?: empty| blank)? tab)"
)
_LEAD = re.compile(
    rf"^(?:(?:open(?: up)?|launch|go to|switch to|use|in|on) (?P<a>{BROWSER})(?: browser)?{_JOIN})?"
    rf"(?:(?P<tab>(?:in )?{_NEW_TAB})(?: (?:in|on) (?P<b>{BROWSER})(?: browser)?)?{_JOIN})?",
    re.I,
)
_TRAIL = re.compile(
    rf"^(?P<rest>.+?) (?:(?P<tab>in (?:a |an |the )?(?:new|separate|another) tab)"
    rf"(?: (?:in|on|of) (?P<a>{BROWSER}))?|"
    rf"(?:in|on|using|with) (?P<b>{BROWSER})(?: browser)?){_END}",
    re.I,
)
_SEARCH_FOR = re.compile(
    r"^(?:(?:do a )?(?:google )?search(?: up)?|look up|look for|google)"
    r"(?: (?:on |in )?(?:google|the (?:web|internet|net)|online))?(?: for| about)? "
    rf"(?P<query>\S.*?){_END}",
    re.I,
)
_GO_TO = re.compile(
    rf"^(?:go to|open(?: up)?|visit|load|show(?: me)?|take me to) (?P<place>.+?){_END}", re.I
)
_ON_A_SITE = re.compile(
    rf"^(?:go to|open(?: up)?|visit) (?P<site>[\w .]+?){_JOIN}"
    rf"(?:search(?: for)?|look up|look for|find) (?P<query>.+?){_END}",
    re.I,
)
_DOMAIN = re.compile(
    r"^(?:https?://)?[\w-]+(?:\.[\w-]+)*\.(?:com|org|net|in|io|dev|ai|co|app|edu|gov)(?:/\S*)?$",
    re.I,
)


def _on_a_site(rest: str) -> Call | None:
    """ "Go to youtube and search for lofi"."""
    match = _ON_A_SITE.match(rest)
    return search_call(f"search {match['site']} for {match['query']}") if match else None


def browse_call(raw: str) -> Call | None:
    """ "Open a new tab and search for flights", "open github in brave", "go to youtube and search
    for lofi": the page itself, in a tab of the browser that is open."""
    lead = _LEAD.match(raw)
    assert lead is not None  # every part of it is optional
    rest, tab = raw[lead.end() :].strip(), bool(lead["tab"])
    named = lead["a"] or lead["b"]
    trail = _TRAIL.match(rest)
    if trail and not named:
        rest, tab, named = trail["rest"], tab or bool(trail["tab"]), trail["a"] or trail["b"]
    if not (tab or named):
        return _on_a_site(raw)
    call = play_call(rest, youtube=False) or _on_a_site(rest) or search_call(rest)
    if call is None:
        search = _SEARCH_FOR.match(rest)
        place = _GO_TO.match(rest)
        if search:
            call = "search_site", {"site": "google", "query": search["query"].strip()}
        elif place:
            spoken = re.sub(r"^(?:the |my )", "", place["place"].casefold())
            address = place["place"] if _DOMAIN.match(place["place"]) else site_address(spoken)
            call = ("open_url", {"url": address}) if address else None
    if call is None or call[0] not in ("search_site", "open_url", "play_youtube"):
        return None
    browser = re.sub(r"^(?:the |my )", "", (named or "browser").casefold())
    return call[0], {**call[1], "browser": browser}


_NEW_WINDOW = (
    re.compile(
        r"^(?:open|launch|start)(?: up)? (?:a |one )?(?:new|another|second) window "
        r"(?:in|of|for|on) (?:the )?(?P<app>[\w .+#-]{2,40}?)$"
    ),
    re.compile(
        r"^(?:open|launch|start)(?: up)? (?:a |one )?(?:new|another|second|one more) "
        r"(?P<app>[\w .+#-]{2,40}?)(?: window| instance)?$"
    ),
)


def new_window_of(phrase: str) -> str | None:
    """The app in "open a new Brave window", which is the one way to get a second one."""
    for shape in _NEW_WINDOW:
        match = shape.match(phrase)
        if match:
            return match["app"].strip()
    return None


# WhatsApp

_WHATSAPP = r"(?:whats ?app)(?: app| desktop)?"
_IN_WHATSAPP = re.compile(
    rf"^(?:open(?: up)?|launch|go to|switch to|use|in|on) (?:my )?{_WHATSAPP}{_JOIN}", re.I
)
_ON_IT = rf"(?P<on> (?:on|in|from) (?:my )?{_WHATSAPP})?"
_OPEN_CHAT = (
    re.compile(
        r"^(?:open|show|go to|switch to|bring up|pull up|find)(?: up)?(?: me)?(?: the| my)? "
        r"(?:chats?|conversation|messages) (?:with|of|from) (?P<who>.+?)" + _ON_IT + _END,
        re.I,
    ),
    re.compile(
        r"^(?:open|show|go to|switch to|bring up|pull up)(?: up)?(?: me)?(?: the| my)? "
        r"(?P<who>.+?)(?:'s)? (?:chat|conversation|messages)" + _ON_IT + _END,
        re.I,
    ),
)
_OPEN_WHO = re.compile(r"^(?:open|go to|switch to|find)(?: up)? (?P<who>.+?)" + _ON_IT + _END, re.I)
_THEN_SAY = re.compile(
    rf"^(?P<open>.+?){_JOIN}(?:and )?"
    r"(?:(?P<to>send|message)|say|type|write|reply|tell (?:him|her|them))"
    r"(?: (?:him|her|them))?(?: (?:a |the )?message| the words?)?(?: that| saying)?"
    r"[\s:,]+(?P<text>.+?)"
    rf"(?:{_JOIN}(?:send|press send|hit send)(?: it| that| the message)?)?{_END}",
    re.I,
)
_READ_CHATS = re.compile(
    rf"^(?:what(?:'s| is)(?: new| there| open| showing)?|read(?: out)?|check|show(?: me)?|"
    r"who (?:has )?(?:messaged|texted|wrote)(?: to)?(?: me)?|"
    r"(?:do i have |are there |have i got )?any)(?: my| the)?"
    rf"(?: new| unread| latest)?(?: messages| chats)?(?: (?:on|in))?(?: my)? {_WHATSAPP}"
    rf"(?: messages| chats)?{_END}",
    re.I,
)
_READ_MINE = re.compile(  # with WhatsApp named or in front: the list of chats
    r"^(?:read|check|show)(?: out)?(?: me)?(?: (?:my|the))?(?: (?:new|unread))? "
    r"(?:messages|chats)" + _END,
    re.I,
)
_READ_FROM = (
    re.compile(
        r"^(?:read|check|show)(?: out)?(?: me)?(?: the| my)?(?: last| latest| new)? "
        r"(?P<what>chat|conversation|messages?) (?:with|from|of) (?P<who>.+?)" + _ON_IT + _END,
        re.I,
    ),
    re.compile(
        r"^what (?:did|has|does) (?P<who>.+?) (?:say|said|send|sent|write|written|message)(?: me)?"
        r"(?P<on> (?:on|in) (?:my )?" + _WHATSAPP + ")" + _END,
        re.I,
    ),
)
_READ_THIS = re.compile(
    r"^(?:read|show)(?: out)?(?: me)? (?:(?:this|the)(?: open)? (?:chat|conversation)|"
    r"(?:the |my )?(?:last|latest|new|recent) messages?(?: (?:here|in this chat))?)" + _END,
    re.I,
)
_SEND_IT = re.compile(
    r"^(?:(?:press |hit |click )?send|send (?:it|this|that)(?: now)?|"
    r"send (?:the|this|that|my) message)" + _END,
    re.I,
)
_REPLY = re.compile(
    r"^(?:reply|answer|respond|send(?: a)? (?:reply|message))(?: back)?(?: that| saying| with)?"
    r"[\s:,]+(?P<text>.+)$",
    re.I,
)
_REPLY_TO = re.compile(  # "answer Ravi with a yes"
    r"^(?:reply|answer|respond)(?: back)?(?: to)? (?P<who>.+?)"
    r"(?: that| saying| with|[:,])[\s:,]+(?P<text>.+)$",
    re.I,
)
_SHORT_ANSWER = re.compile(
    r"^(?:an? |the )?(?P<text>yes|no|ok|okay|sure|maybe|thanks|thank you|thumbs up)$", re.I
)
# "Message Ravi about the party" and "tell Ravi to call me" have to be worded first.
_TO_WORD = re.compile(
    r"^(?:about|regarding|to|asking|if|whether|when|and|not to|a|an|the|my|this|that|it)\b", re.I
)
_OTHERS = re.compile(r"\b(?:she|he|they|her|him|them|his|hers|their|theirs)\b", re.I)
_NOT_A_PERSON = re.compile(
    r"^(?:new|a new|the|my|this|that|it|a|an|last|jarvis|claude|whatsapp|settings)$", re.I
)

Known = Callable[[str], str | None]  # a contact's name for what was said, only when it is exact


_LEARN_NAMES = re.compile(  # "learn my WhatsApp names", "learn the names of my chats"
    r"^learn (?:(?:all|the|my|of|in|from|on|names?|chats?|contacts?|people|everyone|whats ?app) ?)*"
    r"(?:names?|chats?|contacts?|whats ?app)[.!]?$",
    re.I,
)


def message_call(raw: str, names: Mapping[str, str]) -> Call | None:
    """ "Text Ravi I'm late", "send Ravi a message saying I'm late", for people in the contact
    book: `names` holds what they are called and whom to ask for. The gate reads it back."""
    rest = _IN_WHATSAPP.sub("", raw, count=1)
    for called, contact in sorted(names.items(), key=lambda pair: -len(pair[0])):
        who = re.escape(called)
        match = re.match(
            rf"^(?:(?:message|text|msg|whats ?app) {who}|(?P<tell>tell {who}|let {who} know)|"
            rf"send {who} (?:a|this) (?:whats ?app )?(?:message|text)|"
            rf"send (?:a |this )?(?:whats ?app )?(?:message|text)? ?to {who})"
            rf"(?: (?:on|in) whats ?app)?(?P<sure>[\s,:]+(?:that|saying|and say)\b|\s*:)?[\s,]+"
            rf"(?P<text>\S.*?)(?: (?:on|in) whats ?app)?$",
            rest,
            re.I | re.S,
        )
        if match is None:
            continue
        text = match["text"].strip()
        if _OTHERS.search(text) or (not match["sure"] and _TO_WORD.match(text)):
            return None
        if match["tell"] and _ASKS.match(text):
            return None  # "tell Ravi where we meet": Ravi should hear where, not the question
        return "send_whatsapp", {"contact": contact, "message": text[0].upper() + text[1:]}
    return None


_ASKS = re.compile(r"^(?:wh\w+|how)\b", re.I)


def nothing_to_say(raw: str, names: Mapping[str, str]) -> tuple[str, str] | None:
    """ "Message Ravi", "send mom a WhatsApp": who it is for, and whom to ask for. What to say is
    missing."""
    rest = _IN_WHATSAPP.sub("", raw, count=1).strip(" .!")
    for called, contact in sorted(names.items(), key=lambda pair: -len(pair[0])):
        who = re.escape(called)
        kind = r"(?:an? |another )?(?:new )?(?:whats ?app|text)?(?: ?(?:message|text|reply))?"
        if re.match(
            rf"^(?:(?:message|text|msg|whats ?app|reply to|respond to|write to|write back to) {who}"
            rf"|(?:send|write) {kind} ?to {who}|(?:send|write) {who} {kind}|"
            rf"tell {who}(?: something)?)(?: (?:on|in) whats ?app)?$",
            rest,
            re.I,
        ) and not re.match(rf"^(?:send|write) (?:to )?{who}$", rest, re.I):
            return called, contact
    return None


_FROM = (
    re.compile(
        r"^what (?:did|does|has) (?P<who>.+?) (?:say|said|write|written|send|sent|text|want)"
        r"(?: me| to me)?$"
    ),
    re.compile(
        r"^(?:(?:do i have |have i got |are there |is there |did i get )?(?:any|an?) ?"
        r"(?:new |unread )?"
        r"(?:messages?|texts?|notifications?|thing(?: new)?)|(?:read|check|show)(?: me)?"
        r"(?: the| my)?(?: last| latest| new)? (?:messages?|texts?)) from (?P<who>.+)$"
    ),
    re.compile(
        r"^(?:did|has) (?P<who>.+?) (?:text|texted|message|messaged|write|written|reply|replied|"
        r"answer|answered)(?: me)?(?: back| yet)*$"
    ),
)


def word_from(phrase: str, known: Known) -> Call | None:
    """ "What did Ravi say", "any message from mom": the messages that came from a contact."""
    for shape in _FROM:
        match = shape.match(phrase)
        if match and (contact := known(match["who"])):
            return "read_notifications", {"person": contact}
    return None


def _as_said(text: str) -> str | None:
    """What to write for "reply ...", or None when it has to be worded first."""
    short = _SHORT_ANSWER.match(text.strip(" .!"))
    if short:
        return _sentence(short["text"])
    return None if _TO_WORD.match(text) or _OTHERS.search(text) else _sentence(text)


def _somebody_else(text: str, known: Known) -> bool:
    """Whether this starts with one of your contacts, who the words are for then."""
    words = text.split()
    return any(known(" ".join(words[:size]).strip(",:")) for size in (1, 2) if len(words) > size)


def _whose(raw: str, known: Known, *, sure: bool) -> str | None:
    """Whose chat is to be opened, or None when this is about something else."""
    for shape in _OPEN_CHAT:
        match = shape.match(raw)
        if match:
            who = match["who"].strip()
            if _NOT_A_PERSON.match(who):
                return None
            contact = known(who)
            if contact or sure or match["on"] or shape is _OPEN_CHAT[0]:
                return contact or _name(who)
    match = _OPEN_WHO.match(raw)
    if match and not _NOT_A_PERSON.match(match["who"].strip()):
        who = match["who"].strip()
        if sure or match["on"]:
            return known(who) or _name(who)
    return None


def _name(who: str) -> str:
    """ "The family group" is called "family group"."""
    return re.sub(r"^(?:the|my) ", "", who.strip(), flags=re.I)


def whatsapp_call(raw: str, known: Known, *, in_front: bool) -> Call | None:
    """Requests about the WhatsApp app. `in_front`: it is the window you look at, and then "send
    it" and "read this chat" are about it."""
    if _LEARN_NAMES.match(raw):
        return "whatsapp_learn_names", {}
    if _READ_CHATS.match(raw):
        return "whatsapp_read", {}
    rest = _IN_WHATSAPP.sub("", raw, count=1)
    here = in_front or rest != raw
    for shape in _READ_FROM:
        match = shape.match(rest)
        # "Read messages from Ravi" alone is what your notifications say, which opens nothing.
        chat = match is not None and shape is _READ_FROM[0] and match["what"][0] in "cC"
        if match and (here or match["on"] or (chat and known(match["who"]))):
            return "whatsapp_read", {"chat": known(match["who"]) or _name(match["who"])}
    if here:
        if _READ_MINE.match(rest):
            return "whatsapp_read", {}
        if _READ_THIS.match(rest):
            return "whatsapp_read", {"chat": "this"}
        if _SEND_IT.match(rest):
            return "whatsapp_reply", {}
        to = _REPLY_TO.match(rest)
        contact = known(to["who"]) if to else None
        if to and contact:
            text = _as_said(to["text"])
            return ("send_whatsapp", {"contact": contact, "message": text}) if text else None
        reply = _REPLY.match(rest)
        text = _as_said(reply["text"]) if reply else None
        if text:
            return "whatsapp_reply", {"message": text}
    # "Open the chat with Ravi and say I'm late"
    both = _THEN_SAY.match(rest)
    if both:
        who = _whose(both["open"], known, sure=rest != raw)
        if both["to"] and _somebody_else(both["text"], known):
            return None  # "open the chat with Ravi and message Mom that I'm late"
        if who is not None and not _OTHERS.search(both["text"]):
            text = _sentence(both["text"])
            if known(who):
                return "send_whatsapp", {"contact": who, "message": text}
            return "whatsapp_reply", {"chat": who, "message": text}
    who = _whose(rest, known, sure=rest != raw)
    return ("whatsapp_open", {"chat": who}) if who is not None else None


def sends_it(raw: str) -> bool:
    """ "Send it", for a window with something written in it."""
    return _SEND_IT.match(raw) is not None


def has_more_to_come(tool: str, args: Mapping[str, object]) -> bool:
    """Whether a command that is whole is often only the start of one: "open a new tab ... and
    search for flights". Voice then waits for the usual pause before it acts."""
    if tool == "browser_tab":
        return args.get("action") in ("new", "switch")
    if tool in ("play_youtube", "open_url"):  # "play the second video" is whole, "play lofi" not
        return "query" in args or str(args.get("url")).startswith("https://www.youtube.com")
    return tool == "open_app" and str(args.get("name")).casefold() in _GOES_ON


_GOES_ON = {"claude", "whatsapp", "spotify", "brave", "google chrome", "microsoft edge", "firefox"}


def _sentence(text: str) -> str:
    text = text.strip()
    return text[:1].upper() + text[1:]


# Claude's desktop app

_CLAUDE = r"(?:the )?claude(?: desktop| code)?(?: app)?"
_IN_CLAUDE = re.compile(
    rf"^(?:open(?: up)?|launch|start|go to|switch to|use|in|on) {_CLAUDE}{_JOIN}", re.I
)
_PROJECT = r"(?:the |my )?(?P<project>[\w .+#'-]{2,60}?)(?: (?:project|folder|repo|repository))?"
_I_WANT = r"i(?: want| need|'d like| would like)"
_NEW_SESSION = (
    rf"(?:{_I_WANT} to )?(?:(?:(?:start|open|create|begin|make|launch)(?: up)?(?: me)?|{_I_WANT}|"
    r"(?:give|get) me|let me have|(?:can|could|may) i (?:have|get)) )?(?:a |an )?"
    r"(?:new|fresh|another) (?:claude )?(?:code )?(?P<kind>session|chat|conversation)"
    rf"(?: (?:in|on|with|using) {_CLAUDE})?"
)
_ASK = (
    rf"(?:(?:{_JOIN}(?:ask|tell) (?:it|claude)(?: to)?|{_JOIN}(?:say|type|write|ask)|\s*:)[\s:,]+"
    r"(?P<prompt>\S.*?))?"
)
_SESSIONS = (
    # "switch to jarvis and start a new session"
    re.compile(
        rf"^(?:(?:switch|go|change|move)(?: over)? to|open|select|choose|pick|use|in|on) {_PROJECT}"
        rf"{_JOIN}{_NEW_SESSION}(?: there| in it| in that)?{_ASK}{_END}",
        re.I,
    ),
    # "start a new session in jarvis"
    re.compile(
        rf"^{_NEW_SESSION}(?:(?:{_JOIN}(?:in|on|for|under|with|inside)) {_PROJECT})?{_ASK}{_END}",
        re.I,
    ),
)
_SWITCH_PROJECT = re.compile(
    rf"^(?:(?:switch|go|change|move)(?: over)? to|open|select|choose|pick) {_PROJECT}{_END}", re.I
)


_A_PROJECT = re.compile(r"\b(?:project|folder|repo|repository)\b|^(?:switch|change)", re.I)


# Its modes, its chats, and its buttons (ADR-167). "Code mode" is often heard as "core mode".
_MODE_HEARD = {
    "chat": "chat", "chart": "chat", "chad": "chat", "code": "code", "core": "code",
    "coat": "code", "cord": "code", "cowork": "cowork", "co-work": "cowork", "co work": "cowork",
}  # fmt: skip
_GO = (
    r"(?:open(?: up)?|go(?: back| over)?(?: in)?to|go(?: back| over)? to|show(?: me)?|start|use|"
    r"(?:switch|change|move|jump|get)(?: back| over)?(?: me)? to|turn on|enter|activate)"
)
_ITS = r"(?:(?:the|my|claude'?s|claude) )*"
_IN_IT = r"(?:,? (?:in|on|of|from|for) (?:the )?claude(?: app| desktop)?)?"
_A_MODE = re.compile(
    rf"^(?:{_GO} )?{_ITS}(?P<mode>chat|chart|chad|code|core|coat|cord|co[ -]?work)"
    rf" (?P<unit>mode|tab|section|side|view|page|screen){_IN_IT}{_END}",
    re.I,
)
# "Switch to chat mode" is heard as "switch to chat more" too.
_MODE_MISHEARD = re.compile(
    rf"^{_GO} {_ITS}(?P<mode>chat|chart|chad|code|core|coat|cord|co[ -]?work)"
    rf" (?P<unit>more|mood|mod|moat|mold|mowed|moment){_IN_IT}{_END}",
    re.I,
)
_OPEN_IN_MODE = re.compile(
    rf"^{_GO} (?:the )?claude(?: app| desktop)?,? (?:(?:in|on|with|and) )?(?:the |its )?"
    rf"(?P<mode>chat|code|co[ -]?work)(?: mode| tab)?{_END}",
    re.I,
)
_NEW_TAB_IN = re.compile(
    rf"^(?:{_GO}|create|make|add)?(?: up)? ?(?:a |an |the |one )?(?:new|another|fresh)"
    rf" (?:claude )?tab{_IN_IT}{_END}",
    re.I,
)
_TO_A_NEW = re.compile(
    rf"^(?:switch|go|change|move|jump)(?: over)? to (?:a |the )?(?:new|fresh|another)"
    rf" (?P<kind>chat|session|conversation){_IN_IT}{_END}",
    re.I,
)
# "Turnoff Remote Control", heard as one word, was once taken for "on".
_REMOTE = re.compile(
    r"^(?:(?P<a>turn(?:ed)?|switch(?:ed)?) ?(?P<way>on|off?) |(?P<do>enable|disable|activate|"
    r"deactivate|start|stop|open|close|connect|disconnect|end|exit|quit|leave|kill|cancel|remove)"
    rf" |{_GO} )(?:the |claude'?s? )*remote[ -]?control(?: mode)?"
    rf"(?: for (?:this|the) (?:session|chat))?{_IN_IT}{_END}",
    re.I,
)
_REMOTE_LAST = re.compile(
    rf"^(?:(?:turn|switch) )?(?:the )?remote[ -]?control(?: mode)? (?P<way>on|off?){_IN_IT}{_END}",
    re.I,
)
# "Chrome, Remote Control" is how "turn on Remote Control" was heard. Turning it on asks first.
_REMOTE_HEARD = re.compile(
    r"^(?:(?!(?:what|whats|what's|no|not|without|about|explain|is|why|how|\w*of+)\b)[\w']+,? )?"
    rf"(?:on )?remote[ -]?control(?: mode)?{_END}",
    re.I,
)
_JUST_ON = re.compile(rf"^(?:yes,? )?turn on{_END}", re.I)  # what Claude's own button says

# One of its chats. People call them tabs as well.
_CHAT = r"(?:chat|session|conversation|tab)"
_OPENS = re.compile(
    r"^(?P<verb>(?:open(?: up)?|go(?: back)?(?: in)?to|go(?: back)? to|switch(?: back)? to|"
    r"show(?: me)?|select|pick|choose|click(?: on)?|load|take me to) )?(?P<rest>.+?)"
    rf"{_END}",
    re.I,
)
_LIST = r"(?:the |my )?(?:pinned|starred|recents?|list|side ?bar|chats|sessions|tabs)"
_BY_NAME = re.compile(
    rf"^(?:the |my |a )?(?:(?P<pin>pinned) )?(?:claude )?{_CHAT} (?:called|named|about|"
    rf"titled|on|with the name) (?P<name>.+?){_IN_IT}$",
    re.I,
)
_NAME_FIRST = re.compile(
    rf"^(?:the |my )?(?:(?P<pin>pinned) |recent )?(?P<name>.+?)"
    rf"(?: {_CHAT}(?:,? (?:in|from|of|on|under) {_LIST})?|,? (?:in|from|of|on|under) {_LIST})"
    rf"{_IN_IT}$",
    re.I,
)
_NO_NAME = re.compile(
    r"^(?:new|another|fresh|blank|empty|incognito|private|this|that|other|same|current|closed|"
    r"browser|right|left|all)\b|\b(?:whatsapp|chrome|brave|edge|firefox|browser)\b|"
    r"\b(?:new|another|fresh)$",
    re.I,
)
_NOUNS = {"chat", "session", "conversation", "tab"}
_PLURALS = {noun + "s" for noun in _NOUNS}
_PINS = {"pinned", "starred", "pins"}
# "Open recents, second tab" was heard as "open resistance, second tab".
_RECENT = {"recent", "recents", "resistance", "resents", "residents", "recess"}
_AROUND = {"the", "my", "a", "in", "from", "of", "on", "under", "number", "no", "one", "ones",
           "list", "section", "sidebar", "side", "bar", "claude", "claude's", "app", "most",
           "please"}  # fmt: skip
_NTH = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth",
        "tenth")  # fmt: skip
_NUMBER = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")
# "Open the projects tab", "click the search button", "open, click the search button".
_PRESSES = r"(?:click(?: on)?|tap(?: on)?|press|hit|select|choose|pick)"
_SHOWS = (
    rf"(?:(?:open(?: up)?|show(?: me)?|go(?: back| over)? ?(?:in)?to|switch to|take me to|bring up|"
    rf"{_PRESSES}),? )+(?:the |my |your |claude'?s? )*"
)
_THING = r" (?:tab|page|section|button|menu|item|icon|option|screen|view)s?"
_CLOSES = (
    r"(?:close|hide|collapse|shut|dismiss|remove|turn off)(?: down)? (?:the |my |claude'?s? )*"
)
_ACTIVITY = (
    r"(?:activit(?:y|ies)|activate|active) (?:pan(?:el|els|nel|al|e)|penal|tab|sidebar|side bar|"
    r"window|section)"
)
_SIDE = r"(?:side|right|right[ -]hand) (?:pan(?:el|els|nel|al|e)|penal)"
_ITS_BUTTONS = (
    ("search", rf"(?:search|{_SHOWS}search(?: (?:bar|box))?(?:{_THING})?|"
               r"search (?:in )?(?:my |the )?(?:claude )?chats)"),
    ("projects", rf"{_SHOWS}(?:projects(?:{_THING})?|project{_THING})"),
    ("library", rf"{_SHOWS}librar(?:y|ies)(?:{_THING})?"),
    ("scheduled", rf"{_SHOWS}schedule[ds]?(?: tasks?)?(?:{_THING})?"),
    ("explore", rf"{_SHOWS}explore(?:{_THING})?"),
    ("plugins", rf"{_SHOWS}plug[ -]?ins?(?:{_THING})?"),
    ("more", rf"(?:(?:open|{_PRESSES}) (?:the |on )?more(?: navigation)?(?:{_THING})?|"
             rf"show(?: me)? (?:the )?more(?: navigation)?{_THING})"),
    ("new_chat", rf"{_PRESSES} (?:the )?new(?:{_THING})?"),
    ("close_activity_panel", rf"{_CLOSES}(?:{_ACTIVITY}|panel)"),
    ("close_side_panel", rf"{_CLOSES}{_SIDE}"),
    ("open_activity_panel", rf"(?:(?:{_SHOWS}|turn on (?:the )?|expand (?:the )?)?{_ACTIVITY}|"
                            r"(?:open|show(?: me)?) the panel)"),
    ("open_side_panel", rf"(?:{_SHOWS}|expand (?:the )?){_SIDE}"),
    ("close_dialog", rf"{_CLOSES}(?:this |that )?(?:dialog(?:ue)?(?: box)?|pop[ -]?up(?: window)?|"
                     r"search(?: (?:bar|box|window))?|question)"),
    ("hide_sidebar", r"(?:hide|close|collapse) (?:the )?side ?bar"),
    ("show_sidebar", r"(?:show|open|expand)(?: me)? (?:the )?side ?bar"),
    ("models", r"(?:change|switch|choose|pick|open|show)(?: me)? (?:the )?(?:claude )?models?"
               r"(?: menu| list)?"),
    ("incognito", r"(?:(?:start|open|use|go) )?(?:an? )?incognito(?: chat| mode)?"),
    ("stop_answer", r"(?:stop|cancel|interrupt) (?:the (?:answer|response|reply)|answering|"
                    r"responding|generating|writing)"),
    ("voice_call", r"(?:talk to claude|(?:start|open|use) (?:a |the )?(?:voice call|voice mode))"),
    ("end_call", r"(?:end|stop) (?:the )?(?:voice )?(?:call|mode)"),
    ("dictate", r"(?:(?:start|use|open|turn on|go to|switch to) )?(?:the )?(?:claude'?s? )?"
                r"(?:own |default |built[ -]?in )?(?:mic(?:rophone)?|dictat(?:e|ion)(?: mode)?)"),
    ("stop_dictating", r"(?:(?:stop|end) (?:typing|dictating|(?:the )?dictation)|"
                       r"(?:turn off|close|stop) (?:the |claude'?s? )?mic(?:rophone)?)"),
)  # fmt: skip
_BUTTON_SHAPES = tuple(
    (action, re.compile(rf"^{shape}{_IN_IT}{_END}", re.I)) for action, shape in _ITS_BUTTONS
)


# What is left of your plan. Asked in many ways, so by its words: all of them have to be about it.
_ABOUT_LIMITS = {"usage", "limit", "limits"}
_LIMITS_ONLY = _ABOUT_LIMITS | {
    "how", "much", "many", "what", "what's", "whats", "is", "are", "my", "the", "of", "do", "does",
    "i", "have", "has", "left", "remaining", "remain", "still", "used", "use", "weekly", "week",
    "week's", "this", "for", "5", "five", "hour", "hours", "hr", "session", "claude", "claude's",
    "code", "plan", "tell", "me", "show", "check", "see", "when", "when's", "will", "it", "and",
    "also", "now", "right", "today", "current", "currently", "can", "could", "you", "please", "in",
    "on", "to", "got", "percent", "percentage", "amount", "all", "reset", "resets",
}  # fmt: skip


def _asks_for_limits(raw: str, here: bool) -> bool:
    """ "How much usage is left?", "what's my weekly limit". Away from Claude only when nothing
    else can be meant: "show my usage" could be about the battery."""
    words = set(re.findall(r"[\w']+", raw.casefold()))
    if not words <= _LIMITS_ONLY:
        return False
    if not words & _ABOUT_LIMITS:
        return {"much", "claude"} <= words and bool(words & {"left", "remaining", "used"})
    span = bool(words & {"weekly", "hour", "session"} and words & {"limit", "limits", "usage"})
    return here or span or ("usage" in words and bool(words & {"left", "remaining", "limit"}))


def _place(word: str, before: str) -> str | None:
    """The place in the list that a word means: "second", "2nd", "last", "two". "One" is only a
    number after "chat" or "number": "the second one" is not the first."""
    if word in _NTH:
        return str(_NTH.index(word) + 1)
    if re.fullmatch(r"\d{1,2}(?:st|nd|rd|th)?", word):
        return re.sub(r"\D", "", word)
    if word in _NUMBER and (word != "one" or before in _NOUNS | {"number", "no"}):
        return str(_NUMBER.index(word) + 1)
    return {"latest": "1", "top": "1", "bottom": "last"}.get(
        word, word if word in ("last", "next", "previous") else None
    )


def _by_place(rest: str) -> Call | None:
    """ "The second pinned chat", "chat number two", "recent, second tab", in any order. One word
    that is not about the list, and it is something else."""
    words = re.findall(r"[\w']+", rest.casefold())
    places = []
    for before, word in zip(["", *words], words, strict=False):
        place = _place(word, before)
        if place is not None:
            places.append(place)
        elif word not in _AROUND | _NOUNS | _PLURALS | _PINS | _RECENT | {"mode"}:
            return None
    said = set(words)
    if "mode" in said and not places:
        return None  # "the recent chat mode, second one" is a chat, "the chat mode" is not
    if not said & (_NOUNS | _PLURALS | _PINS | _RECENT | {"one"}):
        return None
    if not places and said & {"recent", "recents"} and said & _NOUNS:
        places = ["1"]  # "the most recent chat"
    if len(places) != 1 or (said & _PLURALS and said & set(_NUMBER[1:])):
        return None  # "open two chats"
    return "claude_chat", {"which": places[0], **({"pinned": True} if said & _PINS else {})}


def _one_of_the_chats(said: str) -> Call | None:
    """By its place, or by its name after the word: "the chat about the trip"."""
    opens = _OPENS.match(said)
    rest = opens["rest"].strip() if opens else ""
    name = _BY_NAME.match(rest)
    return _by_place(rest) or (_chat_named(name) if name else None)


def _chat_named(name: re.Match[str]) -> Call:
    pin = {"pinned": True} if name["pin"] else {}
    return "claude_chat", {"which": name["name"].strip(" ,"), **pin}


def _by_name_first(said: str) -> Call | None:
    """ "Open the trip tab", while you look at Claude."""
    opens = _OPENS.match(said)
    name = _NAME_FIRST.match(opens["rest"].strip()) if opens and opens["verb"] else None
    if name is None or _NO_NAME.search(name["name"]):
        return None
    if site_address(name["name"].casefold()) and re.search(r"\btabs?\b", said, re.I):
        return None  # "the YouTube tab" is the browser's, also while you look at Claude
    return _chat_named(name)


def _claude_app_call(raw: str, here: bool, in_front: bool) -> Call | None:
    """One of the app's own buttons. `here`: Claude is named, or the window you look at. "Chat
    mode" and "Remote Control" are Claude's words wherever you are."""

    def app(action: str) -> Call:
        return "claude_app", {"action": action}

    mode = _OPEN_IN_MODE.match(raw) or _A_MODE.match(raw) or _MODE_MISHEARD.match(raw)
    if mode and (here or mode.groupdict().get("unit", "").casefold() == "mode"):
        heard = mode["mode"].casefold()
        if here or heard in ("chat", "code", "core") or heard.startswith("co"):
            return app(f"{_MODE_HEARD[heard]}_mode")
    remote = _REMOTE_LAST.match(raw) or _REMOTE.match(raw)
    if remote:
        said = remote.groupdict()
        does = (said.get("do") or "").casefold()
        off = (said["way"] or "").casefold().startswith("of") or (
            does not in ("", "enable", "activate", "start", "open", "connect")
        )
        return app("remote_control_off" if off else "remote_control_on")
    if in_front and (_REMOTE_HEARD.match(raw) or _JUST_ON.match(raw)):
        return app("remote_control_on")
    if _asks_for_limits(raw, here):
        return app("usage")
    if not here:
        return None
    if _NEW_TAB_IN.match(raw):
        return app("new_chat")
    fresh = _TO_A_NEW.match(raw)
    if fresh:
        return "claude_new", {} if fresh["kind"].casefold() == "session" else {"chat": True}
    for action, shape in _BUTTON_SHAPES:
        if shape.match(raw):
            return app(action)
    return _one_of_the_chats(raw)


def claude_call(raw: str, *, in_front: bool) -> Call | None:
    """ "Open Claude, switch to Jarvis and start a new session". Claude has to be named, or be the
    window you look at: "start a new session" alone could be anything."""
    here = in_front or re.search(r"\bclaude\b", raw, re.I) is not None
    rest = _IN_CLAUDE.sub("", raw, count=1)
    button = _claude_app_call(raw, here, in_front) or _claude_app_call(rest, here, in_front)
    if button is not None:
        return button
    if not here:
        return None
    for shape in _SESSIONS:
        match = shape.match(rest)
        if match:
            project = (match["project"] or "").strip()
            if re.fullmatch(_CLAUDE, project, re.I):
                project = ""
            args = {"project": project, "prompt": (match["prompt"] or "").strip()}
            if match["kind"].casefold() != "session" and not project:
                args["chat"] = "yes"
            return "claude_new", {
                key: True if key == "chat" else value for key, value in args.items() if value
            }
    chat = _by_name_first(rest) if in_front else None
    if chat is not None:
        return chat
    switch = _SWITCH_PROJECT.match(rest) if rest != raw or in_front else None
    if switch and _A_PROJECT.search(rest):
        return "claude_new", {"project": switch["project"].strip()}
    return None


# The window in front

_PRESS = re.compile(rf"^(?:press|hit)(?: the)? (?P<what>.+?){_END}", re.I)
_CLICK = re.compile(
    r"^(?:click|tap)(?: on)?(?: the)? (?P<what>.+?)(?: (?:button|link|icon))?" + _END, re.I
)
_SCROLL = re.compile(
    r"^(?:scroll|page) (?P<way>up|down)(?: (?P<much>a (?:little )?bit|a little|a lot|more|further|"
    r"again|(?:all the way )?to the (?:top|bottom|end)))?$"
)
_SCROLL_TO = re.compile(
    r"^(?:scroll|go) (?:all the way )?(?:up |down |back )?to the (?P<end>top|bottom|end)"
    r"(?: of (?:the |this )?(?:page|chat|document|list))?$"
)
_TIMES = re.compile(r"^(?P<keys>.+?) (?P<n>twice|\d|two times|three times|four times|five times)"
                    r"(?: times)?$")  # fmt: skip
_COUNT = {"twice": 2, "two times": 2, "three times": 3, "four times": 4, "five times": 5}
_SHORTCUTS: dict[str, str] = {
    "select all": "ctrl+a",
    "select everything": "ctrl+a",
    "undo": "ctrl+z",
    "undo that": "ctrl+z",
    "undo this": "ctrl+z",
    "redo": "ctrl+y",
    "redo that": "ctrl+y",
    "copy the selection": "ctrl+c",
    "copy the selected text": "ctrl+c",
    "cut the selection": "ctrl+x",
    "paste": "ctrl+v",
    "paste it": "ctrl+v",
    "paste it here": "ctrl+v",
    "paste here": "ctrl+v",
    "save": "ctrl+s",
    "save it": "ctrl+s",
    "save my work": "ctrl+s",
    "save the file": "ctrl+s",
    "save this file": "ctrl+s",
    "save the document": "ctrl+s",
    "save this document": "ctrl+s",
    "zoom in": "ctrl+plus",
    "zoom out": "ctrl+minus",
    "reset the zoom": "ctrl+0",
    "make the text bigger": "ctrl+plus",
    "make the text smaller": "ctrl+minus",
    "make the letters bigger": "ctrl+plus",
    "make the page bigger": "ctrl+plus",
    "make the page smaller": "ctrl+minus",
    "copy": "ctrl+c",
    "copy this": "ctrl+c",
    "copy this text": "ctrl+c",
    "cut": "ctrl+x",
    "cut this": "ctrl+x",
    "cut this text": "ctrl+x",
    **{
        f"print{what}": "ctrl+p"
        for what in (
            "",
            " this",
            " it",
            " this page",
            " the page",
            " this document",
            " the document",
            " this file",
        )
    },
    **{
        phrase: "ctrl+f"
        for phrase in (
            "find in page",
            "find on page",
            "find on this page",
            "search this page",
            "search the page",
            "search in this page",
            "find something on this page",
            "search this document",
            "search in this document",
        )
    },
    "delete the last word": "ctrl+backspace",
    "save this page": "ctrl+s",
    "save the page": "ctrl+s",
    "go back": "alt+left",
    "go forward": "alt+right",
    "refresh": "f5",
    "reload": "f5",
}
# What the window in front is asked for, where the keys depend on the program.
_FULL_SCREEN = re.compile(
    r"^(?:(?:go|enter|turn on|switch to) )?full ?screen(?: mode)?(?: on)?$|"
    r"^make (?:this|it|the (?:window|page|app|screen)) full ?screen$"
)
_LEAVE_FULL_SCREEN = re.compile(
    r"^(?:exit|leave|close|end|quit|stop|turn off|get out of) (?:the )?full ?screen(?: mode)?$|"
    r"^full ?screen off$"
)
_FULL_KEYS = {"powerpnt": ("f5", "escape"), "vlc": ("f11", "f11"), "code": ("f11", "f11")}
_SAVE_AS = re.compile(
    r"^save (?:this |it |the (?:file|document) |this (?:file|document) )?as(?: a)?$"
)
_F12_SAVES_AS = {"winword", "excel", "powerpnt", "mspaint"}
_NEW_LINE = re.compile(
    r"^(?:(?:add|insert|start) )?(?:a )?(?:(?:new|next) (?P<line>line)|new paragraph)$"
)
_A_NEW_WINDOW = re.compile(
    r"^(?:(?:open|start|create)(?: up)? )?(?:an? |another |one more )?(?:new )?window$"
)
_PRIVATE_WINDOW = re.compile(
    r"^(?:(?:open|start|create)(?: up)? )?(?:an? |another )?(?:new )?"
    r"(?:private|incognito|in ?private)(?: browser| browsing)? (?:window|tab)$|"
    r"^(?:go|open) incognito$|^(?:open|start|turn on) (?:incognito|private)(?: mode| browsing)$"
)
_LAST_WINDOW = re.compile(
    r"^(?:switch|change) (?:the )?windows?$|^alt tab$|"
    r"^(?:(?:switch|go|change|jump)(?: back)? to )?(?:the |my )?"
    r"(?:last|previous|other) (?:window|app)$"
)
_FIND_WORDS = re.compile(
    r"^(?:find|search for|look for) (?:the (?:word|words|phrase|text|name) (?P<word>.+?)|"
    r"(?!(?:the|an?|any|all|some|my|out|me|what|where|who|how)\b)(?P<what>\S+(?: \S+){0,2}?)) "
    r"(?:on|in) (?:this|the) (?:page|document|article|pdf|text)[.!]?$",
    re.I,
)
_BOOKMARK = re.compile(
    r"^(?:bookmark (?:this|it|this page|the page|this site|this tab|this website)|(?:add|save) "
    r"(?:this|it|this page|the page|this site) (?:to|in|as an?) (?:my |the )?"
    r"(?:bookmarks?|favou?rites?)(?: bar)?)$"
)
_IN_A_BROWSER = {"alt+left": "back", "alt+right": "forward", "f5": "refresh"}
_MODIFIER = {"control": "ctrl", "ctrl": "ctrl", "shift": "shift", "alt": "alt", "alternate": "alt"}
MAX_TARGET_WORDS = 7  # what a button or link is called; more is a sentence about something


def spoken_keys(text: str) -> str | None:
    """ "Control shift t" as "ctrl+shift+t", "tab twice" as "tab, tab"; None when it is no key."""
    text = re.sub(r"\b(?:keys?|button)$", "", " ".join(text.casefold().split())).strip()
    times = _TIMES.match(text)
    count = 1
    if times:
        text = times["keys"]
        count = _COUNT.get(times["n"]) or int(times["n"])
    words = [_MODIFIER.get(word, word) for word in text.replace("+", " plus ").split()]
    words = [word for i, word in enumerate(words) if word != "plus" or i == len(words) - 1]
    held = 0
    while held < len(words) - 1 and words[held] in _MODIFIER.values():
        held += 1
    keys = "+".join((*words[:held], " ".join(words[held:])))
    try:
        combos = parse_keys(keys)
    except ToolError:
        return None
    if len(combos) != 1 or not 1 <= count <= 9:
        return None
    return ", ".join([keys] * count)


_SOMEWHERE = re.compile(
    r"^(?P<what>(?:press|hit|click|tap|scroll|page|undo|redo|select|paste|copy|save|zoom|go)\b.*?)"
    r"(?<!\bsign)(?<!\blog) (?:in|on) (?:the |my )?(?P<app>[\w .+#-]{2,40}?)(?: app| window)?$"
)


def named_place(phrase: str) -> tuple[str, str] | None:
    """ "Press control s in notepad" as ("press control s", "notepad"): whether that is an app is
    for the app index to say. When it is not, the request is left to the model."""
    match = _SOMEWHERE.match(phrase)
    if match is None or match["what"] in ("click", "tap", "press"):  # "click on save"
        return None
    return match["what"], match["app"]


# One step in a window, said as people say it: "tick the newsletter box", "in Paint, turn on the
# grid", "on this page, choose Express delivery" (ADR-155).
# "Here" alone is not a place: "open the window, it's hot in here".
_HERE = r"(?:(?:on|in) (?:this|the) (?:page|window|site|form|dialog|screen))"
_HERE_FIRST = re.compile(rf"^{_HERE},? (?P<what>.+)$", re.I)
_HERE_LAST = re.compile(rf"^(?P<what>.+?),? {_HERE}$", re.I)
_APP_NAME = r"(?:the |my )?(?P<app>[\w .+#-]{2,40}?)(?: app| window)?"
_VERB = (
    r"(?:turn|switch|enable|disable|tick|untick|check|uncheck|set|change|choose|select|pick|"
    r"right[ -]?click|double[ -]?click|drag|click|press)\b"
)
_LOOKS_IN = r"(?:go to|open|show|expand)\b"  # "open YouTube in Brave" is about the app, not in it
_APP_FIRST = re.compile(rf"^in {_APP_NAME},? (?P<what>(?:{_VERB}|{_LOOKS_IN}).+)$", re.I)
_APP_LAST = re.compile(rf"^(?P<what>{_VERB}.+) in {_APP_NAME}$", re.I)
_SWITCH = re.compile(
    r"^(?:turn|switch) (?:(?P<way>on|off) (?:the |my )?(?P<what>.+)"
    r"|(?:the |my )?(?P<what2>.+?) (?P<way2>on|off))$",
    re.I,
)
_TICK = re.compile(
    r"^(?P<way>tick|untick|check|uncheck|enable|disable) (?:the |my )?(?P<what>.+?)"
    r"(?: (?:check ?)?box)?$",
    re.I,
)
_TICKS_OFF = {"untick", "uncheck", "disable"}
_SET = re.compile(r"^(?:set|change|switch) (?:the |my )?(?P<what>.+?) to (?P<value>.+)$", re.I)
_CHOOSE = re.compile(
    r"^(?:choose|select|pick) (?P<value>.+?)"
    r"(?: (?:as|for|from|in) (?:the |my )?(?P<what>.+?)(?: list)?)?$",
    re.I,
)
_MOUSE = re.compile(r"^(?P<how>right|double)[ -]?click(?: on)?(?: the)? (?P<what>.+)$", re.I)
_DRAG = re.compile(
    r"^drag (?:the )?(?P<what>.+?) (?:on ?to|over to|into|to) (?:the )?(?P<to>.+)$", re.I
)
_TO_TAB = re.compile(r"^(?:go to|open|show) (?:the )?(?P<what>.+?) (?:tab|section)$", re.I)
_UNFOLD = re.compile(r"^(?:open|expand|show) (?:the )?(?P<what>.+)$", re.I)
_BASKET = re.compile(
    r"^(?:add|put) (?:the )?(?P<what>.+) (?:to|in|into) (?:the |my )?"
    r"(?P<where>basket|cart|bag)$",
    re.I,
)
_FORM = re.compile(r"^(?:please )?fill (?:in|out) (?:the|this) form\b", re.I)
_ADDRESS = re.compile(r"\b(?:at|on) \S+\.[a-z]{2,}\b", re.I)
# More than one step, or something only the model can work out.
_NOT_ONE_STEP = re.compile(
    r"[,;:]|\b(?:and|then|menu|it|this|that|these|those|them|everything|all)\b", re.I
)


# The modes of Calculator have had the same keys in every version (Alt+1 to Alt+5).
_MODE = re.compile(
    r"^(?:put|switch|set|change|turn) (?:the )?(?:windows )?calculator (?:in|into|to|on) (?:the )?"
    r"(?P<mode>standard|scientific|graphing|programmer|date calculation)(?: mode)?$|"
    r"^in (?:the )?calculator,? (?:choose|switch to|go to|use|open) (?:the )?"
    r"(?P<mode2>standard|scientific|graphing|programmer|date calculation)(?: mode)?$",
    re.I,
)
_MODE_KEYS = {
    "standard": "alt+1", "scientific": "alt+2", "graphing": "alt+3", "programmer": "alt+4",
    "date calculation": "alt+5",
}  # fmt: skip


@dataclass(frozen=True)
class InWindow:
    """A step in a window: the tool, its arguments without the app, and where it was said to be:
    an app's name, or nothing for the window in front."""

    tool: str
    args: dict[str, Any]
    app: str = ""


def step_in_window(said: str, *, page: bool) -> InWindow | None:
    """What a sentence about one control means, or None when it is not that. `page`: a browser is
    in front."""
    text = said.strip().rstrip(".!")
    if _FORM.match(text) and not _ADDRESS.search(text):
        return InWindow("operate_app", {"task": text})
    mode = _MODE.match(text)
    if mode:
        keys = _MODE_KEYS[(mode["mode"] or mode["mode2"]).casefold()]
        return InWindow("press_keys", {"keys": keys}, "calculator")
    here = _HERE_FIRST.match(text) or _HERE_LAST.match(text)
    app = None if here else _APP_FIRST.match(text) or _APP_LAST.match(text)
    what = here["what"] if here else app["what"] if app else text
    place = app["app"] if app else ""
    if _NOT_ONE_STEP.search(what):
        # Several steps on the page you look at. In an app that is named, tool_routing knows them.
        several = page and _BASKET.match(what)  # "the red mug and the green mug"
        several = several or (
            here and re.match(rf"{_VERB}|{_LOOKS_IN}|(?:add|write|type|fill)\b", what, re.I)
        )
        return InWindow("operate_app", {"task": text}) if several else None
    found = _one_step(what, named=bool(here or app), here=bool(here), page=page)
    return InWindow(found[0], found[1], place) if found else None


def one_step(what: str) -> Call | None:
    """A part of a longer task in a window, when it is one step that needs no model."""
    what = what.strip().rstrip(".!")
    if _NOT_ONE_STEP.search(what):
        return None
    return _one_step(what, named=True, here=True, page=False)


def _one_step(what: str, *, named: bool, here: bool, page: bool) -> Call | None:
    mouse = _MOUSE.match(what)
    if mouse:
        return "click", {"target": mouse["what"], "how": mouse["how"].casefold()}
    drag = _DRAG.match(what)
    if drag:
        return "drag", {"source": drag["what"], "target": drag["to"]}
    basket = _BASKET.match(what) if page else None
    if basket:
        return "click", {"target": f"add {basket['what']} to {basket['where']}"}
    tick = _TICK.match(what)
    # "Check the weather" and "enable bluetooth" are about something else, without a place.
    if tick and (named or tick["way"].casefold() in ("tick", "untick")):
        way = "off" if tick["way"].casefold() in _TICKS_OFF else "on"
        return "set_control", {"target": tick["what"], "value": way}
    if not named:
        return None
    switch = _SWITCH.match(what)
    if switch:
        way = (switch["way"] or switch["way2"]).casefold()
        return "set_control", {"target": switch["what"] or switch["what2"], "value": way}
    to = _SET.match(what)
    if to:
        return "set_control", {"target": to["what"], "value": to["value"]}
    chosen = _CHOOSE.match(what)
    if chosen:
        return "set_control", {"target": chosen["what"] or "", "value": chosen["value"]}
    tab = _TO_TAB.match(what) or (_UNFOLD.match(what) if here else None)
    if tab:
        return "click", {"target": tab["what"]}
    press = _PRESS.match(what)
    keys = spoken_keys(press["what"]) if press else None
    if keys is not None:
        return "press_keys", {"keys": keys}
    click = press or _CLICK.match(what)
    return ("click", {"target": click["what"]}) if click else None


def last_window_call(phrase: str) -> Call | None:
    """ "Switch window", "go back to the last window"."""
    return ("focus_app", {"name": "the last window"}) if _LAST_WINDOW.match(phrase) else None


def private_window_call(phrase: str) -> Call | None:
    return ("browser_tab", {"action": "private"}) if _PRIVATE_WINDOW.match(phrase) else None


def find_words(raw: str) -> str | None:
    """What to find on the page or in the document you look at."""
    match = _FIND_WORDS.match(raw)
    return (match["word"] or match["what"]).strip() if match else None


def _by_program(phrase: str, app: str, program: str, *, browser: bool) -> Call | None:
    if _A_NEW_WINDOW.match(phrase) and phrase != "window":
        return "open_app", {"name": app, "new_window": True}
    if browser and _BOOKMARK.match(phrase):
        return "press_keys", {"app": app, "keys": "ctrl+d"}
    if _SAVE_AS.match(phrase):
        keys = "ctrl+s" if browser else "f12" if program in _F12_SAVES_AS else "ctrl+shift+s"
        return "press_keys", {"app": app, "keys": keys}
    line = _NEW_LINE.match(phrase)
    if line:
        # Where Enter sends what you wrote, and on a web page it may, Shift+Enter does not.
        sends = browser or program in SENDS_WITH_ENTER | {"whatsapp", "whatsapp.root"}
        key = "shift+enter" if sends else "enter"
        return "press_keys", {"app": app, "keys": key if line["line"] else f"{key}, {key}"}
    go, leave = _FULL_SCREEN.match(phrase), _LEAVE_FULL_SCREEN.match(phrase)
    if go or leave:
        shown = ("f11", "f11") if browser else _FULL_KEYS.get(program)
        if shown:
            return "press_keys", {"app": app, "keys": shown[0] if go else shown[1]}
        return "arrange_window", {"app": app, "place": "maximize" if go else "restore"}
    return None


def front_call(phrase: str, app: str, *, browser: bool, program: str = "") -> Call | None:
    """ "Press enter", "click Reply", "scroll down", "undo": in `app`, the window in front."""
    way = _SCROLL.match(phrase)
    if way:
        much = way["much"] or ""
        end = re.search(r"top|bottom|end", much)
        if end:
            return "scroll", {"direction": "top" if end[0] == "top" else "bottom", "app": app}
        pages = 0.4 if "bit" in much or "little" in much else 4 if "lot" in much else 1
        return "scroll", {"direction": way["way"], "app": app, "pages": pages}
    to_end = _SCROLL_TO.match(phrase)
    if to_end:
        return "scroll", {"direction": "top" if to_end["end"] == "top" else "bottom", "app": app}
    special = _by_program(phrase, app, program, browser=browser)
    if special is not None:
        return special
    shortcut = _SHORTCUTS.get(phrase)
    if shortcut is not None:
        if browser and shortcut in _IN_A_BROWSER:
            return "browser_tab", {"action": _IN_A_BROWSER[shortcut], "browser": app}
        if shortcut == "f5" and program != "explorer":
            return None  # elsewhere F5 is the time of day, a slide show, or a program that runs
        return "press_keys", {"app": app, "keys": shortcut}
    press = _PRESS.match(phrase)
    if press:
        keys = spoken_keys(press["what"])
        if keys is not None:
            return "press_keys", {"app": app, "keys": keys}
    click = press or _CLICK.match(phrase)
    if click and len(click["what"].split()) <= MAX_TARGET_WORDS:
        return "click", {"app": app, "target": click["what"]}
    return None
