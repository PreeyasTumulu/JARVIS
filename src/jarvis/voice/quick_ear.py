"""A second ear for English: quicker on the processor than Whisper, and with fewer words wrong.

It is Cohere Transcribe 2.0 Nano (Apache-2.0), run by `onnx-asr`. Whisper keeps two jobs, because
nobody can tell this ear what to expect: a sentence with somebody's name in it, and dictation with
your own words in it (ADR-203, measured in docs/benchmarks/ears.md).
"""

from __future__ import annotations

import math
import threading
from pathlib import Path
from typing import Any

import numpy as np

from jarvis.voice import models
from jarvis.voice.audio import SAMPLE_RATE, Audio

LONGEST_S = 30.0  # it may leave words out of anything longer than 35 seconds


class QuickEar:
    """It is on when its files are there: `fetch` brings them once, `forget` takes them away."""

    def __init__(self, models_dir: Path, threads: int = 0) -> None:
        self._models_dir = models_dir
        self._threads = threads
        self._lock = threading.Lock()
        self._model: Any = None

    @property
    def on(self) -> bool:
        return self._model is not None or models.has_quick_ear(self._models_dir)

    def fetch(self) -> None:
        """Blocking. Download what is missing, 489 MB in all, and load it."""
        models.ensure_quick_ear(self._models_dir)
        self.load()

    def forget(self) -> bool:
        """Blocking. Go back to Whisper alone and delete the files. False when it was off."""
        was_on = self.on
        with self._lock:
            self._model = None
        for name in models.QUICK_FILES:
            (models.quick_dir(self._models_dir) / name).unlink(missing_ok=True)
        return was_on

    def load(self) -> None:
        """Blocking, one to three seconds. Nothing to do while it is off."""
        with self._lock:
            if self._model is not None or not models.has_quick_ear(self._models_dir):
                return
            import onnx_asr
            import onnxruntime

            options = onnxruntime.SessionOptions()
            options.intra_op_num_threads = self._threads
            options.log_severity_level = 4
            self._model = onnx_asr.load_model(
                path=models.quick_dir(self._models_dir),
                quantization="int8",
                sess_options=options,
                providers=["CPUExecutionProvider"],
            ).with_timestamps()

    def hear(self, audio: Audio) -> tuple[str, float]:
        """Blocking. What was said, and how sure it is of that: 0 is certain, like Whisper's."""
        self.load()
        model = self._model
        if model is None:  # turned off
            return "", -math.inf
        samples = np.asarray(audio[: int(LONGEST_S * SAMPLE_RATE)], np.float32) / 32768.0
        found = model.recognize(samples, sample_rate=SAMPLE_RATE, language="en", verbatim=False)
        chances = [float(chance) for chance in found.logprobs or ()]
        sure = sum(chances) / len(chances) if chances else 0.0
        return str(found.text).strip(), sure
