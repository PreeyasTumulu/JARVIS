"""Whether anything happened: the look at a window before and after a step (tools/ui/seen.py)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from jarvis.platform.uia import Control, UIAError, WindowContent
from jarvis.platform.windows import WindowInfo
from jarvis.tools.base import ToolContext
from jarvis.tools.ui import seen
from tests.conftest import MakeApp

# The real ones: every other test gets the fake desktop's (tests/conftest.py).
real_look, real_changed = seen.look, seen.changed

WINDOW = WindowInfo(7, "Untitled - Paint", 1, "mspaint", "Window")
AREA = (0, 0, 400, 300)
BUTTON = Control("button", "Apply")


class Screen:
    """One window as Windows would show it."""

    def __init__(self) -> None:
        self.windows = [WINDOW]
        self.front = 7
        self.open = True
        self.dialog: WindowInfo | None = None
        self.opener = 0
        self.text_behind = ["The cat sat."]
        self.area = AREA
        self.pixels = bytearray(400 * 300 * 4)
        self.controls = [BUTTON]
        self.lines = ["Ready"]
        self.readable = True
        self.capture = True

    def grab(self, area: Any) -> tuple[bytes, int, int, int, int]:
        if not self.capture:
            raise OSError("no screen")
        return bytes(self.pixels), 400, 300, 0, 0

    def read(self, hwnd: int, limit: int) -> tuple[WindowContent, bool]:
        if not self.readable:
            raise UIAError("no answer")
        if hwnd == self.opener:
            return WindowContent(list(self.text_behind), []), False
        return WindowContent(list(self.lines), list(self.controls)), False

    def title(self, hwnd: int) -> str:
        return next((w.title for w in self.windows if w.hwnd == hwnd), "")

    def paint(self, left: int, top: int, right: int, bottom: int) -> None:
        for y in range(top, bottom):
            start = (y * 400 + left) * 4
            self.pixels[start : start + (right - left) * 4] = b"\xff" * ((right - left) * 4)


@pytest.fixture
def tool_ctx(make_app: MakeApp) -> ToolContext:
    h = make_app([])
    return ToolContext(h.app.settings, h.channel, h.app.services, "s", "t")


@pytest.fixture
def screen(monkeypatch: pytest.MonkeyPatch) -> Screen:
    fake = Screen()

    async def inline(fn: Callable[..., Any], *args: Any) -> Any:
        return fn(*args)

    monkeypatch.setattr("jarvis.platform.windows.window_title", fake.title)
    monkeypatch.setattr(
        "jarvis.platform.windows.opener", lambda hwnd: fake.opener if hwnd == WINDOW.hwnd else 0
    )
    monkeypatch.setattr("jarvis.platform.windows.foreground_window", lambda: fake.front)
    monkeypatch.setattr("jarvis.platform.windows.is_open", lambda hwnd: fake.open)
    monkeypatch.setattr("jarvis.platform.windows.with_dialog", lambda window: fake.dialog or window)
    monkeypatch.setattr("jarvis.platform.ocr.window_rect", lambda hwnd: fake.area)
    monkeypatch.setattr("jarvis.platform.ocr.grab", fake.grab)
    monkeypatch.setattr("jarvis.platform.uia.read_window", fake.read)
    monkeypatch.setattr("jarvis.tools.ui.seen.run_com", inline)
    monkeypatch.setattr("jarvis.tools.ui.seen.look", real_look)
    return fake


async def happened(
    ctx: ToolContext, screen: Screen, does: Callable[[], Any], own: Any = None
) -> bool:
    before = await real_look(ctx, WINDOW)
    does()
    return await real_changed(ctx, before, own=own)


async def test_a_window_that_stays_the_same(tool_ctx: ToolContext, screen: Screen) -> None:
    assert not await happened(tool_ctx, screen, lambda: None)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("open", False),
        ("front", 8),
        ("dialog", WindowInfo(9, "Save as", 1, "mspaint", "#32770")),
        ("windows", [WindowInfo(7, "Cat.png - Paint", 1, "mspaint", "Window")]),
        ("area", (0, 0, 500, 300)),
        ("lines", ["Saved"]),
        ("controls", [BUTTON, Control("button", "Undo")]),
        ("controls", [Control("button", "Apply", enabled=False)]),
        ("controls", [Control("button", "Apply", state="on")]),
    ],
)
async def test_what_counts_as_a_change(
    tool_ctx: ToolContext, screen: Screen, name: str, value: Any
) -> None:
    assert await happened(tool_ctx, screen, lambda: setattr(screen, name, value))


async def test_a_line_on_a_canvas_is_seen_in_the_picture(
    tool_ctx: ToolContext, screen: Screen
) -> None:
    assert await happened(tool_ctx, screen, lambda: screen.paint(50, 50, 200, 90))


async def test_a_blinking_cursor_is_not_a_change(tool_ctx: ToolContext, screen: Screen) -> None:
    assert not await happened(tool_ctx, screen, lambda: screen.paint(100, 100, 102, 120))


async def test_a_button_that_looks_pressed_is_not_a_change(
    tool_ctx: ToolContext, screen: Screen
) -> None:
    def press() -> None:
        screen.paint(20, 20, 140, 60)

    assert not await happened(tool_ctx, screen, press, own=(20, 20, 140, 60))
    screen.pixels = bytearray(400 * 300 * 4)
    assert await happened(tool_ctx, screen, press, own=(200, 200, 300, 240))


async def test_a_window_that_cannot_be_captured_is_judged_by_its_controls(
    tool_ctx: ToolContext, screen: Screen
) -> None:
    screen.capture = False
    assert not await happened(tool_ctx, screen, lambda: screen.paint(50, 50, 200, 90))
    assert await happened(tool_ctx, screen, lambda: setattr(screen, "lines", ["Saved"]))


async def test_a_window_that_cannot_be_read_is_judged_by_its_picture(
    tool_ctx: ToolContext, screen: Screen
) -> None:
    screen.readable = False
    assert not await happened(tool_ctx, screen, lambda: None)
    assert await happened(tool_ctx, screen, lambda: screen.paint(50, 50, 80, 90))


async def test_a_window_that_stops_answering_did_not_change_for_that(
    tool_ctx: ToolContext, screen: Screen
) -> None:
    assert not await happened(tool_ctx, screen, lambda: setattr(screen, "readable", False))


async def test_replace_all_works_behind_its_dialog(tool_ctx: ToolContext, screen: Screen) -> None:
    """The dialog stays as it was, and the words in the window behind it are others. Jarvis said
    that nothing had changed, and the model tried something else."""
    screen.opener = 5
    assert not await happened(tool_ctx, screen, lambda: None)
    assert await happened(
        tool_ctx, screen, lambda: setattr(screen, "text_behind", ["The dog sat."])
    )
