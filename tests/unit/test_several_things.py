"""Several things at once (ADR-176): a longer request goes on while you ask for the next."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import pytest

from jarvis.core import agent as agent_module
from jarvis.core.agent import TurnResult, TurnStatus
from jarvis.core.channel import ConfirmationRequest
from jarvis.core.events import (
    AssistantMessage,
    ConfirmationRequested,
    Task,
    TasksChanged,
    ToolCallStarted,
    TurnFinished,
    TurnStarted,
)
from jarvis.core.fast_path import exact_call
from jarvis.core.hands import NEEDS_HANDS, Hands
from jarvis.core.lanes import STILL_ON_IT, called
from jarvis.llm.types import LLMReply
from jarvis.notch.model import NotchModel
from jarvis.tools.base import Risk, Sensitivity, ToolContext, ToolResult
from jarvis.tools.catalog import build_registry
from jarvis.tools.registry import Registry, tool
from jarvis.voice.session import VoiceState
from tests.conftest import FakeChannel, Harness, MakeApp, reply
from tests.unit.test_voice_session import FakeSTT, make_session, push_to_talk, until

CHESS = "write me a long story about chess"
SEA = "write me a long story about the sea"


class Talker:
    """A model that answers each request when the test lets it."""

    model = "fake-model"

    def __init__(self) -> None:
        self.may: dict[str, asyncio.Event] = {}
        self.steps: dict[str, list[LLMReply]] = {}
        self.seen: list[list[dict[str, Any]]] = []

    def holds(self, *requests: str) -> None:
        self.may |= {request: asyncio.Event() for request in requests}

    async def complete(self, messages: list[dict[str, Any]], tools: Any = None, **_: Any) -> Any:
        self.seen.append([dict(m) for m in messages])
        asked = [str(m["content"]) for m in messages if m["role"] == "user"][-1]
        for request, event in self.may.items():
            if request in asked:
                await event.wait()
                steps = self.steps.get(request)
                return steps.pop(0) if steps else reply(f"Here it is: {request}.")
        return reply("Done.")

    async def check(self) -> str | None:
        return None

    async def aclose(self) -> None:
        return None


@pytest.fixture
def talker(monkeypatch: pytest.MonkeyPatch) -> Talker:
    monkeypatch.setattr(agent_module, "PATIENCE_S", 0.05)
    return Talker()


Say = Callable[[str], Awaitable["asyncio.Task[TurnResult]"]]


def sayer(h: Harness) -> Say:
    async def say(text: str) -> asyncio.Task[TurnResult]:
        """The way the page and the voice give a request. Returns when it runs."""
        agent = h.app.agent
        await agent.make_room(text)
        task = asyncio.create_task(agent.run_turn(text, source="test"))
        started = len([e for e in h.events if isinstance(e, TurnStarted)])
        await until(lambda: len([e for e in h.events if isinstance(e, TurnStarted)]) > started)
        return task

    return say


async def test_a_longer_request_goes_on_beside_the_next(make_app: MakeApp, talker: Talker) -> None:
    h = make_app(llm=talker)
    talker.holds(CHESS)
    say, agent = sayer(h), h.app.agent
    first = await say(CHESS)
    second = await (await say("what time is it"))
    assert (second.status, second.about) == (TurnStatus.OK, "")
    assert [lane.words for lane in agent.tasks] == [CHESS]
    assert not agent.busy
    # What it knows meanwhile: that this is being worked on.
    assert agent.conversation[:2] == [
        {"role": "user", "content": CHESS},
        {"role": "assistant", "content": STILL_ON_IT},
    ]
    talker.may[CHESS].set()
    done = await first
    assert (done.status, done.about) == (TurnStatus.OK, called(CHESS))
    assert agent.tasks == []
    said = [(m["role"], m["content"]) for m in agent.conversation if m["role"] != "tool"]
    assert said[:2] == [("user", CHESS), ("assistant", f"Here it is: {CHESS}.")]
    assert said[2] == ("user", "what time is it")
    assert STILL_ON_IT not in str(agent.conversation)
    changes = [len(e.tasks) for e in h.events if isinstance(e, TasksChanged)]
    assert changes == [1, 0]
    answer = [e for e in h.events if isinstance(e, AssistantMessage)][-1]
    assert (answer.about, answer.can_undo) == (called(CHESS), False)


async def test_three_in_a_row_all_finish(make_app: MakeApp, talker: Talker) -> None:
    h = make_app(llm=talker)
    three = [CHESS, SEA, "write me a long story about trains"]
    talker.holds(*three)
    say = sayer(h)
    tasks = [await say(text) for text in three]
    assert [lane.words for lane in h.app.agent.tasks] == three[:2]
    for text in reversed(three):
        talker.may[text].set()
    results = await asyncio.gather(*tasks)
    assert [r.text for r in results] == [f"Here it is: {text}." for text in three]
    users = [m["content"] for m in h.app.agent.conversation if m["role"] == "user"]
    assert users == three  # in the order they were asked, and not the order they were done


async def test_a_short_one_is_waited_for(
    make_app: MakeApp, talker: Talker, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(agent_module, "PATIENCE_S", 5)
    h = make_app(llm=talker)
    talker.holds(CHESS)
    first = await sayer(h)(CHESS)
    asyncio.get_running_loop().call_later(0.05, talker.may[CHESS].set)
    assert await h.app.agent.make_room("what time is it") is False
    assert (await first).about == ""
    assert not any(isinstance(e, TasksChanged) for e in h.events)


@pytest.mark.parametrize("next_one", [CHESS + ".", "no, the short one", "I meant the sea"])
async def test_a_correction_or_a_repeat_ends_it(
    make_app: MakeApp, talker: Talker, next_one: str
) -> None:
    h = make_app(llm=talker)
    talker.holds(CHESS)
    first = await sayer(h)(CHESS)
    assert await h.app.agent.make_room(next_one) is False
    assert (await first).status is TurnStatus.CANCELLED
    assert h.app.agent.tasks == []


async def test_not_more_than_three_wait_beside(make_app: MakeApp, talker: Talker) -> None:
    h = make_app(llm=talker)
    names = [f"write me a long story about {what}" for what in ("tea", "rain", "maps", "bread")]
    talker.holds(*names)
    say = sayer(h)
    tasks = [await say(name) for name in names]
    room = asyncio.create_task(h.app.agent.make_room("what time is it"))
    await asyncio.sleep(0.1)
    assert not room.done()  # three are aside, and the fourth still runs in front
    talker.may[names[1]].set()
    assert await asyncio.wait_for(room, 2) is True
    assert [lane.words for lane in h.app.agent.tasks] == [names[0], names[2], names[3]]
    for name in names:
        talker.may[name].set()
    await asyncio.gather(*tasks)


async def test_what_a_task_read_stays_private_when_it_comes_back(
    make_app: MakeApp, talker: Talker
) -> None:
    """The flags of a result travel with it: a cloud model must not get it later (ADR-005)."""
    h = make_app(llm=talker)
    talker.holds(CHESS)
    talker.steps[CHESS] = [reply("", ("list_memories", {})), reply("You told me nothing.")]
    first = await sayer(h)(CHESS)
    await h.app.agent.make_room("what time is it")
    talker.may[CHESS].set()
    await first
    call = next(m for m in h.app.agent.conversation if m["role"] == "tool")
    assert call["tool_call_id"] in h.app.agent.call_flags


async def test_stop_before_it_has_really_begun(make_app: MakeApp, talker: Talker) -> None:
    h = make_app(llm=talker)
    task = asyncio.create_task(h.app.agent.run_turn(CHESS, source="test"))
    await asyncio.sleep(0)
    if h.app.agent.busy:
        assert h.app.agent.cancel() is True
        assert (await task).status is TurnStatus.CANCELLED
    await task


# Questions


@tool(risk=Risk.CONFIRM, sensitivity=Sensitivity.PRIVATE, timeout_s=5)
async def shred(ctx: ToolContext, name: str) -> ToolResult:
    """Delete a file for good.

    Args:
        name: The file.
    """
    return ToolResult.success(speech=f"Shredded {name}.")


class Asked(FakeChannel):
    """Counts how many questions are open at the same time."""

    def __init__(self) -> None:
        super().__init__()
        self.open = self.most = 0
        self.answers: asyncio.Queue[bool] = asyncio.Queue()

    async def confirm(self, request: ConfirmationRequest) -> bool:
        self.requests.append(request)
        self.open += 1
        self.most = max(self.most, self.open)
        try:
            return await self.answers.get()
        finally:
            self.open -= 1


async def test_two_tasks_never_ask_at_once(make_app: MakeApp, talker: Talker) -> None:
    """A yes for the one must not go to the other, and the one in the background asks last."""
    channel = Asked()
    h = make_app(llm=talker, channel=channel, registry=Registry([shred]))
    talker.holds(CHESS, SEA)
    wants = {CHESS: "chess.txt", SEA: "sea.txt"}
    for text, name in wants.items():
        talker.steps[text] = [
            reply("", ("shred", {"name": name})),
            reply("Finished."),
        ]
    say = sayer(h)
    first, second = await say(CHESS), await say(SEA)
    talker.may[CHESS].set()
    await asyncio.sleep(0.15)
    asked = [e for e in h.events if isinstance(e, ConfirmationRequested)]
    assert asked == []  # something runs in front, so the background one waits
    talker.may[SEA].set()
    await until(lambda: len(channel.requests) == 1)
    assert "sea.txt" in channel.requests[0].summary
    await asyncio.sleep(0.15)
    assert len(channel.requests) == 1
    channel.answers.put_nowait(True)
    await second
    await until(lambda: len(channel.requests) == 2)
    assert "chess.txt" in channel.requests[1].summary
    channel.answers.put_nowait(True)
    await first
    assert channel.most == 1


# One pair of hands


def test_every_tool_that_needs_hands_exists() -> None:
    assert set(build_registry().names()) >= NEEDS_HANDS


async def test_a_turn_keeps_the_hands_between_two_steps() -> None:
    hands, order = Hands(), []

    async def job(name: str, steps: int, first: float) -> None:
        await asyncio.sleep(first)
        with hands.turn(name):
            for step in range(steps):
                async with hands.use(name), hands.use(name):  # a job with calls of its own
                    order.append(f"{name}{step}")
                await asyncio.sleep(0.01)  # the model thinks

    await asyncio.gather(job("a", 3, 0), job("b", 2, 0.005))
    assert order == ["a0", "a1", "a2", "b0", "b1"]
    assert hands.whose == ""


async def test_what_a_turn_leaves_running_keeps_the_hands() -> None:
    hands, sent = Hands(), asyncio.Event()

    async def message() -> None:
        async with hands.use("a"):
            await sent.wait()

    with hands.turn("a"):
        left = asyncio.create_task(message())
        await asyncio.sleep(0)
    other = asyncio.create_task(hands.use("b").__aenter__())
    await asyncio.sleep(0.01)
    assert (hands.whose, hands.waits("b")) == ("a", True)
    sent.set()
    await left
    await other
    assert hands.whose == "b"


async def test_a_waiting_turn_that_is_stopped_leaves_no_trace() -> None:
    hands = Hands()
    with hands.turn("a"):
        async with hands.use("a"):
            waiting = asyncio.create_task(hands.use("b").__aenter__())
            await asyncio.sleep(0)
            waiting.cancel()
            await asyncio.gather(waiting, return_exceptions=True)
    assert (hands.whose, hands.waits("b")) == ("", False)


# Asking about them, and stopping them


@pytest.mark.parametrize(
    ("text", "tool", "args"),
    [
        ("What are you working on?", "list_tasks", "{}"),
        ("what's running in the background", "list_tasks", "{}"),
        ("stop everything", "stop_task", '{"which": "all"}'),
        ("Stop the chess task", "stop_task", '{"which": "chess"}'),
        ("cancel the task about flights to goa", "stop_task", '{"which": "flights to goa"}'),
        ("stop the background task", "stop_task", '{"which": ""}'),
        ("stop the music", "media_control", '{"action": "pause"}'),
    ],
)
def test_said_by_rule(text: str, tool: str, args: str) -> None:
    found = exact_call(text)
    if tool == "media_control":  # still what it was before
        assert found is None or found[0] != "stop_task"
    else:
        assert found == (tool, args)


async def test_asking_and_stopping(make_app: MakeApp, talker: Talker) -> None:
    h = make_app(llm=talker)
    say = sayer(h)
    assert (await (await say("what are you working on"))).text == "Nothing in the background."
    talker.holds(CHESS, SEA)
    first, second = await say(CHESS), await say(SEA)
    told = (await (await say("what are you working on"))).text
    assert told.startswith("2 things: ")
    assert called(CHESS) in told
    assert called(SEA) in told
    wrong = await (await say("stop the dinosaur task"))
    assert "No task sounds like dinosaur" in wrong.text
    stopped = await (await say("stop the chess task"))
    assert stopped.text == f'Stopped "{called(CHESS)}".'
    assert (await first).status is TurnStatus.CANCELLED
    assert (await (await say("stop everything"))).text.startswith("Stopped")
    assert (await second).status is TurnStatus.CANCELLED


async def test_stop_is_for_what_runs_in_front_first(make_app: MakeApp, talker: Talker) -> None:
    h = make_app(llm=talker)
    talker.holds(CHESS, SEA)
    say, agent = sayer(h), h.app.agent
    first, second = await say(CHESS), await say(SEA)
    assert agent.stop() is True
    assert (await second).status is TurnStatus.CANCELLED
    assert not first.done()
    assert agent.stop() is True  # nothing in front any more: now it means the other one
    assert (await first).status is TurnStatus.CANCELLED
    assert agent.stop() is False


# By voice


async def test_talking_while_it_works(make_app: MakeApp, talker: Talker) -> None:
    h = make_app(llm=talker)
    talker.holds(CHESS)
    session, mic, _, tts = make_session(h, FakeSTT(CHESS, "what are you working on"))
    await push_to_talk(session, mic)
    await until(lambda: h.app.agent.busy)
    await push_to_talk(session, mic)
    await until(lambda: len(tts.spoken) == 1)
    assert tts.spoken[0].startswith(f'"{called(CHESS)}"')
    await until(lambda: session.state is VoiceState.IDLE)
    talker.may[CHESS].set()
    await until(lambda: len(tts.spoken) == 2)
    assert tts.spoken[1] == f'About "{called(CHESS)}": Here it is: {CHESS}.'
    await until(lambda: session.state is VoiceState.IDLE)


async def test_pressing_the_key_and_saying_nothing_stops_nothing(
    make_app: MakeApp, talker: Talker
) -> None:
    h = make_app(llm=talker)
    talker.holds(CHESS)
    session, mic, _, tts = make_session(h, FakeSTT(CHESS, ""))
    await push_to_talk(session, mic)
    await until(lambda: h.app.agent.busy)
    await push_to_talk(session, mic)
    await until(lambda: session.state is VoiceState.THINKING)
    talker.may[CHESS].set()
    await until(lambda: bool(tts.spoken))
    assert "Here it is" in tts.spoken[0]
    await until(lambda: session.state is VoiceState.IDLE)


async def test_an_answer_never_talks_over_you(make_app: MakeApp, talker: Talker) -> None:
    h = make_app(llm=talker)
    talker.holds(CHESS)
    session, mic, _, tts = make_session(h, FakeSTT(CHESS, "what time is it"))
    await push_to_talk(session, mic)
    await until(lambda: h.app.agent.busy)
    session.on_hotkey("ptt", "down")
    await until(lambda: session.state is VoiceState.LISTENING)
    talker.may[CHESS].set()
    await until(lambda: not h.app.agent.busy)
    await asyncio.sleep(0.05)
    assert (tts.spoken, session.state) == ([], VoiceState.LISTENING)
    mic.push(8)
    session.on_hotkey("ptt", "up")
    await until(lambda: len(tts.spoken) == 2)
    assert any("Here it is" in said for said in tts.spoken)


# In the notch


def notch() -> tuple[NotchModel, list[float]]:
    now = [100.0]
    return NotchModel(lambda: now[0]), now


def test_the_notch_follows_what_you_asked_last() -> None:
    model, now = notch()
    model.on_event(TurnStarted("a", CHESS, "voice"))
    model.on_event(TasksChanged((Task("a", "chess", 4.0),)))
    model.on_event(TurnStarted("b", "open notepad", "voice"))
    model.on_event(ToolCallStarted("a", "1", "web_search", {}, "safe"))
    model.on_event(TurnFinished("a", "ok", 10))
    view = model.view(0.0)
    assert (view.state, view.text) == ("thinking", "open notepad")
    assert [(b.kind, b.label, b.left_s) for b in view.bubbles] == [("task", "chess", 4.0)]
    model.on_event(AssistantMessage("a", "Chess is old.", about="chess"))
    model.on_event(TasksChanged(()))
    assert model.view(0.0).text == "open notepad"  # its answer waits
    model.on_event(AssistantMessage("b", "Opened Notepad."))
    model.on_event(TurnFinished("b", "ok", 10))
    assert (model.view(0.0).text, model.view(0.0).bubbles) == ("Opened Notepad.", ())
    now[0] += 30
    view = model.view(0.0)
    assert (view.label, view.text) == ("chess", "Chess is old.")


def test_its_answer_shows_at_once_when_nothing_else_goes_on() -> None:
    model, _ = notch()
    model.on_event(TasksChanged((Task("a", "chess", 4.0),)))
    model.on_event(AssistantMessage("a", "Chess is old.", about="chess"))
    assert (model.view(0.0).state, model.view(0.0).text) == ("done", "Chess is old.")
