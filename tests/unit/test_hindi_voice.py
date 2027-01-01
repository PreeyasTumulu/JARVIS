"""Hindi from the microphone to the tool: who hears it, who translates it, what stays here, and how
it is turned on (ADR-173). No model is loaded and nothing is downloaded."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import numpy as np
import pytest

from jarvis.core.everyday import fixed_phrase
from jarvis.core.fast_path import exact_call
from jarvis.llm.types import LLMError
from jarvis.voice import models
from jarvis.voice.addressee import Addressee, Why
from jarvis.voice.hindi import HindiEar, HindiHeard, hindi_said
from tests.conftest import FakeChannel, MakeApp, reply
from tests.unit.test_router import HEAVY, FakeCloud
from tests.unit.test_stt_window import FakeModel, clip, transcriber

# A turn


async def test_a_hinglish_command_needs_no_model(make_app: MakeApp, launched: list) -> None:
    h = make_app()
    result = await h.app.agent.run_turn("notepad kholo")
    assert [entry.name for entry in launched] == ["Notepad"]
    assert result.model == "fast path"
    assert h.llm.requests == []


async def test_what_no_rule_knows_the_local_model_translates(
    make_app: MakeApp, launched: list
) -> None:
    h = make_app([reply("Open Notepad\nI hope this helps")])
    await h.app.agent.run_turn("mujhe woh likhne wala program chahiye")
    assert [entry.name for entry in launched] == ["Notepad"]
    asked = h.llm.requests[0]
    assert asked[-1]["content"] == "mujhe woh likhne wala program chahiye"
    assert "English" in asked[0]["content"]


async def test_a_failed_translation_leaves_the_words_as_they_were(make_app: MakeApp) -> None:
    h = make_app([LLMError("gone"), reply("Here you go.")])
    result = await h.app.agent.run_turn("mujhe kuch accha sa batao yaar")
    assert result.text == "Here you go."
    assert "mujhe kuch accha sa batao yaar" in h.llm.requests[1][-1]["content"]


async def test_a_translated_request_never_goes_to_a_cloud_model(make_app: MakeApp) -> None:
    groq = FakeCloud([reply("From the cloud.")])
    h = make_app([reply(HEAVY), reply("From here.")], cloud={"groq": groq})
    result = await h.app.agent.run_turn("mujhe roman empire ke baare mein kuch batao na yaar")
    assert result.text == "From here."
    assert groq.requests == []
    # The same question asked in English does go there, so it was the Hindi that kept it here.
    assert (await h.app.agent.run_turn(HEAVY)).text == "From the cloud."


async def test_english_is_not_touched(make_app: MakeApp, launched: list) -> None:
    h = make_app()
    assert await h.app.agent.in_english("open notepad") is None
    await h.app.agent.run_turn("open notepad")
    assert [entry.name for entry in launched] == ["Notepad"]


async def test_hands_free_takes_a_whole_hindi_command_and_no_talk(make_app: MakeApp) -> None:
    h = make_app()
    judged: list[Any] = []

    async def judge(messages: Any) -> float:
        judged.append(messages)
        return 1.0

    ears = Addressee(h.app.agent.is_command, judge)
    assert (await ears.decide("notepad kholo")).why is Why.COMMAND
    assert (await ears.decide("haan yaar kal milte hain phir")).why is Why.TALK
    assert (await ears.decide("jarvis kal kya kya karna hai mujhe")).why is Why.NAMED
    assert judged == []


# Two ears


class Ear:
    def __init__(self, *heard: HindiHeard | Exception, on: bool = True) -> None:
        self.answers, self.on, self.clips = list(heard), on, 0

    def load(self) -> None: ...

    def hear(self, audio: Any, *, only_if: float = 0.0) -> HindiHeard:
        self.clips += 1
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def test_hindi_counts_when_it_was_hindi(tmp_path: Path) -> None:
    ear = Ear(HindiHeard("जार्विस notepad खोलो", 0.98, -0.1))
    stt = transcriber(FakeModel(("Jarvis, not bad color.", -0.4, 1.0)), tmp_path, hindi=ear)
    heard = stt.transcribe(clip(2))
    assert heard.text == "notepad kholo"
    assert heard.named  # "Jarvis" was said, and is taken off as in English


@pytest.mark.parametrize(
    "heard",
    [
        HindiHeard("open notepad", 0.95, -0.1),  # an accent, but not a word of Hindi
        HindiHeard("", 0.05, 0.0),
        RuntimeError("broken"),
    ],
)
def test_everything_else_is_whispers(tmp_path: Path, heard: HindiHeard | Exception) -> None:
    stt = transcriber(FakeModel(("open notepad", -0.1, 1.0)), tmp_path, hindi=Ear(heard))
    assert stt.transcribe(clip(2)).text == "open notepad"


def test_a_fixed_english_command_does_not_wait_for_hindi(tmp_path: Path) -> None:
    ear = Ear(HindiHeard("वॉट टाइम इज़ इट है", 0.9, -0.5))
    model = FakeModel(("what time is it", -0.2, 1.0))
    stt = transcriber(model, tmp_path, hindi=ear, fixed=fixed_phrase)
    assert stt.transcribe(clip(2)).text == "what time is it"


def test_dictation_drafts_and_a_closed_ear_are_left_alone(tmp_path: Path) -> None:
    ear = Ear()
    stt = transcriber(FakeModel(), tmp_path, hindi=ear)
    stt.transcribe(clip(2), dictation=True)
    stt.transcribe(clip(2), draft=True)
    ear.on = False
    stt.transcribe(clip(2))
    assert ear.clips == 0


def test_an_accent_does_not_turn_english_into_hindi(tmp_path: Path) -> None:
    """Hindi letters and a high chance, but Whisper understood the sentence."""
    ear = Ear(HindiHeard("दिस इज़ वॉट मैं है", 0.97, -0.3))
    stt = transcriber(FakeModel(("this is what my", -0.25, 1.0)), tmp_path, hindi=ear)
    assert stt.transcribe(clip(2)).text == "this is what my"


TALK = "मैं कल वहाँ गया था और वापस नहीं आया"


@pytest.mark.parametrize(
    ("text", "chance", "whisper", "said"),
    [
        ("नोटपैड खोलो", 0.4, -0.2, "notepad kholo"),  # a whole command is no accident
        ("नोटपैड खोलो", 0.1, -2.0, ""),
        (TALK, 0.9, -1.4, TALK),  # and free talk when Whisper is lost, in its own letters
        (TALK, 0.9, -0.4, ""),
        (TALK, 0.5, -1.4, ""),
        ("सेवन मिनिट्स टाइमर", 0.9, -1.4, ""),  # Hindi letters, and not one Hindi word
        ("जार्विस नोटपैड खोलो", 0.9, -0.5, "jarvis notepad kholo"),
        (f"जार्विस {TALK}", 0.9, -1.4, f"jarvis {TALK}"),
        ("", 0.9, -2.0, ""),
    ],
)
def test_which_ear_to_believe(text: str, chance: float, whisper: float, said: str) -> None:
    assert hindi_said(HindiHeard(text, chance, -0.2), whisper) == said


# The search, with a decoder that writes one fixed sentence


class Decoder:
    """Likes the pieces of `text` in order, then the end."""

    def __init__(self, text: list[int], size: int) -> None:
        self.text, self.size = text, size

    def run(self, _: Any, given: dict[str, np.ndarray]) -> list[np.ndarray]:
        done = int(given["pos"][0])
        out = np.zeros((len(given["tokens"]), 1, self.size), np.float32)
        wanted = [*self.text, 1]
        # First the language, then after its tag the text.
        out[:, 0, wanted[min(done - 1, len(wanted) - 1)] if done else 9] = 12.0
        return [out, np.array([done + given["tokens"].shape[1]], np.int64)]


def test_the_search_writes_what_the_model_likes_best(tmp_path: Path) -> None:
    ear = HindiEar(tmp_path)
    ear._vocab = ["<pad>", "</s>", "<s>", "\u2581notepad", "\u2581खो", "लो", "<0xE0>", "x", "y"]
    ear._text, ear._start, ear._end, ear._hop = 9, 2, 1, 160
    ear._languages = {"hi": 9, "en": 10}
    ear._empty = {"pos": np.zeros(1, np.int64)}
    frontend = SimpleNamespace(run=lambda _, given: [np.zeros((1, 10, 80), np.float32)])
    encoder = SimpleNamespace(run=lambda _, given: [np.zeros((1, 5, 8), np.float32)])
    ear._parts = (frontend, encoder, Decoder([3, 4, 5], 11))
    heard = ear.hear(clip(2))
    assert heard.text == "notepad खोलो"
    assert heard.chance > 0.99
    assert heard.sure > -0.1
    assert ear.hear(clip(2), only_if=2.0).text == ""  # only whether it was Hindi


# Turning it on and off


def test_the_files_have_to_be_the_known_ones(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = {name: name.encode() * 3 for name in models.HINDI_FILES}
    asked: list[str] = []

    def get(url: str, **_: Any) -> httpx.Response:
        asked.append(url)
        body = data[url.rpartition("/")[2]]
        return httpx.Response(200, content=body, request=httpx.Request("GET", url))

    monkeypatch.setattr(models.httpx, "get", get)
    with pytest.raises(ValueError, match="not the expected file"):
        models.ensure_hindi_model(tmp_path)
    assert not models.has_hindi(tmp_path)
    right = {n: (len(body), hashlib.sha256(body).hexdigest()) for n, body in data.items()}
    monkeypatch.setattr(models, "HINDI_FILES", right)
    models.ensure_hindi_model(tmp_path)
    models.ensure_hindi_model(tmp_path)  # the second time nothing is fetched
    assert len(asked) == 1 + len(data)
    ear = HindiEar(tmp_path)
    assert ear.on
    assert ear.forget()
    assert not ear.on
    assert not ear.forget()


class Switch:
    def __init__(self) -> None:
        self.on, self.fetched = False, 0

    def fetch(self) -> None:
        self.fetched, self.on = self.fetched + 1, True

    def forget(self) -> bool:
        was, self.on = self.on, False
        return was


async def test_understanding_hindi_asks_before_it_downloads(make_app: MakeApp) -> None:
    h = make_app(channel=FakeChannel(confirm=True))
    ear = h.app.services.hindi = Switch()  # type: ignore[assignment]
    result = await h.app.agent.run_turn("understand Hindi")
    assert "32 MB" in h.channel.requests[0].summary
    assert ear.fetched == 1
    assert "notepad kholo" in result.text
    await h.app.agent.run_turn("understand Hindi")
    assert len(h.channel.requests) == 1  # it is on: nothing to fetch, nothing to ask
    await h.app.agent.run_turn("stop understanding Hindi")
    assert not ear.on


async def test_a_no_downloads_nothing(make_app: MakeApp) -> None:
    h = make_app(channel=FakeChannel(confirm=False))
    ear = h.app.services.hindi = Switch()  # type: ignore[assignment]
    await h.app.agent.run_turn("understand Hindi")
    assert ear.fetched == 0


def test_the_words_for_it() -> None:
    assert exact_call("Hey Jarvis, understand Hindi") == (
        "understand_hindi",
        json.dumps({"on": True}),
    )
    assert exact_call("stop understanding hindi") == ("understand_hindi", json.dumps({"on": False}))
    assert exact_call("translate this to hindi") is None
