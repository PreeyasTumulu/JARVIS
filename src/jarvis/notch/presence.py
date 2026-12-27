"""The notch in a running Jarvis: events in, frames out, and your clicks back as answers.

The window lives on its own thread, because painting must not hold up the asyncio loop (which is
also listening to the microphone) and a Windows window belongs to the thread that made it. If the
window cannot start or breaks, Jarvis carries on without it: voice, the chat window, and the
terminal still ask every question.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
import uuid
from collections.abc import Callable, Sequence
from typing import Protocol

from PIL import Image

from jarvis.config import NotchSettings
from jarvis.core.channel import ConfirmationRequest
from jarvis.core.events import Event
from jarvis.notch.draw import CANVAS_W, Box, Painter
from jarvis.notch.model import NotchModel, Timer, View
from jarvis.notch.orb import Orb
from jarvis.notch.pointer import GLIDE_S, Pointer
from jarvis.tools.system.reminders import Reminder

log = logging.getLogger(__name__)

MAX_OPTIONS = 4  # more than this does not fit on buttons; the other channels ask instead
IDLE_WAIT_S = 0.25  # how often a hidden notch looks for work
TIMER_ONLY_WAIT_S = 0.25  # a lone countdown changes once a second
TIMER_POLL_S = 2.0


class Window(Protocol):
    """What the notch needs from a window (platform/layered.py, or a fake in tests)."""

    def show(self, image: Image.Image, x: int, y: int) -> None: ...
    def hide(self) -> None: ...
    def set_clickable(self, clickable: bool) -> None: ...
    def pump(self) -> None: ...
    def close(self) -> None: ...


class NotchChannel:
    """Your answers from the notch's buttons, raced against the other channels (ADR-022)."""

    name = "notch"

    def __init__(self, model: NotchModel) -> None:
        self._model = model
        self._waiting: dict[str, tuple[asyncio.Future[str], asyncio.AbstractEventLoop]] = {}
        self.available = False  # set once the window is on screen

    async def _answer(self, card_id: str) -> str:
        if not self.available:
            raise RuntimeError("the notch is not showing")  # drops out of the race
        loop = asyncio.get_running_loop()
        future: asyncio.Future[str] = loop.create_future()
        self._waiting[card_id] = (future, loop)
        try:
            return await future
        finally:
            self._waiting.pop(card_id, None)

    async def confirm(self, request: ConfirmationRequest) -> bool:
        # The card itself comes from the ConfirmationRequested event.
        return await self._answer(request.request_id) == "yes"

    async def ask(self, question: str, options: Sequence[str] | None = None) -> str:
        choices = list(options or [])
        if not 2 <= len(choices) <= MAX_OPTIONS:
            raise RuntimeError("the notch only asks questions with a few options")
        card_id = uuid.uuid4().hex[:12]
        self._model.ask(card_id, question, choices)
        try:
            return choices[int(await self._answer(card_id))]
        finally:
            self._model.close(card_id)

    def press(self, button_id: str) -> None:
        """A click, on the window's thread. The model decides whether it counts."""
        pressed = self._model.pressed(button_id)
        if pressed is None:
            return
        card_id, choice = pressed
        waiting = self._waiting.get(card_id)
        if waiting is not None:
            future, loop = waiting
            loop.call_soon_threadsafe(_settle, future, choice)


def _settle(future: asyncio.Future[str], value: str) -> None:
    if not future.done():
        future.set_result(value)


def make_window(
    name: str,
    size: tuple[int, int],
    on_click: Callable[[int, int], None] | None,
    hide_from_capture: bool,
) -> Window:
    from jarvis.platform.layered import LayeredWindow

    return LayeredWindow(name, *size, on_click=on_click, hide_from_capture=hide_from_capture)


REOPEN_S = 2.0  # after Windows refused to draw it


class Notch:
    def __init__(
        self,
        settings: NotchSettings,
        model: NotchModel,
        channel: NotchChannel,
        *,
        window_factory: Callable[..., Window] = make_window,
        screen: Callable[[], tuple[int, float]] | None = None,
        fullscreen: Callable[[], bool] | None = None,
    ) -> None:
        self._cfg = settings
        self._model = model
        self._channel = channel
        self._factory = window_factory
        self._screen = screen
        self._fullscreen = fullscreen
        self._boxes: dict[str, Box] = {}
        self._pointer: Pointer | None = None
        self._pointer_window: Window | None = None
        self._going: tuple[int, int] | None = None  # where the pointer is asked to go next
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._ready = threading.Event()
        self._thread: threading.Thread | None = None
        self.error: Exception | None = None

    # On the asyncio side

    def start(self) -> bool:
        """Open the window. False (with `error` set) when this desktop cannot show it."""
        self._thread = threading.Thread(target=self._run, name="jarvis-notch", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=5)
        return self._channel.available

    def on_event(self, event: Event) -> None:
        """Event bus subscriber."""
        self._model.on_event(event)
        self._wake.set()

    async def point(self, x: int, y: int) -> None:
        """Send the pointer to a place on the screen, and wait until it is there."""
        if not self._channel.available:
            return
        self._going = (x, y)
        self._wake.set()
        await asyncio.sleep(GLIDE_S)

    async def watch_timers(self, pending: Callable[[], list[Reminder]]) -> None:
        """Keep the countdown bubble in step with the timers you have set."""
        while True:
            try:
                self._model.set_timers(
                    [
                        Timer(item.message, item.created_at, item.due_at)
                        for item in pending()
                        if item.kind == "timer"
                    ]
                )
            except Exception:
                log.debug("Could not read the timers for the notch", exc_info=True)
            await asyncio.sleep(TIMER_POLL_S)

    def close(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=2)

    # On the window's thread

    def _click(self, x: int, y: int) -> None:
        for button_id, (x0, y0, x1, y1) in self._boxes.items():
            if x0 <= x < x1 and y0 <= y < y1:
                self._channel.press(button_id)
                return

    def _look(self) -> tuple[int, float]:
        """The main screen's width in real pixels, and how much Windows enlarges things."""
        if self._screen is not None:
            return self._screen()
        from jarvis.platform import layered

        layered.make_thread_dpi_aware()
        return layered.screen_width(), layered.screen_scale()

    def _busy_screen(self) -> bool:
        if not self._cfg.hide_in_fullscreen:
            return False
        if self._fullscreen is not None:
            return self._fullscreen()
        from jarvis.platform import layered

        return layered.fullscreen_app()

    def _run(self) -> None:
        """Show it, and again on a new screen: a monitor plugged in, or another scaling."""
        worked = False
        while not self._stop.is_set():
            try:
                self._show_on_this_screen()
                worked = True
            except Exception as exc:
                if not worked and not self._ready.is_set():
                    self.error = exc
                    log.warning("The notch could not start: %s", exc, exc_info=True)
                    self._ready.set()
                    return
                log.warning("The notch stopped (%s); showing it again", exc, exc_info=True)
                self._stop.wait(REOPEN_S)

    def _show_on_this_screen(self) -> None:
        """Until it is stopped, or the screen is another one."""
        windows: list[Window] = []
        self._pointer_window = None
        try:
            look = self._look()
            width, scale = look
            scale = self._cfg.scale or scale
            scale = min(scale, width / CANVAS_W)  # a small screen: never wider than it
            painter = Painter(scale)
            window = self._factory(
                "JarvisNotch", painter.size, self._click, self._cfg.hide_from_capture
            )
            windows.append(window)
            self._pointer = Pointer((width // 2, round(34 * scale)), scale)
            self._channel.available = True
            log.info("The notch is showing")
            self._ready.set()
            self._loop(window, painter, (width - painter.size[0]) // 2, look)
        finally:
            self._channel.available = False
            for item in (self._pointer_window, *windows):
                if item is not None:
                    item.close()

    def _loop(self, window: Window, painter: Painter, x: int, look: tuple[int, float]) -> None:
        orb = Orb()
        frame_s = 1 / self._cfg.fps
        last = time.perf_counter()
        checked, busy = 0.0, False
        while not self._stop.is_set():
            now = time.perf_counter()
            dt, last = now - last, now
            window.pump()
            if now - checked > 1.0:
                checked, busy = now, self._busy_screen()
                if self._look() != look:
                    log.info("The screen changed; the notch moves with it")
                    return
            view = self._model.view(time.time())
            if busy and not view.buttons:  # never over a game or a talk, except to ask you
                view = View()
            orb.step(dt, view.state, view.level)
            pointing = self._show_pointer(now, dt)
            if not view.visible and view.timer is None and painter.resting:
                self._boxes = {}
                window.set_clickable(False)
                window.hide()
                self._wait(frame_s if pointing else IDLE_WAIT_S)
                continue
            image, self._boxes = painter.paint(view, orb, dt)
            window.set_clickable(bool(self._boxes))
            window.show(image, x, 0)
            if not view.visible and painter.resting and not pointing:
                self._wait(TIMER_ONLY_WAIT_S)
            else:
                self._stop.wait(max(0.0, frame_s - (time.perf_counter() - now)))

    def _show_pointer(self, now: float, dt: float) -> bool:
        """Draw the pointer while it is out. Its window is made the first time it is needed."""
        pointer = self._pointer
        if pointer is None:
            return False
        if self._going is not None:
            pointer.go(*self._going, now)
            self._going = None
        if not pointer.active(now):
            if self._pointer_window is not None:
                self._pointer_window.hide()
            return False
        if self._pointer_window is None:
            self._pointer_window = self._factory(
                "JarvisPointer", (pointer.side, pointer.side), None, self._cfg.hide_from_capture
            )
        self._pointer_window.show(pointer.paint(now, dt), *pointer.corner(now))
        return True

    def _wait(self, seconds: float) -> None:
        self._wake.wait(seconds)
        self._wake.clear()
