"""New events and events that move, on Google Calendar's page (ADR-159). The page here is a
stand-in with the names that Google gives its fields."""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from jarvis.core.writing import event_call
from jarvis.platform.web_page import Part
from jarvis.tools.calendar.feed import Event, calendar_of, edit_id, parse_events
from jarvis.tools.calendar.when import NotATime, When, in_shape, parse_when, split_when, written_as
from tests.conftest import FakeChannel, FakeDesktop, Harness, MakeApp, reply

NOW = datetime(2026, 12, 29, 16, 40)  # a Tuesday


def add(title: str, start: str, **more: str) -> tuple[str, dict[str, str]]:
    return "add_event", {"title": title, "start": start, **more}


def move(event: str, start: str) -> tuple[str, dict[str, str]]:
    return "move_event", {"event": event, "start": start}


@pytest.mark.parametrize(
    ("said", "call"),
    [
        ("schedule a meeting tomorrow at 4", add("meeting", "tomorrow at 4")),
        (
            "schedule a call with ravi on monday from 3 to 4:30",
            add("call with ravi", "on monday from 3 to 4:30"),
        ),
        ("add dentist to my calendar on friday at 10", add("dentist", "on friday at 10")),
        ("add dentist on friday at 5 to my calendar", add("dentist", "on friday at 5")),
        (
            "create an event called project review on 3 january at 10 am",
            add("project review", "on 3 january at 10 am"),
        ),
        (
            "schedule a team meeting in the board room tomorrow morning at 9",
            add("team meeting", "tomorrow morning at 9", place="the board room"),
        ),
        ("add mom's birthday to my calendar on 14 march", add("mom's birthday", "on 14 march")),
        ("move the dentist to friday at 5", move("dentist", "friday at 5")),
        ("reschedule my review to 11", move("review", "11")),
        ("push the standup back to 10:30", move("standup", "10:30")),
        ("save the event", ("save_event", {})),
        ("schedule a meeting tomorrow", add("meeting", "tomorrow")),  # and at what time?
        ("set up a meeting at 4 with ravi", add("meeting with ravi", "at 4")),
        ("set up a call for 11 30 tomorrow", add("call", "11 30 tomorrow")),
        ("schedule an interview for the 5th at 2:30 pm", add("interview", "the 5th at 2:30 pm")),
        (
            "plan dinner at 8 tonight at paradise",
            add("dinner", "at 8 tonight", place="paradise"),
        ),
        (
            "schedule a 30 minute call with ravi tomorrow at 4",
            add("call with ravi", "tomorrow at 4", end="30 minute"),
        ),
        ("add my flight to the calendar on friday at 6 am", add("my flight", "on friday at 6 am")),
        ("schedule a meeting every monday at 10", add("meeting every", "monday at 10")),
        ("push the review by 30 minutes", move("review", "30 minutes later")),
        ("move the dentist an hour later", move("dentist", "an hour later")),
        ("bring the call forward by an hour", move("call", "an hour earlier")),
        ("move tomorrow's standup to 11", move("tomorrow's standup", "11")),
        ("make a call to mom at 5", None),
        ("schedule a meeting yesterday at 4", None),
        ("schedule a meeting next week at 4", None),
        ("put the meeting on speaker", None),
        ("push the review branch to origin at 5", None),
        ("set a reminder on my calendar for 5", None),
        ("schedule a meeting", None),
        ("what's on my calendar tomorrow", None),
        ("plan a trip to goa", None),
        ("move the screenshots to documents", None),
        ("change the volume to 40", None),
        ("change the font size to 12", None),
        ("move the slider to 5", None),
        ("add milk to the list", None),
        ("schedule a message to mom at 5", None),
        ("remind me to call mom at 5", None),
        ("book a table for two at 8", None),
        ("schedule spotify to close at 5", None),
    ],
)
def test_what_is_asked_of_the_calendar(said: str, call: Any) -> None:
    assert event_call(said) == call


@pytest.mark.parametrize(
    ("start", "end", "begins", "ends"),
    [
        ("tomorrow at 4", "", "2026-12-30 16:00", "2026-12-30 17:00"),
        ("on monday from 3 to 4:30", "", "2027-01-04 15:00", "2027-01-04 16:30"),
        ("friday at 10", "12", "2027-01-01 10:00", "2027-01-01 12:00"),
        ("friday from 10 to 1", "", "2027-01-01 10:00", "2027-01-01 13:00"),
        ("tomorrow at 1 pm", "2 hours", "2026-12-30 13:00", "2026-12-30 15:00"),
        ("3 january at 10 am for half an hour", "", "2027-01-03 10:00", "2027-01-03 10:30"),
        ("tomorrow at 9 for an hour and a half", "", "2026-12-30 09:00", "2026-12-30 10:30"),
        ("thursday at half past four", "", "2026-12-31 16:30", "2026-12-31 17:30"),
        ("tonight at 8", "", "2026-12-29 20:00", "2026-12-29 21:00"),
        ("at 3", "", "2026-12-30 15:00", "2026-12-30 16:00"),  # three is over today
        ("tuesday at 9", "", "2027-01-05 09:00", "2027-01-05 10:00"),  # and so is nine
        ("the 5th at 10", "", "2027-01-05 10:00", "2027-01-05 11:00"),
        ("friday 1 january at 10", "", "2027-01-01 10:00", "2027-01-01 11:00"),
        ("11 30 tomorrow", "30 minute", "2026-12-30 11:30", "2026-12-30 12:00"),
        ("2026-12-30T16:00", "2026-12-30T17:15", "2026-12-30 16:00", "2026-12-30 17:15"),
    ],
)
def test_days_and_times(start: str, end: str, begins: str, ends: str) -> None:
    when = parse_when(start, end, NOW)
    assert (f"{when.start:%Y-%m-%d %H:%M}", f"{when.end:%Y-%m-%d %H:%M}") == (begins, ends)


def test_a_whole_day_and_what_is_no_time() -> None:
    day = parse_when("14 march", "", NOW)
    assert (day.start.date().isoformat(), day.all_day) == ("2027-03-14", True)
    for words in ("today at 9", "soon", "30 february", "next week at 4", "4 days ago"):
        with pytest.raises(NotATime):
            parse_when(words, "", NOW)


def test_an_event_that_moves_keeps_what_was_not_said() -> None:
    was = When(datetime(2026, 12, 30, 10), datetime(2026, 12, 30, 10, 45))
    at_five = parse_when("5", "", NOW, keep=was)
    assert (at_five.start, at_five.end - at_five.start) == (
        datetime(2026, 12, 30, 17),
        timedelta(minutes=45),
    )
    assert parse_when("friday", "", NOW, keep=was).start == datetime(2027, 1, 1, 10)
    later = parse_when("an hour later", "", NOW, keep=was)
    assert (later.start.hour, later.end.hour, later.end.minute) == (11, 11, 45)
    assert parse_when("30 minutes earlier", "", NOW, keep=was).start == datetime(
        2026, 12, 30, 9, 30
    )


def test_the_words_before_the_time() -> None:
    assert split_when("lunch at home with 4 friends") == ("lunch at home with 4 friends", "")
    assert split_when("lunch with Ravi, friday at 1") == ("lunch with Ravi", "friday at 1")


def test_a_day_in_the_pages_own_writing() -> None:
    moment = datetime(2027, 1, 3, 16)
    for shown in (
        "Jan 3, 2027",
        "3 Jan 2027",
        "03/01/2027",
        "4:00pm",
        "16:00",
        "Sunday, January 3",
    ):
        shape = written_as(shown, moment)
        assert shape is not None, shown
    assert written_as("Jan 4, 2027", moment) is None
    assert in_shape(moment, "%I:%M%p") == "4:00pm"


class GoogleCalendar:
    """An event's page: its fields, what typing changes, and what Save does."""

    def __init__(self, desktop: FakeDesktop) -> None:
        self.desktop = desktop
        self.saved: list[dict[str, str]] = []
        self.opened: list[str] = []
        self.saves = self.takes_typing = True
        self.off = timedelta()  # the page shows another day than it was given
        self.events: dict[str, tuple[str, datetime, datetime]] = {}  # by the id of their page

    async def open_page(self, url: str, exe: str = "") -> bool:
        self.opened.append(url)
        said = {name: values[0] for name, values in parse_qs(urlsplit(url).query).items()}
        if said:
            first, last = (datetime.strptime(d, "%Y%m%dT%H%M%S") for d in said["dates"].split("/"))
            title = said["text"]
        else:
            title, first, last = self.events[url.rpartition("/")[2]]
        window = self.desktop.add("Google Calendar - Brave", "brave")
        self.desktop.foreground = self.window = window.hwnd
        self.desktop.windows.insert(0, self.desktop.windows.pop())  # in front
        self.desktop.addresses[window.hwnd] = url
        self.show(title, first + self.off, last + self.off, said.get("location", ""))
        self.desktop.on_button = self.save
        return True

    def show(self, title: str, first: datetime, last: datetime, place: str) -> None:
        self.now = (title, first, last, place)
        self.desktop.parts[self.window] = [
            Part("field", "Title", title),
            Part("field", "Start date", in_shape(first, "%b %d, %Y")),
            Part("field", "Start time", in_shape(first, "%I:%M%p")),
            Part("field", "End time", in_shape(last, "%I:%M%p")),
            Part("field", "End date", in_shape(last, "%b %d, %Y")),
            Part("field", "Add location", place),
            Part("button", "Save"),
        ]

    def save(self, hwnd: int) -> None:
        self.saved.append({p.name: p.value for p in self.desktop.parts[hwnd]})
        if self.saves:
            self.desktop.parts[hwnd] = [Part("text", "Event saved")]

    def typed(self, text: str) -> None:
        """What the page does when a new start is typed: the end moves along."""
        if not self.takes_typing:
            return
        title, first, last, place = self.now
        field = self.desktop.field[self.window]
        assert field is not None
        shape, unit = ("%b %d, %Y", "date") if "date" in field.name else ("%I:%M%p", "time")
        given = datetime.strptime(text, shape)
        new = (
            datetime.combine(given.date(), first.time())
            if unit == "date"
            else datetime.combine(first.date(), given.time())
        )
        self.show(title, new, new + (last - first), place)


@pytest.fixture
def google(desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch) -> GoogleCalendar:
    page = GoogleCalendar(desktop)
    monkeypatch.setattr("jarvis.tools.calendar.entry.open_page", page.open_page)
    monkeypatch.setattr("jarvis.platform.sendinput.type_unicode", page.typed)
    return page


def talk(make_app: MakeApp, *answers: str, yes: bool = True) -> Harness:
    channel = FakeChannel(confirm=yes, answers=list(answers))
    return make_app([reply("The model.")] * 4, channel=channel)


def tomorrow(hour: int, minute: int = 0) -> datetime:
    day = datetime.now().date() + timedelta(days=1)
    return datetime(day.year, day.month, day.day, hour, minute)


async def test_an_event_is_read_out_and_saved_after_a_yes(
    make_app: MakeApp, google: GoogleCalendar
) -> None:
    h = talk(make_app)
    result = await h.app.agent.run_turn("schedule a meeting tomorrow at 4")
    day = in_shape(tomorrow(16), "%b %d, %Y")
    (asked,) = h.channel.requests
    assert asked.summary == f'Save "Meeting" in Google Calendar: {day}, 4:00pm to 5:00pm'
    assert result.text == f"Meeting is in your calendar: {day}, 4:00pm to 5:00pm."
    assert len(google.saved) == 1


async def test_a_no_saves_nothing_and_save_it_asks_again(
    make_app: MakeApp, google: GoogleCalendar
) -> None:
    h = talk(make_app, yes=False)
    await h.app.agent.run_turn("schedule a meeting tomorrow at 4")
    await h.app.agent.run_turn("save it")
    assert len(h.channel.requests) == 2
    assert google.saved == []


async def test_a_page_with_another_day_is_left_to_you(
    make_app: MakeApp, google: GoogleCalendar
) -> None:
    google.off = timedelta(days=1)
    h = talk(make_app)
    result = await h.app.agent.run_turn("schedule a meeting tomorrow at 4")
    assert "press Save yourself" in result.text
    assert h.channel.requests == []


async def test_a_question_of_google_is_yours(make_app: MakeApp, google: GoogleCalendar) -> None:
    google.saves = False
    result = await talk(make_app).app.agent.run_turn("schedule a meeting tomorrow at 4")
    assert "still open" in result.text


async def test_a_time_that_is_over_is_asked_about(
    make_app: MakeApp, google: GoogleCalendar
) -> None:
    h = talk(make_app)
    await h.app.agent.run_turn("add dentist to my calendar on 30 february")
    assert google.opened == []
    assert h.channel.questions[0][0].endswith("When?")


def with_events(h: Harness, monkeypatch: pytest.MonkeyPatch, *events: Event) -> None:
    async def coming(start: datetime, end: datetime) -> list[Event]:
        return list(events)

    monkeypatch.setattr(h.app.services.calendar, "events", coming)


async def test_an_event_moves(
    make_app: MakeApp, google: GoogleCalendar, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, last = tomorrow(10), tomorrow(10, 45)
    google.events["abc"] = ("Dentist", first, last)
    h = talk(make_app)
    event = Event("Dentist", first.astimezone(), last.astimezone(), False, edit_id="abc")
    with_events(h, monkeypatch, event)
    result = await h.app.agent.run_turn("move the dentist to 5")
    assert google.opened == ["https://calendar.google.com/calendar/u/0/r/eventedit/abc"]
    assert google.saved[0]["Start time"] == "5:00pm"
    assert google.saved[0]["End time"] == "5:45pm"
    assert "5:00pm to 5:45pm" in h.channel.requests[0].summary
    assert result.text.startswith("Dentist is in your calendar")


async def test_which_one_is_moved(
    make_app: MakeApp, google: GoogleCalendar, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two with the same title: the hint decides, also when the call is prepared again."""
    h = talk(make_app)
    first, second = tomorrow(9), tomorrow(15)
    google.events = {
        "one": ("Standup", first, first + timedelta(minutes=15)),
        "two": ("Standup", second, second + timedelta(minutes=15)),
    }
    events = [
        Event(title, start.astimezone(), end.astimezone(), False, edit_id=page)
        for page, (title, start, end) in google.events.items()
    ]
    with_events(h, monkeypatch, *events)
    await h.app.agent.run_turn("move my 3 o'clock standup to 5")
    assert google.opened[-1].endswith("/two")
    await h.app.agent.run_turn("move the standup to 11")
    assert google.opened[-1].endswith("/one")
    result = await h.app.agent.run_turn("move my 4 o'clock standup to 5")
    assert "no event called" in result.text


async def test_what_is_missing_is_asked(make_app: MakeApp, google: GoogleCalendar) -> None:
    h = talk(make_app, "at 4")
    result = await h.app.agent.run_turn("schedule a meeting tomorrow")
    assert [question for question, _ in h.channel.questions] == ["What time is the meeting?"]
    assert "4:00pm to 5:00pm" in result.text
    repeats = await h.app.agent.run_turn("schedule a meeting every monday at 10")
    assert "not one that repeats" in repeats.text
    assert len(google.saved) == 1


async def test_a_page_that_takes_no_typing_is_left_to_you(
    make_app: MakeApp, google: GoogleCalendar, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, last = tomorrow(10), tomorrow(11)
    google.events["abc"], google.takes_typing = ("Dentist", first, last), False
    h = talk(make_app)
    event = Event("Dentist", first.astimezone(), last.astimezone(), False, edit_id="abc")
    with_events(h, monkeypatch, event)
    result = await h.app.agent.run_turn("move the dentist to 5")
    assert "couldn't change its time" in result.text
    assert google.saved == []


async def test_without_the_calendars_address_it_says_what_to_do(
    make_app: MakeApp, google: GoogleCalendar
) -> None:
    result = await talk(make_app).app.agent.run_turn("move the dentist to 5")
    assert "change the start time to 5 pm" in result.text
    assert google.opened == []


OWN = "@" + "google.com"  # how Google ends the names of its own events


def test_the_name_of_an_events_page() -> None:
    link = "https://calendar.google.com/calendar/ical/me%40example.com/private-0/basic.ics"
    assert calendar_of(link) == "me@example.com"
    assert calendar_of("https://outlook.example.com/calendar/ical/x/basic.ics") == ""
    ics = "\r\n".join(
        [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:x",
            "BEGIN:VEVENT",
            f"UID:one{OWN}",
            "SUMMARY:Dentist",
            "DTSTART:20270104T100000Z",
            "DTEND:20270104T110000Z",
            "END:VEVENT",
            "BEGIN:VEVENT",
            f"UID:many{OWN}",
            "SUMMARY:Standup",
            "DTSTART:20270104T090000Z",
            "DTEND:20270104T091500Z",
            "RRULE:FREQ=DAILY;COUNT=2",
            "END:VEVENT",
            "END:VCALENDAR",
            "",
        ]
    ).encode()
    start = datetime(2027, 1, 4, tzinfo=UTC)
    events = parse_events(ics, start, start + timedelta(days=3), "me@example.com")
    pages = [base64.urlsafe_b64decode(e.edit_id + "==").decode() for e in events]
    assert pages == [
        "many_20270104T090000Z me@example.com",
        "one me@example.com",
        "many_20270105T090000Z me@example.com",
    ]
    assert edit_id("one@example.com", None, "me@example.com") == ""
