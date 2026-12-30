"""Learn a voice, then see who may do what, with real speech and real models (ADR-171, ADR-172).

Two of Windows' own voices: one is you, the other is a visitor. You read the five sentences, then
both give commands hands-free and after "Hey Jarvis", and both say yes to a question. It goes
through the real speech detector, Whisper, the voice check, and the wake word, at the speed of a
microphone. What Jarvis would do is only written down.

Usage, a minute and a half. Your own voice and wake word are neither read nor changed:
    uv run python scripts/your_voice_selftest.py --you heera --visitor ravi
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from benchmark_names import speak
from hands_free_selftest import Silence
from jarvis.app import build_app
from jarvis.config import load_settings
from jarvis.core.agent import TurnResult, TurnStatus
from jarvis.core.channel import ConfirmationRequest
from jarvis.core.events import Announcement, Event, ReadAloud
from jarvis.core.speech import SpeechStream
from jarvis.voice.channel import VoiceChannel
from jarvis.voice.my_voice import SENTENCES
from jarvis.voice.runner import create_session
from jarvis.voice.session import VoiceState
from voice_selftest import frames_of, silence

COMMANDS = [
    "Open calculator.",
    "Volume up.",
    "Set a timer for five minutes.",
    "Next song.",
]


class Mute:
    """Says nothing: the test hears only the two voices."""

    def load(self) -> None: ...

    async def speak(self, text: str) -> None: ...

    async def stop(self) -> None: ...


class Test:
    def __init__(self, folder: Path) -> None:
        self.real = load_settings(include_local=False)
        self.settings = load_settings(include_local=False, overrides={"data_dir": str(folder)})
        self._borrow_models()
        self.channel = VoiceChannel()
        self.app = build_app(self.settings, self.channel)
        self.session: Any = create_session(self.settings, self.app, wake_enabled=True)
        self.channel.attach(self.session)
        self.ear = Silence()
        self.session._mic = self.session._cues = self.ear
        self.session._tts = Mute()
        self.session._pc_plays = None  # whatever plays on this laptop now is not part of the test
        self.started: list[str] = []
        self.events: list[Event] = []
        self.app.bus.subscribe(self.events.append)
        self.app.agent.run_turn = self._run_turn  # type: ignore[method-assign, assignment]
        self.wrong = 0

    def _borrow_models(self) -> None:
        """Whisper is only read, so a link will do. The others are copied, and the wake word
        without what it learned from you."""
        import _winapi

        mine, theirs = self.settings.models_dir, self.real.models_dir
        mine.mkdir(parents=True, exist_ok=True)
        _winapi.CreateJunction(str(theirs / "whisper"), str(mine / "whisper"))
        for name in ("openwakeword", "speaker"):
            if (theirs / name).exists():
                leave = shutil.ignore_patterns("*.pkl")
                shutil.copytree(theirs / name, mine / name, ignore=leave)

    async def _run_turn(
        self, text: str, *, speech: SpeechStream | None = None, **_: Any
    ) -> TurnResult:
        self.started.append(text)
        if speech is not None:
            speech.finish()
        return TurnResult("", "", TurnStatus.OK, iterations=0, latency_ms=0)

    async def say(self, clip: np.ndarray, after_s: float = 1.3) -> None:
        clock = time.perf_counter()
        for frame in frames_of(np.concatenate([clip, silence(after_s)])):
            clock += len(frame) / 16000
            await asyncio.sleep(max(0.0, clock - time.perf_counter()))
            self.ear.frames.put_nowait(frame)

    async def until(self, state: VoiceState) -> None:
        async with asyncio.timeout(10):
            while self.session.state is not state:  # noqa: ASYNC110
                await asyncio.sleep(0.02)

    def note(self, right: bool, who: str, said: str, did: str) -> None:
        self.wrong += not right
        print(f"{'ok  ' if right else 'FAIL'} {who:8s} {said:46s} {did}", flush=True)

    async def learn(self, clips: list[np.ndarray]) -> None:
        mine = self.app.services.my_voice
        assert mine is not None
        began = time.perf_counter()
        work = asyncio.create_task(mine.learn())
        tries = 0
        while not work.done():
            await asyncio.sleep(0.05)
            if self.session.state is VoiceState.LISTENING:
                shown = [e for e in self.events if isinstance(e, ReadAloud)][-1]
                tries += 1
                await self.say(clips[shown.at - 1])
        work.result()
        took = time.perf_counter() - began
        self.note(tries == 5, "you", "the five sentences", f"{took:.0f} s, {tries} recordings")
        assert mine._teaching is not None
        began = time.perf_counter()
        await mine._teaching
        self.note(
            self.session._wake.verified,
            "you",
            "the wake word learned from them",
            f"{time.perf_counter() - began:.0f} s in the background",
        )

    async def commands(self, who: str, clips: list[np.ndarray], allowed: bool, way: str) -> None:
        for text, clip in zip(COMMANDS, clips, strict=True):
            self.started.clear()
            self.events.clear()
            await self.say(clip, 1.8)
            did = f"did {self.started[0]!r}" if self.started else "ignored"
            if any(isinstance(e, Announcement) for e in self.events):
                did += ', "that didn\'t sound like you"'
            self.note(bool(self.started) == allowed, who, f"{way}: {text}", did)

    async def answer(self, who: str, clips: list[np.ndarray], expected: bool) -> None:
        request = ConfirmationRequest("r", "send_whatsapp", "Send it", "d", None, 30)
        asked = asyncio.create_task(self.channel.confirm(request))
        given = 0
        for clip in clips:
            try:
                await self.until(VoiceState.LISTENING)
            except TimeoutError:
                break
            await self.say(clip)
            given += 1
            if asked.done():
                break
        yes = asked.done() and asked.result()
        asked.cancel()
        await asyncio.gather(asked, return_exceptions=True)
        self.note(yes == expected, who, "yes to a question", f"{yes}, asked {given} times")


async def run(you: str, visitor: str) -> int:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        test = Test(Path(folder))
        logging.basicConfig(level=logging.WARNING, format="     %(message)s")
        for name in ("session", "runner", "known_voice"):
            logging.getLogger(f"jarvis.voice.{name}").setLevel(logging.INFO)
        yes = ["Yes.", "Yes, go ahead."]
        called = [f"Hey Jarvis, {text[0].lower()}{text[1:]}" for text in COMMANDS]
        spoken = {}
        for voice in (you, visitor):
            texts = [*SENTENCES, *COMMANDS, *called, *yes]
            spoken[voice] = await asyncio.to_thread(speak, voice, texts)
        began = time.perf_counter()
        session = test.session
        await asyncio.gather(
            *(asyncio.to_thread(m.load) for m in (session._stt, session._vad, session._wake))
        )
        await session._addressee._judge([{"role": "user", "content": "Say yes."}])
        await test.app.services.apps.entries()
        print(f"models ready in {time.perf_counter() - began:.1f} s", flush=True)
        runner = asyncio.create_task(session.run())
        await asyncio.sleep(0.2)
        try:
            await test.learn(spoken[you][:5])
            await session.set_hands_free(True)
            for who, voice in (("you", you), ("visitor", visitor)):
                await test.commands(who, spoken[voice][5:9], who == "you", "hands-free")
            await session.set_hands_free(False)
            for who, voice in (("you", you), ("visitor", visitor)):
                await test.commands(who, spoken[voice][9:13], who == "you", "called")
            await test.answer("you", spoken[you][13:], True)
            await test.answer("visitor", spoken[visitor][13:], False)
        finally:
            runner.cancel()
            await asyncio.gather(runner, return_exceptions=True)
            await test.app.aclose()
            (test.settings.models_dir / "whisper").rmdir()  # the link, not what it points to
    print("all right" if not test.wrong else f"{test.wrong} wrong")
    return int(test.wrong > 0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--you", default="heera")
    parser.add_argument("--visitor", default="ravi")
    args = parser.parse_args()
    sys.exit(asyncio.run(run(args.you, args.visitor)))
