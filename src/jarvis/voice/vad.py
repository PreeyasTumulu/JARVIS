"""Is someone speaking? Silero VAD, one 80 ms microphone frame at a time.

The model ships inside faster-whisper, so there is nothing to download and nothing extra to
install, and every way of talking to Jarvis can use it: it tells push-to-talk and dictation when
you pause (Whisper then starts before you let go, voice/live.py), it ends a "Hey Jarvis"
command, and it cuts a meeting into sentences for the notetaker (ADR-116).
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import numpy as np

from jarvis.voice.audio import Audio

CHUNK = 512  # samples the model takes at a time (32 ms)
CONTEXT = 64  # samples of the chunk before, which it also wants to see
STATE = (1, 1, 128)


def model_path() -> Path:
    from faster_whisper.utils import get_assets_path

    found = sorted(Path(get_assets_path()).glob("silero_vad*.onnx"))
    if not found:
        raise FileNotFoundError("faster-whisper came without its voice activity model")
    return found[-1]


class SpeechDetector:
    """Probability that a frame contains speech. Keeps its place between frames, so use one per
    microphone and `reset` it before a new recording."""

    def __init__(self) -> None:
        self._session: Any = None
        self._lock = threading.Lock()
        self.reset()

    def load(self) -> None:
        with self._lock:
            if self._session is not None:
                return
            import onnxruntime

            options = onnxruntime.SessionOptions()
            options.inter_op_num_threads = 1  # it needs a fraction of a millisecond
            options.intra_op_num_threads = 1
            options.log_severity_level = 4
            self._session = onnxruntime.InferenceSession(
                str(model_path()), options, providers=["CPUExecutionProvider"]
            )

    def reset(self) -> None:
        self._h = np.zeros(STATE, dtype=np.float32)
        self._c = np.zeros(STATE, dtype=np.float32)
        self._before = np.zeros(CONTEXT, dtype=np.float32)
        self._rest = np.zeros(0, dtype=np.float32)

    def probability(self, frame: Audio) -> float:
        """The highest probability in this frame, 0 to 1. Blocking, under a millisecond."""
        self.load()
        samples = np.concatenate([self._rest, frame.astype(np.float32) / 32768.0])
        best = 0.0
        while len(samples) >= CHUNK:
            chunk, samples = samples[:CHUNK], samples[CHUNK:]
            output, self._h, self._c = self._session.run(
                None,
                {
                    "input": np.concatenate([self._before, chunk])[None, :],
                    "h": self._h,
                    "c": self._c,
                },
            )
            self._before = chunk[-CONTEXT:]
            best = max(best, float(np.max(output)))
        self._rest = samples
        return best
