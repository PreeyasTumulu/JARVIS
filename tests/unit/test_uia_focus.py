"""focused_text: WebView2 apps report a host pane as focused, with the real field inside it."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from jarvis.platform import uia, windows

PANE, EDIT = 50033, 50004
HWND = 42
# The real ones: conftest replaces them for every test.
focused_text, same_family = uia.focused_text, windows.same_family
reaches, typing_area = windows.reaches, uia.typing_area


def element(kind: int, value: str = "") -> Any:
    return SimpleNamespace(CachedControlType=kind, value=value)


class Found:
    def __init__(self, items: list[Any]) -> None:
        self.items = items
        self.Length = len(items)

    def GetElement(self, index: int) -> Any:
        return self.items[index]


@pytest.fixture
def window(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """A scripted UIA client: what has the focus, and what is focused inside the window."""
    state: dict[str, Any] = {"focused": element(PANE), "inside": [], "top": HWND, "refuse": False}

    def find_all(_scope: Any, _condition: Any, _cache: Any) -> Found:
        if state["refuse"]:
            raise OSError("the app is busy")
        return Found(state["inside"])

    client = SimpleNamespace(
        GetFocusedElement=lambda: SimpleNamespace(BuildUpdatedCache=lambda _c: state["focused"]),
        CreatePropertyCondition=lambda _prop, _value: "condition",
        ElementFromHandle=lambda _hwnd: SimpleNamespace(FindAllBuildCache=find_all),
    )
    lib = SimpleNamespace(UIA_HasKeyboardFocusPropertyId=1, TreeScope_Descendants=4)
    monkeypatch.setattr(uia, "_get", lambda: SimpleNamespace(client=client, lib=lib, cache="cache"))
    monkeypatch.setattr(uia, "_windows_around", lambda _e: [7, state["top"]])
    monkeypatch.setattr(
        uia,
        "_cached",
        lambda e, prop: e.value if prop == "ValueValue" else False,
    )
    return state


def test_reads_the_field_focused_inside_a_web_view(window: dict[str, Any]) -> None:
    window["inside"] = [element(PANE), element(EDIT, "hello")]
    assert focused_text(HWND) == "hello"


def test_a_directly_focused_field_is_read_without_searching(window: dict[str, Any]) -> None:
    window["focused"] = element(EDIT, "typed")
    window["refuse"] = True
    assert focused_text(HWND) == "typed"


def test_a_pane_with_no_field_inside_has_no_text(window: dict[str, Any]) -> None:
    window["inside"] = [element(PANE)]
    assert focused_text(HWND) == ""


def test_a_busy_app_reads_as_no_text_instead_of_failing(window: dict[str, Any]) -> None:
    window["refuse"] = True
    assert focused_text(HWND) == ""


def test_focus_in_another_window_is_not_read(window: dict[str, Any]) -> None:
    window["top"] = 7
    window["inside"] = [element(EDIT, "hello")]
    assert focused_text(HWND) is None


def test_a_box_in_a_dialog_is_in_the_dialog_and_in_the_window_behind_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Paint's size dialog: Jarvis typed into Width and could not read it back."""
    root = SimpleNamespace(CurrentNativeWindowHandle=1, parent=None)
    main = SimpleNamespace(CurrentNativeWindowHandle=HWND, parent=root)
    dialog = SimpleNamespace(CurrentNativeWindowHandle=777, parent=main)
    group = SimpleNamespace(CurrentNativeWindowHandle=0, parent=dialog)
    box = SimpleNamespace(CurrentNativeWindowHandle=9, parent=group)
    client = SimpleNamespace(
        ControlViewWalker=SimpleNamespace(GetParentElement=lambda e: e.parent),
        GetRootElement=lambda: root,
        CompareElements=lambda one, other: one is other,
    )
    monkeypatch.setattr(uia, "_get", lambda: SimpleNamespace(client=client))
    assert uia._windows_around(box) == [9, 777, HWND]


def test_a_dialog_belongs_to_the_window_that_opened_it(monkeypatch: pytest.MonkeyPatch) -> None:
    owners = {777: HWND, 778: 777}  # a dialog, and one it opened
    fake = SimpleNamespace(
        GetAncestor=lambda hwnd, _which: {9: 777}.get(hwnd, hwnd),
        GetWindow=lambda hwnd, _which: owners.get(hwnd),
    )
    monkeypatch.setattr(windows, "user32", fake)
    assert all(same_family(one, HWND) for one in (HWND, 777, 778, 9))
    assert not same_family(777, 500)


@pytest.mark.parametrize(
    ("under", "lands"),
    [
        (9, True),  # a button of this window
        (30, True),  # an open menu: a window of its own, of the same program
        (40, False),  # another program's window that stays on top
        (50, True),  # a picture that clicks go through, such as Jarvis's orb
        (0, False),
    ],
)
def test_a_click_must_not_land_in_another_program(
    monkeypatch: pytest.MonkeyPatch, under: int, lands: bool
) -> None:
    fake = SimpleNamespace(
        WindowFromPoint=lambda _spot: under,
        GetAncestor=lambda hwnd, _which: {9: HWND}.get(hwnd, hwnd),
        GetWindow=lambda _hwnd, _which: None,
        GetWindowLongW=lambda hwnd, _which: windows.WS_EX_TRANSPARENT if hwnd == 50 else 0,
    )
    monkeypatch.setattr(windows, "user32", fake)
    monkeypatch.setattr(windows, "window_pid", lambda hwnd: 1 if hwnd in (HWND, 30) else 2)
    assert reaches(HWND, 10, 10) is lands


# Where the next letter will stand, for the orb (ADR-166)


class Letters:
    """A piece of text that knows where it is drawn. An empty one is drawn nowhere."""

    def __init__(self, start: int, end: int, length: int) -> None:
        self.start, self.end, self.length = start, end, length

    def Clone(self) -> Letters:
        return Letters(self.start, self.end, self.length)

    def ExpandToEnclosingUnit(self, _unit: int) -> None:
        self.end = min(self.length, self.start + 1)

    def MoveEndpointByUnit(self, _end: int, _unit: int, count: int) -> None:
        self.start = max(0, self.start + count)

    def GetBoundingRectangles(self) -> tuple[float, ...]:
        """Letters 8 wide and 20 high, from 100 on."""
        size = self.end - self.start
        return (100.0 + 8 * self.start, 50.0, 8.0 * size, 20.0) if size > 0 else ()


def box(chosen: Letters | None, *, high: int = 400) -> Any:
    pattern = SimpleNamespace(
        QueryInterface=lambda _which: SimpleNamespace(
            GetSelection=lambda: Found([chosen] if chosen else [])
        )
    )
    return SimpleNamespace(
        CachedControlType=EDIT,
        CurrentNativeWindowHandle=9,
        CachedBoundingRectangle=SimpleNamespace(left=90, top=40, right=600, bottom=40 + high),
        GetCurrentPattern=lambda _which: pattern if chosen else None,
    )


@pytest.mark.parametrize(
    ("chosen", "left"),
    [
        (Letters(3, 3, 10), 124),  # in the middle: at the letter after the cursor
        (Letters(10, 10, 10), 180),  # at the end: after the last letter
        (Letters(2, 6, 10), 116),  # something is marked, and the text takes its place
    ],
)
def test_where_the_text_goes(
    window: dict[str, Any], monkeypatch: pytest.MonkeyPatch, chosen: Letters, left: int
) -> None:
    lib = uia._get().lib
    lib.IUIAutomationTextPattern = lib.TextUnit_Character = lib.TextPatternRangeEndpoint_Start = 0
    window["focused"] = box(chosen)
    assert typing_area(HWND) == (left, 50, 600, 70)


def test_a_box_without_a_text_cursor_is_known_by_its_place(window: dict[str, Any]) -> None:
    window["focused"] = box(None, high=30)
    assert typing_area(HWND) == (94, 40, 600, 70)
    window["focused"] = box(None)  # a whole page: anywhere in it would be a guess
    assert typing_area(HWND) is None


def test_an_old_edit_field_has_windows_own_text_cursor(
    window: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Notepad of Windows 10: it has no text pattern at all."""
    monkeypatch.setattr(windows, "text_cursor", lambda hwnd: (300, 60, 76) if hwnd == 9 else None)
    window["focused"] = box(None)
    assert typing_area(HWND) == (300, 60, 600, 76)


def test_nobody_says_where_the_text_goes(window: dict[str, Any]) -> None:
    window["focused"] = element(PANE)  # no place, no text
    assert typing_area(HWND) is None
    window["focused"] = box(None, high=30)
    window["top"] = 7  # you are in another window by now
    assert typing_area(HWND) is None
