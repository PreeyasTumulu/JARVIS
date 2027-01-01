"""The tray icon: what Jarvis is doing, and quick controls (mic, stop, quit).

pystray runs its own Windows message loop on its own thread. Menu clicks arrive there, so every
action is handed to the asyncio loop with `run_coroutine_threadsafe` or `call_soon_threadsafe`;
state changes come from the event bus and only swap the icon image and tooltip.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Coroutine
from typing import Any

from PIL import Image, ImageDraw

from jarvis.core.events import Event, HandsFreeChanged, NotesChanged, VoiceStateChanged

log = logging.getLogger(__name__)

SIZE = 64
COLORS = {
    "idle": "#4f5bd5",
    "listening": "#c2383a",
    "awaiting_answer": "#c2383a",
    "transcribing": "#a35d00",
    "thinking": "#a35d00",
    "speaking": "#18864b",
    "muted": "#646b7d",
    "off": "#4f5bd5",
    "voice_retry": "#646b7d",
}
LABELS = {
    "idle": "Ready",
    "listening": "Listening",
    "awaiting_answer": "Waiting for your answer",
    "transcribing": "Transcribing",
    "thinking": "Thinking",
    "speaking": "Speaking",
    "muted": "Microphone off",
    "off": "Ready (voice off)",
    "voice_retry": "Voice is not ready yet, retrying",
}


def icon_image(state: str) -> Image.Image:
    """A filled circle in the state's color with a white J."""
    image = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse((2, 2, SIZE - 2, SIZE - 2), fill=COLORS.get(state, COLORS["idle"]))
    # A J drawn from strokes, so no font file is needed.
    white = (255, 255, 255, 255)
    draw.line((40, 16, 40, 40), fill=white, width=7)
    draw.arc((18, 28, 42, 50), start=0, end=180, fill=white, width=7)
    return image


class Tray:
    def __init__(
        self,
        *,
        loop: asyncio.AbstractEventLoop,
        stop: Callable[[], Coroutine[Any, Any, None]],
        quit: Callable[[], None],
        set_muted: Callable[[bool], Coroutine[Any, Any, None]] | None = None,
        open_chat: Callable[[], object] | None = None,
        toggle_notes: Callable[[], Coroutine[Any, Any, None]] | None = None,
        has_notes: Callable[[], bool] = lambda: False,
        toggle_hands_free: Callable[[], Coroutine[Any, Any, None]] | None = None,
        has_hands_free: Callable[[], bool] = lambda: False,
        hands_free: bool = False,
        learn_voice: Callable[[], Coroutine[Any, Any, None]] | None = None,
        has_voice: Callable[[], bool] = lambda: False,
        install_update: Callable[[], Coroutine[Any, Any, None]] | None = None,
        new_version: Callable[[], str] = lambda: "",
        edit_settings: Callable[[], object] | None = None,
        link_phone: Callable[[], Coroutine[Any, Any, None]] | None = None,
    ) -> None:
        self._install_update = install_update
        self._new_version = new_version
        self._edit_settings = edit_settings
        self._link_phone = link_phone
        self._learn_voice = learn_voice
        self._has_voice = has_voice
        self._toggle_hands_free = toggle_hands_free
        self._has_hands_free = has_hands_free
        self._hands_free = hands_free
        self._open_chat = open_chat
        self._toggle_notes = toggle_notes
        self._has_notes = has_notes
        self._taking_notes = False
        self._loop = loop
        self._stop = stop
        self._quit = quit
        self._set_muted = set_muted
        self._state = "idle" if set_muted else "off"
        self._icon: Any = None

    @property
    def state(self) -> str:
        return self._state

    def start(self) -> None:
        import pystray

        menu = pystray.Menu(
            pystray.MenuItem(
                lambda _item: f"Jarvis: {LABELS.get(self._state, self._state)}", None, enabled=False
            ),
            pystray.MenuItem(
                "Microphone",
                self._on_mic,
                checked=lambda _item: self._state != "muted",
                visible=lambda _item: self._set_muted is not None,
            ),
            pystray.MenuItem(
                "Hands-free",
                self._on_hands_free,
                checked=lambda _item: self._hands_free,
                visible=lambda _item: (
                    self._toggle_hands_free is not None and self._has_hands_free()
                ),
            ),
            pystray.MenuItem(
                "Learn my voice",
                self._on_learn_voice,
                visible=lambda _item: self._learn_voice is not None and self._has_voice(),
            ),
            pystray.MenuItem(
                "Take notes",
                self._on_notes,
                checked=lambda _item: self._taking_notes,
                visible=lambda _item: self._toggle_notes is not None and self._has_notes(),
            ),
            pystray.MenuItem(
                "Open Jarvis",
                self._on_open,
                default=True,  # a double click on the icon opens the chat window too
                visible=lambda _item: self._open_chat is not None,
            ),
            pystray.MenuItem("Stop", self._on_stop),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                lambda _item: f"Install Jarvis {self._new_version()}",
                self._on_update,
                visible=lambda _item: (
                    self._install_update is not None and bool(self._new_version())
                ),
            ),
            pystray.MenuItem(
                "Link your phone",
                self._on_link_phone,
                visible=lambda _item: self._link_phone is not None,
            ),
            pystray.MenuItem(
                "Settings file",
                self._on_settings,
                visible=lambda _item: self._edit_settings is not None,
            ),
            pystray.MenuItem("Quit Jarvis", self._on_quit),
        )
        self._icon = pystray.Icon("jarvis", icon_image(self._state), self._title(), menu)
        self._icon.run_detached()
        log.info("Tray icon shown")

    def attach_voice(self, set_muted: Callable[[bool], Coroutine[Any, Any, None]]) -> None:
        """Voice came up after the tray (it was retried): show the Microphone item."""
        self._set_muted = set_muted

    def close(self) -> None:
        if self._icon is not None:
            self._icon.stop()
            self._icon = None

    def on_event(self, event: Event) -> None:
        """Event bus subscriber (on the asyncio loop)."""
        if isinstance(event, VoiceStateChanged):
            self.show(event.state)
        elif isinstance(event, NotesChanged):
            self._taking_notes = event.active
            self.show(self._state)
        elif isinstance(event, HandsFreeChanged):
            self._hands_free = event.active
            self.show(self._state)

    def show(self, state: str) -> None:
        self._state = state
        if self._icon is not None:
            self._icon.icon = icon_image(state)
            self._icon.title = self._title()
            self._icon.update_menu()

    def _title(self) -> str:
        notes = " (taking notes)" if self._taking_notes else ""
        free = " (hands-free)" if self._hands_free and self._state != "muted" else ""
        return f"Jarvis: {LABELS.get(self._state, self._state)}{free}{notes}"

    # Menu actions: these run on pystray's thread.

    def _on_mic(self, _icon: Any = None, _item: Any = None) -> None:
        if self._set_muted is not None:
            muted = self._state != "muted"
            asyncio.run_coroutine_threadsafe(self._set_muted(muted), self._loop)

    def _on_notes(self, _icon: Any = None, _item: Any = None) -> None:
        if self._toggle_notes is not None:
            asyncio.run_coroutine_threadsafe(self._toggle_notes(), self._loop)

    def _on_hands_free(self, _icon: Any = None, _item: Any = None) -> None:
        if self._toggle_hands_free is not None:
            asyncio.run_coroutine_threadsafe(self._toggle_hands_free(), self._loop)

    def _on_learn_voice(self, _icon: Any = None, _item: Any = None) -> None:
        if self._learn_voice is not None:
            asyncio.run_coroutine_threadsafe(self._learn_voice(), self._loop)

    def _on_update(self, _icon: Any = None, _item: Any = None) -> None:
        if self._install_update is not None:
            asyncio.run_coroutine_threadsafe(self._install_update(), self._loop)

    def _on_open(self, _icon: Any = None, _item: Any = None) -> None:
        self._open(self._open_chat, "the chat window")

    def _on_link_phone(self, _icon: Any = None, _item: Any = None) -> None:
        if self._link_phone is not None:
            asyncio.run_coroutine_threadsafe(self._link_phone(), self._loop)

    def _on_settings(self, _icon: Any = None, _item: Any = None) -> None:
        self._open(self._edit_settings, "the settings file")

    @staticmethod
    def _open(what: Callable[[], object] | None, name: str) -> None:
        if what is not None:
            try:
                what()
            except Exception:
                log.warning("Could not open %s", name, exc_info=True)

    def _on_stop(self, _icon: Any = None, _item: Any = None) -> None:
        asyncio.run_coroutine_threadsafe(self._stop(), self._loop)

    def _on_quit(self, _icon: Any = None, _item: Any = None) -> None:
        self._loop.call_soon_threadsafe(self._quit)
