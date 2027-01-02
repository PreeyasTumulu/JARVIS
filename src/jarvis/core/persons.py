"""Who "I" is. What you ask Jarvis to remember comes back in the model's prompt, where "I prefer
tea" would be about Jarvis. So it is kept as "The user prefers tea", and said to you as "You prefer
tea" (ADR-193)."""

from __future__ import annotations

import re

# As they stand after "the user" too: helpers, and the past.
_SAME = frozenset(
    [
        "can",
        "can't",
        "cannot",
        "could",
        "couldn't",
        "will",
        "won't",
        "would",
        "wouldn't",
        "should",
        "shouldn't",
        "must",
        "mustn't",
        "might",
        "may",
        "had",
        "hadn't",
        "did",
        "didn't",
        "went",
        "got",
        "put",
        "left",
        "bought",
        "met",
        "said",
        "told",
        "gave",
        "took",
        "made",
        "came",
        "kept",
        "lost",
        "found",
        "saw",
        "thought",
        "knew",
        "began",
        "wrote",
        "paid",
        "sent",
        "spent",
        "sold",
        "won",
        "ate",
        "drank",
        "drove",
        "flew",
        "grew",
        "ran",
        "sat",
        "slept",
        "spoke",
        "stood",
        "swam",
        "wore",
        "broke",
        "chose",
        "forgot",
        "hid",
        "rode",
        "sang",
        "set",
        "cut",
        "hit",
        "let",
        "quit",
        "read",
        "was",
        "wasn't",
        "agreed",
    ]
)
_THIRD = {
    "am": "is", "are": "is", "have": "has", "haven't": "hasn't", "do": "does", "don't": "doesn't",
    "go": "goes", "aren't": "isn't",
}  # fmt: skip
_YOURS = {
    "is": "are", "has": "have", "hasn't": "haven't", "does": "do", "doesn't": "don't",
    "goes": "go", "was": "were", "wasn't": "weren't", "isn't": "aren't",
}  # fmt: skip
_ADVERB = r"(?:always|usually|often|really|never|also|just|only|still|sometimes|normally|mostly|"
_ADVERB += r"actually|currently|now|already)"
_I = re.compile(
    rf"\bi(?P<short>'m|'ve|'ll|'d)?\b(?: (?P<adverb>{_ADVERB}))?(?: (?P<verb>[\w']+))?", re.I
)
_SHORT = {"'m": "is", "'ve": "has", "'ll": "will", "'d": "would"}
_LATER = {"'m": "are", "'ve": "have", "'ll": "will", "'d": "would", "am": "are", "was": "were",
          "wasn't": "weren't"}  # fmt: skip
_FIRST = {"my": "the user's", "our": "the user's", "mine": "the user's", "me": "the user",
          "myself": "the user"}  # fmt: skip
_AFTER = {"my": "their", "our": "their", "mine": "theirs", "me": "them", "us": "them",
          "myself": "themselves", "we": "they"}  # fmt: skip


def third(verb: str) -> str:
    """ "prefer" as in "the user prefers"."""
    word = verb.casefold()
    if word in _SAME or re.search(r"[^e]ed$", word):
        return word
    if word in _THIRD:
        return _THIRD[word]
    if re.search(r"(?:s|x|z|ch|sh|o)$", word):
        return f"{word}es"
    return f"{word[:-1]}ies" if re.search(r"[^aeiou]y$", word) else f"{word}s"


def _yours(verb: str) -> str:
    """ "prefers" as in "you prefer"."""
    if verb in _YOURS:
        return _YOURS[verb]
    if verb in _SAME or not re.search(r"[^s]s$", verb):
        return verb
    if re.search(r"[^aeiou]ies$", verb) and verb not in ("lies", "dies", "ties"):
        return f"{verb[:-3]}y"
    return verb[:-2] if re.search(r"(?:x|z|ch|sh|ss|o)es$", verb) else verb[:-1]


def about_user(fact: str) -> str:
    """ "I park my car on level 3" as "The user parks their car on level 3". A fact that is not
    about you stays as it is."""
    told = subject = False  # whether you were named, and as the one who does it ("I")

    def who(match: re.Match[str]) -> str:
        nonlocal told, subject
        short, adverb, verb = match["short"], match["adverb"], match["verb"] or ""
        lead = f"{adverb} " if adverb else ""
        if subject:
            word = _LATER.get((short or verb).casefold(), "")
            left = f"{lead}{verb}" if short or not word else lead
            return " ".join(f"they {word} {left}".split())
        told = subject = True
        if short:  # "I'm always late"
            return f"the user {_SHORT[short.casefold()]} {lead}{verb}".rstrip()
        return f"the user {lead}{third(verb)}" if verb else "the user"

    def word(match: re.Match[str]) -> str:
        nonlocal told
        said = match[0].casefold()
        if subject:
            return _AFTER[said]
        told = told or said in _FIRST
        return _FIRST.get(said, match[0])  # "we" may be anybody

    parts = re.compile(rf"{_I.pattern}|\b(?:my|our|mine|me|us|myself|we)\b", re.I)
    found = parts.sub(
        lambda m: who(m) if re.match(r"i\b", m[0], re.I) else word(m), fact.replace("\u2019", "'")
    )
    return f"{found[:1].upper()}{found[1:]}" if told else fact


def to_you(text: str) -> str:
    """ "The user prefers tea" as "You prefer tea", for saying it to you."""
    subject = re.match(r"the user (?!and\b|or\b)", text, re.I)
    found = re.sub(
        rf"\bthe user (?:(?P<adverb>{_ADVERB}) )?(?P<verb>[\w']+)",
        lambda m: f"you {m['adverb'] + ' ' if m['adverb'] else ''}{_yours(m['verb'])}",
        text,
        flags=re.I,
    )
    found = re.sub(r"\bthe user's\b", "your", found, flags=re.I)
    found = re.sub(r"\bthe user\b", "you", found, flags=re.I)
    if subject:  # "their" is yours there; after "the user's sister" it may be somebody else's
        for theirs, yours in (
            ("their", "your"), ("theirs", "yours"), ("them", "you"), ("themselves", "yourself"),
            ("they", "you"),
        ):  # fmt: skip
            found = re.sub(rf"\b{theirs}\b", yours, found)
    return f"{found[:1].upper()}{found[1:]}"
