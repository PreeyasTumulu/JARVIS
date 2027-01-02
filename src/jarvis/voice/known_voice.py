"""Your voice, as Jarvis knows it: from five sentences, and a little better with use (ADR-171).

What is compared is not what you say but how you sound (voice/speaker.py). The five sentences stay
the measure for ever. Commands that surely were yours are added beside them, up to forty in all, so
a cold or another room is known after a while; but they never decide whether the next one is added,
or a stranger who slipped in once could take the place over.

It only makes Jarvis stricter. A voice that matches skips no question, and a recording of you
sounds like you: this keeps out the television and visitors, not a thief.

Everything stays in the data folder: the five recordings, so that the numbers can be made again for
a better model, and for later commands only their numbers.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import numpy as np

from jarvis.voice.audio import SAMPLE_RATE, Audio
from jarvis.voice.models import ensure_speaker_model
from jarvis.voice.speaker import SpeakerModel
from jarvis.voice.wake_training import save_wav

log = logging.getLogger(__name__)

MOST = 40  # voice prints kept, the five sentences included
# How alike a sentence has to be, by how many seconds of speech there are. Short ones say less
# about a voice. Set for people who sound alike because they share the room and the microphone:
# strangers with microphones of their own are far easier (docs/benchmarks/voice-check.md).
LIMITS = ((0.5, 0.30), (1.0, 0.45), (2.0, 0.50), (4.0, 0.55))
SURELY = 0.15  # so far below the limit it is hardly ever you, once there is a second to go by
LEARN_FROM = 0.70  # only what is surely you is added
LEARN_S = 1.5
SAME_PERSON = 0.40  # one of the five sentences against the others


class Embedder(Protocol):
    def load(self) -> None: ...
    def embed(self, audio: Audio) -> np.ndarray: ...


@dataclass(frozen=True)
class Heard:
    you: bool
    score: float  # 1 is the same sound, 0 nothing in common
    seconds: float  # of speech
    print: np.ndarray | None = field(default=None, repr=False, compare=False)

    @property
    def somebody_else(self) -> bool:
        """Surely not you, where leaving out your own words would be worse than letting one of
        somebody else through."""
        return self.seconds >= 1.0 and self.score < limit(self.seconds) - SURELY


def limit(seconds: float) -> float:
    lengths, scores = zip(*LIMITS, strict=True)
    return float(np.interp(seconds, lengths, scores))


def _middle(rows: np.ndarray) -> np.ndarray:
    middle = rows.mean(axis=0)
    return np.asarray(middle / max(float(np.linalg.norm(middle)), 1e-9), dtype=np.float32)


class KnownVoice:
    def __init__(
        self,
        folder: Path,
        models_dir: Path,
        *,
        model: Callable[[], Embedder] | None = None,
    ) -> None:
        self._folder = folder
        self._make = model or (lambda: SpeakerModel(ensure_speaker_model(models_dir)))
        self._model: Embedder | None = None
        self._lock = threading.Lock()
        self._given = np.empty((0, 0), dtype=np.float32)  # from the five sentences
        self._grown = np.empty((0, 0), dtype=np.float32)  # from commands since
        self._read()

    @property
    def _file(self) -> Path:
        return self._folder / "voice.npz"

    @property
    def known(self) -> bool:
        return len(self._given) > 0

    @property
    def prints(self) -> int:
        return len(self._given) + len(self._grown)

    def load(self) -> None:
        """Blocking. The model is only wanted once there is a voice to compare with."""
        if self.known:
            try:
                self.get_model()
            except Exception:  # the keys still work: no reason to go without any voice
                log.exception("Your voice can't be checked, so for now only the keys work")

    def get_model(self) -> Embedder:
        """Blocking. The first time ever it is fetched."""
        with self._lock:
            if self._model is None:
                model = self._make()
                model.load()
                self._model = model
            return self._model

    def embed(self, speech: Audio) -> np.ndarray:
        """Blocking. How this voice sounds, as a row of numbers."""
        return self.get_model().embed(speech)

    def same_person(self, row: np.ndarray, others: Sequence[np.ndarray]) -> bool:
        return not others or float(row @ _middle(np.asarray(others))) >= SAME_PERSON

    def check(self, speech: Audio) -> Heard:
        """Blocking, under a tenth of a second. Whether this is the voice Jarvis knows."""
        seconds = len(speech) / SAMPLE_RATE
        if not self.known or not len(speech):
            return Heard(False, 0.0, seconds)
        row = self.embed(speech)
        rows = np.vstack([self._given, self._grown]) if len(self._grown) else self._given
        score = float(row @ _middle(rows))
        return Heard(score >= limit(seconds), score, seconds, row)

    def add(self, heard: Heard) -> bool:
        """A command that was done. Its sound is kept when it is surely yours, measured by the
        five sentences alone."""
        room = MOST - len(self._given)
        if heard.print is None or heard.seconds < LEARN_S or not self.known or room < 1:
            return False
        if float(heard.print @ _middle(self._given)) < LEARN_FROM:
            return False
        rows = [*self._grown, heard.print][-room:]
        self._grown = np.asarray(rows, dtype=np.float32)
        self._write()
        return True

    def learn(self, clips: Sequence[Audio], prints: Sequence[np.ndarray]) -> None:
        """Blocking. A new voice in place of the old one: the recordings, and how they sound."""
        given = np.asarray(prints, dtype=np.float32)
        self._given, self._grown = given, np.empty((0, 0), dtype=np.float32)
        for number, clip in enumerate(clips, start=1):
            save_wav(self._folder / f"{number}.wav", clip)
        self._write()
        log.info("Learned a voice from %d sentences", len(given))

    def forget(self) -> bool:
        """The voice and its recordings are gone, and Jarvis listens to everybody again."""
        had = self.known
        self._given = self._grown = np.empty((0, 0), dtype=np.float32)
        for path in (*self._folder.glob("*.npz"), *self._folder.glob("*.wav")):
            path.unlink(missing_ok=True)
        return had

    def _write(self) -> None:
        self._folder.mkdir(parents=True, exist_ok=True)
        part = self._file.with_suffix(".part.npz")
        np.savez(part, given=self._given, grown=self._grown)
        part.replace(self._file)

    def _read(self) -> None:
        if not self._file.exists():
            return
        try:
            with np.load(self._file, allow_pickle=False) as rows:
                self._given, self._grown = rows["given"], rows["grown"]
        except (OSError, ValueError, KeyError) as exc:
            log.warning("What Jarvis knew of your voice can't be read (%s)", exc)
