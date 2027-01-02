"""Shows a text from a GitHub run to somebody who is not signed in: a notice with more than 4,096
letters is cut, so a long text becomes several. Used as: ci_tell.py <title> <file>"""

from __future__ import annotations

import sys
from pathlib import Path

PIECE = 3600


def main() -> None:
    title, file = sys.argv[1].replace(",", ""), Path(sys.argv[2])
    if not file.exists():
        return
    text = file.read_text("utf-8")
    pieces = [text[i : i + PIECE] for i in range(0, len(text), PIECE)]
    for number, piece in enumerate(pieces, 1):
        which = f" ({number} of {len(pieces)})" if len(pieces) > 1 else ""
        safe = piece.replace("%", "%25").replace("\r", "").replace("\n", "%0A")
        print(f"::notice title={title}{which}::{safe}")


if __name__ == "__main__":
    main()
