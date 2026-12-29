"""Clicks that say what came of them, switches and lists, the mouse's other actions, and finding
the control that is meant (tools/ui/tools.py, core/hands_on.py)."""

from __future__ import annotations

import json
from typing import Any

import pytest

from jarvis.core.hands_on import InWindow, step_in_window
from jarvis.platform.uia import Control, UIAError
from jarvis.tools.base import Risk, ToolError
from jarvis.tools.ui.guard import mouse_risk
from jarvis.tools.ui.tools import (
    SeveralError,
    _quiet,
    find_setting,
    match_control,
    match_end,
)
from tests.conftest import FakeDesktop, Harness, MakeApp, reply

HOME = Control("button", "Save", 0, where="Home address")
WORK = Control("button", "Save", 1, where="Work address")
SOUNDS = Control("check box", "Sounds", state="on")
DARK = Control("check box", "Dark mode", state="off")
LARGE = Control("radio button", "Large")
LANGUAGE = Control("combo box", "Language", state="English")
FAST = {"operate": {"settle_s": 0}, "ui": {"ocr_fallback": False}}


def practice(desktop: FakeDesktop, *controls: Control) -> int:
    window = desktop.add("Practice", "Practice")
    desktop.controls[window.hwnd] = list(controls)
    desktop.foreground = window.hwnd
    return window.hwnd


async def run(make_app: MakeApp, said: str, *calls: Any) -> tuple[Harness, str]:
    """A request, and the answer to it: the tool's own words, or the model's."""
    h = make_app([*calls, reply("The model answered.")], overrides=FAST)
    return h, (await h.app.agent.run_turn(said)).text


def ran(h: Harness) -> list[tuple[str, dict[str, Any]]]:
    return [(row["tool"], json.loads(row["args_json"])) for row in h.audit()]


# Which control is meant


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        ("Save in Work address", WORK),
        ("save the work address", WORK),
        ("the home address save button", HOME),
        ("the second Save", WORK),
        ("last save", WORK),
    ],
)
def test_one_of_two_with_the_same_name(said: str, expected: Control) -> None:
    assert match_control([HOME, WORK], said, "Practice") == expected


def test_it_asks_which_of_two_with_the_same_name() -> None:
    with pytest.raises(SeveralError, match=r"2 called 'Save'.*'Save in Home address'.*Ask the"):
        match_control([HOME, WORK], "Save", "Practice")


def test_a_greyed_out_twin_is_not_meant() -> None:
    off = Control("button", "Save", 0, enabled=False, where="Home address")
    assert match_control([off, WORK], "Save", "Practice") == WORK


def test_a_whole_name_wins_over_a_place() -> None:
    save_as = Control("button", "Save as")
    twin = Control("button", "Save", 0, where="As")
    assert match_control([twin, WORK, save_as], "Save as", "Practice") == save_as


def test_where_a_control_is_adds_nothing_when_there_is_one() -> None:
    wrap, status = Control("menu item", "Word Wrap"), Control("menu item", "Status Bar")
    for said in ("Word Wrap in the Format menu", "word wrap from Format"):
        assert match_control([wrap, status], said, "Notepad") == wrap


def test_it_asks_when_none_of_two_is_where_you_said() -> None:
    with pytest.raises(SeveralError, match="2 called 'Save'"):
        match_control([HOME, WORK], "Save in Billing", "Practice")


# Check marks in menus


async def test_a_menu_item_without_a_check_mark(make_app: MakeApp, desktop: FakeDesktop) -> None:
    """It is off, or a command that is never on: what cannot be known is not said."""
    practice(desktop, Control("menu item", "Word Wrap"))
    _, said = await run(make_app, "in Practice, turn off word wrap")
    assert (said, desktop.pressed) == ("Word Wrap has no check mark, so it is off already.", [])
    _, said = await run(make_app, "in Practice, turn on word wrap")
    assert desktop.pressed == ["Word Wrap"]
    assert said == "I clicked Word Wrap, but I can't see whether it is on now."


async def test_a_menu_item_with_a_check_mark_is_on(make_app: MakeApp, desktop: FakeDesktop) -> None:
    practice(desktop, Control("menu item", "Word Wrap", state="on"))
    _, said = await run(make_app, "in Practice, turn on word wrap")
    assert (said, desktop.pressed) == ("Word Wrap is already on.", [])


@pytest.mark.parametrize(
    ("label", "quiet"),
    [("Ctrl+End", True), ("Down", True), ("Shift+Home", True), ("Ctrl+A", True),
     ("Enter", False), ("Ctrl+V", False), ("Delete", False), ("Ctrl+B", False)],
)  # fmt: skip
def test_keys_that_only_move_the_cursor_show_nothing(label: str, quiet: bool) -> None:
    assert _quiet(label) is quiet


def test_a_list_is_only_a_place_to_drop_something() -> None:
    done, item = Control("list", "Done"), Control("list item", "Milk")
    assert match_end([done, item], "the Done list", "Practice") == done
    assert match_end([done, item], "Done", "Practice") == done
    assert match_end([done, item], "Milk", "Practice") == item
    with pytest.raises(ToolError):
        match_control([done, item], "Done", "Practice")


@pytest.mark.parametrize(
    ("target", "value", "control", "wanted"),
    [
        ("dark mode", "on", DARK, "on"),
        ("sounds", "OFF", SOUNDS, "off"),
        ("language", "Telugu", LANGUAGE, "Telugu"),
        ("text size", "Large", LARGE, "selected"),
        ("", "large", LARGE, "selected"),
        ("", "Telugu language", LANGUAGE, "Telugu"),
        ("large", "on", LARGE, "selected"),
    ],
)
def test_what_is_set(target: str, value: str, control: Control, wanted: str) -> None:
    setting = find_setting([DARK, SOUNDS, LARGE, LANGUAGE, HOME], target, value, "Practice")
    assert (setting.control, setting.value) == (control, wanted)


def test_a_button_is_not_a_switch() -> None:
    with pytest.raises(ToolError, match="does not say whether Apply is on"):
        find_setting([Control("button", "Apply")], "Apply", "on", "Practice")
    with pytest.raises(ToolError, match="There is nothing called 'grid'"):
        find_setting([HOME], "grid", "on", "Practice")


# What came of a click


async def test_a_button_said_with_its_group(make_app: MakeApp, desktop: FakeDesktop) -> None:
    practice(desktop, HOME, WORK)
    h, said = await run(make_app, "click save in work address")
    assert ran(h) == [
        ("click", {"app": "Practice", "target": "Save in Work address", "how": "left"})
    ]
    assert h.channel.requests[0].summary == "Click the Save button in Work address in Practice"
    assert said == "Clicked Save."


async def test_a_click_that_changes_nothing_says_so(
    make_app: MakeApp, desktop: FakeDesktop
) -> None:
    practice(desktop, Control("button", "Refresh"))
    desktop.reacts = False
    h, said = await run(make_app, "click refresh")
    assert desktop.pressed == ["Refresh"]
    assert said == "I clicked Refresh, but I see no change in Practice."
    assert ran(h)[0][0] == "click"


async def test_a_click_on_a_switch_says_what_it_shows_now(
    make_app: MakeApp, desktop: FakeDesktop
) -> None:
    practice(desktop, SOUNDS)
    _, said = await run(make_app, "click sounds")
    assert said == "Sounds is now off."


async def test_a_tab_that_is_open_already(make_app: MakeApp, desktop: FakeDesktop) -> None:
    practice(desktop, Control("tab", "Notes", state="selected"))
    desktop.reacts = False
    _, said = await run(make_app, "click notes")
    assert said == "Notes was already selected."


async def test_a_click_into_a_box_only_puts_the_cursor_there(
    make_app: MakeApp, desktop: FakeDesktop
) -> None:
    practice(desktop, Control("field", "Street"))
    desktop.reacts = False
    _, said = await run(make_app, "click street")
    assert said == "Clicked Street."


@pytest.mark.parametrize("how", ["right", "double"])
async def test_the_other_clicks(make_app: MakeApp, desktop: FakeDesktop, how: str) -> None:
    practice(desktop, HOME, Control("list item", "Milk"))
    _, said = await run(make_app, f"{how} click milk")
    assert desktop.mouse == [(how, (50, 30))]
    assert desktop.pressed == []
    assert said == f"{how.capitalize()}-clicked Milk."


async def test_a_double_click_in_the_file_manager_asks(
    make_app: MakeApp, desktop: FakeDesktop
) -> None:
    window = desktop.add("Downloads", "explorer")
    desktop.controls[window.hwnd] = [Control("list item", "setup")]
    call = ("click", {"app": "front", "target": "setup", "how": "double"})
    desktop.foreground = window.hwnd
    h, _ = await run(make_app, "please open the setup thing by double clicking", reply("", call))
    assert h.channel.requests[0].summary == "Double-click the setup list item in file explorer"


def test_what_the_mouse_can_do_in_a_file_manager() -> None:
    assert mouse_risk("double", "Explorer") == (
        Risk.CONFIRM,
        "a double click here can start a program",
    )
    assert mouse_risk("drag", "explorer") == (Risk.CONFIRM, "a drag here moves files")
    assert mouse_risk("right", "explorer") == (Risk.SAFE, None)
    assert mouse_risk("double", "Practice") == (Risk.SAFE, None)


async def test_dragging_something_to_a_list(make_app: MakeApp, desktop: FakeDesktop) -> None:
    practice(desktop, Control("list item", "Eggs"), Control("list", "Done"))
    h, said = await run(make_app, "drag eggs to the done list")
    assert desktop.drags == [((50, 10), (50, 30))]
    assert said == "Dragged Eggs to Done."
    desktop.reacts = False
    _, said = await run(make_app, "drag eggs to the done list")
    assert said == "I dragged Eggs to Done, but I see no change in Practice."
    assert ran(h)[0][0] == "drag"


# Switches and lists


async def test_turning_on_what_is_on_leaves_it_alone(
    make_app: MakeApp, desktop: FakeDesktop
) -> None:
    practice(desktop, SOUNDS, DARK)
    _, said = await run(make_app, "in practice, turn on the sounds")
    assert desktop.pressed == []
    assert said == "Sounds is already on."
    _, said = await run(make_app, "in practice, turn on dark mode")
    assert desktop.pressed == ["Dark mode"]
    assert said == "Dark mode is now on."


async def test_a_switch_that_does_not_move_is_an_error(
    make_app: MakeApp, desktop: FakeDesktop
) -> None:
    practice(desktop, DARK)
    desktop.reacts = False
    h, said = await run(make_app, "turn on dark mode in practice")
    assert said == "I tried to set Dark mode to on in Practice, but it is still off."
    assert h.audit()[0]["ok"] == 0


async def test_choosing_from_a_list(make_app: MakeApp, desktop: FakeDesktop) -> None:
    hwnd = practice(desktop, LANGUAGE)
    desktop.offers["Language"] = ["English", "Hindi", "Telugu"]
    _, said = await run(make_app, "in practice, set the language to telugu")
    assert desktop.controls[hwnd][0].state == "Telugu"
    assert said == "Chose Telugu for Language."
    _, said = await run(make_app, "in practice, set the language to french")
    assert "does not offer 'french'. It offers: English, Hindi, Telugu" in said


async def test_a_slider_takes_a_number(make_app: MakeApp, desktop: FakeDesktop) -> None:
    hwnd = practice(desktop, Control("slider", "Brush size", state="5"))
    await run(make_app, "in practice, set the brush size to 12")
    assert desktop.controls[hwnd][0].state == "12"


async def test_a_box_gets_a_new_value_in_place_of_the_old_one(
    make_app: MakeApp, desktop: FakeDesktop
) -> None:
    practice(desktop, Control("field", "Width"), Control("field", "Height"))
    desktop.app_text = "800"
    _, said = await run(make_app, "in practice, set the width to 800")
    assert desktop.typed == ["800"]
    assert len(desktop.keys) == 1  # Ctrl+A first
    assert said == "Width is now 800."
    desktop.app_text = "1152"
    _, said = await run(make_app, "in practice, set the width to 800")
    assert said == "I wrote 800 into Width in Practice, but it shows something else."


@pytest.mark.parametrize("had", ["one line\nand another", "a long letter " * 20])
async def test_a_longer_text_is_never_replaced(
    make_app: MakeApp, desktop: FakeDesktop, had: str
) -> None:
    """The page of an old Notepad is a "field" for Windows, like a box in a form."""
    practice(desktop, Control("field", "Text editor"))
    desktop.app_text = had
    _, said = await run(make_app, "in practice, set the text editor to hello")
    assert (desktop.typed, desktop.keys) == ([], [])
    assert said == "Text editor holds a longer text, so I did not replace it."


async def test_a_box_that_cannot_be_read_is_not_called_done(
    make_app: MakeApp, desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch
) -> None:
    def silent(hwnd: int) -> str:
        raise UIAError("no text")

    monkeypatch.setattr("jarvis.platform.uia.focused_text", silent)
    practice(desktop, Control("field", "Width"))
    _, said = await run(make_app, "in practice, set the width to 800")
    assert said == "I typed 800 into Width. Have a look, I can't read that box."
    desktop.reacts = False
    _, said = await run(make_app, "in practice, set the width to 900")
    assert said == "I typed 900 into Width, but I see no change there."


async def test_a_line_break_in_a_value_never_presses_enter(
    make_app: MakeApp, desktop: FakeDesktop
) -> None:
    practice(desktop, Control("field", "Name"))
    desktop.app_text = "Asha Rao"
    call = ("set_control", {"app": "practice", "target": "Name", "value": "Asha\nRao\n"})
    h = make_app([reply("", call), reply("Done.")])
    await h.app.agent.run_turn("fill my name into that window for me, would you")
    assert desktop.typed == ["Asha Rao"]


async def test_a_password_is_never_set(make_app: MakeApp, desktop: FakeDesktop) -> None:
    practice(desktop, Control("field", "Password", password=True))
    h, _ = await run(make_app, "in practice, set the password to hunter2")
    assert desktop.typed == []
    assert h.audit()[0]["decision"] == "blocked"


async def test_what_is_not_in_the_window_is_work_for_the_task_runner(
    make_app: MakeApp, desktop: FakeDesktop
) -> None:
    practice(desktop, HOME)
    h, _ = await run(make_app, "in practice, turn on the grid", reply('{"steps": []}'))
    assert ran(h)[-1] == (
        "operate_app",
        {"app": "Practice", "task": "in practice, turn on the grid"},
    )


async def test_names_on_the_screen_stay_away_from_a_cloud_model(
    make_app: MakeApp, desktop: FakeDesktop
) -> None:
    practice(desktop, Control("button", "Asha Rao"))
    h = make_app([reply("The model answered.")], overrides=FAST)
    result = await h.app.agent.run_turn("click print")
    (outcome,) = result.outcomes
    assert "Asha Rao" in (outcome.result.error or "")
    assert outcome.flags.private


# What people say


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        (
            "tick the newsletter box",
            InWindow("set_control", {"target": "newsletter", "value": "on"}),
        ),
        ("untick newsletter", InWindow("set_control", {"target": "newsletter", "value": "off"})),
        (
            "turn off the email alerts on this page",
            InWindow("set_control", {"target": "email alerts", "value": "off"}),
        ),
        (
            "in Practice, turn the sounds off",
            InWindow("set_control", {"target": "sounds", "value": "off"}, "Practice"),
        ),
        (
            "on this page, choose Express delivery",
            InWindow("set_control", {"target": "", "value": "Express delivery"}),
        ),
        (
            "in Practice, choose Large as the text size",
            InWindow("set_control", {"target": "text size", "value": "Large"}, "Practice"),
        ),
        (
            "on this page, open the shipping details",
            InWindow("click", {"target": "shipping details"}),
        ),
        (
            "in Practice, go to the Notes tab",
            InWindow("click", {"target": "Notes"}, "Practice"),
        ),
        (
            "add the blue mug to the basket",
            InWindow("click", {"target": "add blue mug to basket"}),
        ),
        ("in Practice, press Refresh", InWindow("click", {"target": "Refresh"}, "Practice")),
        (
            "put the calculator in scientific mode",
            InWindow("press_keys", {"keys": "alt+2"}, "calculator"),
        ),
        (
            "in Calculator, switch to programmer",
            InWindow("press_keys", {"keys": "alt+4"}, "calculator"),
        ),
        ("press enter in Practice", InWindow("press_keys", {"keys": "enter"}, "Practice")),
        (
            "add the red mug and the green mug to the basket",
            InWindow("operate_app", {"task": "add the red mug and the green mug to the basket"}),
        ),
        ("right click on the desktop", InWindow("click", {"target": "desktop", "how": "right"})),
        ("double-click the report", InWindow("click", {"target": "report", "how": "double"})),
        ("drag Milk onto Done", InWindow("drag", {"source": "Milk", "target": "Done"})),
        (
            "fill in the form on this page: my name is Asha",
            InWindow("operate_app", {"task": "fill in the form on this page: my name is Asha"}),
        ),
        (
            "on this page, choose Express and press Order",
            InWindow("operate_app", {"task": "on this page, choose Express and press Order"}),
        ),
    ],
)
def test_one_step_as_people_say_it(said: str, expected: InWindow) -> None:
    assert step_in_window(said, page=True) == expected


@pytest.mark.parametrize(
    "said",
    [
        "turn on bluetooth",
        "check the weather",
        "enable dark mode",
        "set the volume to 50",
        "choose a good restaurant",
        "open the report",
        "drag this file into the folder",
        "what does it say on this page",
        "in Practice, choose Small and press Apply",
        "in Practice, set the zoom to 150% in the View menu",
        "fill in the form at example.com",
        "summarize this page",
    ],
)
def test_what_is_no_step_in_the_window(said: str) -> None:
    assert step_in_window(said, page=True) is None


def test_a_basket_needs_a_page() -> None:
    assert step_in_window("add milk to the basket", page=False) is None
