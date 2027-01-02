"""Where voice models live and how they get downloaded (into %LOCALAPPDATA%\\Jarvis\\models)."""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path

import httpx

from jarvis.config import Settings

log = logging.getLogger(__name__)

SPEAKER_FILE = "wespeaker_en_voxceleb_resnet34_LM.onnx"
SPEAKER_URL = (
    "https://huggingface.co/csukuangfj/speaker-embedding-models/resolve/"
    "7829dca2f727a909e19d85983779c16db91a8f98/" + SPEAKER_FILE
)
SPEAKER_SHA256 = "ce2c5db3fb2c438f1d58de35577c951bc27ea0d41ef74968de4a480a1a59e39b"
SPEAKER_BYTES = 26_530_589

# Shruti by Udgam Labs, Apache-2.0: Hindi with English in it, 4-bit weights, 32 MB (ADR-173)
HINDI_URL = (
    "https://huggingface.co/udgamlabs/Shruti-ONNX/resolve/"
    "a15d53d46583a36213432797e4f5318d9f552437/hi/onnx/"
)
HINDI_FILES = {  # bytes, SHA-256
    "frontend.onnx": (
        911_143,
        "0457d948c74b62e12b5d652d275269331092e13b22a2cdf64d2773c639a2b276",
    ),
    "encoder.onnx": (
        10_604_825,
        "8935017652b2fec8932d9eb220a4ae1d5287b8b05904820eadabdc64c0de63d0",
    ),
    "decoder.onnx": (
        20_480_122,
        "d6ad12693b4289fe5d8f23af5c87dffae9597aa5a585fffaea82fe54a3f27cc3",
    ),
    "shruti.json": (
        94_153,
        "82aa655fef9ace280b626f5cfbbbe9a9e417c5c997a2708480e65d33ec3bdc45",
    ),
}


# Cohere Transcribe 2.0 Nano, Apache-2.0: English, 8-bit weights, 489 MB (ADR-203)
QUICK_URL = (
    "https://huggingface.co/istupakov/cohere-transcribe-2.0-nano-onnx/resolve/"
    "973ca64d832712b3f731cf6c3aa6e36235400fe4/"
)
QUICK_FILES = {  # bytes, SHA-256
    "encoder-model.int8.onnx": (
        395_566_171,
        "6dbf416a67c1fd426b4b14af46351da7ab04d6068db56160cd56c5e515dd9534",
    ),
    "decoder-model.int8.onnx": (
        93_081_543,
        "294c0e8cbedd6e4a1dca5b35fb9a01e76ece91e398ca434f2ac2cbeef1a88598",
    ),
    "alignment.json": (
        527_544,
        "af2ca2afb9121c20ec68ab6c82aab44f810937f1923c6a45be3977443e9c12b2",
    ),
    "vocab.txt": (
        207_432,
        "21ab6cd6f8e45f78021764f2e904e66434ff3a82508463a7f0a218eada320899",
    ),
    "config.json": (
        503,
        "eb91ef4310ed2d7d7e3ec712c4c36c8cd5ac4abe832db1d67e0c8b2f3529402e",
    ),
}

# What the first start fetches: Whisper small.en, a Piper voice, and the wake word (ADR-182)
SPEECH_BYTES = 556_000_000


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


def speech_ready(settings: Settings) -> bool:
    """Whether Jarvis can hear and speak without fetching anything."""
    models, wake = settings.models_dir, settings.voice.wake_word
    voice = piper_voice_path(models, settings.tts.piper_voice)
    return bool(
        list(whisper_dir(models).glob(f"*{settings.voice.stt_model}/snapshots/*/model.bin"))
        and voice.exists()
        and voice.with_suffix(".onnx.json").exists()
        and list(wake_dir(models).glob(f"{wake}*.onnx"))
        and (wake_dir(models) / "silero_vad.onnx").exists()
    )


def ensure_speech(settings: Settings) -> None:
    """Fetch what is missing of it. Blocking; what was cut off goes on where it stopped."""
    from faster_whisper import download_model

    ensure_wake_models(settings.models_dir, settings.voice.wake_word)
    try:
        ensure_piper_voice(settings.models_dir, settings.tts.piper_voice)
    except ImportError:
        log.info("Piper is not installed; the voice of Windows is used")
    download_model(settings.voice.stt_model, cache_dir=str(whisper_dir(settings.models_dir)))


def speaker_model_path(models_dir: Path) -> Path:
    return models_dir / "speaker" / SPEAKER_FILE


def ensure_speaker_model(models_dir: Path) -> Path:
    """The voice check's model, 26.5 MB, fetched once."""
    path = speaker_model_path(models_dir)
    log.info("The voice check model: %s", "there" if path.exists() else "downloading")
    _fetch(SPEAKER_URL, path, SPEAKER_BYTES, SPEAKER_SHA256)
    return path


def _has(folder: Path, files: dict[str, tuple[int, str]]) -> bool:
    return all(
        (folder / name).exists() and (folder / name).stat().st_size == size
        for name, (size, _) in files.items()
    )


def quick_dir(models_dir: Path) -> Path:
    return models_dir / "quick-ear"


def has_quick_ear(models_dir: Path) -> bool:
    return _has(quick_dir(models_dir), QUICK_FILES)


def ensure_quick_ear(models_dir: Path) -> Path:
    """The quick ear for English, 489 MB in five files, fetched once."""
    folder = quick_dir(models_dir)
    for name, (size, digest) in QUICK_FILES.items():
        _fetch(QUICK_URL + name, folder / name, size, digest)
    return folder


def hindi_dir(models_dir: Path) -> Path:
    return models_dir / "hindi"


def has_hindi(models_dir: Path) -> bool:
    return _has(hindi_dir(models_dir), HINDI_FILES)


def ensure_hindi_model(models_dir: Path) -> Path:
    """The model that hears Hindi, 32 MB in four files, fetched once."""
    folder = hindi_dir(models_dir)
    for name, (size, digest) in HINDI_FILES.items():
        _fetch(HINDI_URL + name, folder / name, size, digest)
    return folder


def _fetch(url: str, path: Path, size: int, digest: str) -> None:
    """A file that is not exactly the known one is thrown away: these decide what was said, and
    who may give commands."""
    if path.exists() and path.stat().st_size == size:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    part, known = path.with_name(path.name + ".part"), hashlib.sha256()
    with (
        httpx.stream("GET", url, follow_redirects=True, timeout=120) as answer,
        part.open("wb") as file,
    ):
        answer.raise_for_status()
        for piece in answer.iter_bytes(1 << 20):  # some are too large to hold in memory
            known.update(piece)
            file.write(piece)
    if known.hexdigest() != digest:
        part.unlink()
        raise ValueError(f"{path.name} arrived, and it is not the expected file.")
    part.replace(path)
