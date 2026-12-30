"""Where voice models live and how they get downloaded (into %LOCALAPPDATA%\\Jarvis\\models)."""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path

import httpx

log = logging.getLogger(__name__)

SPEAKER_FILE = "wespeaker_en_voxceleb_resnet34_LM.onnx"
SPEAKER_URL = (
    "https://huggingface.co/csukuangfj/speaker-embedding-models/resolve/"
    "7829dca2f727a909e19d85983779c16db91a8f98/" + SPEAKER_FILE
)
SPEAKER_SHA256 = "ce2c5db3fb2c438f1d58de35577c951bc27ea0d41ef74968de4a480a1a59e39b"
SPEAKER_BYTES = 26_530_589


def whisper_dir(models_dir: Path) -> Path:
    return models_dir / "whisper"


def piper_voice_path(models_dir: Path, voice: str) -> Path:
    return models_dir / "piper" / f"{voice}.onnx"


def wake_dir(models_dir: Path) -> Path:
    return models_dir / "openwakeword"


def ensure_piper_voice(models_dir: Path, voice: str) -> Path:
    path = piper_voice_path(models_dir, voice)
    if not path.exists() or not path.with_suffix(".onnx.json").exists():
        from piper.download_voices import download_voice

        log.info("Downloading Piper voice %s", voice)
        path.parent.mkdir(parents=True, exist_ok=True)
        download_voice(voice, path.parent)
    return path


def ensure_wake_models(models_dir: Path, wake_word: str) -> dict[str, Path]:
    """Download the wake word, its feature models, and Silero VAD if missing."""
    folder = wake_dir(models_dir)
    if not list(folder.glob(f"{wake_word}*.onnx")) or not (folder / "silero_vad.onnx").exists():
        from openwakeword.utils import download_models

        log.info("Downloading openWakeWord models for %s", wake_word)
        folder.mkdir(parents=True, exist_ok=True)
        download_models([wake_word], target_directory=str(folder))
    matches = sorted(folder.glob(f"{wake_word}*.onnx"))
    if not matches:
        raise FileNotFoundError(f"No openWakeWord model named '{wake_word}' in {folder}")
    return {
        "wake": matches[-1],
        "melspec": folder / "melspectrogram.onnx",
        "embedding": folder / "embedding_model.onnx",
        "vad": folder / "silero_vad.onnx",
    }


def speaker_model_path(models_dir: Path) -> Path:
    return models_dir / "speaker" / SPEAKER_FILE


def ensure_speaker_model(models_dir: Path) -> Path:
    """The voice check's model, 26.5 MB, fetched once. A file that is not exactly the known one is
    thrown away: it decides who may give commands."""
    path = speaker_model_path(models_dir)
    if path.exists() and path.stat().st_size == SPEAKER_BYTES:
        return path
    log.info("Downloading the voice check model")
    answer = httpx.get(SPEAKER_URL, follow_redirects=True, timeout=120)
    answer.raise_for_status()
    if hashlib.sha256(answer.content).hexdigest() != SPEAKER_SHA256:
        raise ValueError("The voice check model that arrived is not the expected file.")
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    part.write_bytes(answer.content)
    part.replace(path)
    return path
