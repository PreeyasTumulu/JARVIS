"""Whisper's short window, the careful second pass, and who goes first. No model is loaded."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from jarvis.config import VoiceSettings
from jarvis.core.everyday import fixed_phrase
from jarvis.voice.stt import CAREFUL_TEMPERATURES, MAX_HINT_CHARS, ShortWindow, Transcriber, Turns


class FakeModel:
    """Like faster-whisper: pads to 30 seconds of spectrogram, then calls its own encode."""

    def __init__(self, *answers: tuple[str, float, float]) -> None:
        self.answers = list(answers)
        self.options: list[dict[str, Any]] = []
        self.seen: list[int] = []  # frames that reached the encoder

    def encode(self, features: Any) -> Any:
        self.seen.append(features.shape[-1])
        return features

    def transcribe(self, audio: Any, **options: Any) -> Any:
        self.options.append({**options, "seconds": len(audio) / 16_000})
        self.encode(np.zeros((80, 3000), dtype=np.float32))
        text, sure, repeats = self.answers.pop(0) if self.answers else ("hello there", -0.1, 1.0)
        segment = SimpleNamespace(
            text=text, avg_logprob=sure, compression_ratio=repeats, no_speech_prob=0.0
        )
        return iter([segment]), None


def transcriber(model: FakeModel, tmp_path: Path, **options: Any) -> Transcriber:
    settings = {k: v for k, v in options.items() if k.startswith("stt_")}
    rest = {k: v for k, v in options.items() if not k.startswith("stt_")}
    made = Transcriber(VoiceSettings(stt_device="cpu", **settings), tmp_path, **rest)
    made._open = lambda device: model  # type: ignore[method-assign]
    made.load()
    return made


def clip(seconds: float) -> Any:
    return np.full(int(seconds * 16_000), 1000, dtype=np.int16)


def test_a_short_clip_gets_a_short_window(tmp_path: Path) -> None:
    model = FakeModel()
    assert transcriber(model, tmp_path).transcribe(clip(2)).text == "hello there"
    assert model.seen == [1000]  # 10 seconds, not 30
    assert model.options[0]["seconds"] == 10  # padded with real silence
    assert model.options[0]["temperature"] == 0.0


def test_a_longer_clip_keeps_some_silence_behind_it(tmp_path: Path) -> None:
    model = FakeModel()
    transcriber(model, tmp_path).transcribe(clip(14))
    assert model.seen == [1700]


def test_a_clip_near_whispers_limit_gets_the_whole_window(tmp_path: Path) -> None:
    model = FakeModel()
    transcriber(model, tmp_path).transcribe(clip(28))
    assert model.seen == [3000]
    assert model.options[0]["seconds"] == 28


@pytest.mark.parametrize(
    ("heard", "sure", "looks"),
    [
        ("What time is it?", -0.6, 1),  # word for word a command: nothing to check
        ("Next song.", -0.6, 1),
        ("What time is it?", -1.3, 2),  # noise that happened to look like one
        ("Set a timer for fifteen minutes.", -0.6, 2),  # or was it fifty?
        ("Yes.", -0.6, 2),  # a yes has to be certain
    ],
)
def test_a_fixed_phrase_needs_no_second_look(
    tmp_path: Path, heard: str, sure: float, looks: int
) -> None:
    model = FakeModel((heard, sure, 1.0), (heard, -0.2, 1.0))
    made = transcriber(model, tmp_path, fixed=fixed_phrase)
    assert made.transcribe(clip(1)).text == heard
    assert len(model.options) == looks


def test_an_unsure_answer_is_checked_over_the_whole_window(tmp_path: Path) -> None:
    model = FakeModel(("gold ravi", -0.6, 1.0), ("call Ravi", -0.2, 1.0))
    assert transcriber(model, tmp_path).transcribe(clip(2)).text == "call Ravi"
    assert model.seen == [1000, 3000]
    assert model.options[1]["beam_size"] == 5
    assert model.options[1]["temperature"] == list(CAREFUL_TEMPERATURES)


@pytest.mark.parametrize(("stopped", "looks"), [(True, 2), (False, 1)])
def test_no_careful_pass_over_words_that_are_out_of_date(
    tmp_path: Path, stopped: bool, looks: int
) -> None:
    model = FakeModel(("Thanks.", -0.8, 1.0), ("That's it.", -1.1, 1.0))
    transcriber(model, tmp_path).transcribe(clip(0.5), stopped=lambda: stopped)
    assert len(model.options) == looks


def test_a_sure_answer_does_not_wait_to_see_whether_you_stopped(tmp_path: Path) -> None:
    def never() -> bool:
        raise AssertionError("asked")

    model = FakeModel(("call Ravi", -0.1, 1.0))
    assert transcriber(model, tmp_path).transcribe(clip(2), stopped=never).text == "call Ravi"


def test_whisper_repeating_itself_is_never_the_answer(tmp_path: Path) -> None:
    model = FakeModel(("next song next song next song", -0.05, 3.1), ("next song", -0.2, 1.0))
    assert transcriber(model, tmp_path).transcribe(clip(2)).text == "next song"


def test_a_draft_is_one_quick_try(tmp_path: Path) -> None:
    model = FakeModel(("gold ravi", -0.9, 1.0))
    assert transcriber(model, tmp_path).transcribe(clip(2), draft=True).text == "gold ravi"
    assert len(model.options) == 1


def test_no_wait_can_run_away(tmp_path: Path) -> None:
    """faster-whisper's six temperatures and no limit on words took over a minute on one clip."""
    model = FakeModel(("x", -3.0, 1.0), ("x", -3.0, 1.0))
    transcriber(model, tmp_path).transcribe(clip(28), dictation=True)
    assert len(model.options) == 2
    for options in model.options:
        assert options["max_new_tokens"] <= 220
        assert len(np.atleast_1d(options["temperature"])) <= 2


def test_the_old_way_is_one_setting_away(tmp_path: Path) -> None:
    model = FakeModel()
    transcriber(model, tmp_path, stt_window_s=30).transcribe(clip(2))
    assert model.seen == [3000]


def test_hints(tmp_path: Path) -> None:
    model = FakeModel()
    made = transcriber(model, tmp_path, names=lambda: ["Ravi", "Amma"], words=["LangGraph"])
    made.transcribe(clip(2))
    made.transcribe(clip(2), dictation=True)
    command, dictation = (options["initial_prompt"] for options in model.options)
    assert command.startswith("Jarvis, open")
    assert command.endswith("Ravi, Amma")
    assert dictation.startswith("LangGraph. ")
    assert "Jarvis" not in dictation  # none of the command words in an ordinary sentence

    many = transcriber(FakeModel(), tmp_path, words=["word"] * 500)
    assert len(many._hint(True) or "") <= MAX_HINT_CHARS + 60


def test_the_window_is_put_back_even_when_whisper_fails(tmp_path: Path) -> None:
    model = FakeModel()
    made = transcriber(model, tmp_path)

    def broken(audio: Any, **options: Any) -> Any:
        raise RuntimeError("no memory")

    model.transcribe = broken  # type: ignore[method-assign]
    with pytest.raises(RuntimeError):
        made.transcribe(clip(2))
    assert isinstance(model.encode, ShortWindow)
    assert model.encode.frames is None


def test_what_you_wait_for_goes_first() -> None:
    turns = Turns()
    order: list[str] = []
    started = threading.Event()

    def job(name: str, urgent: bool) -> None:
        with turns.take(urgent=urgent):
            order.append(name)

    def first() -> None:
        with turns.take(urgent=False):
            started.set()
            time.sleep(0.1)

    threads = [threading.Thread(target=first)]
    threads[0].start()
    started.wait()
    for name, urgent in (("notes", False), ("command", True)):
        threads.append(threading.Thread(target=job, args=(name, urgent)))
        threads[-1].start()
        time.sleep(0.02)
    for thread in threads:
        thread.join(timeout=5)
    assert order == ["command", "notes"]
