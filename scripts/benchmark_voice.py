"""How well Jarvis tells people apart by voice, with open recordings of real people (ADR-171).

Each speaker says five clips of about 2.5 s, as in "learn my voice". Then other clips of 1 to 4
seconds are compared with that profile: the speaker's own, and those of everybody else. Once as
recorded, and once with other people talking quietly in the background.

    uv run python scripts/benchmark_voice.py <folder with wav or flac files> --speaker <regex>

The first group of the regex is who speaks: "([a-z]+_\\d+)_" for tem_01208_00000123456.wav. With
--word yes the clips are single words, in a folder for each word, and the question is whether a
bare "yes" gives a person away after they said other things. The recordings are fetched on GitHub,
never on your PC (voice.yml).
"""

from __future__ import annotations

import argparse
import random
import re
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np

from jarvis.config import load_settings
from jarvis.voice.models import ensure_speaker_model
from jarvis.voice.speaker import SpeakerModel
from jarvis.voice.vad import SpeechDetector

RATE, FRAME = 16_000, 1280
SECONDS = (1.0, 1.5, 2.0, 3.0, 4.0)
LIMITS = (0.25, 0.30, 0.35, 0.40, 0.45, 0.50, 0.55)
ENROL, ENROL_S, OWN = 5, 2.5, 8


def load(path: Path) -> np.ndarray:
    import av  # comes with faster-whisper; reads wav and flac

    resampler = av.AudioResampler(format="s16", layout="mono", rate=RATE)
    with av.open(str(path)) as file:
        frames = [out for frame in file.decode(audio=0) for out in resampler.resample(frame)]
    return np.concatenate([frame.to_ndarray().reshape(-1) for frame in frames])


def speech(audio: np.ndarray, detector: SpeechDetector) -> np.ndarray:
    detector.reset()
    frames = [audio[i : i + FRAME] for i in range(0, len(audio) - FRAME + 1, FRAME)]
    kept = [frame for frame in frames if detector.probability(frame) >= 0.3]
    return np.concatenate(kept) if kept else audio[:0]


def mixed(clip: np.ndarray, others: np.ndarray, db: float) -> np.ndarray:
    """The clip with other people talking, this much quieter."""
    loud = np.sqrt(np.mean(clip.astype(np.float64) ** 2))
    noise = np.resize(others, len(clip)).astype(np.float64)
    noise *= loud * 10 ** (-db / 20) / max(float(np.sqrt(np.mean(noise**2))), 1.0)
    return np.asarray(np.clip(clip + noise, -32768, 32767), dtype=np.int16)


def table(title: str, own: dict[float, list[float]], other: dict[float, list[float]]) -> str:
    lines = [
        f"### {title}",
        "",
        "| Speech | own, 5th percentile and middle | others, 95th and 99th |"
        + "".join(f" {limit:.2f} |" for limit in LIMITS)
        + " others let in when 5% of your own are lost |",
        "|---|---|---|" + "---|" * (len(LIMITS) + 1),
    ]
    for seconds in own:
        mine, theirs = np.array(own[seconds]), np.array(other[seconds])
        if not len(mine) or not len(theirs):
            continue
        cells = "".join(
            f" {(mine < limit).mean():.1%} / {(theirs >= limit).mean():.1%} |" for limit in LIMITS
        )
        five = np.percentile(mine, 5)
        lines.append(
            f"| {seconds} s | {five:.2f}, {np.median(mine):.2f} | {np.percentile(theirs, 95):.2f}, "
            f"{np.percentile(theirs, 99):.2f} |{cells} {(theirs >= five).mean():.1%} |"
        )
    lines += ["", "In the columns: own clips lost / other people's clips let in, at that limit."]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--speaker", required=True, help="regex; its first group is the speaker")
    parser.add_argument("--word", help="only this word is tested; its folder has its name")
    parser.add_argument("--speakers", type=int, default=60)
    parser.add_argument("--files", type=int, default=40, help="at most, of each speaker")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    rnd = random.Random(3)
    found: dict[str, list[Path]] = defaultdict(list)
    for path in sorted(p for p in args.folder.rglob("*") if p.suffix in (".wav", ".flac")):
        if match := re.search(args.speaker, path.as_posix()):
            found[match.group(1)].append(path)
    model = SpeakerModel(ensure_speaker_model(load_settings().models_dir))
    detector = SpeechDetector()
    need = int(ENROL * ENROL_S + OWN * max(SECONDS)) + 1
    people: dict[str, Any] = {}
    names = sorted(found)
    rnd.shuffle(names)
    for name in names:
        if len(people) >= args.speakers:
            break
        paths = rnd.sample(found[name], len(found[name]))
        if args.word:
            tested = [p for p in paths if p.parent.name == args.word][: OWN + 3]
            others = [p for p in paths if p.parent.name != args.word][: 3 * ENROL]
            if len(tested) < 5 or len(others) < 3 * ENROL:
                continue
            words = [speech(load(path), detector) for path in others]
            said = [clip for path in tested if len(clip := speech(load(path), detector)) > RATE / 5]
            if len(said) >= 5:
                people[name] = [np.concatenate(words[i::ENROL]) for i in range(ENROL)], said
            continue
        clips = [speech(load(path), detector) for path in paths[: args.files]]
        if sum(map(len, clips)) >= need * RATE:
            people[name] = np.concatenate(clips)
    babble = np.concatenate(
        [p[0][0] if isinstance(p, tuple) else p[-4 * RATE :] for p in people.values()]
    )
    ways: dict[str, Any] = {"": lambda scores: scores[0]}  # by the five sentences together
    if args.word:  # or by the one that has the word in it
        ways[", by the last sentence alone"] = lambda scores: scores[-1]
        ways[", by both"] = lambda scores: (scores[0] + scores[-1]) / 2
    profiles: dict[str, np.ndarray] = {}
    tests: dict[float, list[Any]] = defaultdict(list)
    took: list[float] = []

    def embed(clip: np.ndarray) -> np.ndarray:
        began = time.perf_counter()
        row = model.embed(clip)
        took.append(time.perf_counter() - began)
        return row

    for name, voice in people.items():
        if isinstance(voice, tuple):  # the last of the five sentences says "yes" three times
            words, said = voice
            last = np.concatenate([*said[:3], words[-1]])
            first, rest = [*words[:-1], last], {0.5: said[3:]}
        else:
            size = int(ENROL_S * RATE)
            first = [voice[i * size : (i + 1) * size] for i in range(ENROL)]
            left = voice[ENROL * size :]
            rest = {
                s: [left[int(i * 4 * RATE) :][: int(s * RATE)] for i in range(OWN)] for s in SECONDS
            }
        rows = [embed(clip) for clip in first]
        mean = np.mean(rows, axis=0)
        profiles[name] = np.vstack([mean / np.linalg.norm(mean), *rows])
        for seconds, clips in rest.items():
            for clip in clips:
                tests[seconds].append((name, embed(clip), embed(mixed(clip, babble, 10.0))))
    text = [f"{len(profiles)} speakers, {len(took)} clips, {np.mean(took) * 1000:.0f} ms each"]
    for which, title in ((1, "As recorded"), (2, "Others talking in the background, 10 dB")):
        for way, count in ways.items():
            own: dict[float, list[float]] = {s: [] for s in tests}
            other: dict[float, list[float]] = {s: [] for s in tests}
            for seconds, rows in tests.items():
                for row in rows:
                    for name, profile in profiles.items():
                        score = count(profile @ row[which])
                        (own if name == row[0] else other)[seconds].append(float(score))
            text.append(table(title + way, own, other))
    report = "\n\n".join(text)
    print(report)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(report + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
