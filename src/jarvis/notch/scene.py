"""One moment of the notch as a list of shapes: what `stage.py` decides and a canvas draws.

Everything is in unscaled pixels from the top left corner of the window. A canvas (`gpu.py` on the
graphics chip, `draw.py` with Pillow) multiplies by the screen's scale.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import NamedTuple, Protocol

from jarvis.notch.orb import RGB


class Blob(NamedTuple):
    """A drop of the liquid. Drops that come close to each other flow together."""

    x: float  # its middle
    y: float
    half_w: float
    half_h: float
    radius: float
    pull: float  # from how far it reaches for the others; small once it hangs still


class Mark(NamedTuple):
    """A dot, a button, a line, or a ring."""

    x: float
    y: float
    half_w: float
    half_h: float
    radius: float
    color: RGB
    alpha: float
    ring: float = 0.0  # 0 is filled; otherwise the thickness of a ring
    share: float = 1.0  # how much of the ring is drawn, clockwise from the top; a filled shape
    # fills from the left, and its edge is a wave
    clip: int = -1  # the blob it may not leave


class Word(NamedTuple):
    """A piece of text that is drawn, moved, and faded as one."""

    text: str
    px: int
    strong: bool
    x: float  # its top left corner
    y: float
    color: RGB
    alpha: float
    zoom: float = 1.0  # around its middle
    clip: int = -1


@dataclass
class Scene:
    blobs: list[Blob] = field(default_factory=list)
    marks: list[Mark] = field(default_factory=list)
    words: list[Word] = field(default_factory=list)
    rim: RGB = (96, 104, 140)
    glow: RGB = (0, 0, 0)
    glow_share: float = 0.0
    wave: float = 0.0  # moves the edge of a shape that is filling, in seconds


class Canvas(Protocol):
    """Draws scenes. The pixels are blue, green, red, alpha, already multiplied by the alpha."""

    name: str
    fps_limit: int  # how often it can draw without slowing the PC down

    def paint(self, scene: Scene) -> bytes: ...
    def close(self) -> None: ...
