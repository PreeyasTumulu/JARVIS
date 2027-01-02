"""Shared fakes and fixtures. Tests never call Ollama, launch apps, speak, or hit the network."""

from __future__ import annotations

import asyncio
import ipaddress
import itertools
import json
import re
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from pathlib import Path
from typing import Any

import httpx
import pytest

from jarvis.adapters.http import ApiClient, ProviderError
from jarvis.app import App, build_app
from jarvis.config import Settings, load_settings
from jarvis.core.channel import ConfirmationRequest
from jarvis.llm.router import Router
from jarvis.llm.types import LLMReply, ToolCall
from jarvis.platform import known_folders, web_page
from jarvis.platform.media import MediaState
from jarvis.platform.notifications import NotificationAccessError, RawNotification
from jarvis.platform.radios import RadioError
from jarvis.platform.uia import Control, UIAError, WindowContent
from jarvis.platform.web_page import Link, Part, Player, Tab
from jarvis.platform.windows import WindowInfo
from jarvis.services import Services
from jarvis.storage.db import Database
from jarvis.tools.apps.index import AppEntry, AppIndex
from jarvis.tools.browser.session import PageElement, PageSnapshot
from jarvis.tools.calendar.feed import Calendar
from jarvis.tools.data.hub import DataHub
from jarvis.tools.data.market import Listing, Price
from jarvis.tools.dev.claude_code import ClaudeRuns
from jarvis.tools.files.guard import FileGuard
from jarvis.tools.files.index import FileIndex
from jarvis.tools.mail.mailbox import Mailbox, MailError, MailHeader, MailMessage, preview
from jarvis.tools.mcp.hub import McpHub
from jarvis.tools.memory import MemoryStore
from jarvis.tools.messaging.contacts import ContactBook
from jarvis.tools.messaging.names import NameBook
from jarvis.tools.messaging.whatsapp import SendStatus, Sent
from jarvis.tools.notifications.store import Notifications
from jarvis.tools.registry import Registry
from jarvis.tools.system.reminders import Reminders
from jarvis.tools.ui.seen import Look
from jarvis.tools.web.search import SearchHit

REPO = Path(__file__).resolve().parents[1]
_ids = itertools.count(1)


class Hang:
    """A scripted LLM step that never returns (until cancelled)."""


def reply(text: str = "", *calls: tuple[str, dict[str, Any] | str]) -> LLMReply:
    tool_calls = [
        ToolCall(
            id=f"call_{next(_ids)}",
            name=name,
            arguments=args if isinstance(args, str) else json.dumps(args),
        )
        for name, args in calls
    ]
    return LLMReply(text=text, model="fake-model", latency_ms=1, tool_calls=tool_calls)


class FakeLLM:
    def __init__(self, script: Sequence[LLMReply | BaseException | Hang]) -> None:
        self._script = list(script)
        self.requests: list[list[dict[str, Any]]] = []
        self.tools_seen: list[list[dict[str, Any]] | None] = []

    @property
    def model(self) -> str:
        return "fake-model"

    async def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        *,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> LLMReply:
        self.requests.append([dict(m) for m in messages])
        self.tools_seen.append(tools)
        step = self._script.pop(0) if self._script else reply("Done.")
        if isinstance(step, Hang):
            await asyncio.sleep(3600)
        if isinstance(step, BaseException):
            raise step
        assert isinstance(step, LLMReply)
        return step

    async def check(self) -> str | None:
        return None

    async def aclose(self) -> None:
        return None


class FakeChannel:
    name = "test"

    def __init__(self, confirm: bool | None = True, answers: Sequence[str] = ()) -> None:
        self._confirm = confirm  # None means never answer
        self._answers = list(answers)
        self.requests: list[ConfirmationRequest] = []
        self.questions: list[tuple[str, Sequence[str] | None]] = []

    async def confirm(self, request: ConfirmationRequest) -> bool:
        self.requests.append(request)
        if self._confirm is None:
            await asyncio.Event().wait()
        return bool(self._confirm)

    async def ask(self, question: str, options: Sequence[str] | None = None) -> str:
        self.questions.append((question, options))
        return self._answers.pop(0) if self._answers else ""


class FakeTTS:
    def __init__(self) -> None:
        self.spoken: list[str] = []

    async def speak(self, text: str) -> None:
        self.spoken.append(text)

    async def stop(self) -> None:
        return None


class FakeSearch:
    def __init__(self, hits: list[SearchHit] | None = None) -> None:
        self.hits = hits if hits is not None else [SearchHit("Python", "https://python.org", "x")]
        self.queries: list[str] = []

    async def search(self, query: str, max_results: int) -> list[SearchHit]:
        self.queries.append(query)
        return self.hits[:max_results]


class FakeWeb:
    """Canned HTTP answers by URL prefix. Anything else fails the way a dead network does."""

    def __init__(self) -> None:
        self.routes: dict[str, Callable[[httpx.Request], httpx.Response]] = {}
        self.requests: list[httpx.Request] = []
        self.dns: dict[str, list[str]] = {"localhost": ["127.0.0.1"]}

    def route(
        self,
        prefix: str,
        json: Any = None,
        *,
        status: int = 200,
        content: bytes | str | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        """Answer requests whose host and path start with `prefix`, e.g. "api.example.com/v1"."""

        def answer(request: httpx.Request) -> httpx.Response:
            if json is not None:
                return httpx.Response(status, json=json, headers=headers)
            return httpx.Response(status, content=content or b"", headers=headers)

        self.routes[prefix] = answer

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        target = f"{request.url.host}{request.url.path}"
        for prefix, answer in self.routes.items():
            if target.startswith(prefix):
                return answer(request)
        raise httpx.ConnectError("no network in tests", request=request)

    def hits(self, prefix: str) -> int:
        return sum(f"{r.url.host}{r.url.path}".startswith(prefix) for r in self.requests)

    async def addresses(self, host: str, port: int) -> list[str]:
        try:
            return [str(ipaddress.ip_address(host))]  # an address resolves to itself
        except ValueError:
            return self.dns.get(host, ["93.184.216.34"])


class FakeYahoo:
    """Stands in for yfinance: symbol search and quotes from dictionaries."""

    name = "yfinance"

    def __init__(self) -> None:
        self.listings: dict[str, list[Listing]] = {}
        self.prices: dict[str, Price] = {}
        self.offline = False
        self.broken = False  # fails with an error that does not say whether the network is down
        self.searches: list[str] = []
        self.quotes: list[str] = []

    def supports(self, symbol: str) -> bool:
        return True

    async def price(self, api: ApiClient, symbol: str) -> Price:
        async def request() -> Price:
            self.quotes.append(symbol)
            if self.offline:
                raise ProviderError(self.name, "could not connect", offline=True)
            if self.broken:
                raise ProviderError(self.name, "failed (KeyError)")
            if symbol not in self.prices:
                raise ProviderError(self.name, f"no price for {symbol}", miss=True)
            return self.prices[symbol]

        return await api.call(self.name, request)

    async def search(self, api: ApiClient, query: str) -> list[Listing]:
        async def request() -> list[Listing]:
            self.searches.append(query)
            if self.offline:
                raise ProviderError(self.name, "could not connect", offline=True)
            return self.listings.get(query.casefold(), [])

        return await api.call(self.name, request)


def web_app(name: str) -> AppEntry:
    """A site that Chrome installed as an app, as it stands in the Start menu."""
    target = f"Chrome._crx_{name.replace(' ', '').casefold()}"
    return AppEntry(name=name, target=target, kind="appsfolder", exe="chrome_proxy")


def fake_apps(
    *names: str | AppEntry,
    aliases: dict[str, str] | None = None,
    process_names: dict[str, str] | None = None,
    sounds_like: dict[str, str] | None = None,
) -> AppIndex:
    entries = [
        n if isinstance(n, AppEntry) else AppEntry(name=n, target=f"App.{n}", kind="appsfolder")
        for n in names
    ]
    return AppIndex(
        sources=[lambda: entries],
        aliases=aliases or {},
        process_names=process_names or {},
        sounds_like=sounds_like or {},
        threshold=75,
    )


DEFAULT_APPS = ("Notepad", "Visual Studio Code", "Spotify", "Calculator")


def base_overrides(data_dir: Path) -> dict[str, Any]:
    """What tests change in the shipped config."""
    return {
        "data_dir": str(data_dir),
        # The briefing offer depends on the hour; tests that want it turn it on.
        "briefing": {"offer": False},
        "news": {"folder": str(data_dir / "news")},  # never the news in your Documents
        # Spotify is the app that asks first in many tests, whatever the shipped list says.
        "safety": {"app_allowlist": ["Notepad", "Calculator", "Visual Studio Code", "Brave"]},
    }


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return load_settings(
        REPO / "config",
        include_local=False,
        env_file=tmp_path / "missing.env",
        # The briefing offer depends on the hour; tests that want it turn it on.
        overrides=base_overrides(tmp_path),
    )


def noted(where: list[Any], what: object) -> bool:
    """For a function that says whether it worked."""
    where.append(what)
    return True


class FakeDesktop:
    """Stands in for windows, files, the browser, VS Code, and system controls in every test."""

    def __init__(self) -> None:
        self.windows: list[WindowInfo] = []
        self.dialogs: dict[int, WindowInfo] = {}  # the dialog a window has open
        self.focused: list[int] = []
        self.closed: list[int] = []
        self.opened_files: list[str] = []
        self.urls: list[str] = []
        self.spawned: list[list[str]] = []
        self.volume = 40
        self.muted = False
        self.brightness: int | None = 50  # None: no built-in screen
        self.locked = 0
        self.screenshots: list[Path] = []
        self.clipboard: str | None = None
        # UI automation: per window, its controls and text; what was typed, pressed, clicked.
        self.foreground = 0
        self.refuse_focus = False
        self.elevated: set[int] = set()  # process ids running as administrator
        self.controls: dict[int, list[Control]] = {}
        self.lines: dict[int, list[str]] = {}
        self.selected: dict[int, str] = {}  # the text selected in a window
        self.field: dict[int, Control | None] = {}  # the focused control per window
        self.typed: list[str] = []
        self.keys: list[tuple[tuple[int, ...], int]] = []
        self.pressed: list[str] = []
        self.steal_focus_after: int | None = None  # chunks typed before another window takes over
        self.app_text: str | None = None  # what the focused field shows; None: what was typed
        self.launch_shows_window = True  # a launched app opens a window (see `launched`)
        self.scrolled: list[int] = []  # wheel notches, up is positive
        self.page = 1000  # how many notches long the page in every window is
        # Whether a window looks different after a step. A list answers one step after another.
        self.reacts: bool | list[bool] = True
        self.offers: dict[str, list[str]] = {}  # what a drop-down list has, by its name
        self.mouse: list[tuple[str, tuple[int, int]]] = []  # right and double clicks
        self.drags: list[tuple[tuple[int, int], tuple[int, int]]] = []
        self.pages: list[tuple[str, str]] = []  # (browser, address) opened in a named browser
        # Browser windows (platform/web_page.py): the row of tabs, and the page that is shown.
        self.tabs: dict[int, list[Tab]] = {}
        self.links: dict[int, list[Link]] = {}
        self.addresses: dict[int, str] = {}
        self.players: dict[int, Player] = {}
        self.buttons: list[str] = []  # the player's, pressed
        self.search_boxes: set[int] = set()  # windows whose page has a search box
        self.parts: dict[int, list[Part]] = {}  # what is on a page (ADR-159)
        self.on_button: Callable[[int], None] = lambda hwnd: None  # what the page's button does
        self.on_key: Callable[[int], None] = lambda vk: None  # what a key does, such as open a box
        # What Windows says is playing, and what was done to it: never your own music in a test.
        self.playing: MediaState | None = None
        self.media: list[str] = []

    def add(self, title: str, exe: str, class_name: str = "Window", pid: int = 1) -> WindowInfo:
        window = WindowInfo(1000 + len(self.windows), title, pid, exe, class_name)
        self.windows.append(window)
        return window

    def focus(self, hwnd: int) -> bool:
        self.focused.append(hwnd)
        if self.refuse_focus:
            return False
        self.foreground = hwnd
        # Windows lists the window in front first.
        self.windows.sort(key=lambda window: window.hwnd != hwnd)
        return True

    def read_window(
        self, hwnd: int, max_chars: int, visible_only: bool = True, whole: bool = False
    ) -> tuple[WindowContent, bool]:
        lines = self.lines.get(hwnd, [])
        return WindowContent(list(lines), list(self.controls.get(hwnd, []))), False

    def focus_field(self, hwnd: int, field: Control | None = None) -> Control:
        from jarvis.platform.uia import UIAError

        if field is None:
            field = self.field.get(hwnd) or next(
                (c for c in self.controls.get(hwnd, []) if c.kind in ("field", "document")), None
            )
        if field is None:
            raise UIAError("I can't find a place to type in that window.")
        self.field[hwnd] = field
        return field

    def press(self, hwnd: int, control: Control) -> str:
        self.pressed.append(control.name)
        if control.state in ("on", "off"):
            self.put(hwnd, control, "off" if control.state == "on" else "on")
        return "pressed"

    def put(self, hwnd: int, control: Control, state: str) -> None:
        """What a control shows from now on. A window that does not react keeps showing the same."""
        if self.reacts is False:
            return
        self.controls[hwnd] = [
            replace(c, state=state) if c == control else c for c in self.controls[hwnd]
        ]

    def area(self, hwnd: int, control: Control) -> tuple[int, int, int, int] | None:
        """Every control has a row of its own, 20 pixels high."""
        row = self.controls[hwnd].index(control)
        return 0, row * 20, 100, row * 20 + 20

    async def look(self, ctx: Any, window: WindowInfo, content: Any = None, **_: Any) -> Look:
        return Look(window, self.foreground, None, b"seen", 1, None)

    async def changed(self, ctx: Any, before: Look, **_: Any) -> bool:
        return self.reacts.pop(0) if isinstance(self.reacts, list) else self.reacts

    async def now_playing(self, *, details: bool = False) -> MediaState | None:
        return self.playing

    async def media_control(self, action: str) -> MediaState | None:
        self.media.append(action)
        return self.playing

    # A page in the browser. Like a real one, it can be read only while it can be seen.

    def retitle(self, hwnd: int, title: str) -> None:
        self.windows = [replace(w, title=title) if w.hwnd == hwnd else w for w in self.windows]

    def seen(self, hwnd: int) -> None:
        if hwnd != self.foreground:
            raise UIAError(web_page.NO_PAGE)

    def tab_row(self, hwnd: int) -> list[Tab]:
        title = next((w.title for w in self.windows if w.hwnd == hwnd), "")
        return self.tabs.get(hwnd) or [Tab(title.rpartition(" - ")[0], True)]

    def select_tab(self, hwnd: int, index: int, name: str) -> None:
        row = self.tab_row(hwnd)
        assert row[index].name == name
        self.tabs[hwnd] = [replace(tab, selected=i == index) for i, tab in enumerate(row)]
        browser = next(w.title for w in self.windows if w.hwnd == hwnd).rpartition(" - ")[2]
        self.retitle(hwnd, f"{name} - {browser}")

    def address(self, hwnd: int) -> str:
        self.seen(hwnd)
        return self.addresses.get(hwnd, "")

    def page_links(self, hwnd: int) -> list[Link]:
        self.seen(hwnd)
        return self.links.get(hwnd, [])

    def press_link(self, hwnd: int, link: Link) -> None:
        self.seen(hwnd)
        self.pressed.append(link.name)
        self.addresses[hwnd] = link.address
        self.players.setdefault(hwnd, Player(playing=True))

    def player(self, hwnd: int) -> Player | None:
        self.seen(hwnd)
        return self.players.get(hwnd)

    def press_player(self, hwnd: int, name: str) -> None:
        self.seen(hwnd)
        self.buttons.append(name)
        part = {"play": "playing", "mute": "muted", "full screen": "full_screen"}.get(name, name)
        now = self.players[hwnd]
        if part != "theater":  # it does not say whether it is on
            changed: dict[str, Any] = {part: not getattr(now, part)}
            self.players[hwnd] = replace(now, **changed)

    def focus_player(self, hwnd: int) -> None:
        self.seen(hwnd)
        self.buttons.append("focus")

    def focus_search(self, hwnd: int) -> bool:
        self.seen(hwnd)
        if hwnd not in self.search_boxes:
            return False
        self.field[hwnd] = Control("combo box", "Search")
        return True

    def page_parts(self, hwnd: int) -> list[Part]:
        self.seen(hwnd)
        return self.parts.get(hwnd, [])

    def press_button(self, hwnd: int, name: re.Pattern[str]) -> None:
        found = [p for p in self.page_parts(hwnd) if p.kind == "button" and name.search(p.name)]
        if len(found) != 1:
            raise UIAError("It is not there.")
        self.pressed.append(found[0].name)
        self.on_button(hwnd)

    def focus_part(self, hwnd: int, name: re.Pattern[str]) -> None:
        found = next((p for p in self.page_parts(hwnd) if name.search(p.name)), None)
        if found is None:
            raise UIAError("It is not there.")
        self.field[hwnd] = Control("field", found.name)

    def view(self, area: object) -> bytes:
        """What a window shows: something else for every place on its page."""
        place = 0
        for notches in self.scrolled:
            place = min(self.page, max(0, place - notches))
        return place.to_bytes(4, "big") * 50

    def press_combo(self, modifiers: Sequence[int], vk: int) -> None:
        self.keys.append((tuple(modifiers), vk))
        self.on_key(vk)

    def type_unicode(self, text: str) -> None:
        self.typed.append(text)
        if self.steal_focus_after is not None and len(self.typed) >= self.steal_focus_after:
            self.foreground = 1

    def close(self, hwnd: int) -> None:
        self.closed.append(hwnd)
        self.windows = [w for w in self.windows if w.hwnd != hwnd]

    def set_volume(self, level: int | None = None, mute: bool | None = None) -> tuple[int, bool]:
        if level is not None:
            self.volume = level
        if mute is not None:
            self.muted = mute
        return self.volume, self.muted

    def get_brightness(self) -> int:
        if self.brightness is None:
            raise OSError("no WmiMonitorBrightness instance")
        return self.brightness

    def set_brightness(self, level: int) -> int:
        self.get_brightness()
        self.brightness = level
        return level

    def lock(self) -> None:
        self.locked += 1

    def capture(self, path: Path) -> tuple[int, int]:
        self.screenshots.append(path)
        return 1920, 1080

    def set_clipboard(self, text: str) -> None:
        self.clipboard = text


async def _run_inline(fn: Callable[..., Any], *args: Any) -> Any:
    return fn(*args)


@pytest.fixture(autouse=True)
def desktop(monkeypatch: pytest.MonkeyPatch) -> FakeDesktop:
    fake = FakeDesktop()
    monkeypatch.setattr("jarvis.platform.windows.list_windows", lambda: list(fake.windows))
    monkeypatch.setattr("jarvis.platform.windows.focus_window", fake.focus)
    monkeypatch.setattr(
        "jarvis.platform.windows.with_dialog", lambda window: fake.dialogs.get(window.hwnd, window)
    )
    monkeypatch.setattr("jarvis.platform.windows.foreground_window", lambda: fake.foreground)
    monkeypatch.setattr("jarvis.platform.windows.is_minimized", lambda hwnd: False)
    monkeypatch.setattr("jarvis.platform.uia.read_window", fake.read_window)
    monkeypatch.setattr("jarvis.platform.uia.focus_field", fake.focus_field)
    monkeypatch.setattr("jarvis.platform.uia.focused_control", lambda hwnd: fake.field.get(hwnd))
    monkeypatch.setattr("jarvis.platform.uia.press", fake.press)
    monkeypatch.setattr("jarvis.platform.uia.control_area", fake.area)
    monkeypatch.setattr(
        "jarvis.platform.uia.options", lambda hwnd, control: fake.offers.get(control.name, [])
    )
    monkeypatch.setattr("jarvis.platform.uia.choose", fake.put)
    monkeypatch.setattr(
        "jarvis.platform.uia.set_number",
        lambda hwnd, control, value: fake.put(hwnd, control, f"{value:g}"),
    )
    monkeypatch.setattr(
        "jarvis.platform.sendinput.click_at",
        lambda x, y, how="left": fake.mouse.append((how, (x, y))),
    )
    monkeypatch.setattr(
        "jarvis.platform.sendinput.drag_to", lambda start, end: fake.drags.append((start, end))
    )
    monkeypatch.setattr("jarvis.platform.windows.same_family", lambda one, other: one == other)
    monkeypatch.setattr("jarvis.platform.uia.window_with_cursor", lambda: 0)
    monkeypatch.setattr("jarvis.platform.windows.reaches", lambda hwnd, x, y: True)
    monkeypatch.setattr("jarvis.platform.windows.popups", lambda hwnd: [])
    monkeypatch.setattr("jarvis.platform.windows.process_name", lambda pid: "")
    monkeypatch.setattr("jarvis.tools.ui.seen.look", fake.look)
    monkeypatch.setattr("jarvis.tools.ui.seen.changed", fake.changed)
    monkeypatch.setattr("jarvis.tools.ui.seen.WAIT_S", 0)
    monkeypatch.setattr("jarvis.tools.ui.seen.CHECK_S", 0)
    monkeypatch.setattr("jarvis.tools.ui.tools.FRONT_WAIT_S", 0)
    monkeypatch.setattr(
        "jarvis.platform.uia.selected_text", lambda hwnd, limit: fake.selected.get(hwnd, "")[:limit]
    )
    monkeypatch.setattr(
        "jarvis.platform.uia.focused_text",
        lambda hwnd: "".join(fake.typed) if fake.app_text is None else fake.app_text,
    )
    monkeypatch.setattr("jarvis.platform.sendinput.type_unicode", fake.type_unicode)
    monkeypatch.setattr(
        "jarvis.platform.sendinput.press_combo",
        fake.press_combo,
    )
    monkeypatch.setattr("jarvis.platform.sendinput.is_elevated", lambda pid: pid in fake.elevated)
    monkeypatch.setattr(
        "jarvis.platform.sendinput.scroll_at", lambda area, notches: fake.scrolled.append(notches)
    )
    monkeypatch.setattr("jarvis.tools.ui.tools._view", fake.view)
    monkeypatch.setattr("jarvis.tools.ui.tools.SCROLL_SHOWS_S", 0)
    monkeypatch.setattr("jarvis.platform.ocr.window_rect", lambda hwnd: (0, 0, 800, 600))

    async def nothing_to_read(rect: Any) -> list[Any]:
        return []  # never a picture of the real screen

    monkeypatch.setattr("jarvis.platform.ocr.read", nothing_to_read)
    monkeypatch.setattr("jarvis.tools.files.selection.explorer_windows", dict)  # nor of real files
    monkeypatch.setattr(
        "jarvis.tools.web.tabs.open_in", lambda exe, url: noted(fake.pages, (exe, url))
    )
    for name, double in (
        ("listed", lambda hwnd: 1),
        ("tabs", fake.tab_row),
        ("select_tab", fake.select_tab),
        ("address", fake.address),
        ("links", fake.page_links),
        ("press_link", fake.press_link),
        ("player", fake.player),
        ("press_player", fake.press_player),
        ("focus_player", fake.focus_player),
        ("focus_search", fake.focus_search),
        ("parts", fake.page_parts),
        ("press_button", fake.press_button),
        ("focus_field", fake.focus_part),
    ):
        monkeypatch.setattr(f"jarvis.platform.web_page.{name}", double)
    for name in ("tabs", "sites", "youtube", "filled"):
        monkeypatch.setattr(f"jarvis.tools.web.{name}.run_com", _run_inline)
        monkeypatch.setattr(f"jarvis.tools.web.{name}.POLL_S", 0.01)
    monkeypatch.setattr("jarvis.platform.media.current", fake.now_playing)
    monkeypatch.setattr("jarvis.platform.media.control", fake.media_control)
    monkeypatch.setattr("jarvis.tools.web.youtube.KEY_PAUSE_S", 0)
    for wait in (
        "tabs.CHANGE_WAIT_S",
        "sites.BOX_WAIT_S",
        "sites.ANSWER_WAIT_S",
        "youtube.PAGE_WAIT_S",
        "youtube.PLAY_WAIT_S",
        "filled.PAGE_WAIT_S",
        "filled.GONE_WAIT_S",
    ):
        monkeypatch.setattr(f"jarvis.tools.web.{wait}", 0.1)
    monkeypatch.setattr("jarvis.tools.calendar.entry.run_com", _run_inline)
    monkeypatch.setattr("jarvis.tools.calendar.entry.SETTLE_S", 0)
    monkeypatch.setattr("jarvis.tools.messaging.chats.run_com", _run_inline)
    monkeypatch.setattr("jarvis.tools.ui.tools.run_com", _run_inline)
    monkeypatch.setattr("jarvis.tools.ui.tools.READBACK_DELAY_S", 0)
    monkeypatch.setattr("jarvis.tools.apps.front.SHOW_S", 0)  # look once, wait for nothing
    monkeypatch.setattr("jarvis.tools.messaging.whatsapp.run_com", _run_inline)
    monkeypatch.setattr("jarvis.platform.windows.close_window", fake.close)
    monkeypatch.setattr("os.startfile", fake.opened_files.append, raising=False)
    monkeypatch.setattr("webbrowser.open", lambda url: noted(fake.urls, url))
    monkeypatch.setattr("jarvis.tools.apps.vscode.spawn", fake.spawned.append)
    monkeypatch.setattr("jarvis.tools.system.controls.run_com", _run_inline)
    monkeypatch.setattr("jarvis.platform.volume.get_volume", lambda: (fake.volume, fake.muted))
    monkeypatch.setattr("jarvis.platform.volume.set_volume", fake.set_volume)
    monkeypatch.setattr("jarvis.platform.display.get_brightness", fake.get_brightness)
    monkeypatch.setattr("jarvis.platform.display.set_brightness", fake.set_brightness)
    monkeypatch.setattr("jarvis.platform.display.lock_workstation", fake.lock)
    monkeypatch.setattr("jarvis.platform.display.capture_screen", fake.capture)
    monkeypatch.setattr("jarvis.platform.clipboard.get_text", lambda: fake.clipboard)
    monkeypatch.setattr("jarvis.platform.clipboard.set_text", fake.set_clipboard)
    return fake


@pytest.fixture(autouse=True)
def power_calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Never the real thing: the real model picks tools in the -m llm scenarios, and their
    channel says yes, so one wrong choice would restart the PC the tests run on."""
    calls: list[str] = []
    for name in ("sleep", "restart", "shut_down", "sign_out", "cancel_shutdown"):
        monkeypatch.setattr(
            f"jarvis.platform.pc.{name}", lambda *args, name=name: calls.append(name)
        )
    return calls


@pytest.fixture(autouse=True)
def your_own_models(monkeypatch: pytest.MonkeyPatch) -> None:
    """Loading a model also mends its template. Never at the Ollama of the person who runs this."""
    monkeypatch.setattr("jarvis.llm.client.mend", lambda root, alias: False)


@pytest.fixture(autouse=True)
def windows_folders(
    monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory
) -> Callable[[str], Path]:
    """Empty stand-ins for Documents, Downloads, Pictures, and the others: a test never looks into
    the folders of the person who runs it."""
    made: list[Path] = []

    def folder(name: str) -> Path:
        if name.casefold() not in known_folders._KNOWN:
            raise KeyError(name)
        if not made:
            made.append(tmp_path_factory.mktemp("home"))
        path = made[0] / name.capitalize()
        path.mkdir(exist_ok=True)
        return path

    for module in (
        "platform.known_folders",
        "platform.startup",
        "tools.files.guard",
        "notch.around",
    ):
        monkeypatch.setattr(f"jarvis.{module}.known_folder", folder)
    return folder


class FakeBin:
    """The recycle bin, which a test must never empty for real."""

    def __init__(self) -> None:
        self.items, self.bytes = 12, 3_400_000
        self.fails: OSError | None = None

    def holds(self) -> tuple[int, int]:
        return self.items, self.bytes

    def empty(self) -> None:
        if self.fails is not None:
            raise self.fails
        self.items = self.bytes = 0


@pytest.fixture(autouse=True)
def recycle_bin(monkeypatch: pytest.MonkeyPatch) -> FakeBin:
    fake = FakeBin()
    monkeypatch.setattr("jarvis.platform.recycle_bin.holds", fake.holds)
    monkeypatch.setattr("jarvis.platform.recycle_bin.empty", fake.empty)
    return fake


class FakeSwitches:
    """The PC's radios, microphone, and camera."""

    def __init__(self) -> None:
        self.radios: dict[str, bool] = {"wifi": True, "bluetooth": False}
        self.refuses = ""  # what Windows says instead of switching
        self.microphones = 2
        self.mic_off = False
        self.photos: list[Path] = []
        self.camera: Exception | None = None

    async def is_on(self, kind: str) -> bool | None:
        return self.radios.get(kind)

    async def switch(self, kind: str, on: bool) -> None:
        if self.refuses:
            raise RadioError(self.refuses)
        self.radios[kind] = on

    def mute(self, off: bool) -> int:
        self.mic_off = off
        return self.microphones

    async def take_picture(self, path: Path) -> None:
        if self.camera is not None:
            raise self.camera
        path.write_bytes(b"jpg")  # noqa: ASYNC240
        self.photos.append(path)


@pytest.fixture(autouse=True)
def switches(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakeSwitches:
    """Never the real ones, whatever a model picks."""
    fake = FakeSwitches()
    monkeypatch.setattr("jarvis.platform.radios.is_on", fake.is_on)
    monkeypatch.setattr("jarvis.platform.radios.switch", fake.switch)
    monkeypatch.setattr("jarvis.platform.volume.mute_microphones", fake.mute)
    monkeypatch.setattr("jarvis.platform.volume.microphone_muted", lambda: fake.mic_off)
    monkeypatch.setattr("jarvis.platform.camera.take_picture", fake.take_picture)
    monkeypatch.setattr("jarvis.tools.system.switches.run_com", _run_inline)
    monkeypatch.setattr("jarvis.tools.system.switches.known_folder", lambda name: tmp_path)
    monkeypatch.setattr("jarvis.notch.around.run_com", _run_inline)
    return fake


@pytest.fixture(autouse=True)
def launched(monkeypatch: pytest.MonkeyPatch, desktop: FakeDesktop) -> list[AppEntry]:
    """Record app launches instead of starting real apps. A launched app shows a window, as a
    real one does, unless the test sets `desktop.launch_shows_window = False`."""
    calls: list[AppEntry] = []

    def launch(entry: AppEntry) -> None:
        calls.append(entry)
        if desktop.launch_shows_window:
            desktop.add(entry.name, f"{entry.name.replace(' ', '')}.exe", pid=100 + len(calls))

    monkeypatch.setattr("jarvis.tools.apps.tools.launch", launch)
    monkeypatch.setattr("jarvis.tools.web.tabs.start_with", lambda program, flag: None)
    return calls


@pytest.fixture(autouse=True)
def web(monkeypatch: pytest.MonkeyPatch) -> FakeWeb:
    fake = FakeWeb()
    monkeypatch.setattr("jarvis.tools.web.fetch.addresses", fake.addresses)
    return fake


@pytest.fixture
def yahoo() -> FakeYahoo:
    return FakeYahoo()


class FakeTab:
    """One browser tab: a page made of a title, text, and elements. Records what tools did."""

    def __init__(self) -> None:
        self.url = "about:blank"
        self.title = ""
        self.text = ""
        self.elements: list[PageElement] = []
        self.visits: list[str] = []
        self.clicks: list[int] = []
        self.fills: list[tuple[int, str, bool]] = []
        self.redirect: str | None = None  # where the next goto really ends up

    def show(self, url: str, title: str, text: str = "", *elements: PageElement) -> None:
        self.url, self.title, self.text, self.elements = url, title, text, list(elements)

    async def goto(self, url: str, timeout_s: float) -> None:
        self.visits.append(url)
        self.url = self.redirect or url
        self.redirect = None

    async def snapshot(self, chars: int, elements: int, everything: bool = False) -> PageSnapshot:
        shown = self.elements if everything else self.elements[:elements]
        return PageSnapshot(self.title, self.url, self.text[:chars], len(self.text) > chars, shown)

    async def click(self, element_id: int) -> None:
        self.clicks.append(element_id)

    async def fill(self, element_id: int, text: str, submit: bool) -> None:
        self.fills.append((element_id, text, submit))

    async def blank(self) -> None:
        self.url = "about:blank"


class FakeBrowser:
    def __init__(self) -> None:
        self.tab = FakeTab()
        self.profiles: list[str] = []

    async def page(self, profile: str = "browser") -> FakeTab:
        self.profiles.append(profile)
        return self.tab

    async def aclose(self) -> None:
        return None


class FakeWhatsApp:
    """Records messages instead of sending them."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []
        self.result = Sent("web", SendStatus.DELIVERED)
        self.error: Exception | None = None

    async def send(self, phone: str, message: str) -> Sent:
        if self.error is not None:
            raise self.error
        self.sent.append((phone, message))
        return self.result


class FakeMailServer:
    """An inbox in memory. UIDs grow with arrival, like IMAP's."""

    ADDRESS = "me@example.com"

    def __init__(self) -> None:
        self.messages: dict[str, MailMessage] = {}
        self.sent: list[EmailMessage] = []
        self.error: Exception | None = None

    def add(
        self,
        name: str,
        address: str,
        subject: str,
        body: str,
        *,
        unread: bool = True,
        cc: tuple[str, ...] = (),
        reply_to: tuple[str, ...] = (),
        attachments: tuple[str, ...] = (),
    ) -> str:
        uid = str(100 + len(self.messages))
        header = MailHeader(
            uid=uid,
            sender_name=name,
            sender=address,
            subject=subject,
            date=FakeNotificationCenter.NOW,
            unread=unread,
            preview=preview(body),
        )
        self.messages[uid] = MailMessage(
            header=header,
            to=(f"Me <{self.ADDRESS}>",),
            cc=cc,
            reply_to=reply_to,
            message_id=f"<{uid}@example.com>",
            references="",
            body=body,
            attachments=attachments,
        )
        return uid

    def _check(self) -> None:
        if self.error is not None:
            raise self.error

    def search(self, *, unread_only: bool) -> list[str]:
        self._check()
        return [u for u, m in self.messages.items() if m.header.unread or not unread_only]

    def headers(self, uids: list[str]) -> list[MailHeader]:
        self._check()
        return [self.messages[u].header for u in uids if u in self.messages]

    def message(self, uid: str, max_bytes: int) -> MailMessage:
        self._check()
        if uid not in self.messages:
            raise MailError("That email is not in the inbox any more.")
        return self.messages[uid]

    def send(self, message: EmailMessage) -> None:
        self._check()
        self.sent.append(message)


@pytest.fixture
def mail_server() -> FakeMailServer:
    return FakeMailServer()


CALENDAR_URL = "https://calendar.test/private/basic.ics"


class FakeNotificationCenter:
    """The Windows notification center: tests add toasts; `denied` mimics access turned off."""

    NOW = datetime(2026, 10, 15, 12, 0, tzinfo=UTC)

    def __init__(self) -> None:
        self.toasts: list[RawNotification] = []
        self.denied = False
        self.reads = 0

    def add(
        self, app: str, title: str, body: str, *, minutes_ago: float = 1, app_id: str = ""
    ) -> RawNotification:
        toast = RawNotification(
            win_id=len(self.toasts) + 1,
            app_id=app_id or f"{app}.App",
            app=app,
            title=title,
            body=body,
            created=self.NOW - timedelta(minutes=minutes_ago),
        )
        self.toasts.append(toast)
        return toast

    async def read(self) -> list[RawNotification]:
        self.reads += 1
        if self.denied:
            raise NotificationAccessError("Windows does not let Jarvis read notifications.")
        return list(self.toasts)


@pytest.fixture
def notification_center() -> FakeNotificationCenter:
    return FakeNotificationCenter()


@pytest.fixture
def fake_browser() -> FakeBrowser:
    return FakeBrowser()


@pytest.fixture
def fake_whatsapp() -> FakeWhatsApp:
    return FakeWhatsApp()


class Harness:
    def __init__(self, app: App, llm: FakeLLM, channel: FakeChannel, tts: FakeTTS) -> None:
        self.app = app
        self.llm = llm
        self.channel = channel
        self.tts = tts
        self.files_root = Path()
        self.events: list[Any] = []
        app.bus.subscribe(self.events.append)

    def audit(self) -> list[dict[str, Any]]:
        return self.app.audit.recent(100)


MakeApp = Callable[..., Harness]


@pytest.fixture
def make_app(
    settings: Settings,
    web: FakeWeb,
    yahoo: FakeYahoo,
    fake_browser: FakeBrowser,
    fake_whatsapp: FakeWhatsApp,
    notification_center: FakeNotificationCenter,
    mail_server: FakeMailServer,
) -> MakeApp:
    def factory(
        script: Sequence[LLMReply | BaseException | Hang] = (),
        *,
        channel: FakeChannel | None = None,
        search: FakeSearch | None = None,
        registry: Registry | None = None,
        overrides: dict[str, Any] | None = None,
        env: dict[str, str] | None = None,
        cloud: dict[str, Any] | None = None,
        llm: Any = None,
    ) -> Harness:
        cfg = settings
        if overrides:
            base = base_overrides(settings.data_dir)
            cfg = load_settings(
                REPO / "config",
                include_local=False,
                env_file=settings.data_dir / "missing.env",
                overrides={
                    **base,
                    **{
                        key: {**base[key], **value} if isinstance(base.get(key), dict) else value
                        for key, value in overrides.items()
                    },
                },
            )
        # Only fake cloud models, ever: a real API key in the environment must not matter.
        cfg = cfg.model_copy(deep=True)
        cfg.router.cloud = list(cloud or {})
        model = llm if llm is not None else FakeLLM(script)
        tts = FakeTTS()
        chan = channel or FakeChannel()
        db = Database(":memory:")
        files_root = (cfg.data_dir / "files").resolve()
        files_root.mkdir(exist_ok=True)
        services = Services(
            tts=tts,
            apps=fake_apps(
                *DEFAULT_APPS, aliases=cfg.apps.aliases, process_names=cfg.apps.process_names
            ),
            files=FileIndex(db, FileGuard(cfg.files, roots=[files_root]), cfg.files),
            search=search or FakeSearch(),
            data=DataHub(
                db,
                cfg,
                http=httpx.AsyncClient(transport=httpx.MockTransport(web.handle)),
                yahoo=yahoo,
                env=env or {},
            ),
            reminders=Reminders(db),
            browser=fake_browser,  # type: ignore[arg-type]
            contacts=(contacts := ContactBook(db, cfg.contacts)),
            names=NameBook(db, contacts, keep=cfg.contacts.learn_names),
            whatsapp=fake_whatsapp,  # type: ignore[arg-type]
            notifications=Notifications(
                db,
                cfg.notifications,
                reader=notification_center.read,
                clock=lambda: FakeNotificationCenter.NOW,
            ),
            memory=MemoryStore(db),
            mail=Mailbox(
                cfg.mail.model_copy(update={"address": FakeMailServer.ADDRESS}),
                mail_server,
            ),
            calendar=Calendar(
                cfg.calendar,
                http=httpx.AsyncClient(transport=httpx.MockTransport(web.handle)),
                urls=[CALENDAR_URL],
            ),
            mcp=McpHub(cfg.mcp.model_copy(update={"servers": {}})),
            claude=ClaudeRuns(cfg),
        )
        router = Router(cfg, db, clients=cloud or {}, clock=lambda: FakeNotificationCenter.NOW)
        app = build_app(
            cfg, chan, llm=model, services=services, registry=registry, db=db, router=router
        )
        harness = Harness(app, model, chan, tts)
        harness.files_root = files_root
        return harness

    return factory
