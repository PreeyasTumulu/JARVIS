"""The app of a longer request opens while you are still talking (ADR-179).

"Open Notepad and write that the meeting moved to Friday": after "open Notepad and" the first step
is certain, and it is also the slowest, because a program takes a second or two to start. So it
starts then. The request itself runs as always once you have finished, finds the app open, and
switches to it, so nothing about it changes except how long you wait.

Only opening an app is done early: it changes nothing of yours, and it is undone by closing a
window. It goes through the policy gate like every call, and when that would ask you something,
nothing happens until you have finished.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from collections.abc import Awaitable, Callable, Sequence
from typing import TYPE_CHECKING

from jarvis.core.channel import ConfirmationRequest
from jarvis.llm.types import ToolCall
from jarvis.tools.base import Risk
from jarvis.tools.policy import app_risk
from jarvis.voice.phrases import polite_start, strip_wake_word

if TYPE_CHECKING:
    from jarvis.core.agent import Agent

log = logging.getLogger(__name__)

TWICE = 2  # words on their way can still change: this many looks have to agree
AFTER = 4  # only the last words change, so with this many after the app one look is enough
_FIRST = re.compile(
    r"^(?:open(?: up)?|launch|start|go to|switch to|in) (?:the |my )?"
    r"(?P<app>[\w.+#-]+(?: [\w.+#-]+){0,2}?)"
    r"(?: app)?(?:,? (?:and then|then|and) |, )(?=\w)",
    re.I,
)


class Nobody:
    """A channel without anybody: every question is a no, because you are talking."""

    name = "head start"

    async def confirm(self, request: ConfirmationRequest) -> bool:
        return False

    async def ask(self, question: str, options: Sequence[str] | None = None) -> str:
        return ""


def first_app(words: str) -> tuple[str, int]:
    """What is opened first in a request that goes on, and how many words follow: "notepad" and 2
    in "open notepad and write th"."""
    said = polite_start(strip_wake_word(" ".join(words.split())))
    match = _FIRST.match(said)
    return (match["app"].casefold(), len(said[match.end() :].split())) if match else ("", 0)


class HeadStart:
    def __init__(self, agent: Agent) -> None:
        self._agent = agent
        self.begin()

    def begin(self) -> None:
        """You start to say something new."""
        self._name, self._looks, self._done = "", 0, False

    async def words(self, text: str, yours: Callable[[], Awaitable[bool]]) -> None:
        """What was said so far. `yours` tells whether it is your voice, if Jarvis knows it."""
        if await self._opened(text, yours):
            log.info("Opened an app before the sentence was over")

    async def _opened(self, text: str, yours: Callable[[], Awaitable[bool]]) -> bool:
        if self._done:
            return False
        name, after = first_app(text)
        self._looks = self._looks + 1 if name and name == self._name else 1
        self._name = name
        sure = self._looks >= TWICE or after >= AFTER
        if not name or not sure or self._agent.busy:
            return False
        if not await yours() or self._done:  # a little more speech may tell
            return False
        self._done = True  # one try for each request, whatever comes of it
        services = self._agent.services
        entry = await services.apps.named(name)
        if entry is None or entry.web_app:  # a page would open twice
            return False
        if app_risk(entry.name, self._agent.settings.safety)[0] is not Risk.SAFE:
            return False
        call = ToolCall(
            f"early_{uuid.uuid4().hex[:8]}", "open_app", json.dumps({"name": entry.name})
        )
        outcome = await self._agent.run_call(call, Nobody(), "head start")
        return outcome.result.ok
