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
reaches = windows.reaches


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
