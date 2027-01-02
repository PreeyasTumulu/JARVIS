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
_MINUTES = {
    "second": 1 / 60, "sec": 1 / 60, "minute": 1.0, "min": 1.0, "hour": 60.0, "hr": 60.0
}  # fmt: skip
_BIG = {
    "thousand": 1e3, "lakh": 1e5, "lakhs": 1e5, "million": 1e6, "crore": 1e7, "crores": 1e7,
    "billion": 1e9,
}  # fmt: skip
_BITS = {"half": 0.5, "quarter": 0.25}  # "two and a half"
_PLAIN = re.compile(r"\d+(?:\.\d+)?")


def _after_point(words: list[str], at: int) -> tuple[str, int]:
    """ "seven five" and "seventy five" after "point" as "75", and where it ends."""
    found = ""
    while at < len(words):
        word = words[at]
        if word.isdigit():
            found += word
        elif word == "oh" or _NUMBERS.get(word, 99) < 20:
            found += str(_NUMBERS.get(word, 0))
        elif word in _TENS and not found:
            one = _NUMBERS.get(words[at + 1], 0) if at + 1 < len(words) else 0
            found, at = str(_TENS[word] + (one if one < 10 else 0)), at + (0 < one < 10)
        else:
            break
        at += 1
    return found, at


def _number_at(words: list[str], start: int) -> tuple[float, int] | None:
    """The number that begins at this word, and the word after it."""
    total, group, last, at = 0.0, None, "", start
    while at < len(words):
        word = words[at]
        nearest = words[at + 1] if at + 1 < len(words) else ""
        one, ten = _NUMBERS.get(word), _TENS.get(word)
        if _PLAIN.fullmatch(word) and last in ("", "big", "hundred"):
            group, last = (group or 0) + float(word), "digits"
        elif (one is not None or ten is not None) and last in ("", "big", "hundred"):
            group = (group or 0) + (one if one is not None else ten or 0)
            last = "ten" if ten else "one" if group < 10 and not total else "teen"
        elif one and one < 10 and last == "ten":
            group, last = (group or 0) + one, "teen"
        elif last == "one" and group and (ten or (one and one > 9)):  # "nine eighty seven"
            group, last = group * 100 + (ten or one or 0), "ten" if ten else "teen"
        elif word == "hundred" and group is not None and last != "hundred":
            group, last = group * 100, "hundred"
        elif word in _BIG and group is not None:
            total, group, last = total + group * _BIG[word], None, "big"
        elif word in ("a", "an") and not last and (nearest == "hundred" or nearest in _BIG):
            group, last = 1.0, "one"
        elif (
            word == "and"
            and last in ("big", "hundred")
            and (nearest in _NUMBERS or nearest in _TENS or _PLAIN.fullmatch(nearest))
        ):
            pass  # "two hundred and five"
        elif word == "point" and last != "point":
            after, end = _after_point(words, at + 1)
            if not after:
                break
            group, last, at = float(f"{int(group or 0)}.{after}"), "point", end - 1
        else:
            break
        at += 1
    if not last:
        return None
    value = total + (group or 0)
    if words[at : at + 1] == ["and"]:
        rest = words[at + 1 : at + 3]
        if len(rest) == 2 and rest[0] == "a" and rest[1] in _BITS:
            return value + _BITS[rest[1]], at + 3
        if rest == ["three", "quarters"]:
            return value + 0.75, at + 3
    return value, at


def as_digits(text: str) -> str:
    """Every number in words as digits: "five hundred fifty-four times twelve point five" as "554
    times 12.5", "2 and a half lakh" stays what it means. For sums, amounts, and lengths of time.
    Not for clock times ("six thirty") or for anything that is somebody's words."""
    words = re.sub(r"(?<=[a-z])-(?=[a-z])", " ", text).split()
    out, at = [], 0
    while at < len(words):
        found = _number_at(words, at)
        if found is None:
            out.append(words[at])
            at += 1
            continue
        value, end = found
        if end < len(words) and words[end] in _BIG and not value.is_integer():  # "2.5 lakh"
            value, end = value * _BIG[words[end]], end + 1
        as_said = end == at + 1 and _PLAIN.fullmatch(words[at])
        out.append(words[at] if as_said else f"{round(value, 6):.15g}")
        at = end
    return " ".join(out)


def spoken_number(text: str) -> float | None:
    """ "10", "1.5", "ten", "twenty five", "two hundred and fifty", "a", "half a"."""
    words = text.replace("-", " ").split()
    if words in (["a"], ["an"]):
        return 1.0
    if words[:1] == ["half"] and words[1:] in ([], ["a"], ["an"]):
        return 0.5
    number = as_digits(" ".join(words))
    return float(number) if re.fullmatch(r"\d{1,9}(\.\d+)?", number) else None


_PART = re.compile(r"^(?P<n>.+?)(?P<half> and a half)? (?P<unit>second|sec|minute|min|hour|hr)s?$")
_NO_AND = re.compile(r"\b(hours?|hrs?|minutes?|mins?),? (?=\d|an? |half )")


def spoken_minutes(text: str) -> float | None:
    """ "ten minutes", "an hour and a half", "1 hour and 20 minutes", "2 hours 5 minutes", "an hour
    thirty", "30 seconds" as minutes."""
    text = as_digits(" ".join(text.casefold().split()).removeprefix("for "))
    text = _NO_AND.sub(r"\1 and ", text)
    text = re.sub(r"(\bhours?|\bhrs?) and (\d+)$", r"\1 and \2 minutes", text)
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
