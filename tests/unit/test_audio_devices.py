"""Opening, closing, and listing audio devices at the same time (ADR-140).

PortAudio frees every open stream when it lists the devices again. Closing one of those afterwards
frees it twice, and Windows ends the whole program. The fake here notices that instead.
"""

from __future__ import annotations

import asyncio
import sys
import threading
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from jarvis.voice import audio


class FakePortAudio:
    def __init__(self) -> None:
        self.open: list[Any] = []
        self.freed_twice = 0
        self.refreshes = 0
        self.writing = threading.Event()
        self.carry_on = threading.Event()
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

            def abort(self) -> None: ...

            def write(self, block: Any) -> None:
                library.writing.set()
                assert library.carry_on.wait(5)

            def close(self) -> None:
                if self in library.open:
                    library.open.remove(self)
                else:
                    library.freed_twice += 1

            def __enter__(self) -> Any:
                self.start()
                return self

            def __exit__(self, *exc: object) -> None:
                self.stop()
                self.close()

        self.module = SimpleNamespace(
            InputStream=Stream,
            OutputStream=Stream,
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


SOUND = np.zeros(100, dtype=np.int16)


def speak(library: FakePortAudio) -> threading.Thread:
    thread = threading.Thread(target=audio.AudioPlayer().play, args=(SOUND, 22_050))
    thread.start()
    assert library.writing.wait(5)
    return thread


def test_the_device_list_waits_while_jarvis_speaks(library: FakePortAudio) -> None:
    speaking = speak(library)
    assert audio.refresh_devices() is False
    library.carry_on.set()
    speaking.join(5)
    assert (library.refreshes, library.freed_twice, library.open) == (0, 0, [])
    assert audio.refresh_devices() is True
    assert library.refreshes == 1


async def test_the_microphone_comes_back_while_jarvis_speaks(library: FakePortAudio) -> None:
    mic = audio.MicStream()
    await mic.start()
    speaking = speak(library)
    await mic.restart()
    assert mic.active
    library.carry_on.set()
    await asyncio.to_thread(speaking.join, 5)
    await mic.stop()
    assert (library.freed_twice, library.open) == (0, [])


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
