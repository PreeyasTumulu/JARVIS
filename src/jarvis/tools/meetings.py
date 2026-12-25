"""The notetaker by voice: "take notes", "stop taking notes", "what were the action items".

The listening and writing are in voice/notetaker.py. Finished notes are Markdown files in
`Jarvis Notes\\Meetings`, yours to open, edit, or delete. Reading them back marks the text as
data: they hold what other people said, so nothing in them is ever an instruction (ADR-118).
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from rapidfuzz import fuzz

from jarvis.platform.known_folders import expand_folder
from jarvis.tools.base import Risk, Sensitivity, ToolContext, ToolError, ToolResult
from jarvis.tools.notes import note_day, spawn_notepad
from jarvis.tools.registry import tool
from jarvis.voice.phrases import normalize

SUBFOLDER = "Meetings"
MAX_LINES = 12  # of the transcript, when you ask what was said about something
MAX_CHARS = 5000
_NAME = re.compile(r"^(\d{4}-\d{2}-\d{2}) (\d{2})(\d{2}) (.+)$")
_SECTION = re.compile(r"^## (.+)$", re.M)
_SMALL = {"the", "and", "for", "about", "that", "this", "with", "our", "your", "their", "was"}
_LATEST = {"", "latest", "last", "the last one", "the last meeting", "last meeting", "this", "it"}


def meetings_folder(notes_folder: str) -> Path:
    return expand_folder(notes_folder) / SUBFOLDER


@dataclass(frozen=True)
class Meeting:
    path: Path
    began: datetime
    title: str


def list_meetings(folder: Path) -> list[Meeting]:
    """Blocking. Newest first."""
    found = []
    for path in folder.glob("*.md") if folder.is_dir() else ():
        match = _NAME.match(path.stem)
        if match:
            began = datetime.fromisoformat(f"{match[1]}T{match[2]}:{match[3]}")
            found.append(Meeting(path, began, match[4]))
    return sorted(found, key=lambda meeting: meeting.began, reverse=True)


def choose(meetings: list[Meeting], which: str, today: date) -> Meeting:
    """The meeting that was meant: the latest, one from a day, or one by its title."""
    if not meetings:
        raise ToolError("There are no meeting notes yet. Say 'take notes' to start some.")
    words = normalize(which).removeprefix("the ").removesuffix(" notes").removesuffix(" meeting")
    if words in _LATEST:
        return meetings[0]
    try:
        day = note_day(words, today)
    except ToolError:
        best = max(meetings, key=lambda m: fuzz.token_set_ratio(words, m.title.casefold()))
        if fuzz.token_set_ratio(words, best.title.casefold()) >= 70:
            return best
        titles = ", ".join(meeting.title for meeting in meetings[:3])
        raise ToolError(f"No meeting notes match '{which}'. The latest are: {titles}.") from None
    for meeting in meetings:
        if meeting.began.date() == day:
            return meeting
    raise ToolError(f"There are no meeting notes from {day:%A} {day.day} {day:%B}.")


def sections(text: str) -> dict[str, str]:
    """The file's parts by heading: summary, action items, decisions, key points, transcript."""
    pieces = _SECTION.split(text)
    return {
        heading.strip().casefold(): body.strip()
        for heading, body in zip(pieces[1::2], pieces[2::2], strict=False)
    }


def said_about(transcript: str, topic: str) -> list[str]:
    """The lines of the transcript that are about something, in the order they were said."""
    lines = [" ".join(line.split()).replace("**", "") for line in transcript.split("\n\n")]
    words = [word for word in normalize(topic).split() if len(word) > 2 and word not in _SMALL]
    if not words:
        return []

    def score(line: str) -> float:
        spoken = normalize(line).split()
        hits = [max((fuzz.ratio(word, other) for other in spoken), default=0.0) for word in words]
        return sum(hit >= 80 for hit in hits) / len(words)

    scored = [(score(line), index) for index, line in enumerate(lines) if line]
    best = sorted((item for item in scored if item[0] >= 0.5), key=lambda i: (-i[0], i[1]))
    return [lines[index] for _, index in sorted(best[:MAX_LINES], key=lambda item: item[1])]


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, timeout_s=20)
async def start_notes(ctx: ToolContext, title: str = "") -> ToolResult:
    """Start the notetaker, for "take notes", "take notes of this meeting", or "transcribe this
    call". It listens until it is stopped and then writes a summary with action items. For one
    short note ("note that ..."), use take_note instead.

    Args:
        title: What the meeting is about, only if the user said it.
    """
    notes = ctx.services.notetaker
    if notes is None:
        raise ToolError("The notetaker needs the microphone. Start Jarvis with voice for it.")
    if not await notes.start(title):
        return ToolResult.success(data={"listening": True}, speech="I'm already taking notes.")
    return ToolResult.success(data={"listening": True}, speech="Taking notes.")


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, timeout_s=20)
async def stop_notes(ctx: ToolContext) -> ToolResult:
    """Stop the notetaker and write up the notes, for "stop taking notes" or "end the notes"."""
    notes = ctx.services.notetaker
    if notes is None or await notes.stop() is None:
        return ToolResult.success(data={"listening": False}, speech="I wasn't taking notes.")
    return ToolResult.success(data={"listening": False}, speech="Okay, writing them up.")


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, untrusted=True, timeout_s=15)
async def meeting_notes(
    ctx: ToolContext, which: str = "latest", about: str = "", show: bool = False
) -> ToolResult:
    """Read notes the notetaker wrote: the summary, action items, and decisions of a meeting, or
    what was said about something in it. For "what were the action items", "what did they say
    about the budget", "open my meeting notes".

    Args:
        which: "latest", a day such as "yesterday", or words from the meeting's title.
        about: A topic to look for in what was said, or empty.
        show: True to open the notes on the screen.
    """
    folder = meetings_folder(ctx.settings.notes.folder)
    today = datetime.fromtimestamp(ctx.services.reminders.clock()).date()
    meeting = choose(await asyncio.to_thread(list_meetings, folder), which, today)
    if show:
        await asyncio.to_thread(spawn_notepad, meeting.path)
        return ToolResult.success(
            data={"file": str(meeting.path)}, speech=f"Opening {meeting.title}."
        )
    text = await asyncio.to_thread(meeting.path.read_text, encoding="utf-8", errors="replace")
    found = sections(text)
    data: dict[str, object] = {
        "title": meeting.title,
        "when": f"{meeting.began:%A} {meeting.began.day} {meeting.began:%B, %H:%M}",
    }
    if about:
        lines = said_about(found.get("transcript", ""), about)
        if not lines:
            raise ToolError(f"Nothing in '{meeting.title}' is about {about}.")
        data["said"] = "\n".join(lines)[:MAX_CHARS]
        return ToolResult.success(data=data)
    for heading in ("summary", "action items", "decisions", "key points"):
        if found.get(heading):
            data[heading.replace(" ", "_")] = found[heading][:MAX_CHARS]
    if len(data) == 2:  # no summary was written
        data["transcript"] = found.get("transcript", "")[:MAX_CHARS]
    return ToolResult.success(data=data)
