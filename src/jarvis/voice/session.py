"""The voice loop: push-to-talk or wake word, speech to text, the agent, and spoken replies.

Dictation shares the microphone and Whisper but not the agent: its hotkey records like
push-to-talk, and the text goes to the focused app instead of to the model (ADR-054).

Both keys work two ways. Hold one, talk, and let go; or tap it and take your hands off: a tapped
command ends when you pause, a tapped dictation when you tap again (ADR-117). Whatever you say is
transcribed while you say it (voice/live.py). While the notetaker runs, frames that are not part
of a command or dictation go to it.

Hands-free (ADR-127) needs neither key nor wake word: when somebody starts to speak, the sentence
is transcribed in the background and voice/addressee.py decides whether it was for Jarvis. If not,
it is forgotten without a sound, and nothing on the screen moves. "Type" turns the same ear into
a keyboard until "stop typing" (ADR-128).

Everything runs on the asyncio loop. Hotkeys arrive from their own thread through
`loop.call_soon_threadsafe(session.on_hotkey, ...)`, with the moment the key moved; blocking model
calls (Whisper, openWakeWord, Silero) run in worker threads. The microphone has a single reader,
`_frame_loop`, which routes each 80 ms frame to the recording, the endpointer, the notetaker, or
the wake word detector.

Once Jarvis knows your voice (voice/known_voice.py), what is said without a key counts only when it
sounds like you. A key press works for anybody: whoever presses it sits at the PC (ADR-171).
"""

from __future__ import annotations

import asyncio
import logging
import statistics
import time
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol, cast

import numpy as np

from jarvis.config import Settings
from jarvis.core.agent import Agent, TurnStatus
from jarvis.core.events import (
    Announcement,
    DictationDraft,
    EventBus,
    HandsFreeChanged,
    TranscriptHeard,
    TranscriptPartial,
    VoiceLevel,
    VoiceStateChanged,
)
from jarvis.core.fast_path import exact_call
from jarvis.core.follow_up import corrects
from jarvis.core.head_start import HeadStart
from jarvis.core.lanes import called
from jarvis.core.speech import SpeechStream
from jarvis.voice.addressee import Addressee, Exchange
from jarvis.voice.audio import FRAME_MS, SAMPLE_RATE, Audio
from jarvis.voice.dictation import DictationError
from jarvis.voice.endpoint import Endpoint, Endpointer
from jarvis.voice.known_voice import Heard, KnownVoice
from jarvis.voice.live import MAYBE_SPEECH, LiveTranscript, SpeechToText, spoken
from jarvis.voice.phrases import is_stop_command, parse_yes
from jarvis.voice.stt import Transcript
from jarvis.voice.talk_over import Pausable, TalkOver, echoes
from jarvis.voice.tts.base import TTSEngine, speak_stream
from jarvis.voice.typing import starts_typing, until_sent, until_the_end, words_to_type

log = logging.getLogger(__name__)

WAKE_COOLDOWN_S = 1.5  # ignore the wake word right after it fired
ECHO_TAIL_S = 0.4  # ignore the wake word right after Jarvis said its own name
MIC_STALL_S = 3.0  # an open microphone that sends nothing this long has died; reopen it
MIC_RETRY_S = 5.0  # wait between attempts while the microphone cannot be reopened
LOCK_CHECK_S = 1.0  # how often to ask Windows whether the PC is locked
LOCKED_NOTICE = "I have something for you. Unlock the PC to hear it."
NO_MICROPHONE = "I can't open the microphone. Is it plugged in, and allowed in Windows settings?"
MAX_MIC_DELAY_S = 0.3  # some drivers report nonsense
MAX_HELD = 10  # things waiting to be said after unlocking; the oldest go first
RINGS, RING_PAUSE_S = 10, 2.5  # an alarm rings for about a minute
TAP_S = 0.3  # a key held shorter than this was tapped: carry on without it
INSTANT_PAUSE_MS = 480  # a pause this long ends a command Jarvis already knows ("next song")
HANDS_FREE_QUIET_S = 45.0  # a tapped dictation nobody is talking into any more ends by itself
HANDS_FREE_MAX_S = 900.0
LEAD_FRAMES = 6  # what came just before the first speech; the start of a word can be soft
ONSET_FRAMES = 2  # speech for this long starts a sentence; a click or a cough is shorter
SEND_IT = "send it"
STILL_LISTENING = "Claude's microphone may still be on. Please look at its window."
OTHER_MIC_CHECK_S = 3.0  # how often to look whether the app still listens
TYPING_QUIET_S = 20.0  # typing by voice ends by itself, or it would type the next visitor
TYPING_PIECE_S = 60.0
CALL_FRAMES = 16  # "Hey Jarvis" is in what came just before the wake word fired
CALL_ALONE = 10  # and in no more than this, when Jarvis itself was talking
CALL_GAP = 2  # frames without a voice that are a pause before it, and not a part of it
NEARLY = 0.1  # a score the wake word has only when something sounded like it
WHILE_TALKING = 0.4  # of the limit: two voices at once score less, and its own alone scores nothing
NOT_YOU = "That didn't sound like you. Hold the talk key and say it again."
LEVEL_GAIN = 2.3  # quiet speech is about 0.02 RMS and loud speech about 0.2


def voice_level(frame: Audio) -> float:
    """How loud a frame looks, from 0 to 1, on a curve that makes normal speech move the rings."""
    if len(frame) == 0:
        return 0.0
    rms = float(np.sqrt(np.mean(np.square(frame.astype(np.float32) / 32768.0))))
    return min(1.0, float(np.sqrt(rms)) * LEVEL_GAIN)


class VoiceState(StrEnum):
    IDLE = "idle"
    LISTENING = "listening"
    TRANSCRIBING = "transcribing"
    THINKING = "thinking"
    SPEAKING = "speaking"
    AWAITING_ANSWER = "awaiting_answer"
    MUTED = "muted"  # the microphone is off (tray or locked PC): no push-to-talk, no wake word


RESTING = (VoiceState.IDLE, VoiceState.MUTED)  # nothing going on; a reminder may speak


NOT_IN_THE_WAY = (VoiceState.IDLE, VoiceState.THINKING)  # hands-free listening goes on


class Capture(StrEnum):
    NONE = "none"
    PUSH_TO_TALK = "push_to_talk"
    ENDPOINT = "endpoint"  # after the wake word: record until the speaker pauses
    DICTATION = "dictation"  # like push-to-talk, but the text is typed into the focused app
    OVERHEARD = "overheard"  # hands-free: somebody speaks, and it may not be for Jarvis
    TYPING = "typing"  # one piece of typing by voice


NOBODY_ASKED = (Capture.NONE, Capture.OVERHEARD)  # free for an answer to a question


def _silence() -> Audio:
    return np.empty(0, dtype=np.int16)


@dataclass(frozen=True)
class Answer:
    """What was said to a question. `heard` is None when nobody has to ask whose voice it was: a
    key was pressed, or Jarvis knows no voice."""

    text: str = ""
    heard: Heard | None = None
    sound: Audio = field(default_factory=_silence, repr=False, compare=False)
    speech: Audio = field(default_factory=_silence, repr=False, compare=False)


class AudioIn(Protocol):
    @property
    def active(self) -> bool: ...
    @property
    def delay_s(self) -> float: ...  # from a sound to its frame, on top of the frame's length
    async def start(self) -> None: ...
    async def stop(self) -> None: ...
    async def read(self) -> Audio | None: ...
    async def restart(self) -> None: ...
    def drain(self) -> None: ...


class Dictation(Protocol):
    # Blocking. "typed", "pasted", or "" for nothing.
    def insert(self, text: str, window: int | None = None) -> str: ...
    def place(self) -> int: ...  # the window typing by voice goes to


class OtherMic(Protocol):
    """An app's own microphone that writes down what you say (voice/claude_mic.py)."""

    async def begin(self, text: str) -> int | None: ...  # its window, or None: not for it
    async def listening(self, window: int) -> bool: ...
    async def end(self, window: int, command: str = "") -> bool: ...  # False: maybe still on


class WakeWord(Protocol):
    def load(self) -> None: ...
    def score(self, frame: Audio) -> float: ...
    def reset(self) -> None: ...


class VoiceActivity(Protocol):
    def load(self) -> None: ...
    def probability(self, frame: Audio) -> float: ...
    def reset(self) -> None: ...


class Notes(Protocol):
    """The notetaker, as far as the microphone is concerned (voice/notetaker.py)."""

    @property
    def active(self) -> bool: ...
    def feed(self, frame: Audio, chance: float | None) -> None: ...
    async def toggle(self) -> None: ...


class Cues(Protocol):
    async def listening(self) -> None: ...
    async def cancelled(self) -> None: ...
    async def alarm(self) -> None: ...


class VoiceSession:
    def __init__(
        self,
        *,
        agent: Agent,
        bus: EventBus,
        settings: Settings,
        mic: AudioIn,
        stt: SpeechToText,
        tts: TTSEngine,
        cues: Cues,
        wake: WakeWord | None = None,
        vad: VoiceActivity | None = None,
        dictation: Dictation | None = None,
        other_mic: OtherMic | None = None,
        is_locked: Callable[[], bool] | None = None,
        on_locked: Callable[[bool], None] | None = None,
        is_instant: Callable[[str], Awaitable[bool]] | None = None,
        show_dictation: bool = False,
        addressee: Addressee | None = None,
        hands_free: bool = False,
        pc_plays: Callable[[], Awaitable[bool]] | None = None,
        voice: KnownVoice | None = None,
        talk_over: TalkOver | None = None,
        head_start: HeadStart | None = None,
    ) -> None:
        if wake is not None and vad is None:
            raise ValueError("Wake word mode needs a VAD to hear when you have finished")
        self._agent = agent
        agent.speaking = self._speaking
        self._bus = bus
        self._cfg = settings.voice
        self._stream_replies = settings.tts.stream
        self._mic = mic
        self._stt = stt
        self._tts = tts
        self._cues = cues
        self._wake = wake
        self._vad = vad
        self._dictation = dictation
        self._other_mic = other_mic
        self._writes_itself: int | None = None  # the window whose own microphone is on
        self._state = VoiceState.IDLE
        self.loop: asyncio.AbstractEventLoop | None = None  # while it runs
        self._muted = False
        self._is_locked = is_locked
        self._locked = False
        self._lock_check_failed = False
        self._on_locked = on_locked
        self._held: list[str] = []  # announcements kept for after unlocking (ADR-076)
        self._idle = asyncio.Event()
        self._idle.set()
        self._ringing = False  # an alarm goes on until this is false
        self._capture = Capture.NONE
        self._live: LiveTranscript | None = None
        self._endpointer: Endpointer | None = None
        self._is_instant = is_instant  # whether a command needs no model (ends a pause early)
        self._instant = False
        self._show_dictation = show_dictation  # something on this screen shows the live words
        self._pressed_at = 0.0
        self._hands_free = False  # the key was tapped, not held
        self._ignore_up = False  # this press ended a hands-free recording; its release is nothing
        self._notes: Notes | None = None
        self._addressee = addressee if vad is not None else None  # no detector, no hands-free
        self._open_ear = hands_free and self._addressee is not None
        self._pc_plays = pc_plays  # whether the PC itself makes sound: a film is not a command
        self._sound: asyncio.Task[bool] | None = None  # that question, asked as you speak
        self._judging = asyncio.Lock()  # sentences are decided in the order they were said
        self._lead: deque[tuple[Audio, float]] = deque(maxlen=LEAD_FRAMES)
        self._monologue = False  # somebody talks on and on: wait for a pause before listening
        self._last: tuple[str, str, float] | None = None  # you, Jarvis, and when it was over
        self._waiting: set[asyncio.Task[Any]] = set()  # hands-free commands that wait their turn
        self._queue_end: asyncio.Task[Any] | None = None
        self._typing: int | None = None  # the window that typing by voice goes to
        self._typing_quiet = 0
        self._typing_lock = asyncio.Lock()  # pieces are typed in the order they were said
        self._frame_task: asyncio.Task[None] | None = None
        self._turn_task: asyncio.Task[None] | None = None
        self._pending_answer: asyncio.Future[Answer] | None = None
        self._hears_answers = False  # that question is answered without a key
        self._whose_answer = False  # and with one it still matters whose voice it is
        self._voice = voice  # yours, once Jarvis has learned it
        self._talk_over = talk_over
        self._head_start = head_start  # opens the app of a longer request while you talk
        self._over: asyncio.Task[None] | None = None  # it, while Jarvis speaks
        self._saying = ""  # what Jarvis says at the moment
        self._before_wake: deque[Audio] = deque(maxlen=CALL_FRAMES)
        self._call: Audio | None = None  # the "Hey Jarvis" that this recording belongs to
        self._ptt_lock = asyncio.Lock()
        self._wake_quiet_until = 0.0
        self._speech_end = 0.0
        self._capture_id = 0
        self._tasks: set[asyncio.Task[Any]] = set()
        self._mic_lost = False  # it stopped, should be open, and could not be reopened yet
        self._loading = False  # models still on their way; the wake word waits for them
        self.heard_to_action_ms: list[int] = []

    @property
    def state(self) -> VoiceState:
        return self._state

    @property
    def wake_enabled(self) -> bool:
        return self._wake is not None

    @property
    def muted(self) -> bool:
        return self._muted

    def attach_notes(self, notes: Notes) -> None:
        self._notes = notes

    @property
    def _taking_notes(self) -> bool:
        return self._notes is not None and self._notes.active

    @property
    def _mic_stays_open(self) -> bool:
        listening = self.wake_enabled or self._open_ear or self._typing is not None
        return listening or self._taking_notes

    @property
    def resting(self) -> bool:
        """Nothing is said, and nothing is listened to but the wake word."""
        return self._state in RESTING

    @property
    def can_be_hands_free(self) -> bool:
        return self._addressee is not None

    @property
    def hands_free(self) -> bool:
        return self._open_ear

    @property
    def knows_you(self) -> bool:
        return self._voice is not None and self._voice.known

    @property
    def _answers_need_no_key(self) -> bool:
        return self.wake_enabled or self._open_ear

    async def set_hands_free(self, on: bool) -> None:
        """Listen for commands without a key or the wake word, or stop doing that (ADR-127)."""
        if on and self._addressee is None:
            raise RuntimeError("Hands-free listening is not available.")
        if on == self._open_ear:
            return
        self._open_ear = on
        log.info("Hands-free listening is %s", "on" if on else "off")
        if on and not self._mic_off:
            await self._open_mic()
        elif not on:
            if self._capture is Capture.OVERHEARD:
                self._drop_capture()
            if not self._mic_stays_open and self._capture is Capture.NONE:
                await self._close_mic()
        await self._bus.publish(HandsFreeChanged(on))

    async def notes_changed(self) -> None:
        """The notetaker started or stopped: open the microphone for it, or let it go."""
        if self._mic_off:
            return
        if self._taking_notes:
            await self._open_mic()
        elif not self._mic_stays_open and self._capture is Capture.NONE:
            await self._close_mic()

    async def set_muted(self, muted: bool) -> None:
        """Turn the microphone off or on (the tray's Microphone item). Speaking still works."""
        if muted == self._muted:
            return
        was_off = self._mic_off
        self._muted = muted
        await self._mic_changed(was_off, "microphone off")

    async def set_locked(self, locked: bool) -> None:
        """Close the microphone while the PC is locked, whatever the tray says (ADR-074), and
        say nothing private to whoever is in the room (ADR-076).

        A spoken yes approves things and the room may be full of other people, so a question still
        waiting counts as no.
        """
        if locked == self._locked:
            return
        was_off = self._mic_off
        self._locked = locked
        log.info("Voice input is %s", "off: the PC is locked" if locked else "back: PC unlocked")
        if self._on_locked is not None:
            self._on_locked(locked)
        if locked:
            await self._tts.stop()
        if locked and self._pending_answer is not None and not self._pending_answer.done():
            self._pending_answer.set_result(Answer())
        await self._mic_changed(was_off, "PC locked")
        if not locked and self._held:
            self._spawn(self._say_held())

    @property
    def _mic_off(self) -> bool:
        return self._muted or self._locked

    async def _mic_changed(self, was_off: bool, detail: str) -> None:
        if self._mic_off == was_off:
            return
        if self._mic_off:
            self._forget_typing()
            self._drop_capture()
            await self._close_mic()
            await self._set_state(VoiceState.MUTED, detail)
        else:
            if self._mic_stays_open:
                await self._open_mic()
            await self._set_state(VoiceState.IDLE)

    async def _check_lock(self) -> None:
        assert self._is_locked is not None
        try:
            locked = await asyncio.to_thread(self._is_locked)
        except OSError as exc:
            # Keep the last known state: turning voice off here could leave it off for good.
            if not self._lock_check_failed:
                log.warning("Could not read the lock state (%s); voice stays as it is", exc)
            self._lock_check_failed = True
            return
        self._lock_check_failed = False
        await self.set_locked(locked)

    async def _watch_lock(self) -> None:
        while True:
            await asyncio.sleep(LOCK_CHECK_S)
            await self._check_lock()

    # Lifecycle

    async def load(self) -> None:
        """Load every model up front so the first command is not slow: first what hears you,
        then the voice that answers."""
        self._loading = True
        try:
            for parts in ((self._vad, self._stt, self._wake, self._voice), (self._tts,)):
                loaders = [getattr(part, "load", None) for part in parts]
                await asyncio.gather(
                    *(asyncio.to_thread(load) for load in loaders if callable(load))
                )
                self._loading = False  # it can listen
        finally:
            self._loading = False

    async def load_detector(self) -> None:
        """The only thing needed before the first key press. Recording can start while the rest
        loads: Whisper then transcribes what you said as soon as it is there."""
        if self._vad is not None:
            await asyncio.to_thread(self._vad.load)

    async def run(self) -> None:
        """Run until cancelled. In wake word mode the microphone stays open."""
        self.loop = asyncio.get_running_loop()
        try:
            if self._is_locked is not None:
                await self._check_lock()
                self._spawn(self._watch_lock())
            if self._mic_stays_open and not self._mic_off:
                await self._open_mic()
            await self._set_state(self._rest_state)
            if self._open_ear:
                await self._bus.publish(HandsFreeChanged(True))
            await asyncio.Event().wait()
        finally:
            await self.close()

    async def close(self) -> None:
        if self._turn_task is not None and not self._turn_task.done():
            self._agent.cancel()  # something typed goes on without a microphone
        self._drop_capture()
        await self._end_other_mic()
        tasks = [t for t in (*self._tasks, self._frame_task) if t is not None and not t.done()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self._tts.stop()
        await self._mic.stop()

    def latency_summary(self) -> str | None:
        if not self.heard_to_action_ms:
            return None
        values = self.heard_to_action_ms
        return (
            f"{len(values)} voice command(s), median {statistics.median(values) / 1000:.1f}s "
            "from end of speech to the first action"
        )

    # Inputs

    def on_hotkey(self, name: str, phase: str, at: float | None = None) -> None:
        """Called on the event loop thread (via call_soon_threadsafe). `at` is when the key moved
        (time.monotonic). Opening the microphone can take longer than a tap, so counting from
        when this code got round to it would call a short hold a tap."""
        at = time.monotonic() if at is None else at
        if name == "ptt":
            self._spawn(self._ptt_down(at) if phase == "down" else self._ptt_up(at))
        elif name == "dictate":
            self._spawn(self._dictate_down(at) if phase == "down" else self._dictate_up(at))
        elif name == "notes" and phase == "down" and self._notes is not None:
            self._spawn(self._notes.toggle())
        elif name == "stop" and phase == "down":
            self._spawn(self.stop())

    async def stop(self) -> None:
        """Stop everything: the running command, speech, listening, and any pending question."""
        self._ringing = False
        self._drop_waiting()
        self._forget_typing()
        if self._state is VoiceState.SPEAKING:
            self._agent.cancel()  # only the talking, and what it is about
        else:
            self._agent.stop()
        await self._tts.stop()
        self._drop_capture()
        await self._let_go_of_mic()  # a tapped recording has no key release to close it
        if self._pending_answer is not None and not self._pending_answer.done():
            self._pending_answer.set_result(Answer())
        await self._cues.cancelled()
        await self._set_state(self._rest_state, "stopped")

    async def announce(self, text: str) -> None:
        """Say something Jarvis brings up on its own (a reminder) without talking over anyone."""
        while self._state not in RESTING:
            await self._idle.wait()
        if self._locked:
            self._held = [*self._held, text][-MAX_HELD:]
            await self._speak(LOCKED_NOTICE)
            return
        await self._speak(text)

    async def ring(self, text: str, wanted: Callable[[], bool] = lambda: True) -> None:
        """An alarm: a sound and the time, over and over for about a minute, until you stop it
        (`wanted`: also in the chat window), talk to Jarvis, or unlock the PC. It rings on a locked
        PC too: it says nothing private."""
        was_locked, self._ringing = self._locked, True

        def on() -> bool:
            talking = self._state in (VoiceState.LISTENING, VoiceState.THINKING)
            if talking or (was_locked and not self._locked) or not wanted():
                self._ringing = False  # you are there
            return self._ringing

        for _ in range(RINGS):
            while self._state not in RESTING:
                await self._idle.wait()
            if not on():
                return
            await self._cues.alarm()
            if on():
                await self._speak(text)
            for _ in range(round(RING_PAUSE_S / 0.1)):
                if not on():
                    return
                await asyncio.sleep(0.1)
        self._ringing = False

    async def _say_held(self) -> None:
        """Back from a lock: say what came up meanwhile, unless it was locked again."""
        while self._held and not self._locked:
            while self._state not in RESTING:
                await self._idle.wait()
            text, *self._held = self._held
            await self._speak(text)

    async def ask_and_listen(self, prompt: str) -> str:
        return (await self.listen(prompt)).text

    async def listen(
        self, prompt: str, *, key_only: bool = False, now: bool = False, whose: bool = False
    ) -> Answer:
        """Speak a question and return the next thing the user says (used for confirmations).

        The question may belong to a command typed in the web UI, and the page may answer
        first; either way the session goes back to the state it was in before asking.

        `key_only` waits for the talk key. `now` listens after the beep even when neither the wake
        word nor hands-free listening is on. `whose` wants to know whose voice it was even when
        the key was held.
        """
        if self._mic_off:
            # Voice drops out of the race; the page or the terminal answers instead.
            raise RuntimeError("The microphone is off.")
        self._hears_answers = now or (self._answers_need_no_key and not key_only)
        self._whose_answer = whose
        before = self._state
        resume: VoiceState = (
            before if before in (VoiceState.IDLE, VoiceState.THINKING) else VoiceState.THINKING
        )
        future: asyncio.Future[Answer] = asyncio.get_running_loop().create_future()
        self._pending_answer = future
        try:
            if prompt:
                await self._speak(prompt)
            if not future.done():
                detail = (
                    "say it after the beep" if self._hears_answers else "hold the hotkey to answer"
                )
                await self._set_state(VoiceState.AWAITING_ANSWER, detail)
                if self._hears_answers and self._capture in NOBODY_ASKED:
                    await self._start_listening(after_speaking=True)
            return await future
        finally:
            answered_here = future.done() and not future.cancelled()
            if self._pending_answer is future:
                self._pending_answer = None
            if not future.done():
                future.cancel()
            if not answered_here and self._capture is Capture.ENDPOINT:
                self._drop_capture()  # another channel answered: stop recording the answer
            if resume is VoiceState.IDLE:
                resume = self._rest_state  # the microphone may have gone off during the question
            if self._state is not resume and self._state is not VoiceState.SPEAKING:
                await self._set_state(resume)

    # Push-to-talk

    async def _ptt_down(self, at: float) -> None:
        if self._mic_off:
            return
        async with self._ptt_lock:
            if self._capture is Capture.ENDPOINT and self._hands_free:
                self._ignore_up = True  # tapped again: that was all, no need to wait for a pause
                self._finish_command()
                await self._let_go_of_mic()
                return
            await self._interrupt()
            if not await self._open_mic_for_you():
                return
            # Recording starts before the beep, not after it: people talk as they press the key.
            # The beep itself is not speech to Whisper or the speech detector (measured).
            self._begin_capture(Capture.PUSH_TO_TALK)
            self._pressed_at = at
            self._spawn(self._cues.listening())
            await self._set_state(VoiceState.LISTENING, "release the hotkey when done")

    async def _ptt_up(self, at: float) -> None:
        async with self._ptt_lock:
            if self._ignored_up() or self._capture is not Capture.PUSH_TO_TALK:
                return
            if self._vad is not None and at - self._pressed_at < TAP_S:
                self._hands_free = True
                self._listen_for_the_end()
                await self._set_state(VoiceState.LISTENING, "speak; I'll stop when you pause")
                return
            await asyncio.sleep(self._tail_s)  # the end of your last word is still on its way
            self._finish_command()
            await self._let_go_of_mic()

    def _finish_command(self) -> None:
        by_key = self._capture is Capture.PUSH_TO_TALK or self._hands_free
        call = self._call
        live = self._end_capture()
        self._speech_end = time.perf_counter()
        self._spawn(self._process(live, by_key=by_key, call=call))

    def _ignored_up(self) -> bool:
        ignored, self._ignore_up = self._ignore_up, False
        return ignored

    # Dictation

    async def _dictate_down(self, at: float) -> None:
        if self._mic_off or self._dictation is None:
            return
        async with self._ptt_lock:
            if self._capture is Capture.DICTATION and self._hands_free:
                self._ignore_up = True
                await self._finish_dictation()
                return
            if self._pending_answer is not None and not self._pending_answer.done():
                await self._cues.cancelled()  # a question is waiting: answer it, not dictate
                return
            if self._state is VoiceState.SPEAKING:
                await self._tts.stop()
            self._drop_capture()
            if not await self._open_mic_for_you():
                return
            self._begin_capture(Capture.DICTATION)
            self._pressed_at = at
            self._spawn(self._cues.listening())
            await self._set_state(VoiceState.LISTENING, "dictating: release to type")

    async def _dictate_up(self, at: float) -> None:
        async with self._ptt_lock:
            if self._ignored_up() or self._capture is not Capture.DICTATION:
                return
            if self._vad is not None and at - self._pressed_at < TAP_S:
                self._hands_free = True
                await self._set_state(VoiceState.LISTENING, "dictating: tap again to type")
                return
            await asyncio.sleep(self._tail_s)  # the end of your last word is still on its way
            await self._finish_dictation()

    async def _finish_dictation(self) -> None:
        live = self._end_capture()
        self._spawn(self._dictate(live))
        await self._let_go_of_mic()

    async def _dictate(self, live: LiveTranscript) -> None:
        """Transcribe what is left and insert the text. The agent never sees dictated text, and
        nothing is spoken unless the text could not be inserted."""
        assert self._dictation is not None
        started = time.perf_counter()
        await self._set_state(VoiceState.TRANSCRIBING, "dictation")
        transcript = await self._finished(live)
        text = transcript.text
        if not text or is_stop_command(text):
            await self._nothing_heard()
            return
        try:
            how = await asyncio.to_thread(self._dictation.insert, text)
        except DictationError as exc:
            await self._set_state(self._rest_state)
            await self._speak(str(exc))
            return
        except Exception:
            log.exception("Dictation failed")
            await self._set_state(self._rest_state)
            await self._speak("I couldn't type that. The details are in the log file.")
            return
        log.info(
            "Dictation: %d characters from %.1f s of audio %s; waited %d ms for the text, %d ms "
            "with inserting it",
            len(text),
            transcript.audio_ms / 1000,
            how or "dropped",
            transcript.stt_ms,
            (time.perf_counter() - started) * 1000,
        )
        if self._state is VoiceState.TRANSCRIBING:
            await self._set_state(self._rest_state)

    # Microphone routing

    @property
    def _tail_s(self) -> float:
        """How long after you let go the microphone still hands over what you said before."""
        return FRAME_MS / 1000 + min(max(self._mic.delay_s, 0.0), MAX_MIC_DELAY_S)

    async def _open_mic_for_you(self) -> bool:
        """For a key press. False, said out loud, when there is no microphone: a key that does
        nothing at all looks like a Jarvis that is not running."""
        try:
            await self._open_mic()
        except Exception as exc:
            log.warning("The microphone could not be opened: %s", exc)
            await self._cues.cancelled()
            await self._set_state(self._rest_state, "no microphone")
            await self._speak(NO_MICROPHONE)
            return False
        return True

    async def _open_mic(self) -> None:
        if not self._mic.active:
            await self._mic.start()
        self._mic_lost = False
        if self._frame_task is None or self._frame_task.done():
            self._frame_task = asyncio.create_task(self._frame_loop(), name="voice-frames")

    async def _close_mic(self) -> None:
        self._mic_lost = False  # nobody is waiting for it any more
        await self._mic.stop()

    async def _let_go_of_mic(self) -> None:
        """A recording is over: the microphone closes, unless something else still needs it."""
        if not self._mic_stays_open:
            await self._close_mic()

    async def _frame_loop(self) -> None:
        while True:
            try:
                frame = await asyncio.wait_for(self._mic.read(), timeout=MIC_STALL_S)
            except TimeoutError:
                if self._mic.active or self._mic_lost:
                    await self._recover_mic()
                continue
            if frame is None:
                if self._mic.active:
                    continue  # a stale end marker from before the microphone was reopened
                return
            try:
                await self._route(frame)
            except Exception:
                log.exception("Voice frame handling failed")

    async def _recover_mic(self) -> None:
        """The stream went quiet without closing (sleep, a device change): open it again."""
        log.warning("The microphone sent no audio for %.0fs; reopening it", MIC_STALL_S)
        if self._capture is not Capture.NONE:
            self._drop_capture()
            await self._set_state(self._rest_state, "microphone reconnected")
        if not self._mic_stays_open:
            await self._close_mic()  # it was only open for that recording
            return
        self._mic_lost = True  # a failed try leaves it closed, and it is still wanted
        try:
            await self._mic.restart()
        except Exception as exc:
            log.warning("Could not reopen the microphone (%s); trying again shortly", exc)
            await asyncio.sleep(MIC_RETRY_S)
        else:
            self._mic_lost = False
            log.info("Microphone reopened")

    async def _route(self, frame: Audio) -> None:
        live = self._live
        chance: float | None = None
        ear = live is None and self._ear_is_open()
        if self._vad is not None and (live is not None or ear or self._taking_notes):
            chance = self._vad.probability(frame)  # under half a millisecond
        if live is not None and self._capture in (Capture.OVERHEARD, Capture.TYPING):
            live.feed(frame, chance)
            await self._check_sentence(chance or 0.0)
            return
        if live is not None:
            live.feed(frame, chance)
            await self._bus.publish(VoiceLevel(voice_level(frame)))
            if self._live is not live:
                return  # it ended while the level went out
            if self._capture is Capture.ENDPOINT:
                await self._check_endpoint(live, chance or 0.0)
            elif self._capture is Capture.DICTATION and self._hands_free:
                await self._check_hands_free(live)
            return
        if ear:
            await self._listen_in(frame, chance or 0.0)
        else:
            self._lead.clear()
        if self._live is not None:
            return  # a sentence began; the wake word would only interrupt it
        if self._notes is not None and self._notes.active and self._state in RESTING:
            self._notes.feed(frame, chance)  # not while Jarvis itself is talking
        if self._wake is not None and self._wake_armed():
            self._before_wake.append(frame)
            score = await asyncio.to_thread(self._wake.score, frame)
            limit = self._cfg.wake_threshold
            if self._state is VoiceState.SPEAKING:
                limit *= WHILE_TALKING
            if score >= limit:
                log.info("Wake word detected (%.2f)", score)
                self._wake.reset()
                self._wake_quiet_until = time.monotonic() + WAKE_COOLDOWN_S
                call, voice = self._said_call()
                await self._interrupt()
                await self._start_listening(call=call)
                self._call = voice
            elif score >= NEARLY:
                log.debug("Nearly the wake word (%.2f)", score)
        else:
            self._before_wake.clear()

    def _said_call(self) -> tuple[Audio | None, Audio | None]:
        """The "Hey Jarvis" itself: as it was said, for Whisper, and a second more of your voice to
        know you by. Not that when Jarvis was talking as well: its voice is in there, too."""
        over = self._state is VoiceState.SPEAKING
        frames = list(self._before_wake)[-CALL_ALONE if over else 0 :]
        self._before_wake.clear()
        if self._vad is None:
            return None, None
        self._vad.reset()
        chances = [self._vad.probability(frame) for frame in frames]
        voice = spoken(frames, chances) if self.knows_you and not over else None
        begin = len(frames)
        for index in range(len(frames) - 1, -1, -1):  # back to the pause before it
            if chances[index] >= MAYBE_SPEECH:
                begin = index
            elif begin - index > CALL_GAP:
                break
        return np.concatenate(frames[max(0, begin - 1) :]), voice

    # Hands-free

    def _ear_is_open(self) -> bool:
        """Whether a sentence that starts now is listened to. Not while Jarvis talks (it would
        hear itself), and not in a meeting, where nobody talks to it."""
        if self._loading or self._taking_notes or time.monotonic() < self._wake_quiet_until:
            return False
        if self._typing is not None:
            return self._state is VoiceState.LISTENING
        return self._open_ear and self._state in NOT_IN_THE_WAY

    async def _listen_in(self, frame: Audio, chance: float) -> None:
        self._lead.append((frame, chance))
        speaking = chance >= self._cfg.vad_threshold
        if self._typing is not None:
            self._typing_quiet = 0 if speaking else self._typing_quiet + 1
            if self._typing_quiet * FRAME_MS >= TYPING_QUIET_S * 1000:
                await self._stop_typing("nothing said for a while")
                return
        quiet = [c < self._cfg.vad_threshold for _, c in self._lead]
        if self._monologue:
            self._monologue = not (len(quiet) == LEAD_FRAMES and all(quiet))
            return
        if len(quiet) < ONSET_FRAMES or any(quiet[-ONSET_FRAMES:]):
            return
        typing = self._typing is not None
        lead = list(self._lead)
        self._begin_capture(Capture.TYPING if typing else Capture.OVERHEARD)
        longest = TYPING_PIECE_S if typing else self._cfg.max_utterance_s
        self._endpointer = self._new_endpointer(longest)
        if not typing:  # in the background: the microphone must not wait for Windows
            self._sound = asyncio.create_task(self._pc_is_playing())
        for earlier, its_chance in lead:
            assert self._live is not None
            self._live.feed(earlier, its_chance)
            self._endpointer.feed(its_chance)

    async def _check_sentence(self, chance: float) -> None:
        """One more frame of somebody's sentence: is it over?"""
        assert self._endpointer is not None
        assert self._live is not None
        verdict = self._endpointer.feed(chance)
        typing = self._capture is Capture.TYPING
        known = self._instant and self._live.quiet_ms >= INSTANT_PAUSE_MS
        if verdict is Endpoint.CONTINUE and not (known and self._live.settled_text):
            return
        if verdict is Endpoint.NO_SPEECH or (verdict is Endpoint.TOO_LONG and not typing):
            # Nobody gives a command this long. Its end must not pass for a sentence of its own.
            self._monologue = verdict is Endpoint.TOO_LONG
            self._drop_capture()
            return
        live = self._end_capture()
        over = time.perf_counter()
        sound, self._sound = self._sound, None
        self._spawn(self._type_piece(live) if typing else self._overheard(live, over, sound))

    async def _pc_is_playing(self) -> bool:
        if self._pc_plays is None:
            return False
        try:
            return await self._pc_plays()
        except Exception as exc:
            log.debug("Could not tell whether the PC is playing something: %r", exc)
            return False

    async def _overheard(
        self, live: LiveTranscript, over: float, sound: asyncio.Task[bool] | None
    ) -> None:
        """Somebody said something. Do it if it was for Jarvis; otherwise leave no trace: the
        words are not shown, logged, or kept."""
        assert self._addressee is not None
        transcript, heard = await asyncio.gather(self._finished(live), self._whose(live))
        over_sound = (sound is not None and await sound) or await self._pc_is_playing()
        text = transcript.text
        if not self._may_act():
            return
        if heard is not None and not heard.you and not is_stop_command(text):
            log.info("Hands-free: %.1f s of speech, not your voice", heard.seconds)
            return
        if not text:
            if transcript.named and self._state is VoiceState.IDLE:
                await self._start_listening()  # only "Jarvis?": now it listens to you
            return
        if is_stop_command(text) and not self._agent.can_cancel_that(text):
            if transcript.named or self._agent.busy:
                await self.stop()
            return
        if self._agent.corrects(text) and (transcript.named or not over_sound):
            # "No, the other file" is about what Jarvis does now, so it does not wait in line. The
            # task ends, and these words go on with it (ADR-149).
            await self._bus.publish(TranscriptHeard(text, transcript.audio_ms, transcript.stt_ms))
            await self._finish_previous_turn()
            self._queue_turn(text, transcript, over, heard)
            return
        async with self._judging:
            if not starts_typing(text) and not await self._for_jarvis(transcript, over_sound):
                return
            if not self._may_act():
                return
            await self._bus.publish(TranscriptHeard(text, transcript.audio_ms, transcript.stt_ms))
            # A second command waits for the first instead of ending it: that is how you can ask
            # for three things in a row and go on with your work.
            self._queue_turn(text, transcript, over, heard)

    async def _whose(self, live: LiveTranscript, call: Audio | None = None) -> Heard | None:
        """Whether it is your voice. None while Jarvis knows no voice: then everybody counts."""
        if self._voice is None or not self._voice.known:
            return None
        speech = live.speech if call is None else np.concatenate([call, live.speech])
        try:
            return await asyncio.to_thread(self._voice.check, speech)
        except Exception:
            # Not a reason to let everybody in. The keys still work, for anybody.
            log.exception("Whose voice that was could not be checked")
            return Heard(False, 0.0, len(speech) / SAMPLE_RATE)

    async def _for_jarvis(self, transcript: Transcript, over_sound: bool) -> bool:
        assert self._addressee is not None
        began = time.perf_counter()
        verdict = await self._addressee.decide(
            transcript.text, named=transcript.named, before=self._before(), strict=over_sound
        )
        log.info(
            "Hands-free: %.1f s of speech, %s (%s, %d ms)",
            transcript.audio_ms / 1000,
            "for me" if verdict.for_jarvis else "not for me",
            verdict.why,
            (time.perf_counter() - began) * 1000,
        )
        return verdict.for_jarvis

    def _may_act(self) -> bool:
        """Whether what was overheard still counts: the ear may have been closed since, or a
        question asked, whose answer is listened to separately."""
        return self._open_ear and not self._mic_off and self._state in NOT_IN_THE_WAY

    def _before(self) -> Exchange | None:
        if self._last is None:
            return None
        you, jarvis, when = self._last
        return Exchange(you, jarvis, time.monotonic() - when)

    def _queue_turn(
        self, text: str, transcript: Transcript, over: float, heard: Heard | None = None
    ) -> None:
        queued = self._queue_end
        previous = queued if queued is not None and not queued.done() else self._turn_task

        async def in_turn() -> None:
            while previous is not None and not previous.done():
                running = previous is self._turn_task and self._agent.busy
                if running and await self._agent.make_room(text, in_line=True):
                    break
                await asyncio.wait({previous}, timeout=0.2)
            self._waiting.discard(task)
            self._turn_task = task
            if await self._begin_typing(text):  # after "open Claude", once Claude is there
                return
            self._speech_end = over
            await self._run_turn(text, transcript, private=not transcript.named, heard=heard)

        task = self._spawn(in_turn())
        self._waiting.add(task)
        self._queue_end = task

    def _drop_waiting(self) -> None:
        waiting, self._waiting = self._waiting, set()
        for task in waiting:
            task.cancel()

    # Typing by voice

    async def _begin_typing(self, text: str) -> bool:
        """ "Type", or "type buy a pen". False when the text is neither."""
        if self._dictation is None or self._vad is None:  # it ends each piece at a pause
            return False
        words = None if starts_typing(text) else words_to_type(text)
        if words is None and self._other_mic is not None:
            window = await self._other_mic.begin(text)
            if window is not None:
                self._writes_itself = window
                self._spawn(self._watch_other_mic(window))
                await self._listen_for_pieces(window, "the app is listening")
                return True
        if words is None and not starts_typing(text):
            return False
        if words is not None and not await self._agent.types_here(text, words):
            return False  # "type buy a pen in notepad": the tool brings Notepad to the front
        try:
            window = await asyncio.to_thread(self._dictation.place)
            if words is not None:
                await asyncio.to_thread(self._dictation.insert, words, window)
        except DictationError as exc:
            await self._set_state(self._rest_state)
            await self._speak(str(exc))
            return True
        if words is not None:
            await self._set_state(self._rest_state)
            return True
        await self._listen_for_pieces(window, "typing")
        return True

    async def _listen_for_pieces(self, window: int, what: str) -> None:
        self._typing, self._typing_quiet = window, 0
        if self._capture is Capture.OVERHEARD:
            self._capture = Capture.TYPING  # you already went on talking: that belongs to it
        await self._open_mic()
        self._spawn(self._cues.listening())
        await self._set_state(VoiceState.LISTENING, f'{what}: say "stop typing" when done')

    async def _watch_other_mic(self, window: int) -> None:
        """Its own time may run out, or you press its button: then this is over as well."""
        assert self._other_mic is not None
        while self._writes_itself == window:
            await asyncio.sleep(OTHER_MIC_CHECK_S)
            if self._writes_itself == window and not await self._other_mic.listening(window):
                await self._stop_typing("the app stopped listening")

    def _forget_typing(self) -> None:
        """Something else is wanted now. The app's microphone must not stay on behind it."""
        self._typing = None
        if self._writes_itself is not None:
            self._spawn(self._end_other_mic())

    async def _end_other_mic(self, command: str = "") -> None:
        window, self._writes_itself = self._writes_itself, None
        if window is not None and self._other_mic is not None:
            try:
                off = await self._other_mic.end(window, command)
            except Exception:
                log.exception("The app's microphone could not be turned off")
                off = False
            if not off:
                log.warning("The app's microphone may still be on")
                await self._speak(STILL_LISTENING)

    async def _type_piece(self, live: LiveTranscript) -> None:
        assert self._dictation is not None
        async with self._typing_lock:
            transcript, heard = await asyncio.gather(self._finished(live), self._whose(live))
            window = self._typing
            if window is None or not transcript.text:
                return
            if heard is not None and heard.somebody_else:
                log.info("Typing by voice: %.1f s of another voice left out", heard.seconds)
                return
            words, done = until_the_end(transcript.text)
            to_send = until_sent(transcript.text)
            if to_send is not None and await self._agent.is_command(SEND_IT):
                words, done = to_send, True  # in an app that sends, "send it" is not dictated
            else:
                to_send = None
            command = exact_call(transcript.text)
            for_jarvis = transcript.text[len(words) :] if done else ""
            if is_stop_command(transcript.text):
                words, done, for_jarvis = "", True, transcript.text
            elif command is not None and command[0] == "improve_prompt":
                await self._stop_typing("improving it", transcript.text)
                self._queue_turn(transcript.text, transcript, time.perf_counter())
                return
            try:
                if words and self._writes_itself is None:
                    await asyncio.to_thread(self._dictation.insert, words, window)
            except DictationError as exc:
                await self._stop_typing("could not type")
                await self._speak(str(exc))
                return
            except Exception:
                log.exception("Typing by voice failed")
                await self._stop_typing("could not type")
                await self._speak("I couldn't type that. The details are in the log file.")
                return
            if self._writes_itself is None:
                log.info("Typed %d characters by voice", len(words))
            if done:
                await self._stop_typing("done typing", for_jarvis)
            if to_send is not None:
                self._queue_turn(SEND_IT, transcript, time.perf_counter())

    async def _stop_typing(self, detail: str, command: str = "") -> None:
        """`command`: what ended it. An app that listens itself wrote that down too."""
        self._typing = None
        await self._end_other_mic(command)
        if self._capture is Capture.TYPING:
            self._drop_capture()
        await self._let_go_of_mic()
        await self._cues.cancelled()
        if self._state is VoiceState.LISTENING:
            await self._set_state(self._rest_state, detail)

    def _wake_armed(self) -> bool:
        if self._loading or time.monotonic() < self._wake_quiet_until:
            return False
        if self._state is VoiceState.SPEAKING:
            asked = self._pending_answer is not None and not self._pending_answer.done()
            return not asked and not self._says_its_name
        return self._state in (VoiceState.IDLE, VoiceState.THINKING)

    @property
    def _says_its_name(self) -> bool:
        """Only then can Jarvis's own voice call it: in seven minutes of it without the name, the
        wake word never came to more than 0.1 (ADR-196)."""
        return "jarvis" in self._saying.casefold()

    async def _start_listening(
        self, *, after_speaking: bool = False, call: Audio | None = None
    ) -> None:
        """Listen until the speaker pauses.

        After the wake word this starts at once, so "Hey Jarvis, open Notepad" works in one
        breath, and the `call` itself belongs to what Whisper hears. After Jarvis has asked
        something it starts after the beep, because the end of its own voice is still in the
        room."""
        if after_speaking:
            await self._cues.listening()
            self._mic.drain()  # drop audio recorded while the cue played
        else:
            self._spawn(self._cues.listening())
        await self._open_mic()  # for a question it may be closed
        self._begin_capture(Capture.ENDPOINT, call)
        self._listen_for_the_end()
        await self._set_state(VoiceState.LISTENING, "speak now")

    def _listen_for_the_end(self) -> None:
        self._capture = Capture.ENDPOINT
        self._endpointer = self._new_endpointer(self._cfg.max_utterance_s)

    def _new_endpointer(self, longest_s: float) -> Endpointer:
        return Endpointer(
            frame_ms=FRAME_MS,
            threshold=self._cfg.vad_threshold,
            end_silence_ms=self._cfg.end_silence_ms,
            max_ms=int(longest_s * 1000),
            no_speech_ms=int(self._cfg.no_speech_timeout_s * 1000),
        )

    async def _check_endpoint(self, live: LiveTranscript, chance: float) -> None:
        assert self._endpointer is not None
        verdict = self._endpointer.feed(chance)
        if (
            verdict is Endpoint.CONTINUE
            and self._instant
            and live.quiet_ms >= INSTANT_PAUSE_MS
            and live.settled_text
        ):
            verdict = Endpoint.DONE  # "pause the music" needs no more words: do it now
        if verdict is Endpoint.CONTINUE:
            return
        if verdict in (Endpoint.DONE, Endpoint.TOO_LONG):
            self._finish_command()
            await self._let_go_of_mic()
            return
        self._drop_capture()
        await self._let_go_of_mic()
        if self._pending_answer is not None and not self._pending_answer.done():
            self._pending_answer.set_result(Answer())  # silence after a question counts as no
        else:
            await self._nothing_heard()

    async def _check_hands_free(self, live: LiveTranscript) -> None:
        if live.quiet_ms >= HANDS_FREE_QUIET_S * 1000 or live.seconds >= HANDS_FREE_MAX_S:
            log.info("Hands-free dictation ended by itself after %.0f s", live.seconds)
            await self._finish_dictation()

    def _begin_capture(self, mode: Capture, call: Audio | None = None) -> None:
        self._drop_capture()
        self._capture = mode
        self._capture_id += 1
        self._hands_free = self._instant = False
        self._call = None
        if mode not in (Capture.OVERHEARD, Capture.TYPING):
            self._forget_typing()  # a key or the wake word: that is what you want now
            if self._vad is not None and not self._taking_notes:
                self._vad.reset()
        dictating = mode in (Capture.DICTATION, Capture.TYPING)
        shown = self._cfg.live_transcript and (self._show_dictation or not dictating)
        shown = shown and mode is not Capture.OVERHEARD  # it may be somebody's conversation
        capture_id = self._capture_id
        asked = self._pending_answer is not None and not self._pending_answer.done()
        early = None if dictating or asked else self._head_start
        if early is not None:
            early.begin()

        async def draft(text: str) -> None:
            """Words to show while you speak, and to open an app early (ADR-179), nothing more.
            Dictated words go only to this screen: they are not Jarvis's business, so no other
            client gets them."""
            if capture_id == self._capture_id and self._capture is not Capture.NONE:
                event = DictationDraft(text) if dictating else TranscriptPartial(text)
                await self._bus.publish(event)
                if early is not None:
                    self._spawn(early.words(text, yours))

        async def yours() -> bool:
            """A key is yours to press. After the wake word, it takes the voice Jarvis knows."""
            if mode is Capture.PUSH_TO_TALK or live is not self._live:
                return live is self._live
            heard = await self._whose(live)
            return live is self._live and (heard is None or heard.you)

        async def settled(text: str) -> None:
            if capture_id == self._capture_id:
                self._instant = await self._needs_nothing_more(text)

        self._live = live = LiveTranscript(
            self._stt,
            dictation=dictating,
            call=call,
            on_draft=draft if shown else None,
            on_settled=None if dictating else settled,
        )

    async def _needs_nothing_more(self, text: str) -> bool:
        """Whether this is a whole command that Jarvis can do without thinking about it."""
        if is_stop_command(text):
            return True
        if self._pending_answer is not None and not self._pending_answer.done():
            return parse_yes(text)
        return self._is_instant is not None and await self._is_instant(text)

    def _end_capture(self) -> LiveTranscript:
        """Stop recording. The caller gets the recording and finishes it."""
        live, self._live = self._live, None
        assert live is not None
        self._capture = Capture.NONE
        self._endpointer = None
        self._hands_free = False
        return live

    def _drop_capture(self) -> None:
        if self._live is not None:
            self._end_capture().cancel()

    async def _finished(self, live: LiveTranscript) -> Transcript:
        try:
            return await live.finish()
        except Exception:
            log.exception("Speech recognition failed")
            return Transcript("", int(live.seconds * 1000), 0)

    # Understanding and acting

    async def _process(self, live: LiveTranscript, *, by_key: bool, call: Audio | None) -> None:
        await self._set_state(VoiceState.TRANSCRIBING)
        heard: Heard | None = None
        asked = self._pending_answer is not None and not self._pending_answer.done()
        if by_key and not (asked and self._whose_answer):
            transcript = await self._finished(live)
        else:
            transcript, heard = await asyncio.gather(self._finished(live), self._whose(live, call))
        text = transcript.text
        answering = self._pending_answer is not None and not self._pending_answer.done()
        stranger = heard is not None and not heard.you and not answering
        if text and stranger and not is_stop_command(text):  # anybody may stop it
            await self._not_you(heard)
            return
        if text:
            await self._bus.publish(TranscriptHeard(text, transcript.audio_ms, transcript.stt_ms))
        await self._handle(transcript, Answer(text, heard, live.sound, live.speech))

    async def _not_you(self, heard: Heard | None) -> None:
        if heard is not None:
            log.info("Not your voice (%.2f, %.1f s of speech)", heard.score, heard.seconds)
        await self._cues.cancelled()
        await self._set_state(self._rest_state, "not your voice")
        await self._bus.publish(Announcement("voice", NOT_YOU))

    async def _handle(self, transcript: Transcript, answer: Answer) -> None:
        text = transcript.text
        answering = self._pending_answer is not None and not self._pending_answer.done()
        if not text:
            if answering:
                await self._set_state(VoiceState.AWAITING_ANSWER, "I didn't catch that")
                if self._hears_answers:
                    await self._start_listening(after_speaking=True)
            else:
                await self._nothing_heard()
            return
        if is_stop_command(text) and (answering or not self._agent.can_cancel_that(text)):
            await self.stop()
            return
        if answering:
            assert self._pending_answer is not None
            self._pending_answer.set_result(answer)
            return
        await self._make_room(text)
        if await self._begin_typing(text):
            return
        self._turn_task = self._spawn(self._run_turn(text, transcript, heard=answer.heard))

    async def _run_turn(
        self,
        text: str,
        transcript: Transcript,
        *,
        private: bool = False,
        heard: Heard | None = None,
    ) -> None:
        await self._set_state(VoiceState.THINKING)
        pre_turn_ms = int((time.perf_counter() - self._speech_end) * 1000)
        timings = {
            "audio_ms": transcript.audio_ms,
            "stt_ms": transcript.stt_ms,
            "pre_turn_ms": pre_turn_ms,
        }
        speech = SpeechStream() if self._stream_replies and not self._locked else None
        speaker = None if speech is None else asyncio.create_task(self._speak_stream(speech))
        try:
            result = await self._agent.run_turn(
                text, source="voice", timings=timings, speech=speech, private=private
            )
            first_audio = None if speaker is None else await speaker
        finally:
            if speaker is not None and not speaker.done():
                speaker.cancel()
        busy = self._state not in (VoiceState.THINKING, VoiceState.SPEAKING)
        if busy or self._turn_task is not asyncio.current_task():
            # You are speaking, or it went on in the background: the answer waits for a gap.
            if result.text and result.status is not TurnStatus.CANCELLED and not result.spoken:
                self._spawn(self.announce(f'About "{called(text)}": {result.text}'))
            return
        if result.status is not TurnStatus.CANCELLED:
            first_action = result.timings.get("first_tool_ms", result.timings.get("turn_ms", 0))
            self.heard_to_action_ms.append(pre_turn_ms + first_action)
            if result.text and not self._locked and not result.spoken:
                first_audio = time.perf_counter()  # about when a whole reply starts playing
                await self._speak(result.text)
            if first_audio is not None:
                # From the end of what you said to the first sound of the answer.
                ms = int((first_audio - self._speech_end) * 1000)
                self._agent.add_timings(result.turn_id, {"first_audio_ms": ms})
            self._last = (text, result.text, time.monotonic())
            if self._voice is not None and heard is not None:
                await asyncio.to_thread(self._voice.add, heard)
        if self._state in (VoiceState.THINKING, VoiceState.SPEAKING):
            await self._set_state(self._rest_state)

    async def _speak_stream(self, speech: SpeechStream) -> float | None:
        """Speak a reply as the model writes it. Waits quietly if it never writes one."""
        sentences = speech.sentences()
        first = await anext(sentences, None)
        if first is None:
            return None  # a tool call, a fast path answer, or an empty reply

        async def from_the_first() -> AsyncIterator[str]:
            self._saying = first
            yield first
            async for sentence in sentences:
                self._saying += f" {sentence}"
                yield sentence

        previous = self._state
        await self._set_state(VoiceState.SPEAKING)
        self._listen_over()
        try:
            return await speak_stream(self._tts, from_the_first())
        except asyncio.CancelledError:
            await self._tts.stop()
            raise
        except Exception:
            log.exception("Speech output failed")
            return None
        finally:
            await self._spoke(previous)

    async def _finish_previous_turn(self) -> None:
        self._drop_waiting()
        task = self._turn_task
        if task is not None and not task.done():
            self._agent.cancel()
            await self._tts.stop()
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=3)
            except (TimeoutError, asyncio.CancelledError):
                task.cancel()

    async def _make_room(self, text: str) -> None:
        """For what you just said: a longer task goes on in the background (ADR-176)."""
        if corrects(text):
            await self._finish_previous_turn()
            return
        if await self._agent.make_room(text):
            return
        task = self._turn_task
        if task is not None and not task.done():
            await self._tts.stop()  # its answer, which you talked over
            await asyncio.wait({task}, timeout=3)

    async def _interrupt(self) -> None:
        """You are about to say something: stop talking. A command that runs goes on, and what you
        say next decides about it."""
        self._ringing = False
        if self._state is VoiceState.SPEAKING:
            await self._tts.stop()
        if self._pending_answer is None or self._pending_answer.done():
            self._agent.hush()

    def _speaking(self) -> bool:
        """Whether you or Jarvis are speaking, or an answer is just about to be spoken."""
        if self._state is VoiceState.THINKING:
            return not self._agent.busy
        return self._state not in RESTING

    async def _speak(self, text: str) -> None:
        previous, self._saying = self._state, text
        await self._set_state(VoiceState.SPEAKING)
        self._listen_over()
        try:
            await self._tts.speak(text)
        except asyncio.CancelledError:
            await self._tts.stop()
            raise
        except Exception:
            log.exception("Speech output failed")
        finally:
            await self._spoke(previous)

    # Talking over it

    def _listen_over(self) -> None:
        """While Jarvis speaks, where you can talk to it without a key at all. Not over a question:
        its answer is listened to when it has been asked in full."""
        asked = self._pending_answer is not None and not self._pending_answer.done()
        closed = self._mic_off or self._taking_notes or self._typing is not None or asked
        if self._talk_over is None or closed or not (self._open_ear or self.wake_enabled):
            return
        if not hasattr(self._tts, "pause") or self._over is not None:
            return
        self._over = self._spawn(
            self._talk_over.listen(
                cast(Pausable, self._tts), lambda: LiveTranscript(self._stt), self._meant_over
            )
        )

    async def _meant_over(self, live: LiveTranscript) -> bool:
        """Somebody talked while Jarvis did, and it has paused. Whether that was for Jarvis; then
        this has dealt with it."""
        over = time.perf_counter()
        transcript, heard = await asyncio.gather(self._finished(live), self._whose(live))
        text = transcript.text
        if self._state is not VoiceState.SPEAKING:
            return False
        if not text:
            if not transcript.named or self._says_its_name or not (heard is None or heard.you):
                return False
            self._over = None  # only "Hey Jarvis": now it listens to you
            await self._interrupt()
            await self._start_listening()
            return True
        if echoes(text, self._saying) and not (heard is not None and heard.you):
            return False
        if is_stop_command(text):  # anybody may stop it
            self._spawn(self.stop())
            return True
        if heard is not None and not heard.you:
            return False
        if not transcript.named and not (
            self._open_ear and await self._for_jarvis(transcript, over_sound=True)
        ):
            return False
        await self._bus.publish(TranscriptHeard(text, transcript.audio_ms, transcript.stt_ms))
        self._over = None  # speaking ends now, and must not end this
        await self._interrupt()
        self._queue_turn(text, transcript, over, heard)
        return True

    def own_words(self, text: str) -> bool:
        """Whether a text is what Jarvis is just saying, heard back. Then nobody looks twice at it,
        which on a slow PC would be seconds of silence in the middle of a sentence."""
        return bool(text) and self._state is VoiceState.SPEAKING and echoes(text, self._saying)

    async def _spoke(self, previous: VoiceState) -> None:
        """After speaking: ignore our own echo for a moment and go back to the state before."""
        if self._over is not None:
            self._over.cancel()
            self._over = None
        if self._says_its_name:
            self._wake_quiet_until = max(self._wake_quiet_until, time.monotonic() + ECHO_TAIL_S)
            if self._wake is not None:
                self._wake.reset()
        if self._state is VoiceState.SPEAKING and previous is not VoiceState.SPEAKING:
            await self._set_state(previous)

    @property
    def _rest_state(self) -> VoiceState:
        return VoiceState.MUTED if self._mic_off else VoiceState.IDLE

    async def _nothing_heard(self) -> None:
        await self._cues.cancelled()
        going_on = VoiceState.THINKING if self._agent.busy else self._rest_state
        await self._set_state(going_on, "nothing heard")

    # Helpers

    async def _set_state(self, state: VoiceState, detail: str = "") -> None:
        if state is not self._state:
            log.debug("Voice: %s, then %s", self._state, state)
        self._state = state
        if self._capture is Capture.OVERHEARD and state not in NOT_IN_THE_WAY:
            self._drop_capture()  # Jarvis talks, or a key was pressed: that comes first
        if state in RESTING:
            self._idle.set()
        else:
            self._idle.clear()
        await self._bus.publish(VoiceStateChanged(state=state, detail=detail))

    def _spawn(self, coro: Coroutine[Any, Any, None]) -> asyncio.Task[None]:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._task_done)
        return task

    def _task_done(self, task: asyncio.Task[Any]) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            log.error("Voice task failed", exc_info=task.exception())
