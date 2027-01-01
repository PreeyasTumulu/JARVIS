"""What goes on around Jarvis, for the notch: the music, downloads and copies, the next appointment,
a microphone that is off, and files you drop on it (Phase 59, ADR-185).

Everything is only looked at, on this PC: what Windows says is playing, the titles of windows, the
names in the Downloads folder, and the calendar you have set up. Nothing of it is kept, logged, or
given to a model. Only the words of a song come from the internet, and only after a yes
(tools/media/lyrics.py).
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import subprocess
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from jarvis.notch.model import JOIN, PRESSED, SHOW, Appointment, Around, Job, Offer, Song
from jarvis.platform import media, volume
from jarvis.platform import windows as win
from jarvis.platform.com import run_com
from jarvis.platform.known_folders import known_folder
from jarvis.tools.calendar.feed import CalendarError, meeting_link
from jarvis.tools.files.dropped import SEND_DROPPED, SUM_UP_DROPPED
from jarvis.tools.files.readers import can_read
from jarvis.tools.media.lyrics import LYRICS_KEY, Lyrics

if TYPE_CHECKING:
    from jarvis.config import NotchSettings
    from jarvis.services import Services

log = logging.getLogger(__name__)

LOOK_S = 1.0
JOBS_S, MIC_S, CALENDAR_S = 2.0, 2.0, 30.0
FEED_AGE_S = 900.0  # a calendar that was fetched this long ago is good enough for a bubble
PHONE_S = 3.0  # how long the card waits to know whether your phone is there
WORTH_SAYING_S = 10.0  # what was over sooner, you saw yourself
PARTS = (".crdownload", ".part", ".opdownload")  # Chrome, Brave and Edge; Firefox; Opera
COPYING = "OperationStatusWindow"  # the class of Explorer's window while it copies
_PERCENT = re.compile(r"(?<![\d.,])(100|\d{1,2})(?:[.,]\d+)? ?%")
_LEFTOVER = re.compile(r"^[\s\-:|,()\[\]]+|[\s\-:|,()\[\]]+$")

SUM_UP, TO_PHONE, NOTHING = "Sum it up", "Send to my phone", "Nothing"


class NotchLike(Protocol):
    def show_around(self, around: Around) -> None: ...
    def tell(self, label: str, text: str, icon: str = "", offer: Offer | None = None) -> None: ...
    async def ask(self, question: str, choices: list[str]) -> str: ...


@dataclass(frozen=True)
class Finished:
    name: str
    path: str = ""  # of a download


@dataclass
class _Seen:
    name: str
    since: float
    size: int = 0
    first: int = -1  # the first percentage
    now: int = -1


class Downloads:
    """Files that a browser is still writing. How big they will be, only the browser knows."""

    def __init__(self) -> None:
        self._parts: dict[str, _Seen] = {}
        self._files: set[str] = set()

    def look(self, listing: dict[str, int], now: float) -> tuple[list[Job], list[Finished]]:
        """`listing` is every name in the folder, with the size of those that are not done."""
        parts = {name: size for name, size in listing.items() if name.endswith(PARTS)}
        files = {name for name in listing if not name.endswith(PARTS)}
        new = files - self._files if self._parts else set()
        done: list[Finished] = []
        for name in [gone for gone in self._parts if gone not in parts]:
            seen = self._parts.pop(name)
            # A finished one gets its real name; one that you stopped only disappears.
            real = name.rsplit(".", 1)[0]
            final = real if real in new else min(new, default="")
            new.discard(final)
            if final and now - seen.since >= WORTH_SAYING_S:
                done.append(Finished(final, final))
        self._files = files
        jobs = []
        for name, size in parts.items():
            seen = self._parts.setdefault(name, _Seen(_download_name(name), now))
            seen.size = max(seen.size, size)
            if now > seen.since and size:  # left over from a crash, it does not grow
                if seen.now < 0 or size > seen.now:
                    seen.now, seen.first = size, seen.first + 1
                if seen.first > 0:
                    jobs.append(Job(name, seen.name, None, _megabytes(size)))
        return jobs, done


def _download_name(part: str) -> str:
    name = part.rsplit(".", 1)[0]
    return "Download" if name.startswith("Unconfirmed ") or not name else name


def _megabytes(size: int) -> str:
    if size >= 1_000_000_000:
        return f"{size / 1_000_000_000:.1f} GB"
    return f"{size / 1_000_000:.0f} MB"


class Percentages:
    """Windows with a percentage in the title that goes up: copies, installers, converters. One
    that stands still is somebody's headline."""

    def __init__(self) -> None:
        self._seen: dict[int, _Seen] = {}

    def look(self, windows: list[win.WindowInfo], now: float) -> tuple[list[Job], list[Finished]]:
        jobs, there = [], set()
        for window in windows:
            found = _PERCENT.search(window.title)
            if found is None:
                continue
            there.add(window.hwnd)
            value = int(found[1])
            name = _job_name(window, found)
            seen = self._seen.setdefault(window.hwnd, _Seen(name, now, first=value, now=value))
            if value < seen.now:  # it starts again, or it is something else
                seen.first = value
            seen.now = value
            if value > seen.first:
                jobs.append(Job(f"window {window.hwnd}", seen.name, value / 100))
        done = []
        for hwnd in [gone for gone in self._seen if gone not in there]:
            seen = self._seen.pop(hwnd)
            rose = seen.now > seen.first and seen.now >= 90
            if rose and now - seen.since >= WORTH_SAYING_S:
                done.append(Finished(seen.name))
        return jobs, done


def _job_name(window: win.WindowInfo, found: re.Match[str]) -> str:
    if window.class_name == COPYING:
        return "Copying"
    rest = _LEFTOVER.sub("", window.title[: found.start()] + window.title[found.end() :])
    return rest or window.exe or "Working"


def list_downloads(folder: Path) -> dict[str, int]:
    with os.scandir(folder) as entries:
        return {e.name: _size(e.path) if e.name.endswith(PARTS) else 0 for e in entries}


def _size(path: str) -> int:
    """Asked of the file itself: while one is being written, the folder still tells its old size."""
    try:
        return os.stat(path).st_size
    except OSError:
        return 0  # it got its real name this very moment


class AroundWatch:
    """Looks around once a second and tells the notch."""

    def __init__(
        self,
        settings: NotchSettings,
        services: Services,
        notch: NotchLike,
        run: Callable[[str], Awaitable[object]],
        *,
        lyrics: Lyrics | None = None,
        clock: Callable[[], float] = time.monotonic,
        wall: Callable[[], float] = time.time,
        downloads: Path | None = None,
    ) -> None:
        self._cfg = settings
        self._services = services
        self._notch = notch
        self._run = run  # a request, as if you had typed it
        self._lyrics = lyrics or Lyrics()
        self._clock = clock
        self._wall = wall
        self._folder = downloads
        self._downloads = Downloads()
        self._percentages = Percentages()
        self._around = Around()
        self._next: dict[str, float] = {}
        self._begun: set[tuple[str, float]] = set()  # appointments that were announced
        self._tasks: set[asyncio.Task[None]] = set()

    async def watch(self) -> None:
        while True:
            await self.look()
            await asyncio.sleep(LOOK_S)

    async def look(self) -> None:
        for name, every, wanted, work in (
            ("music", LOOK_S, self._cfg.music, self._music),
            ("jobs", JOBS_S, self._cfg.progress, self._jobs),
            ("mic", MIC_S, True, self._mic),
            ("calendar", CALENDAR_S, self._cfg.calendar, self._calendar),
        ):
            now = self._clock()
            if not wanted or now < self._next.get(name, float("-inf")):
                continue
            self._next[name] = now + every * 0.9
            try:
                await work()
            except Exception as exc:  # one that does not work here must not stop the others
                log.debug("The notch cannot show the %s: %s", name, type(exc).__name__)
                self._next[name] = now + 60
        self._notch.show_around(self._around)

    async def _music(self) -> None:
        state = await media.current(details=True)
        if state is None or state.status not in ("playing", "paused") or not state.title:
            self._around = replace(self._around, song=None)
            return
        lines: tuple[tuple[float, str], ...] = ()
        prefs = self._services.prefs
        if prefs is not None and prefs.get(LYRICS_KEY, False):
            lines = self._lyrics.of(state.title, state.artist)
        began = self._wall() - state.position_s
        song = Song(state.title, state.artist, state.status == "playing", began, lines)
        self._around = replace(self._around, song=song)

    async def _jobs(self) -> None:
        now = self._clock()
        folder = self._folder or known_folder("downloads")
        listing, windows = await asyncio.gather(
            asyncio.to_thread(list_downloads, folder), asyncio.to_thread(win.list_windows)
        )
        loading, loaded = self._downloads.look(listing, now)
        working, worked = self._percentages.look(windows, now)
        self._around = replace(self._around, jobs=tuple(loading + working))
        for one in loaded:
            path = str(folder / one.path)
            self._notch.tell("Downloaded", one.name, "file", (SHOW, path))
        for one in worked:
            self._notch.tell("Done", one.name, "file")

    async def _mic(self) -> None:
        off = await run_com(volume.microphone_muted)
        self._around = replace(self._around, mic_off=off)

    async def _calendar(self) -> None:
        calendar = self._services.calendar
        if not calendar.urls():
            return
        now = datetime.fromtimestamp(self._wall()).astimezone()
        try:
            events = await calendar.events(
                now - timedelta(minutes=2), now + timedelta(minutes=12), max_age_s=FEED_AGE_S
            )
        except CalendarError as exc:
            log.debug("The notch cannot read the calendar: %s", type(exc).__name__)
            return
        ahead = [e for e in events if not e.all_day and e.start > now]
        first = ahead[0] if ahead else None
        event = Appointment(first.title, first.start.timestamp(), first.link) if first else None
        self._around = replace(self._around, event=event)
        for one in events:
            key = one.title, one.start.timestamp()
            late = self._wall() - key[1]
            if one.all_day or not 0 <= late < CALENDAR_S * 2 or key in self._begun:
                continue
            self._begun.add(key)
            offer = (JOIN, one.link) if one.link else None
            self._notch.tell("Starting now", one.title, "calendar", offer)

    # What you press and drop. The notch calls these on the window's thread, so serve.py hands
    # them to the event loop.

    def pressed(self, button: str, about: str) -> None:
        self._do(self._press(button, about))

    def dropped(self, paths: list[str]) -> None:
        self._do(self._drop(paths))

    def _do(self, work: Awaitable[None]) -> None:
        task = asyncio.ensure_future(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _press(self, button: str, about: str) -> None:
        try:
            if button == SHOW.id:
                await asyncio.to_thread(_show_file, about)
            elif button == JOIN.id:
                await _join(about)
            elif button == PRESSED and about == "song":
                await media.control("toggle")
                self._next.pop("music", None)
            elif button == PRESSED and about == "mic":
                await run_com(volume.mute_microphones, False)
                self._next.pop("mic", None)
            elif button == PRESSED and about == "event" and self._around.event is not None:
                await _join(self._around.event.link)
        except Exception as exc:
            log.warning("The notch's %s did nothing (%s)", button, type(exc).__name__)
        await self.look()

    async def _drop(self, paths: list[str]) -> None:
        if not paths:
            return
        path = Path(paths[0])
        more = f" It is the first of {len(paths)}." if len(paths) > 1 else ""
        if await asyncio.to_thread(path.is_dir):
            self._notch.tell("A folder", "I can only take files.", "folder")
            return
        check = self._services.files.guard
        if not await asyncio.to_thread(lambda: check.allows(path.resolve(strict=False))):
            self._notch.tell(path.name, "I may not read files in that folder.", "file")
            return
        self._services.dropped.put(str(path))
        choices = [SUM_UP] if can_read(path) else []
        if await self._phone_there():
            choices.append(TO_PHONE)
        if not choices:
            self._notch.tell(path.name, 'I have it. Say what to do with "this file".', "file")
            return
        try:
            choice = await self._notch.ask(
                f"What should I do with {path.name}?{more}", [*choices, NOTHING]
            )
        except RuntimeError:  # the notch is closing
            return
        if choice in (SUM_UP, TO_PHONE):
            await self._run(SUM_UP_DROPPED if choice == SUM_UP else SEND_DROPPED)

    async def _phone_there(self) -> bool:
        phone = self._services.phone
        if phone is None or not phone.kde_enabled:
            return False
        try:
            async with asyncio.timeout(PHONE_S):
                return await phone.device() is not None
        except Exception as exc:  # KDE Connect is not running, or takes its time
            log.debug("No phone for the dropped file: %s", type(exc).__name__)
            return False


def _show_file(path: str) -> None:
    """Its folder, with the file selected."""
    if not Path(path).exists():
        raise FileNotFoundError(path)
    subprocess.Popen(f'explorer.exe /select,"{path}"')  # Explorer reads its own kind of quotes


async def _join(link: str) -> None:
    """Open a video call. The link comes from a calendar, which others can write into, so it is
    looked at once more: https only, and only the known services."""
    if meeting_link(link) == link and link:
        await asyncio.to_thread(os.startfile, link)
