"""The first hello (ADR-175): the screen goes dark, a dot wakes up in the middle and becomes the
orb, says hello, and flies up to its home at the top edge. The light runs once around the screen,
and everything is as it was.

It lasts a little over five seconds and takes no clicks. What to say first comes after it, in the
notch, with the screen free to show what happens. Pure numbers in, a `Scene` out, like the rest.
"""

from __future__ import annotations

import math

from jarvis.notch.draw import INK, font
from jarvis.notch.motion import Spring, share
from jarvis.notch.orb import RGB, Orb
from jarvis.notch.scene import Mark, Scene, Word

WIDE = 640  # unscaled pixels: its window, from the top edge to below the words
MIDDLE_MAX = 460.0  # on a tall screen it wakes a little above the middle
BELOW = 170.0  # room for the words
DARK: tuple[RGB, int] = (8, 10, 18), 236  # the colour the screen fades to, and how far
DOT, BIG, SMALL = 2.6, 66.0, 22.0  # the orb's half size: asleep, awake, and at home
HOME_Y = 31.0
HELLO_PX, SMALL_PX = 38, 19
WAKE: RGB = (230, 236, 255)

FADE_S = 0.45
WAKES, HELLO, LIVES, LEAVES, HOME, OVER = 0.9, 1.35, 2.75, 4.2, 4.75, 5.5
WORDS = ("Hello.", "I'm Jarvis. I live up here.")


class Hello:
    def __init__(self, screen: tuple[int, int], scale: float, *, calm: bool = False) -> None:
        self.scale = scale
        self.calm = calm
        self.middle = min(MIDDLE_MAX, screen[1] / scale * 0.45)
        height = min(screen[1], round((self.middle + BELOW) * scale))
        self.size = (min(screen[0], math.ceil(WIDE * scale / 64) * 64), height)
        self._x = self.size[0] / scale / 2
        self._orb = Orb("idle")
        self._r = Spring(DOT, 0.75, 0.6)
        self._y = Spring(self.middle, 0.5, 0.9)
        self._now = 0.0

    @property
    def dark(self) -> float:
        """How dark the screen is, 0 to 1."""
        return min(share(self._now, 0, FADE_S), 1 - share(self._now, HOME, OVER))

    @property
    def home(self) -> bool:
        """The orb has arrived, and the light may run."""
        return self._now >= HOME

    def leave(self) -> None:
        """You want something: out of the way."""
        self._now = max(self._now, HOME)

    @property
    def over(self) -> bool:
        return self._now >= OVER

    def step(self, dt: float) -> None:
        self._now += dt
        now = self._now
        state = "idle" if now < WAKES else "speaking" if now < LEAVES or self.calm else "tool"
        voice = 0.35 + 0.35 * math.sin(now * 9) if state == "speaking" else 0.0
        self._orb.step(dt, state, voice, calm=self.calm)
        if self.calm:
            self._r.jump(BIG)
            return
        if now >= LEAVES:
            self._r.go(SMALL, 0.4, 0.9)
            self._y.go(HOME_Y, 0.62, 0.9)
        elif now >= WAKES:
            self._r.go(BIG)
        self._r.step(dt)
        self._y.step(dt)

    def scene(self) -> Scene:
        scene = Scene()
        now = self._now
        # At home it goes on in the notch, which takes over as the dark lifts.
        seen = share(now, 0.25, 0.6) * (1 - share(now, HOME, HOME + 0.25))
        if self.calm:
            seen = self.dark
        y, half = self._y.value, max(0.0, self._r.value)
        if half < DOT + 1.5:
            r = max(0.5, half + 0.4 * math.sin(now * 5))
            scene.marks.append(Mark(self._x, y, r, r, r, WAKE, seen))
        elif seen > 0.01:
            for dot in self._orb.dots():
                r = dot.size * half * 2
                at = self._x + dot.x * half * 0.92, y + dot.y * half * 0.92
                scene.marks.append(Mark(*at, r, r, r, self._orb.color, dot.alpha * seen))
        words_y = self.middle + BIG + 26
        self._say(scene, WORDS[0], HELLO_PX, words_y, HELLO, LIVES - 0.2)
        self._say(scene, WORDS[1], SMALL_PX, words_y + 10, LIVES, LEAVES + 0.25)
        return scene

    def _say(self, scene: Scene, text: str, px: int, y: float, start: float, end: float) -> None:
        """Word after word, each rising a little into its place; all of them leave together."""
        face = font(px, True)
        x = self._x - face.getlength(text) / 2
        gone = 1 - share(self._now, end, end + 0.2)
        for i, word in enumerate(text.split(" ")):
            begins = start if self.calm else start + i * 0.12
            came = share(self._now, begins, begins + 0.28)
            if came > 0 and gone > 0:
                rise = 0.0 if self.calm else (1 - came) ** 2 * 10
                spot = round(x * self.scale) / self.scale, y + rise
                scene.words.append(Word(word, px, True, *spot, INK, came * gone))
            x += face.getlength(word + " ")


def darkness(size: tuple[int, int]) -> bytes:
    """The picture that covers the screen: blue, green, red, alpha, multiplied by the alpha."""
    (red, green, blue), alpha = DARK
    dot = [part * alpha // 255 for part in (blue, green, red)]
    return bytes([*dot, alpha]) * (size[0] * size[1])
