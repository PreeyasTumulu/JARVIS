"""`jarvis serve`: voice, reminders, the Claude Code bridge, and the local API in one process.

Push-to-talk, "Hey Jarvis", reminders, and local API clients all drive the same agent, so every
event reaches every connected client. Confirmations race voice, the terminal (when there is
one), and API clients: whichever answers first wins (ADR-022). The API listens on 127.0.0.1
only, and its address and token are written to the data folder for local clients (ADR-081).
"""

from __future__ import annotations

import asyncio
import contextlib
import faulthandler
import logging
import re
import shutil
import socket
import subprocess
import sys
import time
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

import httpx
import uvicorn
from rich.console import Console
from rich.markup import escape

from jarvis import __version__
from jarvis.app import App, build_app
from jarvis.bridge.answers import yes_or_no
from jarvis.bridge.phone import phone_asker
from jarvis.bridge.service import (
    BridgeRequest,
    BridgeService,
    page_question,
    publish_address,
    spoken_question,
    withdraw_address,
)
from jarvis.config import PACKAGES, REPO_ROOT, ConfigError, Settings, config_folder
from jarvis.console import ConsoleChannel, ConsoleRenderer
from jarvis.core.background import keep_running, once
from jarvis.core.channel import FirstAnswerChannel, UserChannel
from jarvis.core.events import Announcement
from jarvis.first_start import FirstStart, Ollama
from jarvis.hello import FirstHello, how_to_talk
from jarvis.llm.client import LLMClient, ollama_root
from jarvis.notch.model import NotchModel
from jarvis.notch.presence import Notch, NotchChannel
from jarvis.platform.machine import measure
from jarvis.server import ui
from jarvis.server.app import create_server
from jarvis.server.hub import WebChannel, WebHub
from jarvis.server.mcp_server import McpGateway
from jarvis.server.runtime import Runtime
from jarvis.tools.system.reminders import Ring, say_often
from jarvis.updates import UpdateError, Updates
from jarvis.voice.channel import SAY_YES, hear_you
from jarvis.voice.phrases import parse_yes

if TYPE_CHECKING:
    from jarvis.link.service import PhoneLink
    from jarvis.platform.hotkeys import HotkeyListener
    from jarvis.tray import Tray
    from jarvis.voice.channel import VoiceChannel
    from jarvis.voice.session import VoiceSession

HOST = "127.0.0.1"
VOICE_RETRY_S = (10.0, 20.0, 40.0, 60.0, 120.0)  # then every two minutes
STARTUP_HANG_S = 300  # not serving after this long: write every thread's stack to the log folder
LEARN_MY_VOICE = "learn my voice"
OFFER = (
    "I can learn your voice from five sentences. Without the talk key I then listen only to you. "
    "Shall we do that now?"
)
OFFER_S = 60.0
REPAIRED = (
    "My memory on this PC was damaged. I started a new one and copied what I could still read. "
    "Please look through your reminders."
)
OFFERS = 3  # nobody may be there to answer; after a no it never comes again
OFFERED_VOICE = "voice.offered"
log = logging.getLogger(__name__)


def claim_port(port: int) -> socket.socket | None:
    """Take the port now, and serve on it when everything is ready. None when it is taken.

    Two Jarvises started in the same second (at login and with the key) would otherwise both find
    it free, and the second would take the first one's hotkeys and address down with it."""
    claimed = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        claimed.bind((HOST, port))
    except OSError:
        claimed.close()
        return None
    return claimed


def run_serve(
    settings: Settings,
    console: Console,
    *,
    port: int,
    voice: bool,
    wake: bool,
    verbose: bool,
    tray: bool = False,
) -> int:
    claimed = claim_port(port)
    if claimed is None:
        running = ui.running_port(settings.data_dir) == port
        if running:
            console.print(f"[yellow]Jarvis is already running, on port {port}.[/yellow]")
            return 2
        raise ConfigError(
            f"Another program uses port {port}. Pick another one with --port, or with\n"
            "[server]\nport = 8770\nin your settings (config/local.toml)."
        )

    voice_channel: VoiceChannel | None = None
    if voice:
        try:
            from jarvis.voice.channel import VoiceChannel
            from jarvis.voice.runner import hotkey_bindings

            hotkey_bindings(settings)
            voice_channel = VoiceChannel()
        except ImportError:
            console.print(
                "[yellow]Voice support is not installed, so Jarvis runs without it. "
                "Install it with: uv sync --extra voice --extra piper[/yellow]"
            )
        except ValueError as exc:
            claimed.close()
            file = config_folder() / "local.toml"
            raise ConfigError(
                f"{exc}. Fix [voice] in config/local.toml.", file if file.exists() else None
            ) from exc

    hub = WebHub()
    channels: list[UserChannel] = [WebChannel(hub)]
    if voice_channel is not None:
        channels.append(voice_channel)
    if sys.stdin is not None and sys.stdin.isatty():
        channels.append(ConsoleChannel(console))  # started from a terminal: y or n there too
    notch: Notch | None = None
    if settings.notch.enabled:
        # `services` exists only once the app does, and nothing asks the model before then.
        model = NotchModel(
            time.monotonic,
            locked=lambda: runtime.app.services.quiet_speech,
            show_timers=settings.notch.timers,
        )
        notch_channel = NotchChannel(model)
        channels.append(notch_channel)
        notch = Notch(settings.notch, model, notch_channel)
    app = build_app(settings, FirstAnswerChannel(*channels))
    app.bus.subscribe(ConsoleRenderer(console, verbose=verbose))
    runtime = Runtime(app, hub)
    hang_report = _arm_hang_report(settings)
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(
            _serve(
                runtime,
                console,
                voice_channel,
                port=port,
                claimed=claimed,
                wake=wake or settings.voice.wake_word_enabled,
                tray=tray,
                notch=notch,
            )
        )
    faulthandler.cancel_dump_traceback_later()
    hang_report.close()
    console.print("[dim]Jarvis stopped.[/dim]")
    return 0


def _arm_hang_report(settings: Settings) -> Any:
    """If startup never gets to serving (started at login, with no console to look at),
    write where every thread is stuck to logs/startup-hang.txt."""
    path = settings.data_dir / "logs" / "startup-hang.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    report = path.open("w", encoding="utf-8")  # open until Jarvis stops
    faulthandler.dump_traceback_later(STARTUP_HANG_S, file=report)
    return report


async def _serve(
    runtime: Runtime,
    console: Console,
    voice_channel: VoiceChannel | None,
    *,
    port: int,
    claimed: socket.socket,
    wake: bool,
    tray: bool = False,
    notch: Notch | None = None,
) -> None:
    app = runtime.app
    voice = _Voice(runtime, console, voice_channel, wake=wake) if voice_channel else None
    icon: Tray | None = None
    background: list[asyncio.Task[Any]] = []
    first = runtime.first = _first_start(runtime) if PACKAGES.exists() else None
    speaks = first is None or first.speech.is_set()
    try:
        # What you can press comes first, and everything slow happens behind it (ADR-120).
        if voice is not None:
            voice.hello = _first_hello(runtime, notch)
            voice.first = first
        voice_ready = await voice.start() if voice is not None and speaks else False
        session = voice.session if voice is not None else None
        if notch is not None:
            notch.on_undo(_undo_button(runtime))  # the button's thread hands it to this loop
            background.append(once(_show_notch(app, notch, console), "the notch"))
            background.append(once(_look_around(runtime, notch), "what the notch shows"))
        await app.start_background(_announcer(runtime, console), _ringer(runtime, console))
        if app.db.recovered_from is not None:
            background.append(once(_say_repaired(runtime, console), "the repaired memory"))
        background.append(once(_check_model(app, console), "the model check"))
        # The app list and the MCP servers (Docker) are ready before the first command needs them.
        background.append(once(app.services.apps.entries(), "the app list"))
        background.append(once(app.agent.prepare_tools(), "the MCP servers"))
        if app.services.semantic is not None:
            background.append(once(app.services.semantic.warm(), "the meaning of examples"))

        # One token for local clients, published with the port: the bridge hook and API
        # clients read it from the data folder, which only this Windows account can open.
        token = publish_address(app.settings.data_dir, port)
        if app.settings.bridge.enabled:
            runtime.bridge = _bridge(runtime, console)
        config = uvicorn.Config(
            create_server(
                runtime,
                token=token,
                bridge_token=token if runtime.bridge is not None else None,
                mcp=McpGateway(app.agent) if app.settings.mcp_server.enabled else None,
                ui_token=ui.ui_token(app.settings.data_dir),  # only the chat page has it (ADR-103)
                port=port,
            ),
            host=HOST,
            port=port,
            log_config=None,  # Jarvis's own logging setup stays in charge
            access_log=False,
            lifespan="on",  # runs the MCP session manager for /mcp/
        )
        server = uvicorn.Server(config)

        def leave() -> None:
            server.should_exit = True

        runtime.leave = leave
        if first is not None:
            first.go_on()
            background.append(_look_for_updates(runtime, lambda: icon))
        if tray:
            icon = _start_tray(runtime, server, session)
        if voice is not None:
            voice.tray = icon
            if not voice_ready:
                background.append(keep_running(voice.keep_trying, "voice"))
        background.append(once(_when_ready(server, console, runtime), "the chat window"))
        link = app.services.link = _link_phones(runtime, console, port)
        background.append(once(link.start(), "the phone link"))
        await server.serve(sockets=[claimed])
    finally:
        if icon is not None:
            icon.close()
        if notch is not None:
            await asyncio.to_thread(notch.close)
        for task in background:
            task.cancel()
        await asyncio.gather(*background, return_exceptions=True)
        if first is not None:
            await first.close()
        if app.services.link is not None:
            await app.services.link.close()
        if voice is not None:
            if voice.hello is not None:
                voice.hello.stop()
            await voice.close()
        withdraw_address(app.settings.data_dir)
        await app.aclose()


class _Voice:
    """Starts voice, and keeps trying in the background when it cannot start yet.

    At login the desktop comes up before the audio devices (and sometimes the network) are
    ready, so the first attempt can fail. Every failure is logged, because a Jarvis started at
    login has no console to print to.
    """

    def __init__(
        self, runtime: Runtime, console: Console, channel: VoiceChannel, *, wake: bool
    ) -> None:
        self.runtime = runtime
        self.console = console
        self.channel = channel
        self.wake = wake
        self.session: VoiceSession | None = None
        self.tray: Tray | None = None
        self._hotkeys: HotkeyListener | None = None
        self._task: asyncio.Task[None] | None = None
        self._loading: asyncio.Task[None] | None = None
        self._retry: asyncio.Task[None] | None = None
        self._ending: asyncio.Task[None] | None = None
        self._offer: asyncio.Task[None] | None = None
        self.hello: FirstHello | None = None
        self.first: FirstStart | None = None  # fetches the speech models, when there are none
        self._closing = False

    async def start(self) -> bool:
        session, hotkeys = await _start_voice(
            self.runtime.app, self.console, self.channel, wake=self.wake
        )
        if session is None:
            return False
        self.session, self._hotkeys = session, hotkeys
        self.runtime.voice = session
        self._task = asyncio.create_task(session.run(), name="voice")
        self._task.add_done_callback(self._voice_ended)
        self._loading = asyncio.create_task(self._load(session), name="voice-models")
        if self.tray is not None:
            self.tray.attach_voice(session.set_muted)
            self.tray.show(session.state)
        return True

    async def _load(self, session: VoiceSession) -> None:
        """The big models, while the keys already work. Without them voice is no use, so a
        failure (a first download with no network) counts as one and is tried again."""
        from jarvis.voice.runner import load_models

        try:
            await load_models(session, self.runtime.app.settings, self.console)
            self._offer = asyncio.create_task(self._first_minute(session), name="first-minute")
        except Exception as exc:
            log.warning("Voice could not load: %s", exc, exc_info=True)
            self.console.print(
                f"[yellow]Voice could not load ({escape(str(exc))}); trying again soon.[/yellow]"
            )
            if self.session is session and not self._closing:
                self._drop()
                await session.close()
                self._retry = asyncio.create_task(self.keep_trying(), name="voice-retry")

    async def _first_minute(self, session: VoiceSession) -> None:
        """Hello, three things to try, and then the question whose voice counts."""
        if not self.runtime.app.settings.voice.first_minute:
            return
        if self.hello is None or await self.hello.first():
            await _offer_to_learn(self.runtime, session)

    def _drop(self) -> None:
        """Forget the session that failed."""
        if self._hotkeys is not None:
            self._hotkeys.stop()
        if self._task is not None:
            self._task.remove_done_callback(self._voice_ended)
            self._task.cancel()
        self.session = self._hotkeys = None
        self.runtime.voice = None
        services = self.runtime.app.services
        services.set_hands_free = services.my_voice = None
        notes, services.notetaker = services.notetaker, None
        if notes is not None:  # a meeting may be running: what was said is kept
            self._ending = asyncio.create_task(notes.close(), name="notes-close")

    async def keep_trying(self) -> None:
        from jarvis.voice.audio import refresh_devices

        if self.first is not None and not self.first.speech.is_set():
            await self.first.speech.wait()
            if await self.start():
                return
        for attempt in range(1, 10_000):
            if self.tray is not None:
                self.tray.show("voice_retry")
            await asyncio.sleep(VOICE_RETRY_S[min(attempt, len(VOICE_RETRY_S)) - 1])
            with contextlib.suppress(Exception):
                await asyncio.to_thread(refresh_devices)  # a microphone that appeared since
            if await self.start():
                log.info("Voice started after %d retries", attempt)
                self.console.print("[green]Voice is ready.[/green]")
                return

    def _voice_ended(self, task: asyncio.Task[None]) -> None:
        """The voice loop crashed (the microphone vanished): log it and start over."""
        if task.cancelled() or task.exception() is None or self._closing:
            return
        log.error("Voice stopped working; starting it again", exc_info=task.exception())
        self._drop()
        self._retry = asyncio.create_task(self.keep_trying(), name="voice-retry")

    async def close(self) -> None:
        self._closing = True
        for task in (self._retry, self._loading, self._offer):
            if task is not None:
                task.cancel()
        notes = self.runtime.app.services.notetaker
        if notes is not None:
            await notes.close()
        if self._ending is not None:
            await asyncio.gather(self._ending, return_exceptions=True)
        if self._hotkeys is not None:
            self._hotkeys.stop()
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        if self.session is not None:
            await self.session.close()


def _announcer(runtime: Runtime, console: Console) -> Callable[[str], Awaitable[None]]:
    """Say things Jarvis brings up by itself. Voice can come and go (it is retried when the
    microphone vanishes), so each time is a fresh look at who can speak."""
    alone = _speaker(runtime.app, console)

    async def announce(text: str) -> None:
        await (runtime.voice.announce if runtime.voice is not None else alone)(text)

    return announce


def _ringer(runtime: Runtime, console: Console) -> Ring:
    """For an alarm: voice rings until you stop it, and without voice it is said a few times."""
    alone = _speaker(runtime.app, console)

    async def ring(text: str, wanted: Callable[[], bool]) -> None:
        if runtime.voice is not None:
            await runtime.voice.ring(text, wanted)
        else:
            await say_often(alone, text, wanted)

    return ring


OLLAMA_HERE = re.compile(r"https?://(127\.0\.0\.1|localhost):11434\b")


async def _check_model(app: App, console: Console, ollama: Ollama | None = None) -> None:
    warning = await app.llm.check()
    if warning and await _start_ollama(app, ollama):
        warning = await app.llm.check()
    if warning:
        log.warning("%s", warning)
        console.print(f"[yellow]{escape(warning)}[/yellow]")


async def _say_repaired(runtime: Runtime, console: Console) -> None:
    """The database was damaged (storage/db.py). What could not be read is gone, reminders too."""
    await runtime.app.bus.publish(Announcement(source="jarvis", text=REPAIRED))
    await _announcer(runtime, console)(REPAIRED)


def _undo_button(runtime: Runtime) -> Callable[[str], None]:
    """The notch's Undo button, which is pressed on the window's thread."""
    loop = asyncio.get_running_loop()

    async def undo(turn_id: str) -> None:
        try:
            await runtime.undo(turn_id)
        except Exception:
            log.exception("Undo failed")

    def press(turn_id: str) -> None:
        asyncio.run_coroutine_threadsafe(undo(turn_id), loop)

    return press


def _first_hello(runtime: Runtime, notch: Notch | None) -> FirstHello:
    app = runtime.app

    async def say(text: str) -> None:
        if runtime.voice is not None:
            await runtime.voice.announce(text)

    def how() -> str:
        voice = runtime.voice
        return how_to_talk(
            app.settings.voice.ptt_hotkey,
            wake=voice is not None and voice.wake_enabled,
            hands_free=voice is not None and voice.hands_free,
        )

    def free() -> bool:
        voice = runtime.voice
        locked = app.services.quiet_speech
        return not (app.agent.busy or locked) and voice is not None and voice.resting

    hello = FirstHello(
        app.bus.publish, say, how, greeter=notch, prefs=app.services.prefs, free=free
    )
    app.bus.subscribe(hello.on_event)
    app.services.hello = hello
    if notch is not None:
        loop = asyncio.get_running_loop()

        def skip() -> None:  # on the window's thread
            loop.call_soon_threadsafe(hello.skip)

        notch.on_skip(skip)
    return hello


async def _show_notch(app: App, notch: Notch, console: Console) -> None:
    if not await asyncio.to_thread(notch.start):
        console.print(
            f"[yellow]The notch could not start ({escape(str(notch.error))}); Jarvis works "
            "without it.[/yellow]"
        )
        return
    app.bus.subscribe(notch.on_event)
    app.services.pointer = notch
    await notch.watch_timers(app.services.reminders.pending)


async def _look_around(runtime: Runtime, notch: Notch) -> None:
    """Music, downloads, appointments, and dropped files in the notch (ADR-185)."""
    from jarvis.notch.around import AroundWatch

    watch = AroundWatch(
        runtime.app.settings.notch, runtime.app.services, notch, runtime.typed, lyrics=None
    )
    loop = asyncio.get_running_loop()

    def pressed(button: str, about: str) -> None:  # both on the window's thread
        loop.call_soon_threadsafe(watch.pressed, button, about)

    def dropped(paths: list[str]) -> None:
        loop.call_soon_threadsafe(watch.dropped, paths)

    notch.on_around(pressed)
    if runtime.app.settings.notch.drop_files:
        notch.on_drop(dropped)
    await watch.watch()


async def _start_voice(
    app: App, console: Console, channel: VoiceChannel, *, wake: bool
) -> tuple[VoiceSession | None, HotkeyListener | None]:
    from jarvis.voice import runner
    from jarvis.voice.audio import has_microphone

    if not await asyncio.to_thread(has_microphone):
        # Not worth loading Whisper for. `keep_trying` looks again, and finds one you plug in.
        log.info("There is no microphone, so Jarvis works without voice for now")
        console.print(
            "[yellow]There is no microphone; Jarvis works without voice for now.[/yellow]"
        )
        return None, None
    session = runner.create_session(app.settings, app, wake_enabled=wake)
    try:
        await runner.prepare(session, app.settings)
    except Exception as exc:  # a broken microphone or model must not take Jarvis down
        log.warning("Voice could not start: %s", exc, exc_info=True)
        console.print(
            f"[yellow]Voice could not start ({escape(str(exc))}); Jarvis works without it.[/yellow]"
        )
        return None, None
    channel.attach(session)
    hotkeys = runner.start_hotkeys(app.settings, session, asyncio.get_running_loop(), console)
    return session, hotkeys


async def _start_ollama(app: App, ollama: Ollama | None) -> bool:
    """Whether the language model answers now. Windows does not always start Ollama with the PC,
    and without it Jarvis only knows its fixed commands (ADR-205)."""
    url = app.settings.llm.active().base_url
    ollama = ollama or Ollama(ollama_root(url))
    if not OLLAMA_HERE.match(url) or not ollama.app.exists():
        return False
    async with httpx.AsyncClient() as http:
        if await ollama.names(http) is not None:
            return False  # it runs, and something else is wrong
        log.info("Ollama is not running, so Jarvis starts it")
        if await ollama.wake(http) is None:
            return False
    _model_ready(app)
    return True


def _model_ready(app: App) -> None:
    app.agent.warm_up_in_background()
    if app.services.semantic is not None:
        once(app.services.semantic.warm(), "the meaning of examples")


def _first_start(runtime: Runtime) -> FirstStart | None:
    """An installed Jarvis has no models yet, and it asks before it fetches them (ADR-182)."""
    app = runtime.app
    assert app.services.prefs is not None  # set by build_app

    def talk() -> str:
        cfg = app.settings.voice
        return how_to_talk(cfg.ptt_hotkey, wake=True, hands_free=False)

    first = FirstStart(
        app.settings,
        app.services.prefs,
        measure(app.settings.data_dir),
        runtime.hub.broadcast,
        model_ready=lambda: _model_ready(app),
        talk=talk,
    )
    if isinstance(app.llm, LLMClient):
        app.llm.excuse = first.excuse
    return first


def _link_phones(runtime: Runtime, console: Console, port: int) -> PhoneLink:
    """This PC for your phone (ADR-184)."""
    from jarvis.link.service import PhoneLink

    app = runtime.app
    assert app.services.prefs is not None  # set by build_app
    say = _announcer(runtime, console)

    def linked(name: str) -> None:
        once(_say_linked(name), "saying that a phone is linked")

    async def _say_linked(name: str) -> None:
        text = f"{name} is linked."
        await app.bus.publish(Announcement(source="phone", text=text))
        await say(text)

    return PhoneLink(
        app,
        app.services.prefs,
        changed=lambda: runtime.hub.broadcast({"type": "phones_changed"}),
        linked=linked,
        show=lambda: ui.open_window(port, "phone"),
    )


def _look_for_updates(runtime: Runtime, icon: Callable[[], Tray | None]) -> asyncio.Task[None]:
    app = runtime.app

    def found() -> None:
        shown = icon()
        if shown is not None:
            shown.show(shown.state)  # the menu item appears

    updates = app.services.updates = Updates(app.settings.data_dir / "updates", found=found)

    async def watch() -> None:
        try:
            if app.settings.updates.check:
                await updates.watch()
            await asyncio.Event().wait()
        finally:
            await updates.close()

    return once(watch(), "updates")


async def _update(runtime: Runtime) -> None:
    """The tray's "Install Jarvis 2.1.0": choosing it is the yes."""
    updates = runtime.app.services.updates
    if updates is None:
        return
    say = runtime.voice.announce if runtime.voice is not None else None
    try:
        text = f"I'll be back in a minute, as version {await updates.install()}."
    except UpdateError as exc:
        text = str(exc)
    if say is not None:
        await say(text)


async def _show_code(runtime: Runtime) -> None:
    """The tray's "Link your phone": choosing it is the yes."""
    link = runtime.app.services.link
    if link is not None:
        try:
            await link.show()
        except Exception as exc:
            log.warning("The phone link could not start: %s", exc)


def _edit_settings() -> None:
    """Your own settings in Notepad, made from the example the first time."""
    file = config_folder() / "local.toml"
    if not file.exists():
        shutil.copyfile(REPO_ROOT / "config" / "local.example.toml", file)
    subprocess.Popen(["notepad.exe", str(file)], close_fds=True)


def _start_tray(
    runtime: Runtime, server: uvicorn.Server, session: VoiceSession | None
) -> Tray | None:
    try:
        from jarvis.tray import Tray
    except ImportError:
        return None

    def quit_jarvis() -> None:
        server.should_exit = True

    updates = runtime.app.services.updates
    icon = Tray(
        loop=asyncio.get_running_loop(),
        stop=runtime.stop,
        quit=quit_jarvis,
        set_muted=session.set_muted if session is not None else None,
        open_chat=lambda: ui.open_window(server.config.port),
        toggle_notes=lambda: _toggle_notes(runtime),
        has_notes=lambda: runtime.app.services.notetaker is not None,
        toggle_hands_free=lambda: _toggle_hands_free(runtime),
        has_hands_free=lambda: runtime.voice is not None and runtime.voice.can_be_hands_free,
        hands_free=session is not None and session.hands_free,
        learn_voice=lambda: _learn_voice(runtime),
        has_voice=lambda: runtime.voice is not None and runtime.app.services.my_voice is not None,
        install_update=lambda: _update(runtime),
        new_version=lambda: updates.newest.version if updates and updates.newest else "",
        edit_settings=_edit_settings,
        link_phone=lambda: _show_code(runtime),
    )
    try:
        icon.start()
    except Exception as exc:  # no tray (a session without a desktop) must not stop Jarvis
        log.warning("The tray icon could not start: %s", exc)
        return None
    runtime.app.bus.subscribe(icon.on_event)
    if session is not None:
        icon.show(session.state)
    return icon


async def _toggle_notes(runtime: Runtime) -> None:
    if runtime.app.services.notetaker is not None:
        await runtime.app.services.notetaker.toggle()


async def _toggle_hands_free(runtime: Runtime) -> None:
    if runtime.voice is not None:
        await runtime.voice.set_hands_free(not runtime.voice.hands_free)


async def _learn_voice(runtime: Runtime) -> None:
    """The same as saying it, with the same question first when a voice is known already."""
    if runtime.app.agent.busy:
        return
    result = await runtime.app.agent.run_turn(LEARN_MY_VOICE, source="tray")
    if runtime.voice is not None and result.text:
        await runtime.voice.announce(result.text)


async def _offer_to_learn(runtime: Runtime, session: VoiceSession) -> None:
    """At the first start: until now anybody in the room can give commands."""
    app = runtime.app
    mine, prefs = app.services.my_voice, app.services.prefs
    if mine is None or mine.known or prefs is None:
        return
    offered = int(prefs.get(OFFERED_VOICE, 0))
    if offered >= OFFERS:
        return
    if not (session.wake_enabled or session.hands_free) or session.state != "idle":
        return
    prefs.set(OFFERED_VOICE, offered + 1)
    with contextlib.suppress(TimeoutError, RuntimeError):
        async with asyncio.timeout(OFFER_S):
            answer = await app.agent.channel.ask(OFFER, ["Yes", "No"])
        if answer:
            prefs.set(OFFERED_VOICE, OFFERS)
        if answer == "Yes" or parse_yes(answer):
            await _learn_voice(runtime)


def _bridge(runtime: Runtime, console: Console) -> BridgeService:
    """Claude Code's questions reach you by voice and through every API client (ADR-051)."""
    web = WebChannel(runtime.hub)
    say = _announcer(runtime, console)

    async def on_page(request: BridgeRequest) -> str | None:
        question, options = page_question(request)
        return await web.ask(question, options)

    async def by_voice(request: BridgeRequest) -> str | None:
        session = runtime.voice
        if session is None:
            raise RuntimeError("voice is not running")
        question = spoken_question(request)
        if request.kind == "permission":
            return await hear_you(
                session, question, lambda said: yes_or_no(said) is True, again=SAY_YES, whose=True
            )
        return await hear_you(session, question, bool)

    async def announce(text: str) -> None:
        log.info("Claude Code: %s", text)
        await say(text)

    return BridgeService(
        runtime.app.settings.bridge,
        [on_page, by_voice],
        announce,
        phone=phone_asker(runtime.app.settings, device=runtime.app.services.phone),
    )


def _speaker(app: App, console: Console) -> Any:
    async def speak(text: str) -> None:
        try:
            await app.services.tts.speak(text)
        except RuntimeError as exc:
            console.print(f"[yellow]{escape(str(exc))}[/yellow]")

    return speak


async def _when_ready(server: uvicorn.Server, console: Console, runtime: Runtime) -> None:
    while not server.started:  # noqa: ASYNC110 (uvicorn exposes no event for this)
        await asyncio.sleep(0.05)
    faulthandler.cancel_dump_traceback_later()
    # Heavy imports and the language model. Any earlier, they would hold up everything above.
    runtime.app.agent.warm_up_in_background()
    if runtime.first is not None and runtime.first.needed:
        ui.open_window(server.config.port)  # the first start, where you say yes
    log.info("Jarvis %s is ready on port %s", __version__, server.config.port)
    lines = [
        f"[bold]Jarvis {__version__}[/bold] is running. Open the chat window with `jarvis ui`, "
        'the tray icon, or by saying "open Jarvis"; or type in a terminal with `jarvis chat`.',
        f"[dim]Local API on {HOST}:{server.config.port}; its token is in the data folder "
        "and changes every time Jarvis starts.[/dim]",
    ]
    voice = runtime.voice
    if voice is not None:
        cfg = runtime.app.settings.voice
        talk = f"Hold {escape(cfg.ptt_hotkey)} to talk"
        if voice.wake_enabled:
            talk += ', or say "Hey Jarvis"'
        if voice.hands_free:
            talk += ", or just say it: hands-free is on"
        lines.append(f"{talk}. {escape(cfg.stop_hotkey)} stops.")
        dictation = runtime.app.settings.dictation
        if dictation.enabled:
            lines.append(
                f"Hold {escape(dictation.hotkey)} to dictate into any app, or tap it to keep your "
                "hands free."
            )
        notes = runtime.app.settings.notes.hotkey
        if notes:
            lines.append(f"Press {escape(notes)} to take notes, and again when you are done.")
    lines.append("Ctrl+C here quits.")
    console.print("\n".join(lines))
