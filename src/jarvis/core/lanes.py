"""Several things at once (ADR-176): each task that runs has a lane of its own.

A lane is one conversation with its own note of the moment. What you say goes to the one in front.
When you give the next command while a longer task runs there, that task steps aside: it goes on in
its lane, and a new one takes the front, which knows everything said before it. When the task is
done, its part of the conversation goes back to the front, so that "what did it say" and "undo
that" work afterwards.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, TypeVar

from jarvis.core.channel import ConfirmationRequest, UserChannel, said_instead
from jarvis.core.follow_up import Meant
from jarvis.core.moment import Moment
from jarvis.tools.base import ContextFlags

Message = dict[str, Any]
T = TypeVar("T")
STILL_ON_IT = "I'm working on that in the background. The answer comes when it is done."
NAME_WORDS = 7


def called(request: str) -> str:
    """What a task is called when Jarvis speaks about it: how you asked for it."""
    words = request.split()
    short = " ".join(words[:NAME_WORDS]).rstrip(".,!?")
    return f"{short} ..." if len(words) > NAME_WORDS else short


@dataclass(eq=False)
class Lane:
    conversation: list[Message] = field(default_factory=list)  # as the local model sees it
    call_flags: dict[str, ContextFlags] = field(default_factory=dict)  # what each result added
    moment: Moment = field(default_factory=Moment)  # what was done last, and stopped (ADR-147)
    read_as: Meant = field(default_factory=Meant)  # what the request is read as
    relevant: list[str] = field(default_factory=list)  # memories that fit it (ADR-065)
    offer_pending: bool = False  # the last reply offered the briefing (ADR-066)

    # The turn that runs in it
    running: bool = False
    stopped: bool = False  # before its task was there to be cancelled
    task: asyncio.Task[Any] | None = None
    loop: asyncio.AbstractEventLoop | None = None
    turn_id: str = ""
    words: str = ""
    began: float = 0.0
    first: Message | None = None  # your request, where its part of the conversation begins
    hush: Callable[[], bool] = lambda: True  # say nothing before the end; False: too late
    answers: Callable[[], bool] = lambda: False  # it is being read out already
    over: asyncio.Event = field(default_factory=asyncio.Event)
    aside: bool = False
    note: tuple[Message, Message] | None = None  # what stands for it in the lane in front

    @property
    def name(self) -> str:
        return called(self.words)

    @property
    def seconds(self) -> float:
        return time.perf_counter() - self.began

    def cancel(self) -> bool:
        """Safe from any thread. False when nothing runs."""
        if not self.running:
            return False
        if self.task is None or self.loop is None:
            self.stopped = True
        else:
            self.loop.call_soon_threadsafe(self.task.cancel)
        return True

    def start(self) -> int:
        """Where the running turn begins in the conversation. Not a number to keep: a task that
        comes back from the side goes in before it."""
        for at, message in enumerate(self.conversation):
            if message is self.first:
                return at
        return len(self.conversation)

    def next(self) -> Lane:
        """A lane for what you say now. It knows what was said before this one's task began."""
        assert self.first is not None
        lane = Lane(
            conversation=self.conversation[: self.start()],
            call_flags=dict(self.call_flags),
            moment=self.moment.copy(),
        )
        self.aside = True
        self.note = (dict(self.first), {"role": "assistant", "content": STILL_ON_IT})
        lane.conversation += self.note
        return lane

    def back_to(self, front: Lane, *, forget: bool = False) -> None:
        """It is done: the real thing takes the place of its note. `forget`: what came before it
        was deleted, and must not stay in the conversation."""
        if self.note is None:
            return
        stands = [at for at, m in enumerate(front.conversation) if m is self.note[0]]
        if stands:  # otherwise it is so long ago that it has been left out since
            at = stands[0]
            mine = self.conversation[self.start() :]
            front.conversation[0 if forget else at : at + 2] = mine
            ids = {m["tool_call_id"] for m in mine if m["role"] == "tool"}
            front.call_flags |= {k: v for k, v in self.call_flags.items() if k in ids}


# The lane of the turn this code belongs to, and which turn that was: what a tool started in the
# background long ago is not part of the turn that runs in the lane now.
current: ContextVar[tuple[Lane, str] | None] = ContextVar("jarvis_lane", default=None)


class TurnChannel:
    """The way one turn asks you something. Two tasks never ask at the same time, or a yes could
    go to the wrong one; and one that runs in the background waits until you are not in the middle
    of something else."""

    def __init__(
        self, inner: UserChannel, lane: Lane, asking: asyncio.Lock, quiet: Callable[[], Any]
    ) -> None:
        self._inner, self._lane, self._asking, self._quiet = inner, lane, asking, quiet
        self._name = ""
        self.said_instead = ""

    @property
    def name(self) -> str:
        return self._name or self._inner.name

    async def ready(self) -> None:
        if self._lane.aside:
            await self._quiet()

    async def confirm(self, request: ConfirmationRequest) -> bool:
        return await self._ask(lambda: self._inner.confirm(request))

    async def ask(self, question: str, options: Sequence[str] | None = None) -> str:
        await self.ready()
        if self._lane.aside:
            question = f'About "{self._lane.name}": {question}'
        return await self._ask(lambda: self._inner.ask(question, options))

    async def _ask(self, ask: Callable[[], Awaitable[T]]) -> T:
        async with self._asking:
            answer = await ask()
            # Read at once: the next question may be somebody else's.
            self._name, self.said_instead = self._inner.name, said_instead(self._inner)
            return answer
