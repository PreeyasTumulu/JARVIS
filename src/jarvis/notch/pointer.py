"""The orb out of the notch (ADR-166): it flies to the control Jarvis is about to press, taps it,
rides along with the text it types, and flies home. No mystery about what it touched.

It is only a picture. Your own mouse pointer does not move, and clicks go straight through it.
Places are real pixels of the screen; what it draws is a `Scene`, like the notch itself, around
its own middle.
"""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Callable

from jarvis.notch.draw import PANEL
from jarvis.notch.motion import Spring, share
from jarvis.notch.orb import LOOKS, Orb
from jarvis.notch.scene import Mark, Scene

SIDE = 384  # unscaled pixels: the orb in the middle, and room for its trail on every side
HALF = 14.0  # the orb's half size out here; in the notch it is 22
HOME_HALF = 22.0
DISC = 16.5  # a dark disc behind the dots, so they show on a white window too
TRAIL = 26
TRAIL_GAP, TRAIL_S = 7.0, 0.3  # a dot every so many pixels, and how long it stays
SHORTEST_S, LONGEST_S = 0.24, 0.5  # a flight
SPEED = 2600.0  # unscaled pixels a second, in between
RING_S, RING = 0.45, 26.0
SQUASH = 0.68
SQUASH_S = 0.1

Place = tuple[float, float]


def in_out(share_: float) -> float:
    """Slow, fast, slow."""
    p = min(1.0, max(0.0, share_))
    return 4 * p**3 if p < 0.5 else 1 - (-2 * p + 2) ** 3 / 2


class Flyer:
    def __init__(self, home: Callable[[], Place], scale: float = 1.0) -> None:
        self.scale = scale
        side = math.ceil(SIDE * scale / 64) * 64  # as in Stage: rows come back in one go
        self.size = (side, side)
        self.home = home  # where its place in the notch is now, which moves while that opens
        self.calm = False  # no movement: it is there, or it is not
        self.out = False
        self.landed = 0  # how often it has come home, for the ring in the notch
        self._orb = Orb("tool")
        self._at: Place = (0.0, 0.0)
        self._from: Place = (0.0, 0.0)
        self._to: Place | None = None  # None: home
        self._share, self._lasts, self._bend = 1.0, LONGEST_S, 0.0
        self._ride: tuple[float, float] | None = None  # to which x, and how fast
        self._size = Spring(1.0, 0.22, 0.5)
        self._back_in = 0.0  # when the squashed orb springs back
        self._rings: list[float] = []
        self._path: deque[tuple[float, float, float]] = deque(maxlen=TRAIL * 3)
        self._now = 0.0

    # What it is asked to do

    def flight_s(self, x: float, y: float) -> float:
        """How long it takes from where it is now."""
        if self.calm:
            return 0.0
        x0, y0 = self._at if self.out else self.home()
        away = math.hypot(x - x0, y - y0) / self.scale
        return 0.0 if away < 2 else min(LONGEST_S, SHORTEST_S + away / SPEED)

    def go(self, x: float, y: float) -> None:
        self._lasts = max(0.001, self.flight_s(x, y))
        if not self.out:
            self._leave()
        self._fly((x, y))

    def tap(self) -> None:
        if self.out:
            self._size.go(SQUASH, 0.16, 0.9)
            self._back_in = SQUASH_S
            self._rings.append(0.0)

    def ride(self, x: float, seconds: float) -> None:
        """Along a line of text. From wherever it is: it may not have arrived yet."""
        if self.out and x > self._at[0] and seconds > 0:
            self._ride = x, (x - self._at[0]) / seconds

    def go_home(self) -> None:
        if self.out and self._to is not None:
            self._lasts = self.flight_s(*self.home()) or 0.001
            self._fly(None)

    @property
    def going_home(self) -> bool:
        return self.out and self._to is None

    def _leave(self) -> None:
        self.out = True
        self._at = self.home()
        self._path.clear()
        self._rings.clear()
        self._size.jump(HOME_HALF / HALF)
        self._size.go(1.0, 0.3, 0.8)

    def _fly(self, to: Place | None) -> None:
        self._from, self._to, self._share, self._ride = self._at, to, 0.0, None
        away = math.dist(self._at, to or self.home())
        self._bend = min(60 * self.scale, away * 0.12) * (1 if to is not None else -0.6)

    # One picture

    def step(self, dt: float) -> None:
        self._now += dt
        self._orb.step(dt, "tool", calm=self.calm)
        self._move(dt)
        if self._back_in > 0:
            self._back_in -= dt
            if self._back_in <= 0:
                self._size.go(1.0, 0.3, 0.42)
        self._size.step(dt)
        self._rings = [age + dt for age in self._rings if age + dt < RING_S]
        gap = TRAIL_GAP * self.scale
        x, y = self._at
        if self._path:
            x0, y0, _ = self._path[0]
            steps = int(math.dist((x0, y0), (x, y)) / gap)
            for n in range(max(1, steps - TRAIL), steps + 1):  # between two pictures it goes far
                part = n / steps
                self._path.appendleft((x0 + (x - x0) * part, y0 + (y - y0) * part, self._now))
        else:
            self._path.appendleft((x, y, self._now))

    def _move(self, dt: float) -> None:
        if self._ride is not None:
            goal, pace = self._ride
            x = min(goal, self._at[0] + pace * dt)
            self._at = x, self._at[1]
            if x >= goal:
                self._ride = None
            return
        if self._share >= 1:
            return
        self._share = 1.0 if self.calm else min(1.0, self._share + dt / self._lasts)
        goal_ = self._to or self.home()
        x0, y0 = self._from
        x1, y1 = goal_
        down = -1 if y1 > y0 else 1
        mx = (x0 + x1) / 2 + self._bend * down * 0.4
        my = (y0 + y1) / 2 - self._bend
        p = in_out(self._share)
        a, b, c = (1 - p) ** 2, 2 * (1 - p) * p, p * p
        self._at = a * x0 + b * mx + c * x1, a * y0 + b * my + c * y1
        if self._share >= 1 and self._to is None:
            self.out = False
            self.landed += 1

    def corner(self) -> tuple[int, int]:
        """Where its window goes on the screen."""
        return round(self._at[0] - self.size[0] / 2), round(self._at[1] - self.size[1] / 2)

    def scene(self) -> Scene:
        scene = Scene()
        if not self.out:
            return scene
        color = self._orb.color
        corner = self.corner()
        # Its window lies on whole pixels, and it does not.
        x = (self._at[0] - corner[0]) / self.scale
        y = (self._at[1] - corner[1]) / self.scale
        if not self.calm:
            self._draw_trail(scene, x, y)
        for age in self._rings:
            part = age / RING_S
            reach = 9 + (RING - 9) * (1 - (1 - part) ** 3)
            scene.marks.append(Mark(x, y, reach, reach, reach, color, 0.8 * (1 - part), 2.0))
        size = 1.0 if self.calm else max(0.2, self._size.value)
        # Near home it grows back into the size it has there.
        if self._to is None:
            size *= 1 + (HOME_HALF / HALF - 1) * share(in_out(self._share), 0.6, 1.0)
        disc = DISC * size
        scene.marks.append(Mark(x, y, disc, disc, disc, PANEL, 0.82))
        half = HALF * size
        for dot in self._orb.dots():
            if dot.alpha >= 0.02:
                r = dot.size * half * 2
                at_x, at_y = x + dot.x * half * 0.92, y + dot.y * half * 0.92
                scene.marks.append(Mark(at_x, at_y, r, r, r, color, dot.alpha))
        return scene

    def _draw_trail(self, scene: Scene, x: float, y: float) -> None:
        color = LOOKS["tool"].color
        x0, y0 = self._at
        room = SIDE / 2 - 8
        spots = [spot for spot in self._path if self._now - spot[2] < TRAIL_S][:TRAIL]
        for i, (px, py, when) in enumerate(spots):
            dx, dy = (px - x0) / self.scale, (py - y0) / self.scale
            away = math.hypot(dx, dy)
            if away < 5:
                continue
            k = (1 - i / TRAIL) * (1 - (self._now - when) / TRAIL_S)
            alpha = 0.5 * k * k * share(room - away, 0, 40)
            if alpha > 0.01:
                r = 5.5 * k
                dx, dy = dx + math.sin(i * 7) * 2.5, dy + math.cos(i * 5) * 2.5
                scene.marks.append(Mark(x + dx, y + dy, r, r, r, color, alpha))
