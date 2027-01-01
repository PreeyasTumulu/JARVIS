"""Decides where everything in the notch is and how it moves (ADR-161).

A view goes in ("listening", these words, those buttons), a scene comes out: shapes, dots, and
words with their places. Between two views nothing is cut. Every part heads for its new place on a
spring, from wherever it is, so a new event half way through only changes the direction.

The story it tells: Jarvis lives in the edge of the screen like water. When it is called, a drop
falls out of the lip, opens, and is swallowed again when it is done. Anything else that runs
(a timer, the notetaker) hangs beside it in a drop of its own, which pinches off and flows back.

Nothing here draws or touches Windows, so the tests can run a whole conversation on it.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace

from jarvis.notch.draw import DARK, INK, PANEL, QUIET, clock_text, font, mix, wrap
from jarvis.notch.icons import points
from jarvis.notch.model import PRESSED, Bubble, Button, View
from jarvis.notch.motion import TURN, Spring, share, towards
from jarvis.notch.orb import LOOKS, RGB, Orb
from jarvis.notch.scene import Blob, Mark, Scene, Word

# Unscaled pixels. The window is wide enough for the widest panel with a drop on each side, and
# high enough for a question with two rows of buttons and the light around it.
CANVAS_W, CANVAS_H = 768, 240
TOP = 14
RADIUS = 28
MIN_W, MAX_W = 208, 460
PAD_X, PAD_Y = 16, 12
ORB_BOX = 44
GAP = 12
BALL = 64  # the drop with only the orb in it
LABEL_PX, TEXT_PX, BUTTON_PX = 12, 15, 13
LINE_H, LABEL_H = 20, 17
BUTTON_H, BUTTON_GAP, BUTTON_TOP = 30, 8, 10
HOLD_H, HOLD_W = 40, 160  # a button that is held is a bigger thing, and there is room to fill it
SLIM_W, SLIM_H = 120, 14  # while the orb is out: its place at the edge of the screen
WHEEL_W, WHEEL_H = 280, 122  # the steps of a job
ROW_Y, ROW_GAP = 57, 31  # the middle of the step that is running, and to the next one
TICK_X, STEP_X = 80, 98  # its circle, and its words
SPARKS = 34
RING_S, RING = 0.45, 30.0  # the orb is home again
BUBBLE_H, BUBBLE_GAP = 40, 10
BUBBLES_BESIDE, BUBBLES_ALONE = 2, 3  # how many fit while the panel is open, and while it is not
SONG_W = 300  # of a song's words, and only while the panel is closed
# How high the bars of the music are, one row after the other. Four a second: a song plays for
# hours, and a picture that moves all the time would cost the battery.
BARS = ((3, 8, 5, 2), (6, 4, 9, 4), (8, 6, 3, 7), (4, 9, 6, 3), (2, 5, 8, 6), (7, 3, 5, 9))
GLYPH_DOTS = 40

LIP_HALF_W, LIP_H = 40.0, 4.0
LIP_AWAY = -44.0  # far enough inside the edge that nothing of it shows
AWAY = -BALL - 44.0
REST_PULL, FALL_PULL = 12.0, 34.0
AMBER: RGB = LOOKS["confirm"].color
GREEN: RGB = LOOKS["done"].color
TOOL: RGB = LOOKS["tool"].color
WHITE: RGB = (255, 255, 255)
FULL_RED: RGB = (212, 60, 68)  # what a held button fills with: its words stay readable on it
REC: RGB = LOOKS["error"].color
RIM: RGB = (96, 104, 140)

Box = tuple[int, int, int, int]
Measure = Callable[[str, int, bool], float]


def unscaled(text: str, px: int, strong: bool) -> float:
    return font(px, strong).getlength(text)


@dataclass(frozen=True)
class Layout:
    """Where everything goes for one view, in unscaled pixels from the panel's corner."""

    width: int
    height: int
    lines: tuple[str, ...]
    buttons: tuple[tuple[Button, Box], ...]
    steps: tuple[str, ...] = ()  # cut to fit


def layout(view: View, measure: Measure = unscaled) -> Layout:
    if view.steps:
        room = MAX_W - STEP_X - PAD_X - 6
        rows = tuple(wrap(step, font(TEXT_PX), room, 1)[0] for step in view.steps)
        widest = max(measure(row, TEXT_PX, False) for row in rows)
        width = round(min(MAX_W, max(WHEEL_W, STEP_X + widest + PAD_X + 6)))
        return Layout(width, WHEEL_H, (), (), rows)
    if not (view.label or view.text or view.buttons):
        return Layout(SLIM_W, SLIM_H, (), ()) if view.away else Layout(BALL, BALL, (), ())
    beside = [button for button in view.buttons if button.beside]
    aside = sum(_button_w(button, measure) + GAP for button in beside)
    room = MAX_W - 2 * PAD_X - ORB_BOX - GAP - aside
    lines = tuple(wrap(view.text, font(TEXT_PX), room)) if view.text else ()
    widest = max(
        [measure(line, TEXT_PX, False) for line in lines] + [measure(view.label, LABEL_PX, True)]
    )
    boxes: list[tuple[Button, Box]] = []
    left = PAD_X + ORB_BOX + GAP
    text_h = LABEL_H + LINE_H * len(lines)
    height = PAD_Y * 2 + max(ORB_BOX, text_h)
    below = [button for button in view.buttons if not button.beside]
    if below:
        tall = HOLD_H if any(button.hold for button in below) else BUTTON_H
        x, y = left, PAD_Y + max(text_h, LABEL_H + LINE_H) + BUTTON_TOP
        for button in below:
            w = _button_w(button, measure)
            if x > left and x + w > MAX_W - PAD_X:  # options that do not fit go below
                x, y = left, y + tall + BUTTON_GAP
            boxes.append((button, (x, y, x + w, y + tall)))
            x += w + BUTTON_GAP
        widest = max(widest, max(box[2] for _, box in boxes) - left)
        height = y + tall + PAD_Y + 4
    width = round(min(MAX_W, max(MIN_W, left + widest + aside + PAD_X + 6)))
    x, y = width - PAD_X, (height - BUTTON_H) // 2
    for button in reversed(beside):
        w = _button_w(button, measure)
        boxes.append((button, (x - w, y, x, y + BUTTON_H)))
        x -= w + BUTTON_GAP
    return Layout(width, height, lines, tuple(boxes))


def _button_w(button: Button, measure: Measure) -> int:
    wide = round(measure(button.label, BUTTON_PX, True))
    return max(HOLD_W, wide + 44) if button.hold else max(64, wide + 28)


class _Drop:
    """A body of the liquid: its middle, its top, and its size."""

    def __init__(self, x: float, top: float, w: float, h: float) -> None:
        self.x, self.top = Spring(x, 0.42, 0.74), Spring(top, 0.36, 0.72)
        self.w, self.h = Spring(w, 0.32, 0.76), Spring(h, 0.32, 0.8)
        self.grown = Spring(1.0, 0.3, 0.8)
        self.pull = Spring(REST_PULL, 0.4, 1.0)
        self.parts = (self.x, self.top, self.w, self.h, self.grown, self.pull)

    @property
    def still(self) -> bool:
        return all(part.still for part in self.parts)

    def step(self, dt: float) -> None:
        for part in self.parts:
            part.step(dt)

    @property
    def left(self) -> float:
        return self.x.value - self.w.value / 2

    def blob(self, radius: float) -> Blob:
        """Falling, a drop is a little longer and thinner, as real ones are."""
        rush = share(abs(self.top.speed), 0, 1400)
        grown = max(0.0, self.grown.value)
        half_h = self.h.value / 2
        return Blob(
            self.x.value,
            self.top.value + half_h,
            max(0.0, self.w.value / 2 * grown * (1 - rush * 0.14)),
            max(0.0, half_h * grown * (1 + rush * 0.2)),
            radius,
            max(1.0, self.pull.value),
        )


class _Text:
    """A word on the panel, in pixels from the panel's corner."""

    __slots__ = ("alpha", "goal", "label", "leaving", "px", "strong", "text", "wait", "x", "y")

    def __init__(self, text: str, label: bool, spot: tuple[float, float], wait: float) -> None:
        self.text, self.label, self.goal, self.wait = text, label, spot, wait
        self.px, self.strong = (LABEL_PX, True) if label else (TEXT_PX, False)
        self.x, self.y = spot
        self.alpha = 0.0
        self.leaving = False

    @property
    def settled(self) -> bool:
        return self.alpha == 1.0 and (self.x, self.y) == self.goal

    def step(self, dt: float) -> None:
        if self.leaving:
            self.alpha = towards(self.alpha, 0.0, dt, 36)
            return
        self.wait -= dt
        if self.wait <= 0:
            self.alpha = towards(self.alpha, 1.0, dt, 16)
        self.x = towards(self.x, self.goal[0], dt, 22)
        self.y = towards(self.y, self.goal[1], dt, 22)


class _Button:
    def __init__(self, button: Button, box: Box) -> None:
        self.label, self.primary, self.hold = button.label, button.primary, button.hold
        self.box = box
        self.shown, self.hover, self.armed = 0.0, 0.0, 0.0
        self.wait = 0.06  # the panel makes room first
        self.size = Spring(1.0, 0.2, 0.7)


class _Hanging:
    """A bubble: a timer or the notetaker."""

    def __init__(self, bubble: Bubble, drop: _Drop) -> None:
        self.bubble, self.drop = bubble, drop
        self.leaving = False
        self.named = False  # its name is over its number


def _count(bubble: Bubble) -> str:
    """The number in it."""
    if bubble.kind == "job":
        return bubble.text or f"{math.floor(bubble.share * 100)}%"
    return clock_text(bubble.left_s)


def _glyph(name: str, x: float, y: float, color: RGB, alpha: float, clip: int) -> list[Mark]:
    """One of the orb's icons, small."""
    return [
        Mark(x + dx * 9, y + dy * 9, 0.9, 0.9, 0.9, color, alpha, clip=clip)
        for dx, dy in points(name, GLYPH_DOTS)
    ]


def _tag(bubble: Bubble) -> str:
    return bubble.label[:10] if bubble.kind == "timer" else bubble.label


class _Spark:
    """Thrown off by a button that is full."""

    def __init__(self, x: float, y: float, index: int) -> None:
        turn = index / SPARKS * TURN
        fast = 110 + 130 * (index * 0.618 % 1)
        self.x, self.y = x, y
        self.dx, self.dy = math.cos(turn) * fast * 1.5, math.sin(turn) * fast
        self.left = 1.0

    def step(self, dt: float) -> None:
        self.left -= dt * 1.9
        self.x += self.dx * dt
        self.y += self.dy * dt
        slower = 0.96 ** (dt * 60)
        self.dx, self.dy = self.dx * slower, self.dy * slower + 260 * dt


class _Wheel:
    """The steps of a job rolling past: the one that is running in the middle, what is done above
    it, what comes next below."""

    def __init__(self) -> None:
        self.rows: tuple[str, ...] = ()
        self.seen = 0.0  # all of it
        self.at = Spring(0.0, 0.42, 0.78)
        self.bar = Spring(0.0, 0.5, 1.0)
        self.now = 0
        self.ticks: list[float] = []
        self.fresh: list[float] = []  # a step whose words changed fades in

    def show(self, rows: tuple[str, ...], at: int, calm: bool) -> None:
        middle = min(at, len(rows) - 1)
        if self.seen == 0:  # it was not there: begin with things as they are
            self.at.jump(middle)
            self.bar.jump(at / len(rows))
            self.ticks = [float(i < at) for i in range(len(rows))]
            self.fresh = [1.0] * len(rows)
        self.fresh = [
            self.fresh[i] if self.seen == 0 or self.rows[i : i + 1] == (row,) else 0.0
            for i, row in enumerate(rows)
        ]
        self.ticks = [*self.ticks, *[0.0] * len(rows)][: len(rows)]
        self.rows, self.now = rows, at
        part = at + 0.6 if at < len(rows) else at  # some of the step that is running
        if calm:
            self.at.jump(middle)
            self.bar.jump(part / len(rows))
        else:
            self.at.go(middle)
            self.bar.go(part / len(rows))

    def step(self, dt: float, shown: bool, calm: bool) -> None:
        self.seen = towards(self.seen, float(shown), dt, 14 if shown else 30)
        if calm:
            self.seen = float(shown)
        self.at.step(dt)
        self.bar.step(dt)
        for i, tick in enumerate(self.ticks):
            goal = float(i < self.now)
            self.ticks[i] = goal if calm else towards(tick, goal, dt, 12)
        self.fresh = [1.0 if calm else towards(f, 1.0, dt, 16) for f in self.fresh]


# A check mark as dots, like everything the orb draws: down to its foot, then up.
CHECK = tuple(
    (-5 + 4 * p / 5, 4 * p / 5) if p <= 5 else (-1 + 7 * (p - 5) / 10, 4 - 9 * (p - 5) / 10)
    for p in range(16)
)


class Stage:
    def __init__(self, scale: float = 1.0, *, lip: bool = True, calm: bool = False) -> None:
        self.scale = scale
        # A multiple of 64 wide: rows of such a picture come back from the graphics chip in one go.
        self.size = (math.ceil(CANVAS_W * scale / 64) * 64, round(CANVAS_H * scale))
        self.middle = self.size[0] / scale / 2
        self.lip = lip  # a small lip stays at the edge of the screen while Jarvis waits
        self.calm = calm  # no movement: Windows' animation effects are off
        self.orb = Orb()
        self.boxes: dict[str, Box] = {}  # the buttons that take clicks now, in window pixels
        self._now = 0.0
        self._later: list[tuple[float, Callable[[], None]]] = []
        self._open = self._spread = False
        self._view = View()
        self._plan = layout(View())
        self._planned: tuple[object, ...] = ()
        self._main = _Drop(self.middle, AWAY, BALL, BALL)
        self._lip_w = Spring(LIP_HALF_W, 0.4, 0.5)
        self._lip_h = Spring(LIP_H if lip else LIP_AWAY, 0.36, 0.45)
        self._texts: dict[tuple[object, ...], _Text] = {}
        self._old: list[_Text] = []  # words on their way out
        self._buttons: dict[str, _Button] = {}
        self._hanging: dict[str, _Hanging] = {}
        self._light = 0.0
        self._flash = 0.0
        self._wheel = _Wheel()
        self._sparks: list[_Spark] = []
        self._full = 0.0
        self._landed = RING_S  # how long ago the orb came home
        self._orb_y = Spring(PAD_Y + ORB_BOX / 2, 0.3, 0.82)  # its middle, from the panel's top
        self._dock = 0.0  # its empty place, while it is out

    # What the window asks

    def orb_at(self) -> tuple[float, float]:
        """The middle of the orb's place, in window pixels, also while the orb is out."""
        x, y, _ = self._orb_place()
        return x * self.scale, y * self.scale

    def welcome(self) -> None:
        """The orb is home again."""
        self._landed = 0.0

    @property
    def gone(self) -> bool:
        """The panel is back in the edge of the screen."""
        return not self._open and self._main.top.value <= AWAY + 1

    @property
    def still(self) -> bool:
        """Nothing moves, so the same picture can stay up. A timer's numbers may still change."""
        return (
            self.gone
            and not self._later
            and not self._texts
            and not self._old
            and self._light == 0
            and self._flash == 0
            and not self._sparks
            and self._lip_w.still
            and self._lip_h.still
            and self._main.still
            and all(item.drop.still and not item.leaving for item in self._hanging.values())
        )

    @property
    def empty(self) -> bool:
        """There is nothing to see at all, so the window can go."""
        return self.still and not self.lip and not self._hanging

    def panel(self) -> Box:
        """The panel itself, in window pixels, without the light around it."""
        main = self._main
        spots = main.left, main.top.value, main.left + main.w.value, main.top.value + main.h.value
        x0, y0, x1, y1 = (round(spot * self.scale) for spot in spots)
        return x0, y0, x1, y1

    # One picture

    def step(
        self, view: View, dt: float, mouse: tuple[int, int] | None = None, held: str = ""
    ) -> Scene:
        """The scene `dt` seconds later. `mouse` is where the pointer is in window pixels, `held`
        the button it is holding down."""
        dt = min(max(dt, 0.0), 0.05)  # after a pause, start at the beginning of the movement
        self._now += dt
        due = [action for at, action in self._later if at <= self._now]
        self._later = [item for item in self._later if item[0] > self._now]
        for action in due:
            action()
        if view.away and view.state in ("tool", "thinking") and not view.steps:
            view = replace(view, label="", text="", buttons=())  # what it does is to be seen there
        if view.visible:
            self._view = view
        self._move_main(view)
        self._move_bubbles(view.bubbles, dt)
        self._move_lip()
        for part in (self._lip_w, self._lip_h):
            part.step(dt)
        self._main.step(dt)
        self._orb_y.step(dt)
        self._fade(view, dt, mouse, held)
        self._fill(view, dt)
        self.orb.blush = self._full
        level = max(view.level, self._full * 0.8)
        self.orb.step(dt, self._view.state, level, self._view.icon, self.calm)
        return self._compose()

    def _after(self, seconds: float, action: Callable[[], None]) -> None:
        if self.calm:
            action()
        else:
            self._later.append((self._now + seconds, action))

    def _go(self, spring: Spring, goal: float, response: float = 0.0, damping: float = 0.0) -> None:
        if self.calm:
            spring.jump(goal)
        elif spring.goal != goal:
            spring.go(goal, response, damping)

    def _snap(self, value: float) -> float:
        """The nearest whole pixel of the screen, where letters and edges are sharp."""
        return round(value * self.scale) / self.scale

    def _measure(self, text: str, px: int, strong: bool) -> float:
        return font(max(6, round(px * self.scale)), strong).getlength(text) / self.scale

    # The panel

    def _move_main(self, view: View) -> None:
        if view.visible and not self._open:
            self._fall()
        elif not view.visible and self._open:
            self._rise()
        if not self._open:
            return
        slim = view.away and not (view.label or view.text or view.steps)
        key = (view.label, view.text, view.buttons, view.steps, slim)
        if view.steps:
            self._wheel.show(self._wheel_rows(view), view.at, self.calm)
        if key == self._planned:
            return
        before, self._planned = self._plan, key
        self._plan = layout(view, self._measure)
        if self._spread:
            self._resize(before)

    def _wheel_rows(self, view: View) -> tuple[str, ...]:
        if self._planned[3:4] != (view.steps,):
            return layout(view, self._measure).steps
        return self._plan.steps

    def _fall(self) -> None:
        """A drop lets go of the lip, and opens on the way down."""
        main = self._main
        self._open, self._planned = True, ()
        self._later.clear()
        if main.top.value < -BALL:
            for spring, start in ((main.w, BALL), (main.h, BALL), (main.top, -BALL - 10.0)):
                spring.jump(start)
        self._go(main.top, self._snap(TOP), 0.36, 0.7)
        if not self.calm:
            main.pull.jump(FALL_PULL)
            self._lip_h.speed += 150
        self._after(0.05, self._unfold)
        self._after(0.13, lambda: self._go(main.pull, REST_PULL, 0.4, 1.0))

    def _unfold(self) -> None:
        self._spread = True
        self._resize(None)

    def _resize(self, before: Layout | None) -> None:
        plan, main = self._plan, self._main
        # A word more while you talk only needs a small, quiet step.
        small = before is not None and plan.height == before.height
        small = small and before is not None and abs(plan.width - before.width) < 60
        w = 2 * round(plan.width * self.scale / 2) / self.scale
        self._go(main.w, w, 0.3 if small else 0.34, 0.9 if small else 0.76)
        self._go(main.h, self._snap(plan.height), 0.3, 0.82)
        self._go(self._orb_y, ROW_Y if plan.steps else PAD_Y + ORB_BOX / 2)
        self._write()

    def _rise(self) -> None:
        """Everything at once and faster than it came: the drop closes and the edge swallows it."""
        main = self._main
        self._open = self._spread = False
        self._later.clear()
        self._drop_words(list(self._texts))
        for spring in (main.w, main.h):
            self._go(spring, BALL - 16.0, 0.2, 0.95)
        self._go(main.pull, FALL_PULL, 0.12, 1.0)
        self._after(0.06, lambda: self._go(main.top, AWAY, 0.3, 1.0))
        self._after(0.18, self._ripple)

    def _ripple(self) -> None:
        if not self.calm:
            self._lip_h.speed += 130
            self._lip_w.speed += 260

    def _move_lip(self) -> None:
        self._go(self._lip_h, LIP_H if self.lip else LIP_AWAY)
        self._go(self._lip_w, LIP_HALF_W)

    # Words

    def _write(self) -> None:
        """Give every word its place. Words that stay slide there; new ones fade in, one just
        after the other when the whole text is new; old ones leave at once."""
        view, plan = self._view, self._plan
        wanted: dict[tuple[object, ...], tuple[str, bool, tuple[float, float]]] = {}
        left = PAD_X + ORB_BOX + GAP
        block = LABEL_H + LINE_H * len(plan.lines)
        top = PAD_Y + max(0, (ORB_BOX - block) / 2)
        if view.label:
            wanted["label", view.label] = view.label, True, (self._snap(left), self._snap(top))
        seen: dict[str, int] = {}
        for row, line in enumerate(plan.lines):
            y = self._snap(top + LABEL_H + LINE_H * row)
            words, start = line.split(" "), 0
            for word in words:
                x = self._snap(left + self._measure(line[:start], TEXT_PX, False))
                seen[word] = seen.get(word, 0) + 1
                wanted["text", word, seen[word]] = word, False, (x, y)
                start += len(word) + 1
        before = [key for key in self._texts if key[0] == "text"]
        kept = [key for key in before if key in wanted]
        # More of the same sentence: its words stay. Another sentence that happens to share a word
        # is a new one, or that word would wander about between the others.
        new_text = len(kept) * 2 <= len(before)
        gone = [key for key in self._texts if key not in wanted or (new_text and key[0] == "text")]
        self._drop_words(gone)
        rank = 0
        for key, (word, label, spot) in wanted.items():
            text = self._texts.get(key)
            if text is not None:
                far = spot[1] != text.goal[1] or abs(spot[0] - text.x) > 40
                text.goal = spot
                if far or self.calm:  # on another line now: words do not fly across the text
                    text.x, text.y = spot
                continue
            wait = 0.04 if gone else 0.0
            if new_text and not label:
                wait = 0.05 + min(0.12, rank * 0.012)
                rank += 1
            self._texts[key] = _Text(word, label, spot, wait)

    def _drop_words(self, keys: Sequence[tuple[object, ...]]) -> None:
        for key in keys:
            text = self._texts.pop(key)
            text.leaving = True
            if text.alpha > 0:
                self._old.append(text)

    def _fade(self, view: View, dt: float, mouse: tuple[int, int] | None, held: str) -> None:
        for text in (*self._texts.values(), *self._old):
            text.step(dt)
        self._old = [text for text in self._old if text.alpha > 0]
        self._press(view, dt, mouse, held)
        self._press_bubbles(view, mouse)
        self._wheel.step(dt, bool(view.steps) and self._spread, self.calm)
        self._dock = towards(self._dock, float(view.away), dt, 14)
        self._landed = min(RING_S, self._landed + dt)
        loud = self.orb.level
        goal = 0.18 + loud * 0.5 if self._open else 0.0
        self._light = towards(self._light, goal, dt, 12)
        self._flash = towards(self._flash, 0.0, dt, 4)

    def _fill(self, view: View, dt: float) -> None:
        """The button that is held, and what flies off when it is full."""
        before, self._full = self._full, view.full
        if view.full >= 1 > before and not self.calm:
            for button, box in self._plan.buttons:
                if button.hold:
                    x = self._main.left + (box[0] + box[2]) / 2
                    y = self._main.top.value + (box[1] + box[3]) / 2
                    self._sparks = [_Spark(x, y, i) for i in range(SPARKS)]
        for spark in self._sparks:
            spark.step(dt)
        self._sparks = [spark for spark in self._sparks if spark.left > 0]

    # Buttons

    def _press(self, view: View, dt: float, mouse: tuple[int, int] | None, held: str) -> None:
        plan = self._plan.buttons if self._spread else ()
        wanted = {button.id for button, _ in plan}
        self._buttons = {key: item for key, item in self._buttons.items() if key in wanted}
        self.boxes = {}
        main = self._main
        for asked, box in plan:
            button_id = asked.id
            button = self._buttons.get(button_id)
            if button is None or (button.label, button.box) != (asked.label, box):
                button = self._buttons[button_id] = _Button(asked, box)
            place = self._place(box)
            over = mouse is not None and place[0] <= mouse[0] < place[2]
            over = over and mouse is not None and place[1] <= mouse[1] < place[3]
            button.wait -= dt
            if button.wait <= 0 or self.calm:
                button.shown = towards(button.shown, 1.0, dt, 16)
            button.armed = towards(button.armed, float(view.armed), dt, 12)
            button.hover = towards(button.hover, float(over and view.armed), dt, 22)
            self._go(button.size, (0.97 if button.hold else 0.95) if held == button_id else 1.0)
            button.size.step(dt)
            near = abs(main.top.value - main.top.goal) < 3 and abs(main.h.value - main.h.goal) < 3
            if view.visible and view.armed and near and button.shown > 0.9:
                self.boxes[button_id] = place

    def _press_bubbles(self, view: View, mouse: tuple[int, int] | None) -> None:
        for item in self._hanging.values():
            drop = item.drop
            if item.leaving or not item.bubble.press:
                continue
            place = self._pixels(
                drop.left, drop.top.value, drop.left + drop.w.value, drop.top.value + drop.h.value
            )
            over = mouse is not None and place[0] <= mouse[0] < place[2]
            over = over and mouse is not None and place[1] <= mouse[1] < place[3]
            self._go(drop.grown, 1.07 if over else 1.0)
            if abs(drop.top.value - drop.top.goal) < 3 and view.state != "confirm":
                self.boxes[f"{PRESSED}:{item.bubble.id}"] = place

    def _place(self, box: Box) -> Box:
        left, top = self._main.left, self._main.top.value
        return self._pixels(left + box[0], top + box[1], left + box[2], top + box[3])

    def _pixels(self, *spots: float) -> Box:
        x0, y0, x1, y1 = (round(spot * self.scale) for spot in spots)
        return x0, y0, x1, y1

    # Bubbles

    def _move_bubbles(self, bubbles: Sequence[Bubble], dt: float) -> None:
        main = self._main
        room = BUBBLES_BESIDE if self._open else BUBBLES_ALONE
        shown = {bubble.id: bubble for bubble in bubbles[:room]}
        named = sum(bubble.kind == "timer" for bubble in bubbles) > 1
        for key, item in list(self._hanging.items()):
            if key in shown:
                item.bubble = shown[key]
            elif not item.leaving:
                self._take_back(item)
            elif item.drop.grown.value < 0.05 or item.drop.top.value < -BUBBLE_H - 40:
                del self._hanging[key]
        for key, bubble in shown.items():
            item = self._hanging.get(key)  # type: ignore[assignment]
            if item is None or item.leaving:
                self._hanging[key] = self._let_go(bubble)
            self._hanging[key].named = bubble.kind in ("event", "job") or (
                named and bubble.kind == "timer"
            )
        row = [item for key in shown if not (item := self._hanging[key]).leaving]
        widths = [self._snap(self._bubble_width(item)) for item in row]
        # The first hangs on the right of the panel, the second on the left, so that the panel
        # itself never moves. Alone they share the middle.
        if self._open:
            top = TOP + (PAD_Y * 2 + ORB_BOX - BUBBLE_H) / 2
            width = main.w.goal if self._spread else BALL
            spots = [
                self.middle + side * (width / 2 + BUBBLE_GAP + w / 2)
                for side, w in zip((1, -1), widths, strict=False)
            ]
        else:
            top, spots = TOP, []
            total = sum(widths) + BUBBLE_GAP * (len(widths) - 1)
            order = [1, 0, 2][: len(row)] if len(row) > 1 else range(len(row))
            left, places = self.middle - total / 2, {}
            for index in order:
                places[index] = left + widths[index] / 2
                left += widths[index] + BUBBLE_GAP
            spots = [places[index] for index in range(len(row))]
        for item, width, x in zip(row, widths, spots, strict=True):
            self._go(item.drop.x, self._snap(x), 0.42, 0.74)
            self._go(item.drop.top, self._snap(top), 0.36, 0.76)
            self._go(item.drop.w, width, 0.36, 0.76)
        for item in self._hanging.values():
            item.drop.step(dt)

    def _let_go(self, bubble: Bubble) -> _Hanging:
        """A new bubble pinches off the panel, or falls from the lip when there is no panel."""
        main = self._main
        drop = _Drop(main.x.value, main.top.value + 14, BUBBLE_H, BUBBLE_H)
        if self.calm:
            return _Hanging(bubble, drop)
        if self._open:
            drop.grown.value = 0.3
        else:
            drop.top.jump(-BUBBLE_H - 24.0)
            self._lip_h.speed += 90
        drop.pull.value = 30.0
        drop.pull.go(BUBBLE_GAP, 0.5, 1.0)
        drop.grown.goal = 1.0
        return _Hanging(bubble, drop)

    def _take_back(self, item: _Hanging) -> None:
        """It flows back into the panel and nudges it, or up into the lip."""
        item.leaving = True
        drop = item.drop
        self._go(drop.pull, 30.0, 0.12, 1.0)
        if not self._open:
            self._go(drop.w, BUBBLE_H, 0.22, 0.9)
            self._go(drop.top, -BUBBLE_H - 44.0, 0.34, 1.0)
            self._after(0.12, self._ripple)
            return
        self._go(drop.x, self._main.x.value, 0.34, 0.9)
        self._go(drop.w, BUBBLE_H, 0.26, 0.9)
        self._go(drop.grown, 0.0, 0.4, 1.0)
        if not self.calm:
            self._flash = 1.0

            def nudge() -> None:
                self._main.w.speed += 220

            self._after(0.12, nudge)

    def _bubble_width(self, item: _Hanging) -> float:
        bubble = item.bubble
        if bubble.kind == "mic" or (bubble.kind == "song" and (self._open or not bubble.text)):
            return BUBBLE_H
        if bubble.kind == "song":
            return 38 + self._measure(self._song_words(bubble), BUTTON_PX, False) + 18
        px, strong = (13, True) if item.named else (TEXT_PX, True)
        parts = _count(bubble)
        wide = sum(self._measure("0" if part.isdigit() else part, px, strong) for part in parts)
        if item.named:
            wide = max(wide, self._measure(_tag(bubble), 10, True))
        return 38 + wide + 16

    def _song_words(self, bubble: Bubble) -> str:
        return wrap(bubble.text, font(BUTTON_PX), SONG_W, 1)[0]

    # The picture

    def _compose(self) -> Scene:
        orb, main, view = self.orb, self._main, self._view
        flash = self._flash
        scene = Scene(
            rim=mix(RIM, orb.color, 0.5 * share(self._light, 0, 0.18)),
            glow=mix(orb.color, AMBER, flash),
            glow_share=self._light + flash * 0.5 + self._full * 0.45,
            wave=self._now % 60 if 0 < self._full < 1 and not self.calm else 0.0,
        )
        lip = self._lip_h.value
        if lip > LIP_AWAY + 1:
            half = max(1.0, lip / 2 + 12)
            wide = max(10.0, self._lip_w.value)
            scene.blobs.append(Blob(self.middle, lip / 2 - 12, wide, half, 8.0, REST_PULL))
        if not self.gone:
            round_off = 1 - share(main.w.value, BALL, BALL + 60)
            scene.blobs.append(main.blob(RADIUS + (BALL / 2 - RADIUS) * round_off))
            self._draw_panel(scene, view, len(scene.blobs) - 1)
        for item in self._hanging.values():
            scene.blobs.append(item.drop.blob(BUBBLE_H / 2))
            self._draw_bubble(scene, item, len(scene.blobs) - 1)
        for spark in self._sparks:  # over everything, and out of the panel
            r = 3.4 * spark.left + 0.4
            burnt = mix(GREEN, REC, spark.left)
            scene.marks.append(Mark(spark.x, spark.y, r, r, r, burnt, spark.left))
        return scene

    def _orb_place(self) -> tuple[float, float, float]:
        """The orb's middle and its half size, in unscaled pixels of the window. It waits in the
        middle of the closed drop and makes room when that opens."""
        main = self._main
        w, h = main.w.value, main.h.value
        aside = share(w, BALL + 4, BALL + 90)
        x = main.x.value + (main.left + PAD_X + ORB_BOX / 2 - main.x.value) * aside
        y = main.top.value + min(h / 2, self._orb_y.value)
        return x, y, ORB_BOX / 2 * share(h, 0, BALL - 6)

    def _draw_panel(self, scene: Scene, view: View, clip: int) -> None:
        orb, main = self.orb, self._main
        left, top, w, h = main.left, main.top.value, main.w.value, main.h.value
        x, y, half = self._orb_place()
        half *= 1 + 0.12 * self._full
        color = orb.color
        if self._dock > 0.02 and view.away:
            seen = 0.35 * self._dock * share(h, SLIM_H + 6, BALL - 6)
            scene.marks.append(Mark(x, y, 13, 13, 13, QUIET, seen, 1.6, clip=clip))
        if self._landed < RING_S and not self.calm:
            part = self._landed / RING_S
            reach = 12 + (RING - 12) * (1 - (1 - part) ** 3)
            scene.marks.append(Mark(x, y, reach, reach, reach, GREEN, 0.8 * (1 - part), 2.0))
        for dot in orb.dots() if not view.away else ():
            if dot.alpha >= 0.02:
                r = dot.size * half * 2
                scene.marks.append(
                    Mark(
                        x + dot.x * half * 0.92,
                        y + dot.y * half * 0.92,
                        r,
                        r,
                        r,
                        color,
                        dot.alpha,
                        clip=clip,
                    )
                )
        if view.share is not None and self._buttons:
            seen = min(button.shown for button in self._buttons.values())
            room = max(0.0, w - 2 * RADIUS)
            length = room * view.share
            if length > 3:
                middle = left + RADIUS + length / 2
                scene.marks.append(
                    Mark(middle, top + h - 6, length / 2, 1.5, 1.5, color, seen, clip=clip)
                )
        self._draw_wheel(scene, left, top, w, h, clip)
        for text in (*self._old, *self._texts.values()):
            ink = mix(QUIET, color, 0.7) if text.label else INK
            rise = 0.0 if self.calm or text.leaving else (1 - text.alpha) * 6
            scene.words.append(
                Word(
                    text.text,
                    text.px,
                    text.strong,
                    left + text.x,
                    top + text.y + rise,
                    ink,
                    text.alpha,
                    clip=clip,
                )
            )
        for button in self._buttons.values():
            self._draw_button(scene, button, left, top, clip)

    def _draw_wheel(
        self, scene: Scene, left: float, top: float, w: float, h: float, clip: int
    ) -> None:
        wheel = self._wheel
        if wheel.seen < 0.02:
            return
        x = left + TICK_X
        for i, row in enumerate(wheel.rows):
            off = i - wheel.at.value
            seen = share(1 - abs(off) * 0.62) * wheel.seen
            if seen < 0.02:
                continue
            y = top + ROW_Y + off * ROW_GAP
            zoom = 1 - min(1.0, abs(off)) * 0.10
            shift = self._measure(row, TEXT_PX, False) * (1 - zoom) / 2  # smaller from the left
            spot = left + STEP_X - shift, y - 11
            if off == 0:
                spot = self._snap(spot[0]), self._snap(spot[1])
            ink = seen * wheel.fresh[i]
            scene.words.append(Word(row, TEXT_PX, False, *spot, INK, ink, zoom, clip))
            tick, running = wheel.ticks[i], i == wheel.now
            dim = seen * (1 - tick) * (0.35 if running else 0.5)
            if dim > 0.01:
                scene.marks.append(Mark(x, y, 6, 6, 6, QUIET, dim, 2.0, clip=clip))
            if running and tick < 0.5:
                for n in range(7):
                    turn = (0.0 if self.calm else self._now * 7) - n * 0.27
                    at = x + 5 * math.cos(turn), y + 5 * math.sin(turn)
                    scene.marks.append(
                        Mark(*at, 1.1, 1.1, 1.1, TOOL, seen * (1 - n / 7), clip=clip)
                    )
            for n in range(round(tick * len(CHECK))):
                dx, dy = CHECK[n]
                scene.marks.append(Mark(x + dx, y + dy, 1.1, 1.1, 1.1, GREEN, seen, clip=clip))
        seen = wheel.seen * share(h, WHEEL_H - 30, WHEEL_H - 8)
        room = w - 48
        if seen > 0.02 and room > 3:
            y, long = top + h - 8, max(3.0, room * share(wheel.bar.value))
            middle = left + 24 + room / 2
            scene.marks.append(Mark(middle, y, room / 2, 1.5, 1.5, WHITE, 0.1 * seen, clip=clip))
            middle = left + 24 + long / 2
            scene.marks.append(Mark(middle, y, long / 2, 1.5, 1.5, TOOL, seen, clip=clip))

    def _draw_button(
        self, scene: Scene, button: _Button, left: float, top: float, clip: int
    ) -> None:
        x0, y0, x1, y1 = button.box
        color = self.orb.color if button.primary else mix(PANEL, QUIET, 0.18)
        ink = DARK if button.primary and not button.hold else INK
        if button.hold:
            color = mix(PANEL, FULL_RED, 0.3)
        color = mix(color, (255, 255, 255), (0.25 if button.primary else 0.12) * button.hover)
        # Not taking clicks yet, and it looks it.
        color = mix(PANEL, color, 0.45 + 0.55 * button.armed)
        if button.hold or not button.primary:
            ink = mix(PANEL, ink, 0.6 + 0.4 * button.armed)
        size, rise = button.size.value, 0.0 if self.calm else (1 - button.shown) * 8
        x, y = left + (x0 + x1) / 2, top + (y0 + y1) / 2 + rise
        half_w, half_h = (x1 - x0) / 2 * size, (y1 - y0) / 2 * size
        scene.marks.append(Mark(x, y, half_w, half_h, half_h, color, button.shown, clip=clip))
        if button.hold and self._full > 0:
            full = Mark(x, y, half_w, half_h, half_h, FULL_RED, button.shown, 0, self._full, clip)
            scene.marks.append(full)
        wide = math.ceil(self._measure(button.label, BUTTON_PX, True) * self.scale) / self.scale
        spot = self._snap((x0 + x1 - wide) / 2), self._snap((y0 + y1) / 2 - 9)
        scene.words.append(
            Word(
                button.label,
                BUTTON_PX,
                True,
                left + spot[0],
                top + spot[1] + rise,
                ink,
                button.shown,
                size,
                clip,
            )
        )

    def _draw_bubble(self, scene: Scene, item: _Hanging, clip: int) -> None:
        drop, bubble = item.drop, item.bubble
        seen = share(drop.grown.value, 0.6, 1.0)
        if not self.gone:
            apart = abs(drop.x.value - self._main.x.value)
            touching = apart - (drop.w.value + self._main.w.value) / 2
            seen *= share(touching, -26, -6)
        if seen <= 0:
            return
        left, middle = drop.left, drop.top.value + drop.h.value / 2
        x = left + 21
        if bubble.kind == "notes":  # recording, the way every recorder shows it
            scene.marks.append(Mark(x, middle, 5, 5, 5, REC, seen, clip=clip))
            scene.marks.append(Mark(x, middle, 10, 10, 10, REC, 0.45 * seen, 1.8, clip=clip))
        elif bubble.kind == "song":
            high = BARS[int(bubble.left_s * 4) % len(BARS)] if bubble.going else (2, 2, 2, 2)
            first = (drop.x.value if drop.w.value < BUBBLE_H + 4 else x) - 7.5
            for bar, half in enumerate(high):
                at = first + 5 * bar
                lit = seen if bubble.going else 0.5 * seen
                scene.marks.append(Mark(at, middle, 1.6, half, 1.6, GREEN, lit, clip=clip))
            if bubble.text and drop.w.value > BUBBLE_H + 12:
                spot, y = self._snap(left + 38), self._snap(middle - 9)
                words = self._song_words(bubble)
                shown = seen * share(drop.w.value, BUBBLE_H + 12, BUBBLE_H + 60)
                scene.words.append(Word(words, BUTTON_PX, False, spot, y, INK, shown, clip=clip))
            return
        elif bubble.kind == "mic":
            scene.marks += _glyph("mic", drop.x.value, middle, INK, 0.75 * seen, clip)
            for step in range(12):  # struck through
                off = -9 + 18 * step / 11
                spot = drop.x.value + off
                scene.marks.append(Mark(spot, middle + off, 1.2, 1.2, 1.2, REC, seen, clip=clip))
            return
        elif bubble.kind == "event":
            scene.marks += _glyph("calendar", x, middle, GREEN, seen, clip)
        elif bubble.kind == "job" and not bubble.text:
            scene.marks.append(Mark(x, middle, 10, 10, 10, TOOL, 0.27 * seen, 2.6, clip=clip))
            if bubble.share > 0:
                done = Mark(x, middle, 10, 10, 10, TOOL, seen, 2.6, bubble.share, clip=clip)
                scene.marks.append(done)
        elif bubble.kind in ("task", "job"):  # three dots, one after another: it works on something
            for dot in range(3):
                # Two pictures a second, so that a long task costs nothing to show.
                on = self.calm or dot == int(bubble.left_s * 2) % 3
                lit = (1.0 if on else 0.35) * seen
                at = x - 7 + 7 * dot
                scene.marks.append(Mark(at, middle, 2.4, 2.4, 2.4, INK, lit, clip=clip))
        else:
            scene.marks.append(Mark(x, middle, 10, 10, 10, AMBER, 0.27 * seen, 2.6, clip=clip))
            scene.marks.append(
                Mark(x, middle, 10, 10, 10, AMBER, seen, 2.6, bubble.share, clip=clip)
            )
        px, y = (13, middle - 3) if item.named else (TEXT_PX, middle - 11)
        spot = left + 38
        if item.named:
            scene.words.append(
                Word(_tag(bubble), 10, True, spot, middle - 14, QUIET, seen, clip=clip)
            )
        for part in _count(bubble):  # digit by digit, so nothing shakes as it counts
            scene.words.append(Word(part, px, True, spot, y, INK, seen, clip=clip))
            spot += self._snap(self._measure("0" if part.isdigit() else part, px, True))
