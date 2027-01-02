"""The first minute (ADR-175): Jarvis greets you once, and then the notch shows three things to say,
one after the other. Each is ticked off when it has really happened, whatever you do in between.

The three need no language model, which may still be loading at the first start, and no account:
one answers, one opens something, and one stays on the screen and comes back by itself.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol

from jarvis.core.events import Event, GuideChanged, ToolCallFinished
from jarvis.storage.repositories import Preferences

log = logging.getLogger(__name__)

SHOWN = "hello.shown"
WAITS_S = 180.0  # nobody tries anything any more: the notch closes, and nothing is lost
VOICE_AFTER_S = 1.1  # the word is on the screen when it is said
SETTLE_S = 20.0
GREETING = "Hello. I'm Jarvis. I live up here, at the top of your screen."
FIRST = "Try me. The words are at the top of your screen."
ALL_DONE = (
    "That's how it works. You can say most things in your own words. "
    'Say "show me around" to see this again.'
)
ABILITIES = (
    "I open apps and websites, set timers and reminders, play music, look things up, read and "
    "answer your messages, work inside your apps, and type what you say."
)


@dataclass(frozen=True)
class Try:
    say: str
    tools: frozenset[str]  # any of these, and it has worked


TRIES = (
    Try("What time is it?", frozenset({"tell_time"})),
    Try("Open YouTube", frozenset({"open_url", "play_youtube", "browser_open"})),
    Try("Set a timer for one minute", frozenset({"set_timer"})),
)


class Greeter(Protocol):
    """The notch (notch/presence.py)."""

    async def greet(self) -> bool:
        """Play the hello. False when it cannot be seen now: a film or a game fills the screen."""
        ...


class FirstHello:
    def __init__(
        self,
        publish: Callable[[Event], Awaitable[None]],
        say: Callable[[str], Awaitable[None]],
        how: Callable[[], str],
        *,
        greeter: Greeter | None = None,
        prefs: Preferences | None = None,
        free: Callable[[], bool] = lambda: True,
    ) -> None:
        self._publish, self._say = publish, say
        self._how = how  # "Hold Ctrl + Alt + J and say", as it is set up here
        self._greeter = greeter
        self._prefs = prefs
        self._free = free  # nothing is going on that the hello would talk over
        self._left: list[Try] = []
        self._moved = asyncio.Event()
        self._skipped = False
        self._task: asyncio.Task[None] | None = None

    def on_event(self, event: Event) -> None:
        """Event bus subscriber."""
        if isinstance(event, ToolCallFinished) and event.ok and self._left:
            left = [one for one in self._left if event.tool not in one.tools]
            if len(left) < len(self._left):
                self._left = left
                self._moved.set()

    async def first(self) -> bool:
        """At the start of Jarvis: once ever. False when somebody pressed Skip, and so wants no
        more questions now."""
        if self._prefs is None or self._prefs.get(SHOWN, False) or not self._free():
            return True
        if not await self._greet():
            return True  # another time
        self._prefs.set(SHOWN, True)
        await self._guide()
        return not self._skipped

    def again(self, greet: bool) -> None:
        """You asked for it. It begins once the answer to that is out."""
        self.stop()
        self._task = asyncio.create_task(self._again(greet), name="show-around")

    def skip(self) -> None:
        self._skipped = True
        self._moved.set()

    def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            self._task = None

    async def _again(self, greet: bool) -> None:
        for _ in range(round(SETTLE_S / 0.2)):  # the answer is still being said
            await asyncio.sleep(0.2)
            if self._free():
                break
        if greet:
            await self._greet()
        await self._guide()

    async def _greet(self) -> bool:
        if self._greeter is not None:
            shows = asyncio.create_task(self._greeter.greet())
            await asyncio.wait({shows}, timeout=VOICE_AFTER_S)
            if shows.done() and not shows.result():
                return False
            await self._say(GREETING)
            await shows
        else:
            await self._say(GREETING)
        await self._say(FIRST)
        return True

    async def _guide(self) -> None:
        self._left, self._skipped = list(TRIES), False
        finished = False
        try:
            while self._left and not self._skipped:
                self._moved.clear()
                at = len(TRIES) - len(self._left) + 1
                now = GuideChanged(self._left[0].say, at, len(TRIES), self._how())
                await self._publish(now)
                async with asyncio.timeout(WAITS_S):
                    await self._moved.wait()
            finished = not self._skipped
        except TimeoutError:
            log.info("The three things to try were left after %d", len(TRIES) - len(self._left))
        finally:
            self._left = []
            await self._publish(GuideChanged("", 0, 0, ""))
        if finished:
            await self._say(ALL_DONE)


def how_to_talk(hotkey: str, *, wake: bool, hands_free: bool) -> str:
    """The line above the words to say."""
    if hands_free:
        return "Just say"
    if wake:
        return 'Say "Hey Jarvis", then'
    keys = " + ".join(part.strip().capitalize() for part in hotkey.split("+"))
    return f"Hold {keys} and say"
