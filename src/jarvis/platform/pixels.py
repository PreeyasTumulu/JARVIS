"""Pictures as Windows wants them for a see-through window."""

from __future__ import annotations

from PIL import Image


def pixels(image: Image.Image) -> bytes:
    """Blue, green, red, alpha, with the colours already multiplied by the alpha (otherwise soft
    edges get a bright fringe)."""
    return image.convert("RGBa").tobytes("raw", "BGRa")


def picture(data: bytes, size: tuple[int, int]) -> Image.Image:
    """The way back, for the preview and the tests."""
    return Image.frombuffer("RGBa", size, data, "raw", "BGRa", 0, 1).convert("RGBA")
