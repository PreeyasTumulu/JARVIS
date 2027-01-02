"""Speech to text with faster-whisper. Runs on the CPU by default to leave the GPU for the LLM.

`stt_device = "cuda"` needs the `gpu` extra (cuBLAS and cuDNN as pip packages, ADR-062).

**Why it is quick.** Whisper always looks at 30 seconds: a two second command is padded with 28
seconds of nothing, and looking at that nothing is most of the work. Here a clip is padded only to
a short window (`stt_window_s`), which makes a command 4 to 5 times faster. The window has a
floor for a reason: with less than about 8 seconds Whisper starts repeating itself. When the quick
pass is unsure of what it heard, the clip gets a second, careful pass over the full 30 seconds, so
the time saved does not cost accuracy (ADR-115, measured in docs/benchmarks/voice.md).
"""

from __future__ import annotations

import contextlib
import logging
import os
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from jarvis.config import VoiceSettings
from jarvis.voice.audio import SAMPLE_RATE, Audio, rms
from jarvis.voice.hindi import MAYBE_HINDI, HindiHeard, hindi_said
from jarvis.voice.models import whisper_dir
from jarvis.voice.phrases import clean_dictation, clean_transcript, is_named

log = logging.getLogger(__name__)

MIN_AUDIO_MS = 300
MIN_RMS = 60.0  # below this the clip is effectively silence
FULL_WINDOW_S = 30.0  # what Whisper was trained on
WINDOW_MARGIN_S = 3.0  # silence after the clip, always
FRAMES_PER_S = 100  # of Whisper's spectrogram
# Average log probability below which the quick pass is checked again. A command is a few words
# with nothing around them to help, so it is checked sooner than a dictated sentence.
UNSURE_COMMAND, UNSURE_DICTATION = -0.3, -0.5
# A few words are too few for Whisper to be sure of, even when it has them right. When they are
# one of Jarvis's fixed phrases ("what time is it"), chance did not do that: no second look.
# Below this, a name that stood in the hint may only be repeated from it (docs/benchmarks/names.md).
SURE_OF_A_NAME = -0.2
FAIRLY_SURE = -1.0
REPEATS = 2.4  # text that compresses better than this is Whisper repeating itself
MAX_TOKENS_PER_S = 8  # no one speaks faster than this; stops a runaway early
MAX_TOKENS = 220  # for one window; Whisper has room for 448 with the hint
MAX_HINT_CHARS = 600  # about 200 tokens
HINT_STYLE = ". Here is the text, and it is for the report."
CAREFUL_BEAM = 5
# faster-whisper's own list has six temperatures. On a long clip it could not make sense of, that
# took over a minute; two tries find what there is to find.
CAREFUL_TEMPERATURES = (0.0, 0.4)


def add_cuda_libraries() -> bool:
    """Let CTranslate2 find cuBLAS and cuDNN from pip's NVIDIA packages, which keep their DLLs in
    site-packages/nvidia/*/bin where Windows does not look. False when they are not installed."""
    try:
        import nvidia  # the namespace package of nvidia-cublas-cu12 and nvidia-cudnn-cu12
    except ImportError:
        return False
    found = False
    for base in getattr(nvidia, "__path__", []):
        for folder in sorted(Path(base).glob("*/bin")):
            found = True
            os.environ["PATH"] = f"{folder}{os.pathsep}{os.environ.get('PATH', '')}"
            if hasattr(os, "add_dll_directory"):
                os.add_dll_directory(str(folder))
    return found


@dataclass(frozen=True)
class Transcript:
    text: str
    audio_ms: int
    stt_ms: int
    named: bool = False  # it called Jarvis by name; the name itself is no longer in the text


class People(Protocol):
    """Who may be named in a command (tools/messaging/names.py)."""

    def likely(self) -> list[str]: ...
    def hinted(self, text: str) -> str: ...
    def said(self, text: str, name: str) -> bool: ...
    def settle(self, text: str) -> tuple[str, list[str]]: ...
    def decide(self, first: str, again: str) -> str: ...


def _clip(hint: str) -> str:
    """As much of a list of words as Whisper reads, without half a word at the end."""
    return hint if len(hint) <= MAX_HINT_CHARS else hint[:MAX_HINT_CHARS].rsplit(",", 1)[0]


class Ear(Protocol):
    """Somebody who hears Hindi (voice/hindi.py)."""

    @property
    def on(self) -> bool: ...
    def load(self) -> None: ...
    def hear(self, audio: Audio, *, only_if: float = 0.0) -> HindiHeard: ...


class Second(Protocol):
    """Somebody who hears English better and sooner, and cannot be told names
    (voice/quick_ear.py)."""

    @property
    def on(self) -> bool: ...
    def load(self) -> None: ...
    def hear(self, audio: Audio) -> tuple[str, float]: ...


class ShortWindow:
    """Stands in for the model's `encode`, and hands it only the part of the 30 seconds that
    holds the clip. faster-whisper pads every clip to 30 seconds just before this call."""

    def __init__(self, encode: Callable[[Any], Any]) -> None:
        self._encode = encode
        self.frames: int | None = None  # None: all of it

    def __call__(self, features: Any) -> Any:
        if self.frames is not None and features.shape[-1] > self.frames:
            features = np.ascontiguousarray(features[..., : self.frames])
        return self._encode(features)


def _in_commands(names: Sequence[str]) -> str:
    """Names as part of commands. After a bare list of them, Whisper took the whole of "call
    Karthik" for a name, "Kolkartik"."""
    if len(names) < 3:
        return " ".join(f"call {name}." for name in names)
    return f"call {names[0]}, message {', '.join(names[1:-1])}, call {names[-1]}."


class Turns:
    """Who may use Whisper next. It takes one clip at a time, and what you are waiting for (a
    command, dictation) goes before what runs along by itself (live words, meeting notes)."""

    def __init__(self) -> None:
        self._free = threading.Condition()
        self._busy = False
        self._urgent = 0

    @contextlib.contextmanager
    def take(self, *, urgent: bool) -> Iterator[None]:
        with self._free:
            self._urgent += urgent
            try:
                while self._busy or (not urgent and self._urgent):
                    self._free.wait()
            finally:
                self._urgent -= urgent
            self._busy = True
        try:
            yield
        finally:
            with self._free:
                self._busy = False
                self._free.notify_all()


class Transcriber:
    def __init__(
        self,
        cfg: VoiceSettings,
        models_dir: Path,
        *,
        people: People | None = None,
        words: Sequence[str] = (),
        fixed: Callable[[str], bool] | None = None,
        heard: Callable[[str], str] | None = None,
        hindi: Ear | None = None,
        quick: Second | None = None,
    ) -> None:
        self._cfg = cfg
        self._models_dir = models_dir
        self._model: Any = None
        self._lock = threading.Lock()
        self._people = people  # the names around you, in commands only
        self._fixed = fixed  # whether a text is, word for word, a command Jarvis knows
        self._heard = heard  # puts misheard app names right, in commands only
        self._hindi = hindi  # hears Hindi next to Whisper, in commands only (ADR-173)
        self._beside = ThreadPoolExecutor(1, "hindi")
        self._quick = quick  # hears commands and live words before Whisper does (ADR-203)
        self._words = tuple(words)  # your own vocabulary, for dictation and notes
        self._window: ShortWindow | None = None
        self._turns = Turns()
        self.look_s = 0.0  # what a quick look took lately; live words keep out of its way
        self.device = "cpu"  # where the model ended up after load()
        self._model_device = "cpu"

    def load(self) -> None:
        """Load (and on first use download) the Whisper model. Blocking; call from a thread.

        "auto" uses the GPU when the `gpu` extra is installed and CUDA works, else the CPU; "cuda"
        insists on trying the GPU. Either way a GPU that fails (a missing DLL only shows up on the
        first transcription) means the CPU, never no speech at all.
        """
        for ear in (self._hindi, self._quick):
            try:
                if ear is not None:
                    ear.load()
            except Exception:  # Whisper still works
                log.exception("%s could not load", type(ear).__name__)
        with self._lock:
            if self._model is not None:
                return
            device = self._cfg.stt_device
            if device != "cpu" and not add_cuda_libraries():
                if device == "cuda":
                    log.warning("Whisper on the GPU needs: uv sync --extra gpu; using the CPU")
                device = "cpu"
            if device != "cpu":
                try:
                    self._model = self._open(device)
                    # Segments are lazy: only consuming them runs the GPU (and loads cuBLAS).
                    warm = np.zeros(SAMPLE_RATE, dtype=np.float32)
                    list(self._model.transcribe(warm, beam_size=1, language="en")[0])
                except Exception as exc:
                    log.warning("Whisper could not run on the GPU (%s); using the CPU", exc)
                    self._model = None
            if self._model is None:
                self._model = self._open("cpu")
            encode = getattr(self._model, "encode", None)
            if encode is not None:
                self._window = self._model.encode = ShortWindow(encode)
            self.device = "cpu" if device == "cpu" or self._model_device == "cpu" else "cuda"

    def _open(self, device: str) -> Any:
        from faster_whisper import WhisperModel

        started = time.perf_counter()
        compute = self._cfg.stt_compute_type
        if device != "cpu" and compute == "int8":
            compute = "int8_float16"  # int8 weights, float16 maths: the fast GPU setting
        options: dict[str, Any] = {
            "device": "cuda" if device != "cpu" else "cpu",
            "compute_type": compute,
            "cpu_threads": self._cfg.stt_cpu_threads,
            "download_root": str(whisper_dir(self._models_dir)),
        }
        try:
            # The downloaded copy first: at login the network may not be up yet, and asking
            # Hugging Face for updates on every start only adds delay.
            model = WhisperModel(self._cfg.stt_model, local_files_only=True, **options)
        except Exception:
            log.info("Whisper %s is not downloaded yet; fetching it", self._cfg.stt_model)
            model = WhisperModel(self._cfg.stt_model, **options)
        self._model_device = options["device"]
        log.info(
            "Whisper %s loaded on the %s in %.1fs",
            self._cfg.stt_model,
            "GPU" if options["device"] == "cuda" else "CPU",
            time.perf_counter() - started,
        )
        return model

    def transcribe(
        self,
        audio: Audio,
        *,
        dictation: bool = False,
        draft: bool = False,
        urgent: bool = True,
        stopped: Callable[[], bool] | None = None,
    ) -> Transcript:
        """Blocking. Returns empty text for clips that are too short or silent.

        Dictation is hinted with your own vocabulary instead of the command words, which would
        pull ordinary sentences toward app names, and keeps phrases a command would drop ("thank
        you", "Jarvis"). A `draft` is only for showing: one quick pass. It waits its turn, and so
        does anything that is not `urgent` (meeting notes). `stopped` is asked before the careful
        second pass, which can take seconds: False means the text is out of date already.
        """
        audio_ms = len(audio) * 1000 // SAMPLE_RATE
        if audio_ms < MIN_AUDIO_MS or rms(audio) < MIN_RMS:
            return Transcript("", audio_ms, 0)
        self.load()
        started = time.perf_counter()
        listens = self._hindi is not None and self._hindi.on and not (dictation or draft)
        beside = self._beside.submit(self._in_hindi, audio) if listens else None
        samples = audio.astype(np.float32) / 32768.0
        hint = self._hint(dictation)
        first = None if (dictation and not draft) or listens else self._quickly(audio)
        if first is not None and (draft or not self._needs_names(first)):
            by_name = not dictation and is_named(first)
            text = clean_dictation(first) if dictation else clean_transcript(first)
            text = text if self._heard is None or dictation else self._heard(text)
            took = int((time.perf_counter() - started) * 1000)
            return Transcript(text, audio_ms, took, by_name)
        with self._turns.take(urgent=urgent and not draft):
            began = time.perf_counter()
            text, sure = self._pass(samples, hint, quick=True, beam=1 if draft else None)
            self.look_s = time.perf_counter() - began
            unsure = UNSURE_DICTATION if dictation else UNSURE_COMMAND
            known = not dictation and sure > FAIRLY_SURE and self._fixed and self._fixed(text)
            heard_too = beside.result() if beside is not None and not known else None
            if heard_too is not None and (said := hindi_said(heard_too, sure)):
                took = int((time.perf_counter() - started) * 1000)
                return Transcript(clean_transcript(said), audio_ms, took, is_named(said))
            again = not draft and sure < unsure and not known and self._window is not None
            again = again and (stopped is None or stopped())
            named = False
            if self._people is not None and not (dictation or draft or known):
                heard = self._not_repeated(text, sure, samples)
                hint = hint if heard == text else self._cfg.stt_hint or None
                text, named = self._names_right(heard, samples, stopped)
            if again and not named:
                text, sure_now = self._pass(samples, hint, quick=False)
                if self._people is not None and not dictation:
                    text = self._not_repeated(text, sure_now, samples)
                    text = self._names_right(text, samples, stopped)[0]
        log.debug(
            "Looked at %.1f s in %.2f s, sure %.2f%s%s",
            audio_ms / 1000,
            self.look_s,
            sure,
            ", for show" if draft else "",
            f"; a second look took {time.perf_counter() - began - self.look_s:.2f} s"
            if again
            else "",
        )
        by_name = not dictation and is_named(text)
        text = clean_dictation(text) if dictation else clean_transcript(text)
        if self._heard is not None and not dictation:
            text = self._heard(text)
        return Transcript(text, audio_ms, int((time.perf_counter() - started) * 1000), by_name)

    def _quickly(self, audio: Audio) -> str | None:
        """What the quick ear makes of it. None when there is none, or it could make nothing."""
        if self._quick is None or not self._quick.on:
            return None
        try:
            text, sure = self._quick.hear(audio)
        except Exception:
            log.exception("The quick ear could not hear")
            return None
        log.debug("The quick ear is %.2f sure", sure)
        return text or None

    def _needs_names(self, text: str) -> bool:
        """Whether somebody is named. Whisper can be told who you know, so it hears that one."""
        if self._people is None or (self._fixed is not None and self._fixed(text)):
            return False
        right, near = self._people.settle(text)
        return right != text or bool(near)

    def _in_hindi(self, audio: Audio) -> HindiHeard | None:
        """What the ear for Hindi makes of it. Never a reason for having no text at all."""
        assert self._hindi is not None
        try:
            heard = self._hindi.hear(audio, only_if=MAYBE_HINDI)
        except Exception:
            log.exception("Hindi could not be heard")
            return None
        log.debug("Hindi with a chance of %.2f, in %d ms", heard.chance, heard.ms)
        return heard

    def _not_repeated(self, text: str, sure: float, samples: Any) -> str:
        """Whisper sometimes writes a name from the hint that nobody said: "Aishwarya" for
        "Abhishek". When it is not sure, the clip is heard once more without any names, and the
        name has to sound like what is heard then."""
        assert self._people is not None
        name = self._people.hinted(text) if sure < SURE_OF_A_NAME else ""
        if not name:
            return text
        plain = self._pass(samples, self._cfg.stt_hint or None, quick=True)[0]
        return text if self._people.said(plain, name) else plain

    def _names_right(
        self, text: str, samples: Any, stopped: Callable[[], bool] | None
    ) -> tuple[str, bool]:
        """(the sentence, whether a name in it is certain). A person who is named, but not by a
        name Jarvis knows, is listened for again with only the names in mind that sound like it
        (ADR-169)."""
        assert self._people is not None
        right, near = self._people.settle(text)
        if not near or not (stopped is None or stopped()):
            return right, right != text
        began = time.perf_counter()
        hint = _clip(f"{self._cfg.stt_hint} {_in_commands(near)}")
        again = self._pass(samples, hint, quick=True)[0]
        log.debug("Listened for a name again in %.2f s", time.perf_counter() - began)
        right = self._people.decide(text, again)
        return right, right != text

    def _hint(self, dictation: bool) -> str | None:
        """Words Whisper should expect. It spells a name it was told about, and guesses others."""
        names = self._people.likely() if self._people is not None else []
        if dictation:
            # Whisper copies the hint's style: after a bare list it left out the full stops.
            words = [*self._words, *names]
            hint = _clip(", ".join(words)) + HINT_STYLE if words else ""
        else:
            hint = _clip(" ".join(filter(None, (self._cfg.stt_hint, _in_commands(names)))))
        return hint or None

    def _pass(
        self, samples: Any, hint: str | None, *, quick: bool, beam: int | None = None
    ) -> tuple[str, float]:
        """One go at the clip: the text, and how sure Whisper is of it (0 is certain, and
        anything it said over and over is not sure at all)."""
        seconds = len(samples) / SAMPLE_RATE
        window = max(self._cfg.stt_window_s, seconds + WINDOW_MARGIN_S)
        short = quick and self._window is not None and window < FULL_WINDOW_S
        options: dict[str, Any] = {
            "beam_size": beam or self._cfg.stt_beam_size,
            "temperature": 0.0,  # one try: the careful pass is the second one
            "max_new_tokens": min(MAX_TOKENS, int(12 + seconds * MAX_TOKENS_PER_S)),
        }
        if not quick or not short:
            options["temperature"] = list(CAREFUL_TEMPERATURES)
            options["beam_size"] = max(options["beam_size"], CAREFUL_BEAM if not quick else 1)
        if short:
            assert self._window is not None
            silence = np.zeros(int(window * SAMPLE_RATE) - len(samples), dtype=np.float32)
            samples = np.concatenate([samples, silence])
            self._window.frames = int(window * FRAMES_PER_S) // 2 * 2
        try:
            segments, _info = self._model.transcribe(
                samples,
                language=self._cfg.stt_language,
                initial_prompt=hint,
                condition_on_previous_text=False,
                without_timestamps=True,
                vad_filter=False,  # endpointing already trimmed the clip
                **options,
            )
            # Lazy: only consuming the segments does the work.
            found = [
                segment
                for segment in segments
                if not (segment.no_speech_prob > 0.6 and segment.avg_logprob < -1.0)
            ]
        finally:
            if self._window is not None:
                self._window.frames = None
        repeats = any(segment.compression_ratio > REPEATS for segment in found)
        sure = min((segment.avg_logprob for segment in found), default=0.0)
        return " ".join(segment.text for segment in found), -10.0 if repeats else sure
