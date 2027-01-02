"""How well Jarvis hears Hindi and Hinglish commands, and whether it takes English for Hindi
(ADR-173, docs/benchmarks/hindi.md).

    uv run python scripts/benchmark_hindi.py --hindi <folder> --english <folder> --out result.md

Computer voices read the commands of tests/fixtures/hindi.yaml, and recordings of people, cut to a
piece each, show whether Hindi and English are told apart. Everything goes the way that it goes in
Jarvis: both ears, the choice between them, and the rules. Right means that the same English command
came out. The voices and the recordings are fetched on GitHub (hindi.yml), never on your PC.
"""

from __future__ import annotations

import argparse
import statistics
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

import numpy as np
import yaml

from jarvis.config import VoiceSettings
from jarvis.core.everyday import fixed_phrase
from jarvis.core.hindi_letters import roman
from jarvis.core.hinglish import english, is_hindi
from jarvis.core.sounds import alike
from jarvis.voice.hindi import HindiEar
from jarvis.voice.stt import Transcriber

ROOT = Path(__file__).parents[1]
RATE = 16_000
VOICES = ("hi_IN-rohan-medium", "hi_IN-pratham-medium", "hi_IN-priyamvada-medium")
ENGLISH_VOICES = ("en_US-lessac-medium", "en_GB-alan-medium")
ENGLISH_COMMANDS = 50
PIECES_S = (1.5, 3.0)  # as long as a command
SAME = 85  # "call raahul": names are looked up by their sound afterwards


def listed(name: str) -> Any:
    return yaml.safe_load((ROOT / "tests/fixtures" / name).read_text(encoding="utf-8"))


def speaker(name: str, folder: Path) -> Callable[[str], np.ndarray]:
    from piper import PiperVoice
    from piper.download_voices import download_voice

    folder.mkdir(parents=True, exist_ok=True)
    if not (folder / f"{name}.onnx").exists():
        download_voice(name, folder)
    voice = PiperVoice.load(str(folder / f"{name}.onnx"))

    def say(text: str) -> np.ndarray:
        parts = [np.frombuffer(c.audio_int16_bytes, dtype=np.int16) for c in voice.synthesize(text)]
        sound, rate = np.concatenate(parts), voice.config.sample_rate
        at = np.arange(int(len(sound) * RATE / rate)) * rate / RATE
        out = np.interp(at, np.arange(len(sound)), sound.astype(np.float64))
        quiet = np.zeros(RATE // 4)
        return np.concatenate([quiet, out, quiet]).astype(np.int16)

    return say


def recordings(folder: Path, seconds: float, most: int) -> list[np.ndarray]:
    """A piece from the middle of every so many recordings."""
    import av  # comes with faster-whisper

    def load(path: Path) -> np.ndarray:
        resampler = av.AudioResampler(format="s16", layout="mono", rate=RATE)
        with av.open(str(path)) as file:
            frames = [out for frame in file.decode(audio=0) for out in resampler.resample(frame)]
        return np.concatenate([frame.to_ndarray().reshape(-1) for frame in frames])

    paths = sorted(p for p in folder.rglob("*") if p.suffix in (".wav", ".flac", ".mp3"))
    clips = [load(path) for path in paths[:: max(1, len(paths) // most)][:most]]
    size = int(seconds * RATE)
    return [c[len(c) // 3 : len(c) // 3 + size] for c in clips if len(c) > 2 * size]


def same(heard: str, got: str | None, meant: str) -> bool:
    """`model`: a question that no rule knows, and that is handed on as Hindi to be translated."""
    if got is None or meant == "model":
        return got is None and meant == "model" and is_hindi(heard)
    got, meant = got.casefold(), meant.casefold()
    return got.split()[0] == meant.split()[0] and alike(got, meant) >= SAME


class Listener:
    def __init__(self, models: Path) -> None:
        ear = HindiEar(models)
        ear.fetch()
        cfg = VoiceSettings(stt_device="cpu")
        self._stt = Transcriber(cfg, models, fixed=fixed_phrase, hindi=ear)
        self._stt.load()
        self.ms: list[float] = []

    def hear(self, sound: np.ndarray) -> str:
        """Without Whisper's second, careful look, which changes nothing for Hindi."""
        began = time.perf_counter()
        text = self._stt.transcribe(sound, stopped=lambda: False).text
        self.ms.append(1000 * (time.perf_counter() - began))
        return text


def commands(jarvis: Listener, models: Path) -> list[str]:
    lists, missed = listed("hindi.yaml"), []
    lines = [
        "| Voice | Sentences | Right | Another command | Not understood |",
        "|---|---|---|---|---|",
    ]
    for key in ("commands", "unseen"):
        for who in VOICES:
            say, right, other = speaker(who, models / "piper"), 0, 0
            for spoken, _, meant in lists[key]:
                heard = jarvis.hear(say(spoken))
                got = english(heard, lists["known"])
                if same(heard, got, meant):
                    right += 1
                    continue
                other += got is not None
                missed.append(f"{key} {who[6:9]}: {roman(spoken)} | {roman(heard)} | {got}")
            total, name = len(lists[key]), who[6:].removesuffix("-medium")
            counts = f"{total} | {right} | {other} | {total - right - other}"
            lines.append(f"| {name}, {key} | {counts} |")
    return [*lines, "", "Missed: what was said, what was heard, what it became", "", *missed]


def languages(jarvis: Listener, models: Path, folders: dict[str, Path], most: int) -> list[str]:
    """How much of it counts as Hindi, and how much of that would do something."""
    lines = ["| Recordings | Pieces | Taken as Hindi | of these a command |", "|---|---|---|---|"]
    acted = []
    groups: dict[str, Callable[[], list[np.ndarray]]] = {}

    def english_commands(who: str) -> list[np.ndarray]:
        say = speaker(who, models / "piper")
        return [say(text) for text in listed("addressed.yaml")["ask"][:ENGLISH_COMMANDS]]

    for who in (*ENGLISH_VOICES, *VOICES):
        groups[f"English commands, {who}"] = partial(english_commands, who)
    for what, folder in folders.items():
        for seconds in PIECES_S:
            groups[f"{what}, {seconds:g} s"] = partial(recordings, folder, seconds, most)
    for name, make in groups.items():
        heard = [jarvis.hear(clip) for clip in make()]
        does = [(text, done) for text in heard if (done := english(text))]
        hindi = sum(is_hindi(text) or english(text) is not None for text in heard)
        lines.append(f"| {name} | {len(heard)} | {hindi} | {len(does)} |")
        acted += [f"{name}: {roman(text)} | {done}" for text, done in does]
    return [*lines, "", "Commands among them", "", *acted]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    names = ("hindi", "english", "hinglish", "indian-english")
    for name in names:
        parser.add_argument(f"--{name}", type=Path, help="a folder with recordings of people")
    parser.add_argument("--models", type=Path, default=Path("models"))
    parser.add_argument("--most", type=int, default=100, help="recordings of each kind")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    given = {name: getattr(args, name.replace("-", "_")) for name in names}
    folders = {name.capitalize(): folder for name, folder in given.items() if folder}
    jarvis = Listener(args.models)
    first = commands(jarvis, args.models)
    took = f"{statistics.median(jarvis.ms):.0f} ms for a command, both ears on the processor"
    text = "\n".join([took, "", *languages(jarvis, args.models, folders, args.most), "", *first])
    print(text)
    if args.out:
        args.out.write_text(text + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
