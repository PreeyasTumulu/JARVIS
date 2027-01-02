"""Phase 53: Jarvis knows your voice. No microphone and no model: how loud a stand-in frame is says
whose voice it is."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import numpy as np
import pytest

from jarvis.core.channel import ConfirmationRequest
from jarvis.core.events import Announcement, Event, ReadAloud, TranscriptHeard, VoiceStateChanged
from jarvis.core.fast_path import exact_call
from jarvis.core.tool_routing import GROUPS
from jarvis.llm.router import CLOUD_TOOLS
from jarvis.notch.model import LOCKED_TEXT, NotchModel
from jarvis.server import serve
from jarvis.voice import known_voice, models, wake_training
from jarvis.voice.audio import FRAME_SAMPLES, SAMPLE_RATE
from jarvis.voice.channel import NOT_SURE, SAY_YES, VoiceChannel, hear_you
from jarvis.voice.known_voice import Heard, KnownVoice
from jarvis.voice.my_voice import (
    INTRO,
    OTHER_VOICE,
    OTHER_WORDS,
    SENTENCES,
    TOO_QUIET,
    UNHEARD,
    MyVoice,
    NotLearned,
)
from jarvis.voice.session import NOT_YOU, Answer, VoiceSession, VoiceState
from jarvis.voice.speaker import BANDS, features
from tests.conftest import Harness, MakeApp
from tests.unit.test_hands_free import listening, settled
from tests.unit.test_voice_session import FakeMic, FakeSTT, Scripted, make_session, tap, until

ME, VISITOR, HOARSE = 1000, 3000, 2000  # how loud a frame is: whose voice it is
ROWS = {
    ME: np.array([1.0, 0.0, 0.0]),
    VISITOR: np.array([0.05, 0.99875, 0.0]),
    HOARSE: np.array([0.6, 0.0, 0.8]),  # you with a cold: known, but nothing to learn from
}


class Ears:
    """The model: tells the voices above apart."""

    def __init__(self) -> None:
        self.asked = 0
        self.broken = False

    def load(self) -> None:
        return None

    def embed(self, audio: Any) -> np.ndarray:
        self.asked += 1
        if self.broken:
            raise RuntimeError("no such model")
        return np.asarray(ROWS[int(np.median(audio))], dtype=np.float32)


def clip(voice: int, seconds: float = 2.0) -> np.ndarray:
    return np.full(int(seconds * SAMPLE_RATE), voice, dtype=np.int16)


def knows_me(folder: Path, ears: Ears | None = None, voice: int = ME) -> KnownVoice:
    mine = ears or Ears()
    known = KnownVoice(folder / "voice", folder, model=lambda: mine)
    known.learn([clip(voice)] * 5, [mine.embed(clip(voice))] * 5)
    return known


def talk(mic: FakeMic, vad: Any, voice: int, spoken: int = 13) -> None:
    """One sentence of about a second, and the pause after it."""
    vad.values += [0.9] * spoken + [0.0] * 14
    for _ in range(spoken):
        mic.queue.put_nowait(np.full(FRAME_SAMPLES, voice, dtype=np.int16))
    for _ in range(14):
        mic.queue.put_nowait(np.zeros(FRAME_SAMPLES, dtype=np.int16))


# How a voice is described and remembered


def test_a_sound_becomes_eighty_bands_every_ten_milliseconds() -> None:
    tone = (3000 * np.sin(np.arange(SAMPLE_RATE) * 2 * np.pi * 440 / SAMPLE_RATE)).astype(np.int16)
    found = features(np.concatenate([tone, np.zeros(SAMPLE_RATE, dtype=np.int16)]))
    assert found.shape == (198, BANDS)
    assert np.allclose(found.mean(axis=0), 0, atol=1e-3)
    noise = np.random.default_rng(1).normal(0, 3000, SAMPLE_RATE).astype(np.int16)
    assert np.allclose(features(noise), features(noise // 2), atol=0.05)  # not how loud it was
    assert features(np.zeros(10, dtype=np.int16)).shape == (1, BANDS)


def test_your_voice_is_known_and_another_is_not(tmp_path: Path) -> None:
    known = knows_me(tmp_path)
    assert known.check(clip(ME)).you
    visitor = known.check(clip(VISITOR))
    assert not visitor.you
    assert visitor.somebody_else
    assert not known.check(np.empty(0, dtype=np.int16)).you


def test_the_shorter_it_was_the_less_it_has_to_match() -> None:
    limits = [known_voice.limit(seconds) for seconds in (0.2, 0.5, 1.0, 2.0, 4.0, 30.0)]
    assert limits == sorted(limits)
    assert limits[0] == limits[1]
    assert limits[-1] == limits[-2]


def test_it_is_still_known_after_a_restart_and_gone_when_forgotten(tmp_path: Path) -> None:
    knows_me(tmp_path)
    again = KnownVoice(tmp_path / "voice", tmp_path, model=Ears)
    assert again.known
    assert again.check(clip(ME)).you
    assert len(list((tmp_path / "voice").glob("*.wav"))) == 5
    assert again.forget()
    assert not again.known
    assert list((tmp_path / "voice").iterdir()) == []
    assert not KnownVoice(tmp_path / "voice", tmp_path, model=Ears).known
    assert not again.forget()


def test_a_broken_file_is_no_voice_at_all(tmp_path: Path) -> None:
    (tmp_path / "voice").mkdir()
    (tmp_path / "voice" / "voice.npz").write_bytes(b"not a file of numbers")
    assert not KnownVoice(tmp_path / "voice", tmp_path, model=Ears).known


def test_it_grows_with_what_is_surely_you_and_with_nothing_else(tmp_path: Path) -> None:
    known = knows_me(tmp_path)
    assert known.add(known.check(clip(ME)))
    assert not known.add(known.check(clip(ME, 0.6)))  # too short to learn from
    hoarse = known.check(clip(HOARSE))
    assert hoarse.you
    assert not known.add(hoarse)  # it may give commands, but it does not move the measure
    assert not known.add(known.check(clip(VISITOR)))
    for _ in range(60):
        known.add(known.check(clip(ME)))
    assert known.prints == known_voice.MOST
    assert KnownVoice(tmp_path / "voice", tmp_path, model=Ears).prints == known_voice.MOST


def test_without_its_model_voice_still_starts(tmp_path: Path) -> None:
    def gone() -> Ears:
        raise httpx.ConnectError("offline")

    knows_me(tmp_path)
    known = KnownVoice(tmp_path / "voice", tmp_path, model=gone)
    known.load()
    assert known.known


def test_only_the_very_file_is_taken_as_the_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def other_file(url: str, **_: Any) -> httpx.Response:
        assert url.startswith("https://huggingface.co/")
        return httpx.Response(200, content=b"x", request=httpx.Request("GET", url))

    monkeypatch.setattr(models.httpx, "get", other_file)
    with pytest.raises(ValueError, match="not the expected file"):
        models.ensure_speaker_model(tmp_path)
    assert not models.speaker_model_path(tmp_path).exists()


# Without a key only you


async def test_hands_free_only_your_voice_counts(
    make_app: MakeApp, launched: list, tmp_path: Path
) -> None:
    h = make_app()
    said = ("Jarvis, open notepad", "open notepad")
    async with listening(h, *said, voice=knows_me(tmp_path)) as (session, mic, events):
        talk(mic, session._vad, VISITOR)
        await settled(session, mic)
        assert launched == []  # not even with the name
        assert not [e for e in events if isinstance(e, TranscriptHeard | Announcement)]
        talk(mic, session._vad, ME)
        await until(lambda: [entry.name for entry in launched] == ["Notepad"])


async def test_until_a_voice_is_known_everybody_counts(
    make_app: MakeApp, launched: list, tmp_path: Path
) -> None:
    h = make_app()
    ears = Ears()
    nobody = KnownVoice(tmp_path / "voice", tmp_path, model=lambda: ears)
    async with listening(h, "open notepad", voice=nobody) as (session, mic, _):
        talk(mic, session._vad, VISITOR)
        await until(lambda: [entry.name for entry in launched] == ["Notepad"])
    assert ears.asked == 0


async def test_when_it_cannot_be_checked_only_the_key_works(
    make_app: MakeApp, launched: list, tmp_path: Path
) -> None:
    h = make_app()
    ears = Ears()
    known = knows_me(tmp_path, ears)
    ears.broken = True
    async with listening(h, "open notepad", "open notepad", voice=known) as (session, mic, _):
        talk(mic, session._vad, ME)
        await settled(session, mic)
        assert launched == []
        await hold_and_say(session, mic, ME)
        await until(lambda: [entry.name for entry in launched] == ["Notepad"])


async def hold_and_say(session: VoiceSession, mic: FakeMic, voice: int) -> None:
    """With the talk key held, for longer than a tap."""
    vad: Any = session._vad
    session.on_hotkey("ptt", "down", 0.0)
    await until(lambda: session.state is VoiceState.LISTENING)
    vad.values += [0.9] * 13
    for _ in range(13):
        mic.queue.put_nowait(np.full(FRAME_SAMPLES, voice, dtype=np.int16))
    await until(lambda: mic.queue.empty())
    session.on_hotkey("ptt", "up", 2.0)


async def test_a_tapped_key_is_the_key_too(
    make_app: MakeApp, launched: list, tmp_path: Path
) -> None:
    h = make_app()
    session, mic, _, _ = make_session(
        h, FakeSTT("open notepad"), vad=Scripted([]), voice=knows_me(tmp_path)
    )
    await tap(session, "ptt")
    await until(lambda: session.state is VoiceState.LISTENING)
    talk(mic, session._vad, VISITOR)
    await until(lambda: [entry.name for entry in launched] == ["Notepad"])
    await session.close()


@asynccontextmanager
async def called_by_name(
    h: Harness, voice: KnownVoice, *texts: str, scores: list[float]
) -> AsyncIterator[tuple[VoiceSession, FakeMic, Any, list[Event]]]:
    events: list[Event] = []
    h.app.bus.subscribe(events.append)
    session, mic, cues, _ = make_session(
        h, FakeSTT(*texts), wake=Scripted(scores), vad=Scripted([]), voice=voice
    )
    runner = asyncio.create_task(session.run())
    try:
        await until(lambda: mic.active)
        yield session, mic, cues, events
    finally:
        runner.cancel()
        await asyncio.gather(runner, return_exceptions=True)


async def call(session: VoiceSession, mic: FakeMic, voice: int) -> None:
    """Hey Jarvis, in two frames; the second makes the wake word fire."""
    vad: Any = session._vad
    vad.values += [0.9, 0.9]  # looked at once more, to know whose call it was
    for _ in range(2):
        mic.queue.put_nowait(np.full(FRAME_SAMPLES, voice, dtype=np.int16))
    await until(lambda: session.state is VoiceState.LISTENING)
    talk(mic, vad, voice)


async def test_after_hey_jarvis_a_visitor_is_told_about_the_key(
    make_app: MakeApp, launched: list, tmp_path: Path
) -> None:
    h = make_app()
    known = knows_me(tmp_path)
    texts = ("open notepad", "open notepad")
    async with called_by_name(h, known, *texts, scores=[0.1, 0.9, 0.1, 0.9]) as parts:
        session, mic, cues, events = parts
        await call(session, mic, VISITOR)
        await until(lambda: Announcement("voice", NOT_YOU) in events)
        assert launched == []
        assert cues.cancel == 1
        assert not [e for e in events if isinstance(e, TranscriptHeard)]
        assert h.app.history.recent() == []
        await until(lambda: session.state is VoiceState.IDLE)
        session._wake_quiet_until = 0.0
        await call(session, mic, ME)
        await until(lambda: [entry.name for entry in launched] == ["Notepad"])


async def test_your_hey_jarvis_counts_as_your_voice_too(make_app: MakeApp, tmp_path: Path) -> None:
    """ "Next song" alone is too short to know anybody by."""
    h = make_app()
    heard: list[Any] = []

    class Listener(Ears):
        def embed(self, audio: Any) -> np.ndarray:
            heard.append(len(audio) / FRAME_SAMPLES)
            return super().embed(audio)

    known = knows_me(tmp_path, Listener())
    heard.clear()
    async with called_by_name(h, known, "open notepad", scores=[0.1, 0.9]) as (session, mic, *_):
        await call(session, mic, ME)
        await until(lambda: bool(heard))
    assert heard == [2 + 13]


async def test_anybody_may_say_stop(make_app: MakeApp, tmp_path: Path) -> None:
    h = make_app()
    async with called_by_name(h, knows_me(tmp_path), "Stop.", scores=[0.1, 0.9]) as parts:
        session, mic, cues, events = parts
        await call(session, mic, VISITOR)
        await until(lambda: cues.cancel == 1)
        assert Announcement("voice", NOT_YOU) not in events


async def test_a_voice_that_was_right_is_learned_from(make_app: MakeApp, tmp_path: Path) -> None:
    h = make_app()
    known = knows_me(tmp_path)
    async with listening(h, "open notepad", voice=known) as (session, mic, _):
        talk(mic, session._vad, ME, spoken=25)
        await until(lambda: known.prints == 6)


# A yes


Said = tuple[str, int | None]  # the words, and whose voice; None is the key, unchecked


class Room:
    """A voice session that only asks: people in the room answer one after the other."""

    def __init__(self, *said: Said) -> None:
        self.said = list(said)
        self.asked: list[tuple[str, bool]] = []

    async def listen(self, question: str, *, key_only: bool = False, whose: bool = False) -> Answer:
        self.asked.append((question, key_only))
        if not self.said:
            await asyncio.Event().wait()  # nobody says anything more
        text, voice = self.said.pop(0)
        return Answer(text, None if voice is None else Heard(voice == ME, 0.5, 0.5))


def risky() -> ConfirmationRequest:
    return ConfirmationRequest("r", "send_whatsapp", "Send it to Ravi", "d", None, 30)


def asking(room: Room) -> VoiceChannel:
    channel = VoiceChannel()
    channel.attach(room)  # type: ignore[arg-type]
    return channel


async def test_only_your_yes_is_a_yes() -> None:
    assert await asking(Room(("yes", ME))).confirm(risky())
    doubt = Room(("yes", VISITOR), ("yes go ahead", ME))
    assert await asking(doubt).confirm(risky())
    assert [question for question, _ in doubt.asked][1:] == [SAY_YES]


async def test_a_visitors_yes_never_becomes_one() -> None:
    room = Room(("yes", VISITOR), ("yes go ahead", VISITOR), ("yes", VISITOR))
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.05):
            await asking(room).confirm(risky())
    assert [key_only for _, key_only in room.asked] == [False, False, True, True]
    assert room.asked[-1][0] == NOT_SURE


async def test_anybodys_no_is_a_no() -> None:
    assert not await asking(Room(("no", VISITOR))).confirm(risky())
    assert not await asking(Room(("yes", VISITOR), ("no", VISITOR))).confirm(risky())


async def test_which_one_is_yours_to_say_unless_the_key_is_held() -> None:
    options = ["Ravi", "Rani"]
    by_key = asking(Room(("rani", None)))
    assert await by_key.ask("Who?", options) == "Rani"
    room = Room(("ravi", VISITOR), ("rani", ME))
    assert await asking(room).ask("Who?", options) == "Rani"


async def test_a_yes_with_the_key_is_checked_and_a_choice_is_not(
    make_app: MakeApp, tmp_path: Path
) -> None:
    h = make_app()
    session, mic, _, _ = make_session(
        h, FakeSTT("yes", "ravi"), vad=Scripted([]), voice=knows_me(tmp_path)
    )
    for whose, counts in ((True, False), (False, True)):
        waiting = asyncio.create_task(session.listen("Well?", whose=whose))
        await until(lambda: session.state is VoiceState.AWAITING_ANSWER)
        await hold_and_say(session, mic, VISITOR)
        answer = await waiting
        assert (answer.heard is None or answer.heard.you) is counts
    await session.close()


async def test_claude_codes_permissions_want_your_voice_too() -> None:
    room = Room(("allow", VISITOR), ("yes", ME))
    said = await hear_you(room, "Claude wants to run it.", lambda text: text != "no")  # type: ignore[arg-type]
    assert said == "yes"


# The five sentences


class Reader:
    """Reads what is on the screen, in a voice, or says something else."""

    def __init__(self, *instead: Any) -> None:
        self.instead = list(instead)  # for each time: None to read it, or (words, voice)
        self.on_screen = ""
        self.events: list[Event] = []
        self.prompts: list[str] = []

    async def publish(self, event: Event) -> None:
        self.events.append(event)
        if isinstance(event, ReadAloud):
            self.on_screen = event.text

    async def listen(self, prompt: str, *, now: bool = False) -> Answer:
        assert now  # with neither wake word nor hands-free on
        self.prompts.append(prompt)
        other = self.instead.pop(0) if self.instead else None
        words, voice = other or (self.on_screen.removeprefix("Hey Jarvis, "), ME)
        return Answer(words, None, clip(voice, 3), clip(voice) if words else clip(voice, 0))


def learner(reader: Reader, tmp_path: Path, **options: Any) -> tuple[MyVoice, KnownVoice]:
    ears = Ears()
    known = KnownVoice(tmp_path / "voice", tmp_path, model=lambda: ears)
    return MyVoice(reader, known, reader.publish, **options), known  # type: ignore[arg-type]


async def test_five_sentences_and_it_knows_you(tmp_path: Path) -> None:
    reader = Reader()
    taught: list[int] = []
    mine, known = learner(reader, tmp_path, teach_wake_word=lambda said: taught.append(len(said)))
    assert not mine.known
    await mine.learn()
    assert mine.known
    assert known.prints == 5
    assert known.check(clip(ME)).you
    assert not known.check(clip(VISITOR)).you
    assert reader.prompts == [INTRO, "", "", "", ""]
    assert [e.text for e in reader.events if isinstance(e, ReadAloud)] == [*SENTENCES, ""]
    await until(lambda: taught == [5])


async def test_what_went_wrong_is_said_and_asked_again(tmp_path: Path) -> None:
    quiet = 100
    reader = Reader(
        None,
        ("", ME),
        ("open the window it is hot", ME),
        None,
        (SENTENCES[2], VISITOR),
        (SENTENCES[2], quiet),
    )
    mine, known = learner(reader, tmp_path)
    await mine.learn()
    assert reader.prompts == [
        INTRO, "", UNHEARD, OTHER_WORDS, "", OTHER_VOICE, TOO_QUIET, "", "",
    ]  # fmt: skip
    assert known.prints == 5


async def test_after_three_tries_nothing_has_changed(tmp_path: Path) -> None:
    knows_me(tmp_path)
    reader = Reader(None, *[("something else entirely", VISITOR)] * 3)
    mine, known = learner(reader, tmp_path)
    with pytest.raises(NotLearned, match="nothing has changed"):
        await mine.learn()
    assert known.check(clip(ME)).you
    assert reader.on_screen == ""


async def test_without_the_internet_it_says_so(tmp_path: Path) -> None:
    def offline() -> Ears:
        raise httpx.ConnectError("offline")

    reader = Reader()
    known = KnownVoice(tmp_path / "voice", tmp_path, model=offline)
    with pytest.raises(NotLearned, match="26 megabytes"):
        await MyVoice(reader, known, reader.publish).learn()  # type: ignore[arg-type]
    assert reader.prompts == []


async def test_without_a_screen_the_sentence_is_said_first(tmp_path: Path) -> None:
    reader = Reader()
    mine, _ = learner(reader, tmp_path, aloud=True)
    await mine.learn()
    assert reader.prompts[1] == f"Say: {SENTENCES[1]}"


async def test_learning_through_the_microphone(make_app: MakeApp, tmp_path: Path) -> None:
    """The whole way: neither wake word nor hands-free is on, and none of it is a command."""
    h = make_app()
    ears = Ears()
    known = KnownVoice(tmp_path / "voice", tmp_path, model=lambda: ears)
    session, mic, cues, tts = make_session(
        h, FakeSTT(*[s.removeprefix("Hey Jarvis, ") for s in SENTENCES]), vad=Scripted([]),
        voice=known,
    )  # fmt: skip
    work = asyncio.create_task(MyVoice(session, known, h.app.bus.publish).learn())
    for number in range(1, 6):
        await until(lambda n=number: cues.listen == n and session.state is VoiceState.LISTENING)
        talk(mic, session._vad, ME, spoken=16)
    await work
    assert known.known
    assert session.knows_you
    assert tts.spoken == [INTRO]
    assert h.llm.requests == []
    assert h.app.history.recent() == []
    await until(lambda: not mic.active)
    await session.close()


# Asking for it


def with_voice(h: Harness, mine: Any) -> None:
    h.app.services.my_voice = mine


class Pupil:
    def __init__(self, known: bool, error: str = "") -> None:
        self.known, self.error, self.learned = known, error, 0

    async def learn(self) -> None:
        if self.error:
            raise NotLearned(self.error)
        self.learned += 1
        self.known = True

    async def forget(self) -> bool:
        had, self.known = self.known, False
        return had


async def test_the_first_voice_is_learned_at_once_and_a_second_needs_a_yes(
    make_app: MakeApp,
) -> None:
    h = make_app()
    pupil = Pupil(known=False)
    with_voice(h, pupil)
    first = await h.app.agent.run_turn("learn my voice")
    assert "only listen to you" in first.text
    assert h.channel.requests == []
    await h.app.agent.run_turn("Jarvis, learn my voice again please")
    (request,) = h.channel.requests
    assert request.final
    assert pupil.learned == 2


async def test_forgetting_needs_a_yes(make_app: MakeApp) -> None:
    h = make_app()
    pupil = Pupil(known=True)
    with_voice(h, pupil)
    result = await h.app.agent.run_turn("forget my voice")
    assert "listen to everybody" in result.text
    assert not pupil.known
    assert h.channel.requests[0].final


async def test_what_went_wrong_reaches_you(make_app: MakeApp) -> None:
    h = make_app()
    with_voice(h, Pupil(known=False, error="That was very quiet."))
    assert "very quiet" in (await h.app.agent.run_turn("learn my voice")).text
    with_voice(h, None)
    assert "microphone" in (await h.app.agent.run_turn("learn my voice")).text


def test_the_words_for_it() -> None:
    assert exact_call("Hey Jarvis, learn my voice, please.") == ("learn_my_voice", "{}")
    assert exact_call("recognise my voice") == ("learn_my_voice", "{}")
    assert exact_call("delete my voice") == ("forget_my_voice", "{}")
    assert exact_call("learn my voice notes") is None
    assert GROUPS["listening"].pattern.search("i want you to know my voice")
    assert not {"learn_my_voice", "forget_my_voice"} & set(CLOUD_TOOLS)


# The first start


def running(h: Harness, mine: Any, **session: Any) -> tuple[Any, Any]:
    said: list[str] = []

    async def announce(text: str) -> None:
        said.append(text)

    parts = {"wake_enabled": True, "hands_free": False, "state": "idle", **session}
    voice = SimpleNamespace(announce=announce, said=said, **parts)
    with_voice(h, mine)
    return SimpleNamespace(app=h.app, voice=voice), voice


async def test_it_is_offered_until_there_is_an_answer(make_app: MakeApp) -> None:
    h = make_app()
    pupil = Pupil(known=False)
    runtime, voice = running(h, pupil)
    for answers, asked, learned in (([""], 1, 0), (["No"], 2, 0), (["Yes"], 2, 0)):
        h.channel._answers = answers
        await serve._offer_to_learn(runtime, voice)
        assert len(h.channel.questions) == asked
        assert pupil.learned == learned


async def test_a_yes_to_the_offer_starts_it(make_app: MakeApp) -> None:
    h = make_app()
    pupil = Pupil(known=False)
    runtime, voice = running(h, pupil)
    h.channel._answers = ["Yes"]
    await serve._offer_to_learn(runtime, voice)
    assert pupil.learned == 1
    assert "only listen to you" in voice.said[0]


@pytest.mark.parametrize(
    ("known", "session"),
    [(True, {}), (False, {"wake_enabled": False}), (False, {"state": "muted"})],
)
async def test_no_offer_where_it_means_nothing(
    make_app: MakeApp, known: bool, session: dict[str, Any]
) -> None:
    h = make_app()
    runtime, voice = running(h, Pupil(known), **session)
    await serve._offer_to_learn(runtime, voice)
    assert h.channel.questions == []


# On the screen


def test_the_sentence_stays_on_the_notch_while_you_read_it() -> None:
    locked = False
    model = NotchModel(lambda: 10.0, locked=lambda: locked)
    model.on_event(ReadAloud(SENTENCES[1], 2, 5))
    for state in ("speaking", "awaiting_answer", "listening", "transcribing", "thinking"):
        model.on_event(VoiceStateChanged(state))
        view = model.view(0.0)
        assert (view.text, view.label, view.visible) == (SENTENCES[1], "Say this, 2 of 5", True)
    locked = True
    assert model.view(0.0).text in ("", LOCKED_TEXT)
    locked = False
    model.on_event(ReadAloud("", 0, 0))
    model.on_event(VoiceStateChanged("idle"))
    assert model.view(0.0).text == ""


# The wake word learns from the same sentences


def test_the_sentences_are_cut_into_calls_and_the_rest() -> None:
    called, other = wake_training.from_sentences([clip(ME, 4.5)] * 4 + [clip(ME, 2.5)])
    assert [len(c) / SAMPLE_RATE for c in called] == [2.0] * 4
    assert len(other) == 4 * 2 + 2 + 1
    short, _ = wake_training.from_sentences([clip(ME, 1.5)] * 5)
    assert len(short) == 4


@pytest.mark.parametrize(
    ("scores", "worst", "kept"), [([0.9] * 4, 0.1, True), ([0.9, 0.2, 0.9, 0.9], 0.1, False),
                                  ([0.9] * 4, 0.7, False)],
)  # fmt: skip
def test_a_worse_wake_word_never_replaces_the_old_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scores: list[float], worst: float, kept: bool
) -> None:
    path = wake_training.verifier_path(tmp_path, "hey_jarvis")
    path.parent.mkdir(parents=True)
    path.write_bytes(b"old")

    def train(*_: Any) -> wake_training.TrainingReport:
        path.write_bytes(b"new")
        return wake_training.TrainingReport(20, 20, scores, worst)

    monkeypatch.setattr(wake_training, "train", train)
    assert wake_training.train_or_keep(tmp_path, "hey_jarvis", [clip(ME)] * 4, []) is kept
    assert path.read_bytes() == (b"new" if kept else b"old")


def test_a_wake_word_it_never_heard_leaves_nothing_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def train(*_: Any) -> wake_training.TrainingReport:
        raise ValueError("None of them registered")

    monkeypatch.setattr(wake_training, "train", train)
    assert not wake_training.train_or_keep(tmp_path, "hey_jarvis", [], [])
    assert not wake_training.verifier_path(tmp_path, "hey_jarvis").exists()
