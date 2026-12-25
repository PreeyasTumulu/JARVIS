"""The notetaker: press a key, talk or sit in a call, press it again, and the notes are written.

It listens to two things apart from each other: your microphone ("You") and what the PC plays
("Them"), so the notes know who said what without any voice recognition. Each is cut at its
pauses, transcribed by the same local Whisper as everything else (behind your commands and
dictation, never before them), and appended to a Markdown file as it goes, so a crash loses at
most the last sentence. At the end the local model writes the summary and the to-do list on top.

A few words with nobody else talking are not a meeting. They go into today's notes, like "note
that ..." does. No sound is ever stored, only text, in your own Documents folder (ADR-118).
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Protocol

import numpy as np
from rapidfuzz import fuzz

from jarvis.config import NotesSettings
from jarvis.core.events import EventBus, NotesChanged
from jarvis.core.meeting_notes import THEM, YOU, Line, Notes, render
from jarvis.voice.audio import FRAME_MS, Audio
from jarvis.voice.stt import Transcript

log = logging.getLogger(__name__)

SPEECH = 0.5
PAUSE_MS = 640  # a pause this long ends a piece
LEAD_IN_FRAMES = 4  # and this much from before the first speech goes with it
MIN_SPEECH_FRAMES = 3  # shorter is a cough or a key
LONGEST_S = 20.0  # someone talking on and on: cut at the quietest moment of the last seconds
LOOK_BACK_FRAMES = 50
ECHO_ALIKE = 72  # your microphone hears your speakers: the same words twice are one
ECHO_WINDOW_S = 6.0
MEMO_WORDS = 60  # up to this much, said by you alone, is a note and not a meeting
QUIET_STOP_S = 900.0  # nobody has said anything for this long: the meeting is over
WATCH_S = 5.0


class Transcribes(Protocol):
    def transcribe(
        self, audio: Audio, *, dictation: bool = False, draft: bool = False, urgent: bool = True
    ) -> Transcript: ...


class Detects(Protocol):
    def load(self) -> None: ...
    def probability(self, frame: Audio) -> float: ...
    def reset(self) -> None: ...


class PlaysSound(Protocol):
    error: Exception | None

    def start(self, on_frame: Callable[[Audio], None]) -> bool: ...
    def stop(self) -> None: ...


Summarize = Callable[[list[Line]], Awaitable[Notes | None]]
Say = Callable[[str], Awaitable[None]]


@dataclass(frozen=True)
class Piece:
    who: str
    began: float  # time of day
    audio: Audio


class Track:
    """One source of sound, cut into pieces at its pauses."""

    def __init__(self, who: str) -> None:
        self.who = who
        self._before: deque[Audio] = deque(maxlen=LEAD_IN_FRAMES)
        self._frames: list[Audio] = []
        self._chances: list[float] = []
        self._began = 0.0
        self._speech = 0
        self._quiet = 0

    def feed(self, frame: Audio, chance: float, now: float) -> Piece | None:
        if not self._frames:
            if chance < SPEECH:
                self._before.append(frame)
                return None
            self._began = now - len(self._before) * FRAME_MS / 1000
            self._frames = list(self._before)
            self._chances = [0.0] * len(self._before)
            self._before.clear()
            self._speech = self._quiet = 0
        self._frames.append(frame)
        self._chances.append(chance)
        self._speech += chance >= SPEECH
        self._quiet = 0 if chance >= SPEECH else self._quiet + 1
        if self._quiet * FRAME_MS >= PAUSE_MS:
            return self.flush()
        if len(self._frames) * FRAME_MS >= LONGEST_S * 1000:
            return self._split()
        return None

    def flush(self) -> Piece | None:
        """What there is, when it is worth transcribing."""
        frames, self._frames = self._frames, []
        self._chances = []
        if not frames or self._speech < MIN_SPEECH_FRAMES:
            return None
        return Piece(self.who, self._began, np.concatenate(frames))

    def _split(self) -> Piece:
        recent = self._chances[-LOOK_BACK_FRAMES:]
        cut = len(self._frames) - len(recent) + int(np.argmin(recent)) + 1
        piece = Piece(self.who, self._began, np.concatenate(self._frames[:cut]))
        self._frames, self._chances = self._frames[cut:], self._chances[cut:]
        self._began += cut * FRAME_MS / 1000
        self._speech = sum(chance >= SPEECH for chance in self._chances)
        return piece


@dataclass
class Session:
    title: str
    began: float
    path: Path
    heard_pc: bool = False
    remark: str = ""
    lines: list[Line] = field(default_factory=list)
    last_speech: float = 0.0


@dataclass(frozen=True)
class Finished:
    """What became of a recording."""

    path: Path | None
    title: str
    notes: Notes | None = None
    memo: str = ""


def file_name(began: datetime, title: str) -> str:
    words = " ".join(re.sub(r"[^\w\s.-]", " ", title).split())[:60].strip(" .")
    return f"{began:%Y-%m-%d %H%M} {words or 'Notes'}.md"


def free_path(path: Path) -> Path:
    """The path, or the same with a number when there is one already."""
    for number in range(2, 1000):
        if not path.exists():
            return path
        path = path.with_name(f"{path.stem.removesuffix(f' ({number - 1})')} ({number}).md")
    return path


class NoteTaker:
    def __init__(
        self,
        settings: NotesSettings,
        stt: Transcribes,
        bus: EventBus,
        *,
        folder: Callable[[], Path],
        summarize: Summarize,
        save_memo: Callable[[str], Awaitable[None]],
        say: Say,
        detector: Callable[[], Detects],
        system_audio: Callable[[], PlaysSound] | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._cfg = settings
        self._stt = stt
        self._bus = bus
        self._folder = folder
        self._summarize = summarize
        self._save_memo = save_memo
        self._say = say
        self._detector = detector
        self._system_audio = system_audio
        self._clock = clock
        self._now: Session | None = None
        self._you, self._them = Track(YOU), Track(THEM)
        self._them_detector: Detects | None = None
        self._pc: PlaysSound | None = None
        self._pieces: asyncio.Queue[Piece | None] = asyncio.Queue()
        self._worker: asyncio.Task[None] | None = None
        self._watcher: asyncio.Task[None] | None = None
        self._writing: set[asyncio.Task[Finished]] = set()
        self._lock = asyncio.Lock()
        self.on_change: Callable[[], Awaitable[None]] | None = None  # the microphone's owner
        self.is_jarvis_talking: Callable[[], bool] = lambda: False
        self.paused = False  # the PC is locked: whoever is in the room is not in the meeting

    @property
    def active(self) -> bool:
        return self._now is not None

    @property
    def folder(self) -> Path:
        return self._folder()

    async def toggle(self) -> None:
        """The hotkey and the tray."""
        if self.active:
            await self.stop()
        else:
            await self.start()

    async def start(self, title: str = "") -> bool:
        """Start listening. False when it already is."""
        async with self._lock:
            if self._now is not None:
                return False
            began = self._clock()
            path = free_path(self.folder / file_name(datetime.fromtimestamp(began), title))
            session = Session(title.strip(), began, path, last_speech=began)
            self._you, self._them = Track(YOU), Track(THEM)
            self._pieces = asyncio.Queue()
            self._now = session
            self._worker = asyncio.create_task(self._transcribe(session), name="notes")
            self._watcher = asyncio.create_task(self._watch(session), name="notes-watch")
            if self._system_audio is not None and self._cfg.system_audio:
                await self._listen_to_pc(session)
        log.info("Taking notes (the PC's sound: %s)", "yes" if session.heard_pc else "no")
        await self._changed(session, True)
        return True

    async def _listen_to_pc(self, session: Session) -> None:
        assert self._system_audio is not None
        loop = asyncio.get_running_loop()
        self._them_detector = self._detector()
        await asyncio.to_thread(self._them_detector.load)
        pc = self._system_audio()

        def on_frame(frame: Audio) -> None:  # on the sound's own thread
            if not loop.is_closed():
                loop.call_soon_threadsafe(self._heard_pc, session, frame)

        session.heard_pc = await asyncio.to_thread(pc.start, on_frame)
        if session.heard_pc:
            self._pc = pc
        else:
            session.remark = "The PC's sound could not be recorded, so only your side is here."

    async def stop(self) -> asyncio.Task[Finished] | None:
        """Stop listening at once. The notes are written in the background; the task returns
        them. None when nothing was running."""
        async with self._lock:
            session, self._now = self._now, None
            if session is None:
                return None
            pc, self._pc = self._pc, None
            if pc is not None:
                await asyncio.to_thread(pc.stop)
            for piece in (self._you.flush(), self._them.flush()):
                if piece is not None:
                    self._pieces.put_nowait(piece)
            self._pieces.put_nowait(None)
            if self._watcher is not None and self._watcher is not asyncio.current_task():
                self._watcher.cancel()
            worker = self._worker
            assert worker is not None
        await self._changed(session, False)
        task = asyncio.create_task(self._finish(session, worker), name="notes-write")
        self._writing.add(task)
        task.add_done_callback(self._writing.discard)
        return task

    async def close(self) -> None:
        """Jarvis is stopping: keep what there is, without waiting for a summary."""
        session = self._now
        if session is not None:
            task = await self.stop()
            if task is not None:
                task.cancel()
        for task in list(self._writing):
            task.cancel()
        await asyncio.gather(*self._writing, return_exceptions=True)

    async def _changed(self, session: Session, active: bool) -> None:
        if self.on_change is not None:
            await self.on_change()
        await self._bus.publish(NotesChanged(active=active, since=session.began))

    # Sound in

    def feed(self, frame: Audio, chance: float | None) -> None:
        """A microphone frame (on the event loop)."""
        self._add(self._now, self._you, frame, 1.0 if chance is None else chance)

    def _heard_pc(self, session: Session, frame: Audio) -> None:
        if session is not self._now or self._them_detector is None or self.paused:
            return
        if self.is_jarvis_talking():
            return  # Jarvis's own voice comes out of the same speakers
        self._add(session, self._them, frame, self._them_detector.probability(frame))

    def _add(self, session: Session | None, track: Track, frame: Audio, chance: float) -> None:
        if session is None or self.paused:
            return
        now = self._clock()
        if chance >= SPEECH:
            session.last_speech = now
        piece = track.feed(frame, chance, now)
        if piece is not None:
            self._pieces.put_nowait(piece)

    # Text out

    async def _transcribe(self, session: Session) -> None:
        while (piece := await self._pieces.get()) is not None:
            try:
                heard = await asyncio.to_thread(
                    self._stt.transcribe, piece.audio, dictation=True, urgent=False
                )
            except Exception:
                log.exception("A piece of the notes could not be transcribed")
                continue
            line = Line(piece.began, piece.who, heard.text)
            if not line.text or self._is_echo(session, line):
                continue
            session.lines.append(line)
            await asyncio.to_thread(self._append, session, line)

    @staticmethod
    def _is_echo(session: Session, line: Line) -> bool:
        """The other side of a call comes out of your speakers and back in through your
        microphone. The PC's own sound is the clean copy, so the microphone's is left out."""
        for index in range(len(session.lines) - 1, max(-1, len(session.lines) - 12), -1):
            other = session.lines[index]
            if other.who == line.who or abs(other.at - line.at) > ECHO_WINDOW_S:
                continue
            alike = fuzz.token_set_ratio(other.text.casefold(), line.text.casefold())
            if alike >= ECHO_ALIKE and min(len(other.text), len(line.text)) >= 8:
                if line.who == YOU:
                    return True
                del session.lines[index]  # the microphone's copy came first
        return False

    def _append(self, session: Session, line: Line) -> None:
        """Blocking. The file as it grows; it is written again, in order, at the end."""
        path = session.path
        path.parent.mkdir(parents=True, exist_ok=True)
        new = not path.exists()
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            if new:
                handle.write(f"# {session.title or 'Notes'} (still listening)\n\n")
            handle.write(f"**{datetime.fromtimestamp(line.at):%H:%M} {line.who}:** {line.text}\n\n")

    async def _finish(self, session: Session, worker: asyncio.Task[None]) -> Finished:
        try:
            await worker
            return await self._write_up(session)
        except Exception:
            log.exception("The notes could not be finished")
            await self._say("I couldn't finish the notes. What was said is still in the file.")
            return Finished(session.path, session.title)

    async def _write_up(self, session: Session) -> Finished:
        lines = session.lines
        if not lines:
            await asyncio.to_thread(session.path.unlink, missing_ok=True)
            await self._say("I didn't hear anything to write down.")
            return Finished(None, session.title)
        text = " ".join(line.text for line in sorted(lines, key=lambda line: line.at))
        alone = all(line.who == YOU for line in lines)
        if alone and not session.title and len(text.split()) <= MEMO_WORDS:
            await self._save_memo(text)
            await asyncio.to_thread(session.path.unlink, missing_ok=True)
            await self._say("Noted.")
            return Finished(None, "", memo=text)

        # First the transcript as it is, so nothing depends on the model.
        await asyncio.to_thread(self._write, session, None, session.title or "Notes")
        notes = await self._summarize(lines) if self._cfg.summary else None
        title = session.title or (notes.title if notes else "") or "Notes"
        if self._cfg.summary and notes is None:
            session.remark = f"{session.remark} No summary: the local model did not answer.".strip()
        path = await asyncio.to_thread(self._write, session, notes, title)
        await self._say(spoken(title, notes, wanted=self._cfg.summary))
        return Finished(path, title, notes)

    def _write(self, session: Session, notes: Notes | None, title: str) -> Path:
        """Blocking. The finished file, under the name of its title."""
        began = datetime.fromtimestamp(session.began)
        minutes = max(1, round((session.last_speech - session.began) / 60))
        content = render(
            session.lines,
            notes,
            title=title,
            began=began,
            minutes=minutes,
            heard_pc=session.heard_pc,
            remark=session.remark,
        )
        session.path.parent.mkdir(parents=True, exist_ok=True)
        draft = session.path.with_suffix(".tmp")
        draft.write_text(content, encoding="utf-8", newline="\n")
        draft.replace(session.path)
        wanted = session.path.with_name(file_name(began, title))
        if wanted != session.path and title != "Notes":
            wanted = free_path(wanted)
            session.path.rename(wanted)
            session.path = wanted
        return session.path

    async def _watch(self, session: Session) -> None:
        """Notes nobody stops: end when everyone has gone quiet, or after hours."""
        while session is self._now:
            await asyncio.sleep(WATCH_S)
            now = self._clock()
            quiet = now - session.last_speech >= QUIET_STOP_S and not self.paused
            if quiet or now - session.began >= self._cfg.max_hours * 3600:
                log.info("The notes ended by themselves")
                await self.stop()
                return


def spoken(title: str, notes: Notes | None, *, wanted: bool = True) -> str:
    """What to say when the notes are written. Not what is in them: others may be in the room."""
    if notes is None:
        why = " There is no summary, because the local model did not answer." if wanted else ""
        return f"The transcript is saved.{why}"
    count = len(notes.actions)
    tasks = f" with {count} action item{'s' if count != 1 else ''}" if count else ""
    return f"Your notes are ready{tasks}."
