"""Shows pictures from a GitHub run to somebody who is not signed in (Phase 58).

What a run uploads can only be downloaded with an account, its notices can be read by anyone. A
notice holds 4,096 letters and a step ten of them, so the pictures are put side by side on one
sheet, and that is made smaller until it fits.
"""

from __future__ import annotations

import base64
import io
import sys
from pathlib import Path

from PIL import Image

PIECE, PIECES = 4000, 9
HEIGHT = 640


def sheet(files: list[Path]) -> bytes:
    pictures = [Image.open(file).convert("RGB") for file in files]
    sized = [p.resize((round(p.width * HEIGHT / p.height), HEIGHT)) for p in pictures]
    whole = Image.new("RGB", (sum(p.width + 8 for p in sized), HEIGHT))
    x = 0
    for picture in sized:
        whole.paste(picture, (x, 0))
        x += picture.width + 8
    share = 1.0
    while True:
        out = io.BytesIO()
        small = whole.resize((round(whole.width * share), round(HEIGHT * share)))
        small.save(out, "WEBP", quality=45)
        if out.tell() * 4 / 3 < PIECE * PIECES:
            return out.getvalue()
        share *= 0.9


def main() -> None:
    name, files = sys.argv[1], [Path(file) for file in sys.argv[2:]]
    if not files:
        return
    text = base64.b64encode(sheet(files)).decode()
    pieces = [text[i : i + PIECE] for i in range(0, len(text), PIECE)]
    for number, piece in enumerate(pieces, 1):
        print(f"::notice title=picture {name} {number} of {len(pieces)}::{piece}")


if __name__ == "__main__":
    main()
