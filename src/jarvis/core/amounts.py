"""Numbers, lengths of time, and clock times as people say them: "twenty five", "an hour and a
half", "at five thirty pm". Pure functions."""

from __future__ import annotations

import re

_ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
_ONES += "fifteen sixteen seventeen eighteen nineteen"
_NUMBERS = {word: value for value, word in enumerate(_ONES.split())}
_TENS = {word: 10 * n for n, word in enumerate(
    ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"], start=2
)}  # fmt: skip
_MINUTES = {"second": 1 / 60, "minute": 1.0, "min": 1.0, "hour": 60.0}


def spoken_number(text: str) -> float | None:
    """ "10", "1.5", "ten", "twenty five", "a", "half a"."""
    words = text.replace("-", " ").split()
    if not words:
        return None
    if words in (["a"], ["an"]):
        return 1.0
    if words[0] == "half" and words[1:] in ([], ["a"], ["an"]):
        return 0.5
    if len(words) == 1 and re.fullmatch(r"\d{1,4}(\.\d+)?", words[0]):
        return float(words[0])
    if len(words) == 1:
        value = _NUMBERS.get(words[0], _TENS.get(words[0]))
        return None if value is None else float(value)
    if len(words) == 2 and words[0] in _TENS and 0 < _NUMBERS.get(words[1], 0) < 10:
        return float(_TENS[words[0]] + _NUMBERS[words[1]])
    return None


_PART = re.compile(r"^(?P<n>.+?)(?P<half> and a half)? (?P<unit>second|minute|min|hour)s?$")


def spoken_minutes(text: str) -> float | None:
    """ "ten minutes", "an hour and a half", "1 hour and 20 minutes", "30 seconds" as minutes."""
    text = " ".join(text.casefold().split()).removeprefix("for ")
    extra = 0.0
    late_half = re.fullmatch(r"(.+ (second|minute|hour)s?) and a half", text)
    if late_half:
        text, extra = late_half[1], _MINUTES[late_half[2]] / 2
    total = 0.0
    for piece in re.split(r"(?<=[a-z]) and (?!a half)|, ", text):
        part = _PART.match(piece)
        number = spoken_number(part["n"]) if part else None
        if part is None or number is None:
            return None
        total += (number + (0.5 if part["half"] else 0.0)) * _MINUTES[part["unit"]]
    return round(total + extra, 4) if total > 0 else None


def digits(text: str) -> str:
    """Numbers in words as digits: "six thirty" as "6 30", "twenty five to eight" as "25 to 8"."""
    found: list[str] = []
    tens = False
    for word in text.casefold().replace("-", " ").split():
        one = _NUMBERS.get(word, 0)
        if tens and 0 < one < 10:
            found[-1] = str(int(found[-1]) + one)
            tens = False
            continue
        tens = word in _TENS
        found.append(str(_NUMBERS.get(word, _TENS.get(word, word))))
    return " ".join(found)


def clock_words(text: str) -> str:
    """ "at five" as "at 5", "at five thirty pm" as "at 5:30 pm"."""
    joined = digits(text).removeprefix("at ").replace(" at ", " ")
    return re.sub(r"\b(\d{1,2}) (\d{2})\b", r"\1:\2", joined)
