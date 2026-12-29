"""Work in a window that is open, however it is said (ADR-156).

The rules in core/hands_on.py know how a click or a switch is asked for. People ask in more ways
than that: "in Practice, zoom in to 200%", "mute the sounds in Practice", "my city is Chennai, on
this page". A list of verbs never ends. The list of open windows does, so here the window is what
counts: a sentence that names one, and asks for something to be done, is work for operate_app.

It comes last, after every rule that knows better, and says nothing about a question, about the
window itself ("put Notepad on the left"), or about an app that has tools of its own. operate_app
asks before it starts, so a sentence that was meant otherwise costs a "no".
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from jarvis.tools.ui.guard import ALWAYS_ASK, BROWSERS, FILE_MANAGERS

# Their own tools do the work better, or nothing may be done there without them.
_OWN_TOOLS = ALWAYS_ASK | FILE_MANAGERS | {"spotify", "claude", "calc", "calculator"}
_OWN_WORK = re.compile(
    r"\b(?:rows?|cells?|spreadsheet|git|commit|push|pull request|docker|containers?)\b", re.I
)
_PLEASE = re.compile(r"(?:,? (?:please|for me|now|right now|thanks|thank you))+$", re.I)

_ASKS = re.compile(
    r"^(?:what|what's|whats|who|whose|where|when|why|how|which|is|are|was|were|does|did|"
    r"do (?:i|you|we|they)|has|have|had|can i|could i|should|may i|am i|tell|read|say|explain|"
    r"describe|summari[sz]e|translate|count|list|compare|see|look|check (?:if|whether|what|how))\b"
    r"|\?$",
    re.I,
)
# About you, other people, or later: never about a window, whatever else is named.
_OTHER_WORK = re.compile(
    r"^(?:remind|remember|forget|never|always|from now on|next time|every time|whenever|"
    r"note (?:that|down)|(?:take|make) a note|message|e-?mail|mail|call|ring|play|pause|resume|"
    r"google|schedule|wake|send|reply|post|stop|cancel)\b",
    re.I,
)
# The model composes a text itself, and one text needs no plan.
_WRITES = re.compile(r"^(?:write|type|draft|compose)\b", re.I)
_FINDS = re.compile(r"^(?:search|find|look for|look up)\b", re.I)
_OPENS = re.compile(
    r"^(?:open|launch|start|run|show|go|switch|change|jump|return|take|bring)\b", re.I
)
# "Do that", "put it", and "work" say too little: what is meant was said before, and only the model
# knows the conversation.
_SAYS_TOO_LITTLE = re.compile(
    r"^(?:\w+ ){0,2}(?:it|that|this|them|those|these|the same(?: thing)?)"
    r"(?=$|,| (?:in|on|to|into|off|up|down|as|again|there|here|for|back|too)\b)"
    r"|^(?:please )?(?:work|help|start|continue|go on|carry on|(?:do )?something)(?: me)?$",
    re.I,
)
_PART = re.compile(
    r"\bthe\b.*\b(?:tab|menu|dialog|settings?|preferences|options?|list|section|panel|box|button)\b",
    re.I,
)
_GOES_THERE = re.compile(r"^(?:switch|go|change|jump|return|get|take|bring|move)\b", re.I)
_ABOUT_THE_WINDOW = re.compile(
    r"\b(?:open|close|quit|exit|kill|launch|start|restart|run|install|uninstall|update|focus|"
    r"minimi[sz]e|maximi[sz]e|bring|front|back|left|right|side|half|top|bottom|corner|screen|"
    r"monitor|desktop|full ?screen|windows?|tile|snap|move|hide|show|volume|louder|quieter|mute|"
    r"notifications?|shortcut)\b",
    re.I,
)
# Names of windows that are ordinary words, and mean one only after "in Settings," or "in Word,".
_WORDS = {
    "calendar", "mail", "notes", "music", "clock", "files", "photos", "phone", "camera", "news",
    "store", "weather", "home", "chat", "inbox", "downloads", "documents", "desktop", "pictures",
    "start", "search",
}  # fmt: skip
_WORDS_ALONE = _WORDS | {
    "settings", "word", "paint", "edge", "code", "teams", "access", "project", "publisher",
}  # fmt: skip

_HERE = re.compile(
    r"\b(?:on|in|from|at) (?:this (?:page|window|site|website|form|dialog|app|screen)|"
    r"the (?:page|form))\b",
    re.I,
)
_INSIDE = r"(?:in|on|inside|within|using|with)"
_LAST = r"(?:in|into|on|onto|inside|within|of|from|to|using|with)"
_CALLED = r"(?: app| window| program)?"


@dataclass(frozen=True)
class Shown:
    """An open window: what to call its app, its program, and the names people may use."""

    app: str
    program: str
    names: frozenset[str]

    @property
    def has_own_tools(self) -> bool:
        return bool(_OWN_TOOLS & {self.program, *self.names}) or self.program in BROWSERS


def names_of(app: str, exe: str, title: str) -> Shown:
    program = exe.casefold().removesuffix(".exe")
    last = re.split(r" [-|\u2013\u2014] ", title)[-1]
    names = {" ".join(name.casefold().split()) for name in (app, program, last)}
    return Shown(app, program, frozenset(name for name in names if 2 < len(name) <= 40))


def may_be_work(said: str) -> bool:
    """Whether to look at the open windows at all."""
    text = said.strip()
    return not (_ASKS.search(text) or _OTHER_WORK.match(text))


def work_in(said: str, shown: Sequence[Shown]) -> tuple[str, str] | None:
    """The app and the work, when the sentence is something to do in one of these windows. The
    first one is the window in front."""
    text = _PLEASE.sub("", " ".join(said.split()).rstrip(".! "))
    if not shown or not may_be_work(text):
        return None
    for window in shown:
        if not window.has_own_tools and (task := _named(text, window)):
            return window.app, task
    here = _HERE.search(text)
    front = shown[0]
    if here and (front.program in BROWSERS or not front.has_own_tools):
        rest = (text[: here.start()] + text[here.end() :]).strip(" ,")
        asks = _ASKS.search(rest) or _OTHER_WORK.match(rest) or _FINDS.match(rest)
        if rest and not asks and not _SAYS_TOO_LITTLE.match(rest):
            return front.app, text
    return None


def _not_for_it(rest: str) -> bool:
    return bool(_OWN_WORK.search(rest) or _SAYS_TOO_LITTLE.match(rest))


def _named(text: str, window: Shown) -> str | None:
    """The work when this window is named, else None."""
    names = "|".join(re.escape(name) for name in sorted(window.names, key=len, reverse=True))
    if not names:
        return None
    first = re.match(
        rf"^{_INSIDE} (?:the |my )?(?:{names}){_CALLED}(?:[,:]\s*|\s+)(?P<rest>.+)$", text, re.I
    )
    if first:
        rest = first["rest"]
        asks = _ASKS.search(rest) or _OTHER_WORK.match(rest) or _WRITES.match(rest)
        return None if asks or _not_for_it(rest) else rest
    if _WRITES.match(text) or _FINDS.match(text):
        return None
    last = re.match(
        rf"^(?P<rest>.+) (?P<to>{_LAST}) (?:the |my )?(?P<name>{names}){_CALLED}$", text, re.I
    )
    if last:
        rest = last["rest"]
        goes = last["to"].casefold() == "to" and _GOES_THERE.match(rest)
        opens = _OPENS.match(rest) and not _PART.search(rest)
        if goes or opens or last["name"].casefold() in _WORDS:
            return None
        return None if _not_for_it(rest) else text
    # At the start only when it is spoken to: "Practice, bigger text", not "practice makes perfect".
    alone = "|".join(re.escape(name) for name in window.names - _WORDS_ALONE)
    if alone and re.search(rf"^(?:{alone}),|(?<=[\w,] )(?:{alone})(?:'s)?(?![\w-])", text, re.I):
        return None if _ABOUT_THE_WINDOW.search(text) else text
    return None
