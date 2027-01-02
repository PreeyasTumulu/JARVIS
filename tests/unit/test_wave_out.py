"""What Jarvis says, handed to Windows as a whole (ADR-204). Windows is played by a fake."""

from __future__ import annotations

import ctypes
import threading
import time
from typing import Any

import numpy as np
import pytest

from jarvis.platform import wave_out
from jarvis.voice import audio
from jarvis.voice.audio import QUIETER, AudioPlayer

RATE = 1000
SOUND = np.full(2 * RATE, 1000, np.int16)


class Windows:
    """Reads the sound from where Jarvis left it, like the real one, and says when it is done."""

    def __init__(self) -> None:
        self.header: Any = None
        self.position = 0
        self.calls: list[str] = []
        self.refuses = 0

    def waveOutOpen(self, *_: Any) -> int:
        self.calls.append("open")
        return self.refuses

    def waveOutPrepareHeader(self, *_: Any) -> int:
        return 0

    def waveOutWrite(self, _: Any, header: Any, size: int) -> int:
        self.calls.append("write")
        self.header = header._obj
        return 0

    def waveOutGetPosition(self, _: Any, at: Any, size: int) -> int:
        at._obj.value[0] = self.position
        return 0

    def waveOutReset(self, *_: Any) -> int:
        self.calls.append("reset")
        return 0

    def waveOutUnprepareHeader(self, *_: Any) -> int:
        return 0

    def waveOutClose(self, *_: Any) -> int:
        self.calls.append("close")
        return 0

    def sound(self) -> np.ndarray:
        count = self.header.length // 2
        return np.array((ctypes.c_int16 * count).from_address(self.header.data))

    def finish(self) -> None:
        self.header.flags |= wave_out.DONE


@pytest.fixture
def windows(monkeypatch: pytest.MonkeyPatch) -> Windows:
    fake = Windows()
    monkeypatch.setattr(wave_out, "_library", lambda: fake)
    return fake


def playing(player: AudioPlayer, windows: Windows) -> tuple[threading.Thread, list[bool]]:
    ended: list[bool] = []
    thread = threading.Thread(target=lambda: ended.append(player.play(SOUND, RATE)), daemon=True)
    thread.start()
    soon(lambda: windows.header is not None)
    return thread, ended


def soon(condition: Any) -> None:
    until = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < until
        time.sleep(0.005)


def test_windows_gets_all_of_it_at_once_and_plays_to_the_end(windows: Windows) -> None:
    thread, ended = playing(AudioPlayer(), windows)
    assert np.array_equal(windows.sound(), SOUND)
    time.sleep(0.05)
    assert ended == []  # not before Windows says so
    windows.finish()
    thread.join(5)
    assert ended == [True]
    assert windows.calls == ["open", "write", "reset", "close"]


def test_stop_cuts_it_off(windows: Windows) -> None:
    player = AudioPlayer()
    thread, ended = playing(player, windows)
    player.stop()
    thread.join(1)
    assert ended == [False]
    assert windows.calls[-2:] == ["reset", "close"]


def test_quieter_and_louder_change_only_what_is_still_to_come(windows: Windows) -> None:
    player = AudioPlayer()
    thread, _ = playing(player, windows)
    windows.position = 500
    player.quieter()
    soon(lambda: windows.sound()[-1] < 1000)
    now = windows.sound()
    assert (now[:501] == 1000).all()
    assert (now[800:] == int(1000 * QUIETER)).all()
    assert abs(np.diff(now.astype(int))).max() < 10  # it fades, and does not jump
    windows.position = 1000
    player.louder()
    soon(lambda: windows.sound()[-1] == 1000)
    assert (windows.sound()[1300:] == 1000).all()
    windows.finish()
    thread.join(5)


def test_speakers_that_are_gone_do_not_keep_it_waiting(
    windows: Windows, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(audio, "LATE_S", -1.9)
    thread, ended = playing(AudioPlayer(), windows)
    thread.join(5)
    assert ended == [True]
    assert windows.calls[-1] == "close"


def test_without_speakers_it_says_so(windows: Windows) -> None:
    windows.refuses = 2
    with pytest.raises(OSError, match="error 2"):
        AudioPlayer().play(SOUND, RATE)
    assert AudioPlayer().play(SOUND[:0], RATE) is True  # nothing to say is no failure
