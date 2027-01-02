"""A task in one window, cut into its parts by rule (ADR-206)."""

from __future__ import annotations

import pytest

from jarvis.core.parts import in_parts


@pytest.mark.parametrize(
    ("task", "parts"),
    [
        (
            "write Dear team, on the first line, and then insert the time and date from the Edit "
            "menu",
            ["write Dear team, on the first line", "insert the time and date from the Edit menu"],
        ),
        (
            "write Rent due, and add the date with the Edit menu",
            ["write Rent due", "add the date with the Edit menu"],
        ),
        ("write hello and then select all", ["write hello", "select all"]),
        ("write hello. Then press enter", ["write hello", "press enter"]),
        (
            "in Properties in the Tools menu set the title to Rent and press OK",
            ["in Properties in the Tools menu set the title to Rent and press OK"],  # where it is
        ),
        (
            "turn on Sounds, set the language to Hindi and press Apply",
            ["turn on Sounds", "set the language to Hindi", "press Apply"],
        ),
        (
            "in Practice, turn on Sounds and press Apply",
            ["in Practice, turn on Sounds", "press Apply"],
        ),
        (
            "first open the View menu, then choose Zoom, and finally click Zoom in",
            ["first open the View menu", "choose Zoom", "click Zoom in"],
        ),
        (
            "fill in the name with Ravi, the phone with 98480, and press Save",
            ["fill in the name with Ravi, the phone with 98480", "press Save"],
        ),
    ],
)
def test_several_things(task: str, parts: list[str]) -> None:
    assert in_parts(task) == parts


@pytest.mark.parametrize(
    "task",
    [
        "write milk, eggs and bread",
        "write wash the rice and add water, then add salt",
        "write please open the door and close the window",
        'write "press Enter and then click OK"',
        "write Hello and make it bold in the Format menu",  # what "it" is stands in the first part
        "select the first line and copy it",
        "set the title to Rent and the colour to red",
        "turn on Sounds if the volume is up, and press Apply",
        "make the canvas 800 by 600",
        "in the Edit menu, choose Undo",
        "on the Insert tab, click Table",
        "fill in the form with my name and leave the rest empty",
        "naam likho aur save karo",
        "",
    ],
)
def test_one_thing_or_not_sure(task: str) -> None:
    assert in_parts(task) == [task]
