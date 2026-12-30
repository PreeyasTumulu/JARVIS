"""What the WhatsApp desktop app shows, through UI Automation (ADR-133).

The app is one web page: a table with the chats, and next to it the open chat with its message
box. Nothing here depends on where things are on the screen or on WhatsApp's own ids, which change
with every start. Every function runs on the COM thread (platform/com.py), none presses Enter, and
none logs a name or a message.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from jarvis.platform import sendinput, uia

EDIT, TABLE, ITEM = 50004, 50028, 50029
VALUE, LEGACY = 10002, 10018
# The message box says whose chat it is: "Type a message to Ravi", or "... to group Family".
_BOX = re.compile(r"^type a message(?: to (?:group )?(?P<who>.+))?$", re.I | re.S)
# A row starts with the name, then when the last message came.
_WHEN = re.compile(
    r"^(?:\d{1,2}[:.]\d{2}(?:\s?[ap]\.?m\.?)?|yesterday|today|(?:mon|tues|wednes|thurs|fri|satur|sun)"
    r"day|\d{1,4}[/.-]\d{1,2}[/.-]\d{1,4})$",
    re.I,
)
_UNREAD = re.compile(r"\b(\d+) unread\b", re.I)
_CLOCK = re.compile(r"^\d{1,2}[:.]\d{2}(?:\s?[ap]\.?m\.?)?$", re.I)


CHANGED = "WhatsApp changed while I was looking at it."
_steady = uia.steady(CHANGED)


@dataclass(frozen=True)
class Chat:
    name: str
    preview: str = ""  # the start of the last message, as the list shows it
    unread: int = 0


def plain_name(name: str) -> str:
    """A chat's name for comparing: WhatsApp draws emoji as pictures, so they come and go."""
    kept = (
        ch if ch.isalnum() or ch in "'+&" else " "
        for ch in unicodedata.normalize("NFKC", name)
        if unicodedata.category(ch) not in {"So", "Sk", "Mn", "Me", "Cf", "Cs", "Co"}
    )
    return " ".join("".join(kept).casefold().split())


def _page(hwnd: int) -> Any:
    found = uia.page(hwnd)
    if found is None:
        raise uia.UIAError("I can't see WhatsApp's chats in that window.")
    return found


def _words(page: Any, element: Any, limit: int = 4000) -> list[str]:
    """The text inside an element, line by line. Messages have text and no names."""
    try:
        text = (
            page.GetCurrentPattern(uia.TEXT)
            .QueryInterface(uia._get().lib.IUIAutomationTextPattern)
            .RangeFromChild(element)
            .GetText(limit)
        )
    except Exception:
        return []
    return [line.strip() for line in str(text or "").splitlines() if line.strip()]


def _message_box(elements: list[Any]) -> tuple[Any, str] | None:
    """The message box and whose chat it belongs to."""
    for element in elements:
        if element.CachedControlType == EDIT:
            match = _BOX.match((element.CachedName or "").strip())
            if match:
                return element, " ".join((match["who"] or "").split())
    return None


def _search_box(elements: list[Any]) -> Any:
    for element in elements:
        if element.CachedControlType == EDIT and not _BOX.match((element.CachedName or "").strip()):
            return element
    raise uia.UIAError("I can't find WhatsApp's search box.")


def _rows(elements: list[Any]) -> list[Any]:
    """The rows of the chat list, or of the search results in its place."""
    table = next((e for e in elements if e.CachedControlType == TABLE), None)
    if table is None:
        return []
    around = table.CachedBoundingRectangle
    rows, last = [], -1
    for element in elements:
        rect = element.CachedBoundingRectangle
        if element.CachedControlType != ITEM or rect.left != around.left:
            continue
        if rect.right != around.right or rect.top == last:
            continue  # a cell inside a row, or the same row once more
        last = rect.top
        rows.append(element)
    return rows


def _chat(page: Any, row: Any) -> Chat | None:
    lines = _words(page, row)
    when = next((i for i, line in enumerate(lines) if _WHEN.match(line)), None)
    if not when:  # a heading between search results, or a row without a name
        return Chat(lines[0]) if lines and when is None and len(lines) <= 3 else None
    counts = [_UNREAD.search(e.CachedName or "") for e in uia.below(row)]
    unread = next((int(match[1]) for match in counts if match), 0)
    preview = " ".join(line for line in lines[when + 1 :] if len(line) > 1)
    return Chat(" ".join(lines[:when]), preview[:200], unread)


@_steady
def chats(hwnd: int) -> list[Chat]:
    """The chats in the list, or what a search found, from top to bottom."""
    page = _page(hwnd)
    found = (_chat(page, row) for row in _rows(uia.below(page)))
    return [chat for chat in found if chat is not None]


@_steady
def list_area(hwnd: int) -> tuple[int, int, int, int] | None:
    """The part of the list of chats that is on the screen. The table itself is as tall as all
    chats together: 70,000 pixels for 700 of them."""
    page = _page(hwnd)
    elements = uia.below(page)
    table = next((e for e in elements if e.CachedControlType == TABLE), None)
    if table is None:
        return None
    rect, shown = table.CachedBoundingRectangle, page.CurrentBoundingRectangle
    area = (
        max(rect.left, shown.left),
        max(rect.top, shown.top),
        min(rect.right, shown.right),
        min(rect.bottom, shown.bottom),
    )
    return area if area[0] < area[2] and area[1] < area[3] else None


@_steady
def open_chat(hwnd: int) -> str | None:
    """Whose chat is open, or None when there is none."""
    box = _message_box(uia.below(_page(hwnd)))
    return None if box is None else box[1]


@_steady
def messages(hwnd: int, limit: int) -> list[str]:
    """The last messages of the open chat that are loaded, oldest first, one line each: who (in a
    group), what, and when, as WhatsApp shows them."""
    page = _page(hwnd)
    elements = uia.below(page)
    box = _message_box(elements)
    if box is None:
        return []
    column = box[0].CachedBoundingRectangle
    out = []
    for element in elements:
        rect = element.CachedBoundingRectangle
        around = rect.left <= column.left and rect.right >= column.right
        if element.CachedControlType != ITEM or not around or rect.bottom <= rect.top:
            continue
        lines = [line for line in _words(page, element) if len(line) > 1]
        if any(not _CLOCK.match(line) for line in lines):
            out.append(" ".join(lines))
    return out[-limit:]


@_steady
def draft(hwnd: int) -> tuple[str, str] | None:
    """Whose chat is open and what is written in its message box, or None without a chat."""
    box = _message_box(uia.below(_page(hwnd)))
    if box is None:
        return None
    element, who = box
    value = element.GetCurrentPattern(VALUE)
    text = ""
    if value:
        pattern = value.QueryInterface(uia._get().lib.IUIAutomationValuePattern)
        text = str(pattern.CurrentValue or "")
    return who, text.strip("\n\r\u200b\ufeff ")


@_steady
def focus_box(hwnd: int) -> str | None:
    """Put the cursor in the message box. Whose chat it is, or None without a chat."""
    box = _message_box(uia.below(_page(hwnd)))
    if box is None:
        return None
    try:
        box[0].SetFocus()
    except Exception as exc:
        raise uia.UIAError("Windows did not let me put the cursor in the message box.") from exc
    return box[1]


@_steady
def search(hwnd: int, text: str) -> None:
    """Fill WhatsApp's search box, or clear it. Without a key press, so nothing can go astray."""
    box = _search_box(uia.below(_page(hwnd)))
    try:
        value = box.GetCurrentPattern(VALUE)
        value.QueryInterface(uia._get().lib.IUIAutomationValuePattern).SetValue(text)
    except Exception as exc:
        raise uia.UIAError("I could not search in WhatsApp.") from exc


@_steady
def press_chat(hwnd: int, name: str, mouse: bool) -> bool:
    """Press the row of a chat in the list. False when it is not there. `mouse`: with a real click,
    for when the quiet way did nothing; the window has to be in front for that."""
    page = _page(hwnd)
    for row in _rows(uia.below(page)):
        chat = _chat(page, row)
        if chat is None or plain_name(chat.name) != plain_name(name):
            continue
        if not mouse:
            try:
                action = row.GetCurrentPattern(LEGACY)
                lib = uia._get().lib
                action.QueryInterface(lib.IUIAutomationLegacyIAccessiblePattern).DoDefaultAction()
            except Exception:
                return True  # found; the caller sees that nothing opened and clicks
            return True
        rect = row.CachedBoundingRectangle
        if rect.right <= rect.left or rect.bottom <= rect.top or row.CachedIsOffscreen:
            return False
        sendinput.click_at((rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2)
        return True
    return False
