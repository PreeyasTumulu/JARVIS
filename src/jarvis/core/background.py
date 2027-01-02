"""Work beside the commands. An error in it is written down, and what has to go on goes on.

A task keeps its error to itself until somebody asks, and nobody asked before Jarvis ended. One
"database is locked" stopped the reminders that way: no timer and no alarm rang again until the
next start.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Coroutine
from typing import Any

log = logging.getLogger(__name__)

AGAIN_S = 5.0

_held: set[asyncio.Task[Any]] = set()  # Python forgets a running task that nobody holds


def _start(work: Coroutine[Any, Any, None], name: str) -> asyncio.Task[None]:
    task = asyncio.create_task(work, name=name)
    _held.add(task)
    task.add_done_callback(_held.discard)
    return task


def keep_running(work: Callable[[], Awaitable[object]], name: str) -> asyncio.Task[None]:
    """For as long as Jarvis runs: after an error it starts again."""

    async def keep() -> None:
        while True:
            try:
                await work()
                return
            except Exception:
                log.exception("An error ended the work on %s; it starts again", name)
            await asyncio.sleep(AGAIN_S)

    return _start(keep(), name)


def once(work: Awaitable[object], name: str) -> asyncio.Task[None]:
    """Something that is done beside the rest."""

    async def do() -> None:
        try:
            await work
        except Exception:
            log.exception("An error ended the work on %s", name)

    return _start(do(), name)
