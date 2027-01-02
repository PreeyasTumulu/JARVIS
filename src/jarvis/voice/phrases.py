"""Deterministic handling of short spoken phrases: stop commands, yes or no, wake word cleanup.

These never go through the LLM, so "stop" works even when the model is slow, and a confirmation
needs one of a few clear affirmatives. Anything else counts as no.
"""

from __future__ import annotations

import re

from rapidfuzz.fuzz import ratio

from jarvis.core.hindi_letters import roman

_STOP = {
    "stop",
    "stop it",
    "stop that",
    "cancel",
    "cancel that",
    "never mind",
    "nevermind",
    "be quiet",
    "quiet",
    "shut up",
    "that's enough",
    "enough",
    # Hindi, as people type it (ADR-173)
    "ruko",
    "ruk jao",
    "ruk jaao",
    "rukiye",
    "bas",
    "bas karo",
    "chup",
    "chup raho",
    "chup ho jao",
    "chup ho jaao",
    "band karo",
    "rehne do",
    "rahne do",
    "cancel karo",
}
_YES = {
    "yes",
    "yeah",
    "yep",
    "yes please",
    "yes do it",
    "yes go ahead",
    "yes send it",
    "confirm",
    "confirmed",
    "go ahead",
    "do it",
    "send it",
    "affirmative",
    "haan",
    "haan ji",
    "ji haan",
    "haan karo",
    "haan kar do",
    "haan bhejo",
    "haan bhej do",
    "haan theek hai",
    "haan bilkul",
    "kar do",
    "bhej do",
}
_WAKE_PREFIX = re.compile(r"^(?:(?:(?:hey|hi|ok|okay)[\s,]+)?jarvis\b[\s,.!?]*)+", re.IGNORECASE)
_HALLUCINATIONS = {"", "you", "thank you", "thanks for watching", "bye", "so"}


NOBODY = "Somebody else"  # the answer that is always there when Jarvis asks who you meant


def normalize(text: str) -> str:
    text = roman(text).casefold().replace(chr(0x2019), "'")  # curly apostrophe
    text = re.sub(r"[^\w\s']", " ", text)
    return " ".join(text.split())


# Called at the start or at the end. "I showed Jarvis to my friend" is talk about it.
_CALLED = re.compile(
    r"^(?:(?:hey|hi|ok|okay|so|and|now|please)[\s,]+)*jarvis\b|[\s,]jarvis[\s.!?]*$", re.IGNORECASE
)


def is_named(text: str) -> bool:
    """Whether a sentence calls Jarvis by its name."""
    return bool(_CALLED.search(text.strip()))


def strip_wake_word(text: str) -> str:
    return _WAKE_PREFIX.sub("", text.strip()).strip()


# After something else: "the Jarvis folder" is no call.
_LATER_CALL = re.compile(r"(?:\b(?:hey|hi|ok|okay|a)[\s,]+|[,.!?]\s*)jarvis\b", re.IGNORECASE)
CALL_WORDS = 6  # the call is in the first words, after what somebody may have said before it
LIKE_THE_CALL = 70  # per cent: "hey travis" is 80, "hey play" 44


def after_call(text: str) -> str:
    """What was said after "Hey Jarvis", when the recording surely begins with it. Whisper writes
    the name in other ways now and then: "Hey, Travis, open Notepad." And what somebody said just
    before it is not for Jarvis."""
    ends = [word.end() for word in re.finditer(r"\S+\s*", text)][:CALL_WORDS]
    if not ends or _WAKE_PREFIX.match(text):
        return strip_wake_word(text)
    if later := _LATER_CALL.search(text, 0, ends[-1]):
        return strip_wake_word(text[later.end() - len("jarvis") :])
    starts, best, cut = [0, *ends], float(LIKE_THE_CALL), 0
    for first in range(min(3, len(ends))):
        for last in range(first, min(first + 3, len(ends))):
            words = normalize(text[starts[first] : ends[last]])
            alike = ratio(words, "hey jarvis")
            if alike > best and "jarvis" not in words.split():
                best, cut = alike, ends[last]
    return text[cut:]


# What people put around a request to a person, and out of habit to a machine.
_POLITE_START = re.compile(
    r"^(?:(?:hey|hi|ok|okay|so|well)[\s,]+)*(?:jarvis[\s,]+)?"
    r"(?:(?:can|could|would|will) you\s+)?(?:(?:please|kindly|just|quickly)[\s,]+)*",
    re.IGNORECASE,
)
_POLITE_END = re.compile(
    r"(?:\s+(?:please|for me|now|right now|quickly|real quick|thanks|thank you|jarvis))+$"
)


def polite_start(text: str) -> str:
    """Without "can you please" in front, and otherwise exactly as it was said."""
    return _POLITE_START.sub("", text, count=1)


# Sounds between the words, with the comma that Whisper puts around them. "10 mm" is a length.
FILLERS = re.compile(
    r"(?:,\s*)?(?<![\w'])(?:u+m+|u+h+m*|e+r+m+|hm+|m{3,}|(?<!\d )mm)(?![\w'-]|\s+huh),?\s*",
    re.IGNORECASE,
)


def plain(text: str) -> str:
    """A request with nothing around it: "Hey, can you open Notepad for me, please?" is
    "open notepad"."""
    words = normalize(polite_start(strip_wake_word(text)))
    return _POLITE_END.sub("", words) or words


def bare(text: str) -> str:
    """`plain`, but with its capital letters and the marks inside it, for what is typed or looked
    for as you said it."""
    words = polite_start(strip_wake_word(" ".join(text.replace(chr(0x2019), "'").split())))
    while (less := _POLITE_END.sub("", words.rstrip(" ,.!?"))) != words:
        words = less
    return words


def is_stop_command(text: str) -> bool:
    words = normalize(strip_wake_word(text)).removesuffix(" please").removeprefix("please ")
    return words in _STOP or words.removeprefix("jarvis ") in _STOP


def parse_yes(text: str) -> bool:
    """True only for a clear affirmative. Silence, "no", or anything unclear is False."""
    words = normalize(strip_wake_word(text))
    return words in _YES or words.removesuffix(" please") in _YES


def clean_transcript(text: str) -> str:
    """Drop Whisper's typical silence hallucinations and a leading wake word."""
    text = " ".join(text.split())
    if normalize(text) in _HALLUCINATIONS:
        return ""
    return strip_wake_word(text)


def clean_dictation(text: str) -> str:
    """Dictated text keeps everything except the one word Whisper invents for near silence."""
    text = " ".join(text.split())
    return "" if normalize(text) == "you" else text
