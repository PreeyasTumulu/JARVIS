"""Long-lived helpers that tools share (voice, indexes, search, data APIs, reminders,
the browser, contacts, WhatsApp, notifications, memory, mail, the calendar, and MCP
servers)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

from jarvis.adapters.phone import Phone
from jarvis.config import Settings
from jarvis.core.events import Event
from jarvis.core.hands import Hands
from jarvis.core.meaning import Embedder, MeaningIndex
from jarvis.core.semantic_routing import SemanticRouter
from jarvis.platform.pc import KeepAwake
from jarvis.storage.db import Database
from jarvis.storage.repositories import HistoryLog, Preferences
from jarvis.tools.apps.allowed import AllowedApps
from jarvis.tools.apps.index import AppIndex, AppStore
from jarvis.tools.apps.packs import Packs
from jarvis.tools.apps.packs import load as load_packs
from jarvis.tools.browser.session import BrowserManager
from jarvis.tools.calendar.feed import Calendar
from jarvis.tools.data.hub import DataHub
from jarvis.tools.dev.claude_code import ClaudeRuns
from jarvis.tools.files.dropped import Dropped
from jarvis.tools.files.index import FileIndex
from jarvis.tools.mail.mailbox import Mailbox
from jarvis.tools.mcp.hub import McpHub
from jarvis.tools.memory import MemoryStore
from jarvis.tools.messaging.contacts import ContactBook
from jarvis.tools.messaging.names import NameBook
from jarvis.tools.messaging.whatsapp import WhatsApp, WhatsAppDesktop, WhatsAppWeb
from jarvis.tools.notifications.store import Notifications
from jarvis.tools.system.clipboard import ClipboardHistory
from jarvis.tools.system.focus import Focus
from jarvis.tools.system.modes import Modes
from jarvis.tools.system.reminders import Reminders
from jarvis.tools.web.search import SearchBackend, WebSearch
from jarvis.voice.tts.base import TTSEngine
from jarvis.voice.tts.factory import build_tts

if TYPE_CHECKING:
    from jarvis.core.executor import CallOutcome
    from jarvis.core.lanes import Lane
    from jarvis.hello import FirstHello
    from jarvis.link.service import PhoneLink
    from jarvis.llm.router import Router
    from jarvis.llm.types import ChatModel, ToolCall
    from jarvis.tools.base import ToolContext
    from jarvis.updates import Updates
    from jarvis.voice.hindi import HindiEar
    from jarvis.voice.my_voice import MyVoice
    from jarvis.voice.notetaker import NoteTaker
    from jarvis.voice.quick_ear import QuickEar


class Pointing(Protocol):
    """The orb out of the notch, at the control Jarvis is working on (notch/presence.py). Only a
    picture: your own mouse stays put. All places are pixels of the screen."""

    async def point(self, x: int, y: int) -> None:
        """Send it to a place, and wait until it is there."""
        ...

    def tap(self) -> None:
        """Something is being pressed where it stands."""
        ...

    def ride(self, x: int, seconds: float) -> None:
        """Text is being typed: go along with it to there."""
        ...


@dataclass
class Services:
    tts: TTSEngine
    apps: AppIndex
    files: FileIndex
    search: SearchBackend
    data: DataHub
    reminders: Reminders
    browser: BrowserManager
    contacts: ContactBook
    names: NameBook  # everybody you may name, and how that was misheard (ADR-169)
    whatsapp: WhatsApp
    notifications: Notifications
    memory: MemoryStore
    mail: Mailbox
    calendar: Calendar
    mcp: McpHub
    semantic: SemanticRouter | None = None
    meaning: MeaningIndex | None = None  # memories and past commands by meaning
    history: HistoryLog | None = None  # set by build_app when not given
    prefs: Preferences | None = None  # small settings Jarvis keeps (set by build_app)
    allowed: AllowedApps | None = None  # the Apps tab (set by build_app, ADR-137)
    clipboard: ClipboardHistory | None = None  # only with [clipboard] history = true
    focus: Focus | None = None  # set by build_app
    quiet_speech: bool = False  # the PC is locked: nothing private is said aloud (ADR-076)
    cloud: Router | None = None  # cloud models for public work, such as the news digest
    local_model: ChatModel | None = None  # the local model, for tools that write text
    phone: Phone | None = None  # your phone through KDE Connect or ntfy (ADR-098)
    link: PhoneLink | None = None  # your phones with this PC's model, while it serves (ADR-184)
    claude: ClaudeRuns | None = None  # Claude Code runs started by voice (ADR-105)
    notetaker: NoteTaker | None = None  # while voice runs (ADR-118)
    # Turns hands-free listening on or off, while voice runs (ADR-127).
    set_hands_free: Callable[[bool], Awaitable[None]] | None = None
    hindi: HindiEar | None = None  # hears Hindi, while voice runs and it is on (ADR-173)
    quick_ear: QuickEar | None = None  # hears English before Whisper does (ADR-203)
    updates: Updates | None = None  # new versions, when Jarvis was installed (ADR-183)
    hello: FirstHello | None = None  # the greeting and the three things to try (ADR-175)
    my_voice: MyVoice | None = None  # learning how you sound, while voice runs (ADR-172)
    # The videos of the page the last one was picked from, for "no, the second one" (ADR-148).
    videos: list[str] = field(default_factory=list)
    dropped: Dropped = field(default_factory=Dropped)  # the file dropped on the notch (ADR-185)
    packs: Packs = field(default_factory=load_packs)  # what single apps can do (ADR-202)
    awake: KeepAwake = field(default_factory=KeepAwake)
    hands: Hands = field(default_factory=Hands)  # whose turn it is to click and type (ADR-176)
    background: Callable[[], list[Lane]] = list  # requests that go on beside what you say now
    modes: Modes = field(default_factory=Modes)
    # A tool that works in steps runs each one through the executor: the same gate, the same
    # questions, the same audit log (operate_app and modes, ADR-111). Set by build_app.
    run_call: Callable[[ToolCall, ToolContext], Awaitable[CallOutcome]] | None = None
    # The tool and its arguments for words that need no model, or None (core/pipeline.py)
    understand: Callable[[str], Awaitable[tuple[str, dict[str, Any]] | None]] | None = None
    # Shows where Jarvis is about to press (the notch's orb). None without the notch.
    pointer: Pointing | None = None
    # Tells whoever watches how far a long job is (StepsChanged). Set by build_app.
    publish: Callable[[Event], Awaitable[None]] | None = None

    async def aclose(self) -> None:
        self.awake.stop()
        await self.mcp.aclose()
        await self.browser.aclose()
        await self.data.aclose()


def build_services(settings: Settings, db: Database) -> Services:
    browser = BrowserManager(settings)
    contacts = ContactBook(db, settings.contacts)
    data = DataHub(db, settings)
    return Services(
        packs=load_packs(settings.data_dir / "apps"),
        tts=build_tts(settings),
        apps=AppIndex(
            aliases=settings.apps.aliases,
            sounds_like=settings.apps.sounds_like,
            process_names=settings.apps.process_names,
            threshold=settings.apps.match_threshold,
            store=AppStore(db),
        ),
        files=FileIndex.from_settings(db, settings.files),
        search=WebSearch(data.api, settings.search),
        data=data,
        reminders=Reminders(db),
        browser=browser,
        contacts=contacts,
        names=NameBook(db, contacts, keep=settings.contacts.learn_names),
        whatsapp=WhatsApp(
            WhatsAppWeb(browser, Preferences(db), settings.whatsapp),
            WhatsAppDesktop(),
            settings.whatsapp,
        ),
        notifications=Notifications(db, settings.notifications),
        memory=MemoryStore(db),
        mail=Mailbox(settings.mail),
        calendar=Calendar(settings.calendar),
        mcp=McpHub(settings.mcp, log_dir=settings.data_dir / "logs"),
        semantic=SemanticRouter(
            settings.agent, settings.llm.providers["local"].base_url, settings.data_dir / "cache"
        )
        if settings.agent.semantic_routing and "local" in settings.llm.providers
        else None,
        meaning=MeaningIndex(
            db,
            Embedder(settings.llm.providers["local"].base_url, settings.agent.semantic_model),
            settings.data_dir / "chroma",
        )
        if "local" in settings.llm.providers
        else None,
        history=HistoryLog(db),
        prefs=Preferences(db),
        phone=Phone(settings.phone),
        claude=ClaudeRuns(settings) if settings.claude.enabled else None,
    )
