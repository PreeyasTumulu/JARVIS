"""Numbers in words, as Whisper writes them down and as people say them."""

from __future__ import annotations

from datetime import datetime

import pytest

from jarvis.core.all_day import all_day_call
from jarvis.core.amounts import as_digits, spoken_minutes, spoken_number
from jarvis.core.everyday import everyday_call
from jarvis.tools.system.arithmetic import evaluate, spoken_math

NOW = datetime(2027, 1, 4, 10, 0)


@pytest.mark.parametrize(
    ("said", "digits"),
    [
        ("five hundred fifty-four times four hundred three", "554 times 403"),
        ("two thousand five hundred and six", "2506"),
        ("nine eighty seven plus 22", "987 plus 22"),
        ("one fifty grams", "150 grams"),
        ("a hundred and twenty", "120"),
        ("3.5 crore minus 20 lakh", "35000000 minus 2000000"),
        ("two and a half lakh", "250000"),
        ("one million two hundred thousand", "1200000"),
        ("two and a quarter gallons", "2.25 gallons"),
        ("one and three quarters cups", "1.75 cups"),
        ("twelve point five", "12.5"),
        ("3 point 1 4", "3.14"),
        ("zero point seventy five", "0.75"),
        ("point five", "0.5"),
        # not one number
        ("five and six", "5 and 6"),
        ("twenty one twenty two", "21 22"),
        ("the point of view of a friend and a half", "the point of view of a friend and a half"),
        ("", ""),
        ("1,500 rupees", "1,500 rupees"),
        ("007", "007"),
    ],
)
def test_words_become_digits(said: str, digits: str) -> None:
    assert as_digits(said) == digits


@pytest.mark.parametrize(
    ("said", "minutes"),
    [
        ("2 hours 1 minute", 121),
        ("2 hours, 1 minute", 121),
        ("an hour thirty", 90),
        ("1 hour 30", 90),
        ("two and a half hours", 150),
        ("an hour and a half", 90),
        ("one hundred and twenty seconds", 2),
        ("a hundred and eighty seconds", 3),
        ("2 hrs", 120),
        ("30 secs", 0.5),
        ("90", None),
        ("a while", None),
        ("five apples", None),
    ],
)
def test_lengths_of_time(said: str, minutes: float | None) -> None:
    assert spoken_minutes(said) == minutes


@pytest.mark.parametrize(
    ("said", "value"),
    [
        ("what's five plus six", 11),
        ("What is twenty-five times four?", 100),
        ("what is fifteen percent of two hundred", 30),
        ("one lakh divided by twelve hundred", None),  # "twelve hundred" is read as 1200 below
        ("what's negative 5 plus 3", -2),
        ("five into six", 30),
        ("what's two and two", 4),
        ("two thousand minus 450", 1550),
        ("ten squared", 100),
        ("one and two", None),  # an answer to something else
        ("seven eleven", None),
        ("one on one", None),
        ("what's one more time", None),
    ],
)
def test_sums_in_words(said: str, value: float | None) -> None:
    sum_ = spoken_math(said)
    if said.startswith("one lakh"):
        value = 100_000 / 1200
    assert (None if sum_ is None else evaluate(sum_)) == (None if value is None else value)


def test_units_money_and_timers_in_words() -> None:
    assert all_day_call(
        "convert seven and a half teaspoons to tablespoons",
        "convert seven and a half teaspoons to tablespoons",
        NOW,
    ) == (
        "convert_units",
        {"amount": 7.5, "from_unit": "teaspoons", "to_unit": "tablespoons"},
    )
    assert everyday_call("convert two thousand five hundred dollars to rupees", NOW) == (
        "convert_currency",
        {"amount": 2500.0, "from_currency": "USD", "to_currency": "INR"},
    )
    assert everyday_call("start the timer for 619 seconds", NOW) == ("set_timer", {"seconds": 619})
    assert spoken_number("half an") == 0.5
    assert spoken_number("a few") is None
