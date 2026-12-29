"""New emails, addresses, and events in the calendar, understood without the model (ADR-159).

"Email Ravi that I'll be late", "Ravi's email is ravi at example dot com", "schedule a meeting
tomorrow at 4", "move the dentist to Friday at 5". A sentence that leaves something to be worked
out, such as an email that somebody still has to word, goes to the model.
"""

from __future__ import annotations

import re

from jarvis.core.everyday import Call
from jarvis.tools.calendar.when import DAY, NUMBERS, split_when
from jarvis.tools.mail.compose import spoken_address

_MAIL = r"(?:e-?mail|mail|gmail)"
_NEW_MAIL = re.compile(
    rf"^(?:(?:write|send|compose|draft|start|type)\s+(?:(?:an?|the|another)\s+)?(?:new\s+)?{_MAIL}"
    rf"\s+to|{_MAIL})\s+(?P<rest>.+)$|"
    rf"^(?:write|send)\s+(?P<first>.+?)\s+an?\s+(?:new\s+)?{_MAIL}(?P<after>\s+.+)?$",
    re.I | re.S,
)
_SAYS = re.compile(
    r"\s*[,:]?\s+(?:saying(?:\s+that)?|that\s+says|and\s+(?:say|tell\s+(?:him|her|them))"
    r"(?:\s+that)?|to\s+say(?:\s+that)?|telling\s+(?:him|her|them)(?:\s+that)?|that)[\s:,]+",
    re.I,
)
_ABOUT = re.compile(r"\s+(?:about|regarding|with\s+(?:the\s+)?subject(?:\s+line)?)[\s:]+", re.I)
# "Email this file to my manager", "email him": not a name, or work for the model.
_NOBODY = re.compile(
    r"^(?:this|that|it|these|those|the|him|her|them|me|us|myself|back|everyone|everybody|all|"
    r"someone|somebody|a|an|my\s+(?:file|report|notes?|document))\b",
    re.I,
)
_OTHERS = re.compile(r"\b(?:she|he|they|her|him|them|his|hers|their|theirs)\b", re.I)
_ADDRESS_IS = re.compile(
    rf"^(?:(?:remember|save|note)\s+(?:that\s+)?)?(?P<who>.+?)(?:'s|s')?\s+{_MAIL}"
    rf"(?:\s+(?:address|id))?\s+(?:is|as)\s+(?P<address>.+)$",
    re.I,
)
_SEND = re.compile(
    rf"^(?:send|press send (?:on|for))\s+(?:the|this|that|my)\s+{_MAIL}(?:\s+now)?$", re.I
)
_SAVE = re.compile(
    r"^save\s+(?:the|this|that|my)\s+(?:event|meeting|appointment)(?:\s+now)?$", re.I
)

_EVENT = (
    r"meeting|appointment|event|call|interview|lunch|dinner|breakfast|brunch|coffee|catch[- ]?up|"
    r"review|stand[- ]?up|demo|session|class|lesson|party|visit|haircut|check[- ]?up|workshop|"
    r"webinar|date|gym|dentist|doctor|birthday|anniversary|trip|exam|viva|presentation"
)
_SCHEDULE = re.compile(
    rf"^(?:schedule|set\s+up|book|plan|arrange|create|make|add|put)\s+(?:(?:an?|the|my)\s+)?"
    rf"(?:new\s+)?(?P<what>(?:[\w'&.-]+\s+){{0,4}}?(?:{_EVENT})\b.*)$",
    re.I,
)
_IN_CALENDAR = re.compile(
    r"\s+(?:to|on|in|into|onto)\s+(?:(?:my|the|google)\s+)+calendar\b|\s+to\s+calendar\b", re.I
)
_PUT = re.compile(r"^(?:add|put|create|make|schedule|enter|note)\s+(?:(?:an?|the)\s+)?(.+)$", re.I)
_CALLED = re.compile(
    r"^(?:new\s+)?(?:calendar\s+)?(?:event|entry|appointment|meeting)\s+"
    r"(?:called|named|titled|for)\s+",
    re.I,
)
_WHERE = re.compile(r"\s+(?:at|in)\s+(?P<place>(?:the\s+)?[A-Za-z][\w'&. -]{2,40})$")
# Not something in the calendar: a timer, a message that goes out later, what an app should do.
_NOT_EVENT = re.compile(
    r"\b(?:remind|reminder|alarm|timer|message|whatsapp|text|e-?mail|note|file|folder|sheet|"
    r"table|flight|cab|taxi|ticket|hotel|app|playlist|song|window|tab|shutdown|restart)\b",
    re.I,
)
_MOVE = re.compile(
    r"^(?P<verb>move|reschedule|shift|push|postpone|change|bring)\s+(?:(?:my|the|our)\s+)?"
    r"(?P<what>.+?)(?:\s+(?:back|forward|up))?\s+(?P<to>to|till|until)\s+(?P<when>.+)$",
    re.I,
)


def _worded(text: str) -> str:
    """Your words as a sentence: "i'll be late" as "I'll be late"."""
    text = re.sub(r"\bi\b(?=$|[\s',.!?])", "I", text.strip())
    return text[:1].upper() + text[1:]


def mail_call(text: str) -> Call | None:
    """A new email with its words, an address to save, or the open one to send."""
    said = " ".join(text.split())
    bare = said.rstrip(".!? ")
    if _SEND.match(bare):
        return "send_email", {}
    is_address = _ADDRESS_IS.match(bare)
    if is_address and (address := spoken_address(is_address["address"])):
        return "save_email_address", {"contact": is_address["who"], "address": address}
    match = _NEW_MAIL.match(said)
    if match is None:
        return None
    rest = match["rest"] or f"{match['first']}{match['after'] or ''}"
    says = _SAYS.search(rest)
    head, body = (rest[: says.start()], rest[says.end() :]) if says else (rest.rstrip(".!? "), "")
    about = _ABOUT.search(head)
    to, subject = (head[: about.start()], head[about.end() :]) if about else (head, "")
    if _NOBODY.match(to) or len(to.split()) > (9 if spoken_address(to) else 5):
        return None
    if about and not body:
        return None  # somebody has to word it: the model
    if _OTHERS.search(body):
        return None  # "tell her that she should rest" has to become "you should rest"
    args = {"to": spoken_address(to) or to.strip(" ,"), "text": _worded(body)}
    return "write_email", {**args, **({"subject": _worded(subject)} if subject else {})}


def event_call(text: str) -> Call | None:
    """An event to add, one to move, or the open one to save."""
    said = " ".join(text.split()).rstrip(".!? ")
    if _SAVE.match(said):
        return "save_event", {}
    if _NOT_EVENT.search(said):
        return None
    return _added(said) or _moved(said)


def _added(said: str) -> Call | None:
    without = _IN_CALENDAR.sub("", said, count=1)
    if without != said:
        put = _PUT.match(without)
        what = put[1] if put else ""
    else:
        scheduled = _SCHEDULE.match(said)
        what = scheduled["what"] if scheduled else ""
    if not what:
        return None
    title, when = split_when(what)
    if not when or (without == said and not _starts_with_time(when)):
        return None  # no day and no time: "plan a trip", or a question for the model
    title = re.sub(r"\s+for$", "", _CALLED.sub("", title).strip(" ,"), flags=re.I)
    where = _WHERE.search(title)
    args = {"title": title, "start": when}
    if where:
        args = {"title": title[: where.start()], "start": when, "place": where["place"]}
    return ("add_event", args) if args["title"] else None


def _starts_with_time(when: str) -> bool:
    return bool(re.search(r"\d|noon|day|tonight|morning|evening|" + "|".join(NUMBERS), when, re.I))


def _moved(said: str) -> Call | None:
    match = _MOVE.match(said)
    if match is None:
        return None
    left, when = split_when(f"{match['to']} {match['when']}")
    if left.casefold() == match["to"].casefold():  # "to friday at 5": "to" is no part of a time
        left = ""
    if left or not when:
        return None
    # "Change the volume to 40": a number alone is a time only for something that has one.
    is_event = re.search(rf"\b(?:{_EVENT})s?\b", match["what"], re.I)
    says_time = DAY.search(when) or re.search(r"[ap]m\b|\d[:.]\d\d|noon|o'?clock|half past", when)
    verb = match["verb"].casefold()
    loose = not is_event and verb not in ("reschedule", "postpone")
    if loose and (verb == "change" or not says_time):
        return None
    return "move_event", {"event": match["what"], "start": when.removeprefix("to ")}
