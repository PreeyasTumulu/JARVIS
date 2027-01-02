"""How alike two names sound (ADR-169).

"Lakshmi", "Laxmi", and "Luxme" are one name spelled three ways, and comparing letters keeps them
apart. Here a name becomes the sounds it is made of, with what Indian names share when they are
written in Latin letters: th, t, and d; v and w; sh and s; ee and i; and an h that comes and goes.
English codes such as Soundex and Metaphone were made for English surnames and lose these.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from functools import lru_cache

from rapidfuzz import fuzz

_RULES = [
    (re.compile(shape), sound)
    for shape, sound in (
        (r"x", "ks"),
        (r"ksh|ksm(?=i)", "ks"),
        (r"tch|chh|ch", "c"),
        (r"sch|sh|zh", "s"),
        (r"ph", "f"),
        (r"th|dh|tt|dd|d", "t"),
        (r"bh", "b"),
        (r"gh", "g"),
        (r"kh|ck|q", "k"),
        (r"c(?=[eiy])", "s"),
        (r"jh|z", "j"),
        (r"w", "v"),
        (r"gn|ny", "n"),
        (r"ee|ea|ie|iy|yi|y", "i"),
        (r"oo|uu", "u"),
        (r"aa|ah", "a"),
        (r"ai|ei", "e"),
        (r"au|ow|aw|ou|ov(?=[^aeiou])", "o"),
        (r"h", ""),
        (r"(.)\1+", r"\1"),
    )
]
_VOWELS = re.compile(r"[aeiou]")
_LETTERS = {  # Unicode's names for them, and how they are written in a name
    "aa": "a", "ii": "i", "uu": "u", "ee": "e", "oo": "o", "vocalic": "ri", "ssa": "sha",
    "tta": "ta", "ttha": "tha", "dda": "da", "ddha": "dha", "nna": "na", "ca": "cha",
}  # fmt: skip


@lru_cache(maxsize=4096)
def latin(name: str) -> str:
    """A name in Latin letters: a Hindi or Telugu one by the names Unicode gives its letters, which
    is close enough to compare and to say."""
    out: list[str] = []
    for ch in unicodedata.normalize("NFKC", name):
        if ch.isascii():
            out.append(ch)
            continue
        script, _, rest = unicodedata.name(ch, "").partition(" ")
        if rest.startswith("LETTER ") and script != "LATIN":
            letter = rest.split()[1].casefold()
            out.append(_LETTERS.get(letter, letter))
        elif rest.startswith("VOWEL SIGN "):  # instead of the "a" that every consonant has
            if out and out[-1].endswith("a"):
                out[-1] = out[-1][:-1]
            sign = rest.split()[2].casefold()
            out.append(_LETTERS.get(sign, sign))
        elif rest == "SIGN VIRAMA":
            if out and out[-1].endswith("a"):
                out[-1] = out[-1][:-1]
        elif rest == "SIGN ANUSVARA":
            out.append("n")
        else:
            out.append(unicodedata.normalize("NFKD", ch).encode("ascii", "ignore").decode() or " ")
    written = " ".join("".join(out).split())
    return written if name.isascii() or not written.islower() else written.title()


@lru_cache(maxsize=8192)
def sound(name: str) -> str:
    """What a name sounds like, for comparing: "Laxmi" and "Lakshmi" are both "laksmi"."""
    flat = re.sub(r"[^a-z ]", "", latin(name).casefold().replace("-", " "))
    for shape, plain in _RULES:
        flat = shape.sub(plain, flat)
    return " ".join(flat.split())


def nearness(heard: str, name: str) -> float:
    """0 to 100, for the whole of both."""
    a, b = sound(heard).replace(" ", ""), sound(name).replace(" ", "")
    if not a or not b:
        return 0.0
    # Vowels are what an accent changes most, so the consonants count once more by themselves.
    bones = fuzz.ratio(_VOWELS.sub("", a), _VOWELS.sub("", b))
    letters = fuzz.ratio(heard.casefold(), latin(name).casefold())
    return 0.55 * fuzz.ratio(a, b) + 0.30 * bones + 0.15 * letters


def alike(heard: str, name: str) -> float:
    """0 to 100. "Ravi" is also right for "Ravi Kumar", a little less than for "Ravi"."""
    score = nearness(heard, name)
    first, _, more = latin(name).partition(" ")
    if more and " " not in heard.strip():
        score = max(score, nearness(heard, first) - 1)
    return score


def same_start(heard: str, name: str) -> bool:
    """Whether both begin with the same sound. The start of a name is what an accent leaves alone:
    "Yashwin" is nearer to "Ashwini" by its letters than to "Yashwanth", and is not Ashwini."""
    return sound(heard)[:1] == sound(name)[:1]


def ranked(heard: Iterable[str], names: Iterable[str]) -> list[tuple[float, str]]:
    """The names, nearest first, by the best of the ways the words were heard."""
    ways = [way for way in heard if way.strip()]
    scored = [(max((alike(way, name) for way in ways), default=0.0), name) for name in names]
    return sorted(scored, key=lambda pair: -pair[0])
