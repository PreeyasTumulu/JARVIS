"""Find the item a spoken or typed name refers to: an exact name first, else a clear fuzzy best.

Tabs and videos have long titles, and people say a few words of one, or its place in the row."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from typing import TypeVar

from rapidfuzz import fuzz

T = TypeVar("T")

MATCH_SCORE = 80
TIE_POINTS = 3
_FILLER = re.compile(
    r"\b(the|a|an|button|menu item|menu|tab|link|option|checkbox|check box|field|box)\b"
)
_SHORTCUT = re.compile(r"\s*\((?:ctrl|alt|shift)[^)]*\)\s*$", re.IGNORECASE)


def clean(name: str) -> str:
    """Lowercase, without filler words ("the Save button") or shortcut hints ("Bold (Ctrl+B)")."""
    return " ".join(_FILLER.sub(" ", _SHORTCUT.sub("", name).casefold()).split())


def pick(
    wanted: str,
    items: Sequence[T],
    name: Callable[[T], str],
    *,
    score: float = MATCH_SCORE,
) -> tuple[T | None, T | None]:
    """(best, rival). best is None when nothing is close; a rival means the name is unclear."""
    pool = [item for item in items if name(item)]
    plain = wanted.casefold().strip()
    target = clean(wanted) or plain
    exact = [item for item in pool if name(item).casefold().strip() == plain]
    exact = exact or [item for item in pool if clean(name(item)) == target]
    if exact:
        return exact[0], None
    scored = sorted(
        ((fuzz.WRatio(target, clean(name(item))), item) for item in pool),
        key=lambda pair: -pair[0],
    )
    if not scored or scored[0][0] < score:
        return None, None
    best_score, best = scored[0]
    for other_score, other in scored[1:]:
        if best_score - other_score > TIE_POINTS:
            break
        if clean(name(other)) != clean(name(best)):
            return best, other
    return best, None


_ORDINALS = ["first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth"]
_ORDINALS += ["ninth", "tenth"]
_CARDINALS = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]
_PLACE = re.compile(r"^(?:the )?(?:number )?(?P<n>\d{1,2})(?:st|nd|rd|th)?$")


def spoken_position(text: str) -> int | None:
    """ "first", "2nd", "number three", or "4" as 1, 2, 3, 4, and "last" as -1."""
    words = " ".join(text.casefold().split()).removeprefix("the ").removeprefix("number ")
    if words in ("last", "bottom"):
        return -1
    if words == "top":
        return 1
    for names in (_ORDINALS, _CARDINALS):
        if words in names:
            return names.index(words) + 1
    match = _PLACE.match(words)
    return int(match["n"]) or None if match else None


def _bare(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text.replace("'", "").casefold()).split())


def containing(
    wanted: str, items: Sequence[T], name: Callable[[T], str], *, score: float = MATCH_SCORE
) -> list[T]:
    """The items whose name has all of these words, in their order; else the one that is clearly
    close. Speech writes "lo fi" for "lofi", so the letters without their spaces count too."""
    target = _bare(clean(wanted)) or _bare(wanted)
    if not target:
        return []
    words = set(target.split())
    found = [item for item in items if words <= set(_bare(name(item)).split())]
    joined = target.replace(" ", "")
    if not found and len(joined) >= 4:
        found = [item for item in items if joined in _bare(name(item)).replace(" ", "")]
    if found:
        return found
    close = pick(wanted, items, name, score=score)
    return [close[0]] if close[0] is not None and close[1] is None else []
