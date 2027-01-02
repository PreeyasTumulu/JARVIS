"""Typed events and a tiny async pub/sub bus. The CLI, web UI, and TTS subscribe to these."""

from __future__ import annotations

import inspect
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from jarvis.core.channel import ConfirmationRequest

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class TurnStarted:
    turn_id: str
    text: str
    source: str


@dataclass(frozen=True)
class ModelReplied:
    turn_id: str
    model: str
    latency_ms: int
    tool_calls: int


@dataclass(frozen=True)
class ToolCallStarted:
    turn_id: str
    call_id: str
    tool: str
    args: dict[str, Any]
    risk: str


@dataclass(frozen=True)
class ConfirmationRequested:
    turn_id: str
    request: ConfirmationRequest


@dataclass(frozen=True)
class ConfirmationResolved:
    turn_id: str
    request_id: str
    decision: str  # confirmed, denied, timeout, or cancelled
    via: str | None = None  # the channel that answered


@dataclass(frozen=True)
class ToolCallFinished:
    turn_id: str
    call_id: str
    tool: str
    decision: str
    ok: bool
    summary: str
    duration_ms: int


@dataclass(frozen=True)
class StepsChanged:
    """The steps of a job as they happen (ADR-165): what is done, what is happening, what comes
    next. Each event holds the whole list. The one at `at` is running; when `at` is the length of
    the list, all of them are done.

    A plan can change half way, so what comes next is what Jarvis means to do, not a promise."""

    turn_id: str
    steps: tuple[str, ...]
    at: int


@dataclass(frozen=True)
class AgentStateChanged:
    """Which graph node a turn is in, and the UI state it maps to (core/graph.py, ADR-083).

    States follow LiveKit's agent vocabulary (thinking, speaking) plus Jarvis's own
    awaiting_confirmation and running_tool.
    """

    turn_id: str
    node: str  # route, think, guard, gate, await_confirmation, execute, respond
    state: str  # thinking, awaiting_confirmation, running_tool, responding


@dataclass(frozen=True)
class AssistantMessage:
    turn_id: str
    text: str
    can_undo: bool = False  # "undo that" would take back everything this turn did
    about: str = ""  # it was done in the background: which request that was (ADR-176)


@dataclass(frozen=True)
class TurnFinished:
    turn_id: str
    status: str
    latency_ms: int
    timings: dict[str, int] | None = None


@dataclass(frozen=True)
class VoiceStateChanged:
    state: str  # idle, listening, transcribing, thinking, speaking, awaiting_answer
    detail: str = ""


@dataclass(frozen=True)
class TranscriptHeard:
    text: str
    audio_ms: int
    stt_ms: int


@dataclass(frozen=True)
class TranscriptPartial:
    text: str  # what Whisper has so far, shown while you speak; never acted on


@dataclass(frozen=True)
class DictationDraft:
    """Dictated words so far, for the notch on this screen only. Never sent to API clients."""

    text: str


@dataclass(frozen=True)
class VoiceLevel:
    level: float  # 0 to 1, how loud the microphone is while recording; the audio itself stays here


@dataclass(frozen=True)
class NotificationsArrived:
    count: int
    apps: tuple[str, ...]  # app names only; the text stays in the database (private)


@dataclass(frozen=True)
class ReminderDue:
    reminder_id: int
    kind: str  # timer or reminder
    text: str  # what Jarvis says


@dataclass(frozen=True)
class Announcement:
    """Something Jarvis says on its own, outside a command (the end of a focus session)."""

    source: str
    text: str


@dataclass(frozen=True)
class NotesChanged:
    """The notetaker started or stopped listening. Shown wherever Jarvis shows anything, because
    a microphone that records a meeting must never be a surprise."""

    active: bool
    since: float  # time of day it started


@dataclass(frozen=True)
class HandsFreeChanged:
    """Hands-free listening went on or off (ADR-127). Shown wherever Jarvis shows anything, for
    the same reason as the notetaker."""

    active: bool


@dataclass(frozen=True)
class ReadAloud:
    """A sentence to read aloud while Jarvis learns your voice (ADR-172): this one of so many. It
    stays on the screen while you say it. Empty when that is over."""

    text: str
    at: int
    of: int


@dataclass(frozen=True)
class GuideChanged:
    """Something to try saying in the first minute (ADR-175): this one of so many, and how to say
    it. Shown while nothing else is. Empty when that is over."""

    text: str
    at: int
    of: int
    how: str


@dataclass(frozen=True)
class Task:
    turn_id: str
    name: str  # the first words of the request
    seconds: float  # how long it has been running


@dataclass(frozen=True)
class TasksChanged:
    """What goes on in the background now, the oldest first (ADR-176)."""

    tasks: tuple[Task, ...]


Event = (
    TurnStarted
    | TasksChanged
    | GuideChanged
    | ModelReplied
    | ToolCallStarted
    | ConfirmationRequested
    | ConfirmationResolved
    | ToolCallFinished
    | StepsChanged
    | AgentStateChanged
    | AssistantMessage
    | TurnFinished
    | VoiceStateChanged
    | TranscriptHeard
    | TranscriptPartial
    | DictationDraft
    | VoiceLevel
    | ReminderDue
    | Announcement
    | NotificationsArrived
    | NotesChanged
    | HandsFreeChanged
    | ReadAloud
)
Handler = Callable[[Event], Awaitable[None] | None]


class EventBus:
    def __init__(self) -> None:
        self._handlers: list[Handler] = []

    def subscribe(self, handler: Handler) -> Callable[[], None]:
        self._handlers.append(handler)
        return lambda: self._handlers.remove(handler)

    async def publish(self, event: Event) -> None:
        for handler in list(self._handlers):
            try:
                result = handler(event)
                if inspect.isawaitable(result):
                    await result
            except Exception:
                # A broken subscriber must never break the agent.
                log.exception("Event handler failed for %s", type(event).__name__)
