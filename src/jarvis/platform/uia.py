"""Windows UI Automation (UIA): read a window's text and controls, press a control, focus a field.

Every function here is synchronous and must run on the COM thread (platform/com.py). UIA is used
through comtypes directly: one cross-process call (FindAllBuildCache) returns every control with
the properties we need, so reading a window takes tens of milliseconds instead of seconds.

Controls are found again by (kind, name, occurrence) rather than kept between calls, because a
cached element can belong to a window that has changed since (see `find_control`).
"""

from __future__ import annotations

import contextlib
import ctypes
import functools
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any, ParamSpec, TypeVar

from jarvis.platform import sendinput
from jarvis.platform import windows as win

log = logging.getLogger(__name__)

MAX_ELEMENTS = 3000
MAX_PARENT_STEPS = 60

# UIA control type ids (UIAutomationClient.h) and the word the model and the user see.
KINDS: dict[int, str] = {
    50000: "button",
    50002: "check box",
    50003: "combo box",
    50004: "field",
    50005: "link",
    50007: "list item",
    50008: "list",
    50011: "menu item",
    50013: "radio button",
    50015: "slider",
    50019: "tab",
    50024: "tree item",
    50029: "item",
    50030: "document",
    50031: "button",  # split button
}
TEXT_KIND, DOCUMENT_KIND, LIST_KIND, MENU_ITEM, BUTTON = 50020, 50030, 50008, 50011, 50000
# What holds other controls and has a name for them: group, pane, list, tree, table, tool bar.
HOLDERS = {50026, 50033, 50008, 50023, 50036, 50021, 50025, 50028}
WEB_VIEW = "Chrome_WidgetWin_0"  # the window of a web page inside another app (WebView2)
PAGE_SHARE = 0.8  # a page that fills this much of the window is the app
EDITABLE_KINDS = {50004, 50030}  # edit, document
TYPABLE_KINDS = EDITABLE_KINDS | {50003}  # an editable combo box takes typing too

# Pattern ids, tried in this order to press a control without moving the mouse.
INVOKE, SELECTION_ITEM, EXPAND_COLLAPSE, TOGGLE, TEXT = 10000, 10010, 10005, 10015, 10014
VALUE, RANGE_VALUE, LEGACY = 10002, 10003, 10018
STATE_CHECKED = 0x10  # of the accessibility interface before UI Automation
OPENS_S = 0.3  # a drop-down list unfolds
STARTS_S = 1.0  # what fails to be pressed says so by then
TOLD_BY = 3  # lines of text that say which of several buttons it is


P = ParamSpec("P")
R = TypeVar("R")


class UIAError(Exception):
    """A window or control could not be used. The message is meant for the user."""


def steady(message: str) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """A page changes while it is read (a message comes in, a search runs), and Windows then
    fails on an element that is gone. That is a UIAError like any other: look again."""

    def wrap(read: Callable[P, R]) -> Callable[P, R]:
        @functools.wraps(read)
        def wrapped(*args: P.args, **kwargs: P.kwargs) -> R:
            try:
                return read(*args, **kwargs)
            except Exception as exc:
                if type(exc).__name__ != "COMError":  # comtypes loads only where it is needed
                    raise
                raise UIAError(message) from exc

        return wrapped

    return wrap


@dataclass(frozen=True)
class Control:
    kind: str
    name: str
    occurrence: int = 0  # earlier controls with the same kind and name, to find this one again
    automation_id: str = ""
    enabled: bool = True
    password: bool = False
    state: str = ""  # "on", "off", "selected", "open", "closed", or what a drop-down shows
    where: str = ""  # what it belongs to, for one of several with the same name

    @property
    def label(self) -> str:
        return f"{self.name} {self.kind}".strip() if self.name else self.kind

    @property
    def full(self) -> str:
        """Everything that tells it apart: "Save button in Work address"."""
        return f"{self.label} in {self.where}" if self.where else self.label


@dataclass(frozen=True)
class WindowContent:
    lines: list[str]  # visible text, top to bottom as the app lists it
    controls: list[Control]  # what can be clicked or typed into


class _Uia:
    """The UIA client object and the cache request, created once on the COM thread."""

    def __init__(self) -> None:
        import comtypes
        import comtypes.client

        _dpi_aware()
        self.lib: Any = comtypes.client.GetModule("UIAutomationCore.dll")
        lib = self.lib
        self.client: Any = comtypes.CoCreateInstance(
            lib.CUIAutomation._reg_clsid_,
            interface=lib.IUIAutomation,
            clsctx=comtypes.CLSCTX_INPROC_SERVER,
        )
        self.cache: Any = self.client.CreateCacheRequest()
        for prop in (
            lib.UIA_NamePropertyId,
            lib.UIA_ControlTypePropertyId,
            lib.UIA_AutomationIdPropertyId,
            lib.UIA_IsEnabledPropertyId,
            lib.UIA_IsOffscreenPropertyId,
            lib.UIA_IsPasswordPropertyId,
            lib.UIA_HasKeyboardFocusPropertyId,
            lib.UIA_ValueValuePropertyId,
            lib.UIA_ValueIsReadOnlyPropertyId,
            lib.UIA_IsValuePatternAvailablePropertyId,
            lib.UIA_IsTextPatternAvailablePropertyId,
            lib.UIA_BoundingRectanglePropertyId,
            lib.UIA_ClassNamePropertyId,
            lib.UIA_SelectionItemIsSelectedPropertyId,
            lib.UIA_ToggleToggleStatePropertyId,
            lib.UIA_ExpandCollapseExpandCollapseStatePropertyId,
            lib.UIA_RangeValueValuePropertyId,
        ):
            self.cache.AddProperty(prop)


_uia: _Uia | None = None


def _get() -> _Uia:
    global _uia
    if _uia is None:
        _uia = _Uia()
    return _uia


def _dpi_aware() -> None:
    """Element rectangles are in physical pixels; mouse clicks must be too.

    The call fails quietly when awareness is already set (mss sets it too) and is missing before
    Windows 10 1703; either way is harmless.
    """
    with contextlib.suppress(AttributeError):
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # per monitor v2


def page(hwnd: int) -> Any | None:
    """The web page that is the whole app, as in WhatsApp, or None for any other window.

    Windows lists such a page once for every frame around it. Read from the window, WhatsApp came
    back nine times over and took 8.5 seconds; read from the page itself it takes 0.1 (ADR-133).
    """
    if win.class_name(hwnd).startswith("Chrome_") or WEB_VIEW not in win.child_classes(hwnd):
        return None
    uia = _get()
    try:
        is_document = uia.client.CreatePropertyCondition(
            uia.lib.UIA_ControlTypePropertyId, DOCUMENT_KIND
        )
        root = uia.client.ElementFromHandle(hwnd).BuildUpdatedCache(uia.cache)
        found = root.FindFirstBuildCache(uia.lib.TreeScope_Descendants, is_document, uia.cache)
        if not found:
            return None
        inner, outer = found.CachedBoundingRectangle, root.CachedBoundingRectangle
    except Exception as exc:
        log.debug("No page found in the window: %r", exc)
        return None
    share = _area(inner) / max(1, _area(outer))
    return found if share >= PAGE_SHARE else None


def _area(rect: Any) -> int:
    return int(max(0, rect.right - rect.left) * max(0, rect.bottom - rect.top))


def below(element: Any) -> list[Any]:
    """Everything inside an element, in the order the app lists it."""
    uia = _get()
    found = element.FindAllBuildCache(
        uia.lib.TreeScope_Descendants, uia.client.ControlViewCondition, uia.cache
    )
    if not found:
        return []
    return [found.GetElement(i) for i in range(min(found.Length, MAX_ELEMENTS))]


def _elements(hwnd: int, whole: bool = False) -> list[Any]:
    """Everything in a window. `whole`: also what is around the page that fills it (slow)."""
    try:
        root = None if whole else page(hwnd)
        return below(root or _get().client.ElementFromHandle(hwnd))
    except Exception as exc:  # comtypes raises COMError for a window that went away
        raise UIAError("That window is no longer there.") from exc


def _cached(element: Any, prop: str) -> Any:
    uia = _get()
    return element.GetCachedPropertyValue(getattr(uia.lib, f"UIA_{prop}PropertyId"))


def _state(element: Any) -> str:
    """Whether a switch is on, a tab is chosen, a section is open, and what a drop-down shows.
    A control without the state answers with a value that stands for none."""
    kind = KINDS.get(element.CachedControlType, "")
    toggled = _cached(element, "ToggleToggleState")
    if toggled in (0, 1):
        return "on" if toggled else "off"
    if kind == "menu item":  # without a check mark it can be a command too, so not "off"
        return "on" if _checked(element) else ""
    if kind in ("radio button", "tab", "list item", "tree item"):
        return "selected" if _cached(element, "SelectionItemIsSelected") is True else ""
    if kind == "combo box":
        return str(_cached(element, "ValueValue") or "").strip()[:60]
    if kind == "slider":
        value = _cached(element, "RangeValueValue")
        return f"{value:g}" if isinstance(value, int | float) else ""
    unfolded = _cached(element, "ExpandCollapseExpandCollapseState")
    return {0: "closed", 1: "open"}.get(unfolded, "")


def _checked(element: Any) -> bool:
    """Whether a menu item has a check mark. Older menus say so only the old way."""
    with contextlib.suppress(Exception):
        lib = _get().lib
        state = element.GetCurrentPropertyValue(lib.UIA_LegacyIAccessibleStatePropertyId)
        return isinstance(state, int) and bool(state & STATE_CHECKED)
    return False


def _control(element: Any, occurrence: int, where: str = "") -> Control:
    return Control(
        kind=KINDS.get(element.CachedControlType, "control"),
        # A menu item's name carries its shortcut after a tab: "Time/Date\tF5".
        name=(element.CachedName or "").split("\t")[0].strip(),
        occurrence=occurrence,
        automation_id=element.CachedAutomationId or "",
        enabled=bool(element.CachedIsEnabled),
        password=bool(element.CachedIsPassword),
        state=_state(element),
        where=where,
    )


def _places(elements: list[Any]) -> dict[int, str]:
    """For controls that share their name with another one: what each belongs to. That is the
    smallest named group around it on the screen, or else the last text before it, which is how
    a person tells three "Add to basket" buttons apart."""
    names: dict[tuple[int, str], list[int]] = {}
    for index, element in enumerate(elements):
        if element.CachedControlType in KINDS:
            key = element.CachedControlType, (element.CachedName or "").strip().casefold()
            names.setdefault(key, []).append(index)
    families = [same for same in names.values() if len(same) > 1]
    if not families:
        return {}
    holders = [
        (_area(rect), rect, name)
        for element in elements
        if element.CachedControlType in HOLDERS and (name := (element.CachedName or "").strip())
        for rect in (element.CachedBoundingRectangle,)
    ]
    holders.sort(key=lambda holder: holder[0])
    texts = [
        (index, name)
        for index, element in enumerate(elements)
        if element.CachedControlType == TEXT_KIND and (name := (element.CachedName or "").strip())
    ]
    found: dict[int, str] = {}
    for same in families:
        own = elements[same[0]].CachedName or ""
        around = [
            next((name for _, outer, name in holders if _inside(rect, outer) and name != own), "")
            for rect in (elements[index].CachedBoundingRectangle for index in same)
        ]
        # A name that holds all of them (the window's) says nothing about which one is meant.
        if len(set(around)) == 1:
            around = _texts_before(same, texts, own)
        if len(set(around)) > 1:
            found.update(zip(same, around, strict=True))
    return found


def _texts_before(same: list[int], texts: list[tuple[int, str]], own: str) -> list[str]:
    """The text between one twin and the next: "Blue mug 299" is above its "Add to basket". The
    first one has as many lines as the second, since nothing says where they begin."""
    between = [
        [name for place, name in texts if start < place < end and name != own]
        for start, end in zip([-1, *same], same, strict=False)
    ]
    between[0] = between[0][-max(1, len(between[1])) :]
    return [" ".join(lines[:TOLD_BY]) for lines in between]


def _inside(inner: Any, outer: Any) -> bool:
    return bool(
        outer.left <= inner.left
        and outer.top <= inner.top
        and inner.right <= outer.right
        and inner.bottom <= outer.bottom
        and _area(inner) < _area(outer)
    )


def _on_screen(hwnd: int, elements: list[Any]) -> list[Any]:
    """Those you can see. The entries of an open menu count, also when Windows says that they are
    off the screen: in .NET's menus it says so of all but the first."""
    menus: list[tuple[int, int, int, int]] | None = None
    out = []
    for element in elements:
        if element.CachedIsOffscreen:
            if element.CachedControlType != MENU_ITEM:
                continue
            if menus is None:
                menus = [win.window_area(popup) for popup in win.popups(hwnd)]
            if not any(_within(element.CachedBoundingRectangle, menu) for menu in menus):
                continue
        out.append(element)
    return out


def _within(rect: Any, area: tuple[int, int, int, int]) -> bool:
    left, top, right, bottom = area
    has_size = rect.right > rect.left and rect.bottom > rect.top
    return bool(
        has_size and left <= rect.left and rect.right <= right and top <= rect.top
        and rect.bottom <= bottom
    )  # fmt: skip


def _popup_elements(hwnd: int, seen: list[Any]) -> list[Any]:
    """What is in the menus and lists this app has open. Those are windows of their own, so a
    menu opened with a right click was not in the window it belongs to."""
    known = {(e.CachedControlType, e.CachedName) for e in seen}
    out: list[Any] = []
    for popup in win.popups(hwnd):
        with contextlib.suppress(Exception):  # it closed meanwhile
            inside = below(_get().client.ElementFromHandle(popup))
            out += [e for e in inside if (e.CachedControlType, e.CachedName) not in known]
    return out


def _walk(
    hwnd: int, visible_only: bool = True, whole: bool = False
) -> list[tuple[Any, Control | None, str | None]]:
    """Each element with its Control (if it can be used) and its text (if it has any).

    Elements scrolled out of view are skipped, except in a minimized window, where UIA reports
    everything as off screen.
    """
    seen: dict[tuple[str, str], int] = {}
    out: list[tuple[Any, Control | None, str | None]] = []
    elements = _elements(hwnd, whole)
    elements += _popup_elements(hwnd, elements)
    if visible_only:
        elements = _on_screen(hwnd, elements)
    places = _places(elements)
    menu = any(element.CachedControlType == MENU_ITEM for element in elements)
    ticked = win.ticked(hwnd) if menu else set()
    for index, element in enumerate(elements):
        kind = element.CachedControlType
        control: Control | None = None
        if kind in KINDS:
            probe = _control(element, 0)
            if probe.name or kind in TYPABLE_KINDS:
                key = (probe.kind, probe.name.casefold())
                control = _control(element, seen.get(key, 0), places.get(index, ""))
                seen[key] = control.occurrence + 1
                if kind == MENU_ITEM and control.name in ticked:
                    control = replace(control, state="on")
        out.append((element, control, _text_of(element, kind)))
    return out


def _text_of(element: Any, kind: int) -> str | None:
    if kind == TEXT_KIND:
        return (element.CachedName or "").strip() or None
    if kind in EDITABLE_KINDS and not element.CachedIsPassword:
        value = _cached(element, "ValueValue")
        if isinstance(value, str) and value.strip():
            return value.strip()
        if _cached(element, "IsTextPatternAvailable"):
            return box_text(element)
    return None


def box_text(element: Any) -> str | None:
    """What stands in a box that gives no value. Browsers answer with its label when it is empty:
    "Message Body" is then no text that somebody wrote."""
    text = _document_text(element)
    return None if text == (element.CachedName or "").strip() else text


def _document_text(element: Any, limit: int = 20000) -> str | None:
    uia = _get()
    try:
        pattern = element.GetCurrentPattern(TEXT)
        text_pattern = pattern.QueryInterface(uia.lib.IUIAutomationTextPattern)
        text = text_pattern.DocumentRange.GetText(limit)
    except Exception:
        return None
    return text.strip() or None if isinstance(text, str) else None


def read_window(
    hwnd: int, max_chars: int, visible_only: bool = True, whole: bool = False
) -> tuple[WindowContent, bool]:
    """Visible text and usable controls. The bool says whether the text was cut off."""
    lines: list[str] = []
    controls: list[Control] = []
    total, truncated = 0, False
    walked = _walk(hwnd, visible_only, whole)
    own = None if whole else page(hwnd)
    if own is not None:  # its text is not in its elements: WhatsApp's messages have no names
        words = _document_text(own) or ""
        walked = [(element, control, None) for element, control, _ in walked]
        lines = [line.strip() for line in words[:max_chars].splitlines() if line.strip()]
        truncated = len(words) > max_chars
    for _element, control, text in walked:
        if control is not None:
            controls.append(control)
        if text and not truncated and (not lines or lines[-1] != text):
            if total + len(text) > max_chars:
                text, truncated = text[: max(0, max_chars - total)], True
            lines.append(text)
            total += len(text)
    return WindowContent(lines=[line for line in lines if line], controls=controls), truncated


def find_control(hwnd: int, wanted: Control) -> Any:
    """The live element for a control seen earlier, or UIAError if it is gone."""
    for whole in (False, True) if page(hwnd) is not None else (False,):
        for element, control, _text in _walk(hwnd, whole=whole):
            if (
                control is not None
                and control.kind == wanted.kind
                and control.name.casefold() == wanted.name.casefold()
                and control.occurrence == wanted.occurrence
            ):
                return element
    raise UIAError(f"The {wanted.label} is no longer in that window.")


def control_area(hwnd: int, wanted: Control) -> tuple[int, int, int, int] | None:
    """Where a control is on the screen, or None when it has no place there."""
    try:
        rect = find_control(hwnd, wanted).CachedBoundingRectangle
    except Exception as exc:
        log.debug("No place found for %s: %r", wanted.label, exc)
        return None
    if rect.right <= rect.left or rect.bottom <= rect.top:
        return None
    return int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)


def choose(hwnd: int, wanted: Control, option: str) -> None:
    """Choose an entry of a drop-down list by its exact name. The caller looks at what it shows
    afterwards."""
    uia = _get()
    lib = uia.lib
    element = find_control(hwnd, wanted)
    if not element.CachedIsEnabled:
        raise UIAError(f"The {wanted.label} is greyed out.")
    with contextlib.suppress(Exception):
        element.SetFocus()
    handle = element.CurrentNativeWindowHandle or 0
    # Also when the list is open: an entry that is only selected there shows, and the app does not
    # hear of it.
    if offered := win.list_entries(handle):
        if option not in offered:
            raise UIAError(f"There is no '{option}' in the {wanted.label}.")
        win.choose_entry(handle, offered.index(option))
        return
    unfold = element.GetCurrentPattern(EXPAND_COLLAPSE)
    if unfold:
        unfold = unfold.QueryInterface(lib.IUIAutomationExpandCollapsePattern)
        with contextlib.suppress(Exception):
            unfold.Expand()
        time.sleep(OPENS_S)
    entry = next((e for e in _entries(hwnd, element) if _named(e, option)), None)
    if entry is None:
        if unfold:
            with contextlib.suppress(Exception):
                unfold.Collapse()
        raise UIAError(f"There is no '{option}' in the {wanted.label}.")
    for pattern_id, interface, method in (
        (SELECTION_ITEM, lib.IUIAutomationSelectionItemPattern, "Select"),
        (INVOKE, lib.IUIAutomationInvokePattern, "Invoke"),
    ):
        with contextlib.suppress(Exception):
            pattern = entry.GetCurrentPattern(pattern_id)
            if pattern:
                getattr(pattern.QueryInterface(interface), method)()
                break
    if unfold:
        with contextlib.suppress(Exception):
            unfold.Collapse()


def options(hwnd: int, wanted: Control) -> list[str]:
    """What a drop-down list offers. It is unfolded for that, and folded again."""
    uia = _get()
    element = find_control(hwnd, wanted)
    names = [(e.CachedName or "").strip() for e in _entries(hwnd, element)]
    if not names:
        names = win.list_entries(element.CurrentNativeWindowHandle or 0)
    if not names:
        unfold = element.GetCurrentPattern(EXPAND_COLLAPSE)
        if unfold:
            unfold = unfold.QueryInterface(uia.lib.IUIAutomationExpandCollapsePattern)
            with contextlib.suppress(Exception):
                unfold.Expand()
                time.sleep(OPENS_S)
                names = [(e.CachedName or "").strip() for e in _entries(hwnd, element)]
                unfold.Collapse()
    return [name for name in names if name]


def _entries(hwnd: int, element: Any) -> list[Any]:
    """The entries of a drop-down list: inside it, or in the list it has open."""
    inside = [e for e in below(element) if e.CachedControlType == 50007]
    if inside:
        return inside
    popups = _popup_elements(hwnd, [])
    return [e for e in popups if e.CachedControlType == 50007]


def _named(element: Any, name: str) -> bool:
    return (element.CachedName or "").strip().casefold() == name.strip().casefold()


def set_number(hwnd: int, wanted: Control, value: float) -> None:
    """Move a slider."""
    lib = _get().lib
    element = find_control(hwnd, wanted)
    pattern = element.GetCurrentPattern(RANGE_VALUE)
    if not pattern:
        raise UIAError(f"The {wanted.label} does not take a number.")
    slider = pattern.QueryInterface(lib.IUIAutomationRangeValuePattern)
    low, high = slider.CurrentMinimum, slider.CurrentMaximum
    if not low <= value <= high:
        raise UIAError(f"The {wanted.label} goes from {low:g} to {high:g}.")
    slider.SetValue(value)


def press(hwnd: int, wanted: Control) -> str:
    """Press a control the way the app expects, falling back to a mouse click. Returns how."""
    uia = _get()
    element = find_control(hwnd, wanted)
    if not element.CachedIsEnabled:
        raise UIAError(f"The {wanted.label} is greyed out.")
    lib = uia.lib
    if element.CachedControlType == MENU_ITEM and win.has_menu_bar(hwnd):
        # A menu that Windows itself draws, as in Notepad. UI Automation says that it opened
        # "Format", after a second, and nothing opens. A real click does it.
        return _click(hwnd, element, wanted)
    if _press_as_message(hwnd, element):
        return "pressed"
    attempts = (
        (INVOKE, lib.IUIAutomationInvokePattern, "Invoke", "pressed"),
        (TOGGLE, lib.IUIAutomationTogglePattern, "Toggle", "toggled"),
        (SELECTION_ITEM, lib.IUIAutomationSelectionItemPattern, "Select", "selected"),
        (EXPAND_COLLAPSE, lib.IUIAutomationExpandCollapsePattern, "Expand", "opened"),
    )
    for pattern_id, interface, method, done in attempts:
        try:
            pattern = element.GetCurrentPattern(pattern_id)
            if not pattern:
                continue
            _start(getattr(pattern.QueryInterface(interface), method))
            return done
        except Exception as exc:
            log.debug("Pattern %s failed on %s: %r", pattern_id, wanted.label, exc)
    return _click(hwnd, element, wanted)


def _click(hwnd: int, element: Any, wanted: Control) -> str:
    rect = element.CachedBoundingRectangle
    if rect.right <= rect.left or rect.bottom <= rect.top:
        raise UIAError(f"The {wanted.label} cannot be pressed.")
    middle = (rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2
    if not win.reaches(hwnd, *middle):
        raise UIAError(f"Another window covers the {wanted.label}, so I did not click there.")
    sendinput.click_at(*middle)
    return "clicked"


def _press_as_message(hwnd: int, element: Any) -> bool:
    """Press a button or a menu item of an older app with a window message. UI Automation presses
    those with a call that lasts as long as the dialog they open, and nothing in that dialog could
    be read or pressed. In .NET's menus it also waits two seconds and closes the menu around."""
    kind, handle = element.CachedControlType, element.CurrentNativeWindowHandle or 0
    if kind == BUTTON and "button" in win.class_name(handle).casefold():
        win.press_button(handle)
        return True
    dotnet = win.class_name(hwnd).startswith("WindowsForms") and not win.has_menu_bar(hwnd)
    if kind != MENU_ITEM or not dotnet:
        return False
    old = element.GetCurrentPattern(LEGACY)
    if old and any(inside.CachedControlType == MENU_ITEM for inside in below(element)):
        old = old.QueryInterface(_get().lib.IUIAutomationLegacyIAccessiblePattern)
        _start(old.DoDefaultAction)  # it opens the next menu, at once
        return True
    rect = element.CachedBoundingRectangle
    middle = (rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2
    return rect.right > rect.left and win.click_as_message(hwnd, *middle)


def _start(act: Callable[[], object]) -> None:
    """Press without waiting for what comes of it. In older apps the call only returns when a
    dialog it opened is closed again, and until then nothing else could be read or pressed."""
    failed: list[Exception] = []

    def work() -> None:
        import comtypes

        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        try:
            act()
        except Exception as exc:
            failed.append(exc)

    thread = threading.Thread(target=work, name="jarvis-press", daemon=True)
    thread.start()
    thread.join(STARTS_S)
    if failed:
        raise failed[0]


def _windows_around(element: Any) -> list[int]:
    """The windows an element is in, from the inside out (also for WebView2 and other child
    processes, where the element's process is not the window's). For UI Automation a dialog is a
    part of the window that opened it, so a box in a dialog is in both."""
    uia = _get()
    walker = uia.client.ControlViewWalker
    root = uia.client.GetRootElement()
    current, handles = element, []
    for _ in range(MAX_PARENT_STEPS):
        if not current or uia.client.CompareElements(current, root):
            break
        if handle := current.CurrentNativeWindowHandle:
            handles.append(int(handle))
        current = walker.GetParentElement(current)
    return handles


def window_with_cursor() -> int:
    """The window or dialog that holds what has the keyboard focus, or 0 when nothing says so."""
    uia = _get()
    try:
        around = _windows_around(uia.client.GetFocusedElement())
    except Exception:
        return 0
    return win.root_of(around[0]) if around else 0


def focused_control(hwnd: int) -> Control | None:
    """The control with the keyboard focus, if it is inside this window."""
    uia = _get()
    try:
        element = uia.client.GetFocusedElement()
        element = element.BuildUpdatedCache(uia.cache)
    except Exception:
        return None
    if hwnd not in _windows_around(element):
        return None
    if element.CachedControlType not in TYPABLE_KINDS and not _cached(
        element, "IsValuePatternAvailable"
    ):
        return Control(kind=KINDS.get(element.CachedControlType, "control"), name="")
    return _control(element, 0)


def _focused_field_inside(hwnd: int) -> Any:
    """The text field holding the focus inside this window, or None. A busy app can refuse."""
    uia = _get()
    try:
        condition = uia.client.CreatePropertyCondition(uia.lib.UIA_HasKeyboardFocusPropertyId, True)
        root = page(hwnd) or uia.client.ElementFromHandle(hwnd)
        found = root.FindAllBuildCache(uia.lib.TreeScope_Descendants, condition, uia.cache)
        for index in range(found.Length if found else 0):
            element = found.GetElement(index)
            if element.CachedControlType in EDITABLE_KINDS:
                return element
    except Exception as exc:
        log.debug("Could not look for the focused field: %r", exc)
    return None


def focused_text(hwnd: int) -> str | None:
    """The text in the focused field of this window, or None if the focus is not in it."""
    uia = _get()
    try:
        element = uia.client.GetFocusedElement().BuildUpdatedCache(uia.cache)
    except Exception:
        return None
    if hwnd not in _windows_around(element):
        return None
    if element.CachedControlType not in TYPABLE_KINDS:
        # A WebView2 app reports its host pane as focused; the real field is inside it.
        element = _focused_field_inside(hwnd) or element
    value = _cached(element, "ValueValue")
    if isinstance(value, str) and value:
        return value
    if _cached(element, "IsTextPatternAvailable"):
        return box_text(element) or ""
    return ""


LINE_BOX = 90  # pixels: a box this high holds one line, so its left end is where text goes


def typing_area(hwnd: int) -> tuple[int, int, int, int] | None:
    """Where the next letter will stand in this window, and from there to the right end of its box.
    None when the app does not say. Only for showing it: nothing is typed by this."""
    uia = _get()
    try:
        element = uia.client.GetFocusedElement().BuildUpdatedCache(uia.cache)
        if hwnd not in _windows_around(element):
            return None
        if element.CachedControlType not in TYPABLE_KINDS:
            element = _focused_field_inside(hwnd) or element
        box = element.CachedBoundingRectangle
        spot = _cursor_in(element)
        if spot is not None and box.left <= spot[0] <= box.right:
            return spot[0], spot[1], int(box.right), spot[2]
        if 0 < box.bottom - box.top <= LINE_BOX:
            return int(box.left) + 4, int(box.top), int(box.right), int(box.bottom)
    except Exception as exc:
        log.debug("Nobody says where the text goes: %r", exc)
    return None


def _cursor_in(element: Any) -> tuple[int, int, int] | None:
    """The text cursor's left, top, and bottom, from the letter it stands at."""
    pattern = element.GetCurrentPattern(TEXT)
    if not pattern:  # an old edit field, as in the Notepad of Windows 10
        return win.text_cursor(element.CurrentNativeWindowHandle or 0)
    lib = _get().lib
    chosen = pattern.QueryInterface(lib.IUIAutomationTextPattern).GetSelection()
    if not chosen.Length:
        return None
    here = chosen.GetElement(0)
    after, before = here.Clone(), here.Clone()
    after.ExpandToEnclosingUnit(lib.TextUnit_Character)
    before.MoveEndpointByUnit(lib.TextPatternRangeEndpoint_Start, lib.TextUnit_Character, -1)
    # What is marked, the letter after the cursor, or at the end of the text the one before it.
    for letters, past_it in ((here, False), (after, False), (before, True)):
        places = letters.GetBoundingRectangles()
        if places and len(places) >= 4 and places[3] > 0:
            left, top, width, height = places[:4]
            return round(left + width * past_it), round(top), round(top + height)
    return None


def selected_text(hwnd: int, limit: int) -> str:
    """The text selected in this window, or "" when there is none or the app does not tell."""
    uia = _get()
    try:
        element = uia.client.GetFocusedElement().BuildUpdatedCache(uia.cache)
        if element.CachedIsPassword or hwnd not in _windows_around(element):
            return ""
        pattern = element.GetCurrentPattern(TEXT)
        if pattern:
            ranges = pattern.QueryInterface(uia.lib.IUIAutomationTextPattern).GetSelection()
            parts = [ranges.GetElement(i).GetText(limit) for i in range(ranges.Length)]
        else:  # the old edit field, as in the Notepad of Windows 10
            start, end = win.edit_selection(element.CurrentNativeWindowHandle or 0)
            parts = [str(_cached(element, "ValueValue") or "")[start:end]]
    except Exception:
        return ""  # no text pattern here, or the window went away
    return "\n".join(part.strip() for part in parts if part and part.strip())[:limit]


def focus_field(hwnd: int, field: Control | None = None) -> Control:
    """Put the keyboard focus in a text field of this window and return it.

    With `field`, that one. Otherwise keep the focused field if there is one, else take the first
    visible field. The caller has already brought the window to the front.
    """
    if field is None:
        current = focused_control(hwnd)
        if current is not None and current.kind in {KINDS[k] for k in TYPABLE_KINDS}:
            return current
        for element, control, _text in _walk(hwnd):
            if control is not None and element.CachedControlType in EDITABLE_KINDS:
                field = control
                break
        if field is None:
            raise UIAError("I can't find a place to type in that window.")
    element = find_control(hwnd, field)
    if not element.CachedIsEnabled:
        raise UIAError(f"The {field.label} is greyed out.")
    try:
        element.SetFocus()
    except Exception as exc:
        raise UIAError(f"Windows did not let me put the cursor in the {field.label}.") from exc
    return _control(element, field.occurrence)
