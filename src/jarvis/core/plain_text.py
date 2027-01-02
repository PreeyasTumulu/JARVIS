"""Text that can be stored, sent, spoken, and printed.

Windows cuts window titles in the middle of an emoji, and a file name may hold any 16 bits. Half an
emoji cannot be encoded, so one such title used to end a whole command. Text from a page or a
message can also carry codes that steer a terminal.
"""

from __future__ import annotations

import re
from typing import Any

_CODES = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")  # all but tab and new line


def whole(text: str) -> str:
    """Without halves of emoji."""
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "ignore")
    return text


def whole_all(value: Any) -> Any:
    """`whole` for everything in a message: lists and dicts, however deep."""
    if isinstance(value, str):
        return whole(value)
    if isinstance(value, dict):
        return {whole_all(key): whole_all(one) for key, one in value.items()}
    if isinstance(value, list):
        return [whole_all(one) for one in value]
    return value


def printable(text: str) -> str:
    """Without the codes that move a terminal's cursor, colour it, or write its clipboard."""
    return _CODES.sub("", whole(text).replace("\r\n", "\n"))
