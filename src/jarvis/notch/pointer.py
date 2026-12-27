"""The pointer Jarvis shows while it works in an app: the orb leaves the notch, travels to the
control it is about to press, and ripples there. It is only a picture. Your own mouse pointer
does not move, and clicks go straight through it."""

from __future__ import annotations

import math

from PIL import Image, ImageDraw

from jarvis.notch.draw import draw_orb
from jarvis.notch.orb import Orb

BOX = 96  # unscaled pixels
ORB = 38
GLIDE_S = 0.38
RIPPLE_S = 0.45
LINGER_S = 1.4  # it waits here for the next step instead of going home each time


class Pointer:
    def __init__(self, home: tuple[int, int], scale: float = 1.0) -> None:
        self.home = home
        self.side = round(BOX * scale)
        self._orb_side = round(ORB * scale)
        self._orb = Orb("tool")
        self._from: tuple[float, float] = home
        self._to: tuple[float, float] = home
        self._started = -1000.0

    def go(self, x: int, y: int, now: float) -> None:
        self._from = self.place(now) if self.active(now) else self.home
        self._to = (x, y)
        self._started = now

    def active(self, now: float) -> bool:
        return now - self._started < GLIDE_S + RIPPLE_S + LINGER_S

    def place(self, now: float) -> tuple[float, float]:
        """Where its middle is, in screen pixels."""
        share = min(1.0, max(0.0, (now - self._started) / GLIDE_S))
        eased = 1 - (1 - share) ** 3
        (x0, y0), (x1, y1) = self._from, self._to
        return x0 + (x1 - x0) * eased, y0 + (y1 - y0) * eased

    def corner(self, now: float) -> tuple[int, int]:
        x, y = self.place(now)
        return round(x - self.side / 2), round(y - self.side / 2)

    def paint(self, now: float, dt: float) -> Image.Image:
        self._orb.step(dt, "tool")
        frame = Image.new("RGBA", (self.side, self.side), (0, 0, 0, 0))
        age = now - self._started - GLIDE_S
        if 0 <= age < RIPPLE_S:
            share = age / RIPPLE_S
            radius = self._orb_side * (0.35 + 0.75 * share)
            mid = self.side / 2
            ImageDraw.Draw(frame).ellipse(
                (mid - radius, mid - radius, mid + radius, mid + radius),
                outline=(*self._orb.color, round(220 * (1 - share))),
                width=max(2, self.side // 40),
            )
        ball = draw_orb(self._orb, self._orb_side)
        spot = (self.side - self._orb_side) // 2
        # A dark disc behind the dots, so they show on a white window too.
        disc = Image.new("L", (self._orb_side * 4,) * 2, 0)
        ImageDraw.Draw(disc).ellipse((0, 0, *(s - 1 for s in disc.size)), fill=205)
        back = Image.new("RGBA", ball.size, (13, 15, 24, 0))
        back.putalpha(disc.resize(ball.size, Image.Resampling.LANCZOS))
        frame.alpha_composite(back, (spot, spot))
        frame.alpha_composite(ball, (spot, spot))
        left = GLIDE_S + RIPPLE_S + LINGER_S - (now - self._started)
        fade = min(1.0, max(0.0, left / 0.25))
        if fade < 1:
            alpha = frame.getchannel("A").point([math.floor(v * fade) for v in range(256)])
            frame.putalpha(alpha)
        return frame
