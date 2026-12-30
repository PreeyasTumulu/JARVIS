"""What the Claude desktop app shows, through UI Automation (ADR-167).

One switch at the top says which mode is on: "Code", and "Claude" for chat. Below it are the chats
under headings ("Pinned", "Recents", or a project), and at the bottom the box you write in, with
Claude's own microphone, "Dictate". Every chat has a button "More options for <its title>", which
is how a chat is told from every other link, in both modes.

Nothing here depends on ids or styles, which change with every version. Every function runs on the
COM thread (platform/com.py), none sends anything, and none logs a title or what you wrote.
"""

from __future__ import annotations

import contextlib
import re
import time
from dataclasses import dataclass, replace
from typing import Any

from jarvis.platform import uia

BUTTON, EDIT, LINK, ITEM, RADIO = 50000, 50004, 50005, 50007, 50013
BAR, TEXT, DIALOG = 50012, 50020, 50032
KINDS = (BUTTON, EDIT, LINK, ITEM, RADIO)

CHAT, CODE, COWORK = "chat", "code", "cowork"
# What the switch calls each mode. The chat mode was "Chat" before it was "Claude".
MODES = {"claude": CHAT, "chat": CHAT, "home": CHAT, "code": CODE, "cowork": COWORK}

READ_S = 2.0  # a page that opens has settled by then

_OF_A_CHAT = re.compile(r"^More options for (?P<title>.+)$", re.S)
_ABOUT_A_CHAT = re.compile(r"^More options for |, rename session$", re.I)
NEAR = 60  # pixels around the box you write in
_PINNED = re.compile(r"^(?:pinned|starred)\b", re.I)
_SHOW_SIDEBAR = re.compile(r"^(?:show|open|expand) sidebar$", re.I)
_MIC_IS_OFF = re.compile(r"^(?:dictate|(?:start|use) dictat(?:ion|ing))$", re.I)
_MIC_IS_ON = re.compile(r"\b(?:dictat|recording\b|listening\b)", re.I)
_LOSES_IT = re.compile(r"\b(?:cancel|discard|delete)\b", re.I)

# What the other buttons are called. The first one from the top counts, except for "stop": that is
# at the bottom, and a chat above it may show a button with the same name.
BUTTONS = {
    "new": re.compile(r"^new(?: chat| session)?$", re.I),
    "search": re.compile(r"^search(?: chats| sessions)?$", re.I),
    "projects": re.compile(r"^projects\b", re.I),
    "library": re.compile(r"^(?:your )?library\b", re.I),
    "scheduled": re.compile(r"^scheduled\b", re.I),
    "explore": re.compile(r"^explore(?: (?:new|beta|preview))?$", re.I),
    "plugins": re.compile(r"^plugins\b", re.I),
    "more": re.compile(r"^more(?: navigation items)?$", re.I),
    "usage": re.compile(r"^usage(?::|$)", re.I),
    "back": re.compile(r"^back$", re.I),
    "forward": re.compile(r"^forward$", re.I),
    "hide_sidebar": re.compile(r"^(?:hide|close|collapse) sidebar$", re.I),
    "show_sidebar": _SHOW_SIDEBAR,
    "models": re.compile(r"^model: ", re.I),
    "incognito": re.compile(r"^use incognito$", re.I),
    "call": re.compile(r"^(?:talk to claude|use voice mode)$", re.I),
    "hang_up": re.compile(r"^(?:end call|(?:stop|exit|end|leave) voice(?: mode)?)$", re.I),
    "stop": re.compile(r"^stop(?: response| generating)?$", re.I),
}
_FROM_THE_BOTTOM = {"stop", "hang_up", "call", "models", "usage"}
REMOTE, PANEL, CARD = "Remote Control", "Activity panel", "Environment"
SIDE_PANEL = "Side panel"

_YES = re.compile(r"^(?:turn on|enable|connect)(?: remote control)?$", re.I)
_NO = re.compile(r"^(?:cancel|not now|no)$", re.I)
_ABOUT_REMOTE = re.compile(r"\bremote[ -]?control\b", re.I)
MAX_UP = 8  # steps from a button to the dialog it is in
# How to leave a dialog without choosing anything in it, the best way first.
_LEAVES = (re.compile(r"^(?:close|dismiss)\b", re.I), _NO)
_PERCENT = re.compile(r"(\d+)(?:\.\d+)?\s*%(?:\s*(left|remaining))?", re.I)

HEADING_SHAPE = 3  # a heading is a wide line; a button that opens a menu is about square
TITLE_END = re.compile(r"\s+\W\s+Claude(?: Code)?$")  # with whichever dash it uses

_steady = uia.steady("Claude changed while I was looking at it.")


@dataclass(frozen=True)
class Part:
    """One thing in the window. `at` is its place among them all."""

    kind: int
    name: str
    state: str
    area: tuple[int, int, int, int]  # left, top, right, bottom
    at: int = 0


@dataclass(frozen=True)
class Chat:
    title: str
    section: str  # the heading it is under
    at: int = 0

    @property
    def pinned(self) -> bool:
        return is_pinned(self.section)


@dataclass(frozen=True)
class Look:
    """What the window shows now."""

    mode: str  # "chat", "code", "cowork", or "" when there is no switch
    modes: tuple[str, ...]
    chats: tuple[Chat, ...]
    folded: tuple[str, ...]  # headings that are closed: what is under them is not listed
    sidebar_hidden: bool


def is_pinned(section: str) -> bool:
    return _PINNED.match(section) is not None


# Reading


def _elements(hwnd: int) -> list[Any]:
    """Buttons, links, list items, switches, and boxes, from top to bottom. Without the text of
    the chat, which is most of the window and nobody's business here."""
    api = uia._get()
    prop = api.lib.UIA_ControlTypePropertyId
    wanted = api.client.CreatePropertyCondition(prop, KINDS[0])
    for kind in KINDS[1:]:
        one = api.client.CreatePropertyCondition(prop, kind)
        wanted = api.client.CreateOrCondition(wanted, one)
    try:
        window = api.client.ElementFromHandle(hwnd)
    except Exception as exc:
        raise uia.UIAError("Claude's window is no longer there.") from exc
    found = window.FindAllBuildCache(api.lib.TreeScope_Descendants, wanted, api.cache)
    return [found.GetElement(i) for i in range(min(found.Length, uia.MAX_ELEMENTS))]


def _part(element: Any, at: int) -> Part:
    rect = element.CachedBoundingRectangle
    return Part(
        element.CachedControlType,
        " ".join(str(element.CachedName or "").split()),
        uia._state(element),
        (rect.left, rect.top, rect.right, rect.bottom),
        at,
    )


def _read(hwnd: int) -> tuple[list[Any], list[Part]]:
    """What is there now. Right after a chat opened the page still changes, and reading it fails.
    Nothing is pressed yet at this point, so it is simply read again."""
    end = time.monotonic() + READ_S
    while True:
        try:
            elements = _elements(hwnd)
            return elements, [_part(element, at) for at, element in enumerate(elements)]
        except Exception as exc:
            if type(exc).__name__ != "COMError" or time.monotonic() >= end:
                raise
        time.sleep(0.1)


def _switch(parts: list[Part]) -> list[tuple[str, Part]]:
    """The modes and their buttons, from left to right."""
    found = [(mode, p) for p in parts if (mode := _mode_of(p))]
    return found if len(found) > 1 else []


def _mode_of(part: Part) -> str | None:
    """The mode of a button in the switch. When a session waits for you, more stands after its
    name: the first word counts."""
    first = re.match(r"\w+", part.name) if part.kind == RADIO else None
    return MODES.get(first[0].casefold()) if first else None


def _is_heading(part: Part) -> bool:
    left, top, right, bottom = part.area
    wide = right - left >= HEADING_SHAPE * max(1, bottom - top)
    return part.kind == BUTTON and part.state in ("open", "closed") and wide


def _belongs(row: Part, options: Part, title: str) -> bool:
    """Whether this button stands on the line of that chat. A session's line can start with what
    it is doing, so its title is somewhere in the name."""
    left, top, right, bottom = options.area
    middle = (top + bottom) // 2
    same_line = row.area[1] <= middle <= row.area[3] and row.area[0] <= left <= row.area[2] + right
    return row.kind in (LINK, ITEM) and same_line and title in row.name


def look(parts: list[Part]) -> Look:
    """What is open, which modes there are, and the chats under their headings."""
    switch = _switch(parts)
    section, chats, folded = "", [], []
    for at, part in enumerate(parts):
        options = _OF_A_CHAT.match(part.name) if part.kind == BUTTON else None
        if options is not None:
            title = options["title"]
            near = parts[max(0, at - 6) : at]
            rows = [p for p in near if _belongs(p, part, title)]
            if rows:  # the link is what opens it; a list item around it is only a line
                row = next((p for p in rows if p.kind == LINK), rows[-1])
                chats.append(Chat(title, section, row.at))
        elif _is_heading(part):
            section = part.name
            if part.state == "closed":
                folded.append(part.name)
    # What stands above the first heading, such as a project kept there, is no chat of the list.
    chats = [chat for chat in chats if chat.section] or chats
    return Look(
        next((mode for mode, part in switch if part.state == "selected"), ""),
        tuple(mode for mode, _ in switch),
        tuple(chats),
        tuple(folded),
        any(p.kind == BUTTON and _SHOW_SIDEBAR.match(p.name) for p in parts),
    )


@_steady
def shown(hwnd: int) -> Look:
    return look(_read(hwnd)[1])


def named(parts: list[Part], what: str) -> Part | None:
    """The button with this job, or None."""
    fits = [p for p in parts if p.kind in (BUTTON, LINK) and BUTTONS[what].match(p.name)]
    if not fits:
        return None
    return fits[-1] if what in _FROM_THE_BOTTOM else fits[0]


# Pressing


def _do(element: Any, number: int, interface: str) -> Any:
    found = element.GetCurrentPattern(number)
    return found.QueryInterface(getattr(uia._get().lib, interface)) if found else None


def _press(element: Any) -> None:
    """Press it without the mouse, the way its kind is pressed."""
    if (switch := _do(element, uia.TOGGLE, "IUIAutomationTogglePattern")) is not None:
        switch.Toggle()
    elif (button := _do(element, uia.INVOKE, "IUIAutomationInvokePattern")) is not None:
        button.Invoke()
    elif (menu := _do(element, uia.EXPAND_COLLAPSE, "IUIAutomationExpandCollapsePattern")) is None:
        raise uia.UIAError("That can't be pressed.")
    else:
        menu.Expand()


@_steady
def select_mode(hwnd: int, mode: str) -> bool:
    """Press a mode in the switch. False when this Claude has no such mode."""
    elements, parts = _read(hwnd)
    part = next((part for name, part in _switch(parts) if name == mode), None)
    if part is None:
        return False
    choice = _do(elements[part.at], uia.SELECTION_ITEM, "IUIAutomationSelectionItemPattern")
    if choice is None:
        _press(elements[part.at])
    else:
        choice.Select()
    return True


@_steady
def press(hwnd: int, what: str) -> bool:
    """Press one of BUTTONS. False when it is not there."""
    elements, parts = _read(hwnd)
    part = named(parts, what)
    if part is None:
        return False
    _press(elements[part.at])
    return True


def _fold(element: Any, *, out: bool) -> None:
    """Open or close something that folds out."""
    menu = _do(element, uia.EXPAND_COLLAPSE, "IUIAutomationExpandCollapsePattern")
    if menu is None:
        _press(element)
    elif out:
        menu.Expand()
    else:
        menu.Collapse()


@_steady
def unfold(hwnd: int, section: str) -> bool:
    """Open a heading that is closed, so that what is under it is listed."""
    elements, parts = _read(hwnd)
    for part in parts:
        if _is_heading(part) and part.name == section and part.state == "closed":
            _fold(elements[part.at], out=True)
            return True
    return False


@_steady
def open_chat(hwnd: int, chat: Chat) -> bool:
    """Open a chat from the list. False when it is not there any more."""
    elements, parts = _read(hwnd)
    listed = [c for c in look(parts).chats if (c.title, c.section) == (chat.title, chat.section)]
    if not listed:
        return False
    # Two chats can have the same title: the one at the place that was meant.
    _press(elements[min(listed, key=lambda c: abs(c.at - chat.at)).at])
    return True


# Its panels on the right


@_steady
def panel(hwnd: int, name: str) -> bool | None:
    """Whether this panel is open, or None when the page has none."""
    part = _one(_read(hwnd)[1], name, "on", "off", "open", "closed")
    return None if part is None else part.state in ("on", "open")


@_steady
def press_panel(hwnd: int, name: str, on: bool) -> None:
    """Open or close a panel, unless it is so already."""
    elements, parts = _read(hwnd)
    part = _one(parts, name, "off", "closed") if on else _one(parts, name, "on", "open")
    if part is None:
        return
    if part.state in ("open", "closed"):
        _fold(elements[part.at], out=on)
    else:
        _press(elements[part.at])


# A dialog in front of the page. Nothing behind it can be seen or pressed.


def _dialogs(hwnd: int) -> list[Any]:
    api = uia._get()
    kind = api.client.CreatePropertyCondition(api.lib.UIA_ControlTypePropertyId, DIALOG)
    window = api.client.ElementFromHandle(hwnd)
    found = window.FindAllBuildCache(api.lib.TreeScope_Descendants, kind, api.cache)
    return [found.GetElement(i) for i in range(found.Length)]


def _inside(element: Any) -> list[Any]:
    api = uia._get()
    everything = api.client.CreateTrueCondition()
    found = element.FindAllBuildCache(api.lib.TreeScope_Descendants, everything, api.cache)
    return [found.GetElement(i) for i in range(found.Length)]


@_steady
def asking(hwnd: int) -> str:
    """What the dialog that is open is called, or ""."""
    names = (" ".join(str(e.CachedName or "").split()) for e in _dialogs(hwnd))
    return next((name for name in names if name), "")


@_steady
def close_dialog(hwnd: int) -> bool | None:
    """Leave the dialog that is open with its own Close or Cancel. False when it has neither,
    None when no dialog is open. Never anything that chooses, such as "Skip"."""
    dialogs = _dialogs(hwnd)
    if not dialogs:
        return None
    inside = _inside(dialogs[-1])
    for way in _LEAVES:
        for element in inside:
            if element.CachedControlType == BUTTON and way.match(str(element.CachedName or "")):
                _press(element)
                return True
    return False


# Your plan's limits


@dataclass(frozen=True)
class Limit:
    """ "5-hour limit", 61 percent of it used, "Resets at 3:50 PM"."""

    name: str
    used: int
    resets: str


def limits(parts: list[Part]) -> tuple[Limit, ...]:
    """The bars in Claude's usage window, each with the text about its reset before it. The
    `state` of a bar is what it says: "61% used"."""
    found, resets = [], ""
    for part in parts:
        if part.kind == TEXT and re.match(r"resets?\b", part.name, re.I):
            resets = part.name
        elif part.kind == BAR and part.name and (says := _PERCENT.search(part.state)):
            number = min(100, int(says[1]))
            found.append(Limit(part.name, 100 - number if says[2] else number, resets))
            resets = ""
    return tuple(found)


def _bar(element: Any) -> str:
    """ "61% used": what a bar says, or its number when it says nothing."""
    text = _do(element, uia.VALUE, "IUIAutomationValuePattern")
    said = str(text.CurrentValue or "") if text is not None else ""
    if _PERCENT.search(said):
        return said
    number = _do(element, uia.RANGE_VALUE, "IUIAutomationRangeValuePattern")
    if number is None or not number.CurrentMaximum:
        return ""
    return f"{round(100 * number.CurrentValue / number.CurrentMaximum)}%"


def _limits_shown(hwnd: int) -> tuple[Limit, ...]:
    for dialog in _dialogs(hwnd):
        if str(dialog.CachedName or "").strip().casefold() == "usage":
            elements = _inside(dialog)
            parts = [_part(element, at) for at, element in enumerate(elements)]
            return limits(
                [replace(p, state=_bar(elements[p.at])) if p.kind == BAR else p for p in parts]
            )
    return ()


@_steady
def usage(hwnd: int, wait_s: float = 3.0) -> tuple[Limit, ...]:
    """The limits behind the ring at the bottom of the sidebar. It is opened for a moment, and
    closed again when it was closed. Empty when there is no ring, or it shows no bars."""
    elements, parts = _read(hwnd)
    ring = named(parts, "usage")
    if ring is None:
        return ()
    if ring.state != "open":
        _fold(elements[ring.at], out=True)
    end = time.monotonic() + wait_s
    try:
        while not (found := _limits_shown(hwnd)) and time.monotonic() < end:
            time.sleep(0.1)
        return found
    finally:
        if ring.state != "open":
            elements, parts = _read(hwnd)
            now = named(parts, "usage")
            if now is not None and now.state == "open":
                _fold(elements[now.at], out=False)


# Claude's microphone


@dataclass(frozen=True)
class Mic:
    """Claude's own microphone. `on` is None when its button is gone, which it is in some
    versions while it listens. `keys` is the shortcut the button names, like "shift+f10"."""

    on: bool | None
    keys: str = ""


def _by_the_box(parts: list[Part]) -> list[Part]:
    """The buttons beside and below the box you write in, the last one first. A chat called
    "Dictation notes" has buttons with that word too, and none of them is a microphone."""
    box = next((p.area for p in reversed(parts) if p.kind == EDIT), None)
    return [
        part
        for part in reversed(parts)
        if part.kind == BUTTON
        and not _ABOUT_A_CHAT.search(part.name)
        and (box is None or (part.area[0] >= box[0] - NEAR and part.area[3] >= box[1] - NEAR))
    ]


def mic(parts: list[Part]) -> tuple[Mic, Part | None]:
    """Its state, and the button that changes it. A button that would throw away what you said is
    never that one: then only the shortcut is left."""
    buttons = _by_the_box(parts)
    for part in buttons:
        if _MIC_IS_OFF.match(part.name):
            return Mic(part.state == "on"), part
    named_so = [part for part in buttons if _MIC_IS_ON.search(part.name)]
    if not named_so:
        return Mic(None), None
    return Mic(True), next((p for p in named_so if not _LOSES_IT.search(p.name)), None)


def _keys(element: Any) -> str:
    """ "Control+d Shift+F10" as "shift+f10": the last one, which both modes have."""
    with contextlib.suppress(Exception):
        spoken = str(element.CurrentAcceleratorKey or "").split()
        return spoken[-1].casefold().replace("control", "ctrl") if spoken else ""
    return ""


@_steady
def microphone(hwnd: int) -> Mic:
    elements, parts = _read(hwnd)
    found, part = mic(parts)
    return found if part is None else Mic(found.on, _keys(elements[part.at]))


@_steady
def press_microphone(hwnd: int, on: bool) -> bool:
    """Press the button of Claude's microphone unless it is as wanted already. False when there
    is no button to press."""
    elements, parts = _read(hwnd)
    found, part = mic(parts)
    if part is None:
        return False
    if found.on is not on:
        _press(elements[part.at])
    return True


def _box(elements: list[Any]) -> Any:
    """The box you write in: the last one of the window."""
    boxes = [e for e in elements if e.CachedControlType == EDIT]
    if not boxes:
        raise uia.UIAError("I don't see the box to write in.")
    return boxes[-1]


@_steady
def written(hwnd: int) -> str:
    """What stands in the box you write in. For taking "stop typing" back, never logged."""
    return (uia.box_text(_box(_elements(hwnd))) or "").replace("\ufffc", "").rstrip("\r\n")


@_steady
def focus_box(hwnd: int) -> None:
    _box(_elements(hwnd)).SetFocus()


# Remote Control


def _one(parts: list[Part], name: str, *states: str) -> Part | None:
    """The button of this name. Claude puts news behind a name: "Code, awaiting your input"."""
    for part in parts:
        named_so = part.name == name or part.name.startswith(name + ",")
        if part.kind == BUTTON and named_so and part.state in states:
            return part
    return None


@_steady
def remote_control(hwnd: int) -> bool | None:
    """Whether Remote Control is on for the open session, or None when its switch is not shown."""
    part = _one(_read(hwnd)[1], REMOTE, "on", "off")
    return None if part is None else part.state == "on"


@_steady
def show_remote_control(hwnd: int, wait_s: float = 3.0) -> bool:
    """Open the panel with the switch. False when this session has none."""
    end = time.monotonic() + wait_s
    while True:
        elements, parts = _read(hwnd)
        if _one(parts, REMOTE, "on", "off") is not None:
            return True
        closed = _one(parts, PANEL, "off") or _one(parts, CARD, "closed")
        if closed is not None:
            _press(elements[closed.at])
        elif time.monotonic() >= end:
            return False
        if time.monotonic() >= end:
            return False
        time.sleep(0.4)


def _says_remote_control(button: Any, hwnd: int) -> bool:
    """Whether the dialog around this button is about Remote Control. Claude asks about other
    things with the same two buttons, and those are not Jarvis's to answer."""
    api = uia._get()
    everything = api.client.CreateTrueCondition()
    window = api.client.ElementFromHandle(hwnd).CurrentBoundingRectangle
    half = (window.right - window.left) * (window.bottom - window.top) // 2
    current = button
    for _ in range(MAX_UP):
        current = api.client.ControlViewWalker.GetParentElement(current)
        if not current:
            return False
        area = current.CurrentBoundingRectangle
        if (area.right - area.left) * (area.bottom - area.top) > half:
            return False  # that is the page behind it, which may talk about anything
        inside = current.FindAllBuildCache(api.lib.TreeScope_Subtree, everything, api.cache)
        names = (str(inside.GetElement(i).CachedName or "") for i in range(inside.Length))
        if any(_ABOUT_REMOTE.search(name) for name in names):
            return True
        if str(current.CurrentAriaRole or "") in ("dialog", "alertdialog"):
            return False
    return False


def _beside(one: Part, other: Part) -> bool:
    """On the same line, and near."""
    tall = one.area[3] - one.area[1]
    gap = max(one.area[0], other.area[0]) - min(one.area[2], other.area[2])
    return abs(one.area[1] - other.area[1]) < tall and gap < 4 * tall


@_steady
def confirm_remote_control(hwnd: int) -> bool:
    """Press "Turn on" in Claude's own question "Turn on remote control for this session?". False
    when it is not asking that. Only for somebody who has said yes to exactly this."""
    elements, parts = _read(hwnd)
    buttons = [part for part in parts if part.kind == BUTTON]
    no = [part for part in buttons if _NO.match(part.name)]
    for part in buttons:
        pair = _YES.match(part.name) and any(_beside(part, other) for other in no)
        if pair and _says_remote_control(elements[part.at], hwnd):
            _press(elements[part.at])
            return True
    return False


@_steady
def press_remote_control(hwnd: int, on: bool) -> None:
    elements, parts = _read(hwnd)
    part = _one(parts, REMOTE, "on", "off")
    if part is None:
        raise uia.UIAError("The Remote Control switch is gone.")
    if (part.state == "on") is not on:
        _press(elements[part.at])
