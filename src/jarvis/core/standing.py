"""What you told Jarvis to do from now on: "use Chrome for web pages", "by editor I mean Visual
Studio Code", "when I say work time, open Notepad" (ADR-150).

They are memories, so "what do you remember" lists them and "forget ..." removes them. The model
always saw memories, but the rules that answer without a model did not, so "open YouTube" opened
the default browser whatever you had asked for. This reads the few kinds that a rule can follow.

A standing instruction only fills in what you did not say. It never skips a question: whatever it
leads to passes the policy gate like any other call.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from jarvis.core.fast_path import exact_call
from jarvis.voice.addressee import is_request
from jarvis.voice.phrases import is_stop_command, parse_yes, plain

STANDING = "standing"  # the kind of memory

_BROWSER = r"(?P<x>(?:google )?chrome|brave|(?:microsoft )?edge|firefox|opera(?: gx)?|vivaldi|arc)"
_PAGES = (
    r"(?:(?:all |my |the |any )?(?:web ?pages?|web ?sites?|sites|links?|pages|browsing|web|"
    r"internet)|everything (?:on the web|online))"
)
_ALWAYS = r"(?P<always>(?:from now on|always|by default|in (?:the )?future|whenever you can),? )?"
_MUSIC = r"(?P<x>spotify|youtube)"
_WORD = r"(?:the )?(?P<w>[\w' -]{2,30}?)"
# (kind, shape, whether it can mean only this, so that "always" is not needed)
_SHAPES = (
    ("browser", rf"use {_BROWSER}(?: browser)? (?:for|to open) {_PAGES}", True),
    ("browser", rf"(?:open|show)(?: me)? {_PAGES} (?:in|with|on|using) {_BROWSER}", False),
    ("music", rf"use {_MUSIC} (?:for|to play) (?:my |all |the )?(?:music|songs?)", True),
    ("music", rf"play (?:my |all |the )?(?:music|songs?) (?:on|in|with|from) {_MUSIC}", False),
    ("city", r"(?:my|the) (?:home )?(?:city|town) is (?P<x>[\w .'-]{2,40}?)", True),
    ("word", rf"(?:by|when i say|if i say) {_WORD},? i mean (?P<x>.+?)", True),
    ("phrase", r"(?:when|whenever|if) i say (?P<w>[^,]{2,40}?), (?P<x>.+?)", True),
)
# Speech to text often leaves the comma out: "when I say work time open Notepad".
_NO_COMMA = re.compile(r"^(?:from now on,? )?(?:when|whenever|if) i say (?P<all>[^,]+)$", re.I)
_END = r"(?P<end>,? (?:from now on|by default|always))?"
_KINDS = tuple(
    (slot, re.compile(rf"^{_ALWAYS}{shape}{_END}$", re.I), alone) for slot, shape, alone in _SHAPES
)
_FORGET = re.compile(
    r"^(?:forget|remove|delete) (?:about )?(?:what (?P<a>.+?) means|(?:when|whenever|if) i say "
    r"(?P<b>.+?)|(?P<c>.+?))$"
)
OWN_MEANING = "Stop, yes, no, and my own commands keep their meaning. Pick other words for it."


@dataclass(frozen=True)
class Rule:
    slot: str  # "browser", "music", "city", "word editor", "phrase work time"
    value: str
    text: str
    taken: bool = False  # the words mean something already, and that must not change


def rule(said: str, *, kept: bool = False) -> Rule | None:
    """The standing instruction in a sentence, or None. `kept`: it was saved as one, so "open links
    in Chrome" needs no "always" any more."""
    text = " ".join(said.split()).strip(" .!")
    for slot, shape, alone in _KINDS:
        match = shape.match(text)
        if match is None or not (alone or kept or match["always"] or match["end"]):
            continue
        value = match["x"].strip(" ,")
        if slot not in ("word", "phrase"):
            return Rule(slot, value, text)
        words = plain(match["w"])
        if slot == "phrase" and not is_request(value):
            continue  # "when I say no, he gets angry"
        return Rule(f"{slot} {words}", value, text, taken=_means_something(words))
    run_on = _NO_COMMA.match(text)
    said_words = run_on["all"].split() if run_on else []
    for cut in range(1, min(len(said_words) - 1, 6)):  # the request starts at the first that fits
        value = " ".join(said_words[cut:])
        if is_request(value):
            words = plain(" ".join(said_words[:cut]))
            return Rule(f"phrase {words}", value, text, taken=_means_something(words))
    return None


def _means_something(words: str) -> bool:
    return (
        not words
        or is_stop_command(words)
        or parse_yes(words)
        or words in ("no", "nope", "jarvis", "it", "this", "that")
        or exact_call(words) is not None
    )


class Standing:
    """The instructions in force. `facts` come newest first, and the newest of a kind counts."""

    def __init__(self, facts: Iterable[str] = ()) -> None:
        self._rules: dict[str, str] = {}
        self._said: dict[str, str] = {}
        for fact in facts:
            found = rule(fact, kept=True)
            if found is not None and not found.taken:
                self._rules.setdefault(found.slot, found.value)
                self._said.setdefault(found.slot, fact)

    @property
    def browser(self) -> str:
        return self._rules.get("browser", "")

    @property
    def music(self) -> str:
        return self._rules.get("music", "").casefold()

    @property
    def city(self) -> str:
        return self._rules.get("city", "")

    def phrase(self, said: str) -> str | None:
        """What to do for words of yours: "work time"."""
        return self._rules.get(f"phrase {plain(said)}")

    def to_forget(self, said: str) -> str | None:
        """The instruction that "forget work time" is about, as you gave it."""
        match = _FORGET.match(plain(said))
        if match is None:
            return None
        words = match["a"] or match["b"] or match["c"]
        slots = ("city",) if words == "my city" else (f"phrase {words}", f"word {words}")
        return next((self._said[slot] for slot in slots if slot in self._said), None)

    def in_your_words(self, said: str) -> str:
        """The sentence with each word of yours replaced by what you mean by it."""
        for slot, value in self._rules.items():
            kind, _, word = slot.partition(" ")
            if kind == "word":
                said = re.sub(
                    rf"(?<!\w)(?:(?:the|my) )?{re.escape(word)}(?!\w)",
                    value.replace("\\", r"\\"),
                    said,
                    flags=re.I,
                )
        return said
