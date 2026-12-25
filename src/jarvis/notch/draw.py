"""Paints one frame of the notch with Pillow, which Jarvis already uses for the tray icon.

Nothing here touches Windows: `Painter.paint` returns a picture with real transparency and the
places its buttons ended up, and `window.py` puts that on the desktop. That split is what lets
the tests (and `jarvis notch preview`) look at every state on any machine.

A frame has to be cheap, because it is drawn 30 times a second next to a language model. Corners
and dots are drawn once at a high resolution and reused, and text is kept until it changes.
"""

from __future__ import annotations

import math
from collections import OrderedDict
from dataclasses import dataclass
from functools import lru_cache

from PIL import Image, ImageChops, ImageDraw, ImageFont

from jarvis.notch.model import Countdown, View
from jarvis.notch.orb import RGB, Orb

CANVAS_W, CANVAS_H = 640, 220  # unscaled pixels; the panel moves inside this
TOP = 10
RADIUS = 24
MIN_W, MAX_W = 208, 460
PAD_X, PAD_Y = 16, 12
ORB_BOX = 44
GAP = 12
LABEL_PX, TEXT_PX, BUTTON_PX = 12, 15, 13
LINE_H, LABEL_H = 20, 17
MAX_LINES = 3
BUTTON_H, BUTTON_GAP, BUTTON_TOP = 30, 8, 10
BUBBLE_W, BUBBLE_H, BUBBLE_GAP = 96, 40, 10

PANEL: RGB = (13, 15, 24)
EDGE: RGB = (58, 64, 92)
INK: RGB = (238, 240, 250)
QUIET: RGB = (160, 167, 196)
DARK: RGB = (20, 16, 8)

Box = tuple[int, int, int, int]
Font = ImageFont.FreeTypeFont | ImageFont.ImageFont

REGULAR = ("segoeui.ttf", "DejaVuSans.ttf", "Arial.ttf")
SEMIBOLD = ("seguisb.ttf", "segoeuib.ttf", "DejaVuSans-Bold.ttf", "Arial Bold.ttf")


@lru_cache(maxsize=16)
def font(px: int, strong: bool = False) -> Font:
    for name in SEMIBOLD if strong else REGULAR:
        try:
            return ImageFont.truetype(name, px)
        except OSError:
            continue
    return ImageFont.load_default(px)


@lru_cache(maxsize=32)
def _corner(radius: int) -> Image.Image:
    """The top left quarter of a smooth circle, drawn large and shrunk once."""
    big = Image.new("L", (radius * 8, radius * 8), 0)
    ImageDraw.Draw(big).ellipse((0, 0, radius * 16 - 1, radius * 16 - 1), fill=255)
    return big.resize((radius, radius), Image.Resampling.LANCZOS)


def rounded(size: tuple[int, int], radius: int) -> Image.Image:
    """A mask with smooth rounded corners."""
    w, h = max(1, size[0]), max(1, size[1])
    radius = max(1, min(radius, w // 2, h // 2))
    mask = Image.new("L", (w, h), 255)
    corner = _corner(radius)
    flipped = corner.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    mask.paste(corner, (0, 0))
    mask.paste(flipped, (w - radius, 0))
    mask.paste(corner.transpose(Image.Transpose.FLIP_TOP_BOTTOM), (0, h - radius))
    mask.paste(flipped.transpose(Image.Transpose.FLIP_TOP_BOTTOM), (w - radius, h - radius))
    return mask


@lru_cache(maxsize=512)
def _dot(quarter_px: int) -> Image.Image:
    """A smooth dot whose radius is `quarter_px` / 4 pixels."""
    radius = quarter_px / 4
    side = 2 * math.ceil(radius) + 2
    big = Image.new("L", (side * 8, side * 8), 0)
    mid = side * 4
    ImageDraw.Draw(big).ellipse(
        (mid - radius * 8, mid - radius * 8, mid + radius * 8, mid + radius * 8), fill=255
    )
    return big.resize((side, side), Image.Resampling.LANCZOS)


def draw_orb(orb: Orb, size: int) -> Image.Image:
    """The orb as a transparent square picture. Drawn at twice the size, because dots can only
    be placed on whole pixels and would otherwise tremble as they move."""
    side = size * 2
    glow = Image.new("L", (side, side), 0)
    half = side / 2
    for dot in orb.dots():
        if dot.alpha < 0.02:
            continue
        sprite = _dot(max(2, round(dot.size * side * 4)))
        shaded = sprite.point([round(v * dot.alpha) for v in range(256)])
        spot = (
            round(half + dot.x * half * 0.92 - sprite.width / 2),
            round(half + dot.y * half * 0.92 - sprite.height / 2),
        )
        area = (spot[0], spot[1], spot[0] + sprite.width, spot[1] + sprite.height)
        under = glow.crop(area)
        glow.paste(ImageChops.lighter(under, shaded), spot)
    out = Image.new("RGBA", (size, size), (*orb.color, 0))
    out.putalpha(glow.reduce(2))
    return out


def wrap(text: str, face: Font, width: float, lines: int = MAX_LINES) -> list[str]:
    """Break text into lines that fit. The last line ends in dots when something was left out."""
    rows: list[str] = []
    row = ""
    words = text.split()
    while words:
        word = words.pop(0)
        joined = f"{row} {word}".strip()
        if face.getlength(joined) <= width:
            row = joined
            continue
        if not row:  # one word wider than the panel, such as a web address: cut it
            keep = len(word)
            while keep > 1 and face.getlength(word[:keep]) > width:
                keep -= 1
            row, word = word[:keep], word[keep:]
        words.insert(0, word)
        rows.append(row)
        row = ""
        if len(rows) == lines:
            break
    if row:
        rows.append(row)
    if words and rows:
        last = rows[-1]
        while last and face.getlength(last + "...") > width:
            last = last[:-1]
        rows[-1] = last.rstrip() + "..."
    return rows


@dataclass(frozen=True)
class Layout:
    """Where everything goes for one view, in unscaled pixels from the panel's corner."""

    width: int
    height: int
    lines: tuple[str, ...]
    buttons: tuple[tuple[str, str, bool, Box], ...]  # id, label, primary, box


def layout(view: View) -> Layout:
    text_font, label_font = font(TEXT_PX), font(LABEL_PX, True)
    room = MAX_W - 2 * PAD_X - ORB_BOX - GAP
    lines = tuple(wrap(view.text, text_font, room)) if view.text else ()
    widest = max(
        [text_font.getlength(line) for line in lines] + [label_font.getlength(view.label)] + [0.0]
    )
    boxes: list[tuple[str, str, bool, Box]] = []
    left = PAD_X + ORB_BOX + GAP
    text_h = LABEL_H + LINE_H * len(lines)
    height = PAD_Y * 2 + max(ORB_BOX, text_h)
    if view.buttons:
        face = font(BUTTON_PX, True)
        x, y = left, PAD_Y + max(text_h, LABEL_H + LINE_H) + BUTTON_TOP
        for button in view.buttons:
            w = max(64, round(face.getlength(button.label)) + 28)
            if x > left and x + w > MAX_W - PAD_X:  # options that do not fit go below
                x, y = left, y + BUTTON_H + BUTTON_GAP
            boxes.append((button.id, button.label, button.primary, (x, y, x + w, y + BUTTON_H)))
            x += w + BUTTON_GAP
        widest = max(widest, max(box[2] for *_, box in boxes) - left)
        height = y + BUTTON_H + PAD_Y + 4
    width = round(min(MAX_W, max(MIN_W, left + widest + PAD_X + 6)))
    return Layout(width, height, lines, tuple(boxes))


def clock_text(seconds: float) -> str:
    total = max(0, math.ceil(seconds))
    if total >= 3600:
        return f"{total // 3600}:{total % 3600 // 60:02d}:{total % 60:02d}"
    return f"{total // 60}:{total % 60:02d}"


def _mix(a: RGB, b: RGB, share: float) -> RGB:
    r, g, bl = (round(x + (y - x) * share) for x, y in zip(a, b, strict=True))
    return r, g, bl


class Painter:
    """Draws frames and remembers the panel's size between them, so it grows and shrinks."""

    def __init__(self, scale: float = 1.0) -> None:
        self.scale = scale
        self._w = float(MIN_W)
        self._h = float(PAD_Y * 2 + ORB_BOX)
        self._open = 0.0  # 0 hidden, 1 fully there
        self._last: View | None = None  # drawn while it fades out
        self._texts: OrderedDict[tuple[str, int, bool, RGB], Image.Image] = OrderedDict()

    @property
    def size(self) -> tuple[int, int]:
        return self._px(CANVAS_W), self._px(CANVAS_H)

    @property
    def resting(self) -> bool:
        """Nothing is showing and nothing is moving, so there is no need to draw."""
        return self._open < 0.01

    def _px(self, value: float) -> int:
        return round(value * self.scale)

    def _text(self, text: str, px: int, strong: bool, color: RGB) -> Image.Image:
        key = (text, px, strong, color)
        found = self._texts.get(key)
        if found is None:
            face = font(max(6, self._px(px)), strong)
            found = Image.new(
                "RGBA", (max(1, math.ceil(face.getlength(text)) + 2), self._px(px * 1.5))
            )
            ImageDraw.Draw(found).text((0, 0), text, font=face, fill=(*color, 255))
            self._texts[key] = found
            if len(self._texts) > 64:
                self._texts.popitem(last=False)
        self._texts.move_to_end(key)
        return found

    def paint(self, view: View, orb: Orb, dt: float) -> tuple[Image.Image, dict[str, Box]]:
        """One frame, and where its buttons are in window pixels (none until they take clicks)."""
        if view.visible:
            self._last = view
        shown = self._last if self._last is not None else view
        plan = layout(shown)
        ease = 1 - math.exp(-14 * min(dt, 0.1))
        self._open += ((1.0 if view.visible else 0.0) - self._open) * ease
        if self._open < 0.02 and view.visible:  # appearing: start at the right size
            self._w, self._h = plan.width * 0.8, float(plan.height)
        self._w += (plan.width - self._w) * ease
        self._h += (plan.height - self._h) * ease

        frame = Image.new("RGBA", self.size, (0, 0, 0, 0))
        boxes: dict[str, Box] = {}
        if not self.resting:
            boxes = self._panel(frame, shown, plan, orb)
        if view.timer is not None:
            self._bubble(frame, view.timer)
        ready = view.visible and view.armed and self._open > 0.9
        return frame, boxes if ready else {}

    def _panel(self, frame: Image.Image, view: View, plan: Layout, orb: Orb) -> dict[str, Box]:
        w, h = self._px(self._w), self._px(self._h)
        left = (frame.width - w) // 2
        top = self._px(TOP - (1 - self._open) * 14)  # slides down as it appears
        panel = Image.new("RGBA", (w, h), (*PANEL, 255))
        self._share(panel, view, orb.color)
        side = self._px(ORB_BOX)
        ball = draw_orb(orb, side)
        orb_top = (self._px(PAD_Y * 2 + ORB_BOX) - side) // 2
        panel.alpha_composite(ball, (self._px(PAD_X), max(0, orb_top)))

        x = self._px(PAD_X + ORB_BOX + GAP)
        block = LABEL_H + LINE_H * len(plan.lines)
        y0 = PAD_Y + max(0, (ORB_BOX - block) / 2)
        self._put(
            panel,
            self._text(view.label, LABEL_PX, True, _mix(QUIET, orb.color, 0.7)),
            x,
            self._px(y0),
        )
        for i, line in enumerate(plan.lines):
            face = self._text(line, TEXT_PX, False, INK)
            self._put(panel, face, x, self._px(y0 + LABEL_H + LINE_H * i))
        boxes: dict[str, Box] = {}
        for button_id, label, primary, box in plan.buttons:
            place = self._button(panel, label, primary, box, orb.color, view.armed)
            boxes[button_id] = (place[0] + left, place[1] + top, place[2] + left, place[3] + top)

        radius = self._px(RADIUS)
        mask = rounded((w, h), radius)
        # A hairline edge: the shape in the edge colour with the panel laid one pixel inside it.
        edge = Image.new("RGBA", (w, h), (*_mix(EDGE, orb.color, 0.25), 255))
        inset = max(1, self._px(1))
        inner = Image.new("L", (w, h), 0)
        inner.paste(rounded((w - 2 * inset, h - 2 * inset), radius - inset), (inset, inset))
        edge.paste(panel, (0, 0), inner)
        edge.putalpha(mask.point([round(v * self._open) for v in range(256)]))
        frame.alpha_composite(edge, (left, max(0, top)))
        return boxes

    @staticmethod
    def _put(panel: Image.Image, picture: Image.Image, x: int, y: float) -> None:
        """Lay a picture on the panel, cut off at the panel's edge while it is still growing."""
        top = round(y)
        w, h = min(picture.width, panel.width - x), min(picture.height, panel.height - top)
        if w > 0 and h > 0:
            panel.alpha_composite(picture.crop((0, 0, w, h)), (x, top))

    def _button(
        self, panel: Image.Image, label: str, primary: bool, box: Box, color: RGB, armed: bool
    ) -> Box:
        x0, y0, x1, y1 = (self._px(v) for v in box)
        w, h = x1 - x0, y1 - y0
        back = color if primary else _mix(PANEL, QUIET, 0.18)
        ink = DARK if primary else INK
        if not armed:  # not taking clicks yet, and it looks it
            back, ink = _mix(PANEL, back, 0.45), _mix(PANEL, ink, 0.6)
        pill = Image.new("RGBA", (w, h), (*back, 255))
        words = self._text(label, BUTTON_PX, True, ink)
        self._put(pill, words, max(0, (w - words.width) // 2), (h - self._px(BUTTON_PX * 1.4)) / 2)
        pill.putalpha(rounded((w, h), h // 2))
        if y1 <= panel.height and x1 <= panel.width:
            panel.alpha_composite(pill, (x0, y0))
        return x0, y0, x1, y1

    def _share(self, panel: Image.Image, view: View, color: RGB) -> None:
        """Time left to answer, as a line along the bottom."""
        if view.share is None:
            return
        thick, inset = max(2, self._px(3)), self._px(RADIUS)
        length = round((panel.width - 2 * inset) * view.share)
        if length > 0:
            line = Image.new("RGBA", (length, thick), (*color, 255))
            panel.paste(line, (inset, panel.height - thick - self._px(4)))

    def _bubble(self, frame: Image.Image, timer: Countdown) -> None:
        """A running timer beside the panel, or in the middle when the panel is away."""
        w, h = self._px(BUBBLE_W), self._px(BUBBLE_H)
        middle = (frame.width - w) / 2
        beside = frame.width / 2 + self._px(self._w) / 2 + self._px(BUBBLE_GAP)
        left = round(min(middle + (beside - middle) * self._open, frame.width - w))
        bubble = Image.new("RGBA", (w, h), (*PANEL, 255))
        ring = self._px(20)
        big = Image.new("L", (ring * 4, ring * 4), 0)
        pen = ImageDraw.Draw(big)
        pen.arc((4, 4, ring * 4 - 5, ring * 4 - 5), 0, 360, fill=70, width=10)
        pen.arc(
            (4, 4, ring * 4 - 5, ring * 4 - 5), -90, -90 + 360 * timer.share, fill=255, width=10
        )
        arc = Image.new("RGBA", (ring, ring), (255, 190, 92, 0))
        arc.putalpha(big.resize((ring, ring), Image.Resampling.LANCZOS))
        bubble.alpha_composite(arc, (self._px(11), (h - ring) // 2))
        words = self._text(clock_text(timer.left_s), TEXT_PX, True, INK)
        self._put(bubble, words, self._px(38), (h - self._px(TEXT_PX * 1.4)) / 2)
        bubble.putalpha(rounded((w, h), h // 2))
        frame.alpha_composite(bubble, (left, self._px(TOP)))
