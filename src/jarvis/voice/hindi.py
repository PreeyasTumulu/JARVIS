"""Hindi, and Hindi mixed with English, as text (ADR-173).

Whisper's `small.en` knows no Hindi: "volume kam karo" comes out as something else in English. This
is a second, small ear for it: Shruti by Udgam Labs (Apache-2.0, 32 MB), which writes Hindi words
in Hindi letters and English words in English, and says whether it heard Hindi or English at all.
It runs on the processor with onnxruntime, next to Whisper on the graphics card, and Whisper's text
counts unless this one is sure that it was Hindi.

Three networks: the sound becomes a picture (`frontend`), the picture a memory (`encoder`), and the
`decoder` writes the text piece by piece while it looks at that memory. It keeps the few most
likely beginnings and goes on with those (a beam search).
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from jarvis.core.hindi_letters import roman
from jarvis.core.hinglish import english, has_hindi, is_hindi
from jarvis.core.hinglish_heard import NAMES, as_meant
from jarvis.voice import models
from jarvis.voice.audio import SAMPLE_RATE, Audio
from jarvis.voice.phrases import is_named, strip_wake_word

THREADS = 4
BEAMS = 3  # beginnings it follows at once
PIECES_PER_S, EXTRA_PIECES = 12, 8  # nobody talks faster
LONGEST_S = 30.0  # what it was trained on
MAYBE_HINDI, SURELY_HINDI = 0.3, 0.8  # chances (docs/benchmarks/hindi.md)
WHISPER_LOST = -0.8  # its average log chance: nine in ten Hindi sentences are below this


State = dict[str, np.ndarray]  # what the decoder remembers from piece to piece


@dataclass(frozen=True)
class HindiHeard:
    text: str  # Hindi letters and Latin ones, as it was said
    chance: float  # that it was Hindi and not English, 0 to 1
    sure: float  # the average log chance of a piece: 0 is certain
    ms: int = 0


def hindi_said(heard: HindiHeard, whisper_sure: float) -> str:
    """The sentence, when this ear is to be believed and not Whisper. "" when not.

    An English command in an Indian accent often sounds like Hindi to it, and the chance alone does
    not tell them apart. So it takes a whole command in Hindi, which is no accident, or a sentence
    with real Hindi words in it that Whisper could make nothing of. That one keeps its Hindi
    letters, for the model that translates it."""
    if heard.chance < MAYBE_HINDI or not heard.text:
        return ""
    text = roman(heard.text)
    asked = strip_wake_word(text)
    said = as_meant(asked)
    if english(said, NAMES) is None:
        lost = heard.chance >= SURELY_HINDI and whisper_sure < WHISPER_LOST
        if not (asked and lost and is_hindi(heard.text) and has_hindi(asked)):
            return ""
        said = " ".join(heard.text.split()[-len(asked.split()) :])
    return f"jarvis {said}" if is_named(text) else said


def _log_chances(scores: np.ndarray) -> np.ndarray:
    scores = scores - scores.max(-1, keepdims=True)
    return np.asarray(scores - np.log(np.exp(scores).sum(-1, keepdims=True)))


class HindiEar:
    """`hear` turns speech into text. It is on when its files are there: `fetch` brings them once,
    `forget` takes them away again."""

    def __init__(self, models_dir: Path) -> None:
        self._models_dir = models_dir
        self._folder = models.hindi_dir(models_dir)
        self._lock = threading.Lock()
        self._parts: tuple[Any, Any, Any] | None = None
        self._vocab: list[str] = []
        self._text = 0  # pieces below this are text, from here on languages
        self._start = self._end = 0
        self._languages: dict[str, int] = {}
        self._empty: State = {}

    @property
    def on(self) -> bool:
        return self._parts is not None or models.has_hindi(self._models_dir)

    def fetch(self) -> None:
        """Blocking. Download what is missing, 32 MB in all, and load it."""
        models.ensure_hindi_model(self._models_dir)
        self.load()

    def forget(self) -> bool:
        """Blocking. Stop listening for Hindi and delete the files. False when it was off."""
        was_on = self.on
        with self._lock:
            self._parts = None
        for name in models.HINDI_FILES:
            (self._folder / name).unlink(missing_ok=True)
        return was_on

    def load(self) -> None:
        """Blocking, about a second. Nothing to do while it is off."""
        with self._lock:
            if self._parts is not None or not models.has_hindi(self._models_dir):
                return
            import onnxruntime

            options = onnxruntime.SessionOptions()
            options.intra_op_num_threads = THREADS
            options.inter_op_num_threads = 1
            options.log_severity_level = 4
            parts = [
                onnxruntime.InferenceSession(
                    str(self._folder / f"{name}.onnx"), options, providers=["CPUExecutionProvider"]
                )
                for name in ("frontend", "encoder", "decoder")
            ]
            about = json.loads((self._folder / "shruti.json").read_text(encoding="utf-8"))
            settings = about["config"]
            self._vocab = about["vocab"]
            self._text, self._start, self._end = (settings[k] for k in ("text", "bos", "eos"))
            self._languages = {
                name: self._text + at for at, name in enumerate(settings["languages"])
            }
            self._hop = settings["hop"]
            for node in parts[2].get_inputs()[2:]:  # what the decoder remembers between pieces
                size = [n if isinstance(n, int) else 0 for n in node.shape]
                size[0] = 1
                whole = "int64" in node.type
                self._empty[node.name] = np.zeros(size, np.int64 if whole else np.float32)
            self._parts = (parts[0], parts[1], parts[2])

    @staticmethod
    def _step(
        decoder: Any, pieces: Iterable[Iterable[int]], memory: np.ndarray, state: State
    ) -> tuple[np.ndarray, State]:
        tokens = np.array([list(row) for row in pieces], np.int64)
        out = decoder.run(None, {"tokens": tokens, "cross": memory, **state})
        return out[0][:, 0], dict(zip(state, out[1:], strict=True))

    def hear(self, audio: Audio, *, only_if: float = 0.0) -> HindiHeard:
        """Blocking. Without any text when the chance of Hindi is below `only_if`: knowing that
        takes half the time of writing it down."""
        self.load()
        parts = self._parts
        if parts is None:  # turned off
            return HindiHeard("", 0.0, 0.0)
        frontend, encoder, decoder = parts
        began = time.perf_counter()
        samples = np.asarray(audio[: int(LONGEST_S * SAMPLE_RATE)], np.float32) / 32768.0
        picture = frontend.run(None, {"audio": samples[None]})[0]
        frames = np.array([len(samples) // self._hop], np.int64)
        memory = encoder.run(None, {"features": picture, "frames": frames})[0]
        first, state = self._step(decoder, [[self._start]], memory, dict(self._empty))
        two = first[0, [self._languages["hi"], self._languages["en"]]]
        chance = float(np.exp(_log_chances(two))[0])
        text, sure = "", 0.0
        if chance >= only_if:
            tag = self._languages["hi" if chance >= 0.5 else "en"]
            scores, state = self._step(decoder, [[tag]], memory, state)
            most = int(len(samples) / SAMPLE_RATE * PIECES_PER_S) + EXTRA_PIECES
            pieces, sure = self._search(decoder, scores, state, memory, most)
            text = self._written(pieces)
        return HindiHeard(text, chance, sure, int((time.perf_counter() - began) * 1000))

    def _search(
        self, decoder: Any, scores: np.ndarray, state: State, memory: np.ndarray, most: int
    ) -> tuple[list[int], float]:
        """The most likely text, by the average chance of its pieces, so that a short one does not
        win by being short."""
        rows: list[list[int]] = [[]]
        totals = np.zeros(1)
        done: list[tuple[float, list[int]]] = []
        for _ in range(most):
            scores[:, self._text :] = -np.inf
            ranked = totals[:, None] + _log_chances(scores)
            order = np.argsort(-ranked, axis=None)[: 2 * BEAMS]
            chosen: list[tuple[int, int, float]] = []
            for flat in order:
                row, piece = divmod(int(flat), ranked.shape[1])
                if piece == self._end:
                    done.append((float(ranked[row, piece]) / (len(rows[row]) + 1), rows[row]))
                else:
                    chosen.append((row, piece, float(ranked[row, piece])))
                if len(chosen) == BEAMS:
                    break
            best = max((score for score, _ in done), default=-np.inf)
            ahead = max((total / (len(rows[row]) + 2) for row, _, total in chosen), default=-np.inf)
            if not chosen or (len(done) >= BEAMS and ahead < best):
                break
            rows = [[*rows[row], piece] for row, piece, _ in chosen]
            totals = np.array([total for _, _, total in chosen])
            come_from = [row for row, _, _ in chosen]
            state = {
                name: value if name == "pos" else value[come_from] for name, value in state.items()
            }
            scores, state = self._step(decoder, [[row[-1]] for row in rows], memory, state)
        if not done:
            done = [(float(t) / (len(r) + 1), r) for t, r in zip(totals, rows, strict=True)]
        score, pieces = max(done, key=lambda one: one[0])
        return pieces, score

    def _written(self, pieces: Iterable[int]) -> str:
        """Pieces as text. One begins a word with a low line, and rare letters come as bytes."""
        out = bytearray()
        for piece in pieces:
            word = self._vocab[piece]
            if len(word) == 6 and word.startswith("<0x"):
                out.append(int(word[3:5], 16))
            elif not (word.startswith("<") and word.endswith(">")):
                out += word.encode("utf-8")
        return " ".join(out.decode("utf-8", "ignore").replace("\u2581", " ").split())
