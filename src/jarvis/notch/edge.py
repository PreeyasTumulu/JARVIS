"""Light around the screen while Jarvis listens (ADR-174): it pours out of the notch, runs along
both sides until it meets at the bottom, breathes with your voice, and drains back.

It is four narrow windows along the edges and not one as big as the screen: that would be eight
million bytes for every picture. They only show something. Clicks go through them, and they are
gone from screen captures like the notch.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import NamedTuple, Protocol

import numpy as np

from jarvis.notch.motion import Spring, share, towards
from jarvis.notch.orb import LOOKS, RGB
from jarvis.platform.direct3d import Direct3D

log = logging.getLogger(__name__)

BAND = 60  # unscaled pixels: how far the light reaches into the screen
SOFT_END = 90.0  # how much further than the bottom it runs, so that its soft front is gone too
POUR_S, DRAIN_S = 1.25, 0.9
BREATHES_FPS = 30  # once it is all the way round, it only breathes
# Each state's colour, as on the orb, and the one it drifts to and back.
COLORS: dict[str, tuple[RGB, RGB]] = {
    "listening": (LOOKS["listening"].color, (96, 140, 255)),
    "thinking": (LOOKS["thinking"].color, (255, 140, 220)),
    "speaking": (LOOKS["speaking"].color, (98, 214, 255)),
}
STARTS = "listening"  # what brings it out; the others only keep it

SOURCE = """
cbuffer Frame : register(b0) {
  float4 S;      // the screen's width and height in pixels, the scale, how wide the strips are
  float4 L;      // how far the light has come, the time, how loud, how busy
  float4 A;      // a colour, and how strong it all is
  float4 B;      // the other colour
  float4 N;      // the notch: its middle, half its size
};
float4 whole(uint i : SV_VertexID) : SV_Position {
  return float4(i == 2 ? 3 : -1, i == 1 ? 3 : -1, 0, 1);
}
float4 side(float d, float s, float end) {
  float wave = 0.5 + 0.5 * sin(s * 0.013 - L.y * (1.6 + L.w * 4));
  float w = 11 + L.z * 24 * (0.45 + 0.55 * wave) + L.w * 5 * wave;
  float on = 1 - smoothstep(L.x - 70, L.x + 6, s);
  float hot = exp(-abs(s - L.x) / 34) * step(1, L.x) * (1 - smoothstep(-40, 0, L.x - end + 20));
  float light = (exp(-d / 1.7) * 0.85 + exp(-d / w) * (0.42 + L.z * 0.25)
                 + exp(-d / (w * 2.8)) * 0.14) * on + hot * exp(-d / 20) * 0.8;
  float white = saturate(exp(-d / 1.7) * 0.45 * on + hot * exp(-d / 9) * 0.6);
  return float4(lerp(lerp(A.rgb, B.rgb, wave), 1, white), saturate(light));
}
float4 edge(float4 at : SV_Position) : SV_Target {
  // The picture holds the strips one below the other: top, bottom, left, right. The last two lie
  // on their side.
  float row = floor(at.y / S.w), deep = at.y - row * S.w;
  float2 p = row < 1 ? float2(at.x, deep)
           : row < 2 ? float2(at.x, S.y - S.w + deep)
           : row < 3 ? float2(deep, S.w + at.x)
                     : float2(S.x - S.w + deep, S.w + at.x);
  p /= S.z;
  float2 z = S.xy / S.z;
  float x = abs(p.x - z.x * 0.5), end = z.x + z.y;
  float4 a = side(p.y, x, end), b = side(z.x * 0.5 - x, z.x * 0.5 + p.y, end);
  float4 c = side(z.y - p.y, z.x + z.y - x, end);
  float light = 1 - (1 - a.a) * (1 - b.a) * (1 - c.a), sum = max(0.001, a.a + b.a + c.a);
  float3 color = (a.rgb * a.a + b.rgb * b.a + c.rgb * c.a) / sum;
  float near = min(min(p.y, z.y - p.y), z.x * 0.5 - x) * S.z / S.w;
  light *= A.a * (1 - smoothstep(0.15, 1, near));
  // Not on the notch: that has its own light.
  float2 q = abs(p - N.xy) - N.zw;
  light *= smoothstep(-1, 1, max(q.x, q.y));
  return float4(color * light, light * 0.9);
}
"""


class Light(NamedTuple):
    """One moment of it."""

    front: float  # how far it has come, from the middle of the top edge
    time: float
    level: float
    busy: float
    strength: float
    color: tuple[float, float, float]
    other: tuple[float, float, float]


class Panel(NamedTuple):
    """Where the notch is, in real pixels of the screen."""

    left: float
    top: float
    right: float
    bottom: float


class LightWindow(Protocol):
    def show(self, image: bytes, x: int, y: int) -> None: ...
    def hide(self) -> None: ...
    def close(self) -> None: ...


class LightCanvas(Protocol):
    def paint(self, light: Light, panel: Panel) -> list[bytes]: ...
    def close(self) -> None: ...


class Strip(NamedTuple):
    x: int
    y: int
    width: int
    height: int
    from_: float  # how far the light has come when it gets here


def strips(size: tuple[int, int], scale: float) -> list[Strip]:
    """Top, bottom, left, right. The corners belong to the first two."""
    w, h = size
    band = round(BAND * scale)
    half = w / 2 / scale
    return [
        Strip(0, 0, w, band, 0.0),
        Strip(0, h - band, w, band, half + (h - band) / scale),
        Strip(0, band, band, h - 2 * band, half - BAND),
        Strip(w - band, band, band, h - 2 * band, half - BAND),
    ]


class Glow:
    """How far the light is and what colour it has. No windows and no pixels."""

    def __init__(self, length: float) -> None:
        self._length = length + SOFT_END
        self._front = Spring(0.0, POUR_S, 1.0)
        self._strength = 0.0
        self._level = self._busy = self._time = 0.0
        self._color, self._other = (_floats(color) for color in COLORS[STARTS])
        self.on = False
        self.calm = False  # Windows' animations are off: it fades in and stays as it is

    def step(self, dt: float, state: str, level: float, allowed: bool) -> None:
        if not allowed or state not in COLORS:
            self.on = False
        elif state == STARTS:
            if not self.lit:
                self._color, self._other = (_floats(color) for color in COLORS[STARTS])
            self.on = True
        goal = 1.0 if self.on else 0.0
        if self.calm:
            self._strength = towards(self._strength, goal, dt, 10)
            self._front.jump(1.0 if self._strength else 0.0)
            self._level = 0.0
        else:
            if self._front.goal != goal:
                self._front.go(goal, POUR_S if goal else DRAIN_S)
            self._front.step(dt)
            self._strength = 1.0
            self._time += dt
            self._level = towards(self._level, level if self.on else 0.0, dt, 12)
        busy = 1.0 if state == "thinking" and self.on and not self.calm else 0.0
        self._busy = towards(self._busy, busy, dt, 5)
        if self.on:
            pair = COLORS[state]
            self._color = _blend(self._color, pair[0], dt)
            self._other = _blend(self._other, pair[1], dt)

    @property
    def lit(self) -> bool:
        return self._front.value * self._length > 1 and self._strength > 0.01

    @property
    def round(self) -> bool:
        """All the way round, so that it only breathes."""
        return self.on and self._front.value > 0.995

    def light(self) -> Light:
        return Light(
            share(self._front.value) * self._length,
            self._time,
            self._level,
            self._busy,
            self._strength,
            self._color,
            self._other,
        )


def _floats(color: RGB) -> tuple[float, float, float]:
    return float(color[0]), float(color[1]), float(color[2])


def _blend(now: tuple[float, float, float], goal: RGB, dt: float) -> tuple[float, float, float]:
    r, g, b = (towards(have, want, dt, 5) for have, want in zip(now, goal, strict=True))
    return r, g, b


class EdgeCanvas:
    """Draws the four strips in one go, as one picture."""

    def __init__(self, size: tuple[int, int], scale: float, *, software: bool = False) -> None:
        self._screen, self._scale = size, scale
        self._strips = strips(size, scale)
        self._band = self._strips[0].height
        longest = max(max(strip.width, strip.height) for strip in self._strips)
        self._row = -(-longest // 64) * 64  # as in Stage: rows come back in one go
        self._chip = Direct3D(self._row, 4 * self._band, SOURCE, software=software)
        try:
            self._frame = self._chip.constants(20, 0)
            self._shader = self._chip.shader("whole", "edge")
            self.name = self._chip.name
        except BaseException:
            self._chip.close()
            raise

    def paint(self, light: Light, panel: Panel) -> list[bytes]:
        """The pixels of each strip. Those the light has not reached yet are empty."""
        scale = self._scale
        middle = (panel.left + panel.right) / 2 / scale, (panel.top + panel.bottom) / 2 / scale
        half = (panel.right - panel.left) / 2 / scale, (panel.bottom - panel.top) / 2 / scale
        numbers = [
            *(*self._screen, scale, self._band),
            *(light.front, light.time, light.level, light.busy),
            *(*(part / 255 for part in light.color), light.strength),
            *(*(part / 255 for part in light.other), 1.0),
            *(*middle, *half),
        ]
        self._chip.fill(self._frame, np.array(numbers, np.float32).tobytes())
        self._chip.begin()
        self._chip.draw(self._shader, 3)
        data = np.frombuffer(self._chip.finish(), np.uint32).reshape(-1, self._row)
        found = []
        for at, strip in enumerate(self._strips):
            if light.front + 40 < strip.from_:
                found.append(b"")
                continue
            part = data[at * self._band : (at + 1) * self._band]
            if at < 2:
                found.append(part[:, : strip.width].tobytes())
            else:
                found.append(part[:, : strip.height].T.tobytes())
        return found

    def close(self) -> None:
        self._chip.close()


class Edge:
    """The light on the screen, and its windows."""

    def __init__(
        self,
        size: tuple[int, int],
        scale: float,
        make_window: Callable[[str, tuple[int, int]], LightWindow],
        make_canvas: Callable[[tuple[int, int], float], LightCanvas | None],
    ) -> None:
        self.size = size
        self.glow = Glow((size[0] + size[1]) / scale)
        self._scale = scale
        self._strips = strips(size, scale)
        self._make_window, self._make_canvas = make_window, make_canvas
        self._windows: list[LightWindow] = []
        self._canvas: LightCanvas | None = None
        self._broken = False
        self._drawn: tuple[Light, Panel] | None = None
        self._since = 0.0

    def step(self, dt: float, state: str, level: float, panel: Panel, allowed: bool = True) -> bool:
        """Move it and draw it. True while it needs more pictures."""
        if self._broken:
            return False
        self.glow.step(dt, state, level, allowed)
        if not self.glow.lit:
            if self._drawn is not None:
                for window in self._windows:
                    window.hide()
                self._drawn = None
            return self.glow.on
        self._since += dt
        if self.glow.round and self._drawn is not None and self._since < 0.9 / BREATHES_FPS:
            return True
        self._since = 0.0
        now = self.glow.light(), panel
        if now != self._drawn:
            self._draw(*now)
            self._drawn = now
            return not self._broken
        return False

    def prepare(self) -> None:
        """Make the windows and wake the graphics chip while nothing goes on: that takes a tenth
        of a second, which would show in the first "Listening"."""
        if self._canvas is None and not self._broken:
            try:
                self._open()
            except Exception as exc:
                self._give_up(exc)

    def _give_up(self, why: Exception) -> None:
        """It is only a light: everything else goes on without it."""
        log.info("No light around the screen (%s)", why)
        self.close()
        self._broken = True

    def _draw(self, light: Light, panel: Panel) -> None:
        try:
            if self._canvas is None:
                self._open()
            assert self._canvas is not None
            found = self._canvas.paint(light, panel)
            for window, strip, data in zip(self._windows, self._strips, found, strict=True):
                if data:
                    window.show(data, strip.x, strip.y)
                else:
                    window.hide()
        except Exception as exc:
            self._give_up(exc)

    def _open(self) -> None:
        self._canvas = self._make_canvas(self.size, self._scale)
        if self._canvas is None:
            raise OSError("it needs a graphics chip")
        for at, strip in enumerate(self._strips):
            self._windows.append(self._make_window(f"JarvisLight{at}", strip[2:4]))

    def close(self) -> None:
        for window in self._windows:
            window.close()
        self._windows = []
        if self._canvas is not None:
            self._canvas.close()
            self._canvas = None
        self._drawn = None


def make_edge_canvas(size: tuple[int, int], scale: float) -> EdgeCanvas | None:
    """None without a real graphics chip: Windows' stand-in would take a third of a core for it."""
    canvas = EdgeCanvas(size, scale)
    if "Basic Render" in canvas.name:
        canvas.close()
        return None
    return canvas
