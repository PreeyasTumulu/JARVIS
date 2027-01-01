"""Light around the screen (ADR-174): when it shines, how it runs, and what draws it. Nothing here
puts a window on the screen."""

from __future__ import annotations

import asyncio
import sys
import time

import pytest

from jarvis.config import NotchSettings
from jarvis.core.events import VoiceStateChanged
from jarvis.notch.edge import BAND, Edge, EdgeCanvas, Glow, Light, Panel, strips
from jarvis.notch.model import NotchModel
from jarvis.notch.presence import Notch, NotchChannel
from jarvis.platform.pixels import picture
from tests.unit.test_notch import FakeCanvas, FakeWindow

PANEL = Panel(860, -60, 1060, 60)
NO_PANEL = Panel(-50, -50, -50, -50)  # it would leave a dark spot


def run(glow: Glow, seconds: float, state: str, level: float = 0.0, allowed: bool = True) -> Light:
    for _ in range(round(seconds * 60)):
        glow.step(1 / 60, state, level, allowed)
    return glow.light()


# When


def test_it_pours_out_when_it_listens_and_drains_when_it_is_over() -> None:
    glow = Glow(3000)
    assert not glow.lit
    early = run(glow, 0.3, "listening").front
    assert 100 < early < 2000
    assert run(glow, 2.5, "listening").front > 3000  # it has met at the bottom
    assert glow.round
    assert run(glow, 0.3, "idle").front < 3000
    run(glow, 2.0, "idle")
    assert not glow.lit


def test_it_stays_while_it_thinks_and_answers_but_neither_brings_it_out() -> None:
    glow = Glow(3000)
    for state in ("thinking", "speaking", "done", "tool", "confirm"):
        run(glow, 1.0, state)
        assert not glow.lit, state
    run(glow, 2.0, "listening")
    run(glow, 2.0, "thinking")
    run(glow, 2.0, "speaking")
    assert glow.on
    run(glow, 2.0, "tool")  # now the screen is what counts
    assert not glow.lit


def test_it_takes_the_colour_of_the_state_and_breathes_with_the_voice() -> None:
    glow = Glow(3000)
    quiet = run(glow, 2.0, "listening")
    loud = run(glow, 1.0, "listening", level=0.9)
    assert quiet.level == 0
    assert loud.level > 0.8
    thinking = run(glow, 2.0, "thinking")
    assert thinking.color != quiet.color
    assert thinking.busy > 0.9


def test_never_around_a_film_or_a_game() -> None:
    glow = Glow(3000)
    run(glow, 1.0, "listening", allowed=False)
    assert not glow.lit


def test_without_animations_it_only_fades() -> None:
    glow = Glow(3000)
    glow.calm = True
    assert run(glow, 0.1, "listening", level=0.9).front >= 3000  # all of it at once
    first = run(glow, 2.0, "listening", level=0.9)
    assert run(glow, 1.0, "listening", level=0.2) == first  # and then it does not move
    run(glow, 1.0, "idle")
    assert not glow.lit


# Its windows


class Paint:
    def __init__(self) -> None:
        self.lights: list[Light] = []
        self.closed = False
        self.fails = False

    def paint(self, light: Light, panel: Panel) -> list[bytes]:
        if self.fails:
            raise OSError("the driver was updated")
        self.lights.append(light)
        return [bytes(s.width * s.height * 4) for s in strips((1920, 1080), 1.0)]

    def close(self) -> None:
        self.closed = True


def edge(paint: Paint | None) -> tuple[Edge, list[FakeWindow]]:
    windows: list[FakeWindow] = []

    def window(name: str, size: tuple[int, int]) -> FakeWindow:
        windows.append(FakeWindow(size, None, True))
        return windows[-1]

    return Edge((1920, 1080), 1.0, window, lambda size, scale: paint), windows


def shine(light: Edge, seconds: float, state: str) -> int:
    """How often it wanted another picture."""
    return sum(light.step(1 / 60, state, 0.5, PANEL) for _ in range(round(seconds * 60)))


def test_the_strips_cover_the_edges_and_nothing_twice() -> None:
    size = (1920, 1080)
    seen = [(s.x, s.y, s.x + s.width, s.y + s.height) for s in strips(size, 1.5)]
    band = round(BAND * 1.5)
    assert seen[0] == (0, 0, 1920, band)
    assert seen[1] == (0, 1080 - band, 1920, 1080)
    assert seen[2] == (0, band, band, 1080 - band)
    assert seen[3] == (1920 - band, band, 1920, 1080 - band)


def test_the_windows_come_and_go_and_rest_costs_nothing() -> None:
    paint = Paint()
    light, windows = edge(paint)
    assert shine(light, 1, "idle") == 0
    assert windows == []
    light.prepare()
    assert len(windows) == 4
    assert not any(w.visible for w in windows)
    shine(light, 2, "listening")
    assert all(w.visible for w in windows)
    drawn = len(paint.lights)
    shine(light, 1, "listening")
    assert 25 <= len(paint.lights) - drawn <= 32  # it only breathes now: half the pictures
    shine(light, 3, "idle")
    assert not any(w.visible for w in windows)
    assert shine(light, 1, "idle") == 0
    light.close()
    assert paint.closed
    assert all(w.closed for w in windows)


def test_without_a_graphics_chip_there_is_no_light_and_no_trouble() -> None:
    light, windows = edge(None)
    assert shine(light, 1, "listening") == 0
    assert windows == []


def test_a_driver_that_goes_away_only_ends_the_light() -> None:
    paint = Paint()
    light, windows = edge(paint)
    shine(light, 0.5, "listening")
    paint.fails = True
    shine(light, 0.5, "listening")
    assert all(w.closed for w in windows)
    assert paint.closed
    assert shine(light, 0.5, "listening") == 0


# In the notch


@pytest.mark.parametrize(("use", "wanted"), [("", True), ("film", False), ("game", False)])
async def test_the_notch_lights_the_screen_while_it_listens(use: str, wanted: bool) -> None:
    windows: dict[str, FakeWindow] = {}

    def factory(name: str, size: tuple[int, int], mouse: object, hide: bool) -> FakeWindow:
        windows[name] = FakeWindow(size, mouse, hide)
        return windows[name]

    model = NotchModel(time.monotonic)
    notch = Notch(
        NotchSettings(fps=60, lip=False),
        model,
        NotchChannel(model),
        window_factory=factory,
        screen=lambda: (1920, 1.0),
        height=lambda: 1080,
        screen_use=lambda: use,
        canvas_factory=lambda size, scale, chip: FakeCanvas(size, None),
        light_factory=lambda size, scale: Paint(),
    )
    assert await asyncio.to_thread(notch.start)

    def lit() -> bool:
        return any(w.visible for name, w in windows.items() if name.startswith("JarvisLight"))

    async def becomes(wanted: bool, seconds: float) -> bool:
        for _ in range(round(seconds / 0.02)):
            if lit() is wanted:
                return True
            await asyncio.sleep(0.02)
        return False

    try:
        notch.on_event(VoiceStateChanged("listening"))
        assert await becomes(True, 5 if wanted else 0.7) is wanted
        notch.on_event(VoiceStateChanged("idle"))
        assert await becomes(False, 5)
    finally:
        await asyncio.to_thread(notch.close)
    lights = [w for name, w in windows.items() if name.startswith("JarvisLight")]
    assert all(w.closed and w.hide_from_capture for w in lights)
    assert windows["JarvisNotch"].closed


# Drawing, with the software renderer that is part of Windows


@pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")
def test_the_light_is_where_it_should_be() -> None:
    size = (640, 400)
    canvas = EdgeCanvas(size, 1.0, software=True)
    try:

        def strength(front: float, x: int, y: int, panel: Panel = NO_PANEL) -> int:
            blue = (98.0, 214.0, 255.0)
            data = canvas.paint(Light(front, 0, 0, 0, 1, blue, blue), panel)
            for strip, found in zip(strips(size, 1.0), data, strict=True):
                inside_x = strip.x <= x < strip.x + strip.width
                if inside_x and strip.y <= y < strip.y + strip.height:
                    if not found:
                        return 0
                    shape = strip.width, strip.height
                    value = picture(found, shape).getpixel((x - strip.x, y - strip.y))
                    assert isinstance(value, tuple)
                    return int(value[3])
            raise AssertionError("no strip there")

        everywhere = 640 + 400 + 90
        for spot in ((320, 0), (0, 200), (639, 200), (320, 399), (0, 0), (639, 399)):
            assert strength(everywhere, *spot) > 200, spot
        # The two sides are mirror images, and it fades into the screen.
        assert strength(everywhere, 5, 130) == pytest.approx(strength(everywhere, 634, 130), abs=2)
        assert strength(everywhere, 2, 200) > strength(everywhere, 20, 200) > 0
        assert strength(everywhere, BAND - 1, 200) <= 2
        # Half way: down the sides already, and dark at the bottom.
        assert strength(450, 0, 80) > 200
        assert strength(450, 320, 399) == 0
        # Not on the notch.
        assert strength(everywhere, 320, 0, Panel(280, -50, 360, 50)) == 0
    finally:
        canvas.close()
