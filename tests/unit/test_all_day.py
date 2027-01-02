"""Everyday requests that no model is needed for (ADR-193): what each sentence means, and the tools
that came with them."""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from jarvis.core.all_day import completed, missing, small_answer
from jarvis.core.events import EventBus
from jarvis.platform import pc
from jarvis.storage.db import Database
from jarvis.tools.base import ToolContext
from jarvis.tools.data.units import unit_of
from jarvis.tools.system import reminders as reminders_module
from jarvis.tools.system.reminders import (
    Reminder,
    Reminders,
    ReminderScheduler,
    ReminderStore,
    match_reminders,
    say_often,
)
from jarvis.tools.system.repeat import Every, parse_every, saved_every
from tests.conftest import (
    FakeBin,
    FakeChannel,
    FakeDesktop,
    FakeWeb,
    Harness,
    MakeApp,
    ToolCall,
    fake_apps,
)
from tests.meant import Said, as_args, load, want
from tests.unit.test_meant import routed

LIST = load("all_day")
TUESDAY = datetime(2026, 12, 29, 15, 56)


async def call(h: Harness, tool: str, **args: Any) -> Any:
    ctx = ToolContext(h.app.settings, h.channel, h.app.services, "s", "t")
    return await h.app.agent.executor.run(ToolCall("c1", tool, json.dumps(args)), ctx)


async def says(h: Harness, tool: str, **args: Any) -> str:
    outcome = await call(h, tool, **args)
    assert outcome.result.ok, outcome.result.error
    return str(outcome.result.speech)


async def fails(h: Harness, tool: str, **args: Any) -> str:
    outcome = await call(h, tool, **args)
    assert not outcome.result.ok
    return str(outcome.result.error)


@pytest.mark.parametrize("said", LIST, ids=lambda said: said.name)
async def test_what_it_means(said: Said, make_app: MakeApp, desktop: FakeDesktop) -> None:
    found, _ = await routed(said, make_app, desktop)
    if said.wanted == "model":
        assert found is None, found
        return
    assert found is not None
    meant = found.meant
    if said.wanted in ("ask", "reply"):
        assert meant is not None
        assert not meant.calls
        assert bool(meant.question) == (said.wanted == "ask")
        assert bool(meant.reply) == (said.wanted == "reply")
        return
    calls = meant.calls if meant else ((found.name, as_args(found.arguments)),)
    wanted = [want(part) for part in said.wanted.split(" + ")]
    assert len(calls) == len(wanted)
    assert all(one.fits(*call) for one, call in zip(wanted, calls, strict=True)), calls


# What was left out


@pytest.mark.parametrize(
    ("said", "question", "answer", "whole"),
    [
        ("set a timer", "For how long?", "for ten minutes.", "set a timer for ten minutes"),
        ("set an alarm", "For what time?", "at seven", "set an alarm for seven"),
        ("wake me up tomorrow", "For what time?", "7 30", "set an alarm for tomorrow at 7 30"),
        ("make a new folder", "What should it be called?", "Trips", "make a folder called Trips"),
        ("take a note", "What should I write down?", "That was fun.", "note that That was fun."),
        ("open an app", "Which one?", "Notepad", "open Notepad"),
    ],
)
def test_a_missing_piece_is_asked_for(said: str, question: str, answer: str, whole: str) -> None:
    asks = missing(said)
    assert asks is not None
    assert asks[0] == question
    assert completed(asks[1], answer) == whole


async def test_the_answer_completes_the_command(make_app: MakeApp) -> None:
    h = make_app(channel=FakeChannel(answers=["for ten minutes"]))
    await h.app.agent.run_turn("set a timer")
    assert [question for question, _ in h.channel.questions] == ["For how long?"]
    assert [(r.kind, r.message) for r in h.app.services.reminders.pending()] == [
        ("timer", "10 minutes")
    ]
    assert h.llm.requests == []


async def test_small_talk_has_no_tool_and_no_model(make_app: MakeApp) -> None:
    h = make_app()
    result = await h.app.agent.run_turn("thank you")
    assert result.text in ("You're welcome.", "Any time.", "Gladly.")
    assert h.llm.requests == []
    assert not await h.app.agent.is_command("thank you")  # hands-free never answers to it
    assert small_answer("thank you for the music") is None


# Alarms and reminders that come back


class Clock:
    def __init__(self, now: datetime = TUESDAY) -> None:
        self.now = now.timestamp()

    def __call__(self) -> float:
        return self.now


class Scheduled:
    """A scheduler that runs for as long as the test does."""

    def __init__(self, clock: Clock, *, rings: bool = True) -> None:
        self.reminders = Reminders(Database(":memory:"), clock=clock)
        self.said: list[str] = []
        self.rung: list[str] = []
        self.stop = asyncio.Event()

        async def announce(text: str) -> None:
            self.said.append(text)

        async def ring(text: str, wanted: Callable[[], bool]) -> None:
            self.rung.append(text)
            while wanted() and not self.stop.is_set():  # noqa: ASYNC110
                await asyncio.sleep(0.01)

        self._scheduler = ReminderScheduler(
            self.reminders, EventBus(), announce, ring=ring if rings else None
        )

    async def __aenter__(self) -> Scheduled:
        self._task = asyncio.create_task(self._scheduler.run())
        return self

    async def __aexit__(self, *_: object) -> None:
        self.stop.set()
        self._task.cancel()
        await asyncio.gather(self._task, return_exceptions=True)

    async def until(self, done: Any) -> None:
        async with asyncio.timeout(3):
            while not done():  # noqa: ASYNC110
                await asyncio.sleep(0.01)


async def test_an_alarm_rings_and_a_timer_is_said_meanwhile() -> None:
    clock = Clock()
    async with Scheduled(clock) as running:
        running.reminders.add("alarm", "Alarm", clock.now)
        await running.until(lambda: running.rung)
        running.reminders.add("timer", "pasta", clock.now)
        await running.until(lambda: running.said)
    assert running.rung == ["It's 3:56 PM. This is your alarm."]
    assert running.said == ["Timer done: pasta."]


async def test_an_alarm_that_was_missed_is_only_said() -> None:
    clock = Clock()
    async with Scheduled(clock) as running:
        running.reminders.add("alarm", "Alarm", clock.now - 1200)
        await running.until(lambda: running.said)
    assert running.rung == []
    assert running.said == ["You missed an alarm at 3:36 PM."]


async def test_where_nothing_can_ring_an_alarm_is_said_three_times(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("jarvis.tools.system.reminders.SAID_PAUSE_S", 0)
    said: list[str] = []

    async def say(text: str) -> None:
        said.append(text)

    await say_often(say, "It's 7 AM.", lambda: True)
    assert said == ["It's 7 AM."] * 3
    await say_often(say, "It's 8 AM.", lambda: len(said) < 4)
    assert said[3:] == ["It's 8 AM."]


async def test_stop_the_alarm_ends_this_one_and_keeps_tomorrows(make_app: MakeApp) -> None:
    clock = Clock()
    async with Scheduled(clock) as running:
        h = make_app()
        h.app.services.reminders = running.reminders
        every_day = {"every": Every(days=tuple(range(7))).saved()}
        running.reminders.add("alarm", "Alarm", clock.now, every_day)
        await running.until(lambda: running.rung)
        assert running.reminders.ringing
        result = await h.app.agent.run_turn("stop the alarm")
        assert result.text == "Okay, it's off. The next one is tomorrow at 3:56 PM."
        await running.until(lambda: not running.reminders.ringing)
        assert len(running.reminders.pending()) == 1
        clock.now += 600  # later the same words mean the one that is set
        await h.app.agent.run_turn("cancel the alarm")
        assert running.reminders.pending() == []
        assert h.llm.requests == []


async def test_one_that_comes_back_is_there_again_after_it_went_off() -> None:
    clock = Clock()
    every_day = {"every": Every(days=tuple(range(7))).saved()}
    async with Scheduled(clock) as running:
        running.reminders.add("reminder", "take my pills", clock.now, every_day)
        await running.until(lambda: running.said)
        (again,) = running.reminders.pending()
    assert again.due == datetime(2026, 12, 30, 15, 56)
    assert again.every == Every(days=tuple(range(7)))


async def test_what_was_missed_is_not_made_up_for() -> None:
    clock = Clock()
    often = {"every": {"minutes": 30}}
    async with Scheduled(clock) as running:
        running.reminders.add("reminder", "stretch", clock.now - 5 * 3600, often)
        await running.until(lambda: [item.id for item in running.reminders.pending()] == [2])
        (again,) = running.reminders.pending()
        await asyncio.sleep(0.05)
    assert running.said == []  # nobody wants to hear ten times what was due while the PC was off
    assert again.due == datetime(2026, 12, 29, 16, 26)


@pytest.mark.parametrize(
    ("said", "every", "words"),
    [
        ("day", Every(days=tuple(range(7))), "every day"),
        ("every night", Every(days=tuple(range(7))), "every day"),
        ("weekday", Every(days=(0, 1, 2, 3, 4)), "on weekdays"),
        ("weekends", Every(days=(5, 6)), "on weekends"),
        ("week", Every(days=(1,)), "every Tuesday"),
        ("monday", Every(days=(0,)), "every Monday"),
        ("mondays", Every(days=(0,)), "every Monday"),
        ("friday and monday", Every(days=(0, 4)), "every Monday and Friday"),
        ("monday, wednesday, and friday", Every(days=(0, 2, 4)),
         "every Monday, Wednesday, and Friday"),
        ("30 minutes", Every(minutes=30), "every 30 minutes"),
        ("half hour", Every(minutes=30), "every 30 minutes"),
        ("two hours", Every(minutes=120), "every 2 hours"),
        ("hour", Every(minutes=60), "every hour"),
    ],
)  # fmt: skip
def test_how_often(said: str, every: Every, words: str) -> None:
    assert parse_every(said, TUESDAY) == every
    assert every.words() == words
    assert saved_every(every.saved()) == every


@pytest.mark.parametrize(
    "said", ["", "month", "second", "minute", "2 minutes", "3 days", "full moon"]
)
def test_how_often_it_cannot(said: str) -> None:
    assert parse_every(said, TUESDAY) is None


@pytest.mark.parametrize(
    "data", [None, {}, {"minutes": 1}, {"minutes": "5"}, {"days": []}, {"days": [7]}, {"days": "x"}]
)
def test_a_damaged_repeat_is_a_reminder_for_one_time(data: Any) -> None:
    assert saved_every(data) is None


async def test_setting_them(make_app: MakeApp) -> None:
    h = make_app()
    h.app.services.reminders.clock = Clock()
    h.app.services.reminders.running = True
    assert await says(h, "set_reminder", message="Alarm", at="7 am") == (
        "Alarm set for tomorrow at 7 AM. It rings if the PC is awake then."
    )
    assert await says(h, "set_reminder", message="Alarm", in_minutes=10) == (
        "Alarm set for 4:06 PM."
    )
    assert await says(h, "set_reminder", message="take my pills", at="9", every="day") == (
        "Reminder set for 9 PM, every day: take my pills."
    )
    assert await says(h, "set_reminder", message="stretch", every="30 minutes") == (
        "Reminder set for every 30 minutes: stretch."
    )
    assert await says(h, "set_reminder", message="call mom", at="8 am", every="weekday") == (
        "Reminder set for 8 AM, on weekdays: call mom."
    )
    first = await says(h, "list_reminders")
    assert first == "You have 5 timers and reminders. The next is your alarm, 4:06 PM."
    assert "every day, on some days" in await fails(h, "set_reminder", message="x", every="month")
    assert "at what time" in await fails(h, "set_reminder", message="x", every="day")


def test_which_one_is_meant() -> None:
    store = Reminders(Database(":memory:"), clock=Clock())
    for kind, message, at in (
        ("alarm", "Alarm", datetime(2026, 12, 30, 7, 0)),
        ("alarm", "Alarm", datetime(2026, 12, 29, 19, 0)),
        ("timer", "pasta", datetime(2026, 12, 29, 16, 5)),
        ("reminder", "call mom", datetime(2026, 12, 30, 9, 0)),
    ):
        store.add(kind, message, at.timestamp())
    pending = store.pending()

    def which(words: str) -> list[int]:
        return sorted(item.id for item in match_reminders(pending, words, TUESDAY))

    assert which("7 am alarm") == [1]
    assert which("my 7 pm alarm") == [2]
    assert which("7 alarm") == [1, 2]
    assert which("alarm") == which("all alarms") == [1, 2]
    assert which("pasta timer") == which("timer") == [3]
    assert which("the reminder at 9 am") == which("call mom") == [4]
    assert which("the alarm for tomorrow") == which("tomorrow morning at 7") == [1]
    assert which("half past four") == []
    assert which("five past four timer") == [3]
    assert which("alarm at 9") == [4]  # a reminder, and called an alarm
    assert which("dentist") == []


async def test_snooze_right_after_it_went_off(make_app: MakeApp) -> None:
    h = make_app()
    reminders, clock = h.app.services.reminders, Clock()
    reminders.clock = clock
    item = Reminder(1, "alarm", "Alarm", clock.now, clock.now)
    reminders.rang = item, clock.now - 30
    await h.app.agent.run_turn("snooze")
    (again,) = reminders.pending()
    assert (again.kind, again.due) == ("alarm", datetime(2026, 12, 29, 16, 6))
    await h.app.agent.run_turn("give me five more minutes")
    assert reminders.pending()[0].due == datetime(2026, 12, 29, 16, 1)
    assert h.llm.requests == []


# Ending the day


async def test_shutting_down_later_is_what_windows_counts_down(
    make_app: MakeApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    waits: list[int] = []
    monkeypatch.setattr(pc, "shut_down", waits.append)
    h = make_app()
    h.app.services.reminders.clock = Clock()
    assert await says(h, "power", action="shut_down", in_minutes=60) == (
        'Shutting down in 1 hour. Say "cancel the shutdown" to stop it.'
    )
    await says(h, "power", action="shut_down", at="11 pm")
    assert waits == [3600, 7 * 3600 + 4 * 60]
    assert [request.summary for request in h.channel.requests] == [
        "Shut down in 1 hour", "Shut down in 7 hours 4 minutes",
    ]  # fmt: skip
    assert "24 hours" in await fails(h, "power", action="shut_down", in_minutes=3000)


async def test_sleeping_later_asks_now_and_not_then(
    make_app: MakeApp, power_calls: list[str]
) -> None:
    h = make_app()
    reminders, clock = h.app.services.reminders, Clock()
    reminders.clock, reminders.running = clock, True
    assert await says(h, "power", action="sleep", in_minutes=30) == (
        "I'll put the PC to sleep at 4:26 PM."
    )
    assert power_calls == []
    (item,) = reminders.pending()
    h.channel.requests.clear()
    assert await h.app.run_scheduled(item) == "As you asked: Good night."
    assert power_calls == ["sleep"]
    assert h.channel.requests == []  # you said yes when it was planned


async def test_cancelling_also_takes_back_what_windows_does_not_count(
    make_app: MakeApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    def nothing() -> None:
        raise OSError("no shutdown was in progress")

    h = make_app()
    h.app.services.reminders.clock = Clock()
    monkeypatch.setattr(pc, "cancel_shutdown", nothing)
    assert "No restart or shutdown" in await fails(h, "power", action="cancel")
    await says(h, "power", action="sign_out", in_minutes=10)
    assert await says(h, "power", action="cancel") == "Cancelled. The PC stays on."
    assert h.app.services.reminders.pending() == []


async def test_signing_out_asks(make_app: MakeApp, power_calls: list[str]) -> None:
    h = make_app(channel=FakeChannel(confirm=False))
    await fails(h, "power", action="sign_out")
    assert power_calls == []
    (request,) = h.channel.requests
    assert request.summary == "Sign out of Windows"
    assert "unsaved work" in request.reason


# The recycle bin


async def test_the_bin_says_what_goes_and_always_asks(
    make_app: MakeApp, recycle_bin: FakeBin
) -> None:
    h = make_app(channel=FakeChannel(confirm=False))
    await fails(h, "empty_recycle_bin")
    (request,) = h.channel.requests
    assert request.summary == "Empty the recycle bin: 12 files and folders, 3.4 MB"
    assert recycle_bin.items == 12
    h = make_app()
    assert await says(h, "empty_recycle_bin") == "Done. That freed 3.4 MB."
    assert recycle_bin.items == 0
    assert "empty already" in await fails(h, "empty_recycle_bin")


async def test_a_bin_windows_does_not_empty(make_app: MakeApp, recycle_bin: FakeBin) -> None:
    recycle_bin.fails = OSError("Windows did not empty the recycle bin (0x5)")
    assert "did not empty" in await fails(make_app(), "empty_recycle_bin")


# Units


@pytest.mark.parametrize(
    ("amount", "one", "other", "said"),
    [
        (10, "km", "miles", "10 kilometers is 6.21 miles."),
        (350, "fahrenheit", "celsius", "350 degrees Fahrenheit is 176.67 degrees Celsius."),
        (-40, "c", "f", "-40 degrees Celsius is -40 degrees Fahrenheit."),
        (170, "cm", "feet", "170 centimeters is 5.58 feet, about 5 feet 7 inches."),
        (1, "gb", "mb", "1 gigabyte is 1,000 megabytes, and Windows counts 1,024 of them."),
        (2, "hours", "minutes", "2 hours is 120 minutes."),
        (5, "kg", "pounds", "5 kilograms is 11.02 pounds."),
    ],
)
async def test_converting(
    make_app: MakeApp, amount: float, one: str, other: str, said: str
) -> None:
    assert await says(make_app(), "convert_units", amount=amount, from_unit=one, to_unit=other) == (
        said
    )


async def test_what_does_not_convert(make_app: MakeApp) -> None:
    h = make_app()
    wrong = await fails(h, "convert_units", amount=5, from_unit="miles", to_unit="kilograms")
    assert "different things" in wrong
    unknown = await fails(h, "convert_units", amount=5, from_unit="bananas", to_unit="kg")
    assert "I don't know the unit 'bananas'" in unknown
    assert unit_of("degrees c") is unit_of("celsius")
    assert unit_of("") is None


# Windows and tabs


async def test_the_last_window_is_the_one_before(make_app: MakeApp, desktop: FakeDesktop) -> None:
    word = desktop.add("Letter - Word", "WINWORD")
    notes = desktop.add("Untitled - Notepad", "Notepad")
    desktop.windows.sort(key=lambda window: window.hwnd != notes.hwnd)  # Notepad is in front
    desktop.foreground = notes.hwnd
    h = make_app()
    said = await says(h, "focus_app", name="the last window")
    assert said.startswith("Switched to ")
    assert desktop.foreground == word.hwnd


async def test_there_is_no_other_window(make_app: MakeApp, desktop: FakeDesktop) -> None:
    desktop.add("Untitled - Notepad", "Notepad")
    assert "no other window" in await fails(make_app(), "focus_app", name="the last window")


async def test_closing_this_window_leaves_the_apps_others_open(
    make_app: MakeApp, desktop: FakeDesktop
) -> None:
    first = desktop.add("One - Notepad", "Notepad")
    second = desktop.add("Two - Notepad", "Notepad")
    desktop.foreground = second.hwnd
    desktop.windows.sort(key=lambda window: window.hwnd != second.hwnd)
    h = make_app()
    await h.app.agent.run_turn("close this window")
    assert [window.hwnd for window in desktop.windows] == [first.hwnd]
    assert h.llm.requests == []


async def test_a_private_window_is_asked_of_the_browser_itself(
    make_app: MakeApp, desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    started: list[tuple[str, str]] = []
    program = tmp_path / "brave.exe"
    monkeypatch.setattr("jarvis.tools.web.tabs.default_browser", lambda: "brave")
    monkeypatch.setattr("jarvis.tools.web.tabs.find_brave", lambda: program)

    def start(path: Path, flag: str) -> None:
        started.append((path.name, flag))
        desktop.add("New Private Tab - Brave", "brave")

    monkeypatch.setattr("jarvis.tools.web.tabs.start_with", start)
    h = make_app()
    cfg = h.app.settings.apps
    h.app.services.apps = fake_apps("Brave", process_names=cfg.process_names)
    said = await says(h, "browser_tab", action="private")
    assert started == [("brave.exe", "--incognito")]
    assert said.startswith("Opened a private window in Brave.")


# Weather, days, and places


@pytest.mark.parametrize(
    ("first", "days"),
    [
        ("2026-12-28", ["2027-01-02", "2027-01-03"]),  # Monday
        ("2027-01-02", ["2027-01-02", "2027-01-03"]),  # Saturday
        ("2027-01-03", ["2027-01-03"]),  # Sunday: what is left of it
    ],
)
async def test_the_weather_at_the_weekend(
    make_app: MakeApp, web: FakeWeb, first: str, days: list[str]
) -> None:
    start = datetime.fromisoformat(first)
    dates = [f"{datetime.fromordinal(start.toordinal() + ahead):%Y-%m-%d}" for ahead in range(7)]
    web.route("geocoding-api.open-meteo.com", {"results": [{
        "name": "Hyderabad", "latitude": 17.38, "longitude": 78.45, "country": "India",
    }]})  # fmt: skip
    web.route("api.open-meteo.com/v1/forecast", {
        "current": {"temperature_2m": 27, "apparent_temperature": 27, "weather_code": 0,
                    "relative_humidity_2m": 50, "wind_speed_10m": 5},
        "daily": {"time": dates, "weather_code": [0] * 7, "temperature_2m_max": [30] * 7,
                  "temperature_2m_min": [20] * 7, "precipitation_probability_max": [0] * 7},
    })  # fmt: skip
    outcome = await call(make_app(), "weather", place="Hyderabad", day="weekend")
    assert outcome.result.ok, outcome.result.error
    assert outcome.result.data["dates"] == days


async def test_the_time_elsewhere_and_other_days(make_app: MakeApp) -> None:
    h = make_app()
    h.app.services.reminders.clock = Clock()
    assert await says(h, "tell_time", day="christmas") == (
        "Christmas is on Saturday, 25 December 2027, 361 days from today."
    )
    assert await says(h, "tell_time", day="15 august 1947") == (
        "That's Friday, 15 August 1947, 28,991 days ago."
    )
    assert "I don't know which day 'someday' is" in await fails(h, "tell_time", day="someday")
    assert (await says(h, "tell_time", place="London")).endswith("in London.")


# Files


@pytest.fixture
def downloads(make_app: MakeApp, windows_folders: Callable[[str], Path]) -> tuple[Harness, Path]:
    folder = windows_folders("downloads")
    for age, name in enumerate(("half.pdf.crdownload", "~$open.docx", "photo.png", "bill.pdf")):
        path = folder / name
        path.write_bytes(b"x")
        os.utime(path, (1_700_000_000 - age * 60,) * 2)
    h = make_app()
    h.app.services.files.guard.roots = [folder.resolve()]
    return h, folder


@pytest.mark.parametrize(
    ("said", "name"),
    [
        ("the last file I downloaded", "photo.png"),
        ("my latest download", "photo.png"),
        ("the pdf I just downloaded", "bill.pdf"),
        ("the last document in my downloads", "bill.pdf"),
    ],
)
async def test_what_came_last(
    downloads: tuple[Harness, Path], desktop: FakeDesktop, said: str, name: str
) -> None:
    h, folder = downloads
    outcome = await call(h, "open_file", path=said)
    assert outcome.result.ok, outcome.result.error
    assert Path(json.loads(h.audit()[-1]["args_json"])["path"]) == (folder / name).resolve()


async def test_nothing_of_that_kind(downloads: tuple[Harness, Path]) -> None:
    h, _ = downloads
    assert "There is no video in your Downloads folder" in await fails(
        h, "open_file", path="the last video I downloaded"
    )


async def test_a_folder_of_windows_opens_by_its_name(downloads: tuple[Harness, Path]) -> None:
    h, folder = downloads
    outcome = await call(h, "open_file", path="my downloads folder")
    assert outcome.result.ok, outcome.result.error
    assert Path(json.loads(h.audit()[-1]["args_json"])["path"]) == folder.resolve()


async def test_the_newest_file_may_be_one_jarvis_never_touches(
    downloads: tuple[Harness, Path],
) -> None:
    h, folder = downloads
    (folder / "site-recovery-codes.txt").write_text("1234", encoding="utf-8")
    assert "Blocked" in await fails(h, "open_file", path="the last file I downloaded")


async def test_one_that_fails_stops_no_other(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reminders_module, "AGAIN_S", 0.05)
    clock = Clock()
    every_day = {"every": Every(days=tuple(range(7))).saved()}
    async with Scheduled(clock) as running:
        store, locked = running.reminders.store, 2
        really = store.finish

        def finish(reminder_id: int, *more: Any) -> None:
            nonlocal locked
            if reminder_id == 1 and locked:
                locked -= 1
                raise sqlite3.OperationalError("database is locked")
            really(reminder_id, *more)

        monkeypatch.setattr(store, "finish", finish)
        running.reminders.add("reminder", "take my pills", clock.now - 1, every_day)
        running.reminders.add("timer", "pasta", clock.now)
        await running.until(lambda: len(running.said) == 2)
        (again,) = running.reminders.pending()  # once, and not once for every try
    assert running.said == ["Timer done: pasta.", "Reminder: take my pills."]
    assert again.every == Every(days=tuple(range(7)))


async def test_one_that_cannot_be_read_stops_no_other() -> None:
    db = Database(":memory:")
    store = ReminderStore(db)
    store.add("timer", "eggs", 1, 1)
    store.add("reminder", "call Amma", 2, 1, {"phone": True})
    db.execute("UPDATE reminders SET action_json = '{half' WHERE message = 'eggs'")
    assert [item.message for item in store.pending()] == ["call Amma"]
