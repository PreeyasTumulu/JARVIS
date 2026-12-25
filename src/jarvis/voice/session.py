"""The voice loop: push-to-talk or wake word, speech to text, the agent, and spoken replies.

Dictation shares the microphone and Whisper but not the agent: its hotkey records like
push-to-talk, and the text goes to the focused app instead of to the model (ADR-054).

Both keys work two ways. Hold one, talk, and let go; or tap it and take your hands off: a tapped
command ends when you pause, a tapped dictation when you tap again (ADR-117). Whatever you say is
transcribed while you say it (voice/live.py). While the notetaker runs, frames that are not part
of a command or dictation go to it.

Everything runs on the asyncio loop. Hotkeys arrive from their own thread through
`loop.call_soon_threadsafe(session.on_hotkey, ...)`, with the moment the key moved; blocking model
calls (Whisper, openWakeWord, Silero) run in worker threads. The microphone has a single reader,
`_frame_loop`, which routes each 80 ms frame to the recording, the endpointer, the notetaker, or
the wake word detector.
"""

from __future__ import annotations

import asyncio
import logging
import statistics
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine
from enum import StrEnum
from typing import Any, Protocol

import numpy as np

from jarvis.config import Settings
from jarvis.core.agent import Agent, TurnStatus
from jarvis.core.events import (
    DictationDraft,
    EventBus,
    TranscriptHeard,
    TranscriptPartial,
    VoiceLevel,
    VoiceStateChanged,
)
from jarvis.core.speech import SpeechStream
from jarvis.voice.audio import FRAME_MS, Audio
from jarvis.voice.dictation import DictationError
from jarvis.voice.endpoint import Endpoint, Endpointer
from jarvis.voice.live import LiveTranscript, SpeechToText
from jarvis.voice.phrases import is_stop_command, parse_yes
from jarvis.voice.stt import Transcript
from jarvis.voice.tts.base import TTSEngine, speak_stream

log = logging.getLogger(__name__)

WAKE_COOLDOWN_S = 1.5  # ignore the wake word right after it fired
ECHO_TAIL_S = 0.4  # ignore the wake word right after Jarvis stops speaking
MIC_STALL_S = 3.0  # an open microphone that sends nothing this long has died; reopen it
MIC_RETRY_S = 5.0  # wait between attempts while the microphone cannot be reopened
LOCK_CHECK_S = 1.0  # how often to ask Windows whether the PC is locked
LOCKED_NOTICE = "I have something for you. Unlock the PC to hear it."
NO_MICROPHONE = "I can't open the microphone. Is it plugged in, and allowed in Windows settings?"
MAX_MIC_DELAY_S = 0.3  # some drivers report nonsense
MAX_HELD = 10  # things waiting to be said after unlocking; the oldest go first
TAP_S = 0.3  # a key held shorter than this was tapped: carry on without it
INSTANT_PAUSE_MS = 480  # a pause this long ends a command Jarvis already knows ("next song")
HANDS_FREE_QUIET_S = 45.0  # a tapped dictation nobody is talking into any more ends by itself
HANDS_FREE_MAX_S = 900.0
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


class Capture(StrEnum):
    NONE = "none"
    PUSH_TO_TALK = "push_to_talk"
    ENDPOINT = "endpoint"  # after the wake word: record until the speaker pauses
    DICTATION = "dictation"  # like push-to-talk, but the text is typed into the focused app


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
    def insert(self, text: str) -> str: ...  # blocking; "typed", "pasted", or "" for nothing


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
        is_locked: Callable[[], bool] | None = None,
        on_locked: Callable[[bool], None] | None = None,
        is_instant: Callable[[str], Awaitable[bool]] | None = None,
        show_dictation: bool = False,
    ) -> None:
        if wake is not None and vad is None:
            raise ValueError("Wake word mode needs a VAD to hear when you have finished")
        self._agent = agent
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
        self._state = VoiceState.IDLE
        self._muted = False
        self._is_locked = is_locked
        self._locked = False
        self._lock_check_failed = False
        self._on_locked = on_locked
        self._held: list[str] = []  # announcements kept for after unlocking (ADR-076)
        self._idle = asyncio.Event()
        self._idle.set()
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
        self._frame_task: asyncio.Task[None] | None = None
        self._turn_task: asyncio.Task[None] | None = None
        self._pending_answer: asyncio.Future[str] | None = None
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
        return self.wake_enabled or self._taking_notes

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

        A spoken yes approves things and Jarvis does not know whose voice it is, so a question
        still waiting counts as no.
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
            self._pending_answer.set_result("")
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
            for parts in ((self._vad, self._stt, self._wake), (self._tts,)):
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
        try:
            if self._is_locked is not None:
                await self._check_lock()
                self._spawn(self._watch_lock())
            if self.wake_enabled and not self._mic_off:
                await self._open_mic()
            await self._set_state(self._rest_state)
            await asyncio.Event().wait()
        finally:
            await self.close()

    async def close(self) -> None:
        self._agent.cancel()
        self._drop_capture()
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
        self._agent.cancel()
        await self._tts.stop()
        self._drop_capture()
        await self._let_go_of_mic()  # a tapped recording has no key release to close it
        if self._pending_answer is not None and not self._pending_answer.done():
            self._pending_answer.set_result("")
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

    async def _say_held(self) -> None:
        """Back from a lock: say what came up meanwhile, unless it was locked again."""
        while self._held and not self._locked:
            while self._state not in RESTING:
                await self._idle.wait()
            text, *self._held = self._held
            await self._speak(text)

    async def ask_and_listen(self, prompt: str) -> str:
        """Speak a question and return the next thing the user says (used for confirmations).

        The question may belong to a command typed in the web UI, and the page may answer
        first; either way the session goes back to the state it was in before asking.
        """
        if self._mic_off:
            # Voice drops out of the race; the page or the terminal answers instead.
            raise RuntimeError("The microphone is off.")
        before = self._state
        resume: VoiceState = (
            before if before in (VoiceState.IDLE, VoiceState.THINKING) else VoiceState.THINKING
        )
        future: asyncio.Future[str] = asyncio.get_running_loop().create_future()
        self._pending_answer = future
        try:
            await self._speak(prompt)
            if not future.done():
                detail = (
                    "say it after the beep" if self.wake_enabled else "hold the hotkey to answer"
                )
                await self._set_state(VoiceState.AWAITING_ANSWER, detail)
                if self.wake_enabled and self._capture is Capture.NONE:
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
        live = self._end_capture()
        self._speech_end = time.perf_counter()
        self._spawn(self._process(live))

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
        if self._vad is not None and (live is not None or self._taking_notes):
            chance = self._vad.probability(frame)  # under half a millisecond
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
        if self._notes is not None and self._notes.active and self._state in RESTING:
            self._notes.feed(frame, chance)  # not while Jarvis itself is talking
        if self._wake is not None and self._wake_armed():
            score = await asyncio.to_thread(self._wake.score, frame)
            if score >= self._cfg.wake_threshold:
                log.info("Wake word detected (%.2f)", score)
                self._wake.reset()
                self._wake_quiet_until = time.monotonic() + WAKE_COOLDOWN_S
                await self._interrupt()
                await self._start_listening()

    def _wake_armed(self) -> bool:
        if self._loading or time.monotonic() < self._wake_quiet_until:
            return False
        return self._state in (VoiceState.IDLE, VoiceState.THINKING)

    async def _start_listening(self, *, after_speaking: bool = False) -> None:
        """Listen until the speaker pauses.

        After the wake word this starts at once, so "Hey Jarvis, open Notepad" works in one
        breath. After Jarvis has asked something it starts after the beep, because the end of its
        own voice is still in the room."""
        if after_speaking:
            await self._cues.listening()
            self._mic.drain()  # drop audio recorded while the cue played
        else:
            self._spawn(self._cues.listening())
        self._begin_capture(Capture.ENDPOINT)
        self._listen_for_the_end()
        await self._set_state(VoiceState.LISTENING, "speak now")

    def _listen_for_the_end(self) -> None:
        self._capture = Capture.ENDPOINT
        self._endpointer = Endpointer(
            frame_ms=FRAME_MS,
            threshold=self._cfg.vad_threshold,
            end_silence_ms=self._cfg.end_silence_ms,
            max_ms=int(self._cfg.max_utterance_s * 1000),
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
            self._pending_answer.set_result("")  # silence after a question counts as no
        else:
            await self._nothing_heard()

    async def _check_hands_free(self, live: LiveTranscript) -> None:
        if live.quiet_ms >= HANDS_FREE_QUIET_S * 1000 or live.seconds >= HANDS_FREE_MAX_S:
            log.info("Hands-free dictation ended by itself after %.0f s", live.seconds)
            await self._finish_dictation()

    def _begin_capture(self, mode: Capture) -> None:
        self._drop_capture()
        self._capture = mode
        self._capture_id += 1
        self._hands_free = self._instant = False
        if self._vad is not None and not self._taking_notes:
            self._vad.reset()
        dictating = mode is Capture.DICTATION
        shown = self._cfg.live_transcript and (self._show_dictation or not dictating)
        capture_id = self._capture_id

        async def draft(text: str) -> None:
            """Words to show while you speak, never to act on. Dictated words go only to this
            screen: they are not Jarvis's business, so no other client gets them."""
            if capture_id == self._capture_id and self._capture is not Capture.NONE:
                event = DictationDraft(text) if dictating else TranscriptPartial(text)
                await self._bus.publish(event)

        async def settled(text: str) -> None:
            if capture_id == self._capture_id:
                self._instant = await self._needs_nothing_more(text)

        self._live = LiveTranscript(
            self._stt,
            dictation=dictating,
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

    async def _process(self, live: LiveTranscript) -> None:
        await self._set_state(VoiceState.TRANSCRIBING)
        transcript = await self._finished(live)
        if transcript.text:
            await self._bus.publish(
                TranscriptHeard(transcript.text, transcript.audio_ms, transcript.stt_ms)
            )
        await self._handle(transcript)

    async def _handle(self, transcript: Transcript) -> None:
        text = transcript.text
        answering = self._pending_answer is not None and not self._pending_answer.done()
        if not text:
            if answering:
                await self._set_state(VoiceState.AWAITING_ANSWER, "I didn't catch that")
                if self.wake_enabled:
                    await self._start_listening(after_speaking=True)
            else:
                await self._nothing_heard()
            return
        if is_stop_command(text):
            await self.stop()
            return
        if answering:
            assert self._pending_answer is not None
            self._pending_answer.set_result(text)
            return
        await self._finish_previous_turn()
        self._turn_task = self._spawn(self._run_turn(text, transcript))

    async def _run_turn(self, text: str, transcript: Transcript) -> None:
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
                text, source="voice", timings=timings, speech=speech
            )
            first_audio = None if speaker is None else await speaker
        finally:
            if speaker is not None and not speaker.done():
                speaker.cancel()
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
        if self._state in (VoiceState.THINKING, VoiceState.SPEAKING):
            await self._set_state(self._rest_state)

    async def _speak_stream(self, speech: SpeechStream) -> float | None:
        """Speak a reply as the model writes it. Waits quietly if it never writes one."""
        sentences = speech.sentences()
        first = await anext(sentences, None)
        if first is None:
            return None  # a tool call, a fast path answer, or an empty reply

        async def from_the_first() -> AsyncIterator[str]:
            yield first
            async for sentence in sentences:
                yield sentence

        previous = self._state
        await self._set_state(VoiceState.SPEAKING)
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
        task = self._turn_task
        if task is not None and not task.done():
            self._agent.cancel()
            await self._tts.stop()
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=3)
            except (TimeoutError, asyncio.CancelledError):
                task.cancel()

    async def _interrupt(self) -> None:
        """New input arrived: stop talking, and drop the running command unless it is an answer."""
        if self._state is VoiceState.SPEAKING:
            await self._tts.stop()
        answering = self._pending_answer is not None and not self._pending_answer.done()
        if self._agent.busy and not answering:
            self._agent.cancel()

    async def _speak(self, text: str) -> None:
        previous = self._state
        await self._set_state(VoiceState.SPEAKING)
        try:
            await self._tts.speak(text)
        except asyncio.CancelledError:
            await self._tts.stop()
            raise
        except Exception:
            log.exception("Speech output failed")
        finally:
            await self._spoke(previous)

    async def _spoke(self, previous: VoiceState) -> None:
        """After speaking: ignore our own echo for a moment and go back to the state before."""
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
        await self._set_state(self._rest_state, "nothing heard")

    # Helpers

    async def _set_state(self, state: VoiceState, detail: str = "") -> None:
        self._state = state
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
