"""Bluetooth, Wi-Fi, the microphone, and the camera."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from jarvis.core.everyday import everyday_call
from jarvis.platform import media
from jarvis.platform.camera import CameraError
from jarvis.tools.system.switches import as_kind
from tests.conftest import FakeChannel, FakeSwitches, FakeTTS, MakeApp


@pytest.mark.parametrize(
    ("said", "tool", "args"),
    [
        ("turn on bluetooth", "set_wireless", {"which": "bluetooth", "on": True}),
        ("switch bluetooth off", "set_wireless", {"which": "bluetooth", "on": False}),
        ("turn off my wi-fi", "set_wireless", {"which": "wifi", "on": False}),
        ("disable the wifi", "set_wireless", {"which": "wifi", "on": False}),
        ("is bluetooth on", "set_wireless", {"which": "bluetooth"}),
        ("mute my microphone", "set_microphone", {"on": False}),
        ("turn off the mic", "set_microphone", {"on": False}),
        ("turn my mic back on", "set_microphone", {"on": True}),
        ("microphone on", "set_microphone", {"on": True}),
        ("unmute my mic", "set_microphone", {"on": True}),
        ("take a photo", "take_photo", {}),
        ("take a selfie", "take_photo", {}),
        ("show me the lyrics", "show_lyrics", {}),
        ("no more lyrics", "show_lyrics", {"on": False}),
    ],
)
async def test_said_in_one_breath(
    make_app: MakeApp, said: str, tool: str, args: dict[str, object]
) -> None:
    assert everyday_call(said, datetime.now()) == (tool, args)


@pytest.mark.parametrize(
    "said",
    [
        "open bluetooth settings",
        "mute",
        "take a photo of the whiteboard and email it to ravi",
        "turn on the bluetooth speaker in the kitchen",
        "mute the mic in teams",
    ],
)
def test_more_than_a_switch(said: str) -> None:
    found = everyday_call(said, datetime.now())
    assert found is None or found[0] not in ("set_wireless", "set_microphone", "take_photo")


@pytest.mark.parametrize(
    ("word", "kind"),
    [("Wi-Fi", "wifi"), ("wi fi", "wifi"), ("WLAN", "wifi"), ("Blue tooth", "bluetooth"), (3, 3)],
)
def test_as_kind(word: object, kind: object) -> None:
    assert as_kind(word) == kind


async def test_bluetooth_needs_no_question(make_app: MakeApp, switches: FakeSwitches) -> None:
    h = make_app([])
    assert (await h.app.agent.run_turn("turn on bluetooth")).text == "Bluetooth is on."
    assert switches.radios["bluetooth"]
    assert (await h.app.agent.run_turn("turn on bluetooth")).text == "Bluetooth is already on."
    assert (await h.app.agent.run_turn("is bluetooth on")).text == "Bluetooth is on."
    assert h.channel.requests == []


@pytest.mark.parametrize("yes", [True, False])
async def test_wifi_off_asks_first(make_app: MakeApp, switches: FakeSwitches, yes: bool) -> None:
    h = make_app([], channel=FakeChannel(confirm=yes))
    await h.app.agent.run_turn("turn off wifi")
    assert len(h.channel.requests) == 1
    assert switches.radios["wifi"] is not yes
    h.channel.requests.clear()
    await h.app.agent.run_turn("turn on wifi")
    assert h.channel.requests == []
    assert switches.radios["wifi"]


async def test_a_switch_that_is_not_there_or_refuses(
    make_app: MakeApp, switches: FakeSwitches
) -> None:
    h = make_app([])
    switches.refuses = "Windows refused."
    assert "Windows refused" in (await h.app.agent.run_turn("turn on bluetooth")).text
    del switches.radios["bluetooth"]
    assert "no Bluetooth" in (await h.app.agent.run_turn("turn on bluetooth")).text


async def test_the_microphone(make_app: MakeApp, switches: FakeSwitches) -> None:
    h = make_app([])
    said = (await h.app.agent.run_turn("mute my microphone")).text
    assert switches.mic_off
    assert "can't hear you either" in said
    await h.app.agent.run_turn("microphone on")
    assert not switches.mic_off
    switches.microphones = 0
    assert "can't find a microphone" in (await h.app.agent.run_turn("mute my microphone")).text


async def test_a_photo_asks_counts_down_and_is_saved(
    make_app: MakeApp, switches: FakeSwitches
) -> None:
    h = make_app([])
    said = (await h.app.agent.run_turn("take a photo")).text
    assert "Pictures" in said
    assert [c.summary for c in h.channel.requests] == ["Take a photo with the camera"]
    assert isinstance(h.app.services.tts, FakeTTS)
    assert "Three. Two. One." in h.app.services.tts.spoken
    assert len(switches.photos) == 1
    assert switches.photos[0].suffix == ".jpg"


async def test_no_photo_without_a_yes_or_a_camera(
    make_app: MakeApp, switches: FakeSwitches
) -> None:
    h = make_app([], channel=FakeChannel(confirm=False))
    await h.app.agent.run_turn("take a photo")
    assert switches.photos == []
    switches.camera = CameraError("I can't reach a camera. Is one connected and free?")
    h = make_app([])
    assert "can't reach a camera" in (await h.app.agent.run_turn("take a photo")).text


def session(status: int, at_s: float, told: datetime) -> SimpleNamespace:
    line = SimpleNamespace(position=timedelta(seconds=at_s), last_updated_time=told)
    return SimpleNamespace(
        get_timeline_properties=lambda: line,
        get_playback_info=lambda: SimpleNamespace(playback_status=status),
    )


def test_where_in_the_song_we_are() -> None:
    now = datetime(2027, 1, 4, 12, 0, tzinfo=UTC)
    earlier = now - timedelta(seconds=7)
    assert media._position(session(4, 30, earlier), now) == 37
    assert media._position(session(5, 30, earlier), now) == 30  # paused
    assert media._position(session(4, 0, datetime(1601, 1, 1, tzinfo=UTC)), now) == 0
