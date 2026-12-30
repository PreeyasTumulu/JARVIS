"""Letters, and the canvas that needs no graphics chip (Pillow, which Jarvis already uses).

`gpu.py` draws the notch wherever Direct3D 11 works. `PillowCanvas` draws the same scene as plain
rounded shapes, without the liquid, when it does not: on another system, or with a broken driver.
Both take their letters from here.
"""

from __future__ import annotations

import logging
import math
from functools import lru_cache

from PIL import Image, ImageChops, ImageDraw, ImageFont

from jarvis.notch.orb import RGB, Orb
from jarvis.notch.scene import Blob, Canvas, Mark, Scene, Word
from jarvis.platform.pixels import pixels

log = logging.getLogger(__name__)

MAX_LINES = 3

PANEL: RGB = (13, 15, 24)
INK: RGB = (238, 240, 250)
QUIET: RGB = (160, 167, 196)
DARK: RGB = (20, 16, 8)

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


def clock_text(seconds: float) -> str:
    total = max(0, math.ceil(seconds))
    if total >= 3600:
        return f"{total // 3600}:{total % 3600 // 60:02d}:{total % 60:02d}"
    return f"{total // 60}:{total % 60:02d}"


def mix(a: RGB, b: RGB, share: float) -> RGB:
    r, g, bl = (round(x + (y - x) * share) for x, y in zip(a, b, strict=True))
    return r, g, bl


def letters(text: str, px: int, strong: bool) -> Image.Image:
    """A piece of text as a grey picture, white where the ink goes."""
    face = font(px, strong)
    found = Image.new("L", (max(1, math.ceil(face.getlength(text)) + 2), max(1, round(px * 1.5))))
    ImageDraw.Draw(found).text((0, 0), text, font=face, fill=255)
    return found


class PillowCanvas:
    """The plain way: no liquid and no light, and a few milliseconds a picture."""

    name = "Pillow"
    fps_limit = 30

    def __init__(self, size: tuple[int, int], scale: float) -> None:
        self._size, self._scale = size, scale
        self._letters = lru_cache(maxsize=256)(letters)

    def paint(self, scene: Scene) -> bytes:
        frame = Image.new("RGBA", self._size, (0, 0, 0, 0))
        for blob in scene.blobs:
            self._blob(frame, blob, scene)
        small = [mark for mark in scene.marks if mark.half_w == mark.radius < 4 and not mark.ring]
        for mark in scene.marks:
            if mark not in small:
                self._mark(frame, mark)
        if small:
            self._dots(frame, small)
        for word in scene.words:
            self._word(frame, word)
        return pixels(frame)

    def close(self) -> None:
        self._letters.cache_clear()

    def _lay(self, frame: Image.Image, mask: Image.Image, color: RGB, x: float, y: float) -> None:
        """Paint a mask in one colour, cut off at the window's edges."""
        left, top = round(x), round(y)
        cut_x, cut_y = max(0, -left), max(0, -top)
        if cut_x >= mask.width or cut_y >= mask.height:
            return
        piece = Image.new("RGBA", mask.size, (*color, 0))
        piece.putalpha(mask)
        frame.alpha_composite(piece, (left + cut_x, top + cut_y), (cut_x, cut_y))

    def _blob(self, frame: Image.Image, blob: Blob, scene: Scene) -> None:
        s = self._scale
        w, h = round(blob.half_w * 2 * s), round(blob.half_h * 2 * s)
        x, y = (blob.x - blob.half_w) * s, (blob.y - blob.half_h) * s
        if w < 4 or h < 4 or y + h < 1:
            return
        radius, line = round(blob.radius * s), max(1, round(s))
        self._lay(frame, rounded((w, h), radius), mix(PANEL, scene.rim, 0.55), x, y)
        inner = rounded((w - 2 * line, h - 2 * line), max(1, radius - line))
        self._lay(frame, inner, PANEL, round(x) + line, round(y) + line)

    def _mark(self, frame: Image.Image, mark: Mark) -> None:
        s = self._scale
        w, h = round(mark.half_w * 2 * s), round(mark.half_h * 2 * s)
        if w < 1 or h < 1 or mark.alpha < 0.01:
            return
        if mark.ring:
            big = Image.new("L", (w * 4, w * 4), 0)
            ImageDraw.Draw(big).arc(
                (2, 2, w * 4 - 3, w * 4 - 3),
                -90,
                -90 + 360 * mark.share,
                fill=255,
                width=round(mark.ring * s * 4),
            )
            mask = big.resize((w, w), Image.Resampling.LANCZOS)
        else:
            mask = rounded((w, h), round(mark.radius * s))
            if mark.share < 1:  # filling up from the left
                mask.paste(0, (round(w * max(0.0, mark.share)), 0, w, h))
        if mark.alpha < 1:
            mask = mask.point([round(v * mark.alpha) for v in range(256)])
        x, y = (mark.x - mark.half_w) * s, (mark.y - mark.half_h) * s
        self._lay(frame, mask, mark.color, x, y)

    def _dots(self, frame: Image.Image, dots: list[Mark]) -> None:
        """All dots at once, at twice the size: dots can only be placed on whole pixels and would
        otherwise tremble as they move."""
        s = self._scale * 2
        left = math.floor(min(dot.x - dot.radius for dot in dots) * self._scale) - 2
        top = math.floor(min(dot.y - dot.radius for dot in dots) * self._scale) - 2
        right = math.ceil(max(dot.x + dot.radius for dot in dots) * self._scale) + 2
        bottom = math.ceil(max(dot.y + dot.radius for dot in dots) * self._scale) + 2
        layer = Image.new("L", ((right - left) * 2, (bottom - top) * 2), 0)
        for dot in dots:
            if dot.alpha < 0.02:
                continue
            sprite = _dot(max(2, round(dot.radius * s * 4)))
            shaded = sprite.point([round(v * min(1.0, dot.alpha)) for v in range(256)])
            x = round(dot.x * s - left * 2 - sprite.width / 2)
            y = round(dot.y * s - top * 2 - sprite.height / 2)
            area = (x, y, x + sprite.width, y + sprite.height)
            layer.paste(ImageChops.lighter(layer.crop(area), shaded), (x, y))
        self._lay(frame, layer.reduce(2), dots[0].color, left, top)

    def _word(self, frame: Image.Image, word: Word) -> None:
        if word.alpha < 0.01:
            return
        mask = self._letters(word.text, max(6, round(word.px * self._scale)), word.strong)
        if word.alpha < 1:
            mask = mask.point([round(v * word.alpha) for v in range(256)])
        self._lay(frame, mask, word.color, word.x * self._scale, word.y * self._scale)


def make_canvas(size: tuple[int, int], scale: float, *, chip: bool = True) -> Canvas:
    """The best canvas this PC has: its graphics chip, Direct3D without one, or Pillow."""
    if chip:
        for software in (False, True):
            try:
                from jarvis.notch.gpu import GpuCanvas

                canvas = GpuCanvas(size, scale, software=software)
            except (ImportError, OSError, AttributeError) as exc:
                log.info("No Direct3D 11 (%s): %s", "software" if software else "chip", exc)
                continue
            log.info("The notch is drawn by %s", canvas.name)
            return canvas
    log.info("The notch is drawn by Pillow, without the liquid")
    return PillowCanvas(size, scale)
