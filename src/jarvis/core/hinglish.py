"""Hindi and Hinglish commands in the English that Jarvis knows: "notepad kholo" is "open notepad",
"Karthik ko message karo ki main late aaunga" is "message Karthik saying main late aaunga" (ADR-173).

The rules are those of core/everyday.py: the whole sentence matches or nothing does, and what comes
out is only another way to say it. Every tool, question, and yes after that is the same as for
the English sentence. What no rule knows, but is Hindi, the local model puts into English.

Hindi has its verb at the end and people write it in many ways: "khol do", "kholdo", "kholna",
"khol dijiye". So the words are first brought to one form (`_Said`), and the shapes below are
written in that form, with the verbs in capitals.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

from jarvis.core.hindi_letters import in_hindi_letters, roman
from jarvis.core.sounds import ranked
from jarvis.llm.types import ChatModel, LLMError
from jarvis.voice.phrases import strip_wake_word

log = logging.getLogger(__name__)

# One way to write a word


def _key(word: str) -> str:
    word = re.sub(r"[^a-z0-9.:%]", "", word.casefold()).strip(".:")
    for wide, plain in (("aa", "a"), ("ee", "i"), ("oo", "u"), ("w", "v"), ("z", "j")):
        word = word.replace(wide, plain)
    return re.sub(r"([a-z])\1+", r"\1", word)


def _forms(stems: str, *, more: str = "") -> set[str]:
    """Every way to ask with a verb: "khol" is also kholo, kholna, kholiye, kholdo."""
    out = {_key(word) for word in more.split()}
    for stem in stems.split():
        middle = "" if stem[-1] in "aeiou" else "i"
        for end in ("", "o", "na", f"{middle}ye", f"{middle}yega", "ie", "do", "de", "dena", "ke"):
            out.add(_key(stem + end))
    return out


_VERBS: dict[str, set[str]] = {
    "KAR": _forms("kar", more="kijiye kijie kijiyega kro krdo krna krke kardijiye"),
    "KHOL": _forms("khol", more="khoo"),
    "CHALA": _forms("chala baja suna", more="chlao chalu"),
    "LAGA": _forms("laga"),
    "BADHA": _forms("badha barha bada", more="badhaa"),
    "GHATA": _forms("ghata"),
    "ROK": _forms("rok"),
    "DIKHA": _forms("dikha dikhla"),
    "PADH": _forms("padh parh pad"),
    "BHEJ": _forms("bhej"),
    "BOL": _forms("bol bata batla keh kah"),
    "DHUND": _forms("dhund dhundh dund khoj"),
    "LO": {_key(w) for w in ["lo", "lelo", "lena", "lijiye", "le", "lelena"]},
    "LIKH": _forms("likh"),
    "HATA": _forms("hata mita"),
    "JAO": {_key(w) for w in ["jao", "ja", "jaiye", "jana", "jaao", "chalo", "chaliye"]},
    "DILA": _forms("dila dilva"),
    "MILA": _forms("mila"),
    "RUK": _forms("ruk"),
    "DAAL": _forms("daal dal"),
}
_VERBS["CHALA"] -= {"chalu"}
_VERBS["PADH"] -= {"pad", "pade"}
_VERBS["BADHA"] -= {"bada", "bade"}  # "big"
_VERBS["DAAL"] -= {"dal"}

_WORDS: dict[str, str] = {
    _key(word): plain
    for plain, words in {
        "hai": "hai hain he hei h hay",
        "ko": "ko",
        "ka": "ka ke ki",
        "mein": "mein me men mai main",
        "pe": "pe par per pay",
        "se": "se",
        "kya": "kya kia",
        "mujhe": "mujhe mujhko muje",
        "my": "mera meri mere apna apni apne hamara hamari",
        "this": "yeh ye is ise isko isse",
        "band": "band bandh bund",
        "shuru": "shuru chalu start",
        "kam": "kam dheere dheema dhima halka dheemi slow",
        "zyada": "zyada jyada tez tej zor jor",
        "awaaz": "awaaz avaaz aawaz awaz volume sound",
        "roshni": "roshni brightness",
        "gaana": "gaana gana gaane gane music song songs sangeet",
        "video": "video videos",
        "naya": "naya nayi naye new",
        "agla": "agla agli agle next",
        "pichla": "pichla pichli pichle previous",
        "kitne": "kitne kitna kitni",
        "baje": "baje bajey",
        "samay": "samay time waqt",
        "minute": "minute minutes minat mint min",
        "second": "second seconds sec",
        "ghanta": "ghanta ghante ghanto hour hours",
        "baad": "baad baadh",
        "yaad": "yaad yad",
        "aaj": "aaj aj today",
        "kal": "kal tomorrow",
        "subah": "subah subha savere sawere morning",
        "dopahar": "dopahar dopeher dophar",
        "shaam": "shaam sham evening",
        "raat": "raat rat night",
        "mausam": "mausam mosam weather",
        "kaisa": "kaisa kaisi kaise kesa kese",
        "kaun": "kaun kon",
        "kahan": "kahan kaha kidhar",
        "kab": "kab",
        "neeche": "neeche niche",
        "upar": "upar oopar uper",
        "wapas": "wapas vapas vapis peeche piche",
        "aage": "aage age",
        "phir": "phir fir",
        "dobara": "dobara dubara dobaara",
        "wala": "wala wali wale vala",
        "sab": "sab sabhi",
        "aur": "aur",
        "nahi": "nahi nahin nai mat",
        "sakte": "sakte sakta sakti",
        "ho": "ho hoon hun hu",
        "meeting": "meeting meetings",
        "tab": "tab tabs",
        "chat": "chat chats baat",
        "message": "message messages msg mesej text",
        "call": "call phone fone ring",
        "off": "off",
        "on": "on",
        "din": "din tareekh tarikh date day",
        "saade": "saade saadhe sadhe sade",
        "sawa": "sawa sava",
        "paune": "paune pone",
        "aadha": "aadha aadhe aadhi adha half",
        "thoda": "thoda thodi thode thora zara",
        "bas": "bas bus",
        "chup": "chup",
        "koi": "koi kuch kuchh",
        "ek": "ek",
    }.items()
    for word in words.split()
}

_NUMBERS = {
    _key(word): value
    for value, words in {
        0.5: "aadha aadhe aadhi", 1: "ek", 1.5: "dedh dedhh derh", 2: "do", 2.5: "dhai dhaai adhai", 3: "teen tin",
        4: "chaar char", 5: "paanch panch", 6: "chhe chhah che chah cheh", 7: "saat sat", 8: "aath ath",
        9: "nau no", 10: "das dus", 11: "gyarah gyara", 12: "barah bara baarah", 13: "terah tera",
        14: "chaudah chauda", 15: "pandrah pandra", 16: "solah sola", 17: "satrah satra",
        18: "atharah athara attharah", 19: "unnis unees", 20: "bees bis", 21: "ikkis", 22: "baais bais",
        23: "teis teyis", 24: "chaubis", 25: "pachchis pachis pachees", 26: "chhabbis", 27: "sattais",
        28: "atthais", 29: "untis", 30: "tees tis", 35: "paintis", 40: "chalis chaalis", 45: "paintalis",
        50: "pachaas pachas", 55: "pachpan", 60: "saath sath", 65: "painsath", 70: "sattar", 75: "pachhattar",
        80: "assi", 85: "pachasi", 90: "nabbe", 95: "pachanve", 100: "sau",
    }.items()
    for word in words.split()
}  # fmt: skip
_ENGLISH_NUMBERS = dict(
    zip(
        [
            "one",
            "two",
            "three",
            "four",
            "five",
            "six",
            "seven",
            "eight",
            "nine",
            "ten",
            "eleven",
            "twelve",
            "fifteen",
            "twenty",
            "thirty",
            "forty",
            "fifty",
            "sixty",
            "seventy",
            "eighty",
            "ninety",
            "hundred",
        ],
        (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 15, 20, 30, 40, 50, 60, 70, 80, 90, 100),
        strict=True,
    )
)
_ORDINALS = {
    _key(word): english
    for english, words in {
        "first": "pehla pehli pehle pahla pahli first",
        "second": "doosra doosri dusra dusri dusre second",
        "third": "teesra teesri tisra tisri third",
        "fourth": "chautha chauthi fourth",
        "fifth": "paanchva paanchvi panchva fifth",
        "last": "aakhri akhri last",
    }.items()
    for word in words.split()
}
# What a thing is called in English, inside "open ..." and the like.
_THINGS = {
    "awaaz": "volume", "roshni": "brightness", "gaana": "song", "my": "my", "this": "this", "naya": "new",
    "agla": "next", "pichla": "previous", "sab": "everything",
} | {_key(hindi): english for hindi, english in {
    "khidki": "window", "tasveer": "photo", "kagaz": "file", "darwaza": "door", "suchna": "notifications",
}.items()}  # fmt: skip

_START = {
    "arre",
    "are",
    "arey",
    "accha",
    "acha",
    "achha",
    "suno",
    "bhai",
    "yaar",
    "zara",
    "jara",
    "please",
}
_START |= {
    "plz",
    "kripya",
    "abhi",
    "to",
    "toh",
    "ok",
    "okay",
    "hey",
    "jarvis",
    "ab",
    "jaldi",
    "haan",
}
_START = {_key(word) for word in _START}
_END = {
    _key(w)
    for w in [
        "na",
        "please",
        "plz",
        "jaldi",
        "abhi",
        "yaar",
        "bhai",
        "zara",
        "jara",
        "ji",
        "to",
        "toh",
        "hi",
        "jarvis",
        "se",
    ]
}
_HELPS = {
    _key(w)
    for w in [
        "do",
        "de",
        "dena",
        "dijiye",
        "dijie",
        "dijiyega",
        "dedo",
        "ke",
        "kar",
        "lo",
        "le",
        "lena",
        "lijiye",
        "jao",
    ]
}
_HELPS |= {
    _key(w) for w in ["sakte", "sakta", "sakti", "ho", "hai", "hain", "hoge", "denge", "doge"]
}


@dataclass(frozen=True)
class _Said:
    """A sentence as words in one form each, and what was really said for each of them."""

    plain: tuple[str, ...]
    words: tuple[str, ...]

    @property
    def text(self) -> str:
        return " ".join(self.plain)

    def part(self, match: re.Match[str], group: str) -> _Said:
        start, end = match.span(group)
        if start < 0:
            return _Said((), ())
        first = self.text[:start].count(" ")
        count = len(self.text[start:end].split())
        return _Said(self.plain[first : first + count], self.words[first : first + count])

    @property
    def raw(self) -> str:
        return " ".join(self.words)


def _verb(key: str) -> str | None:
    return next((name for name, forms in _VERBS.items() if key in forms), None)


def _read(text: str) -> _Said:
    words = roman(text).split()
    keys = [_key(word) for word in words]
    while keys and (keys[0] in _START or not keys[0]):
        del keys[0], words[0]
    if len(keys) > 3 and keys[0] == "kya" and keys[1] in ("tum", "ap", "tu"):  # "kya tum ... ho?"
        del keys[:2], words[:2]
    if len(keys) > 3 and keys[:2] == ["mere", "liye"]:
        del keys[:2], words[:2]
    plain: list[str] = []
    said: list[str] = []
    for at, (key, word) in enumerate(zip(keys, words, strict=True)):
        if not key:
            continue
        if plain and plain[-1].isupper() and key in _HELPS:
            said[-1] += f" {word}"  # "khol do", "khol sakte ho"
            continue
        verb = _verb(key)
        if key in ("lo", "do", "sun", "bol") and at == 0:
            verb = None
        if key == "ki" and plain and (plain[-1].isupper() or plain[-1].startswith("rakh")):
            plain.append("that")  # "bolo ki ..."; in "Ravi ki chat" it is "of"
            said.append(word)
            continue
        if word.casefold().startswith("sunn"):  # "sunna" is listening, "suna do" is playing
            verb = "sunna"
        plain.append(verb or _WORDS.get(key) or re.sub(r"[^\w.:%']", "", word.casefold()) or key)
        said.append(word.strip(",.!?"))
    while len(plain) > 1 and _key(plain[-1]) in _END:
        plain.pop()
        said.pop()
    return _Said(tuple(plain), tuple(said))


# Slots


def _number(said: _Said) -> float | None:
    if len(said.plain) != 1:
        return None
    word = _key(said.words[0])
    if re.fullmatch(r"\d{1,4}(\.\d+)?", word):
        return float(word)
    value = _NUMBERS.get(word, _ENGLISH_NUMBERS.get(said.words[0].casefold()))
    return None if value is None else float(value)


def _digits(value: float) -> str:
    return f"{value:g}"


_LITTLE = {"hai", "ko", "ka", "ki", "mein", "pe", "se", "kya", "mujhe", "that", "aur", "nahi", "ho"}


def _thing(said: _Said, known: Sequence[str]) -> str | None:
    """What is to be opened or closed. None when there is more Hindi in it than a name has."""
    plain, words = list(said.plain), list(said.words)
    while plain and plain[-1] in ("wala", "ko"):
        plain.pop(), words.pop()
    if len(plain) > 1 and plain[0] == "ek":  # "ek naya document"
        del plain[0], words[0]
    if not plain or any(word in _LITTLE or word.isupper() for word in plain):
        return None
    if len(plain) > 4:
        return None
    out = [
        _ORDINALS.get(p) or _THINGS.get(p) or w
        for p, w in zip(plain, words, strict=True)
        if p != "wala"
    ]
    if plain[0] == "my" or len(plain) > 2 or not known:
        return " ".join(out)
    name = " ".join(out)
    if any(name.casefold() == one.casefold() for one in known):
        return name
    # "notpaid" for "Notepad": a name of an app in Hindi letters, found by its sound.
    best = ranked([name], known)[:2]
    if best and best[0][0] >= 84 and (len(best) == 1 or best[0][0] - best[1][0] >= 4):
        return best[0][1]
    return name


_CLOCK = (
    r"(?:(?P<day>kal|aaj) )?(?:(?P<part>subah|dopahar|shaam|raat) )?(?:ko |ka |mein )?"
    r"(?:(?P<bit>saade|sawa|paune) )?(?P<hour>[\w.:]+)(?: (?P<min>\w+))? baje(?: (?:ko|ka|ki|pe))?"
)


def _clock(said: _Said, match: re.Match[str]) -> str | None:
    """ "kal shaam saade paanch baje" is "tomorrow at 5:30 pm"."""
    given = said.part(match, "hour")
    minutes = 0
    if ":" in given.raw:
        whole, _, rest = given.raw.partition(":")
        if not (whole.isdigit() and rest.isdigit()):
            return None
        hour, minutes = int(whole), int(rest)
    else:
        value = _number(given)
        if value is None:
            return None
        hour, minutes = int(value), round(value % 1 * 60)  # "dedh baje" is half past one
        late = _number(said.part(match, "min")) if match["min"] else None
        if match["min"] and late is None:
            return None
        minutes += int(late or 0)
    if match["bit"]:
        minutes = {"saade": 30, "sawa": 15, "paune": 45}[match["bit"]]
        hour -= match["bit"] == "paune"
    if not (0 <= hour <= 23 and 0 <= minutes < 60):
        return None
    half = ""
    if match["part"] and 1 <= hour <= 12:
        night = match["part"] == "raat" and (hour == 12 or hour <= 4)
        half = " am" if match["part"] == "subah" or night else " pm"
    at = f"at {hour}:{minutes:02}{half}" if minutes else f"at {hour}{half}"
    return f"tomorrow {at}" if match["day"] == "kal" else at


def _span(said: _Said, match: re.Match[str]) -> str | None:
    """ "paanch minute" is "5 minutes", "aadhe ghante" "30 minutes"."""
    value = _number(said.part(match, "n"))
    if not value:
        return None
    unit = match["unit"]
    if unit == "ghanta" and value % 1:
        value, unit = value * 60, "minute"
    name = {"minute": "minute", "second": "second", "ghanta": "hour"}[unit]
    return f"{_digits(value)} {name}" + ("s" if value != 1 else "")


_SPAN = r"(?P<n>[\w.]+) (?P<unit>minute|second|ghanta)"

# Shapes: the whole sentence, and what it is in English. None: this one does not fit after all.

_Make = Callable[["_Said", re.Match[str], Sequence[str]], "str | None"]
_SHAPES: list[tuple[re.Pattern[str], _Make]] = []


def _shape(*patterns: str) -> Callable[[_Make], _Make]:
    def keep(make: _Make) -> _Make:
        _SHAPES.extend((re.compile(rf"^(?:{pattern})$"), make) for pattern in patterns)
        return make

    return keep


def _always(english: str, *patterns: str) -> None:
    _shape(*patterns)(lambda said, match, known: english)


_BAND = r"(?:(?:band|off|close) KAR|band|close|HATA)"
_ON = r"(?:(?:shuru|on|open) KAR|KHOL)"
_PLAY = r"(?:CHALA|LAGA|(?:play|shuru) KAR|play)"
_ROK = r"(?:ROK|(?:pause|stop|band) KAR|pause|stop)"
_UP = r"(?:BADHA|zyada KAR|zyada|up KAR|upar KAR)"
_DOWN = r"(?:GHATA|kam KAR|kam|down KAR|neeche KAR)"
_SHOW = r"(?:DIKHA|PADH|BOL|check KAR|KHOL|CHALA|(?:DIKHA|PADH) KAR)"
_ON_SITE = r"(?P<site>[\w .]+?) (?:pe|mein)"

_always("stop", r"RUK|bas(?: KAR)?|chup(?: KAR| raho| ho JAO| ho| JAO)?|cancel KAR|"
        r"band KAR|(?:rehne|rahne|jane|jaane)(?: do)?|chod|chhod|nahi KAR|ROK|stop KAR")  # fmt: skip
_always("what time is it", r"(?:abhi )?(?:kitne baje(?: hai)?|(?:samay|baje) kya(?: hua| ho raha)?"
        r"(?: hai)?|kya (?:samay|baje)(?: hua| ho raha)?(?: hai)?|samay BOL|kitna samay hua(?: hai)?)")  # fmt: skip
_always("what is the date today", r"(?:aaj )?(?:ka |ki )?(?:kaun sa |kya |kaunsa |konsa )din(?: hai)?|"
        r"(?:aaj )(?:ka |ki )?din kya(?: hai)?|aaj kya din(?: hai)?")  # fmt: skip
_always("how much battery do i have", r"(?:my )?(?:laptop ka |phone ka )?battery (?:kitne|kya)"
        r"(?: BACHI| bachi| baki| bacha| charge| percent)*(?: hai)?|(?:kitne) battery(?: \w+)?(?: hai)?")  # fmt: skip
_always("take a screenshot", r"(?:ek )?screen ?shot(?: (?:LO|KAR|LAGA|khich\w*|kheech\w*))?")
_always("volume up", rf"(?:my )?(?:laptop ka |gaana ka )?awaaz (?:thoda |aur )*{_UP}|"
        rf"(?:thoda |aur )*{_UP}|(?:thoda |aur )*zyada se CHALA")  # fmt: skip
_always("volume down", rf"(?:my )?(?:laptop ka |gaana ka )?awaaz (?:thoda |aur )*{_DOWN}|"
        rf"(?:thoda |aur )*{_DOWN}")  # fmt: skip
_always("mute", r"(?:(?:laptop ka )?awaaz (?:mute|band)|(?:laptop )?mute)(?: KAR)?")
_always("unmute", r"(?:awaaz )?unmute(?: KAR)?|awaaz (?:on|shuru|wapas)(?: KAR| lao)")
_always("brightness up", rf"(?:screen ka )?roshni (?:thoda |aur )*{_UP}")
_always("brightness down", rf"(?:screen ka )?roshni (?:thoda |aur )*{_DOWN}")
_always("pause the music", rf"gaana(?: ko)? {_ROK}|gaana band")
_always("pause the video", rf"(?:this )?video(?: ko)? {_ROK}|video band")
_always(
    "next song",
    rf"(?:agla|dusra|doosra) gaana(?: {_PLAY}| pe JAO)?|gaana (?:(?:badal|change)(?: KAR| do)?|badlo)",
)
_always("previous song", rf"pichla gaana(?: {_PLAY})?")
_always("next video", rf"agla video(?: {_PLAY})?")
_always("previous video", rf"pichla video(?: {_PLAY})?")
_always("play music", rf"(?:koi |ek |acha |sa )*gaana(?: {_PLAY})")
_always("play the video", rf"video {_PLAY}")
_always(
    "open a new tab", r"(?:ek )?(?:aur )?naya tab(?: (?:KHOL|open KAR|LO|LAGA))?|ek aur tab KHOL"
)
_always("close this tab", rf"(?:this )?tab {_BAND}")
_always("next tab", r"agla tab(?: (?:pe|mein) JAO| KHOL| DIKHA)?")
_always("previous tab", r"pichla tab(?: (?:pe|mein) JAO| KHOL| DIKHA)?")
_always("scroll down", r"(?:thoda |aur )*neeche(?: (?:scroll )?(?:KAR|JAO)| scroll)?|(?:page )?scroll(?: neeche)? KAR|"
        r"page neeche KAR")  # fmt: skip
_always(
    "scroll up",
    r"(?:thoda |aur )*upar(?: (?:scroll )?(?:KAR|JAO)| scroll)?|scroll upar KAR|page upar KAR",
)
_always("go back", r"wapas(?: JAO)?|(?:ek )?page wapas JAO")
_always("refresh the page", r"(?:this )?page (?:refresh|reload)(?: KAR)?|(?:refresh|reload) KAR")
_always("lock my laptop", r"(?:my )?(?:laptop|computer|pc|screen|system) lock(?: KAR)?|lock KAR")
_always(
    "shut down my laptop",
    rf"(?:my )?(?:laptop|computer|pc|system) (?:{_BAND}|(?:shut ?down|shutdown)(?: KAR)?)",
)
_always(
    "restart my laptop",
    r"(?:my )?(?:laptop|computer|pc|system) (?:restart|reboot|dobara shuru)(?: KAR)?",
)
_always(
    "show the desktop", r"(?:sab (?:kuch )?minimi[sz]e KAR|desktop DIKHA|sab (?:kuch )?neeche KAR)"
)
_always("check my email", rf"(?:my )?(?:naya )?(?:e?mail|emails|mails) {_SHOW}|gmail (?:check KAR|PADH|DIKHA)|(?:koi |kya )?naya e?mail "
        r"(?:hai|aya hai|aaya hai)(?: kya)?")  # fmt: skip
_always("read my notifications", r"(?:my )?(?:naya )?(?:notifications?|suchna) (?:DIKHA|PADH|BOL|check KAR|kya hai)|"
        r"(?:koi |kya )?(?:naya )?(?:notifications?|message) (?:hai|aya hai|aaya hai)(?: kya)?|my message PADH")  # fmt: skip
_always("when is my next meeting", r"(?:my )?agla meeting kab(?: ka)?(?: hai)?")
_always("what's on my calendar today", r"aaj (?:my |ka )*(?:schedule|calendar|meeting|program)(?: mein)? (?:kya|DIKHA|BOL|"
        r"kitne)(?: kya)?(?: hai)?|aaj my kya (?:schedule|program) hai|aaj calendar mein kya hai")  # fmt: skip
_always("what's on my calendar tomorrow", r"kal (?:my |ka )*(?:schedule|calendar|meeting|program)(?: mein)? (?:kya|DIKHA|"
        r"BOL|kitne)(?: kya)?(?: hai)?")  # fmt: skip
_COUNT = r"(?:my |ka )*(?:kitne|koi|kaun sa) (?:meetings?|program|class|classes)(?: hai)?"
_always("what's on my calendar today", rf"(?:kya )?aaj {_COUNT}")
_always("what's on my calendar tomorrow", rf"(?:kya )?kal {_COUNT}")
_always("start listening", r"sunna shuru KAR|sunte (?:raho|rehna)")
_always("stop listening", r"sunna band(?: KAR)?|sunna (?:ROK|stop KAR)")
_always("understand hindi", r"hindi (?:mein BOL|samjho|samajh\w*|shuru KAR|sikho|on KAR)(?: lo)?")
_always("cancel the timer", r"(?:my )?timer (?:band|cancel|HATA|ROK)(?: KAR)?")
_always("undo", r"undo(?: KAR)?|(?:this |wo )?wapas KAR|pehle jaisa KAR")
_always(
    "again", r"phir(?: se)?(?: KAR)?|dobara(?: KAR| se)?|ek baar aur(?: KAR)?|aur ek baar(?: KAR)?"
)
_always("what can you do", r"(?:tum |ap |aap )?kya kya KAR|(?:tum |ap |aap )kya KAR")
_always("where is my phone", r"my (?:call|phone) kahan(?: hai)?")
_always("ring my phone", r"my (?:call|phone) (?:CHALA|call KAR|ring KAR|DHUND)")
_always("switch to dark mode", r"dark mode (?:LAGA|KAR|on KAR|shuru KAR|on)|dark KAR")
_always(
    "switch to light mode", r"light mode (?:LAGA|KAR|on KAR|shuru KAR|on)|dark mode band(?: KAR)?"
)
_always("open my downloads folder", r"(?:my )?downloads?(?: ka)?(?: folder)? (?:KHOL|DIKHA)")
_always("tell me a joke", r"(?:mujhe )?(?:koi |ek )*(?:joke|jokes|chutkula) (?:CHALA|BOL)")
_always(
    "what's the news today",
    r"(?:mujhe )?(?:aaj )?(?:ka )?(?:news|khabar|khabren|samachar) (?:kya hai|CHALA|BOL|DIKHA|PADH)",
)
_always(
    "how are you",
    r"(?:tum |ap |aap )?kaisa ho|kya haal(?: chaal)?(?: hai)?|(?:tum |ap |aap )kaisa hai",
)
_always("thank you", r"shukriya|dhanyav\w+|dhanyawaad")
_always("play the video again", r"video (?:phir se|dobara) CHALA")


@_shape(r"awaaz (?P<n>[\w.]+)(?: percent| pe| tak|%)*(?: KAR| LAGA| set KAR| rakho| BADHA| pe KAR)?",
        r"awaaz ko (?P<n>[\w.]+)(?: percent| pe| tak|%)*(?: KAR| LAGA| set KAR| rakho)")  # fmt: skip
def _volume_to(said: _Said, match: re.Match[str], known: Sequence[str]) -> str | None:
    if match["n"] in ("full", "pura", "pur"):
        return "set the volume to 100"
    if match["n"] == "aadha":
        return "set the volume to 50"
    level = _number(said.part(match, "n"))
    return f"set the volume to {_digits(level)}" if level is not None and level <= 100 else None


@_shape(r"roshni (?P<n>[\w.]+)(?: percent| pe| tak|%)*(?: KAR| LAGA| set KAR| rakho)")
def _brightness_to(said: _Said, match: re.Match[str], known: Sequence[str]) -> str | None:
    if match["n"] in ("full", "pura", "pur"):
        return "set the brightness to 100"
    level = _number(said.part(match, "n"))
    return f"set the brightness to {_digits(level)}" if level is not None and level <= 100 else None


@_shape(rf"(?:mujhe )?{_SPAN} (?:ka |ki |ke )*(?:ek )?timer(?: (?:LAGA|set KAR|shuru KAR|KAR|set|CHALA))?",
        rf"(?:ek )?timer (?:LAGA |set KAR |shuru KAR )?{_SPAN} (?:ka|ke liye|ke lie)(?: (?:LAGA|set KAR|KAR))?")  # fmt: skip
def _timer(said: _Said, match: re.Match[str], known: Sequence[str]) -> str | None:
    span = _span(said, match)
    return span and f"set a timer for {span}"


_YAAD = r"(?:yaad (?:DILA|KAR|karva\w*|KARVA)|reminder (?:LAGA|KAR|set KAR|DAAL)|remind KAR)"


@_shape(rf"(?:mujhe )?{_SPAN} (?:ka )?(?:baad|mein) (?:mujhe )?(?P<what>.+?) (?:ka |ki |ke liye |ko )*{_YAAD}",
        rf"(?:mujhe )?(?P<what>.+?) (?:ka |ki |ke liye )*{_SPAN} (?:ka )?(?:baad|mein) {_YAAD}",
        rf"(?:mujhe )?{_SPAN} (?:ka )?(?:baad|mein) {_YAAD} (?:ki|that) (?P<what>.+)")  # fmt: skip
def _remind_in(said: _Said, match: re.Match[str], known: Sequence[str]) -> str | None:
    span = _span(said, match)
    return span and f"remind me to {_task(said.part(match, 'what'))} in {span}"


@_shape(rf"(?:mujhe )?{_CLOCK} (?:mujhe )?(?P<what>.+?) (?:ka |ki |ke liye |ko )*{_YAAD}",
        rf"(?:mujhe )?(?P<what>.+?) (?:ka |ki |ke liye )*{_CLOCK} {_YAAD}",
        rf"(?:mujhe )?{_CLOCK} {_YAAD} (?:ki|that) (?P<what>.+)")  # fmt: skip
def _remind_at(said: _Said, match: re.Match[str], known: Sequence[str]) -> str | None:
    at = _clock(said, match)
    return at and f"remind me to {_task(said.part(match, 'what'))} {at}"


def _task(said: _Said) -> str:
    words = list(said.words)
    while words and _key(words[-1]) in ("ki", "ka", "ke", "ko", "liye", "lie"):
        words.pop()
    return " ".join(words)


@_shape(rf"(?:mujhe )?{_CLOCK} (?:ka |ke liye )*(?:ek )?alarm(?: (?:LAGA|set KAR|KAR|set))?",
        rf"(?:mujhe )?{_CLOCK} (?:mujhe )?(?:uthana|utha|jagana|jaga)(?: \w+)?")  # fmt: skip
def _alarm(said: _Said, match: re.Match[str], known: Sequence[str]) -> str | None:
    at = _clock(said, match)
    what = "wake up" if "alarm" not in said.plain else "check the alarm"
    return at and f"remind me to {what} {at}"


@_shape(r"(?:(?P<day>aaj|kal) )?(?:ka )?(?:(?P<place>[\w ]+?) (?:mein|ka) )?(?:(?P<day2>aaj|kal) )?(?:ka )?mausam"
        r"(?: (?P<day3>aaj|kal))?(?: (?:kaisa|kya|BOL|DIKHA))?(?: rahega| hoga)?(?: hai)?")  # fmt: skip
def _weather(said: _Said, match: re.Match[str], known: Sequence[str]) -> str | None:
    day = "tomorrow" if "kal" in (match["day"], match["day2"], match["day3"]) else "today"
    place = said.part(match, "place").raw
    return f"what's the weather {day} in {place}" if place else f"what's the weather {day}"


@_shape(r"(?:kya )?(?:(?P<day>aaj|kal) )?(?:(?P<place>[\w ]+?) mein )?(?:(?P<day2>aaj|kal) )?(?:baarish|barish) "
        r"(?:hogi|hoga|ho sakte hai|ho rahi hai|ho raha hai|hone wali hai|aayegi|ayegi)(?: kya)?")  # fmt: skip
def _rain(said: _Said, match: re.Match[str], known: Sequence[str]) -> str | None:
    day = "tomorrow" if "kal" in (match["day"], match["day2"]) else "today"
    place = said.part(match, "place").raw
    return f"will it rain {day} in {place}" if place else f"will it rain {day}"


# People

_MSG = r"(?:(?:whatsapp )?(?:message|whatsapp)(?: (?:KAR|BHEJ|LIKH|DAAL|chod\w*))?|BOL|BHEJ|LIKH)"


@_shape(rf"(?:whatsapp (?:pe|mein) )(?P<who>(?:[\w.']+ ){{0,3}}?[\w.']+) ko (?:ek )?{_MSG} (?:ki|that|ke) (?P<text>.+)",
        rf"(?P<who>(?:[\w.']+ ){{0,3}}?[\w.']+) ko (?:whatsapp (?:pe|mein) )?(?:ek )?{_MSG} (?:ki|that|ke) (?P<text>.+)")  # fmt: skip
def _message(said: _Said, match: re.Match[str], known: Sequence[str]) -> str | None:
    who = said.part(match, "who")
    if who.plain[0] in ("mujhe", "this", "that") or any(word.isupper() for word in who.plain):
        return None
    return f"message {who.raw} saying {said.part(match, 'text').raw}"


@_shape(r"(?P<who>[\w.']+(?: [\w.']+){0,2}) ko BOL (?P<text>.+)")
def _tell(said: _Said, match: re.Match[str], known: Sequence[str]) -> str | None:
    return _message(said, match, known)


@_shape(r"(?:whatsapp (?:pe|mein) )?(?P<who>[\w.']+(?: [\w.']+){0,2}) ko (?:whatsapp (?:pe|mein) )?(?:ek )?"
        r"(?:whatsapp )?(?:message|whatsapp) (?:KAR|BHEJ|LIKH)")  # fmt: skip
def _message_nothing(said: _Said, match: re.Match[str], known: Sequence[str]) -> str | None:
    who = said.part(match, "who")
    return None if who.plain[0] in ("mujhe", "this", "that") else f"message {who.raw}"


@_shape(r"(?P<who>[\w.']+(?: [\w.']+)?) ko (?:whatsapp (?:pe|mein) )?(?P<text>.+?) (?:ka )?"
        r"(?:message (?:KAR|BHEJ)|whatsapp KAR|BHEJ|LIKH ka BHEJ)")  # fmt: skip
def _message_first(said: _Said, match: re.Match[str], known: Sequence[str]) -> str | None:
    text, who = said.part(match, "text"), said.part(match, "who")
    if who.plain[0] in ("mujhe", "this", "that") or text.plain[0] in ("this", "ek", "message"):
        return None  # "send this to Ravi" is about something on the screen
    if text.plain in (("message",), ("ek", "message")):
        return None
    return f"message {who.raw} saying {text.raw}"


@_shape(r"(?P<who>[\w.']+(?: [\w.']+){0,2}) (?:ko|se) (?:whatsapp (?:pe|mein) )?(?:ek )?(?P<video>video )?"
        r"(?:call (?:KAR|LAGA|MILA|KARVA)|call)",
        r"call (?:LAGA|KAR|MILA) (?P<who>[\w.']+(?: [\w.']+){0,2}) ko(?P<video>)")  # fmt: skip
def _call(said: _Said, match: re.Match[str], known: Sequence[str]) -> str | None:
    who = said.part(match, "who")
    return None if who.plain[0] in ("this", "that") else f"call {who.raw}"


@_shape(r"(?:whatsapp (?:pe|mein) )?(?P<who>[\w.']+(?: [\w.']+){0,2}) (?:ka|ki|ke|ke saath) (?:whatsapp )?"
        r"(?:chat|message)(?: (?P<verb>KHOL|DIKHA|PADH|open KAR|BOL))")  # fmt: skip
def _chat(said: _Said, match: re.Match[str], known: Sequence[str]) -> str | None:
    who = said.part(match, "who")
    if who.plain[0] in ("this", "that", "my", "sab"):
        return None
    if match["verb"] in ("PADH", "BOL"):
        return f"read the messages from {who.raw}"
    return f"open the chat with {who.raw}"


# Looking for things


@_shape(rf"{_ON_SITE} (?P<q>.+?) (?:ka |ke bare mein |ko )?(?:search KAR|DHUND|search)",
        r"(?P<q>.+?) (?:ko )?(?P<site>google|youtube|amazon|flipkart|wikipedia|github|maps) (?:pe|mein) "
        r"(?:search KAR|DHUND|search)")  # fmt: skip
def _search_on(said: _Said, match: re.Match[str], known: Sequence[str]) -> str | None:
    site = _thing(said.part(match, "site"), known)
    query = said.part(match, "q")
    return f"search {site} for {query.raw}" if site and query.raw else None


@_shape(r"(?:internet pe |online )?(?P<q>.+?) (?:ko |ke bare mein )?(?:search KAR|DHUND)")
def _search(said: _Said, match: re.Match[str], known: Sequence[str]) -> str | None:
    query = said.part(match, "q")
    if query.plain[0] == "my":  # a thing of yours, on this PC
        found = _thing(query, known)
        return f"find {found}" if found else None
    return f"search for {query.raw}"


# Playing


@_shape(
    rf"{_ON_SITE} (?P<q>.+?) {_PLAY}",
    rf"(?P<q>.+?) (?P<site>youtube|spotify) (?:pe|mein|se) {_PLAY}",
)
def _play_on(said: _Said, match: re.Match[str], known: Sequence[str]) -> str | None:
    site = _thing(said.part(match, "site"), known)
    query = _music(said.part(match, "q"))
    return f"play {query} on {site}" if site and query else None


@_shape(rf"(?:this )?(?P<nth>\w+) (?:wala )?(?P<what>video|gaana|result)(?: ko)? (?:{_PLAY}|KHOL)",
        r"(?P<nth>\w+)(?: wala)? (?P<what>KHOL|CHALA)")  # fmt: skip
def _nth(said: _Said, match: re.Match[str], known: Sequence[str]) -> str | None:
    nth = _ORDINALS.get(_key(said.part(match, "nth").raw))
    if nth is None:
        return None
    what = {"video": "video", "gaana": "song", "result": "result"}.get(match["what"], "one")
    return f"{'open' if match['what'] in ('KHOL', 'result') else 'play'} the {nth} {what}"


@_shape(r"(?P<q>.+?) (?:CHALA|play KAR|LAGA)")
def _play(said: _Said, match: re.Match[str], known: Sequence[str]) -> str | None:
    what = said.part(match, "q")
    if any(word.isupper() for word in what.plain):
        return None
    if what.plain == ("this",):
        return "play this"
    app = _thing(what, known)
    if app and known and any(app.casefold() == one.casefold() for one in known):
        return f"open {app}"  # "notepad chalao" runs it
    if said.plain[-1] == "LAGA" and not {"gaana", "ka", "ki"} & set(what.plain):
        return None  # too many things are "put on" in Hindi
    query = _music(what)
    return query and f"play {query}"


def _music(said: _Said) -> str | None:
    """ "arijit singh ke gaane" is "arijit singh songs". A title stays as it was said."""
    plain, words = list(said.plain), list(said.words)
    if len(plain) > 2 and plain[-1] == "gaana" and plain[-2] in ("ka", "ki"):
        return " ".join([*words[:-2], "songs"])
    if len(plain) > 1 and plain[-1] == "gaana":
        one = {"gaana": "song", "gana": "song", "gaane": "songs", "gane": "songs"}
        return " ".join([*words[:-1], one.get(words[-1].casefold(), words[-1])])
    if plain == ["gaana"]:
        return "music"
    return " ".join(words) or None


# Opening, closing, and everything else that is done to a thing


@_shape(r"(?P<x>.+?) (?:ka |ki )?settings? (?:KHOL|DIKHA|open KAR)")
def _settings(said: _Said, match: re.Match[str], known: Sequence[str]) -> str | None:
    page = _thing(said.part(match, "x"), ())
    return page and f"open {page} settings"


@_shape(
    rf"(?P<x>wifi|wi fi|bluetooth|hotspot|airplane mode|night light|focus mode) (?:ko )?(?P<do>{_BAND}|{_ON}|on|off)"
)
def _switch(said: _Said, match: re.Match[str], known: Sequence[str]) -> str | None:
    off = re.fullmatch(rf"{_BAND}|off", match["do"]) is not None
    return f"turn {'off' if off else 'on'} {said.part(match, 'x').raw}"


@_shape(rf"(?P<x>.+?) (?:ko )?(?P<do>{_BAND})")
def _close(said: _Said, match: re.Match[str], known: Sequence[str]) -> str | None:
    thing = _thing(said.part(match, "x"), known)
    return thing and f"{'delete' if match['do'] == 'HATA' else 'close'} {thing}"


@_shape(rf"(?P<x>.+?) (?:ko )?(?:{_ON}|DIKHA|pe JAO|mein JAO)")
def _open(said: _Said, match: re.Match[str], known: Sequence[str]) -> str | None:
    thing = _thing(said.part(match, "x"), known)
    return thing and f"open {thing}"


@_shape(r"(?:(?P<app>[\w .]+?) (?:mein|pe) )?(?P<x>.+?) (?:LIKH|type KAR)",
        r"(?:(?P<app>[\w .]+?) (?:mein|pe) )?(?:LIKH|type KAR) (?:ki |that )?(?P<x>.+)")  # fmt: skip
def _write(said: _Said, match: re.Match[str], known: Sequence[str]) -> str | None:
    words = said.part(match, "x").raw
    if match["app"] is None:
        return f"type {words}"
    app = _thing(said.part(match, "app"), known)
    return app and f"type {words} in {app}"


@_shape(
    r"(?:ek )?note (?:KAR|LO|LIKH|bana\w*) (?:ki |that )?(?P<x>.+)",
    r"(?:yaad rakho|yaad rakhna) (?:ki |that )?(?P<x>.+)",
)
def _note(said: _Said, match: re.Match[str], known: Sequence[str]) -> str | None:
    return f"note that {said.part(match, 'x').raw}"


_DONE_TO = (
    "minimize maximize save copy paste delete send download print share install update rename"
)


@_shape(rf"(?P<x>.+?) (?:ko )?(?P<verb>{'|'.join(_DONE_TO.split())}) KAR",
        rf"(?P<verb>{'|'.join(_DONE_TO.split())}) KAR(?P<x>)")  # fmt: skip
def _english_verb(said: _Said, match: re.Match[str], known: Sequence[str]) -> str | None:
    if not match["x"]:
        return f"{match['verb']} this"
    thing = _thing(said.part(match, "x"), known)
    return thing and f"{match['verb']} {thing}"


# Questions


@_shape(
    r"(?P<x>.+?) (?:kya|kaun|kahan) (?:hota |hoti |hote )?hai",
    r"(?P<x>.+?) (?:ka matlab|ka meaning) kya hai",
)
def _what_is(said: _Said, match: re.Match[str], known: Sequence[str]) -> str | None:
    thing = said.part(match, "x")
    if any(word in _LITTLE or word.isupper() or word in ("my", "this") for word in thing.plain):
        return None
    asks = next(word for word in ("kahan", "kaun", "kya") if word in said.plain)
    word = {"kahan": "where", "kaun": "who", "kya": "what"}[asks]
    if "matlab" in said.plain or "meaning" in said.plain:
        return f"what does {thing.raw} mean"
    return f"{word} is {thing.raw}"


# Whether it is Hindi at all. Words that are English too ("main", "do", "to", "is") do not count.
_HINDI = {
    _key(word)
    for word in [
        "hai",
        "hain",
        "ko",
        "ka",
        "ke",
        "ki",
        "mein",
        "kya",
        "nahi",
        "nahin",
        "mujhe",
        "aur",
        "mera",
        "meri",
        "mere",
        "apna",
        "yeh",
        "woh",
        "kitne",
        "kitna",
        "kitni",
        "baje",
        "kaisa",
        "kaise",
        "kaun",
        "kab",
        "kahan",
        "kyun",
        "kal",
        "aaj",
        "subah",
        "shaam",
        "raat",
        "gaana",
        "awaaz",
        "thoda",
        "abhi",
        "phir",
        "wapas",
        "agla",
        "agle",
        "pichla",
        "doosra",
        "dusra",
        "pehla",
        "teesra",
        "tum",
        "aap",
        "unko",
        "usko",
        "isko",
        "iska",
        "uska",
        "liye",
        "wala",
        "wali",
        "raha",
        "rahi",
        "rahe",
        "hoga",
        "karna",
        "chahiye",
        "neeche",
        "upar",
        "zyada",
        "koi",
        "kuch",
        "bhai",
        "yaar",
        "shukriya",
        "dhanyavaad",
        "dhanyawaad",
        "chup",
        "sunna",
        "rehne",
        "rahne",
        "jaane",
        "badal",
        "baarish",
        "hogi",
        "kaun",
        "kaunsa",
        "minat",
    ]
}
# Forms of a Hindi verb that are also a name or a word in English.
_NAMES_TOO = {
    _key(word)
    for word in [
        "lena",
        "mila",
        "jana",
        "le",
        "ja",
        "suna",
        "rok",
        "laga",
        "bola",
        "pade",
        "kare",
        "keh",
    ]
}
_ASKS_IN_ENGLISH = set(
    [
        "open",
        "close",
        "play",
        "search",
        "find",
        "call",
        "message",
        "text",
        "tell",
        "send",
        "type",
        "write",
        "note",
        "remind",
        "set",
        "turn",
        "show",
        "read",
        "go",
        "switch",
        "what",
        "who",
        "where",
        "when",
        "how",
        "start",
        "stop",
        "make",
        "add",
        "create",
        "translate",
    ]
)


def _hindi_words(keys: Sequence[str]) -> tuple[int, bool]:
    """How many words only Hindi has, and whether the sentence ends in a Hindi verb."""
    verbs = [at for at, key in enumerate(keys) if key not in _NAMES_TOO and _verb(key)]
    found = len(verbs) + sum(key in _HINDI and at not in verbs for at, key in enumerate(keys))
    ends = bool(verbs) and all(key in _HELPS or key in _END for key in keys[verbs[-1] + 1 :])
    return found, ends


def only_hindi(word: str) -> bool:
    """Whether the rules know this word, so that it was hardly heard wrong."""
    key = _key(word)
    return key in _HINDI or key in _WORDS or key in _NUMBERS or _verb(key) is not None


def has_hindi(text: str) -> bool:
    """Whether there is any word in it that only Hindi has."""
    text = roman(text)
    return _hindi_words([key for key in map(_key, text.split()) if key])[0] > 0


def is_hindi(text: str) -> bool:
    """Whether this is Hindi in either script, or Hindi mixed with English. An English request
    with Hindi in it is not: "search YouTube for tum hi ho ka gaana"."""
    words = strip_wake_word(text).split()
    found, ends = _hindi_words([key for key in map(_key, words) if key])
    if words and words[0].casefold() in _ASKS_IN_ENGLISH and not ends:
        return False
    return in_hindi_letters(text) or found >= 2 or (found == 1 and ends)


_TRANSLATE = (
    "You put requests to a voice assistant on a PC from Hindi or Hinglish into English. Answer with "
    "the English request only, one sentence, nothing else. Do not answer it and do not add "
    "anything. Keep names, titles, and app names as they are."
)
_EXAMPLES = (
    ("yeh wali file ravi ko bhej do", "Send this file to Ravi"),
    ("mujhe batao ki kal kya kya karna hai", "Tell me what I have to do tomorrow"),
)
LONGEST = 400  # letters; more than that is not a request


async def translated(model: ChatModel, text: str) -> str | None:
    """What the local model makes of a request that no shape knows. None when it fails: then the
    request goes on as it was said, which the model may understand too."""
    messages = [{"role": "system", "content": _TRANSLATE}]
    for hindi, meant in _EXAMPLES:
        messages += [{"role": "user", "content": hindi}, {"role": "assistant", "content": meant}]
    messages.append({"role": "user", "content": text})
    try:
        reply = await model.complete(messages, None)
    except LLMError as exc:
        log.info("Hindi could not be translated (%s)", type(exc).__name__)
        return None
    first = reply.text.strip().split("\n")[0].strip().strip('"')
    return first if first and len(first) <= LONGEST else None


def english(text: str, known: Iterable[str] = ()) -> str | None:
    """The same request in English, when one of the shapes fits. `known`: names of apps and sites,
    so that "notepad chalao" runs a program and "arijit singh chalao" plays a song."""
    text = strip_wake_word(roman(text))
    said = _read(text)
    return _in_english(said, tuple(known)) if said.plain and has_hindi(text) else None


# "Notepad kholo aur hello likho", "... phir band karo", "... uske baad volume kam karo".
_THEN = (("aur", "uske", "baad"), ("aur", "phir"), ("uske", "baad"), ("aur",), ("phir",))


def _in_english(said: _Said, known: Sequence[str]) -> str | None:
    for at in range(1, len(said.plain) - 1):
        if not said.plain[at - 1].isupper():  # a verb ends the first half
            continue
        join = next((j for j in _THEN if tuple(said.plain[at : at + len(j)]) == j), None)
        if join is None:
            continue
        after = at + len(join)
        first = _in_english(_Said(said.plain[:at], said.words[:at]), known)
        then = _in_english(_Said(said.plain[after:], said.words[after:]), known)
        if first and then:
            return f"{first} and {'then ' if len(join) > 1 or join[0] == 'phir' else ''}{then}"
    for pattern, make in _SHAPES:
        match = pattern.match(said.text)
        if match is not None:
            found = make(said, match, known)
            if found:
                return " ".join(found.split())
    return None
