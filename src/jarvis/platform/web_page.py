"""A page in your own browser, and the browser's tabs, through UI Automation (ADR-143).

A browser lists its page only while some of it can be seen: behind another window there are only
the tabs and buttons around it. So callers bring the window to the front first, and ask again for a
moment when the page is not there yet. Every function runs on the COM thread (platform/com.py), and
none logs a title or an address.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from jarvis.platform import uia

BUTTON, COMBO, EDIT, LINK, SLIDER, TAB, DOCUMENT = 50000, 50003, 50004, 50005, 50015, 50019, 50030
NO_PAGE = "I can't see the page in that window."
CHANGED = "The page changed while I was looking at it."
# A tab of the browser itself, not a tab drawn on a page: Tab, BraveTab, EdgeTab, and Firefox's.
_TAB_CLASS = re.compile(r"^(?:[A-Z][A-Za-z]*)?Tab$|\btabbrowser-tab\b")
_TAB_EXTRA = re.compile(
    r"\s+-\s+(?:Memory usage\s+-\s+.*|(?:High )?memory usage.*|Audio (?:playing|muted)|Pinned|"
    r"Part of group .*|Sleeping|Inactive)$",
    re.I,
)
_SEARCH = re.compile(r"search", re.I)


@dataclass(frozen=True)
class Tab:
    name: str  # the page's title
    selected: bool = False


@dataclass(frozen=True)
class Link:
    name: str
    address: str
    id: str = ""
    kind: str = ""  # its class names
    visible: bool = True  # on the screen now
    beside: bool = False  # past the left or right edge: the rest of a row that scrolls sideways


@dataclass(frozen=True)
class Player:
    """YouTube's player, as its buttons describe it. None: it does not say."""

    playing: bool | None = None
    muted: bool | None = None
    full_screen: bool | None = None
    captions: bool | None = None  # also None when the video has none
    place: str = ""  # "1 Minutes 5 Seconds of 4 Minutes 0 Seconds"


@dataclass(frozen=True)
class Part:
    """One thing on a page, in the order of the page: a text, a field and what stands in it, a
    button."""

    kind: str
    name: str
    value: str = ""


# The player's buttons by class name, which is the same in every language.
PLAYER_BUTTONS = {
    "play": "ytp-play-button",
    "mute": "ytp-mute-button",
    "captions": "ytp-subtitles-button",
    "theater": "ytp-size-button",
    "full screen": "ytp-fullscreen-button",
}


def _find(root: Any, *kinds: int) -> list[Any]:
    """Everything of these kinds inside an element, in the order of the page."""
    api = uia._get()
    prop = api.lib.UIA_ControlTypePropertyId
    wanted = api.client.CreatePropertyCondition(prop, kinds[0])
    for kind in kinds[1:]:
        wanted = api.client.CreateOrCondition(
            wanted, api.client.CreatePropertyCondition(prop, kind)
        )
    found = root.FindAllBuildCache(api.lib.TreeScope_Descendants, wanted, api.cache)
    return [found.GetElement(i) for i in range(min(found.Length, uia.MAX_ELEMENTS))]


def _window(hwnd: int) -> Any:
    api = uia._get()
    return api.client.ElementFromHandle(hwnd).BuildUpdatedCache(api.cache)


def _area(element: Any) -> int:
    rect = element.CachedBoundingRectangle
    return int(max(0, rect.right - rect.left) * max(0, rect.bottom - rect.top))


def _page(hwnd: int) -> Any:
    """The largest document: a page can hold others, and a browser can show one at its side."""
    documents = _find(_window(hwnd), DOCUMENT)
    if not documents:
        raise uia.UIAError(NO_PAGE)
    return max(documents, key=_area)


@uia.steady(CHANGED)
def listed(hwnd: int) -> int:
    """How many things the window lists on its page. A browser does so only once somebody asks:
    the first answer has nothing but the browser's own buttons, and the next one half a page."""
    documents = _find(_window(hwnd), DOCUMENT)
    return len(uia.below(max(documents, key=_area))) if documents else 0


def _value(element: Any) -> str:
    value = uia._cached(element, "ValueValue")
    return value if isinstance(value, str) else ""


def _pattern(element: Any, number: int, interface: str) -> Any:
    found = element.GetCurrentPattern(number)
    if not found:
        raise uia.UIAError("That can't be pressed.")
    return found.QueryInterface(getattr(uia._get().lib, interface))


def _invoke(element: Any) -> None:
    _pattern(element, uia.INVOKE, "IUIAutomationInvokePattern").Invoke()


def _is_player(element: Any, name: str) -> bool:
    return PLAYER_BUTTONS[name] in (element.CachedClassName or "").split()


# Tabs


def _tabs(hwnd: int) -> list[Any]:
    return [t for t in _find(_window(hwnd), TAB) if _TAB_CLASS.search(t.CachedClassName or "")]


def tab_title(name: str) -> str:
    """ "Lofi - YouTube - Audio playing - Memory usage - 56 MB" without what the browser adds."""
    before = ""
    while name != before:
        before, name = name, _TAB_EXTRA.sub("", name).strip()
    return name


@uia.steady(CHANGED)
def tabs(hwnd: int) -> list[Tab]:
    """The window's tabs, from left to right."""
    return [
        Tab(tab_title(t.CachedName or ""), bool(uia._cached(t, "SelectionItemIsSelected")))
        for t in _tabs(hwnd)
    ]


@uia.steady(CHANGED)
def select_tab(hwnd: int, index: int, name: str) -> None:
    """Show one of the window's tabs. `name` makes sure that it is still the one in that place."""
    found = _tabs(hwnd)
    if index >= len(found) or tab_title(found[index].CachedName or "") != name:
        raise uia.UIAError("The tabs changed while I was looking at them.")
    _pattern(found[index], uia.SELECTION_ITEM, "IUIAutomationSelectionItemPattern").Select()


# The page


@uia.steady(CHANGED)
def address(hwnd: int) -> str:
    return _value(_page(hwnd))


@uia.steady(CHANGED)
def links(hwnd: int) -> list[Link]:
    page = _page(hwnd)
    edge = page.CachedBoundingRectangle
    out = []
    for element in _find(page, LINK):
        rect = element.CachedBoundingRectangle
        out.append(
            Link(
                name=(element.CachedName or "").strip(),
                address=_value(element),
                id=element.CachedAutomationId or "",
                kind=element.CachedClassName or "",
                visible=not element.CachedIsOffscreen,
                beside=rect.left >= edge.right or rect.right <= edge.left,
            )
        )
    return out


@uia.steady(CHANGED)
def parts(hwnd: int) -> list[Part]:
    """Everything with a name or a value on the page. Never what stands in a password field."""
    out = []
    for element in uia.below(_page(hwnd)):
        kind = uia.KINDS.get(element.CachedControlType, "text")
        value = ""
        if kind in ("field", "combo box", "document") and not element.CachedIsPassword:
            value = _value(element) or uia._document_text(element) or ""
        name = (element.CachedName or "").strip()
        if name or value:
            out.append(Part(kind, name, value))
    return out


@uia.steady(CHANGED)
def focus_field(hwnd: int, name: re.Pattern[str]) -> None:
    """Put the cursor in the field with such a name, never in a password field."""
    for element in _find(_page(hwnd), EDIT, COMBO):
        usable = element.CachedIsEnabled and not element.CachedIsPassword
        if usable and name.search((element.CachedName or "").strip()):
            element.SetFocus()
            return
    raise uia.UIAError("It is not there.")


@uia.steady(CHANGED)
def press_button(hwnd: int, name: re.Pattern[str]) -> None:
    """The one button on the page with such a name."""
    found = [b for b in _find(_page(hwnd), BUTTON) if name.search((b.CachedName or "").strip())]
    if len(found) != 1:
        raise uia.UIAError("It is not there." if not found else "There are several.")
    if not found[0].CachedIsEnabled:
        raise uia.UIAError("It is greyed out.")
    _invoke(found[0])


@uia.steady(CHANGED)
def press_link(hwnd: int, link: Link) -> None:
    for element in _find(_page(hwnd), LINK):
        if _value(element) == link.address and (element.CachedName or "").strip() == link.name:
            _invoke(element)
            return
    raise uia.UIAError(CHANGED)


@uia.steady(CHANGED)
def focus_search(hwnd: int) -> bool:
    """Put the cursor in the page's own search box. False when it has none that calls itself that.
    Never a password field, and never the browser's address bar, which is not on the page."""
    boxes = [
        element
        for element in _find(_page(hwnd), EDIT, COMBO)
        if element.CachedIsEnabled
        and not element.CachedIsPassword
        and _SEARCH.search(f"{element.CachedName or ''} {element.CachedAutomationId or ''}")
    ]
    if not boxes:
        return False
    next((box for box in boxes if not box.CachedIsOffscreen), boxes[0]).SetFocus()
    return True


# YouTube's player


@uia.steady(CHANGED)
def player(hwnd: int) -> Player | None:
    """What the player on the page is doing, or None when the page has none."""
    page = _page(hwnd)
    found = {
        name: element
        for element in _find(page, BUTTON)
        for name in PLAYER_BUTTONS
        if _is_player(element, name)
    }
    if "play" not in found:
        return None

    def says(name: str, on: str, off: str) -> bool | None:
        words = (found[name].CachedName or "").casefold() if name in found else ""
        return True if words.startswith(on) else False if words.startswith(off) else None

    bars = [s for s in _find(page, SLIDER) if "ytp-progress-bar" in (s.CachedClassName or "")]
    return Player(
        playing=says("play", "pause", "play"),
        muted=says("mute", "unmute", "mute"),
        full_screen=says("full screen", "exit", "full"),
        captions=_pressed(found.get("captions")),
        place=_value(bars[0]) if bars else "",
    )


def _pressed(button: Any) -> bool | None:
    """Whether a button that stays down is down. None for one that cannot be used."""
    if button is None or "unavailable" in (button.CachedName or "").casefold():
        return None
    try:
        toggle = _pattern(button, uia.TOGGLE, "IUIAutomationTogglePattern")
    except uia.UIAError:
        return None
    return bool(toggle.CurrentToggleState == 1)


def _player_button(hwnd: int, name: str) -> Any:
    for element in _find(_page(hwnd), BUTTON):
        if _is_player(element, name) and element.CachedIsEnabled:
            return element
    raise uia.UIAError(f"This video has no {name} button.")


@uia.steady(CHANGED)
def press_player(hwnd: int, name: str) -> None:
    _invoke(_player_button(hwnd, name))


@uia.steady(CHANGED)
def focus_player(hwnd: int) -> None:
    """Put the keyboard on the player, so that its keys do not land in a comment or a search box."""
    _player_button(hwnd, "play").SetFocus()
