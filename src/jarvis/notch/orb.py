"""The orb: 96 dots that say what Jarvis is doing by how they are arranged.

At rest the dots sit on a slowly turning sphere. While Jarvis thinks they leave it for three
tilted orbits, like electrons; while it waits for your yes they gather into one ring. Every state
is a blend of three arrangements (sphere, orbits, ring), so any change is a smooth move and never
a cut. While a tool works they can also fly into its picture (icons.py). Pure math with no drawing
in it, so the Android app uses the same numbers (android/.../Orb.kt, docs/ORB.md; the phone has no
pictures yet) and the tests can check it without a screen.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from jarvis.notch.icons import points

DOTS = 96
ORBITS = 3
TURN = 2 * math.pi
GOLDEN = math.pi * (3 - math.sqrt(5))
TILT = 0.42  # the sphere leans towards you a little
ORBIT_LEAN = 0.36  # how far each orbit opens towards you: small, so it reads as an ellipse
ORBIT_TURNS = (0.0, TURN / 6, TURN / 3)  # the three ellipses cross, like an atom's
RING_STEP = 4  # only every fourth dot stays lit on the ring, so it reads as dots, not a line
ORBIT_SPEEDS = (2.6, -2.1, 3.1)  # radians a second; one runs the other way
ICON_SIZE = 0.86  # a picture's half width; 1 fills the orb's box
ICON_DOT = 0.030  # every dot of a picture is the same size
ICON_PACES = tuple(11 + 9 * ((i * 0.61803) % 1) for i in range(DOTS))  # some dots fly ahead

RGB = tuple[int, int, int]


@dataclass(frozen=True)
class Look:
    """How one state arranges and colours the dots. The three weights add up to 1."""

    sphere: float
    orbits: float
    ring: float
    color: RGB
    spin: float  # radians a second
    size: float  # radius of the arrangement, 1 fills the orb's box


LOOKS: dict[str, Look] = {
    "idle": Look(1, 0, 0, (150, 160, 200), 0.35, 0.72),
    "listening": Look(1, 0, 0, (98, 214, 255), 0.9, 0.70),
    "thinking": Look(0, 1, 0, (176, 152, 255), 0.6, 0.90),
    "tool": Look(0, 1, 0, (92, 225, 190), 1.4, 0.90),
    "confirm": Look(0, 0, 1, (255, 190, 92), 0.5, 0.84),
    "speaking": Look(1, 0, 0, (120, 235, 170), 0.7, 0.76),
    "done": Look(1, 0, 0, (120, 235, 170), 0.35, 0.72),
    "error": Look(1, 0, 0, (255, 112, 112), 0.2, 0.72),
}


@dataclass(frozen=True)
class Dot:
    x: float  # -1 to 1, right is positive
    y: float  # -1 to 1, down is positive
    size: float  # radius as a share of the orb's box
    alpha: float  # 0 to 1


def sphere_point(index: int, count: int = DOTS) -> tuple[float, float, float]:
    """Evenly spread points on a unit sphere (a golden-angle spiral)."""
    y = 1 - 2 * (index + 0.5) / count
    r = math.sqrt(max(0.0, 1 - y * y))
    a = index * GOLDEN
    return math.cos(a) * r, y, math.sin(a) * r


SPHERE = tuple(sphere_point(i) for i in range(DOTS))


def orbit_point(index: int, t: float, count: int = DOTS) -> tuple[float, float, float]:
    """A point on one of three tilted orbits. Each orbit's dots trail behind its leader, so it
    reads as something travelling and not as a wheel."""
    track = index % ORBITS
    place = index // ORBITS
    per = count // ORBITS
    a = t * ORBIT_SPEEDS[track] - (place / per) * TURN * 0.8 * math.copysign(1, ORBIT_SPEEDS[track])
    x, z = math.cos(a), math.sin(a)
    turn = ORBIT_TURNS[track]
    y, z = -z * math.sin(ORBIT_LEAN), z * math.cos(ORBIT_LEAN)
    x, y = x * math.cos(turn) - y * math.sin(turn), x * math.sin(turn) + y * math.cos(turn)
    return x, y, z


def orbit_fade(index: int, count: int = DOTS) -> float:
    """1 at an orbit's leading dot, falling towards the end of its trail."""
    return 1 - 0.85 * (index // ORBITS) / (count // ORBITS)


def ring_point(index: int, t: float, count: int = DOTS) -> tuple[float, float, float]:
    """A flat ring facing you, breathing slowly."""
    a = index / count * TURN
    r = 0.94 + 0.06 * math.sin(t * 3.0)
    return math.cos(a) * r, math.sin(a) * r, 0.0


FADES = tuple(orbit_fade(i) for i in range(DOTS))


def _towards(now: float, target: float, dt: float, speed: float) -> float:
    """Move a share of the way each frame, the same at any frame rate."""
    return target + (now - target) * math.exp(-speed * dt)


class Orb:
    """The orb over time: feed it the state and the microphone level, read the dots back."""

    def __init__(self, state: str = "idle") -> None:
        look = LOOKS[state]
        self.state = state
        self.t = 0.0
        self.angle = 0.0
        self.level = 0.0
        self.shake = 0.0
        self._weights = [look.sphere, look.orbits, look.ring]
        self._color = [float(part) for part in look.color]
        self._spin = look.spin
        self._size = look.size
        self.icon = ""
        self.blush = 0.0  # how far its colour is on its way to the red of an error
        self._formed = [0.0] * DOTS  # how much of its place in the picture each dot has taken
        self._spots: list[tuple[float, float]] = [(0.0, 0.0)] * DOTS

    @property
    def color(self) -> RGB:
        red = LOOKS["error"].color
        parts = zip(self._color, red, strict=True)
        r, g, b = (round(part + (to - part) * self.blush) for part, to in parts)
        return r, g, b

    @property
    def weights(self) -> tuple[float, float, float]:
        sphere, orbits, ring = self._weights
        return sphere, orbits, ring

    def step(
        self, dt: float, state: str, level: float = 0.0, icon: str = "", calm: bool = False
    ) -> None:
        """Advance by dt seconds. `level` is 0 to 1, how loud you (or Jarvis) are. `icon` is a
        picture for the dots to form. `calm` changes the shape and colour without any movement."""
        dt = min(max(dt, 0.0), 0.1)  # a stalled frame must not throw the dots across the panel
        if state not in LOOKS:
            state = "idle"
        if state == "error" and self.state != "error":
            self.shake = 1.0
        self.state = state
        look = LOOKS[state]
        level = min(1.0, max(0.0, level))
        # Quick to swell, slow to settle: it follows a voice without flickering.
        self.level = _towards(self.level, level, dt, 18 if level > self.level else 6)
        for i, target in enumerate((look.sphere, look.orbits, look.ring)):
            self._weights[i] = _towards(self._weights[i], target, dt, 7)
        for i, part in enumerate(look.color):
            self._color[i] = _towards(self._color[i], part, dt, 8)
        self._spin = _towards(self._spin, look.spin + self.level * 2.0, dt, 6)
        self._size = _towards(self._size, look.size, dt, 7)
        self.shake = _towards(self.shake, 0.0, dt, 5)
        self._form(dt, icon)
        if calm:
            self._weights = [look.sphere, look.orbits, look.ring]
            self._formed = [1.0 if icon else 0.0] * DOTS
            self._spots = list(points(icon, DOTS)) if icon else self._spots
            self._size, self.shake, self.level = look.size, 0.0, 0.0
            return
        self.angle = (self.angle + self._spin * dt) % TURN
        self.t += dt

    def _form(self, dt: float, icon: str) -> None:
        """Send the dots to their places in a picture, or let them go again."""
        if icon:
            goals = points(icon, DOTS)
            if max(self._formed) < 0.02:
                self._spots = list(goals)
            else:  # straight from one picture into the next
                for i, (x, y) in enumerate(goals):
                    ix, iy = self._spots[i]
                    pace = ICON_PACES[i]
                    self._spots[i] = _towards(ix, x, dt, pace), _towards(iy, y, dt, pace)
        elif not any(self._formed):
            return
        self.icon = icon
        for i, now in enumerate(self._formed):
            near = _towards(now, 1.0 if icon else 0.0, dt, ICON_PACES[i])
            self._formed[i] = near if icon or near > 0.004 else 0.0

    def dots(self) -> list[Dot]:
        """The dots back to front, so drawing them in order looks solid."""
        t = self.t
        sphere, orbits, ring = self._weights
        cos_a, sin_a = math.cos(self.angle), math.sin(self.angle)
        cos_t, sin_t = math.cos(TILT), math.sin(TILT)
        voice = self.level
        speaking = self.state == "speaking"
        size = self._size * (1 + voice * 0.22)
        offset = math.sin(t * 46) * 0.10 * self.shake
        placed: list[tuple[float, Dot]] = []
        formed = self._formed if any(self._formed) else None
        for i in range(DOTS):
            x = y = z = 0.0
            fade = 1.0
            if sphere > 0.001:
                sx, sy, sz = SPHERE[i]
                sx, sz = sx * cos_a + sz * sin_a, sz * cos_a - sx * sin_a
                ripple = 1 + voice * 0.10 * math.sin(t * 11 + i * 1.7)
                if speaking:  # a wave runs down the sphere as Jarvis talks
                    ripple += (0.05 + voice * 0.12) * math.sin(t * 7 - sy * 4)
                sy, sz = sy * cos_t - sz * sin_t, sy * sin_t + sz * cos_t
                x += sx * ripple * sphere
                y += sy * ripple * sphere
                z += sz * sphere
            if orbits > 0.001:
                ox, oy, oz = orbit_point(i, t)
                x, y, z = x + ox * orbits, y + oy * orbits, z + oz * orbits
                fade -= orbits * (1 - FADES[i])
            if ring > 0.001:
                rx, ry, rz = ring_point(i, t)
                x, y, z = x + rx * ring, y + ry * ring, z + rz * ring
                if i % RING_STEP:
                    fade -= ring
            depth = min(1.0, max(0.0, (z + 1) / 2))  # 0 at the back, 1 in front
            depth += (0.75 - depth) * ring  # a flat ring has no back
            fade = max(0.0, fade)
            floor = 0.16 + 0.24 * orbits  # thin orbits need more light than a full sphere
            x, y = x * size + offset, y * size
            radius = 0.016 + 0.030 * depth * (0.55 + 0.45 * fade)
            alpha = (floor + (1 - floor) * depth) * fade
            if formed is not None:
                part = formed[i]
                ix, iy = self._spots[i]
                x += (ix * ICON_SIZE + offset - x) * part
                y += (iy * ICON_SIZE - y) * part
                radius += (ICON_DOT - radius) * part
                alpha += (1 - alpha) * part
            placed.append((z, Dot(x, y, radius, alpha)))
        placed.sort(key=lambda item: item[0])
        return [dot for _, dot in placed]
