"""The quick ear in front of Whisper (ADR-203): who is believed when. No model is loaded."""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from jarvis.core.everyday import fixed_phrase
from jarvis.core.fast_path import exact_call
from jarvis.voice import models
from jarvis.voice.hindi import HindiHeard
from jarvis.voice.quick_ear import LONGEST_S, QuickEar
from tests.conftest import FakeChannel, MakeApp
from tests.unit.downloads import serves
from tests.unit.test_hindi_voice import Ear as HindiEar
from tests.unit.test_stt_window import FakeModel, clip, names_book, transcriber

KNOWN = {"open notepad", "what's the weather", "call ravi", "yes"}


def understood(text: str) -> bool:
    return text.casefold().strip(".?!") in KNOWN


class Ear:
    def __init__(self, *answers: str | Exception) -> None:
        self.on, self.answers, self.asked = True, list(answers), 0

    def load(self) -> None: ...

    def hear(self, audio: Any) -> tuple[str, float]:
        self.asked += 1
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer, -0.1


@pytest.mark.parametrize(
    ("quick", "whisper", "text", "looks"),
    [
        ("Open notepad.", "", "Open notepad.", 0),  # a rule knows it: nobody else is asked
        ("Open note bad.", "Open notepad.", "Open notepad.", 1),  # only Whisper's is a command
        ("Why do cats purr?", "Why do cuts per?", "Why do cats purr?", 1),  # neither is
        ("Yes.", "This.", "This.", 1),  # a yes that only one of them heard is none
        ("Yes.", "Yes.", "Yes.", 1),
        ("", "Open notepad.", "Open notepad.", 1),
    ],
)
def test_whisper_is_asked_when_no_rule_knows_it(
    tmp_path: Path, quick: str, whisper: str, text: str, looks: int
) -> None:
    model = FakeModel((whisper, -0.1, 1.0))
    made = transcriber(model, tmp_path, quick=Ear(quick), understood=understood)
    assert made.transcribe(clip(2)).text == text
    assert len(model.options) == looks


@pytest.mark.parametrize(
    ("whisper", "quick", "text", "asked"),
    [
        ("Open notepad.", "", "Open notepad.", 0),
        ("Open note bad.", "Open notepad.", "Open notepad.", 1),
        ("Why do cuts per?", "Why do cats purr?", "Why do cats purr?", 1),
        ("Yes.", "", "Yes.", 0),  # Whisper's own yes counts as it always did
        ("This.", "Yes.", "This.", 1),
    ],
)
def test_on_a_graphics_card_whisper_goes_first(
    tmp_path: Path, whisper: str, quick: str, text: str, asked: int
) -> None:
    ear = Ear(quick)
    made = transcriber(FakeModel((whisper, -0.1, 1.0)), tmp_path, quick=ear, understood=understood)
    made.device = "cuda"
    assert made.transcribe(clip(2)).text == text
    assert ear.asked == asked


def test_a_fixed_phrase_is_enough_without_asking_the_rules(tmp_path: Path) -> None:
    def never(text: str) -> bool:
        raise AssertionError(text)

    model = FakeModel()
    made = transcriber(
        model, tmp_path, quick=Ear("What time is it?"), fixed=fixed_phrase, understood=never
    )
    assert made.transcribe(clip(1)).text == "What time is it?"
    assert model.options == []


def test_a_name_is_left_to_whisper(tmp_path: Path) -> None:
    """Whisper can be told who you know."""
    people = names_book("Karthik Reddy")
    model = FakeModel(("call Karthik", -0.1, 1.0), ("call Karthik", -0.1, 1.0))
    made = transcriber(model, tmp_path, people=people, quick=Ear("call Kartik"))
    assert "Karthik" in made.transcribe(clip(2)).text
    assert model.options


def test_live_words_come_from_the_quick_ear_alone(tmp_path: Path) -> None:
    model, ear = FakeModel(), Ear("open note", "and then we")
    made = transcriber(model, tmp_path, quick=ear, understood=understood)
    assert made.transcribe(clip(1), draft=True).text == "open note"
    assert made.transcribe(clip(1), draft=True, dictation=True).text == "and then we"
    assert model.options == []


def test_what_is_written_for_you_comes_from_whisper(tmp_path: Path) -> None:
    """It can be told your own words."""
    ear = Ear()
    made = transcriber(FakeModel(("We use Supabase.", -0.1, 1.0)), tmp_path, quick=ear)
    assert made.transcribe(clip(2), dictation=True).text == "We use Supabase."
    assert ear.asked == 0


def test_no_second_opinion_on_what_nobody_waits_for(tmp_path: Path) -> None:
    model = FakeModel()
    made = transcriber(model, tmp_path, quick=Ear("Open note bad."), understood=understood)
    assert made.transcribe(clip(2), stopped=lambda: False).text == "Open note bad."
    assert model.options == []


def test_while_hindi_is_on_whisper_does_it(tmp_path: Path) -> None:
    ear = Ear()
    model = FakeModel(("open notepad", -0.1, 1.0))
    made = transcriber(
        model, tmp_path, quick=ear, hindi=HindiEar(HindiHeard("", 0.05, 0.0)), understood=understood
    )
    assert made.transcribe(clip(2)).text == "open notepad"
    assert ear.asked == 0


def test_a_broken_quick_ear_costs_nothing_but_time(tmp_path: Path) -> None:
    made = transcriber(
        FakeModel(("open notepad", -0.1, 1.0)), tmp_path, quick=Ear(RuntimeError("no memory"))
    )
    assert made.transcribe(clip(2)).text == "open notepad"


def test_switched_off_it_is_not_asked(tmp_path: Path) -> None:
    ear = Ear()
    ear.on = False
    made = transcriber(FakeModel(("open notepad", -0.1, 1.0)), tmp_path, quick=ear)
    assert made.transcribe(clip(2)).text == "open notepad"


def test_called_by_name_it_knows(tmp_path: Path) -> None:
    """Without a key Jarvis only acts on what begins with its name."""
    made = transcriber(
        FakeModel(), tmp_path, quick=Ear("Jarvis, open notepad."), understood=understood
    )
    heard = made.transcribe(clip(2))
    assert heard.text == "open notepad."
    assert heard.named


def test_when_only_whisper_heard_the_name(tmp_path: Path) -> None:
    """The quick ear writes "Jadis" now and then, and hands-free listening needs the name."""
    model = FakeModel(("Jarvis, who won the cup?", -0.1, 1.0))
    ear = Ear("Jadis, who won the cup?")
    heard = transcriber(model, tmp_path, quick=ear, understood=understood).transcribe(clip(2))
    assert heard.named
    assert heard.text == "who won the cup?"


async def test_the_rules_say_what_they_know(make_app: MakeApp) -> None:
    agent = make_app().app.agent
    assert await agent.knows("open notepad")
    assert await agent.knows("what is 5 plus 6")
    assert not await agent.knows("why do cats purr when they sleep")


# The model


class FakeNano:
    def __init__(self) -> None:
        self.heard: list[float] = []

    def with_timestamps(self) -> FakeNano:
        return self

    def recognize(self, samples: Any, **options: Any) -> Any:
        assert options["language"] == "en"
        assert samples.dtype == np.float32
        self.heard.append(len(samples) / 16_000)
        return SimpleNamespace(text=" open notepad ", logprobs=[-0.1, -0.3])


def test_the_model_is_fetched_loaded_and_taken_away(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = {name: name.encode() * 3 for name in models.QUICK_FILES}
    sums = {n: (len(body), hashlib.sha256(body).hexdigest()) for n, body in data.items()}
    monkeypatch.setattr(models, "QUICK_FILES", sums)
    asked = serves(monkeypatch, data)
    nano = FakeNano()
    monkeypatch.setitem(sys.modules, "onnx_asr", SimpleNamespace(load_model=lambda **options: nano))
    ear = QuickEar(tmp_path)
    assert not ear.on
    assert ear.hear(clip(1))[0] == ""
    ear.fetch()
    ear.fetch()
    assert ear.on
    assert len(asked) == len(data)
    text, sure = ear.hear(clip(40))
    assert (text, round(sure, 2)) == ("open notepad", -0.2)
    assert nano.heard == [LONGEST_S]
    assert ear.forget()
    assert not ear.on
    assert not ear.forget()


# Turning it on


class Switch:
    def __init__(self) -> None:
        self.on, self.fetched = False, 0

    def fetch(self) -> None:
        self.fetched, self.on = self.fetched + 1, True

    def forget(self) -> bool:
        was, self.on = self.on, False
        return was


@pytest.mark.parametrize(
    "said", ["go back to the old hearing", "Go back to the old E.", "hear me like before"]
)
async def test_the_download_asks_first(make_app: MakeApp, said: str) -> None:
    h = make_app(channel=FakeChannel(confirm=True))
    ear = h.app.services.quick_ear = Switch()  # type: ignore[assignment]
    await h.app.agent.run_turn("hear me better")
    assert "489 MB" in h.channel.requests[0].summary
    assert ear.fetched == 1
    again = await h.app.agent.run_turn("use the better ear")
    assert len(h.channel.requests) == 1
    assert "already" in again.text
    await h.app.agent.run_turn(said)
    assert not ear.on


async def test_a_no_downloads_nothing(make_app: MakeApp) -> None:
    h = make_app(channel=FakeChannel(confirm=False))
    ear = h.app.services.quick_ear = Switch()  # type: ignore[assignment]
    await h.app.agent.run_turn("hear me better")
    assert ear.fetched == 0


async def test_it_says_that_it_knows_no_hindi(make_app: MakeApp) -> None:
    h = make_app(channel=FakeChannel(confirm=True))
    h.app.services.quick_ear = Switch()  # type: ignore[assignment]
    h.app.services.hindi = SimpleNamespace(on=True)  # type: ignore[assignment]
    result = await h.app.agent.run_turn("hear me better")
    assert "no Hindi" in result.text


def test_the_words_for_it() -> None:
    on, off = json.dumps({"on": True}), json.dumps({"on": False})
    assert exact_call("Hey Jarvis, hear me better") == ("hear_better", on)
    assert exact_call("turn off the better ear") == ("hear_better", off)
    assert exact_call("use the old air") == ("hear_better", off)  # what Whisper writes
    assert exact_call("Go back to the old year.") == ("hear_better", off)
    assert exact_call("Go back to the old hero.") == ("hear_better", off)
    assert exact_call("get better at chess") is None


async def test_the_rules_answer_from_the_thread_that_listens(make_app: MakeApp) -> None:
    """Whisper's thread asks the agent, which lives on the event loop."""
    agent, loop = make_app().app.agent, asyncio.get_running_loop()

    def ask() -> bool:
        return asyncio.run_coroutine_threadsafe(agent.knows("open notepad"), loop).result(5)

    assert await asyncio.to_thread(ask)
