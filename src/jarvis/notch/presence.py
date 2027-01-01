"""The notch in a running Jarvis: events in, frames out, and your clicks back as answers.

The window lives on its own thread, because painting must not hold up the asyncio loop (which is
also listening to the microphone) and a Windows window belongs to the thread that made it. If the
window cannot start or breaks, Jarvis carries on without it: voice, the chat window, and the
terminal still ask every question.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import Protocol, TypeVar

from PIL import Image

from jarvis.config import NotchSettings
from jarvis.core.channel import ConfirmationRequest
from jarvis.core.events import Event
from jarvis.notch.draw import make_canvas
from jarvis.notch.edge import Edge, LightCanvas, Panel, make_edge_canvas
from jarvis.notch.hello import OVER, Hello, darkness
from jarvis.notch.model import (
    JOIN,
    PRESSED,
    SHOW,
    SKIP,
    UNDO,
    Around,
    NotchModel,
    Offer,
    Timer,
    View,
)
from jarvis.notch.pointer import SIDE, Flyer
from jarvis.notch.scene import Canvas, Scene
from jarvis.notch.stage import CANVAS_W, Box, Stage
from jarvis.tools.system.reminders import Reminder

log = logging.getLogger(__name__)
T = TypeVar("T")

MAX_OPTIONS = 4  # more than this does not fit on buttons; the other channels ask instead
IDLE_WAIT_S = 0.25  # how often a notch at rest looks for work; a lone countdown needs no more
FAST_SCREEN = 100  # a screen quicker than this gets every second picture, which is still even
CHIP_TRIES = 3  # after the graphics chip failed this often in a row, Pillow draws
CHIP_FINE_S = 60.0  # it worked this long, so the next failure is not "in a row"
TIMER_POLL_S = 2.0
STAYS_OUT_S = 1.6  # with nothing more to do out there, the orb flies home


class Window(Protocol):
    """What the notch needs from a window (platform/layered.py, or a fake in tests)."""

    def show(self, image: Image.Image | bytes, x: int, y: int) -> None: ...
    def hide(self) -> None: ...
    def fade(self, share: float) -> None: ...
    def set_clickable(self, clickable: bool) -> None: ...
    def cursor(self) -> tuple[int, int] | None: ...
    def take_files(self, on_drop: Callable[[list[str]], None]) -> None: ...
    def files_over(self) -> bool: ...
    def pump(self) -> None: ...
    def close(self) -> None: ...


class NotchChannel:
    """Your answers from the notch's buttons, raced against the other channels (ADR-022)."""

    name = "notch"

    def __init__(self, model: NotchModel) -> None:
        self._model = model
        self._waiting: dict[str, tuple[asyncio.Future[str], asyncio.AbstractEventLoop]] = {}
        self.available = False  # set once the window is on screen
        # The Undo button, with the id of the turn it takes back. Called on the window's thread.
        self.on_undo: Callable[[str], None] | None = None
        self.on_skip: Callable[[], None] | None = None  # no more of the first minute, please
        # What else can be pressed (around.py): what it is, and what that is about.
        self.on_around: Callable[[str, str], None] | None = None
        self.on_drop: Callable[[list[str]], None] | None = None  # files dropped on the notch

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
        if pressed is not None:
            self.answer(*pressed)

    def answer(self, card_id: str, choice: str) -> None:
        if choice == UNDO.id:
            if self.on_undo is not None:
                self.on_undo(card_id)
            return
        if choice == SKIP.id and card_id == "guide":
            if self.on_skip is not None:
                self.on_skip()
            return
        if choice in (SHOW.id, JOIN.id, PRESSED) and card_id not in self._waiting:
            if self.on_around is not None:
                self.on_around(choice, card_id)
            return
        waiting = self._waiting.get(card_id)
        if waiting is not None:
            future, loop = waiting
            loop.call_soon_threadsafe(_settle, future, choice)


def _settle(future: asyncio.Future[T], value: T) -> None:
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


def _inside(spot: tuple[int, int], box: Box) -> bool:
    return box[0] <= spot[0] < box[2] and box[1] <= spot[1] < box[3]


REOPEN_S = 2.0  # after Windows refused to draw it
WELCOME_S = 1.9  # the light runs around the screen once and goes, at the end of the hello
BUSY = ("listening", "thinking", "tool", "confirm", "error")  # the hello gets out of the way


@dataclass
class _Greeting:
    """The first hello while it plays (notch/hello.py)."""

    done: Callable[[bool], None]  # called on the window's thread: was there anything to see
    hello: Hello | None = None
    windows: tuple[Window, ...] = ()  # the dark, and the orb with its words
    canvas: Canvas | None = None

    def close(self) -> None:
        for window in self.windows:
            window.close()
        if self.canvas is not None:
            self.canvas.close()
        self.done(self.hello is not None)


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
        light_factory: Callable[..., LightCanvas | None] = make_edge_canvas,
        height: Callable[[], int] | None = None,
    ) -> None:
        self._cfg = settings
        self._model = model
        self._channel = channel
        self._factory = window_factory
        self._screen = screen
        self._screen_use = screen_use
        self._canvas = canvas_factory
        self._light_canvas = light_factory
        self._height = height
        self._edge: Edge | None = None  # the light around the screen
        self._chip_failed, self._chip_since = 0, 0.0
        self._held = ""  # the button the mouse went down on
        self._boxes: dict[str, Box] = {}
        self._flyer: Flyer | None = None  # the orb out of the notch
        self._out: tuple[Window, Canvas] | None = None  # what it is drawn with
        self._orders: deque[Callable[[Flyer], None]] = deque()  # what it is asked to do next
        self._back_at = 0.0  # when it goes home, unless something else comes up
        self._greeting: _Greeting | None = None
        self._welcome_until = 0.0
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._ready = threading.Event()
        self._thread: threading.Thread | None = None
        self.error: Exception | None = None
        self.width = 0  # of its window, once that is there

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

    @property
    def buttons(self) -> dict[str, Box]:
        """The buttons that take clicks now, in pixels of its window, which hangs in the middle of
        the top edge. For scripts/windows_check.py, which presses them."""
        return dict(self._boxes)

    # The orb, for the tools that work in an app (services.Pointing)

    async def point(self, x: int, y: int) -> None:
        """Send the orb to a place on the screen, and wait until it is there."""
        flyer = self._flyer
        if flyer is None or not self._channel.available:
            return
        flight = flyer.flight_s(x, y)
        self._order(lambda out: out.go(x, y), flight)
        await asyncio.sleep(flight)

    def tap(self) -> None:
        self._order(lambda out: out.tap())

    def ride(self, x: int, seconds: float) -> None:
        self._order(lambda out: out.ride(x, seconds), seconds)

    async def greet(self) -> bool:
        """Play the first hello over the whole screen (ADR-175). False when it cannot be seen now:
        a film or a game is on, or there is no notch."""
        if self._greeting is not None or not self._channel.available:
            return False
        loop = asyncio.get_running_loop()
        seen: asyncio.Future[bool] = loop.create_future()

        def done(shown: bool) -> None:
            with contextlib.suppress(RuntimeError):  # Jarvis is closing
                loop.call_soon_threadsafe(_settle, seen, shown)

        self._greeting = _Greeting(done)
        self._wake.set()
        try:
            async with asyncio.timeout(OVER + 10):
                return await seen
        except TimeoutError:
            return False

    def _order(self, what: Callable[[Flyer], None], lasts: float = 0.0) -> None:
        self._back_at = time.perf_counter() + lasts + STAYS_OUT_S
        self._orders.append(what)
        self._wake.set()

    def on_undo(self, undo: Callable[[str], None]) -> None:
        """What the Undo button does, with the turn's id. Called on the window's thread."""
        self._channel.on_undo = undo

    def on_skip(self, skip: Callable[[], None]) -> None:
        """What Skip does, in the first minute. Called on the window's thread."""
        self._channel.on_skip = skip

    def on_around(self, pressed: Callable[[str, str], None]) -> None:
        """What a click on the music, a file, or an appointment does. On the window's thread."""
        self._channel.on_around = pressed

    def on_drop(self, dropped: Callable[[list[str]], None]) -> None:
        """What happens with files dropped on the notch. Called on the window's thread."""
        self._channel.on_drop = dropped

    def show_around(self, around: Around) -> None:
        """What goes on around Jarvis, once a second."""
        self._model.set_around(around)

    def tell(self, label: str, text: str, icon: str = "", offer: Offer | None = None) -> None:
        self._model.tell(label, text, icon, offer)
        self._wake.set()

    async def ask(self, question: str, choices: list[str]) -> str:
        """A question with buttons, in the notch only. RuntimeError when it cannot be seen."""
        return await self._channel.ask(question, choices)

    def _dropped(self, paths: list[str]) -> None:
        if self._channel.on_drop is not None:
            self._channel.on_drop(paths)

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
        under = self._button_at((x, y))
        if kind == "down":
            self._held = under
            return
        held, self._held = self._held, ""
        if kind == "up" and held and held == under:
            self._channel.press(held)

    def _button_at(self, spot: tuple[int, int] | None) -> str:
        if spot is None:
            return ""
        return next((key for key, box in self._boxes.items() if _inside(spot, box)), "")

    def _look(self) -> tuple[int, float]:
        """The main screen's width in real pixels, and how much Windows enlarges things."""
        if self._screen is not None:
            return self._screen()
        from jarvis.platform import layered

        layered.make_thread_dpi_aware()
        return layered.screen_width(), layered.screen_scale()

    def _tall(self) -> int:
        """The main screen's height in real pixels; 0 without one, and then no light around it."""
        if self._height is not None:
            return self._height()
        if self._screen is not None:
            return 0
        from jarvis.platform import layered

        return layered.screen_height()

    def _make_edge(self, width: int, height: int, scale: float) -> Edge | None:
        if not (self._cfg.edge_light and self._cfg.graphics and height):
            return None
        return Edge(
            (width, height),
            scale,
            lambda name, size: self._factory(name, size, None, self._cfg.hide_from_capture),
            self._light_canvas,
        )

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
        self._out = None
        self._orders.clear()
        try:
            look = self._look()
            width, scale = look
            height = self._tall()
            self._edge = self._make_edge(width, height, scale)
            scale = self._cfg.scale or scale
            scale = min(scale, width / CANVAS_W)  # a small screen: never wider than it
            lip = self._cfg.lip and not self._use()
            stage = Stage(scale, lip=lip, calm=self._calm())
            window = self._factory(
                "JarvisNotch", stage.size, self._mouse, self._cfg.hide_from_capture
            )
            windows.append(window)
            if self._cfg.drop_files:
                window.take_files(self._dropped)
            self.width = stage.size[0]
            chip = self._cfg.graphics and self._chip_failed < CHIP_TRIES
            canvas = self._canvas(stage.size, scale, chip=chip)
            self._chip_since = time.monotonic()
            x = (width - stage.size[0]) // 2

            def home() -> tuple[float, float]:
                at = stage.orb_at()
                return x + at[0], at[1]

            self._flyer = Flyer(home, scale)
            self._channel.available = True
            log.info("The notch is showing")
            self._ready.set()
            self._loop(window, stage, self._flyer, canvas, x, (look, height))
        finally:
            self._channel.available = False
            self._end_greeting()
            self._boxes, self._held, self._flyer = {}, "", None
            if self._edge is not None:
                self._edge.close()
                self._edge = None
            if canvas is not None:
                canvas.close()
            if self._out is not None:
                windows.append(self._out[0])
                self._out[1].close()
            for item in windows:
                item.close()

    def _loop(
        self,
        window: Window,
        stage: Stage,
        flyer: Flyer,
        canvas: Canvas,
        x: int,
        look: tuple[tuple[int, float], int],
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
                stage.calm = flyer.calm = self._calm()
                if self._edge is not None:
                    self._edge.glow.calm = stage.calm
                if (self._look(), self._tall()) != look:
                    log.info("The screen changed; the notch moves with it")
                    return
            over = self._channel.on_drop is not None and window.files_over()
            self._model.drop_here(over)
            mouse = window.cursor() if self._boxes else None
            if mouse is not None and _inside(mouse, stage.panel()):
                self._model.stay()
            # Off the button is letting go of it, also with the mouse still down.
            on_it = self._held if self._button_at(mouse) == self._held else ""
            full = self._model.hold(on_it)
            view = self._model.view(time.time())
            if full is not None:
                self._channel.answer(*full)
            # Never over a game or a talk, except to ask you.
            if use == "game" and self._cfg.hide_in_fullscreen and view.state != "confirm":
                view = View()
            elif use:  # a film: what you asked for stays, the rest would only be in the way
                mine = tuple(b for b in view.bubbles if b.kind not in ("song", "job", "event"))
                view = replace(view, bubbles=mine)
            pointing = self._fly(flyer, stage, view, now, dt)
            scene = stage.step(replace(view, away=flyer.out), dt, mouse, self._held)
            self._boxes = stage.boxes
            if self._held not in self._boxes:
                self._held = ""  # another question came: this press was not meant for it
            if stage.empty:
                window.set_clickable(False)
                window.hide()
                drawn = None
            elif scene != drawn:
                window.set_clickable(over or self._takes_clicks(stage, mouse))
                window.show(self._paint(canvas, scene), x, 0)
                drawn = scene
            greeting = self._greet_on(stage, view, look, dt, not use)
            shining = self._shine(stage, view, x, dt, not use)
            if stage.still and not pointing and not shining and not greeting:
                if self._edge is not None:
                    self._edge.prepare()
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
        on_bubble = any(_inside(mouse, box) for key, box in stage.boxes.items() if PRESSED in key)
        return on_bubble or _inside(mouse, stage.panel())

    def _paint(self, canvas: Canvas, scene: Scene) -> bytes:
        try:
            return canvas.paint(scene)
        except OSError:
            # A new driver, or the chip was taken away: start over.
            fine = time.monotonic() - self._chip_since > CHIP_FINE_S
            self._chip_failed = 1 if fine else self._chip_failed + 1
            raise

    def _fly(self, flyer: Flyer, stage: Stage, view: View, now: float, dt: float) -> bool:
        """Draw the orb while it is out. Its window is made the first time it is needed."""
        while self._orders:
            self._orders.popleft()(flyer)
        if not flyer.out:
            return False
        # Home for whatever it has to say or ask, and when nothing more comes up out there.
        if view.state not in ("tool", "thinking") or now > self._back_at:
            flyer.go_home()
        landed = flyer.landed
        flyer.step(min(dt, 0.05))
        if self._out is None:
            window = self._factory("JarvisOrb", flyer.size, None, self._cfg.hide_from_capture)
            chip = self._cfg.graphics and self._chip_failed < CHIP_TRIES
            self._out = window, self._canvas(flyer.size, flyer.size[0] / SIDE, chip=chip)
        window, canvas = self._out
        if flyer.landed != landed:
            window.hide()
            stage.welcome()
            return False
        window.show(self._paint(canvas, flyer.scene()), *flyer.corner())
        return True

    def _shine(self, stage: Stage, view: View, x: int, dt: float, allowed: bool) -> bool:
        """The light around the screen. Never around a film, a game, or a talk."""
        if self._edge is None:
            return False
        left, _, right, bottom = stage.panel()
        panel = Panel(x + left, -bottom, x + right, bottom)  # it hangs from above the screen
        state = "listening" if time.monotonic() < self._welcome_until else view.state
        return self._edge.step(min(dt, 0.05), state, view.level, panel, allowed)

    def _greet_on(
        self,
        stage: Stage,
        view: View,
        look: tuple[tuple[int, float], int],
        dt: float,
        allowed: bool,
    ) -> bool:
        """The next picture of the first hello, over everything."""
        greeting = self._greeting
        if greeting is None:
            return False
        (width, _), height = look
        try:
            if greeting.hello is None:
                if not (allowed and height) or view.state in BUSY:
                    self._end_greeting()
                    return False
                self._open_greeting(greeting, (width, height), stage)
                dt = 0.0
            hello = greeting.hello
            assert hello is not None
            assert greeting.canvas is not None
            if view.state in BUSY:
                hello.leave()
            home = hello.home
            hello.step(min(dt, 0.05))
            if hello.home and not home:
                self._welcome_until = time.monotonic() + WELCOME_S
            if hello.over:
                self._end_greeting()
                return False
            dark, window = greeting.windows
            dark.fade(hello.dark)
            picture = greeting.canvas.paint(hello.scene())
            window.show(picture, (width - hello.size[0]) // 2, 0)
        except Exception:
            log.warning("The first hello could not be shown", exc_info=True)
            self._end_greeting()
            return False
        return True

    def _open_greeting(self, greeting: _Greeting, screen: tuple[int, int], stage: Stage) -> None:
        hello = Hello(screen, stage.scale, calm=stage.calm)
        for name, size in (("JarvisDark", screen), ("JarvisHello", hello.size)):
            window = self._factory(name, size, None, self._cfg.hide_from_capture)
            greeting.windows += (window,)
        chip = self._cfg.graphics and self._chip_failed < CHIP_TRIES
        greeting.canvas = self._canvas(hello.size, stage.scale, chip=chip)
        dark = greeting.windows[0]
        dark.fade(0)
        dark.show(darkness(screen), 0, 0)
        greeting.hello = hello

    def _end_greeting(self) -> None:
        greeting, self._greeting = self._greeting, None
        if greeting is not None:
            greeting.close()

    def _wait(self, seconds: float) -> None:
        self._wake.wait(seconds)
        self._wake.clear()
