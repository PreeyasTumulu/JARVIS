"""What a control shows, and what it belongs to when it shares its name (platform/uia.py)."""

from __future__ import annotations

import threading
from types import SimpleNamespace
from typing import Any

import pytest

from jarvis.platform import uia

press, choose = uia.press, uia.choose  # the real ones: conftest replaces them for every test

BUTTON, CHECK, COMBO, EDIT, LIST_ITEM, MENU_ITEM, RADIO, TEXT, GROUP, PANE = (
    50000, 50002, 50003, 50004, 50007, 50011, 50013, 50020, 50026, 50033,
)  # fmt: skip


def element(
    kind: int, name: str, area: tuple[int, int, int, int] = (0, 0, 10, 10), **props: Any
) -> Any:
    left, top, right, bottom = area
    return SimpleNamespace(
        CachedIsOffscreen=props.pop("off", False),
        CachedControlType=kind,
        CachedName=name,
        CachedBoundingRectangle=SimpleNamespace(left=left, top=top, right=right, bottom=bottom),
        props=props,
    )


@pytest.fixture(autouse=True)
def properties(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(uia, "_cached", lambda element, prop: element.props.get(prop))


def test_twins_belong_to_the_group_around_them() -> None:
    elements = [
        element(PANE, "Practice", (0, 0, 400, 400)),
        element(GROUP, "Home address", (10, 10, 190, 100)),
        element(BUTTON, "Save", (20, 60, 60, 80)),
        element(GROUP, "Work address", (200, 10, 390, 100)),
        element(BUTTON, "Save", (210, 60, 250, 80)),
        element(BUTTON, "Apply", (10, 200, 60, 220)),
    ]
    assert uia._places(elements) == {2: "Home address", 4: "Work address"}


def test_twins_on_a_page_belong_to_the_text_above_them() -> None:
    page = (0, 0, 800, 800)
    elements = [
        element(PANE, "Mug shop - Edge", page),
        element(TEXT, "Mug shop", (0, 0, 80, 20)),
        element(TEXT, "Red mug", (0, 20, 80, 40)),
        element(TEXT, "299 rupees", (0, 40, 80, 60)),
        element(BUTTON, "Add to basket", (0, 60, 80, 80)),
        element(TEXT, "Blue mug", (0, 80, 80, 100)),
        element(TEXT, "349 rupees", (0, 100, 80, 120)),
        element(BUTTON, "Add to basket", (0, 120, 80, 140)),
    ]
    assert uia._places(elements) == {4: "Red mug 299 rupees", 7: "Blue mug 349 rupees"}


def test_names_that_are_not_shared_need_no_place() -> None:
    elements = [element(GROUP, "Look", (0, 0, 99, 99)), element(BUTTON, "Save", (1, 1, 9, 9))]
    assert uia._places(elements) == {}
    # Nothing tells these two apart, so nothing is claimed about them.
    assert uia._places([element(BUTTON, "X"), element(BUTTON, "X")]) == {}


@pytest.mark.parametrize(
    ("kind", "props", "state"),
    [
        (CHECK, {"ToggleToggleState": 1}, "on"),
        (CHECK, {"ToggleToggleState": 0}, "off"),
        (CHECK, {"ToggleToggleState": 2}, ""),  # neither
        (RADIO, {"SelectionItemIsSelected": True}, "selected"),
        (RADIO, {"SelectionItemIsSelected": False}, ""),
        (COMBO, {"ValueValue": " Telugu "}, "Telugu"),
        (50015, {"RangeValueValue": 12.0}, "12"),
        (BUTTON, {"ExpandCollapseExpandCollapseState": 1}, "open"),
        (BUTTON, {}, ""),
        (MENU_ITEM, {"ToggleToggleState": 0}, "off"),
        (MENU_ITEM, {"ToggleToggleState": 1}, "on"),
        (MENU_ITEM, {}, ""),  # off, or a command
    ],
)
def test_what_a_control_shows(kind: int, props: dict[str, Any], state: str) -> None:
    assert uia._state(element(kind, "X", **props)) == state


def test_the_entries_of_an_open_menu_count_whatever_windows_says(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """.NET says that all but the first entry of an open menu are off the screen."""
    inside = element(MENU_ITEM, "100%", (10, 30, 90, 50), off=True)
    shut = element(MENU_ITEM, "Copy", (300, 30, 390, 50), off=True)
    empty = element(MENU_ITEM, "Zoom", (0, 0, 0, 0), off=True)
    button = element(BUTTON, "Below", (10, 30, 90, 50), off=True)
    shown = element(BUTTON, "Apply", (10, 200, 60, 220))
    monkeypatch.setattr(uia.win, "popups", lambda hwnd: [7])
    monkeypatch.setattr(uia.win, "window_area", lambda hwnd: (0, 20, 100, 120))
    assert uia._on_screen(1, [inside, shut, empty, button, shown]) == [inside, shown]


def test_an_older_button_is_pressed_without_waiting_for_its_dialog(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pressed: list[int] = []
    monkeypatch.setattr(uia.win, "press_button", pressed.append)
    monkeypatch.setattr(uia.win, "class_name", lambda hwnd: "Button" if hwnd == 5 else "Chrome")
    old, new = element(BUTTON, "Options"), element(BUTTON, "Options")
    old.CurrentNativeWindowHandle, new.CurrentNativeWindowHandle = 5, 0
    assert (uia._press_as_message(1, old), uia._press_as_message(1, new)) == (True, False)
    assert pressed == [5]


def test_a_press_that_fails_says_so_and_a_slow_one_is_not_waited_for(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fails() -> None:
        raise OSError("gone")

    with pytest.raises(OSError, match="gone"):
        uia._start(fails)
    monkeypatch.setattr(uia, "STARTS_S", 0.05)
    over = threading.Event()
    uia._start(lambda: over.wait(10))  # a dialog that stays open
    over.set()


def test_a_menu_that_windows_draws_gets_a_real_click(monkeypatch: pytest.MonkeyPatch) -> None:
    """Notepad's "Format": UI Automation said that it opened the menu, and no menu was there."""
    clicks: list[tuple[int, int]] = []
    menu = element(MENU_ITEM, "Format", (10, 20, 50, 40))
    menu.CachedIsEnabled = True
    monkeypatch.setattr(uia, "find_control", lambda hwnd, wanted: menu)
    monkeypatch.setattr(uia, "_get", lambda: SimpleNamespace(lib=None))
    monkeypatch.setattr(uia.win, "has_menu_bar", lambda hwnd: hwnd == 1)
    monkeypatch.setattr(uia.sendinput, "click_at", lambda x, y: clicks.append((x, y)))
    assert press(1, uia.Control("menu item", "Format")) == "clicked"
    assert clicks == [(30, 30)]


def test_an_empty_box_does_not_hold_its_own_label(monkeypatch: pytest.MonkeyPatch) -> None:
    """Seen in Edge on 2026-12-29: an empty "Add location" was read out as the place."""
    boxes = [
        element(EDIT, "Add location"),
        element(EDIT, "Message Body"),
        element(EDIT, "Note"),
    ]
    for box in boxes:
        box.CachedIsPassword = False
        box.props["IsTextPatternAvailable"] = True
    boxes[2].props["ValueValue"] = "Note"  # somebody wrote just that
    texts = {"Add location": "Add location", "Message Body": "On my way", "Note": "Note"}
    monkeypatch.setattr(uia, "_document_text", lambda box: texts[box.CachedName])
    assert [uia._text_of(box, EDIT) for box in boxes] == [None, "On my way", "Note"]


def test_a_choice_in_an_open_list_reaches_the_app(monkeypatch: pytest.MonkeyPatch) -> None:
    """Seen on 2026-12-29: selected in the open list, "French" showed and the app kept Hindi."""
    box = element(COMBO, "Language")
    box.CachedIsEnabled, box.CurrentNativeWindowHandle = True, 7
    box.SetFocus = lambda: None
    told: list[tuple[int, int]] = []
    monkeypatch.setattr(uia, "_get", lambda: SimpleNamespace(lib=None))
    monkeypatch.setattr(uia, "find_control", lambda hwnd, wanted: box)
    monkeypatch.setattr(uia, "_entries", lambda hwnd, found: [element(LIST_ITEM, "French")])
    monkeypatch.setattr(uia.win, "list_entries", lambda handle: ["English", "French"])
    monkeypatch.setattr(uia.win, "choose_entry", lambda handle, n: told.append((handle, n)))
    language = uia.Control(name="Language", kind="combo box")
    choose(1, language, "French")
    assert told == [(7, 1)]
    with pytest.raises(uia.UIAError, match="no 'Tamil'"):
        choose(1, language, "Tamil")
