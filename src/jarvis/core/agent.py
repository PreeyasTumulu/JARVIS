"""The agent: one conversation, whose turns run through the LangGraph graph in core/graph.py.

Each turn runs inside one asyncio task, so stopping a command is task cancellation: `cancel()`
works from any thread (stop hotkey, voice "stop", the API) and Ctrl+C in the CLI does the same.
The agent keeps what lasts between turns (the conversation, what is private in it, the
briefing offer); the graph decides what happens within one.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any

from jarvis.config import Settings
from jarvis.core.channel import UserChannel
from jarvis.core.events import AssistantMessage, EventBus, TurnFinished, TurnStarted
from jarvis.core.executor import CallOutcome, ToolExecutor
from jarvis.core.follow_up import (
    PEOPLE,
    Meant,
    can_undo,
    correction,
    corrects,
    only_looked,
    says_no,
)
from jarvis.core.graph import AgentGraph, TurnRuntime
from jarvis.core.guard import Guard
from jarvis.core.hands_on import has_more_to_come
from jarvis.core.hinglish import english, has_hindi, is_hindi, translated
from jarvis.core.moment import Call, Done, Moment, arguments
from jarvis.core.pipeline import (
    AGENT,
    FAST_STAGES,
    OPEN_ENDED,
    Routed,
    RouteRequest,
    known_to,
    route,
)
from jarvis.core.prompts import system_prompt
from jarvis.core.speech import SpeechStream
from jarvis.core.steps import tell
from jarvis.core.tool_routing import (
    ALWAYS,
    GROUPS,
    look_first,
    matched_groups,
    needs_meaning,
    select_tools,
)
from jarvis.core.watching import needs_the_page
from jarvis.llm.router import Router
from jarvis.llm.types import ChatModel, LLMError, ToolCall
from jarvis.services import Services
from jarvis.storage.repositories import HistoryLog
from jarvis.tools.base import ContextFlags, Sensitivity, ToolContext
from jarvis.tools.mcp.tools import register_all
from jarvis.tools.recall import FORGET_HISTORY, after_turn, relevant_memories
from jarvis.tools.registry import Registry
from jarvis.tools.web.addresses import SITES
from jarvis.voice.phrases import plain, polite_start, strip_wake_word

log = logging.getLogger(__name__)

FAST_PATH = "fast path"  # the model name recorded for a turn no model answered
BRIEFING_OFFER = "By the way, would you like your morning briefing?"
_POINTS_BACK = re.compile(r"\b(he|she|they|him|her|them|his|their)\b")
OFFERED_KEY = "briefing.offered_on"  # the day the briefing was last offered
JUST_NOW_S = 20.0  # hands-free, "again" and "the second one" are for Jarvis only this soon
STANDS_ALONE = tuple(stage for stage in FAST_STAGES if stage != "follow_up")  # needs no context


class TurnStatus(StrEnum):
    OK = "ok"
    CANCELLED = "cancelled"
    TIMEOUT = "timeout"
    LIMIT = "limit"
    ERROR = "error"


@dataclass
class TurnResult:
    turn_id: str
    text: str
    status: TurnStatus
    iterations: int
    latency_ms: int
    outcomes: list[CallOutcome] = field(default_factory=list)
    timings: dict[str, int] = field(default_factory=dict)
    model: str = ""  # the model that wrote the final answer
    handled_by: str = AGENT  # the router stage that answered (ADR-083)
    spoken: bool = False  # the reply was already spoken sentence by sentence as it was written

    @property
    def sensitivity(self) -> Sensitivity:
        return Sensitivity.highest(Sensitivity.PUBLIC, *(o.sensitivity for o in self.outcomes))


class Agent:
    def __init__(
        self,
        *,
        settings: Settings,
        llm: ChatModel,
        registry: Registry,
        executor: ToolExecutor,
        history: HistoryLog,
        bus: EventBus,
        channel: UserChannel,
        services: Services,
        session_id: str | None = None,
        clock: Callable[[], datetime] | None = None,
        router: Router | None = None,
    ) -> None:
        self.settings = settings
        self.llm = llm
        self.registry = registry
        self.executor = executor
        self.bus = bus
        self.services = services
        self.router = router
        self._history = history
        self._channel = channel
        self._clock = clock
        self.session_id = session_id or uuid.uuid4().hex[:12]
        self.conversation: list[dict[str, Any]] = []  # what the local model sees, minus prompt
        self.call_flags: dict[str, ContextFlags] = {}  # tool_call_id to what its result added
        self._graph = AgentGraph(self)
        self._task: asyncio.Task[Any] | None = None
        self._task_loop: asyncio.AbstractEventLoop | None = None
        self._turn_lock = asyncio.Lock()  # one turn at a time, whichever channel started it
        self._relevant: list[str] = []  # memories that fit the current request (ADR-065)
        self.moment = Moment()  # what was done last, and what you stopped (ADR-147)
        self._read_as = Meant()  # what the model should read the current request as
        self._offer_pending = False  # the last reply offered the briefing (ADR-066)
        self._undoable = ""  # the last turn, when all of it can be taken back (ADR-165)
        self._mcp_ready = False
        self._background: set[asyncio.Task[None]] = set()

    @property
    def messages(self) -> list[dict[str, Any]]:
        return list(self.conversation)

    @property
    def graph(self) -> AgentGraph:
        return self._graph

    @property
    def channel(self) -> UserChannel:
        """Where confirmations are asked: voice, the terminal, and API clients."""
        return self._channel

    @property
    def busy(self) -> bool:
        return self._task is not None and not self._task.done()

    def now(self) -> datetime | None:
        return self._clock() if self._clock else None

    def cancel(self) -> bool:
        """Stop the current turn. Safe to call from any thread. Returns False if idle."""
        task, loop = self._task, self._task_loop
        if task is None or loop is None or task.done():
            return False
        loop.call_soon_threadsafe(task.cancel)
        return True

    async def prepare_tools(self) -> list[str]:
        """Connect the MCP servers once and register their listed tools (ADR-059).

        `jarvis serve` calls this at startup; otherwise the first turn does. A server that
        fails is skipped, so this never raises.
        """
        if self._mcp_ready:
            return []
        self._mcp_ready = True
        hub = self.services.mcp
        if not hub.configured():
            return []
        try:
            remotes = await hub.start()
        except Exception:
            log.exception("MCP servers could not start")
            return []
        return register_all(self.registry, hub, remotes, hub.configured())

    async def is_instant(self, text: str) -> bool:
        """Whether this is a whole command that needs no model and no more words.

        Voice asks while you pause: "next song" can then start at once, instead of after the
        silence that ends a longer sentence. Commands that end in your own words ("note that
        ...", "search youtube for ...") are never whole."""
        text = await self.in_english(text) or text
        routed = await self._routed(text)
        if routed is not None and routed.meant is not None:
            if routed.meant.whole:
                return True
            alone = await self._routed(text, STANDS_ALONE)
            if alone is None or alone.arguments != routed.arguments or alone.name != routed.name:
                return False  # "the second one ... on my phone" can go on
            routed = alone
        if routed is None or routed.name in OPEN_ENDED:
            return False
        return not has_more_to_come(routed.name, json.loads(routed.arguments or "{}"))

    async def is_command(self, text: str) -> bool:
        """Whether this is a whole command that needs no model, also one that ends in your own
        words. Hands-free listening asks once you have finished speaking (ADR-127). What is a
        command only on the page in front ("slow down" on YouTube) is not certain enough."""
        text = await self.in_english(text) or text
        routed = await self._routed(text)
        if routed is not None and routed.meant is not None:
            just_now = self.moment.age_s <= JUST_NOW_S
            if routed.meant.always or (routed.meant.sure and just_now):
                return True
            routed = await self._routed(text, STANDS_ALONE)
        raw = polite_start(strip_wake_word(" ".join(text.split())))  # as the router reads it
        return routed is not None and not needs_the_page(routed.name, raw, plain(text))

    async def in_english(self, text: str) -> str | None:
        """A Hindi or Hinglish request in the English that every rule knows (ADR-173). None when it
        is English, or when no rule knows it."""
        if not has_hindi(text):
            return None
        apps = await self.services.apps.kept_entries()
        return english(text, [*(entry.name for entry in apps.values()), *SITES])

    async def _from_hindi(self, text: str) -> tuple[str, bool]:
        """(the request in English, whether it has to stay on this PC). What no rule knows, the
        local model translates. Whether that is private, the rules for English cannot tell any
        more, so such a turn never goes to a cloud model."""
        known = await self.in_english(text)
        if known is not None or not is_hindi(text):
            return known or text, False
        model = self.services.local_model
        return (await translated(model, text) if model is not None else None) or text, True

    def corrects(self, text: str) -> bool:
        """Whether this changes the task that is running: "no, the other file" (ADR-149)."""
        return self.busy and corrects(text)

    def can_cancel_that(self, text: str) -> bool:
        """ "Cancel that" stops Jarvis. With nothing to stop, right after a timer or a reminder was
        set, it means that one."""
        if self.busy or plain(text) != "cancel that" or self.moment.age_s > JUST_NOW_S:
            return False
        thing = self.moment.thing()
        return thing is not None and "cancel" in thing.calls

    async def _routed(self, text: str, stages: tuple[str, ...] = FAST_STAGES) -> Routed | None:
        request = self.route_request(text, self._offer_pending)
        routed, _ = await route(request, stages, self.settings.router.stage_timeout_ms)
        return routed

    def route_request(self, text: str, offer_pending: bool = False) -> RouteRequest:
        return RouteRequest(text, self.registry, self.services, offer_pending, self.moment)

    def read_as(self, ctx: ToolContext, meant: Meant) -> None:
        """A follow-up belongs to the request before it. The model reads both, and a tool that
        checks an argument against your words may find it in either, or in what a rule looked up."""
        self._read_as = meant
        subject = self.moment.subject
        for tool, args in meant.calls:
            slot = PEOPLE.get(tool, "")
            before = subject.args.get(slot) if subject and subject.tool == tool else None
            if before and args.get(slot) and says_no(ctx.said):  # "no, I meant Karthik"
                self.services.names.corrected(str(before), str(args[slot]))
        looked_up = [str(value) for _, args in meant.calls for value in args.values()]
        ctx.said = " ".join([subject.said if subject else "", meant.request, ctx.said, *looked_up])

    def what_it_lacked(self, said: str, call: Call, question: str) -> Meant:
        """The question for a detail that a tool needs, and the call again with your answer."""
        done = Done(said, *call, error=question)
        known = known_to(self.route_request(said))

        async def then(answer: str) -> Meant | None:
            return await correction(answer, done, known, answering=True)

        return Meant(question=question, then=then)

    def warm_up(self) -> None:
        """Build the graph and open the vector store now (LangGraph takes about 2.5 s to
        import and ChromaDB about 1 s), so the first request does not wait for them."""
        started = time.perf_counter()
        self._graph.compiled()
        if self.services.meaning is not None:
            self.services.meaning.open()
        log.info("Warmed up in %d ms", (time.perf_counter() - started) * 1000)
        preload = getattr(self.llm, "preload", None)  # Ollama: load the model before it is needed
        if preload is not None:
            started = time.perf_counter()
            if preload(system_prompt(self.now())):
                log.info("Model loaded in %d ms", (time.perf_counter() - started) * 1000)

    def warm_up_in_background(self) -> threading.Thread:
        """Warm up in a thread, so the prompt or the server is ready at once."""

        def warm() -> None:
            try:
                self.warm_up()
            except Exception:
                log.exception("Warm-up failed; the first request builds what it needs")

        thread = threading.Thread(target=warm, name="jarvis-warm-up", daemon=True)
        thread.start()
        return thread

    async def run_call(
        self, call: ToolCall, channel: UserChannel, handled_by: str, requester: str | None = None
    ) -> CallOutcome:
        """One tool call from outside a conversation (an MCP client, ADR-085, or a scheduled
        action, ADR-087).

        The same check, policy gate, confirmation, and audit as a call the model makes, and one
        at a time with turns, so it never types into a window while a voice command runs.
        """
        async with self._turn_lock:
            await self.prepare_tools()
            ctx = ToolContext(
                settings=self.settings,
                channel=channel,
                services=self.services,
                session_id=self.session_id,
                turn_id=f"mcp-{uuid.uuid4().hex[:8]}",
                handled_by=handled_by,
                requester=requester,
            )
            return await self.executor.run(call, ctx)

    async def undo_turn(self, turn_id: str) -> TurnResult | None:
        """The Undo button of that turn: the same as saying "undo that", with the same questions.
        Nothing happens when you have gone on to something else since."""
        if self.busy or self._undoable != turn_id:
            return None
        self._undoable = ""
        return await self.run_turn("undo that", source="notch")

    async def run_turn(
        self,
        text: str,
        source: str = "cli",
        timings: dict[str, int] | None = None,
        speech: SpeechStream | None = None,
        private: bool = False,
    ) -> TurnResult:
        """Run one command. `timings` carries stage times measured before the turn (e.g. STT).

        `private` keeps the turn on the local model, whatever it asks. Hands-free listening sets
        it: a sentence taken for a command by mistake is part of somebody's conversation, and
        that never reaches a cloud model (ADR-127).

        With `speech`, a reply the model writes is fed to it sentence by sentence as it is
        written, and the stream is closed when the turn ends (`TurnResult.spoken` says whether
        anything went out). Voice, the API, and the CLI share one agent, so turns are
        serialized: a turn that arrives while another runs waits for it.
        """
        async with self._turn_lock:
            await self.prepare_tools()
            meant, stays_here = await self._from_hindi(text)
            private = private or stays_here
            self._relevant = await relevant_memories(self.services, meant)
            try:
                return await self._run_turn(text, meant, source, timings, speech, private)
            finally:
                if speech is not None:
                    speech.abandon()  # closes it if the turn did not

    async def _run_turn(
        self,
        spoken_as: str,
        text: str,
        source: str,
        timings: dict[str, int] | None,
        speech: SpeechStream | None,
        private: bool,
    ) -> TurnResult:
        turn_id = uuid.uuid4().hex[:12]
        started = time.perf_counter()
        self._task = asyncio.current_task()
        self._task_loop = asyncio.get_running_loop()
        await self.bus.publish(TurnStarted(turn_id=turn_id, text=spoken_as, source=source))

        mark = len(self.conversation)
        self.conversation.append({"role": "user", "content": text})
        offer_pending, self._offer_pending = self._offer_pending, False
        self._read_as = Meant()
        ctx = ToolContext(
            settings=self.settings,
            channel=self._channel,
            services=self.services,
            session_id=self.session_id,
            turn_id=turn_id,
            said=self._said() if spoken_as == text else f"{self._said()} {spoken_as}",
        )
        rt = TurnRuntime(
            turn_id=turn_id,
            text=text,
            ctx=ctx,
            guard=Guard(self.executor, self.settings.agent.max_tool_calls_per_turn),
            started=started,
            times=dict(timings or {}),
            speech=speech,
            offer_pending=offer_pending,
            private=private,
            model=self.llm.model,
        )
        iterations = 0
        handled_by = AGENT
        try:
            async with asyncio.timeout(self.settings.agent.turn_timeout_s):
                state = await self._graph.run(rt)
            reply = state.get("reply") or ""
            status = TurnStatus(state.get("status", "ok"))
            handled_by = state.get("handled_by", AGENT)
            iterations = state.get("step", 0)
        except TimeoutError:
            reply, status = "That took too long, so I stopped.", TurnStatus.TIMEOUT
        except asyncio.CancelledError:
            task = asyncio.current_task()
            if task is not None:
                task.uncancel()  # the turn is the unit of cancellation; the session carries on
            reply, status = "Stopped.", TurnStatus.CANCELLED
        except LLMError as exc:
            reply, status = str(exc), TurnStatus.ERROR
        except Exception:
            log.exception("Turn %s failed", turn_id)
            reply = "Something went wrong on my side. The details are in the log file."
            status = TurnStatus.ERROR
        finally:
            self._task = None

        fast = handled_by in FAST_STAGES
        said = self._meaning_of(text)
        self.moment.over(said, rt.outcomes, by_rule=fast)
        if status not in (TurnStatus.OK, TurnStatus.LIMIT):
            # Half-finished tool exchanges go, so the next request is well formed. What is done
            # stays: "continue" must not do it a second time (ADR-149).
            finished = _finished(self.conversation[mark + 1 :])
            del self.conversation[mark + 1 :]
            self.conversation += [*finished, {"role": "assistant", "content": reply}]
            if status in (TurnStatus.CANCELLED, TurnStatus.TIMEOUT):
                self._note_stop(said, rt, by_rule=handled_by_rule(rt))
        elif not (fast and rt.last is not None and rt.last.call.name == "ask_user"):
            self.moment.answer = reply
        if status is TurnStatus.OK and self._should_offer(rt.outcomes):
            reply = f"{reply} {BRIEFING_OFFER}"
            self._offer_pending = True
            if speech is not None and speech.started and not speech.closed:
                speech.add(BRIEFING_OFFER)
        spoken = False
        streaming = speech is not None and speech.started and not speech.closed
        if speech is not None and streaming and status is TurnStatus.OK and not fast:
            speech.finish()
            spoken = True
        forgot = any(o.call.name == FORGET_HISTORY and o.result.ok for o in rt.outcomes)
        if forgot:
            del self.conversation[:mark]  # what was deleted must not stay in the conversation
            self.moment.clear()
        self._trim_history()

        latency_ms = int((time.perf_counter() - started) * 1000)
        rt.times["turn_ms"] = latency_ms
        result = TurnResult(
            turn_id,
            reply,
            status,
            0 if fast else iterations,
            latency_ms,
            rt.outcomes,
            timings=rt.times,
            model=FAST_PATH if fast else rt.model or self.llm.model,
            handled_by=handled_by,
            spoken=spoken,
        )
        if not forgot:  # "forget what I asked about my doctor" would keep the word "doctor"
            self._record_history(result, spoken_as, source)
        if rt.missed or only_looked(outcome.call.name for outcome in rt.outcomes):
            await tell(rt.ctx, [], 0)  # "All three done" is for things that were all done
        undoable = status is TurnStatus.OK and can_undo(self.moment, len(rt.did))
        self._undoable = turn_id if undoable else ""
        await self.bus.publish(AssistantMessage(turn_id=turn_id, text=reply, can_undo=undoable))
        await self.bus.publish(
            TurnFinished(turn_id=turn_id, status=status, latency_ms=latency_ms, timings=rt.times)
        )
        # Memory work comes after the answer is out, never on the reply path (ADR-084).
        self._spawn(after_turn(self.services))
        return result

    def _meaning_of(self, text: str) -> str:
        """The request in full, for a later "again" or "no, ...": "again" alone says nothing."""
        meant = self._read_as
        if meant.request:
            return meant.request
        before = self.moment.subject
        return f"{before.said}. {text}"[-300:] if meant.calls and before is not None else text

    def _note_stop(self, said: str, rt: TurnRuntime, *, by_rule: bool) -> None:
        """You stopped a task, or it took too long. A step that finishes anyway, such as a message
        that is on its way, counts as done: "continue" must not send it twice."""
        running = rt.running
        call = None if running is None else (running.name, arguments(running))
        if call is not None and rt.unstoppable:
            self.moment.add(said, *call)
            call = None
        self.moment.stop(said, call, more=not by_rule)

    def add_timings(self, turn_id: str, extra: dict[str, int]) -> None:
        """Stage times measured after the turn (first audio), added to its history row."""
        try:
            self._history.add_timings(turn_id, extra)
        except Exception:
            log.exception("Failed to add timings to turn %s", turn_id)

    async def drain(self) -> None:
        """Wait for background memory work and tools left running after a stop."""
        while self._background:
            await asyncio.gather(*list(self._background), return_exceptions=True)
            await asyncio.sleep(0)  # a finished task leaves the set only when the loop turns
        await self.executor.drain()

    def _spawn(self, coro: Any) -> None:
        task: asyncio.Task[None] = asyncio.ensure_future(coro)
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    def _should_offer(self, outcomes: list[CallOutcome]) -> bool:
        """Offer the briefing once a day, on the first command of the morning (ADR-066)."""
        cfg = self.settings.briefing
        prefs = self.services.prefs
        if not cfg.offer or prefs is None or self.registry.get("briefing") is None:
            return False
        now = self._clock() if self._clock else datetime.now().astimezone()
        if any(o.call.name == "briefing" for o in outcomes):
            prefs.set(OFFERED_KEY, now.date().isoformat())  # heard it: no offer today
            return False
        if not cfg.offer_from_hour <= now.hour < cfg.offer_until_hour:
            return False
        today = now.date().isoformat()
        if prefs.get(OFFERED_KEY) == today:
            return False
        prefs.set(OFFERED_KEY, today)
        return True

    def second_part(self) -> str | None:
        """What to do with what the request reads first, if it is that kind (ADR-125)."""
        if self.settings.agent.tool_routing == "all":
            return None
        parts = look_first(self._request())
        return parts[1] if parts else None

    def _said(self) -> str:
        """The user's words a tool may check an argument against: this request, and the one
        before when it points back ("did he write again")."""
        requests = [str(m["content"]) for m in self.conversation if m["role"] == "user"][-2:]
        return " ".join(requests if _POINTS_BACK.search(requests[-1].casefold()) else requests[-1:])

    def _request(self) -> str:
        """What the tools are chosen by. A follow-up is read together with what it follows."""
        said = next(str(m["content"]) for m in reversed(self.conversation) if m["role"] == "user")
        return self._read_as.request or said

    async def tool_schemas(self, *, opening: bool = False) -> list[dict[str, Any]]:
        """Tools for this turn, chosen from the request text (see core/tool_routing.py).
        `opening`: only for the part that has to come first."""
        if self.settings.agent.tool_routing == "all":
            return self.registry.schemas()
        request = self._request()
        if opening and (parts := look_first(request)):
            request = parts[0]
        if self._relevant and set(matched_groups(request)) <= {"questions"}:
            # "Who is my manager" when Jarvis remembers it: offer memory, not web search, which
            # an 8B model otherwise picks over the answer it already has. Only reading: given
            # remember, the model saved the fact a second time instead of answering.
            wanted = {"list_memories", *ALWAYS}
            return [tool.schema() for tool in self.registry if tool.name in wanted]
        meant: list[str] = []
        semantic = self.services.semantic
        if semantic is not None and needs_meaning(request, self.registry):
            meant = await semantic.groups(request)
            if meant:
                log.info("Routed by meaning to %s", ", ".join(meant))
        chosen = select_tools(request, self.registry, meant, self._recent_tools())
        return [tool.schema() for tool in chosen]

    def _recent_tools(self) -> list[str]:
        """The tools of the request before this one: first those it used, then those it could
        have. "Yes" and "make it ten" mean nothing without them."""
        starts = [i for i, m in enumerate(self.conversation) if m["role"] == "user"]
        if len(starts) < 2:
            return []
        before = self.conversation[starts[-2] : starts[-1]]
        used = [call["function"]["name"] for m in before for call in m.get("tool_calls") or []]
        groups = matched_groups(str(before[0]["content"]))
        return [*used, *(name for group in groups for name in GROUPS[group].tools)]

    def context_flags(self) -> ContextFlags:
        """Whether private or outside content is in the context the model is working from.

        Computed from the messages themselves, so trimmed history and rolled-back turns drop out.
        """
        # Memories are in every local prompt, so a page could try to have them sent out too.
        private = bool(self.services.memory.texts())
        untrusted = False
        for message in self.conversation:
            if message["role"] == "tool":
                flags = self.call_flags.get(message["tool_call_id"], ContextFlags())
                private = private or flags.private
                untrusted = untrusted or flags.untrusted
        return ContextFlags(private=private, untrusted=untrusted)

    def model_messages(self) -> list[dict[str, Any]]:
        memories = self.services.memory.prompt_texts(self.settings.memory)
        messages = [{"role": "system", "content": system_prompt(self.now(), memories)}]
        messages += self.conversation
        # An 8B model overlooks facts at the end of a long system prompt, so the ones that share
        # words with the request are repeated inside it (only in what the model sees).
        last_user = max(i for i, m in enumerate(messages) if m["role"] == "user")
        question = messages[last_user]["content"]
        notes = [self._read_as.note] if self._read_as.note else []
        if self._relevant:
            facts = "; ".join(self._relevant)
            notes.append(f"(Remembered, answer from this if it fits: {facts}.)")
        if notes:
            messages[last_user] = {"role": "user", "content": "\n\n".join([question, *notes])}
        return messages

    def _trim_history(self) -> None:
        """Keep the last N user turns, and of those what fits: a few long emails would push the
        system prompt out of the model's context. Cuts only at user messages, so tool exchanges
        stay whole, and never the latest turn."""
        starts = [i for i, m in enumerate(self.conversation) if m["role"] == "user"]
        if not starts:
            return
        keep = self.settings.agent.history_turns + 1  # past turns plus the current one
        sizes = [len(json.dumps(m, ensure_ascii=False, default=str)) for m in self.conversation]
        limit = self.settings.agent.history_chars
        fits = (start for start in starts[-keep:] if sum(sizes[start:]) <= limit)
        del self.conversation[: next(fits, starts[-1])]
        live = {m["tool_call_id"] for m in self.conversation if m["role"] == "tool"}
        self.call_flags = {k: v for k, v in self.call_flags.items() if k in live}

    def _record_history(self, result: TurnResult, text: str, source: str) -> None:
        try:
            self._history.record(
                session_id=self.session_id,
                turn_id=result.turn_id,
                source=source,
                input_text=text,
                response_text=result.text,
                status=result.status,
                model=result.model or self.llm.model,
                iterations=result.iterations,
                latency_ms=result.latency_ms,
                timings=result.timings,
                handled_by=result.handled_by,
            )
        except Exception:
            log.exception("Failed to record command history")


def handled_by_rule(rt: TurnRuntime) -> bool:
    """Whether the turn that was stopped came from a rule. The graph's state is gone by then."""
    return rt.ctx.handled_by in FAST_STAGES


def _finished(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The tool calls that have a result, with it. What the model said in between is left out."""
    results = {m["tool_call_id"]: m for m in messages if m["role"] == "tool"}
    kept: list[dict[str, Any]] = []
    for message in messages:
        calls = [call for call in message.get("tool_calls") or [] if call["id"] in results]
        if calls:
            kept.append({"role": "assistant", "content": "", "tool_calls": calls})
            kept += [results[call["id"]] for call in calls]
    return kept
