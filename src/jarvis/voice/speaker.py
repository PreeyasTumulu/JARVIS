"""Whose voice is this? A row of 256 numbers that describe a voice, whatever it says (ADR-171).

The model is WeSpeaker's ResNet34 (26.5 MB, CC BY 4.0), trained on VoxCeleb. It runs on
onnxruntime, which the speech detector and the wake word use already. It wants the same picture of
the sound that Kaldi draws: 80 mel bands, 25 ms wide, every 10 ms. That is `features`, in numpy.

It is a filter, not a lock: a short sentence says little about a voice, and a recording of you
sounds like you.
"""

from __future__ import annotations

import threading
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from jarvis.voice.audio import SAMPLE_RATE, Audio

WIDTH, STEP, FFT, BANDS = 400, 160, 512, 80  # 25 ms, every 10 ms
LONGEST_S = 6.0  # more tells no more, and takes longer
THREADS = 2


@lru_cache(maxsize=1)
def _shape() -> tuple[np.ndarray, np.ndarray]:
    """The window over each slice, and which frequencies belong to which band."""
    window = 0.54 - 0.46 * np.cos(2 * np.pi * np.arange(WIDTH) / (WIDTH - 1))

    def mel(hertz: Any) -> Any:
        return 1127.0 * np.log(1.0 + np.asarray(hertz) / 700.0)

    edges = np.linspace(mel(20.0), mel(SAMPLE_RATE / 2), BANDS + 2)
    heard = mel(np.arange(FFT // 2) * SAMPLE_RATE / FFT)
    low, middle, high = edges[:-2, None], edges[1:-1, None], edges[2:, None]
    bands = np.minimum((heard - low) / (middle - low), (high - heard) / (high - middle))
    return window, np.maximum(bands, 0.0)


def features(audio: Audio) -> np.ndarray:
    """[slices, 80]. The average is taken out, and with it most of what the microphone adds."""
    samples = np.asarray(audio, dtype=np.float64)
    if len(samples) < WIDTH:
        samples = np.pad(samples, (0, WIDTH - len(samples)))
    slices = np.lib.stride_tricks.sliding_window_view(samples, WIDTH)[::STEP]
    slices = slices - slices.mean(axis=1, keepdims=True)
    before = np.concatenate([slices[:, :1], slices[:, :-1]], axis=1)
    window, bands = _shape()
    power = np.abs(np.fft.rfft((slices - 0.97 * before) * window, FFT))[:, : FFT // 2] ** 2
    loud = np.log(np.maximum(power @ bands.T, np.finfo(np.float32).eps))
    return np.asarray(loud - loud.mean(axis=0), dtype=np.float32)


class SpeakerModel:
    """`embed` turns speech into its 256 numbers, of length one."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._session: Any = None
        self._lock = threading.Lock()

    def load(self) -> None:
        with self._lock:
            if self._session is not None:
                return
            import onnxruntime

            options = onnxruntime.SessionOptions()
            options.intra_op_num_threads = THREADS
            options.inter_op_num_threads = 1
            options.log_severity_level = 4
            self._session = onnxruntime.InferenceSession(
                str(self._path), options, providers=["CPUExecutionProvider"]
            )

    def embed(self, audio: Audio) -> np.ndarray:
        """Blocking, some tens of milliseconds."""
        self.load()
        longest = int(LONGEST_S * SAMPLE_RATE)
        row = self._session.run(None, {"feats": features(audio[:longest])[None]})[0][0]
        return np.asarray(row / max(float(np.linalg.norm(row)), 1e-9), dtype=np.float32)
