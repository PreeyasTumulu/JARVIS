"""What a control shows, and what it belongs to when it shares its name (platform/uia.py)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from jarvis.platform import uia

BUTTON, CHECK, COMBO, RADIO, TEXT, GROUP, PANE = (
    50000, 50002, 50003, 50013, 50020, 50026, 50033,
)  # fmt: skip


def element(
    kind: int, name: str, area: tuple[int, int, int, int] = (0, 0, 10, 10), **props: Any
) -> Any:
    left, top, right, bottom = area
    return SimpleNamespace(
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
    ],
)
def test_what_a_control_shows(kind: int, props: dict[str, Any], state: str) -> None:
    assert uia._state(element(kind, "X", **props)) == state
