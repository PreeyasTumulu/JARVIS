"""Hands-free listening with real speech and real models, and nobody in the room (ADR-127).

Windows' own voices say a mix of commands and talk between people. It goes through the real speech
detector, Whisper, the rules, and the local model, frame by frame, at the speed of a microphone.
What Jarvis would do is only written down: no app opens and nothing is typed.

Usage:
    uv run python scripts/hands_free_selftest.py          # about a minute
    uv run python scripts/hands_free_selftest.py --typing # "type", dictation, "stop typing"
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import numpy as np
from rich.console import Console

sys.path.insert(0, str(Path(__file__).parent))
from jarvis.app import build_app
from jarvis.config import load_settings
from jarvis.console import ConsoleChannel
from jarvis.core.agent import TurnResult, TurnStatus
from jarvis.core.speech import SpeechStream
from jarvis.voice.runner import create_session
from voice_selftest import frames_of, sapi_speech, silence

# What is said, and whether it is for Jarvis.
MIXED = [
    ("Open calculator.", True),
    ("Did you call the plumber about the leak?", False),
    ("Ten plus ten.", True),
    ("I think we should leave at six.", False),
    ("Play the song.", True),
    ("Can you close the door please?", False),
    ("Find my resume.", True),
    ("How was your day?", False),
    ("Set a timer for five minutes.", True),
    ("Send me the photos when you get home.", False),
    ("What is the capital of Peru?", True),
]
TYPING = [
    ("Open notepad.", True),
    ("Type.", True),
    ("Dear Ravi, thank you for the notes.", False),
    ("I will call you tomorrow at nine.", False),
    ("Stop typing.", False),
    ("Volume up.", True),
]
GAP_S = 1.6


class Silence:
    """Takes the place of the microphone, the speakers, and the beeps."""

    def __init__(self) -> None:
        self.active = False
        self.frames: asyncio.Queue[Any] = asyncio.Queue()

    async def start(self) -> None:
        self.active = True

    async def stop(self) -> None:
        self.active = False

    async def restart(self) -> None:
        self.active = True

    async def read(self) -> Any:
        return await self.frames.get()

    def drain(self) -> None: ...

    async def listening(self) -> None: ...

    async def cancelled(self) -> None: ...


class Typist:
    def __init__(self) -> None:
        self.typed: list[str] = []

    def place(self) -> int:
        return 1

    def insert(self, text: str, window: int | None = None) -> str:
        self.typed.append(text)
        return "typed"


async def run(script: list[tuple[str, bool]]) -> int:
    voices = await asyncio.gather(*(asyncio.to_thread(sapi_speech, text) for text, _ in script))
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        settings = load_settings(include_local=False, overrides={"data_dir": folder})
        app = build_app(settings, ConsoleChannel(Console()))
        await app.services.apps.entries()
        # The usual folder has the speech models; what is said and done stays in the scratch one.
        session = create_session(load_settings(include_local=False), app, wake_enabled=False)
        quiet, typist = Silence(), Typist()
        inside: Any = session
        inside._mic = inside._cues = quiet
        inside._dictation = typist
        inside._pc_plays = None  # whatever plays on this laptop now is not part of the test
        inside._voice = None  # a computer's voice is not yours
        started: list[tuple[str, float, bool]] = []
        logging.basicConfig(level=logging.WARNING, format="     %(message)s")
        logging.getLogger("jarvis.voice.session").setLevel(logging.INFO)

        async def run_turn(
            text: str, *, private: bool = False, speech: SpeechStream | None = None, **_: Any
        ) -> TurnResult:
            started.append((text, time.perf_counter(), private))
            if speech is not None:
                speech.finish()  # nothing to say, or the next command would wait for it
            return TurnResult("", "", TurnStatus.OK, iterations=0, latency_ms=0)

        app.agent.run_turn = run_turn  # type: ignore[method-assign, assignment]
        began = time.perf_counter()
        for model in (inside._stt, inside._vad):
            await asyncio.to_thread(model.load)
        await inside._addressee._judge([{"role": "user", "content": "Say yes."}])
        print(f"models ready in {time.perf_counter() - began:.1f} s", flush=True)
        runner = asyncio.create_task(session.run())
        await asyncio.sleep(0.2)
        await session.set_hands_free(True)
        ends: list[float] = []
        clock = time.perf_counter()
        for frame, ends_here in timeline(voices):
            clock += len(frame) / 16000
            await asyncio.sleep(max(0.0, clock - time.perf_counter()))
            quiet.frames.put_nowait(frame)
            if ends_here:
                ends.append(time.perf_counter())
        await asyncio.sleep(2)
        runner.cancel()
        await asyncio.gather(runner, return_exceptions=True)
        await app.aclose()
    return report(script, started, ends, typist.typed)


def timeline(voices: list[np.ndarray]) -> list[tuple[np.ndarray, bool]]:
    out = [(frame, False) for frame in frames_of(silence(0.8))]
    for voice in voices:
        padded = np.concatenate([voice, silence((-len(voice) % 1280) / 16000 + 0.0001)])
        said = frames_of(padded)
        out += [(frame, index == len(said) - 1) for index, frame in enumerate(said)]
        out += [(frame, False) for frame in frames_of(silence(GAP_S))]
    return out


def report(
    script: list[tuple[str, bool]],
    started: list[tuple[str, float, bool]],
    ends: list[float],
    typed: list[str],
) -> int:
    wrong = 0
    waits = []
    for index, (text, for_jarvis) in enumerate(script):
        after = ends[index + 1] if index + 1 < len(ends) else float("inf")
        mine = [turn for turn in started if ends[index] - 0.3 <= turn[1] < after]
        typing = text == "Type."  # it starts typing instead of a turn; the typed text shows it
        ok = bool(mine) == for_jarvis or typing
        wrong += not ok
        did = "ignored"
        if mine:
            wait = mine[0][1] - ends[index]
            waits.append(wait)
            did = f"did {mine[0][0]!r} after {wait:.2f} s" + ("" if mine[0][2] else " NOT PRIVATE")
        elif typing:
            did = "typing"
        print(f"{'ok  ' if ok else 'FAIL'} {text:45s} {did}")
    if typed:
        print("typed:", typed)
    if waits:
        print(f"from the last word to the start: {sorted(waits)[len(waits) // 2]:.2f} s (median)")
    print(f"{len(script) - wrong} of {len(script)} right")
    return int(wrong > 0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--typing", action="store_true")
    sys.exit(asyncio.run(run(TYPING if parser.parse_args().typing else MIXED)))
