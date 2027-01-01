"""Hindi commands that were heard a little wrong: "y5 band karo" is "wifi band karo" (ADR-173).

The small speech model knows Hindi well and English words in it less well: "timer" comes as
"taaimal", "refresh" as "liph vesh". Two things are tried, both by sound (core/sounds.py). A word
that is no Hindi may be one of the English words that commands are made of. And the whole sentence
may be nearly one of the usual ones, which have no words of your own in them, so there is nothing
to get wrong but the command itself. It has to be clearly nearer to one than to any other.
"""

from __future__ import annotations

import re
from functools import lru_cache

from jarvis.core.hindi_letters import roman
from jarvis.core.hinglish import english, only_hindi
from jarvis.core.sounds import nearness, sound

# As people type them. Each has to be a command by itself in core/hinglish.py (a test checks it).
USUAL = tuple(
    sentence.strip()
    for line in """
    awaaz badhao | awaaz thodi badhao | awaaz kam karo | awaaz thodi kam karo | awaaz band karo
    volume badhao | volume kam karo | volume full karo | thoda aur zor se | thoda kam karo
    brightness badhao | brightness kam karo | screen ki brightness badhao | screen ki brightness kam karo
    gaana bajao | gaana chalao | koi gaana chala do | gaana roko | gaana band karo | gaane ko rok do
    gaana badal do | rehne do | awaaz thodi aur badha do | awaaz thodi aur kam karo | volume thoda badhao
    agla gaana | agla gaana chalao | agla gaana bajao | pichla gaana | pichla gaana chalao | pichla gaana bajao
    video roko | video chalao | agla video | agla video chalao | pichla video | pichla video chalao
    pehla video chalao | doosra video chalao | teesra video chalao | pehla wala kholo | doosra wala kholo
    time kya hua hai | kitne baje hain | aaj kaun sa din hai | battery kitni hai
    laptop ki battery kitni bachi hai | aaj mausam kaisa hai | kal mausam kaisa rahega
    kya aaj baarish hogi | kya kal baarish hogi | aaj meri kitni meeting hain | kal meri kitni meeting hain
    screenshot lo | ek screenshot lo | ek screenshot le lo
    naya tab kholo | tab band karo | yeh tab band karo | agle tab par jao | pichle tab par jao
    neeche scroll karo | upar scroll karo | neeche jao | upar jao | wapas jao | page refresh karo
    timer band karo | laptop lock karo | screen lock karo | laptop band karo | laptop restart karo | computer restart karo
    mera email dikhao | mere email padho | mere notification padho | mere notification dikhao
    meri agli meeting kab hai | aaj mera schedule kya hai | kal mera schedule kya hai
    dark mode lagao | dark mode band karo | light mode lagao
    wifi band karo | wifi chalu karo | bluetooth band karo | bluetooth chalu karo
    wifi ki settings kholo | bluetooth ki settings kholo | sound ki settings kholo
    mera downloads folder kholo | mera phone kahan hai | ek joke sunao | aaj ki news sunao
    sunna band karo | sunna shuru karo | phir se karo | wapas karo | tum kaise ho | shukriya
    """.strip().splitlines()
    for sentence in line.split("|")
)
# Apps and sites that are opened and closed by name on most PCs. Yours are found later, by their
# sound too, when the rules look for what to open.
NAMES = (
    "WhatsApp", "YouTube", "Spotify", "Google", "Gmail", "Chrome", "Brave", "Notepad", "Calculator",
    "Paint", "Excel", "Word", "Settings", "Photos", "Claude",
)  # fmt: skip
# English words in Hindi commands, and how they sound in one. Heard wrong they mean nothing.
_LOANS = {
    "whatsapp": "vaatsap", "youtube": "yutyub", "spotify": "spotifai", "google": "gugal",
    "notepad": "notped", "calculator": "kelkuletar", "chrome": "krom", "settings": "setings",
    "timer": "taaimar", "reminder": "rimaaindar", "message": "mesej", "email": "imel",
    "laptop": "laiptop", "computer": "kampyutar",
    "notification": "notifikeshan", "schedule": "shedyul", "screenshot": "skrinshot",
    "bluetooth": "blututh", "brightness": "braitnes", "restart": "ristart", "refresh": "rifresh",
}  # fmt: skip
# Short words that come out the same wrong way in every sentence.
_ALWAYS = tuple(
    (re.compile(wrong), right)
    for wrong, right in (
        (r"\b(?:y ?(?:5|file|phi|fi)|vaai ?phaai|vaai ?fai)\b", "wifi"),
        (r"\b(?:lab|lack|lap|left) ?top\b", "laptop"),
        (r"\b(?:par|per) ?(?:send|sent|cent|senk)\b", "percent"),
        (r"\bbs (?=percent)", "bees "),
        (r"\btime ar\b", "timer"),
        (r"\b(light|dark) mod\b", r"\1 mode"),
        (r"\bbaal([aie])\b", r"wal\1"),
        (r"\b(ko|mujhe) bo do\b", r"\1 bol do"),
        (r"\bkh(?:olu|olun|oloon|olon|ulo|ulu|ula)\b(?=$| aur )", "kholo"),
    )
)
SHORTEST = 6  # sounds: "ruko" is near to too much
NEAR = 75.0  # of 100, when no rule knows what was heard (docs/benchmarks/hindi.md)
NEAR_ANYWAY = 83.0  # when one does, but with a word of its own: "open y5"
LOAN = 66.0
AHEAD = 4.0  # of everything that means something else
# "bhaat se par Ananya ko message bhejo": messages to a person go by WhatsApp, so whatever sounds a
# little like it is it.
_PLACE = re.compile(r"^(?P<place>\S+(?: \S+)?) (?=(?:par|pe) \S+(?: \S+)? ko (?:ek )?message\b)")
_A_LITTLE = 45.0
# "play y5": a rule fits, and what stands in it was never heard of.
_OWN_WORDS = re.compile(r"(?:open|close|play|what is|where is|who is) (?P<x>.+)")


def as_meant(text: str) -> str:
    """A Hindi sentence from the microphone, with what was heard wrong put right."""
    text = roman(text)
    for wrong, right in _ALWAYS:
        text = wrong.sub(right, text)
    place = _PLACE.match(text)
    if place and _sounds_like(place["place"], "whatsapp") >= _A_LITTLE:
        text = f"whatsapp {text[place.end() :]}"
    found = english(text, NAMES)
    if found and _certain(found):
        return text
    near, sentences = _usual(text)
    one_meaning = len({english(one, NAMES) for one in sentences}) == 1
    if near >= (NEAR_ANYWAY if found else NEAR) and one_meaning:
        return sentences[0]
    mended = _with_loans(text)
    again = english(mended, NAMES)
    return mended if again and (not found or _certain(again)) else text


def _certain(found: str) -> bool:
    """Whether the sentence says it all, or names something that Jarvis knows."""
    own = _OWN_WORDS.fullmatch(found)
    return own is None or own["x"].casefold() in {name.casefold() for name in NAMES}


def _usual(text: str) -> tuple[float, list[str]]:
    """(how near, the usual sentences that are about as near as the nearest), nearest first."""
    if len(sound(text).replace(" ", "")) < SHORTEST:
        return 0.0, []
    near = sorted(((nearness(text, one), one) for one in _all()), reverse=True)
    best = near[0][0]
    return best, [one for score, one in near if score > best - AHEAD]


@lru_cache(maxsize=1)
def _all() -> tuple[str, ...]:
    ways = ("kholo", "khol do", "band karo", "band kar do")
    return USUAL + tuple(f"{name.casefold()} {way}" for name in NAMES for way in ways)


def _sounds_like(said: str, loan: str) -> float:
    return max(nearness(said, loan), nearness(said, _LOANS[loan]))


def _with_loans(text: str) -> str:
    """English words put right, also one that was heard as two: "vaat se par" is "whatsapp par"."""
    words, out, at = text.split(), [], 0
    while at < len(words):
        count, right = _loan(words[at : at + 2])
        out.append(right or words[at])
        at += count
    return " ".join(out)


def _loan(heard: list[str]) -> tuple[int, str | None]:
    """(how many of these words it is, the English word)."""
    if only_hindi(heard[0]):
        return 1, None
    best: tuple[float, int, str | None] = (0.0, 1, None)
    for count in range(1, len(heard) + 1):
        said = "".join(heard[:count])
        ways = {name: _sounds_like(said, name) for name in _LOANS}
        first, second = sorted(ways, key=lambda name: -ways[name])[:2]
        if len(said) >= 4 and ways[first] >= LOAN and ways[first] - ways[second] >= AHEAD:
            best = max(best, (ways[first], count, first))
    return best[1], best[2]
