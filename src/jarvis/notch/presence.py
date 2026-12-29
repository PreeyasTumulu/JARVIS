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
from jarvis.notch.draw import make_canvas
from jarvis.notch.model import NotchModel, Timer, View
from jarvis.notch.pointer import GLIDE_S, Pointer
from jarvis.notch.scene import Canvas, Scene
from jarvis.notch.stage import CANVAS_W, Box, Stage
from jarvis.tools.system.reminders import Reminder

log = logging.getLogger(__name__)

MAX_OPTIONS = 4  # more than this does not fit on buttons; the other channels ask instead
IDLE_WAIT_S = 0.25  # how often a notch at rest looks for work; a lone countdown needs no more
FAST_SCREEN = 100  # a screen quicker than this gets every second picture, which is still even
CHIP_TRIES = 3  # after the graphics chip failed this often in a row, Pillow draws
CHIP_FINE_S = 60.0  # it worked this long, so the next failure is not "in a row"
TIMER_POLL_S = 2.0


class Window(Protocol):
    """What the notch needs from a window (platform/layered.py, or a fake in tests)."""

    def show(self, image: Image.Image | bytes, x: int, y: int) -> None: ...
    def hide(self) -> None: ...
    def set_clickable(self, clickable: bool) -> None: ...
    def cursor(self) -> tuple[int, int] | None: ...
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
    on_mouse: Callable[[str, int, int], None] | None,
    hide_from_capture: bool,
) -> Window:
    from jarvis.platform.layered import LayeredWindow

    return LayeredWindow(name, *size, on_mouse=on_mouse, hide_from_capture=hide_from_capture)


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
        screen_use: Callable[[], str] | None = None,
        canvas_factory: Callable[..., Canvas] = make_canvas,
    ) -> None:
        self._cfg = settings
        self._model = model
        self._channel = channel
        self._factory = window_factory
        self._screen = screen
        self._screen_use = screen_use
        self._canvas = canvas_factory
        self._chip_failed, self._chip_since = 0, 0.0
        self._held = ""  # the button the mouse went down on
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

    def _mouse(self, kind: str, x: int, y: int) -> None:
        """A press counts when it starts and ends on the same button, like everywhere else."""
        under = next(
            (
                button_id
                for button_id, (x0, y0, x1, y1) in self._boxes.items()
                if x0 <= x < x1 and y0 <= y < y1
            ),
            "",
        )
        if kind == "down":
            self._held = under
            return
        held, self._held = self._held, ""
        if kind == "up" and held and held == under:
            self._channel.press(held)

    def _look(self) -> tuple[int, float]:
        """The main screen's width in real pixels, and how much Windows enlarges things."""
        if self._screen is not None:
            return self._screen()
        from jarvis.platform import layered

        layered.make_thread_dpi_aware()
        return layered.screen_width(), layered.screen_scale()

    def _use(self) -> str:
        """What fills the screen: "game", "film", or nothing."""
        if self._screen_use is not None:
            return self._screen_use()
        from jarvis.platform import layered

        return layered.screen_use()

    def _calm(self) -> bool:
        if self._cfg.motion != "windows" or self._screen is not None:
            return self._cfg.motion == "calm"
        from jarvis.platform import layered

        return not layered.animations_on()

    def _frame_s(self, canvas: Canvas) -> float:
        fps = self._cfg.fps
        if not fps and self._screen is None:
            from jarvis.platform import layered

            fps = layered.refresh_rate()
            fps = fps // 2 if fps > FAST_SCREEN else fps
        return 1 / min(fps or 60, canvas.fps_limit)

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
        canvas: Canvas | None = None
        self._pointer_window = None
        try:
            look = self._look()
            width, scale = look
            scale = self._cfg.scale or scale
            scale = min(scale, width / CANVAS_W)  # a small screen: never wider than it
            lip = self._cfg.lip and not self._use()
            stage = Stage(scale, lip=lip, calm=self._calm())
            window = self._factory(
                "JarvisNotch", stage.size, self._mouse, self._cfg.hide_from_capture
            )
            windows.append(window)
            chip = self._cfg.graphics and self._chip_failed < CHIP_TRIES
            canvas = self._canvas(stage.size, scale, chip=chip)
            self._chip_since = time.monotonic()
            self._pointer = Pointer((width // 2, round(34 * scale)), scale)
            self._channel.available = True
            log.info("The notch is showing")
            self._ready.set()
            self._loop(window, stage, canvas, (width - stage.size[0]) // 2, look)
        finally:
            self._channel.available = False
            self._boxes, self._held = {}, ""
            if canvas is not None:
                canvas.close()
            for item in (self._pointer_window, *windows):
                if item is not None:
                    item.close()

    def _loop(
        self, window: Window, stage: Stage, canvas: Canvas, x: int, look: tuple[int, float]
    ) -> None:
        frame_s = self._frame_s(canvas)
        last = time.perf_counter()
        checked, use = 0.0, ""
        drawn: Scene | None = None
        while not self._stop.is_set():
            now = time.perf_counter()
            dt, last = now - last, now
            window.pump()
            if now - checked > 1.0:
                checked, use = now, self._use()
                stage.lip = self._cfg.lip and not use
                stage.calm = self._calm()
                if self._look() != look:
                    log.info("The screen changed; the notch moves with it")
                    return
            view = self._model.view(time.time())
            # Never over a game or a talk, except to ask you.
            if use == "game" and self._cfg.hide_in_fullscreen and not view.buttons:
                view = View()
            mouse = window.cursor() if self._boxes else None
            scene = stage.step(view, dt, mouse, self._held)
            self._boxes = stage.boxes
            if self._held not in self._boxes:
                self._held = ""  # another question came: this press was not meant for it
            pointing = self._show_pointer(now, dt)
            if stage.empty:
                window.set_clickable(False)
                window.hide()
                drawn = None
            elif scene != drawn:
                window.set_clickable(self._takes_clicks(stage, mouse))
                window.show(self._paint(canvas, scene), x, 0)
                drawn = scene
            if stage.still and not pointing:
                self._wait(IDLE_WAIT_S)
                last = time.perf_counter()  # what starts now starts at its beginning
            else:
                # Not Event.wait, which on Windows only wakes up about 64 times a second.
                time.sleep(max(0.0, frame_s - (time.perf_counter() - now)))

    @staticmethod
    def _takes_clicks(stage: Stage, mouse: tuple[int, int] | None) -> bool:
        """While there are buttons, but not on the light around the panel: to Windows that is part
        of the window too, and a click there is meant for the app below."""
        if not stage.boxes:
            return False
        if mouse is None:  # somewhere else, or a finger, which shows up only when it lands
            return True
        x0, y0, x1, y1 = stage.panel()
        return x0 <= mouse[0] < x1 and y0 <= mouse[1] < y1

    def _paint(self, canvas: Canvas, scene: Scene) -> bytes:
        try:
            return canvas.paint(scene)
        except OSError:
            # A new driver, or the chip was taken away: start over.
            fine = time.monotonic() - self._chip_since > CHIP_FINE_S
            self._chip_failed = 1 if fine else self._chip_failed + 1
            raise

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
