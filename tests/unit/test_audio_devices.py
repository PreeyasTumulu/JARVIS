"""Opening, closing, and listing audio devices at the same time (ADR-140).

PortAudio frees every open stream when it lists the devices again. Closing one of those afterwards
frees it twice, and Windows ends the whole program. The fake here notices that instead.
"""

from __future__ import annotations

import sys
from types import SimpleNamespace
from typing import Any

import pytest

from jarvis.voice import audio


class FakePortAudio:
    def __init__(self) -> None:
        self.open: list[Any] = []
        self.freed_twice = 0
        self.refreshes = 0
        self.refuse_to_start = False
        library = self

        class Stream:
            latency = 0.1

            def __init__(self, **settings: Any) -> None:
                library.open.append(self)

            def start(self) -> None:
                if library.refuse_to_start:
                    raise OSError("the device is in use")

            def stop(self) -> None: ...

            def close(self) -> None:
                if self in library.open:
                    library.open.remove(self)
                else:
                    library.freed_twice += 1

        self.module = SimpleNamespace(
            InputStream=Stream,
            _terminate=self.terminate,
            _initialize=lambda: None,
        )

    def terminate(self) -> None:
        self.refreshes += 1
        self.open.clear()


@pytest.fixture
def library(monkeypatch: pytest.MonkeyPatch) -> FakePortAudio:
    fake = FakePortAudio()
    monkeypatch.setitem(sys.modules, "sounddevice", fake.module)
    return fake


async def test_the_device_list_waits_while_a_microphone_is_open(library: FakePortAudio) -> None:
    notes, mic = audio.MicStream(), audio.MicStream()
    await notes.start()
    assert audio.refresh_devices() is False
    await mic.start()
    await mic.restart()
    assert mic.active
    await mic.stop()
    await notes.stop()
    assert (library.refreshes, library.freed_twice, library.open) == (0, 0, [])
    assert audio.refresh_devices() is True
    assert library.refreshes == 1


async def test_a_quiet_restart_lists_the_devices_again(library: FakePortAudio) -> None:
    mic = audio.MicStream()
    await mic.start()
    await mic.restart()
    assert (library.refreshes, len(library.open)) == (1, 1)
    await mic.stop()


async def test_a_microphone_that_does_not_start_is_let_go(library: FakePortAudio) -> None:
    library.refuse_to_start = True
    mic = audio.MicStream()
    with pytest.raises(OSError, match="in use"):
        await mic.start()
    assert not mic.active
    assert library.open == []
    assert audio.refresh_devices() is True  # nothing is left behind that would block it
