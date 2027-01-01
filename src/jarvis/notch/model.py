"""What the notch shows: Jarvis's events in, one `View` out.

The model holds no pixels and starts no threads. Events arrive on the asyncio loop and the
window's thread asks for the view, so every access takes the lock. Time is passed in, which is
how the tests run a whole conversation in no time at all.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace

from jarvis.core.channel import ConfirmationRequest
from jarvis.core.events import (
    AgentStateChanged,
    Announcement,
    AssistantMessage,
    ConfirmationRequested,
    ConfirmationResolved,
    DictationDraft,
    Event,
    GuideChanged,
    HandsFreeChanged,
    NotesChanged,
    NotificationsArrived,
    ReadAloud,
    ReminderDue,
    StepsChanged,
    Task,
    TasksChanged,
    ToolCallFinished,
    ToolCallStarted,
    TranscriptHeard,
    TranscriptPartial,
    TurnFinished,
    TurnStarted,
    VoiceLevel,
    VoiceStateChanged,
)
from jarvis.core.hindi_letters import roman
from jarvis.notch.icons import TOOL_ICONS

ARM_S = 0.6  # a card's buttons ignore clicks this long, so a click meant for the app below
# (the notch covers the top of whatever you are using) cannot approve something you never read
HOLD_MIN_S, HOLD_MAX_S, HOLD_PER_CHAR_S = 2.5, 12.0, 0.055  # long enough to read the reply
HOLD_YES_S = 1.05  # how long the button of something final is held (ADR-164)
DRAIN_S = 0.4  # let go early and it empties, this fast from full
HOLD_FRAME_S = 0.1  # a picture that came late must not count as a second of holding
WHEEL_AFTER_S = 0.35  # a job that is over sooner only says how it went
UNDO_S = 6.0  # the Undo button, and any other offer, stays at least this long
NOTICE_S = 7.0
TIMER_SHOWN_S = 3600.0  # timers ending within this long get a bubble
EVENT_SHOWN_S = 600.0  # and an appointment that begins within this long
TITLE_S = 6.0  # a new song says its name this long, then only the bars go on
PAUSED_S = 20.0  # a paused song stays this long, to be started again with a click
MAX_BUBBLES = 3
MAX_NEWS = 3
ICON_S = 0.8  # a picture stays at least this long, however fast the tool was
CHECK_S = 0.8  # and then a check mark when it worked
NEWS_ICON_S = 2.0
GATHER_S = 1.6  # what you said stays readable this long and a little more for each letter; then
# the panel closes around the orb until there is something to say
MAX_TEXT = 220
MAX_STEP = 60
MAX_TAG = 18  # the small name over a number in a bubble
MAX_SONG = 60
LATEST_TEXT = 120
LOCKED_TEXT = "Unlock to see it."

LABELS = {
    "idle": "Jarvis",
    "listening": "Listening",
    "thinking": "Thinking",
    "tool": "Working",
    "confirm": "Your OK?",
    "speaking": "Jarvis",
    "done": "Done",
    "error": "Couldn't do that",
}
# Tool names as a person would say them; anything else is its own name with spaces.
TOOL_WORDS = {
    "look_at_screen": "Looking at your screen",
    "read_screen": "Reading your screen",
    "read_window_text": "Reading the window",
    "web_search": "Searching the web",
    "fetch_page": "Reading the page",
    "open_app": "Opening the app",
    "close_app": "Closing the app",
    "operate_app": "Working in the app",
    "work_across_apps": "Working in your apps",
    "send_whatsapp": "Sending the message",
    "play_spotify": "Finding the music",
    "type_text": "Typing",
    "improve_prompt": "Improving your prompt",
    "click": "Clicking",
    "press_keys": "Pressing keys",
    "find_file": "Looking for the file",
}


@dataclass(frozen=True)
class Button:
    id: str
    label: str
    primary: bool = False
    hold: bool = False  # a tap does nothing: it has to be held until it is full
    beside: bool = False  # at the end of the text, not below it


UNDO = Button("undo", "Undo", beside=True)
SKIP = Button("skip", "Skip", beside=True)
SHOW = Button("show", "Show", beside=True)  # a file, in its folder
JOIN = Button("join", "Join", primary=True, beside=True)  # a meeting
Offer = tuple[Button, str]  # a button, and what it is about: a turn, a file, a link
PRESSED = "bubble"  # a click on a bubble, which is not a button


@dataclass(frozen=True)
class Bubble:
    """Something that runs beside everything else: a timer, the notetaker, the music."""

    id: str
    kind: str  # timer, notes, task, song, job, event, or mic
    label: str
    left_s: float  # for the notetaker and a task in the background, how long it has been going on
    share: float = 1.0  # 1 at the start, 0 when it is over; for a job, how much is done
    text: str = ""  # the song or its line; how far a job is that has no share
    press: bool = False  # a click on it does something
    going: bool = True  # False for a song that is paused


@dataclass(frozen=True)
class View:
    """One moment of the notch. `visible` False means there is nothing to show."""

    state: str = "idle"
    label: str = ""
    text: str = ""
    buttons: tuple[Button, ...] = ()
    armed: bool = False  # whether the buttons take clicks yet
    share: float | None = None  # time left to answer, 1 to 0
    level: float = 0.0
    icon: str = ""  # what the orb's dots form (icons.py); empty is the state's own shape
    steps: tuple[str, ...] = ()  # a job on its way: shown instead of the text
    at: int = 0  # which of them is running; as many as there are when all are done
    full: float = 0.0  # how far the button that is held has filled, 0 to 1
    away: bool = False  # the orb is out, working in an app (pointer.py)
    bubbles: tuple[Bubble, ...] = ()
    visible: bool = False


@dataclass
class _Card:
    """A question on screen: a confirmation, or a question with options."""

    id: str
    text: str
    reason: str
    buttons: tuple[Button, ...]
    asked_at: float
    seen_at: float  # when it came to the front: only then could you begin to read it
    timeout_s: float | None
    full: float = 0.0  # its hold button
    held_at: float = 0.0  # when that was last looked at


@dataclass(frozen=True)
class Timer:
    label: str
    started_at: float
    due_at: float


@dataclass(frozen=True)
class Song:
    title: str
    artist: str = ""
    playing: bool = True
    began: float = 0.0  # the time of day at which its first second was played
    lines: tuple[tuple[float, str], ...] = ()  # its words, and at which second each is sung


@dataclass(frozen=True)
class Job:
    """A download, a copy, or an installation that somebody else does."""

    id: str
    name: str
    share: float | None = None  # 0 to 1, when that is known
    detail: str = ""  # otherwise what there is to say, such as "42 MB"


@dataclass(frozen=True)
class Appointment:
    title: str
    start: float  # time of day
    link: str = ""  # of its video call


@dataclass(frozen=True)
class Around:
    """What goes on around Jarvis (around.py)."""

    song: Song | None = None
    jobs: tuple[Job, ...] = ()
    event: Appointment | None = None
    mic_off: bool = False


@dataclass(frozen=True)
class _News:
    label: str
    text: str
    icon: str = ""
    offer: Offer | None = None


def tool_words(name: str) -> str:
    return TOOL_WORDS.get(name) or name.replace("_", " ").capitalize()


def _flat(text: str) -> str:
    """One line, in letters that the notch's font has: a Hindi song title is shown as it sounds."""
    return " ".join(roman(text).split())


def clip(text: str, limit: int = MAX_TEXT) -> str:
    flat = _flat(text)
    return flat if len(flat) <= limit else flat[: limit - 3].rstrip() + "..."


def latest(text: str, limit: int = LATEST_TEXT) -> str:
    """The end of a text that keeps growing: what you are saying now, not how you began."""
    flat = _flat(text)
    return flat if len(flat) <= limit else "..." + flat[-limit:].split(" ", 1)[-1]


_COUNTED = (
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
    "eleven", "twelve",
)  # fmt: skip


def counted(number: int) -> str:
    return _COUNTED[number] if number < len(_COUNTED) else str(number)


def all_done(steps: int, seconds: float) -> str:
    """ "All five done in nine seconds"."""
    whole = max(1, round(seconds))
    if whole < 100:
        took = f"{counted(whole)} second{'' if whole == 1 else 's'}"
    else:
        took = f"{counted(round(whole / 60))} minutes"
    return f"{'Both' if steps == 2 else f'All {counted(steps)}'} done in {took}"


def yes_button(request: ConfirmationRequest) -> Button:
    """Something final is held, and the button says what for: "Hold to delete"."""
    if not request.final:
        return Button("yes", "Yes", primary=True)
    verb = request.summary.split(" ", 1)[0]  # a question's summary begins with what it does
    known = verb.isalpha() and len(verb) <= 10 and "wants to:" not in request.summary
    return Button("yes", f"Hold to {verb.lower() if known else 'say yes'}", True, hold=True)


def hold_s(text: str) -> float:
    return min(HOLD_MAX_S, max(HOLD_MIN_S, len(text) * HOLD_PER_CHAR_S))


class NotchModel:
    def __init__(
        self,
        clock: Callable[[], float],
        *,
        locked: Callable[[], bool] = lambda: False,
        show_timers: bool = True,
    ) -> None:
        self._clock = clock
        self._locked = locked  # the PC is locked: show that something happened, not what
        self._show_timers = show_timers
        self._lock = threading.Lock()
        self._state = "idle"
        self._label = ""
        self._text = ""
        self._until: float | None = None  # hide after this; None keeps it while active
        self._level = 0.0
        self._voice = "idle"
        self._turn: str | None = None
        self._tasks: tuple[tuple[Task, float], ...] = ()  # in the background, and since when
        self._news: list[_News] = []  # what they found, until there is room for it
        self._cards: list[_Card] = []
        self._timers: tuple[Timer, ...] = ()
        self._notes_since: float | None = None  # the notetaker is listening
        self._icons: list[tuple[str, float]] = []  # pictures to come, and until when each stays
        self._thinking_since = 0.0
        self._calls: list[str] = []  # running now; the first may be a job with calls of its own
        self._steps: tuple[str, ...] = ()
        self._at = 0
        self._steps_since = 0.0
        self._job_since: float | None = None  # when this request's first tool started
        self._read = ReadAloud("", 0, 0)  # the sentence you are to say
        self._guide = GuideChanged("", 0, 0, "")  # what to try in the first minute
        self._guide_at = 0.0
        self._offer: Offer | None = None  # the button beside what it says
        self._around = Around()
        self._song_at = self._song_was = 0.0  # the song began, and was last heard
        self._dropping = False  # files are held over the notch
        self._shown_at = 0.0

    # In: events

    def on_event(self, event: Event) -> None:
        now = self._clock()
        with self._lock:
            self._apply(event, now)

    def _show(self, state: str, text: str = "", label: str = "", hold: float | None = None) -> None:
        if state == "thinking" and self._state != "thinking":
            self._thinking_since = self._clock()
        if state in ("listening", "error"):
            self._icons = []
        if state not in ("tool", "thinking"):
            self._steps = ()
        self._offer = None
        self._shown_at = self._clock()
        self._state = state
        self._label = label or LABELS.get(state, "Jarvis")
        self._text = clip(text)
        self._until = None if hold is None else self._clock() + hold

    def _hide(self) -> None:
        self._state, self._label, self._text, self._until = "idle", "", "", 0.0
        self._icons, self._steps, self._offer = [], (), None

    def _apply(self, event: Event, now: float) -> None:
        if getattr(event, "turn_id", None) in {task.turn_id for task, _ in self._tasks}:
            self._apply_aside(event, now)
            return
        match event:
            case TasksChanged(tasks=tasks):
                self._tasks = tuple((task, now - task.seconds) for task in tasks)
            case VoiceLevel(level=level):
                self._level = min(1.0, max(0.0, level))
            case VoiceStateChanged(state=state):
                self._voice_state(state)
            case (
                TranscriptPartial(text=text)
                | TranscriptHeard(text=text)
                | DictationDraft(text=text)
            ):
                if self._state in ("listening", "thinking"):
                    self._text = clip(text)
            case TurnStarted(turn_id=turn, text=text):
                self._turn = turn
                self._steps, self._calls, self._job_since = (), [], None
                self._show("thinking", text)
            case AgentStateChanged(state=state):
                if state == "thinking" and self._state != "thinking":
                    self._show("thinking", self._text)
            case ToolCallStarted(tool=tool, call_id=call_id):
                self._calls.append(call_id)
                self._job_since = now if self._job_since is None else self._job_since
                self._show("tool", self._text, tool_words(tool))
                icon = TOOL_ICONS.get(tool, "")
                self._icons = [(icon, now + ICON_S)] if icon else []
            case StepsChanged(steps=steps, at=at):
                if not self._steps:
                    self._steps_since = now
                self._steps, self._at = tuple(clip(step, MAX_STEP) for step in steps), at
            case ToolCallFinished(ok=ok, summary=summary, decision=decision, call_id=call_id):
                self._calls = [call for call in self._calls if call != call_id]
                if not ok:
                    self._icons = []
                    # A step of a job that did not work is not the end of it: the job goes on
                    # another way, or says so itself.
                    if not self._calls and decision not in (
                        "denied",
                        "timeout",
                        "cancelled",
                        "duplicate",
                    ):
                        self._show("error", summary, hold=hold_s(summary))
                elif self._icons:
                    icon, until = self._icons[0]
                    until = max(until, now)
                    self._icons = [(icon, until), ("check", until + CHECK_S)]
            case ConfirmationRequested(request=request):
                self._ask(request, now)
            case ConfirmationResolved(request_id=request_id):
                self._drop(request_id)
            case AssistantMessage(turn_id=turn, text=text, can_undo=can_undo):
                state = "speaking" if self._voice == "speaking" else "done"
                label = "Jarvis"
                if len(self._steps) > 1 and self._at >= len(self._steps):
                    label = all_done(len(self._steps), now - (self._job_since or now))
                stay = max(hold_s(text), UNDO_S) if can_undo else hold_s(text)
                self._show(state, text, label, hold=stay)
                self._offer = (UNDO, turn) if can_undo else None
            case TurnFinished(status=status):
                self._turn, self._calls = None, []
                if status == "cancelled":
                    self._show("done", "", "Stopped", hold=1.5)
                elif self._until is None:  # the turn ended without a reply on screen
                    self._hide()
            case ReminderDue(kind=kind, text=text):
                self._show("done", text, kind.capitalize(), hold=NOTICE_S)
                self._icons = [("clock" if kind == "timer" else "bell", now + NEWS_ICON_S)]
            case Announcement(text=text):
                self._show("done", text, "Jarvis", hold=NOTICE_S)
            case NotesChanged(active=active, since=since):
                self._notes_since = since if active else None
                if active:
                    self._show("done", "I'm listening until you stop it.", "Taking notes", hold=3.0)
                    self._icons = [("mic", now + NEWS_ICON_S)]
            case HandsFreeChanged(active=active):
                text = 'Just say it. "Stop listening" ends it.' if active else ""
                self._show("done", text, f"Hands-free {'on' if active else 'off'}", hold=3.0)
            case ReadAloud():
                self._read = event
            case GuideChanged():
                self._guide, self._guide_at = event, now
            case NotificationsArrived(count=count, apps=apps):
                if self._turn is None and self._voice == "idle":
                    names = ", ".join(apps[:3])
                    self._show("done", f"{count} new from {names}", "Notifications", hold=4.0)
                    self._icons = [("bell", now + NEWS_ICON_S)]

    def _apply_aside(self, event: Event, now: float) -> None:
        """From a task in the background. Only its questions and its answer are for you, and the
        answer waits until nothing else is going on."""
        match event:
            case ConfirmationRequested(request=request):
                self._ask(request, now)
            case ConfirmationResolved(request_id=request_id):
                self._drop(request_id)
            case AssistantMessage(text=text, about=about):
                self._add_news(_News(clip(about, MAX_STEP) or "Jarvis", text))

    def _add_news(self, news: _News) -> None:
        self._news = [*self._news, news][-MAX_NEWS:]

    def _next_news(self, now: float) -> None:
        over = self._until is not None and now >= self._until
        free = self._turn is None and self._voice in ("idle", "muted")
        if self._news and free and (over or self._state == "idle"):
            news = self._news.pop(0)
            stay = max(hold_s(news.text), UNDO_S) if news.offer else hold_s(news.text)
            self._show("done", news.text, news.label, hold=stay)
            self._offer = news.offer
            self._icons = [(news.icon, now + NEWS_ICON_S)] if news.icon else []

    def _ask(self, request: ConfirmationRequest, now: float) -> None:
        self._cards.append(
            _Card(
                id=request.request_id,
                text=clip(request.summary),
                reason=clip(request.final or request.reason or "", 90),
                buttons=(yes_button(request), Button("no", "No")),
                asked_at=now,
                seen_at=now,
                timeout_s=request.timeout_s,
            )
        )

    def _voice_state(self, state: str) -> None:
        self._voice = state
        if state in ("listening", "awaiting_answer"):
            self._show("listening")
        elif state in ("transcribing", "thinking"):
            self._show("thinking", self._text)
        elif state == "speaking":
            if self._state == "done":
                self._state = "speaking"
            self._until = None
        elif state in ("idle", "muted"):
            self._level = 0.0
            if self._state in ("speaking", "done", "error"):
                # Said aloud already: leave soon after.
                self._until = self._clock() + (UNDO_S if self._offer else 2.0)
                if self._state == "speaking":
                    self._state = "done"
            elif self._turn is None:
                self._hide()

    # In: questions with options, and timers

    def ask(self, question_id: str, question: str, options: Sequence[str]) -> None:
        with self._lock:
            self._cards.append(
                _Card(
                    id=question_id,
                    text=clip(question),
                    reason="",
                    buttons=tuple(
                        Button(str(i), clip(option, 24), primary=i == 0)
                        for i, option in enumerate(options)
                    ),
                    asked_at=self._clock(),
                    seen_at=self._clock(),
                    timeout_s=None,
                )
            )

    def close(self, card_id: str) -> None:
        with self._lock:
            self._drop(card_id)

    def _drop(self, card_id: str) -> None:
        front = self._cards[:1]
        self._cards = [card for card in self._cards if card.id != card_id]
        if self._cards and self._cards[:1] != front:
            self._cards[0].seen_at = self._clock()

    def set_timers(self, timers: Sequence[Timer]) -> None:
        with self._lock:
            self._timers = tuple(sorted(timers, key=lambda timer: timer.due_at))

    def set_around(self, around: Around) -> None:
        with self._lock:
            now, before = self._clock(), self._around.song
            song, self._around = around.song, around
            if song is not None:
                if before is None or (song.title, song.artist) != (before.title, before.artist):
                    self._song_at = self._song_was = now
                if song.playing:
                    self._song_was = now

    def tell(self, label: str, text: str, icon: str = "", offer: Offer | None = None) -> None:
        """Say something when nothing else is going on, with one thing to do about it."""
        with self._lock:
            self._add_news(_News(label, text, icon, offer))

    def drop_here(self, here: bool) -> None:
        """Files are being dragged over the notch, or no longer."""
        with self._lock:
            self._dropping = here

    # Out

    def pressed(self, button_id: str) -> tuple[str, str] | None:
        """A click on a button: (card id, button id), or None when it does not count (nothing is
        asked, the PC is locked, the card has only just appeared, or the button wants to be held).
        For a button beside the text it is what that is about, for a bubble its id."""
        with self._lock:
            now = self._clock()
            if self._locked():
                return None
            if button_id.startswith(f"{PRESSED}:"):
                return button_id.split(":", 1)[1], PRESSED
            if not self._cards:
                if button_id == SKIP.id:
                    fits = self._guide.text and now - self._guide_at >= ARM_S
                    return ("guide", button_id) if fits else None
                offer = self._offer
                if offer is None or button_id != offer[0].id or now - self._shown_at < ARM_S:
                    return None
                self._offer = None  # once
                return offer[1], button_id
            card = self._cards[0]
            if now - card.seen_at < ARM_S:
                return None
            if button_id not in {button.id for button in card.buttons if not button.hold}:
                return None
            return card.id, button_id

    def hold(self, button_id: str) -> tuple[str, str] | None:
        """Called for every picture with the button that the mouse is holding down now, or "". A
        button that wants to be held fills up meanwhile, and empties when it is let go. The answer
        comes once, when it is full."""
        with self._lock:
            if not self._cards:
                return None
            card, now = self._cards[0], self._clock()
            passed, card.held_at = min(HOLD_FRAME_S, now - card.held_at), now
            if card.full >= 1:
                return None  # answered already
            holds = any(button.hold and button.id == button_id for button in card.buttons)
            if not holds or self._locked() or now - card.seen_at < ARM_S:
                card.full = max(0.0, card.full - passed / DRAIN_S)
                return None
            card.full = min(1.0, card.full + passed / HOLD_YES_S)
            return (card.id, button_id) if card.full >= 1 else None

    def stay(self) -> None:
        """The mouse is on the notch: it does not leave under your hand."""
        with self._lock:
            if self._offer and self._until is not None:
                self._until = max(self._until, self._clock() + 1.5)

    def view(self, wall: float) -> View:
        """What to draw now. `wall` is the time of day in seconds, which timers are due by."""
        now = self._clock()
        with self._lock:
            locked = self._locked()
            bubbles = self._bubbles(wall, locked)
            if self._cards:
                card = self._cards[0]
                share = None
                if card.timeout_s:
                    share = max(0.0, 1 - (now - card.asked_at) / card.timeout_s)
                view = View(
                    state="confirm",
                    label=card.reason or LABELS["confirm"],
                    text=card.text,
                    buttons=card.buttons,
                    armed=now - card.seen_at >= ARM_S,
                    share=share,
                    full=card.full,
                    bubbles=bubbles,
                    visible=True,
                )
                # No buttons while locked: nobody at the keyboard has proved who they are.
                return replace(view, label="", text=LOCKED_TEXT, buttons=()) if locked else view
            if self._dropping and not locked:
                return View(
                    "listening",
                    "Drop it here",
                    "Then choose what I should do with it.",
                    icon="folder",
                    bubbles=bubbles,
                    visible=True,
                )
            if self._read.text and not locked:
                hears = self._voice in ("listening", "awaiting_answer")
                return View(
                    state="listening" if hears else "thinking",
                    label=f"Say this, {self._read.at} of {self._read.of}",
                    text=self._read.text,
                    level=self._level if hears else 0.0,
                    bubbles=bubbles,
                    visible=True,
                )
            self._next_news(now)
            showing = self._until is None or now < self._until
            resting = not showing or (self._state == "idle" and not self._text)
            if self._guide.text and resting and self._voice in ("idle", "muted") and not locked:
                return View(
                    label=f"{self._guide.how} ({self._guide.at} of {self._guide.of})",
                    text=f'"{self._guide.text}"',
                    buttons=(SKIP,),
                    armed=now - self._guide_at >= ARM_S,
                    bubbles=bubbles,
                    visible=True,
                )
            label, text = self._label, self._text
            waited = now - self._thinking_since
            if self._state == "thinking" and waited > GATHER_S + len(text) * HOLD_PER_CHAR_S:
                label = text = ""
            wheel = len(self._steps) > 1 and now - self._steps_since >= WHEEL_AFTER_S
            wheel = wheel and showing and not locked and self._state in ("tool", "thinking")
            offer = self._offer if showing and not locked else None
            view = View(
                state=self._state if showing else "idle",
                label=label if showing and not wheel else "",
                text=text if showing and not wheel else "",
                buttons=(offer[0],) if offer else (),
                armed=offer is not None and now - self._shown_at >= ARM_S,
                steps=self._steps if wheel else (),
                at=self._at if wheel else 0,
                level=self._level if self._state in ("listening", "speaking") else 0.0,
                icon=self._icon(now) if showing else "",
                bubbles=bubbles,
                visible=showing and (self._state != "idle" or bool(self._text)),
            )
            if locked and view.text:
                return replace(view, text=LOCKED_TEXT)
            return view

    def _icon(self, now: float) -> str:
        if self._state == "tool" and len(self._icons) == 1:
            return self._icons[0][0]  # for as long as it works
        for icon, until in self._icons:
            if now < until:
                return icon
        return ""

    def _bubbles(self, wall: float, locked: bool) -> tuple[Bubble, ...]:
        found, around = [], self._around
        if self._notes_since is not None:
            # Before any timer, and whatever the settings say: a microphone that is taking notes
            # is always shown.
            heard = max(0.0, wall - self._notes_since)
            found.append(Bubble("notes", "notes", "Taking notes", heard))
        if around.mic_off:
            found.append(Bubble("mic", "mic", "Microphone off", 0, press=True))
        event = around.event
        if event is not None and not locked and 0 < event.start - wall <= EVENT_SHOWN_S:
            left = event.start - wall
            tag, call = clip(event.title, MAX_TAG), bool(event.link)
            found.append(Bubble("event", "event", tag, left, left / EVENT_SHOWN_S, press=call))
        for timer in self._timers if self._show_timers else ():
            left = timer.due_at - wall
            if 0 < left <= TIMER_SHOWN_S:
                whole = max(1.0, timer.due_at - timer.started_at)
                key = f"timer {timer.started_at} {timer.due_at} {timer.label}"
                label = clip(timer.label, 24)
                found.append(Bubble(key, "timer", label, left, min(1.0, left / whole)))
        now = self._clock()
        for task, since in self._tasks:
            found.append(Bubble(f"task {task.turn_id}", "task", task.name, now - since))
        for job in around.jobs:
            name = "File" if locked else clip(job.name, MAX_TAG)
            detail = job.detail if job.share is None else ""
            found.append(Bubble(f"job {job.id}", "job", name, wall, job.share or 0.0, detail))
        song = around.song
        if song is not None and not locked and now - self._song_was < PAUSED_S:
            words = clip(self._sung(song, wall, now), MAX_SONG)
            going = song.playing
            found.append(Bubble("song", "song", "Music", wall, text=words, press=True, going=going))
        return tuple(found[:MAX_BUBBLES])

    def _sung(self, song: Song, wall: float, now: float) -> str:
        """Its name while it is new, then the line that is being sung."""
        if now - self._song_at < TITLE_S:
            return f"{song.title} - {song.artist}" if song.artist else song.title
        if not song.playing:
            return ""
        at = wall - song.began
        return next((line for second, line in reversed(song.lines) if second <= at), "")
