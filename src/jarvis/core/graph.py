"""The agent loop as a LangGraph graph (ADR-079, ADR-083).

Every request walks the same nodes:

- route: the router pipeline (core/pipeline.py) may hand over a tool call without a model.
- think: the model (local, or a cloud model for heavy public questions) answers or calls tools.
- guard: repairs a near-miss call once, drops repeats, caps the calls in a turn (core/guard.py).
- gate: the policy gate rates the call: safe, confirm, or blocked.
- await_confirmation: asks you, and waits for yes, no, or the time limit.
- execute: runs the tool with the gate's one-time clearance.
- follow_up: a rule's call is over. Asks what it lacked, and goes on with your answer (ADR-149).
- respond: the answer for this turn.

The gate and the confirmation are nodes every call passes through; there is no edge around
them, and a tool refuses to run without the gate's clearance anyway (tools/base.py). Nothing
about safety lives in a prompt. LangGraph is imported only when the first graph is built,
because it takes about 2.5 s to import on this laptop.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, TypedDict

from jarvis.core.channel import said_instead
from jarvis.core.enough import said_it_all
from jarvis.core.events import AgentStateChanged, ModelReplied
from jarvis.core.everyday import as_json
from jarvis.core.executor import CallOutcome, Checked, Decision, Gated
from jarvis.core.follow_up import ONLY_READ, Meant, no_answer, question_in
from jarvis.core.guard import Guard, tool_named_in_text
from jarvis.core.joined import ANSWERS, CLOSED
from jarvis.core.moment import Call, arguments
from jarvis.core.pipeline import AGENT, CLOUD, FAST_STAGES, Routed, route
from jarvis.core.prompts import system_prompt
from jarvis.core.speech import SpeechStream
from jarvis.core.steps import NO_STEPS, in_short, tell
from jarvis.llm.router import CLOUD_TOOLS, PrivacyViolation
from jarvis.llm.types import LLMError, LLMReply, ToolCall
from jarvis.tools.base import ContextFlags, ToolContext, ToolResult
from jarvis.tools.ui.tools import NOT_THERE

if TYPE_CHECKING:
    from jarvis.core.agent import Agent
    from jarvis.llm.router import CloudModel

log = logging.getLogger(__name__)

# Traces go to LangSmith's cloud when these are set, and a turn holds private data. Jarvis
# switches them off for its own process whatever the environment says (CLAUDE.md: nothing
# private reaches a cloud service).
for _variable in (
    "LANGSMITH_TRACING",
    "LANGSMITH_TRACING_V2",
    "LANGCHAIN_TRACING_V2",
    "LANGCHAIN_TRACING",
):
    os.environ[_variable] = "false"

NODES = (
    "route",
    "think",
    "guard",
    "gate",
    "await_confirmation",
    "execute",
    "follow_up",
    "respond",
)
NODE_STATES = {
    "route": "thinking",
    "think": "thinking",
    "guard": "thinking",
    "gate": "thinking",
    "await_confirmation": "awaiting_confirmation",
    "execute": "running_tool",
    "follow_up": "thinking",
    "respond": "responding",
}
MAX_QUESTIONS = 2  # in one turn, when no model is involved; then the model takes over
NOTHING_DONE = "Okay, I left it."
# What the first fills in on a page, the second reads out, asks about, and sends or saves.
AND_THEN = {"write_email": "send_email", "add_event": "save_event", "move_event": "save_event"}
SKIPPED = {"ok": False, "error": "Not done: they changed the request before this step."}
RECURSION_LIMIT = 200  # LangGraph's own step limit; the guard and max_iterations stop far sooner
DONE = "Done."
NOT_UNDERSTOOD = "Sorry, I didn't get that. Could you say it another way?"
EMPTY_REPLY_NUDGE = (
    "(Your last reply was empty. Call the right tool, or answer in one short sentence.)"
)
TOOL_AS_TEXT_NUDGE = (
    "(Your last reply wrote the tool {name} as text, which would be read aloud. Call the tool "
    "with a real tool call, or answer in plain words without tool names.)"
)
SECOND_PART_NUDGE = (
    "(That was only the first part of my request. Now do the rest: {rest}. Call the tool for it, "
    "using what you just found. If there is nothing to use, say so in one short sentence.)"
)
# Two requests in one sentence, and the first is done (core/joined.py).
HANDED_OVER = "(That part is done, and I saw it. Now do only the rest of my request: {rest})"
GAVE_UP = "I couldn't work out how to do that. Could you say it another way?"
_FAST_REFUSALS = {
    Decision.DENIED: "Okay, I won't.",
    Decision.TIMEOUT: "No answer, so I didn't do it.",
}


class TurnState(TypedDict, total=False):
    """What LangGraph checkpoints: plain values only. Live objects stay in `TurnRuntime`."""

    handled_by: str  # the router stage, or "cloud" (ADR-083)
    step: int  # model calls so far
    queue: list[str]  # ids of calls past the guard, waiting for the gate
    current: str  # the call at the gate or waiting for an answer
    verdict: str  # the gate's word on it: confirm, run, or done; "said" ends the turn
    go: str  # where route, think, and guard send the turn next
    reply: str
    status: str


@dataclass
class CloudTurn:
    """A heavy public question tried on cloud models first (ADR-045): fresh context only."""

    models: list[CloudModel]
    prompt: list[dict[str, Any]]
    schemas: list[dict[str, Any]]
    index: int = 0
    steps: int = 0
    messages: list[dict[str, Any]] = field(default_factory=list)
    flags: ContextFlags = field(default_factory=ContextFlags)

    def __post_init__(self) -> None:
        self.messages = list(self.prompt)

    @property
    def model(self) -> CloudModel | None:
        return self.models[self.index] if self.index < len(self.models) else None

    def next_provider(self) -> None:
        self.index += 1
        self.steps = 0
        self.messages = list(self.prompt)
        self.flags = ContextFlags()


@dataclass
class TurnRuntime:
    """One turn's live objects, handed to every node as LangGraph's runtime context."""

    turn_id: str
    text: str
    ctx: ToolContext
    guard: Guard
    started: float
    times: dict[str, int]
    speech: SpeechStream | None = None
    offer_pending: bool = False
    private: bool = False  # heard hands-free, without the name: no cloud model (ADR-127)
    model: str = ""
    outcomes: list[CallOutcome] = field(default_factory=list)
    proposed: list[ToolCall] = field(default_factory=list)
    checked: dict[str, Checked] = field(default_factory=dict)
    gated: dict[str, Gated] = field(default_factory=dict)
    confirmed: set[str] = field(default_factory=set)
    schemas: list[dict[str, Any]] | None = None
    opening: bool = False  # the schemas are only for the part that has to come first
    second_part: str | None = None  # what to do with what that finds, until it is begun
    cloud: CloudTurn | None = None
    last: CallOutcome | None = None
    invalid_rounds: int = 0
    asked: Meant | None = None  # the question whose answer is awaited, and what it leads to
    questions: int = 0
    instead: str = ""  # what you said after your no: "no, to mom"
    running: ToolCall | None = None  # at the gate, waiting for your yes, or being done
    unstoppable: bool = False  # it is being done, and finishes even when the turn is stopped
    did: list[str] = field(default_factory=list)  # the steps that worked, in words (ADR-165)
    missed: bool = False  # one of them did not, so nobody says "all done"
    # Two requests in one sentence (core/joined.py)
    part: str = ""  # the half that is being done
    rest: str = ""  # the half that comes after it
    told: list[str] = field(default_factory=list)  # what the halves before had to say
    answers: list[str] = field(default_factory=list)  # the ones of them that you asked for
    handed: str = ""  # the half that is for the model, until it has seen it
    step: int | None = None  # where the model's last calls begin in `outcomes`; a rule's: None
    noted: int = 0  # how many of the outcomes the moment already knows

    def since_start_ms(self) -> int:
        return int((time.perf_counter() - self.started) * 1000)

    def add_time(self, key: str, ms: int) -> None:
        self.times[key] = self.times.get(key, 0) + ms


class AgentGraph:
    """Builds the graph once per agent and runs one turn through it."""

    def __init__(self, agent: Agent) -> None:
        self._agent = agent
        self._compiled: Any = None
        self._saver: Any = None
        self._build_lock = threading.Lock()  # the warm-up thread and a first turn may race

    def compiled(self) -> Any:
        with self._build_lock:
            return self._build()

    def _build(self) -> Any:
        if self._compiled is None:
            from langgraph.checkpoint.memory import InMemorySaver
            from langgraph.graph import END, START, StateGraph

            builder: Any = StateGraph(TurnState, context_schema=TurnRuntime)
            for name in NODES:
                builder.add_node(name, getattr(self, name))
            builder.add_edge(START, "route")
            builder.add_conditional_edges("route", _go, ["guard", "think", "respond"])
            builder.add_conditional_edges("think", _go, ["guard", "respond"])
            builder.add_conditional_edges("guard", _go, ["gate", "think", "follow_up", "respond"])
            builder.add_conditional_edges(
                "gate", _after_gate, ["await_confirmation", "execute", "gate", "think", "follow_up"]
            )
            builder.add_conditional_edges(
                "await_confirmation",
                _after_answer,
                ["execute", "gate", "think", "follow_up", "respond"],
            )
            builder.add_conditional_edges(
                "execute", _after_execute, ["guard", "gate", "think", "follow_up", "respond"]
            )
            builder.add_conditional_edges("follow_up", _go, ["guard", "think", "respond"])
            builder.add_edge("respond", END)
            # In memory, one thread per turn, deleted when the turn ends (ADR-083): it says
            # where a stopped turn was, and nothing private outlives the turn in it.
            self._saver = InMemorySaver()
            self._compiled = builder.compile(checkpointer=self._saver)
        return self._compiled

    def mermaid(self) -> str:
        """The graph as a Mermaid diagram (docs/ARCHITECTURE.md is generated from this)."""
        return str(self.compiled().get_graph().draw_mermaid())

    async def run(self, rt: TurnRuntime) -> TurnState:
        graph = self.compiled()
        config: dict[str, Any] = {
            "configurable": {"thread_id": rt.turn_id},
            "recursion_limit": RECURSION_LIMIT,
        }
        try:
            state: TurnState = await graph.ainvoke(
                {"handled_by": AGENT, "step": 0, "queue": []}, config, context=rt
            )
            return state
        except BaseException:
            try:
                snapshot = await graph.aget_state(config)
                log.info("Turn %s ended early in %s", rt.turn_id, ", ".join(snapshot.next) or "-")
            except Exception:
                pass
            raise
        finally:
            self._saver.delete_thread(rt.turn_id)

    # Nodes

    async def route(self, state: TurnState, runtime: Any) -> TurnState:
        rt: TurnRuntime = runtime.context
        agent = self._agent
        await self._enter(rt, "route")
        settings = agent.settings.router
        request = agent.route_request(rt.text, rt.offer_pending)
        routed, times = await route(request, settings.pipeline, settings.stage_timeout_ms)
        rt.times["route_ms"] = sum(times.values())
        if routed is not None:
            return self._begin(rt, routed)
        router = agent.router
        public = not rt.private and not agent.services.names.named_in(rt.text)
        if router is not None and public and router.wants_cloud(rt.text):
            models = list(router.available())
            if models:
                tools = [t for n in CLOUD_TOOLS if (t := agent.registry.get(n)) is not None]
                prompt = [
                    {"role": "system", "content": system_prompt(agent.now())},
                    {"role": "user", "content": rt.text},
                ]
                rt.cloud = CloudTurn(models, prompt, [t.schema() for t in tools])
        return {"handled_by": AGENT, "go": "think"}

    async def think(self, state: TurnState, runtime: Any) -> TurnState:
        rt: TurnRuntime = runtime.context
        agent = self._agent
        await self._enter(rt, "think")
        if rt.cloud is not None:
            update = await self._think_cloud(rt)
            if update is not None:
                return update
            rt.cloud = None  # the local model takes the whole turn
            rt.ctx.handled_by = AGENT
        limits = agent.settings.agent
        step = state.get("step", 0) + 1
        if step > limits.max_iterations:
            text = f"I couldn't finish that within {limits.max_iterations} steps, so I stopped."
            agent.conversation.append({"role": "assistant", "content": text})
            return {"reply": text, "status": "limit", "go": "respond"}
        if rt.schemas is None or (rt.opening and rt.outcomes):
            # "Read my messages, then search for what they say": first only what reads.
            if not rt.outcomes:
                rt.second_part = agent.second_part()
            rt.opening = not rt.outcomes and rt.second_part is not None
            rt.schemas = await agent.tool_schemas(opening=rt.opening)
            rt.guard.offered = [s["function"]["name"] for s in rt.schemas]
        talk = not rt.schemas and not rt.outcomes  # small talk, and not "it has read enough"
        messages = agent.model_messages(talk=talk)
        if rt.handed:
            messages.append({"role": "user", "content": HANDED_OVER.format(rest=rt.handed)})
            rt.handed = ""
        reply = await self._complete(messages, rt.schemas, rt)
        if rt.second_part and rt.outcomes:
            # It read what it had to and told you about it, but you asked for more than that.
            if not reply.tool_calls and rt.outcomes[-1].result.ok:
                nudge = {"role": "user", "content": SECOND_PART_NUDGE.format(rest=rt.second_part)}
                if rt.speech is not None:
                    rt.speech.discard_pending()
                again = await self._complete(
                    [*agent.model_messages(talk=talk), nudge], rt.schemas, rt
                )
                if again.tool_calls or again.text.strip():
                    reply = again
            rt.second_part = None
        if not reply.tool_calls and not reply.text.strip():
            # Hermes sometimes answers with nothing at all (Ollama drops a tool call it could
            # not parse). One nudge recovers it; the nudge never enters the history.
            log.info("Empty model reply in turn %s; asking once more", rt.turn_id)
            nudge = {"role": "user", "content": EMPTY_REPLY_NUDGE}
            reply = await self._complete([*agent.model_messages(talk=talk), nudge], rt.schemas, rt)
        if not reply.tool_calls and tool_named_in_text(reply.text, rt.guard.offered):
            # Tool syntax written as speech (ADR-086's reason to keep small models off): one
            # nudge to call it properly; the nudge never enters the history.
            name = tool_named_in_text(reply.text, rt.guard.offered)
            log.info(
                "Model wrote the tool %s as text in turn %s; asking once more", name, rt.turn_id
            )
            nudge = {"role": "user", "content": TOOL_AS_TEXT_NUDGE.format(name=name)}
            if rt.speech is not None:
                rt.speech.discard_pending()
            reply = await self._complete([*agent.model_messages(talk=talk), nudge], rt.schemas, rt)
            if not reply.tool_calls and tool_named_in_text(reply.text, rt.guard.offered):
                agent.conversation.append({"role": "assistant", "content": GAVE_UP})
                return {"reply": GAVE_UP, "status": "limit", "step": step, "go": "respond"}
        rt.model = reply.model
        calls = reply.tool_calls[: limits.max_tool_calls_per_step]
        await self._replied(rt, reply, len(calls))
        if not calls:
            text = reply.text.strip() or (DONE if rt.outcomes else NOT_UNDERSTOOD)
            agent.conversation.append({"role": "assistant", "content": text})
            return {"reply": text, "status": "ok", "step": step, "go": "respond"}
        if rt.speech is not None:
            if rt.speech.started:
                # It said something ("Let me check.") and then called a tool. Close the stream
                # so nothing it says later talks over a confirmation question; the final
                # answer is then spoken whole, after the turn.
                rt.speech.abandon()
                rt.speech = None
            else:
                rt.speech.discard_pending()
        agent.conversation.append(
            {
                "role": "assistant",
                "content": reply.text,
                "tool_calls": [call.as_message_part() for call in calls],
            }
        )
        rt.proposed, rt.step = calls, len(rt.outcomes)
        return {"step": step, "go": "guard"}

    async def guard(self, state: TurnState, runtime: Any) -> TurnState:
        rt: TurnRuntime = runtime.context
        await self._enter(rt, "guard")
        screened = rt.guard.screen(rt.proposed)
        rt.proposed = []
        for outcome in screened.rejected:
            await self._settle(rt, outcome)
        queue = []
        for checked in screened.passed:
            rt.checked[checked.call.id] = checked
            queue.append(checked.call.id)
        queue += [call_id for call_id in state.get("queue") or [] if call_id not in queue]
        if queue:
            return {"queue": queue, "go": "gate"}
        if state.get("handled_by") in FAST_STAGES:
            return {"go": "follow_up"}
        if screened.capped:
            text = "That needed more steps than I allow for one request, so I stopped."
            self._agent.conversation.append({"role": "assistant", "content": text})
            return {"reply": text, "status": "limit", "go": "respond"}
        rt.invalid_rounds += 1
        if rt.invalid_rounds > 1:  # one repair try by the model, then stop
            # Stopped, not finished: history and the benchmark count it with the step limit.
            self._agent.conversation.append({"role": "assistant", "content": GAVE_UP})
            return {"reply": GAVE_UP, "status": "limit", "go": "respond"}
        return {"go": "think"}

    async def gate(self, state: TurnState, runtime: Any) -> TurnState:
        rt: TurnRuntime = runtime.context
        queue = list(state.get("queue", []))
        call_id = queue.pop(0)
        checked = rt.checked[call_id]
        await self._enter(rt, "gate")
        rt.running, rt.unstoppable = checked.call, False
        rt.ctx.flags = self._flags(rt)
        executor = self._agent.executor
        try:
            gated = await executor.gate(checked, rt.ctx)
        except BaseException:
            executor.record_cancelled(checked.call, checked.started, rt.ctx)
            raise
        if isinstance(gated, CallOutcome):
            await self._settle(rt, gated, checked)
            return {"queue": queue, "current": call_id, "verdict": "done"}
        rt.gated[call_id] = gated
        await self._tell(rt, queue, gated)
        verdict = "confirm" if gated.needs_confirmation else "run"
        return {"queue": queue, "current": call_id, "verdict": verdict}

    async def await_confirmation(self, state: TurnState, runtime: Any) -> TurnState:
        rt: TurnRuntime = runtime.context
        call_id = state["current"]
        gated = rt.gated[call_id]
        await self._enter(rt, "await_confirmation")
        executor = self._agent.executor
        try:
            decision = await executor.confirm(gated, rt.ctx)
        except BaseException:
            executor.record_cancelled(gated.call, gated.started, rt.ctx)
            raise
        if decision is Decision.CONFIRMED:
            rt.confirmed.add(call_id)
            return {"verdict": "run"}
        del rt.gated[call_id]
        refusal = executor.refusal(gated, decision)
        rt.instead = said_instead(rt.ctx.channel) if decision is Decision.DENIED else ""
        if rt.instead:
            changed = "It was not done: they said no to it, and what they want instead."
            refusal = replace(refusal, result=ToolResult.failure(changed))
        await self._settle(rt, refusal, rt.checked[call_id])
        if rt.instead:
            return {"verdict": "changed"}
        return self._told_all(state, rt) or {"verdict": "done"}

    async def execute(self, state: TurnState, runtime: Any) -> TurnState:
        rt: TurnRuntime = runtime.context
        call_id = state["current"]
        gated = rt.gated.pop(call_id)
        await self._enter(rt, "execute")
        rt.times.setdefault("first_tool_ms", rt.since_start_ms())
        rt.unstoppable = not gated.tool.cancel_on_interruption
        executor = self._agent.executor
        try:
            outcome = await executor.execute(gated, rt.ctx, confirmed=call_id in rt.confirmed)
        except BaseException:
            if gated.tool.cancel_on_interruption:  # otherwise it is audited when it finishes
                executor.record_cancelled(gated.call, gated.started, rt.ctx)
            raise
        rt.add_time("tool_ms", outcome.duration_ms)
        await self._settle(rt, outcome, rt.checked[call_id])
        if outcome.result.ok and gated.tool.name not in NO_STEPS:
            rt.did.append(_in_words(gated))
            await self._tell(rt, state.get("queue", []))
        after = self._what_follows(outcome)
        if after is not None:
            step = rt.step
            self._propose(rt, (after,))
            rt.step = step  # the model wanted it, and this is the rest of it
            return {"verdict": "next"}
        return self._told_all(state, rt) or {"verdict": "done"}

    def _told_all(self, state: TurnState, rt: TurnRuntime) -> TurnState | None:
        """The end of a turn whose tools have said everything there is to say (core/enough.py)."""
        if state.get("handled_by") in FAST_STAGES or rt.step is None or state.get("queue"):
            return None
        if rt.cloud is not None or rt.second_part or rt.handed:
            return None
        done = rt.outcomes[rt.step :]
        if not said_it_all(rt.part or rt.text, done):
            return None
        text = _as_one([_own_words(one) for one in done])
        self._agent.conversation.append({"role": "assistant", "content": text})
        return {"verdict": "said", "reply": text, "status": "ok"}

    @staticmethod
    def _what_follows(outcome: CallOutcome) -> Call | None:
        """An email or an event that is filled in on its page is read out and asked about at once,
        by code: a model may say that it is sent (ADR-159)."""
        then = AND_THEN.get(outcome.call.name)
        data = outcome.result.data
        if then is None or not outcome.result.ok or not isinstance(data, dict):
            return None
        return (then, dict(data["next"])) if "next" in data else None

    async def follow_up(self, state: TurnState, runtime: Any) -> TurnState:
        rt: TurnRuntime = runtime.context
        await self._enter(rt, "follow_up")
        then = await self._then(state, rt)
        over = then.get("go") == "respond" and then.get("reply") is None
        return await self._second_half(rt) if over and rt.rest and rt.last is not None else then

    async def _then(self, state: TurnState, rt: TurnRuntime) -> TurnState:
        last, asked, rt.asked = rt.last, rt.asked, None
        if last is None:
            return {"go": "respond"}
        if rt.instead:
            words, rt.instead = rt.instead, ""
            for call_id in state.get("queue") or []:  # every call the model made needs an answer
                self._agent.conversation.append(
                    {"role": "tool", "tool_call_id": call_id, "content": json.dumps(SKIPPED)}
                )
            self._agent.moment.stop(rt.text, (last.call.name, arguments(last.call)), more=False)
            return {**await self._go_on_with(rt, words), "queue": []}
        if asked is not None and last.call.name == "ask_user":
            return await self._answered(rt, asked, last)
        if last.result.ok and not last.result.speech and last.call.name in ONLY_READ:
            if last.call.name != "get_selected_file":  # that one gives a name, not yet the text
                rt.schemas = []  # it has what it needs, and what it read cannot ask for a tool
                if rt.answers and rt.speech is not None:  # "what's the time and read this page"
                    rt.speech.add(_as_one(rt.answers))
            return {"handled_by": AGENT, "go": "think"}
        if last.call.name == "set_control" and (last.result.error or "").startswith(NOT_THERE):
            # A rule read "turn on the grid" as a switch in this window, and it is not there. It
            # may be behind a menu or a tab, which is work for the model.
            app = arguments(last.call).get("app")
            self._propose(rt, (("operate_app", {"app": app, "task": rt.part or rt.text}),))
            return {"go": "guard"}
        question = question_in(last.result.error or "") if not last.result.ok else None
        if question is None or last.decision is not Decision.AUTO or rt.questions >= MAX_QUESTIONS:
            return {"go": "respond"}
        # A tool that lacks a detail tells the model to ask for it. Here there is no model.
        done = (last.call.name, arguments(last.call))
        return self._ask(rt, self._agent.what_it_lacked(rt.part or rt.text, done, question))

    async def _second_half(self, rt: TurnRuntime) -> TurnState:
        """ "Open Notepad and write a list": the first half is done, and Notepad is the window in
        front now, so this is the moment to read the second. What no rule knows, the model goes on
        with: it sees what was done, as if it had done that itself."""
        agent, last = self._agent, rt.last
        words, rt.rest = rt.rest, ""
        assert last is not None
        if last.decision not in (Decision.AUTO, Decision.CONFIRMED):
            return {"go": "respond"}  # you said no, so nothing else happens either
        agent.moment.over(rt.part, rt.outcomes[rt.noted :], by_rule=True, goes_on=rt.noted > 0)
        rt.noted, rt.part = len(rt.outcomes), words
        settings = agent.settings.router
        routed, _ = await route(
            agent.route_request(words), settings.pipeline, settings.stage_timeout_ms, second=True
        )
        if last.result.ok and last.call.name in ANSWERS:
            rt.answers.append(_own_words(last))
        if routed is not None and _can_follow(routed, last):
            rt.told.append(_own_words(last))
            return self._begin(rt, routed)
        rt.handed = words if last.result.ok else ""
        return {"handled_by": AGENT, "go": "think"}

    async def respond(self, state: TurnState, runtime: Any) -> TurnState:
        rt: TurnRuntime = runtime.context
        await self._enter(rt, "respond")
        written = state.get("reply")
        if written is not None:  # the model's own words, which are about the last half
            return {"reply": _as_one([*rt.answers, written])} if rt.answers else {}
        # A fast path turn: the tools' own words are the answer.
        text = _as_one([*rt.told, _own_words(rt.last) if rt.last is not None else DONE])
        self._agent.conversation.append({"role": "assistant", "content": text})
        return {"reply": text, "status": "ok"}

    # What a rule found

    def _begin(self, rt: TurnRuntime, routed: Routed) -> TurnState:
        meant = routed.meant or Meant(calls=((routed.name, arguments_of(routed)),))
        rt.ctx.handled_by = routed.stage
        if meant.rest:
            rt.part, rt.rest = meant.half, meant.rest
        if meant.question:
            return self._ask(rt, meant, routed.stage)
        if meant.reply:
            self._agent.conversation.append({"role": "assistant", "content": meant.reply})
            return {
                "reply": meant.reply,
                "status": "ok",
                "handled_by": routed.stage,
                "go": "respond",
            }
        if routed.meant is not None and not (meant.rest and routed.stage != "follow_up"):
            self._agent.read_as(rt.ctx, meant)
        stage = routed.stage
        if meant.request:  # the model takes it from here, and never one in the cloud
            stage = rt.ctx.handled_by = AGENT
        if not meant.calls:
            return {"handled_by": stage, "go": "think"}
        self._propose(rt, meant.calls)
        return {"handled_by": stage, "go": "guard"}

    def _ask(self, rt: TurnRuntime, meant: Meant, stage: str | None = None) -> TurnState:
        rt.asked, rt.questions = meant, rt.questions + 1
        options = {"options": list(meant.options)} if meant.options else {}
        self._propose(rt, (("ask_user", {"question": meant.question, **options}),))
        return {"go": "guard", "handled_by": stage or rt.ctx.handled_by}

    async def _answered(self, rt: TurnRuntime, asked: Meant, last: CallOutcome) -> TurnState:
        """Your answer to a question that a rule asked: what it leads to, or else a request of its
        own, or else work for the model, which sees the question and the answer."""
        agent = self._agent
        answer = str((last.result.data or {}).get("answer") or "") if last.result.ok else ""
        if no_answer(answer):
            agent.conversation.append({"role": "assistant", "content": NOTHING_DONE})
            return {"reply": NOTHING_DONE, "status": "ok", "go": "respond"}
        meant = await asked.then(answer) if asked.then is not None else None
        if meant is None or (meant.question and rt.questions >= MAX_QUESTIONS):
            return await self._go_on_with(rt, answer)
        rt.ctx.said = f"{rt.ctx.said} {answer}"
        return self._begin(rt, Routed("follow_up", meant=meant))

    async def _go_on_with(self, rt: TurnRuntime, words: str) -> TurnState:
        """More words of yours in the middle of a turn: a rule may know them, or else the model
        reads them together with the request."""
        agent = self._agent
        rt.cloud = None  # what came before may be private, so the local model goes on
        rt.ctx.said = f"{rt.ctx.said} {words}"
        settings = agent.settings.router
        routed, _ = await route(
            agent.route_request(words), settings.pipeline, settings.stage_timeout_ms
        )
        if routed is None or (routed.meant is not None and routed.meant.question):
            whole = Meant(request=f"{rt.text}. {words}", note=f'(And then they said: "{words}".)')
            routed = Routed("follow_up", meant=whole)
        return self._begin(rt, routed)

    def _propose(self, rt: TurnRuntime, calls: tuple[Call, ...]) -> None:
        first, rt.step = len(rt.outcomes), None
        rt.proposed = [
            ToolCall(f"fast_{rt.turn_id}_{first + n}", *as_json(call))
            for n, call in enumerate(calls)
        ]
        self._agent.conversation.append(
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [call.as_message_part() for call in rt.proposed],
            }
        )

    # Helpers

    async def _think_cloud(self, rt: TurnRuntime) -> TurnState | None:
        """The cloud's answer, a cloud tool step, or None to hand the turn to the local model."""
        agent = self._agent
        cloud = rt.cloud
        assert cloud is not None
        assert agent.router is not None
        limits = agent.settings.agent
        while (model := cloud.model) is not None:
            if cloud.steps >= limits.max_iterations:
                return None  # out of steps: let the local model try
            try:
                reply = await model.complete(
                    cloud.messages, cloud.schemas, private=cloud.flags.private
                )
                if not reply.tool_calls and not reply.text.strip():
                    raise LLMError("an empty reply")
            except LLMError as exc:
                agent.router.failed(model, str(exc))
                cloud.next_provider()
                continue
            except PrivacyViolation as exc:
                log.warning("Cloud turn refused: %s", exc)
                return None
            agent.router.succeeded(model, reply)
            cloud.steps += 1
            rt.add_time("llm_ms", reply.latency_ms)
            calls = reply.tool_calls[: limits.max_tool_calls_per_step]
            await self._replied(rt, reply, len(calls))
            if not calls:
                text = reply.text.strip()
                agent.conversation.append({"role": "assistant", "content": text})
                rt.model = reply.model
                rt.ctx.handled_by = CLOUD
                return {
                    "reply": text,
                    "status": "ok",
                    "step": cloud.steps,
                    "handled_by": CLOUD,
                    "go": "respond",
                }
            if any(call.name not in CLOUD_TOOLS for call in calls):
                log.info("The cloud model wanted a local tool; answering locally")
                return None
            cloud.messages.append(
                {
                    "role": "assistant",
                    "content": reply.text,
                    "tool_calls": [call.as_message_part() for call in calls],
                }
            )
            rt.ctx.handled_by = CLOUD
            rt.proposed = calls
            return {"go": "guard"}
        return None

    async def _complete(
        self, messages: list[dict[str, Any]], schemas: list[dict[str, Any]], rt: TurnRuntime
    ) -> LLMReply:
        llm = self._agent.llm
        stream = getattr(llm, "stream", None)
        if rt.speech is None or stream is None:
            reply: LLMReply = await llm.complete(messages, schemas)
        else:
            speech = rt.speech

            def on_text(delta: str) -> None:
                rt.times.setdefault("first_token_ms", rt.since_start_ms())
                speech.feed(delta)

            reply = await stream(messages, schemas, on_text=on_text)
        rt.add_time("llm_ms", reply.latency_ms)
        return reply

    async def _replied(self, rt: TurnRuntime, reply: LLMReply, calls: int) -> None:
        await self._agent.bus.publish(
            ModelReplied(
                turn_id=rt.turn_id, model=reply.model, latency_ms=reply.latency_ms, tool_calls=calls
            )
        )

    async def _settle(
        self, rt: TurnRuntime, outcome: CallOutcome, checked: Checked | None = None
    ) -> None:
        """Audit a finished call and hand its result to whichever model asked for it."""
        agent = self._agent
        rt.outcomes.append(outcome)
        rt.last, rt.running = outcome, None
        rt.missed = rt.missed or not outcome.result.ok
        if checked is not None:
            rt.guard.settled(checked, outcome)
        await agent.executor.finish(outcome, rt.ctx)
        message = {
            "role": "tool",
            "tool_call_id": outcome.call.id,
            "content": outcome.model_content(agent.settings.agent.max_tool_result_chars),
        }
        if rt.cloud is not None:
            rt.cloud.messages.append(message)
            rt.cloud.flags = ContextFlags(
                private=rt.cloud.flags.private or outcome.flags.private,
                untrusted=rt.cloud.flags.untrusted or outcome.flags.untrusted,
            )
        else:
            agent.conversation.append(message)
            agent.call_flags[outcome.call.id] = outcome.flags

    async def _tell(self, rt: TurnRuntime, queue: list[str], now: Gated | None = None) -> None:
        """The steps of a request that takes several tools: done, running, and still to come. A
        tool that has steps of its own (operate_app) tells those while it runs."""
        coming = [rt.checked[call_id] for call_id in queue]
        steps = [
            *rt.did,
            *([_in_words(now)] if now is not None and now.tool.name not in NO_STEPS else []),
            *(in_short(c.tool.name, c.args) for c in coming if c.tool.name not in NO_STEPS),
        ]
        if len(steps) > 1:
            await tell(rt.ctx, steps, len(rt.did))

    def _flags(self, rt: TurnRuntime) -> ContextFlags:
        return rt.cloud.flags if rt.cloud is not None else self._agent.context_flags()

    async def _enter(self, rt: TurnRuntime, node: str) -> None:
        await self._agent.bus.publish(
            AgentStateChanged(turn_id=rt.turn_id, node=node, state=NODE_STATES[node])
        )


def arguments_of(routed: Routed) -> dict[str, Any]:
    found = json.loads(routed.arguments or "{}")
    return found if isinstance(found, dict) else {}


def _can_follow(routed: Routed, last: CallOutcome) -> bool:
    """Whether a rule's second half can be done as it is. When the first failed, or what it opened
    is not in front, nothing may be typed or clicked in the window that is there instead."""
    done = last.result.data or {}
    if last.result.ok and ("opened" not in done or done.get("in_front")):
        return True
    calls = routed.meant.calls if routed.meant else ((routed.name, arguments_of(routed)),)
    return bool(calls) and all(name in CLOSED and "app" not in args for name, args in calls)


def _own_words(outcome: CallOutcome) -> str:
    """What the tool says about it. A refusal's text is written for a model ("reply with exactly
    ..."), so there the short line is ours."""
    said = _FAST_REFUSALS.get(outcome.decision) or outcome.result.speech or outcome.result.error
    return said or DONE


def _as_one(told: list[str]) -> str:
    """What the parts of one sentence had to say, one after the other. "Done. Done." is "Done."."""
    parts = [text.strip() for text in dict.fromkeys(told) if text.strip()]
    if len(parts) < 2:
        return "".join(parts)
    parts = [text for text in parts if text != DONE] or [DONE]
    return " ".join(text if text[-1] in ".!?" else f"{text}." for text in parts)


def _in_words(gated: Gated) -> str:
    if gated.tool.prepare_fn is None:  # its summary is only the call, written out
        return in_short(gated.tool.name, gated.prepared.args)
    return gated.prepared.summary


def _go(state: TurnState) -> str:
    return state["go"]


def _after_call(state: TurnState) -> str:
    if state.get("queue"):
        return "gate"
    if state.get("handled_by") in FAST_STAGES:
        return "follow_up"
    return "think"


def _after_execute(state: TurnState) -> str:
    verdict = state.get("verdict")
    if verdict == "said":
        return "respond"
    return "guard" if verdict == "next" else _after_call(state)


def _after_gate(state: TurnState) -> str:
    verdict = state.get("verdict")
    if verdict == "confirm":
        return "await_confirmation"
    if verdict == "run":
        return "execute"
    return _after_call(state)


def _after_answer(state: TurnState) -> str:
    verdict = state.get("verdict")
    if verdict == "changed":
        return "follow_up"
    if verdict == "said":
        return "respond"
    return "execute" if verdict == "run" else _after_call(state)
