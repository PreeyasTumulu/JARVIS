"""Work beside the commands goes on after an error, and the error is written down."""

from __future__ import annotations

import asyncio
import logging

import pytest

from jarvis.core import background
from jarvis.core.background import keep_running, once


@pytest.fixture(autouse=True)
def soon(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(background, "AGAIN_S", 0.0)


async def test_what_has_to_go_on_starts_again(caplog: pytest.LogCaptureFixture) -> None:
    tries = 0

    async def watch() -> None:
        nonlocal tries
        tries += 1
        if tries < 3:
            raise RuntimeError("database is locked")

    with caplog.at_level(logging.ERROR):
        await asyncio.wait_for(keep_running(watch, "reminders"), 2)
    assert tries == 3
    assert caplog.text.count("An error ended the work on reminders; it starts again") == 2
    assert "database is locked" in caplog.text


async def test_it_ends_with_jarvis() -> None:
    async def watch() -> None:
        await asyncio.Event().wait()

    task = keep_running(watch, "names")
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


async def test_an_error_while_starting_is_written_down(caplog: pytest.LogCaptureFixture) -> None:
    async def start() -> None:
        raise OSError("port in use")

    with caplog.at_level(logging.ERROR):
        await once(start(), "the phone link")
    assert "An error ended the work on the phone link" in caplog.text
    assert "port in use" in caplog.text


async def test_work_that_nobody_holds_is_not_lost() -> None:
    done = asyncio.Event()

    async def work() -> None:
        await asyncio.sleep(0.01)
        done.set()

    once(work(), "something")
    assert len(background._held) == 1
    await asyncio.wait_for(done.wait(), 2)
    await asyncio.sleep(0)
    assert not background._held
