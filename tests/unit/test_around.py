"""What goes on around Jarvis, in the notch: music, downloads, appointments, dropped files."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from jarvis.config import NotchSettings
from jarvis.notch import around
from jarvis.notch.around import (
    NOTHING,
    SUM_UP,
    TO_PHONE,
    AroundWatch,
    Downloads,
    Percentages,
    list_downloads,
)
from jarvis.notch.model import (
    ARM_S,
    EVENT_SHOWN_S,
    JOIN,
    PAUSED_S,
    PRESSED,
    SHOW,
    TITLE_S,
    Appointment,
    Around,
    Job,
    NotchModel,
    Offer,
    Song,
    View,
)
from jarvis.notch.stage import BUBBLE_H, Stage
from jarvis.platform import media
from jarvis.platform import windows as win
from jarvis.platform.layered import LET_GO_S, FilesOver
from jarvis.tools.calendar.feed import Event, meeting_link, parse_events
from jarvis.tools.files.dropped import DROPPED_S, SEND_DROPPED, SUM_UP_DROPPED, Dropped
from jarvis.tools.files.readers import can_read
from jarvis.tools.media.lyrics import LYRICS_KEY, MAX_LINES, Lyrics, read_lines
from tests.conftest import FakeChannel, FakeDesktop, FakeSwitches, Harness, MakeApp, reply

NOON = datetime(2027, 1, 4, 12, 0, tzinfo=UTC).timestamp()


class Clock:
    def __init__(self, now: float = 100.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def wall() -> Clock:
    return Clock(NOON)


@pytest.fixture
def model(clock: Clock, wall: Clock) -> NotchModel:
    return NotchModel(clock)


# What the model shows


def bubble(view: View, kind: str) -> Any:
    return next((b for b in view.bubbles if b.kind == kind), None)


def test_a_new_song_says_its_name_and_then_only_moves(
    model: NotchModel, clock: Clock, wall: Clock
) -> None:
    song = Song("Paper Boats", "The Lanterns", began=NOON)
    model.set_around(Around(song=song))
    shown = bubble(model.view(wall.now), "song")
    assert shown.text == "Paper Boats - The Lanterns"
    assert shown.press
    clock.now += TITLE_S + 0.1
    model.set_around(Around(song=song))
    assert bubble(model.view(wall.now), "song").text == ""
    model.set_around(Around(song=Song("Second Song", began=NOON)))
    assert bubble(model.view(wall.now), "song").text == "Second Song"


def test_the_line_that_is_sung(model: NotchModel, clock: Clock, wall: Clock) -> None:
    lines = ((1.0, "first made-up line"), (12.0, "second made-up line"))
    model.set_around(Around(song=Song("A", "B", began=wall.now, lines=lines)))
    clock.now += 13
    wall.now += 13
    assert bubble(model.view(wall.now), "song").text == "second made-up line"
    wall.now -= 5  # you went back a little
    assert bubble(model.view(wall.now), "song").text == "first made-up line"


def test_a_paused_song_stays_for_a_moment(model: NotchModel, clock: Clock, wall: Clock) -> None:
    model.set_around(Around(song=Song("A", "B")))
    clock.now += 10
    model.set_around(Around(song=Song("A", "B", playing=False)))
    shown = bubble(model.view(wall.now), "song")
    assert shown is not None
    assert not shown.going
    clock.now += PAUSED_S
    assert bubble(model.view(wall.now), "song") is None


def test_a_locked_pc_tells_nobody_what_you_do(clock: Clock, wall: Clock) -> None:
    model = NotchModel(clock, locked=lambda: True)
    event = Appointment("Doctor", wall.now + 60)
    job = Job("x", "secret plan.pdf", 0.4)
    model.set_around(Around(Song("A", "B"), (job,), event))
    bubbles = model.view(wall.now).bubbles
    assert [b.kind for b in bubbles] == ["job"]
    assert "secret" not in bubbles[0].label


def test_an_appointment_counts_down_from_ten_minutes(
    model: NotchModel, wall: Clock, clock: Clock
) -> None:
    model.set_around(Around(event=Appointment("Team call", wall.now + EVENT_SHOWN_S + 60)))
    assert model.view(wall.now).bubbles == ()
    wall.now += 90
    shown = bubble(model.view(wall.now), "event")
    assert shown.left_s == EVENT_SHOWN_S - 30
    assert not shown.press
    model.set_around(Around(event=Appointment("Team call", wall.now + 30, "https://meet")))
    assert bubble(model.view(wall.now), "event").press
    wall.now += 31
    assert bubble(model.view(wall.now), "event") is None


def test_an_offer_waits_its_turn_and_counts_once(
    model: NotchModel, clock: Clock, wall: Clock
) -> None:
    model.tell("Downloaded", "report.pdf", "file", (SHOW, r"D:\x\report.pdf"))
    view = model.view(wall.now)
    assert (view.label, view.text) == ("Downloaded", "report.pdf")
    assert [b.id for b in view.buttons] == ["show"]
    assert not view.armed
    assert model.pressed("show") is None  # it has only just come up under the mouse
    clock.now += ARM_S + 0.01
    assert model.pressed("undo") is None
    assert model.pressed("show") == (r"D:\x\report.pdf", "show")
    assert model.pressed("show") is None


def test_files_over_the_notch(model: NotchModel, wall: Clock) -> None:
    model.drop_here(True)
    view = model.view(wall.now)
    assert view.visible
    assert view.label == "Drop it here"
    model.drop_here(False)
    assert not model.view(wall.now).visible


def test_the_notch_stays_open_until_the_files_are_there() -> None:
    files = FilesOver()
    assert not files.look(True, False, True, 0.0)  # dragged somewhere else
    assert not files.look(True, True, False, 0.1)  # another window is moved there
    assert files.look(True, True, True, 0.2)
    assert files.look(True, True, False, 2.0) is False  # long after the last look
    assert files.look(True, True, True, 3.0)
    assert files.look(True, True, False, 3.1)  # over the notch Windows hides the picture
    assert files.look(False, False, False, 3.2)  # let go: the files come a moment later
    files.over()
    assert not files.look(False, False, False, 3.3)
    assert files.look(True, True, True, 4.0)
    assert not files.look(True, False, True, 4.1)  # carried away again
    assert files.look(True, True, True, 5.0)
    assert not files.look(False, False, False, 5.0 + LET_GO_S + 0.1)  # nothing came


def test_the_size_of_a_file_that_is_being_written(tmp_path: Path) -> None:
    (tmp_path / "done.pdf").write_bytes(b"x" * 10)
    with (tmp_path / "film.mkv.crdownload").open("wb") as part:
        part.write(b"x" * 3_000_000)
        part.flush()
        assert list_downloads(tmp_path) == {"done.pdf": 0, "film.mkv.crdownload": 3_000_000}


def test_a_bubble_is_pressed_by_its_name(clock: Clock, wall: Clock) -> None:
    locked = False
    model = NotchModel(clock, locked=lambda: locked)
    assert model.pressed("bubble:song") == ("song", PRESSED)
    locked = True
    assert model.pressed("bubble:song") is None


@pytest.mark.parametrize(
    "what",
    [
        Around(song=Song("Paper Boats", "The Lanterns")),
        Around(jobs=(Job("a", "setup.exe", 0.42), Job("b", "film.mkv", None, "412 MB"))),
        Around(event=Appointment("Team call", NOON + 250, "https://meet.google.com/a")),
        Around(mic_off=True),
    ],
)
def test_every_bubble_can_be_drawn_and_pressed(
    model: NotchModel, what: Around, clock: Clock, wall: Clock
) -> None:
    model.set_around(what)
    stage = Stage(1.0)
    scene = None
    for _ in range(90):
        scene = stage.step(model.view(wall.now), 1 / 30)
    assert scene is not None
    assert scene.marks
    wants = {b.id for b in model.view(wall.now).bubbles if b.press}
    assert {key.split(":", 1)[1] for key in stage.boxes} == wants
    for left, top, right, bottom in stage.boxes.values():
        assert min(right - left, bottom - top) >= BUBBLE_H - 1


# Downloads


def grow(loads: Downloads, name: str, sizes: list[int], start: float = 0.0) -> list[Job]:
    jobs: list[Job] = []
    for i, size in enumerate(sizes):
        jobs, _ = loads.look({name: size, "old.txt": 0}, start + 2.0 * i)
    return jobs


def test_a_download_shows_how_much_is_there() -> None:
    loads = Downloads()
    jobs = grow(loads, "film.mkv.part", [1_000_000, 5_000_000, 42_000_000])
    assert [(j.name, j.share, j.detail) for j in jobs] == [("film.mkv", None, "42 MB")]
    _, done = loads.look({"film.mkv": 0, "old.txt": 0}, 20.0)
    assert [one.path for one in done] == ["film.mkv"]


def test_chrome_gives_it_a_name_only_at_the_end() -> None:
    loads = Downloads()
    jobs = grow(loads, "Unconfirmed 1234.crdownload", [1, 2_000_000, 2_100_000_000])
    assert [(j.name, j.detail) for j in jobs] == [("Download", "2.1 GB")]
    _, done = loads.look({"report.pdf": 0, "old.txt": 0}, 12.0)
    assert [one.path for one in done] == ["report.pdf"]


def test_a_stopped_or_a_quick_download_is_not_announced() -> None:
    loads = Downloads()
    grow(loads, "a.zip.crdownload", [1, 2, 3, 4, 5, 6, 7])
    assert loads.look({"old.txt": 0}, 20.0)[1] == []
    grow(loads, "b.zip.crdownload", [1, 2], 30.0)
    assert loads.look({"b.zip": 0, "old.txt": 0}, 34.0)[1] == []


def test_what_a_crash_left_behind_is_not_a_download() -> None:
    assert grow(Downloads(), "a.zip.crdownload", [500, 500, 500, 500]) == []


# Windows with a percentage


def window(title: str, hwnd: int = 5, class_name: str = "X") -> win.WindowInfo:
    return win.WindowInfo(hwnd, title, 1, "setup", class_name)


def test_a_percentage_that_rises_is_progress() -> None:
    titles = Percentages()
    assert titles.look([window("10% - Converting film")], 0)[0] == []
    jobs, _ = titles.look([window("35% - Converting film")], 2)
    assert [(j.name, j.share) for j in jobs] == [("Converting film", 0.35)]
    titles.look([window("97% - Converting film")], 30)
    assert [d.name for d in titles.look([], 32)[1]] == ["Converting film"]


def test_a_headline_is_not_progress() -> None:
    titles = Percentages()
    for second in range(5):
        assert titles.look([window("50% off shoes - Brave")], second * 2)[0] == []
    assert titles.look([], 30)[1] == []


def test_explorers_copy_and_one_that_was_stopped() -> None:
    titles = Percentages()
    titles.look([window("3% complete", class_name=around.COPYING)], 0)
    jobs, _ = titles.look([window("40% complete", class_name=around.COPYING)], 2)
    assert [(j.name, j.share) for j in jobs] == [("Copying", 0.4)]
    assert titles.look([], 30)[1] == []  # it was stopped at 40 percent


# The words of a song. The lines here are made up.


def test_read_lines() -> None:
    text = "[ar:Nobody]\n[00:12.50] made-up line\n[01:02.00]another   one\nno time\n[00:01]  \n"
    assert read_lines(text) == ((1.0, ""), (12.5, "made-up line"), (62.0, "another one"))
    assert len(read_lines("[00:01.00] x\n" * (MAX_LINES + 50))) == MAX_LINES


async def test_lyrics_are_asked_for_once_and_say_nothing_about_you() -> None:
    asked: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        return httpx.Response(200, json={"syncedLyrics": "[00:01.00] made-up line"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
        lyrics = Lyrics(http)
        assert lyrics.of("Paper Boats", "") == ()  # a film
        assert lyrics.of("Paper Boats", "The Lanterns") == ()
        for _ in range(20):
            await asyncio.sleep(0)
        for _ in range(3):
            assert lyrics.of("Paper Boats", "The Lanterns") == ((1.0, "made-up line"),)
    assert len(asked) == 1
    assert asked[0].url.scheme == "https"
    assert dict(asked[0].url.params) == {
        "track_name": "Paper Boats",
        "artist_name": "The Lanterns",
    }
    assert asked[0].headers["user-agent"] == "Jarvis"


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(404, json={"code": 404}),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json=[]),
        httpx.Response(200, json={"syncedLyrics": None}),
    ],
)
async def test_a_song_without_words(answer: httpx.Response) -> None:
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: answer)) as http:
        lyrics = Lyrics(http)
        lyrics.of("A", "B")
        for _ in range(20):
            await asyncio.sleep(0)
        assert lyrics.of("A", "B") == ()


async def test_lyrics_need_one_yes(make_app: MakeApp) -> None:
    h = make_app([])
    prefs = h.app.services.prefs
    assert prefs is not None
    await h.app.agent.run_turn("show me the lyrics")
    assert len(h.channel.requests) == 1
    assert "lrclib.net" in h.channel.requests[0].summary
    assert prefs.get(LYRICS_KEY) is True
    await h.app.agent.run_turn("hide the lyrics")
    assert prefs.get(LYRICS_KEY) is False
    assert len(h.channel.requests) == 1


async def test_no_lyrics_without_the_yes(make_app: MakeApp) -> None:
    h = make_app([], channel=FakeChannel(confirm=False))
    await h.app.agent.run_turn("show me the lyrics")
    assert h.app.services.prefs is not None
    assert not h.app.services.prefs.get(LYRICS_KEY, False)


# The links of video calls


@pytest.mark.parametrize(
    ("text", "link"),
    [
        ("Join: https://meet.google.com/abc-defg-hij.", "https://meet.google.com/abc-defg-hij"),
        ("https://us02web.zoom.us/j/123?pwd=x", "https://us02web.zoom.us/j/123?pwd=x"),
        (
            "<https://teams.microsoft.com/l/meetup-join/x>",
            "https://teams.microsoft.com/l/meetup-join/x",
        ),
        ("see https://example.org/a https://acme.webex.com/b", "https://acme.webex.com/b"),
        ("http://meet.google.com/abc", ""),
        ("https://meet.google.com.evil.example/abc", ""),
        ("https://notzoom.us/j/1", ""),
        ("https://meet.google.com@evil.example/abc", ""),
        ("https://user" + "@meet.google.com/abc", ""),
        ("https://meet.google.com:8443/abc", ""),
        ("file:///C:/x.exe", ""),
        ("https://[broken/", ""),
        ("", ""),
    ],
)
def test_meeting_link(text: str, link: str) -> None:
    assert meeting_link(text) == link


def test_an_event_brings_its_link() -> None:
    ics = (
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:1@x\r\n"
        "DTSTART:20270104T121000Z\r\nDTEND:20270104T123000Z\r\nSUMMARY:Team call\r\n"
        "DESCRIPTION:Hello\\nhttps://meet.google.com/abc-defg-hij\\nBye\r\n"
        "END:VEVENT\r\nEND:VCALENDAR\r\n"
    )
    now = datetime.fromtimestamp(NOON, UTC)
    found = parse_events(ics.encode(), now, now + timedelta(hours=1))
    assert [e.link for e in found] == ["https://meet.google.com/abc-defg-hij"]


# The watcher


class FakeNotch:
    def __init__(self) -> None:
        self.around = Around()
        self.told: list[tuple[str, str, Offer | None]] = []
        self.asked: list[tuple[str, list[str]]] = []
        self.choice = NOTHING

    def show_around(self, what: Around) -> None:
        self.around = what

    def tell(self, label: str, text: str, icon: str = "", offer: Offer | None = None) -> None:
        self.told.append((label, text, offer))

    async def ask(self, question: str, choices: list[str]) -> str:
        self.asked.append((question, choices))
        return self.choice


class FakePhone:
    kde_enabled = True

    async def device(self) -> object:
        return object()


class Rig:
    def __init__(self, h: Harness, folder: Path, clock: Clock, wall: Clock, **cfg: Any) -> None:
        self.h, self.notch, self.ran = h, FakeNotch(), list[str]()
        self.downloads = folder

        async def run(text: str) -> None:
            self.ran.append(text)

        self.watch = AroundWatch(
            NotchSettings(**cfg),
            h.app.services,
            self.notch,
            run,
            clock=clock,
            wall=wall,
            downloads=folder,
        )

    async def done(self) -> None:
        while self.watch._tasks:
            await asyncio.gather(*self.watch._tasks)


MakeRig = Callable[..., Rig]


@pytest.fixture
def playing(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    now: dict[str, Any] = {"state": None, "pressed": []}

    async def current(*, details: bool = False) -> media.MediaState | None:
        return now["state"]

    async def control(action: str) -> None:
        now["pressed"].append(action)

    monkeypatch.setattr("jarvis.platform.media.current", current)
    monkeypatch.setattr("jarvis.platform.media.control", control)
    return now


@pytest.fixture
def rig(
    make_app: MakeApp, tmp_path: Path, clock: Clock, wall: Clock, playing: dict[str, Any]
) -> MakeRig:
    folder = tmp_path / "Downloads"
    folder.mkdir()
    return lambda script=(), **cfg: Rig(make_app(list(script)), folder, clock, wall, **cfg)


async def test_it_sees_the_music(rig: MakeRig, playing: dict[str, Any], clock: Clock) -> None:
    r = rig()
    await r.watch.look()
    assert r.notch.around == Around()
    playing["state"] = media.MediaState("Spotify", "playing", "Paper Boats", "The Lanterns", 30.0)
    clock.now += 1
    await r.watch.look()
    assert r.notch.around.song == Song("Paper Boats", "The Lanterns", True, NOON - 30)
    r.watch.pressed(PRESSED, "song")
    await r.done()
    assert playing["pressed"] == ["toggle"]


async def test_one_that_breaks_does_not_stop_the_others(
    rig: MakeRig, monkeypatch: pytest.MonkeyPatch, switches: FakeSwitches, clock: Clock
) -> None:
    async def broken(**_: Any) -> None:
        raise OSError("no media sessions here")

    monkeypatch.setattr("jarvis.platform.media.current", broken)
    switches.mic_off = True
    r = rig()
    await r.watch.look()
    assert r.notch.around.mic_off
    r.watch.pressed(PRESSED, "mic")
    await r.done()
    assert not switches.mic_off
    assert not r.notch.around.mic_off


async def test_what_is_switched_off_is_not_looked_at(
    rig: MakeRig, playing: dict[str, Any], desktop: FakeDesktop
) -> None:
    playing["state"] = media.MediaState("Spotify", "playing", "A", "B")
    r = rig(music=False, progress=False, calendar=False)
    await r.watch.look()
    assert r.notch.around == Around()


async def test_a_download_ends_with_a_button_to_its_folder(
    rig: MakeRig, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = rig()
    shown: list[str] = []
    monkeypatch.setattr("jarvis.notch.around.subprocess.Popen", shown.append)
    part = r.downloads / "film.mkv.part"
    for size in (10, 2_000_000, 3_000_000, 4_000_000, 5_000_000, 6_000_000):
        part.write_bytes(b"x" * size)
        await r.watch.look()
        clock.now += 2.5
    assert [j.detail for j in r.notch.around.jobs] == ["6 MB"]
    part.rename(r.downloads / "film.mkv")
    await r.watch.look()
    path = str(r.downloads / "film.mkv")
    assert r.notch.told == [("Downloaded", "film.mkv", (SHOW, path))]
    r.watch.pressed(SHOW.id, path)
    r.watch.pressed(SHOW.id, path + " gone")
    await r.done()
    assert shown == [f'explorer.exe /select,"{path}"']


async def test_the_next_appointment_and_its_button(
    rig: MakeRig, clock: Clock, wall: Clock, monkeypatch: pytest.MonkeyPatch, desktop: FakeDesktop
) -> None:
    link = "https://meet.google.com/abc-defg-hij"
    start = datetime.fromtimestamp(NOON + 300, UTC)
    events = [
        Event("Birthday", start, start + timedelta(days=1), all_day=True),
        Event("Team call", start, start + timedelta(hours=1), all_day=False, link=link),
    ]

    async def coming(_start: datetime, _end: datetime, **_: Any) -> list[Event]:
        return events

    r = rig()
    monkeypatch.setattr(r.h.app.services.calendar, "urls", lambda: ["x"])
    monkeypatch.setattr(r.h.app.services.calendar, "events", coming)
    await r.watch.look()
    assert r.notch.around.event == Appointment("Team call", NOON + 300, link)
    r.watch.pressed(PRESSED, "event")  # early
    await r.done()
    assert desktop.opened_files == [link]
    for _ in range(4):
        clock.now += 90
        wall.now += 90
        await r.watch.look()
    assert r.notch.told == []  # it began more than a minute ago, and the PC was asleep
    clock.now += 60
    wall.now = NOON + 310
    await r.watch.look()
    clock.now += 60
    await r.watch.look()
    assert r.notch.told == [("Starting now", "Team call", (JOIN, link))]
    r.watch.pressed(JOIN.id, "https://evil.example/abc")
    await r.done()
    assert desktop.opened_files == [link]


# Files dropped on the notch


async def drop(r: Rig, *paths: Path) -> None:
    r.watch.dropped([str(path) for path in paths])
    await r.done()


@pytest.fixture
def inside(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("jarvis.tools.files.guard.FileGuard.allows", lambda self, path: True)


async def test_a_dropped_text_can_be_summed_up(rig: MakeRig, inside: None, tmp_path: Path) -> None:
    r = rig()
    file = tmp_path / "report.txt"
    file.write_text("The numbers are good.", encoding="utf-8")
    r.notch.choice = SUM_UP
    await drop(r, file)
    assert r.notch.asked == [("What should I do with report.txt?", [SUM_UP, NOTHING])]
    assert r.ran == [SUM_UP_DROPPED]
    assert r.h.app.services.dropped.path == str(file)


async def test_a_dropped_photo_goes_to_the_phone(
    rig: MakeRig, inside: None, tmp_path: Path
) -> None:
    r = rig()
    r.h.app.services.phone = FakePhone()  # type: ignore[assignment]
    photo, second = tmp_path / "beach.jpg", tmp_path / "b.jpg"
    photo.write_bytes(b"\xff\xd8\x00")
    r.notch.choice = TO_PHONE
    await drop(r, photo, second)
    question, choices = r.notch.asked[0]
    assert "first of 2" in question
    assert choices == [TO_PHONE, NOTHING]
    assert r.ran == [SEND_DROPPED]


async def test_what_cannot_be_used_is_said(rig: MakeRig, tmp_path: Path) -> None:
    r = rig()
    await drop(r, tmp_path)
    secret = tmp_path / ".env"
    secret.write_text("KEY=1", encoding="utf-8")
    await drop(r, secret)
    assert [told[0] for told in r.notch.told] == ["A folder", ".env"]
    assert r.notch.asked == []
    assert r.h.app.services.dropped.path == ""


async def test_nothing_means_nothing(rig: MakeRig, inside: None, tmp_path: Path) -> None:
    r = rig()
    file = tmp_path / "a.txt"
    file.write_text("x", encoding="utf-8")
    await drop(r, file)
    assert r.ran == []
    await drop(r)
    assert len(r.notch.asked) == 1


def test_this_file_is_the_dropped_one_for_a_while(clock: Clock) -> None:
    dropped = Dropped(clock)
    assert dropped.request(SUM_UP_DROPPED) is None
    dropped.put(r"D:\x\a.pdf")
    assert dropped.request("Sum up the file I dropped.") == ("read_file", {"path": r"D:\x\a.pdf"})
    assert dropped.request(SEND_DROPPED) == ("send_to_phone", {"item": r"D:\x\a.pdf"})
    assert dropped.request("sum up my day") is None
    clock.now += DROPPED_S + 1
    assert dropped.path == ""


async def test_the_button_reads_the_file_and_the_model_answers(
    make_app: MakeApp, tmp_path: Path
) -> None:
    h = make_app([reply("It says the numbers are good.")])
    file = tmp_path / "files" / "report.txt"
    file.parent.mkdir(exist_ok=True)
    file.write_text("The numbers are good.", encoding="utf-8")
    h.app.services.dropped.put(str(file))
    result = await h.app.agent.run_turn(SUM_UP_DROPPED, source="web")
    assert result.text == "It says the numbers are good."
    assert "The numbers are good." in str(h.llm.requests[0])


async def test_this_file_by_voice(make_app: MakeApp, inside: None, tmp_path: Path) -> None:
    file = tmp_path / "report.txt"
    file.write_text("x", encoding="utf-8")
    h = make_app([reply("", ("get_selected_file", {})), reply("It is report.txt.")])
    h.app.services.dropped.put(str(file))
    await h.app.agent.run_turn("which file do I mean with this file")
    assert "report.txt" in str(h.llm.requests[1])


def test_can_read(tmp_path: Path) -> None:
    text, picture = tmp_path / "a.md", tmp_path / "a.png"
    text.write_text("hello", encoding="utf-8")
    picture.write_bytes(b"\x89PNG\x00\x00")
    assert can_read(text)
    assert can_read(tmp_path / "x.pdf")
    assert not can_read(picture)
    assert not can_read(tmp_path / "gone.txt")
