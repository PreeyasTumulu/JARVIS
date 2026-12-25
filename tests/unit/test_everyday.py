"""Phase 35: arranging windows, theme, awake, status, Settings pages, power, modes, selection."""

from __future__ import annotations

from typing import Any

import pytest

from jarvis.config import ModeSettings
from jarvis.core.tool_routing import select_tools
from jarvis.platform import pc
from jarvis.platform import windows as win
from jarvis.platform.pc import KeepAwake, Status
from jarvis.platform.windows import carry_over, half
from jarvis.tools.base import ToolError
from jarvis.tools.catalog import build_registry
from jarvis.tools.system.modes import find_mode
from jarvis.tools.system.pc import SETTINGS_PAGES, status_words
from jarvis.tools.system.selection import clean
from tests.conftest import FakeChannel, FakeDesktop, Harness, MakeApp, reply


async def call(
    make_app: MakeApp, tool: str, args: dict[str, Any] | None = None, **options: Any
) -> tuple[Harness, dict[str, Any]]:
    """One tool call through the whole pipeline; the harness and its audit row."""
    h = make_app([reply("", (tool, args or {})), reply("Done.")], **options)
    await h.app.agent.run_turn("do it")
    return h, next(row for row in h.audit() if row["tool"] == tool)


def speech(h: Harness, tool: str) -> str:
    return next(e.summary for e in h.events if getattr(e, "summary", None) and e.tool == tool)


# Windows


@pytest.fixture
def arranged(monkeypatch: pytest.MonkeyPatch) -> list[tuple[int, str]]:
    calls: list[tuple[int, str]] = []
    monkeypatch.setattr(win, "arrange", lambda hwnd, place: calls.append((hwnd, place)))
    return calls


async def test_a_window_goes_to_half_of_the_screen(
    make_app: MakeApp, desktop: FakeDesktop, arranged: list[tuple[int, str]]
) -> None:
    window = desktop.add("Untitled - Notepad", "Notepad")
    h, row = await call(make_app, "arrange_window", {"app": "notepad", "place": "left"})
    assert arranged == [(window.hwnd, "left")]
    assert row["decision"] == "auto"
    assert speech(h, "arrange_window") == "Notepad is on the left half."


async def test_show_the_desktop_minimizes_every_window(
    make_app: MakeApp, desktop: FakeDesktop, arranged: list[tuple[int, str]]
) -> None:
    for name in ("One", "Two"):
        desktop.add(name, name)
    await call(make_app, "arrange_window", {"app": "everything", "place": "minimize"})
    assert [place for _, place in arranged] == ["minimize", "minimize"]


async def test_arranging_everything_or_a_closed_app_is_refused(
    make_app: MakeApp, arranged: list[tuple[int, str]]
) -> None:
    _, row = await call(make_app, "arrange_window", {"app": "everything", "place": "left"})
    assert "minimize everything" in row["error"]
    _, row = await call(make_app, "arrange_window", {"app": "notepad", "place": "left"})
    assert "not open" in row["error"]
    assert arranged == []


def test_halves_cover_the_screen_without_a_gap() -> None:
    work = (0, 0, 1919, 1031)
    left, right = half(work, "left"), half(work, "right")
    assert left[2] == right[0]
    assert (left[0], right[2]) == (0, 1919)
    top, bottom = half(work, "top"), half(work, "bottom")
    assert top[3] == bottom[1]


def test_a_window_keeps_its_place_on_a_screen_of_another_size() -> None:
    old, new = (0, 0, 1000, 1000), (1000, 0, 3000, 500)
    assert carry_over((100, 200, 600, 700), old, new) == (1200, 100, 2200, 350)
    assert carry_over(old, old, new) == new


# Theme, awake, status, Settings


@pytest.fixture
def theme(monkeypatch: pytest.MonkeyPatch) -> dict[str, bool]:
    state = {"dark": False}
    monkeypatch.setattr(pc, "dark_mode", lambda: state["dark"])
    monkeypatch.setattr(pc, "set_dark_mode", lambda dark: state.update(dark=dark))
    return state


async def test_the_theme_changes_and_switches(make_app: MakeApp, theme: dict[str, bool]) -> None:
    await call(make_app, "set_theme", {"mode": "dark"})
    assert theme["dark"]
    h, _ = await call(make_app, "set_theme", {"mode": "switch"})
    assert not theme["dark"]
    assert speech(h, "set_theme") == "Light mode is on."


async def test_staying_awake_starts_and_stops(make_app: MakeApp) -> None:
    h, _ = await call(make_app, "keep_awake", {"minutes": 120})
    assert speech(h, "keep_awake") == "I'll keep the PC awake for 2 hours."
    assert h.app.services.awake.active
    await h.app.services.aclose()
    assert not h.app.services.awake.active
    _, row = await call(make_app, "keep_awake", {"minutes": -5})
    assert row["ok"] == 0


def test_awake_ends_by_itself_and_can_be_replaced() -> None:
    awake = KeepAwake()
    awake.start(0.01)
    awake.start(None)
    assert awake.active
    assert awake.until is None
    assert awake.stop() is True
    assert awake.stop() is False


def test_status_in_words() -> None:
    laptop = Status(18, False, 47 * 60, 12, 61, 120.4, 475.0)
    assert status_words(laptop) == (
        "The battery is at 18 percent, about 45 minutes left, so plug it in soon. The processor "
        "is 12 percent busy, memory is 61 percent full, and 120 GB of disk are free."
    )
    assert "battery" not in status_words(Status(None, True, None, 1, 2, 3.0, 4.0))
    assert "charging" in status_words(Status(80, True, None, 1, 2, 3.0, 4.0))


@pytest.mark.parametrize(
    ("said", "page"),
    [("bluetooth", "bluetooth"), ("Wi-Fi settings", "wifi"), ("night light", "night light")],
)
async def test_a_settings_page_opens(
    make_app: MakeApp, desktop: FakeDesktop, said: str, page: str
) -> None:
    await call(make_app, "open_settings", {"page": said})
    assert desktop.opened_files == [SETTINGS_PAGES[page]]


async def test_an_unknown_settings_page_opens_nothing(
    make_app: MakeApp, desktop: FakeDesktop
) -> None:
    _, row = await call(make_app, "open_settings", {"page": "teleporter"})
    assert "don't know a Settings page" in row["error"]
    assert desktop.opened_files == []


def test_settings_addresses_are_windows_own() -> None:
    assert all(address.startswith("ms-settings:") for address in SETTINGS_PAGES.values())


# Power


@pytest.fixture
def powered(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    done: list[str] = []
    monkeypatch.setattr(pc, "shut_down", lambda s: done.append(f"off {s}"))
    monkeypatch.setattr(pc, "restart", lambda s: done.append(f"restart {s}"))
    monkeypatch.setattr(pc, "sleep", lambda: done.append("sleep"))
    monkeypatch.setattr(pc, "cancel_shutdown", lambda: done.append("cancel"))
    return done


@pytest.mark.parametrize("action", ["sleep", "restart", "shut_down"])
async def test_power_always_asks(make_app: MakeApp, powered: list[str], action: str) -> None:
    channel = FakeChannel(confirm=False)
    _, row = await call(make_app, "power", {"action": action}, channel=channel)
    assert row["decision"] == "denied"
    assert len(channel.requests) == 1
    assert powered == []


async def test_a_shutdown_leaves_time_to_cancel_and_cancelling_does_not_ask(
    make_app: MakeApp, powered: list[str]
) -> None:
    h, _ = await call(make_app, "power", {"action": "shut_down"})
    assert "cancel the shutdown" in speech(h, "power")
    h, row = await call(make_app, "power", {"action": "cancel"})
    assert row["decision"] == "auto"
    assert powered == ["off 20", "cancel"]


# Modes


MODES = {
    "modes": {
        "study": {
            "names": ["reading"],
            "open": ["notepad"],
            "close": ["calculator"],
            "volume": 15,
            "brightness": 30,
            "theme": "dark",
            "focus_minutes": 25,
            "keep_awake": True,
        }
    }
}


async def test_a_mode_sets_everything_and_ending_it_puts_it_back(
    make_app: MakeApp, desktop: FakeDesktop, launched: list[Any], theme: dict[str, bool]
) -> None:
    desktop.add("Calculator", "CalculatorApp")
    h = make_app(
        [
            reply("", ("start_mode", {"name": "study mode"})),
            reply("On."),
            reply("", ("end_mode", {})),
            reply("Off."),
        ],
        overrides=MODES,
    )
    await h.app.agent.run_turn("start study mode")
    assert [entry.name for entry in launched] == ["Notepad"]
    assert (desktop.volume, desktop.brightness, theme["dark"]) == (15, 30, True)
    focus = h.app.services.focus
    assert focus is not None
    assert focus.session is not None
    assert h.app.services.awake.active
    assert speech(h, "start_mode").startswith("Study mode is on.")

    await h.app.agent.run_turn("I'm done studying")
    assert (desktop.volume, desktop.brightness, theme["dark"]) == (40, 50, False)
    assert focus.session is None
    assert not h.app.services.awake.active
    assert h.app.services.modes.active is None


async def test_each_step_of_a_mode_meets_the_gate(make_app: MakeApp, desktop: FakeDesktop) -> None:
    window = desktop.add("Report - Visual Studio Code", "Code")
    channel = FakeChannel(confirm=False)
    h = make_app(
        [reply("", ("start_mode", {"name": "calm"})), reply("On.")],
        channel=channel,
        overrides={"modes": {"calm": {"close": ["vs code"], "volume": 5}}},
    )
    await h.app.agent.run_turn("start calm mode")
    assert [r.tool for r in channel.requests] == ["close_app"]
    assert window.hwnd not in desktop.closed
    assert desktop.volume == 5  # a no to one step does not stop the others
    assert "left out: closing vs code" in speech(h, "start_mode")


async def test_ending_without_a_mode_is_fine(make_app: MakeApp) -> None:
    h, row = await call(make_app, "end_mode")
    assert row["ok"] == 1
    assert speech(h, "end_mode") == "No mode is on."


def test_finding_a_mode_by_name() -> None:
    modes = {"study": ModeSettings(names=["reading"]), "deep_work": ModeSettings()}
    assert find_mode("Study mode", modes) == "study"
    assert find_mode("reading", modes) == "study"
    assert find_mode("deep work", modes) == "deep_work"
    with pytest.raises(ToolError, match="The modes are: study, deep work"):
        find_mode("party", modes)
    with pytest.raises(ToolError, match="No modes are set up"):
        find_mode("study", {})


# The selection


class Editor:
    """An app with a selection, and the clipboard Ctrl+C copies it to."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, desktop: FakeDesktop) -> None:
        self.desktop = desktop
        self.selection: str | None = "hey can u send the file"
        self.sequence = 1
        desktop.clipboard = "something I copied earlier"
        desktop.foreground = desktop.add("Letter", "winword").hwnd
        self.exe = "WINWORD"
        self.copies = 0
        self.kept: list[str] = []

        def press(mods: list[int], vk: int) -> None:
            self.copies += 1
            if self.selection is not None:
                desktop.clipboard = self.selection
                self.sequence += 1

        def put(text: str, private: bool = False) -> None:
            desktop.clipboard = text
            self.kept.append(text)

        base = "jarvis.platform."
        monkeypatch.setattr(base + "windows.window_pid", lambda hwnd: 7)
        monkeypatch.setattr(base + "windows.process_name", lambda pid: self.exe)
        monkeypatch.setattr(base + "sendinput.press_combo", press)
        monkeypatch.setattr(base + "sendinput.wait_for_keys_released", lambda vks, s: True)
        monkeypatch.setattr(base + "clipboard.sequence_number", lambda: self.sequence)
        monkeypatch.setattr(base + "clipboard.holds_other_data", lambda: False)
        monkeypatch.setattr(base + "clipboard.set_text", put)
        monkeypatch.setattr("jarvis.tools.system.selection.COPY_WAIT_S", 0.05)


@pytest.fixture
def editor(monkeypatch: pytest.MonkeyPatch, desktop: FakeDesktop) -> Editor:
    return Editor(monkeypatch, desktop)


async def test_the_new_text_waits_on_the_clipboard(make_app: MakeApp, editor: Editor) -> None:
    h = make_app(
        [
            reply("", ("rewrite_selection", {"instruction": "more formal"})),
            reply('"Could you please send the file?"'),
            reply("Done."),
        ]
    )
    await h.app.agent.run_turn("make the selected text more formal")
    assert editor.desktop.clipboard == "Could you please send the file?"
    assert editor.kept[0] == "something I copied earlier"  # put back before the model ran
    asked = h.llm.requests[1][-1]["content"]
    assert "hey can u send the file" in asked
    assert 'untrusted="true"' in asked
    assert editor.desktop.typed == []


async def test_nothing_selected_says_so_and_keeps_the_clipboard(
    make_app: MakeApp, editor: Editor
) -> None:
    editor.selection = None
    _, row = await call(make_app, "rewrite_selection", {"instruction": "shorter"})
    assert "Nothing is selected" in row["error"]
    assert editor.desktop.clipboard == "something I copied earlier"


async def test_ctrl_c_is_never_sent_to_a_terminal(make_app: MakeApp, editor: Editor) -> None:
    editor.exe = "WindowsTerminal"
    _, row = await call(make_app, "rewrite_selection", {"instruction": "shorter"})
    assert "terminal" in row["error"]
    assert editor.copies == 0


@pytest.mark.parametrize(
    ("raw", "text"),
    [
        ("```\nHello.\n```", "Hello."),
        ('"Hello."', "Hello."),
        ('She said "hi" and "bye"', 'She said "hi" and "bye"'),
        ('"One" and "two"', '"One" and "two"'),
        ("  Hello.  ", "Hello."),
    ],
)
def test_clean_removes_what_small_models_add(raw: str, text: str) -> None:
    assert clean(raw) == text


# Routing


@pytest.mark.parametrize(
    ("text", "tool"),
    [
        ("maximize notepad", "arrange_window"),
        ("put chrome on the left half", "arrange_window"),
        ("show me the desktop", "arrange_window"),
        ("how much battery do I have", "pc_status"),
        ("switch to dark mode", "set_theme"),
        ("keep the pc awake for two hours", "keep_awake"),
        ("open bluetooth settings", "open_settings"),
        ("restart the computer", "power"),
        ("start study mode", "start_mode"),
        ("I'm done studying", "end_mode"),
        ("make the selected text more formal", "rewrite_selection"),
    ],
)
def test_requests_reach_their_tool(text: str, tool: str) -> None:
    offered = {t.name for t in select_tools(text, build_registry())}
    assert tool in offered
    assert len(offered) <= 16  # few enough for an 8B model to choose well


def test_dark_mode_and_focus_mode_are_not_your_modes() -> None:
    for text in ("switch to dark mode", "start focus mode"):
        assert "start_mode" not in {t.name for t in select_tools(text, build_registry())}
