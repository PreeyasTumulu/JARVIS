"""What people say around a command without meaning anything by it (ADR-192).

Measured on 727 commands that need no model: with "um" in front, 601 of them went to the model,
which takes seconds, and with "please" at the end 121 of them did something else, such as search
for "lofi beats please".

So a request is read as it was said, without the hesitating and the thanks. When no rule knows it
like that, it is read again with less and less around it. The first reading a rule knows counts,
which is why "and again", "now playing", and a message that ends in "thanks" keep their meaning.
The model always reads the request as it was said.
"""

from __future__ import annotations

import re

from jarvis.voice.phrases import FILLERS, polite_start, strip_wake_word

# A word that came out twice. Only words that nobody doubles on purpose.
_TWICE = re.compile(
    r"\b(a|an|and|at|for|from|in|my|of|on|or|the|to|with|open|close|play|search|set|send|turn|"
    r"show|what's)[\s,]+\1\b",
    re.I,
)
_ANY_TWICE = re.compile(r"\b([a-z']+)[\s,]+\1\b", re.I)
# Here the words are for somebody else, so "thanks" at the end may be for them as well.
_FOR_OTHERS = re.compile(
    r"^(?:tell|ask|text|message|msg|whats ?app|e-?mail|mail|send|reply|respond|answer|write|type|"
    r"dictate|say)\b(?! (?:it|this|that|them)\b)|\bsaying\b|"
    r"(?:\band|\bthen|,) (?:say|write|type|tell|reply|text|message|e-?mail)\b"
    r"(?! (?:it|this|that|them)\b)",
    re.I,
)
_END = r"(?P<end>[\s.!?]*)$"
_TO_JARVIS = (
    r"(?:[,.]\s*|\s+)(?:please|thanks|thank you),? jarvis|(?:[,.]?\s+(?:okay|ok))?[,.]\s*jarvis"
)
_SURELY = re.compile(rf"(?:{_TO_JARVIS}|,\s*please){_END}", re.I)
_THANKS = re.compile(
    rf"(?:{_TO_JARVIS}|[,.]?\s+(?:please|for me|bro|yaar|buddy|dude)|"
    rf"[,.]\s*(?:thanks|thank you|now|right now|okay|ok|(?:can|could|will|would) you)){_END}",
    re.I,
)
_NOW = re.compile(
    rf"[,.]?\s+(?:right now|now|right away|immediately|real quick|quickly|thanks|thank you){_END}",
    re.I,
)
# "Play lofi beats now", and not "find restaurants open now".
_TO_DO = re.compile(
    r"^(?:play|open|close|start|launch|call|ring|phone|make|create|rename|move|turn|switch|mute|"
    r"unmute|pause|resume|stop|skip|lock|hide|click|press|scroll|add|minimi[sz]e|maximi[sz]e)\b",
    re.I,
)
_ASKED = re.compile(
    r"^(?:(?:hey|hi|ok|okay|so|well|jarvis)[\s,]+)*(?:can|could|would|will) you\b", re.I
)
_I_WANT = r"i(?: want| need|'d like| would like)"
_ORDERS = re.compile(
    r"^(?:(?:so|and|okay|ok|well|then|now),?\s+)*"
    rf"(?:{_I_WANT} you to|(?:go|come) (?:ahead|on) and)\s+",
    re.I,
)
_LEADS = re.compile(
    r"^(?:(?:and then|and|then|also|now|yeah|yes|yep|yup|alright|all right|i said)[\s,]+|"
    r"(?:right|good|great|fine|cool|nice|perfect|sure|next|first|okay then|listen|look),\s*|"
    r"first(?: of all)?,?\s+(?=(?:open|close|play|set|turn|go to|search|start|take|mute)\b)|"
    rf"{_I_WANT} to (?=(?:open|close|search|go to|switch|turn|set|start|minimi[sz]e|maximi[sz]e|"
    r"take a|take the)\b)|"
    r"let's (?=(?:open|close|go to|start|switch|turn|set|search)\b))+",
    re.I,
)
_NOTHING = re.compile(
    r"^(?:(?:and|then|also|now|so|well|yeah|yes|yep|yup|ok|okay|alright|all right|right|good|great|"
    r"fine|cool|nice|perfect|sure|next|first|listen|look|hey|hi|hello|please|jarvis|thanks|"
    r"thank you|excuse me|actually|wait|sorry|oh|ah)[\s,.!]*)+$",
    re.I,
)


def says_nothing(text: str) -> bool:
    """Whether this is only what stands around a request."""
    return _NOTHING.match(text) is not None


def _for_others(said: str) -> bool:
    return _FOR_OTHERS.search(polite_start(strip_wake_word(said))) is not None


def _cut(tail: re.Pattern[str], said: str, *, leave: int = 1) -> str:
    """Without this at the end, over and over, as long as so many words are left."""
    while (match := tail.search(said)) is not None and len(said[: match.start()].split()) >= leave:
        said = said[: match.start()] + match["end"].strip()
    return said


def steady(text: str) -> str:
    """As it was said, without hesitating, and without calling Jarvis at the end. Hands-free
    listening goes by this: "yeah, just call Ravi now bro" may be for somebody in the room."""
    said = " ".join(FILLERS.sub(" ", " ".join(text.split())).split())
    return _cut(_SURELY, _TWICE.sub(r"\1", re.sub(r" ([,.;:!?])", r"\1", said)))


def tidy(text: str) -> str:
    """And without the thanks at the end."""
    said = _ORDERS.sub("", steady(text))
    if _for_others(said):
        return said
    said = _cut(_THANKS, re.sub(r"[\s.]*(?:\.{2,}|\u2026)$", "", said))  # "search for lofi..."
    if _TO_DO.match(polite_start(strip_wake_word(said))):
        said = _cut(_NOW, said, leave=2)
    return said.rstrip("? ") if _ASKED.match(said) else said  # "can you call Ravi?" asks nothing


def _without_leads(said: str) -> str:
    for _ in range(3):  # "yeah, can you then go ahead and ..."
        said = _ORDERS.sub("", polite_start(_LEADS.sub("", polite_start(strip_wake_word(said)))))
    return said.strip()


def _only(command: str) -> str:
    """Nothing but the command: no thanks, no question mark, no word twice."""
    said = _ANY_TWICE.sub(r"\1", re.sub(r"[\s.?\u2026]+$", "", command))
    return _cut(_NOW, _cut(_THANKS, said, leave=2), leave=2)


def readings(text: str) -> list[str]:
    """The request as it was said, then only the command in it, then the bare command."""
    said = tidy(text)
    command = _without_leads(said)
    return [found for found in dict.fromkeys((said, command, _only(command))) if found]
