"""Moments as people say them (ADR-193). Every word has to be known: a time that is half understood
is a wrong time, and nobody notices until the alarm does not ring."""

from __future__ import annotations

from datetime import datetime

import pytest

from jarvis.core.amounts import clock_words, digits
from jarvis.core.everyday import everyday_call
from jarvis.tools.base import ToolError
from jarvis.tools.calendar.when import NotATime, parse_when, read_time, split_time
from jarvis.tools.system.clock import day_named
from jarvis.tools.system.reminders import parse_at

NOW = datetime(2026, 12, 29, 15, 56)  # a Tuesday afternoon


def at(text: str, **how: bool) -> str:
    return f"{read_time(text, NOW, **how).at:%a %d %H:%M}"


@pytest.mark.parametrize(
    ("said", "reminder", "alarm"),
    [
        ("7", "Tue 29 19:00", "Wed 30 07:00"),
        ("seven o'clock", "Tue 29 19:00", "Wed 30 07:00"),
        ("7:45", "Tue 29 19:45", "Wed 30 07:45"),
        ("seven forty five", "Tue 29 19:45", "Wed 30 07:45"),
        ("seven oh five", "Tue 29 19:05", "Wed 30 07:05"),
        ("630", "Tue 29 18:30", "Wed 30 06:30"),
        ("1830", "Tue 29 18:30", "Tue 29 18:30"),
        ("18:30", "Tue 29 18:30", "Tue 29 18:30"),
        ("7:30 a.m.", "Wed 30 07:30", "Wed 30 07:30"),
        ("7 30 p m", "Tue 29 19:30", "Tue 29 19:30"),
        ("half past six", "Tue 29 18:30", "Wed 30 06:30"),
        ("half past six tomorrow", "Wed 30 18:30", "Wed 30 06:30"),
        ("tomorrow at half past six", "Wed 30 18:30", "Wed 30 06:30"),
        ("six thirty tomorrow", "Wed 30 18:30", "Wed 30 06:30"),
        ("quarter to nine on friday", "Fri 01 08:45", "Fri 01 08:45"),
        ("quarter past 7 pm", "Tue 29 19:15", "Tue 29 19:15"),
        ("ten past seven", "Tue 29 19:10", "Wed 30 07:10"),
        ("twenty five to eight", "Tue 29 19:35", "Wed 30 07:35"),
        ("7 in the morning", "Wed 30 07:00", "Wed 30 07:00"),
        ("7 in the evening", "Tue 29 19:00", "Tue 29 19:00"),
        ("5 in the morning tomorrow", "Wed 30 05:00", "Wed 30 05:00"),
        ("monday morning at 8", "Mon 04 08:00", "Mon 04 08:00"),
        ("9 tonight", "Tue 29 21:00", "Tue 29 21:00"),
        ("tonight at 9", "Tue 29 21:00", "Tue 29 21:00"),
        ("2 at night", "Wed 30 02:00", "Wed 30 02:00"),
        ("tomorrow night at 12", "Thu 31 00:00", "Thu 31 00:00"),
        ("midnight", "Wed 30 00:00", "Wed 30 00:00"),
        ("noon tomorrow", "Wed 30 12:00", "Wed 30 12:00"),
        ("the day after tomorrow at 5", "Thu 31 17:00", "Thu 31 05:00"),
        ("today at 5", "Tue 29 17:00", "Tue 29 17:00"),
        ("tuesday at 3", "Tue 05 15:00", "Tue 05 03:00"),  # this one has passed
        ("on the 5th at 10", "Tue 05 10:00", "Tue 05 10:00"),
        ("5 january at 4 pm", "Tue 05 16:00", "Tue 05 16:00"),
        ("5 pm on friday", "Fri 01 17:00", "Fri 01 17:00"),
        ("7 sharp", "Tue 29 19:00", "Wed 30 07:00"),
    ],
)
def test_a_time(said: str, reminder: str, alarm: str) -> None:
    assert at(said) == reminder
    assert at(said, early=True) == alarm
    assert read_time(said, NOW).clock


@pytest.mark.parametrize(
    ("said", "moment"),
    [
        ("tomorrow", "Wed 30 09:00"),
        ("friday", "Fri 01 09:00"),
        ("on the 5th", "Tue 05 09:00"),
        ("tuesday", "Tue 05 09:00"),
        ("tomorrow morning", "Wed 30 09:00"),
        ("in the morning", "Wed 30 09:00"),
        ("this evening", "Tue 29 18:00"),
        ("tonight", "Tue 29 20:00"),
        ("tomorrow night", "Wed 30 20:00"),
    ],
)
def test_only_a_day_or_a_part_of_one(said: str, moment: str) -> None:
    found = read_time(said, NOW)
    assert f"{found.at:%a %d %H:%M}" == moment
    assert not found.clock  # an alarm asks for the time then


@pytest.mark.parametrize(
    "said",
    [
        "", "at", "banana", "banana tomorrow", "sunrise", "25", "24:00", "7:60", "7:5", "13 pm",
        "0 am", "6 and 7", "6 or 7", "6, 6:15 and 6:30", "half 7", "2027", "5 minutes",
        "midnight tomorrow", "11 in the afternoon", "3 in the evening tomorrow morning",
        "31 february", "this morning", "today at 9 am", "on the 29th", "friday or saturday",
        "from 10 to 1", "70 past 5",
    ],
)  # fmt: skip
def test_what_is_no_time_it_knows(said: str) -> None:
    with pytest.raises(NotATime):
        read_time(said, NOW)
    with pytest.raises(ToolError):
        parse_at(said, NOW)


@pytest.mark.parametrize(
    ("said", "what", "moment"),
    [
        ("call mom at 7 in the morning", "call mom", "Wed 30 07:00"),
        ("call mom tonight at 9", "call mom", "Tue 29 21:00"),
        ("call at twenty to eight", "call", "Tue 29 19:40"),
        ("buy 5 apples at 7", "buy 5 apples", "Tue 29 19:00"),
        ("buy milk at the store at 7", "buy milk at the store", "Tue 29 19:00"),
        ("pay the rent tomorrow", "pay the rent", "Wed 30 09:00"),
        ("pay rent on the 5th", "pay rent", "Tue 05 09:00"),
        ("wake the kids tomorrow morning at 6", "wake the kids", "Wed 30 06:00"),
        ("say good morning to her at 7 am", "say good morning to her", "Wed 30 07:00"),
        ("read chapter 7", None, ""),
        ("watch the 9 o'clock news", None, ""),
        ("go to the 5 pm meeting", None, ""),
        ("check the oven at 6, 6:15 and 6:30", None, ""),
        ("call mom at the station", None, ""),
        ("text dad about the 5th", None, ""),
        ("say good morning", None, ""),
    ],
)
def test_the_end_of_a_sentence(said: str, what: str | None, moment: str) -> None:
    found = split_time(said, NOW)
    if what is None:
        assert found is None
    else:
        assert found is not None
        assert (found[0], f"{found[1].at:%a %d %H:%M}") == (what, moment)


@pytest.mark.parametrize(
    ("said", "args"),
    [
        ("remind me to call mom at 7 in the morning", {"message": "call mom", "due": "30 07:00"}),
        ("remind me to call at twenty to eight", {"message": "call", "due": "29 19:40"}),
        ("remind me tomorrow morning at 7 to call mom", {"message": "call mom", "due": "30 07:00"}),
        ("remind me tonight to lock the door", {"message": "lock the door", "due": "29 20:00"}),
        ("remind me to lock the door 9 tonight", {"message": "lock the door", "due": "29 21:00"}),
        ("set an alarm for half past six tomorrow", {"message": "Alarm", "due": "30 06:30"}),
        ("wake me up at twenty to six", {"message": "Wake up", "due": "30 05:40"}),
        ("set an alarm for 6 in the evening", {"message": "Alarm", "due": "29 18:00"}),
        ("shut down the pc at 11 tonight", {"action": "shut_down", "due": "29 23:00"}),
        ("restart at half past nine", {"action": "restart", "due": "29 21:30"}),
    ],
)
def test_what_a_request_makes_of_it(said: str, args: dict[str, str]) -> None:
    call = everyday_call(said, NOW)
    assert call is not None
    due = parse_at(call[1]["at"], NOW)
    assert f"{due:%d %H:%M}" == args.pop("due")
    assert args.items() <= call[1].items()


def test_every_night_at_ten_is_in_the_evening() -> None:
    call = everyday_call("remind me every night at 10 to lock the door", NOW)
    assert call is not None
    assert parse_at(call[1]["at"], NOW).hour == 22
    call = everyday_call("remind me every morning at 7 to stretch", NOW)
    assert call is not None
    assert parse_at(call[1]["at"], NOW).hour == 7


@pytest.mark.parametrize(
    ("start", "begins", "all_day"),
    [
        ("half past six tomorrow", datetime(2026, 12, 30, 18, 30), False),
        ("7 in the morning tomorrow", datetime(2026, 12, 30, 7, 0), False),
        ("twenty to five on friday", datetime(2027, 1, 1, 16, 40), False),
        ("friday 10 to 1", datetime(2027, 1, 1, 10, 0), False),
        ("tomorrow", datetime(2026, 12, 30), True),
    ],
)
def test_the_calendar_reads_them_too(start: str, begins: datetime, all_day: bool) -> None:
    found = parse_when(start, "", NOW)
    assert (found.start, found.all_day) == (begins, all_day)


def test_ten_to_one_in_a_calendar_is_three_hours() -> None:
    assert parse_when("friday 10 to 1", "", NOW).end == datetime(2027, 1, 1, 13, 0)
    assert parse_at("ten to one", NOW) == datetime(2026, 12, 30, 0, 50)


def test_numbers_in_words() -> None:
    assert digits("six thirty five") == "6 35"
    assert digits("twenty five to eight") == "25 to 8"
    assert digits("seventy and eighty one") == "70 and 81"
    assert digits("call them") == "call them"
    assert clock_words("at seven forty five pm") == "7:45 pm"


@pytest.mark.parametrize(
    ("said", "day", "name"),
    [
        ("christmas", "2027-12-25", "Christmas"),
        ("easter", "2027-03-28", "Easter"),
        ("the 15th", "2027-01-15", ""),
        ("friday", "2027-01-01", ""),
        ("29 february", "2028-02-29", ""),
        ("15 august 1947", "1947-08-15", ""),
        ("february 29, 2024", "2024-02-29", ""),
        ("the end of february", "2027-02-28", ""),
        ("29 february 2027", None, ""),
        ("31 april", None, ""),
        ("someday", None, ""),
    ],
)
def test_which_day(said: str, day: str | None, name: str) -> None:
    found = day_named(said, NOW)
    assert (found and (found[0].isoformat(), found[1])) == (day and (day, name))
