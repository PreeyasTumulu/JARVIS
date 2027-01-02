"""Typing by voice (ADR-128): say "type", and what you say next lands at the cursor, piece by
piece, until you say "stop typing". "Type buy a pen" types just that.

Only the phrases are here. voice/session.py listens and voice/dictation.py writes.
"""

from __future__ import annotations

import re

from jarvis.voice.phrases import plain, polite_start, strip_wake_word

_START = {
    "type",
    "type this",
    "type this down",
    "type for me",
    "type what i say",
    "start typing",
    "start dictation",
    "start dictating",
    "take dictation",
    "take a dictation",
    "dictate",
}
# "Done typing" only as a sentence of its own: "I'll call you when I'm done typing" is dictated.
_END = re.compile(
    r"(?:[\s,;:]*\b(?:stop|end) (?:the )?(?:typing|dictating|dictation)|"
    r"(?:^|(?<=[.,;:!?]))\s*(?:i'm |i am )?(?:done|finish|finished) (?:typing|dictating|dictation))"
    r"[\s.!?]*$",
    re.I,
)
# "Type of cable" is a question about cables.
_WORDS = re.compile(r"^type(?: out)?[\s,:]+(?!of\b)(?P<words>\S.*)$", re.I | re.S)

# "Type that" means something said before, and "type a poem about rain" wants one written. Both
# are for the model, not for the keyboard. So is "type milk in the search box", which names a place.
_NOT_LITERAL = re.compile(
    r"^(?:(?:that|it|this|these|those|them)(?: again| out| down)?(?: (?:in|into|on) .{2,40})?|"
    r".+ (?:in|into) (?:the |that |this )?(?:[\w'-]+ ){0,3}(?:box|field|bar|form|cell|column)|"
    r"the (?:answer|result|reply|summary|translation|same)\b.*|"
    r"(?:a|an|some|the|my)\b.{0,30}\b(?:poem|story|e-?mail|letter|essay|paragraph|article|summary|"
    r"list|message|reply|note|joke|report|speech|code|script|function|program)\b.*)[\s.!?]*$",
    re.I | re.S,
)


# "Send it" as a sentence of its own, at the end of a piece.
_SEND = re.compile(
    r"(?:^|(?<=[.,;:!?]))\s*(?:and |then )?(?:send (?:it|this|that|the message)(?: now)?|"
    r"(?:press|hit) (?:send|enter))[\s.!?]*$",
    re.I,
)


def is_literal(words: str) -> bool:
    """Whether these words are to be typed as they are."""
    return _NOT_LITERAL.match(words.strip()) is None


def starts_typing(text: str) -> bool:
    return plain(text) in _START


def words_to_type(text: str) -> str | None:
    """ "Type buy a pen" is "buy a pen", as you said it."""
    match = _WORDS.match(polite_start(strip_wake_word(text.strip())))
    words = match["words"].strip() if match else ""
    return words if words and is_literal(words) else None


def until_sent(text: str) -> str | None:
    """What to type before "send it", or None when the piece does not end with that."""
    match = _SEND.search(text)
    return None if match is None else text[: match.start()].rstrip(" ,;:")


def until_the_end(text: str) -> tuple[str, bool]:
    """What to type of one piece, and whether it ended with "stop typing"."""
    match = _END.search(text)
    return (text, False) if match is None else (text[: match.start()].rstrip(" ,;:"), True)
