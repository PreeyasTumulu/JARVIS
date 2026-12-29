"""The notch: the orb's shapes, what the model shows, the painter, and clicks as answers."""

from __future__ import annotations

import asyncio
import math
import re
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from PIL import Image

from jarvis.config import NotchSettings
from jarvis.core.channel import ConfirmationRequest, FirstAnswerChannel
from jarvis.core.events import (
    AgentStateChanged,
    Announcement,
    AssistantMessage,
    ConfirmationRequested,
    ConfirmationResolved,
    NotesChanged,
    NotificationsArrived,
    ToolCallFinished,
    ToolCallStarted,
    TranscriptPartial,
    TurnFinished,
    TurnStarted,
    VoiceLevel,
    VoiceStateChanged,
)
from jarvis.notch import demo
from jarvis.notch.draw import MAX_LINES, PillowCanvas, clock_text, font, wrap
from jarvis.notch.model import ARM_S, LOCKED_TEXT, Button, NotchModel, Timer, View
from jarvis.notch.orb import (
    DOTS,
    LOOKS,
    ORBIT_LEAN,
    ORBIT_SPEEDS,
    ORBITS,
    RING_STEP,
    TILT,
    Orb,
    orbit_point,
    sphere_point,
)
from jarvis.notch.presence import CHIP_TRIES, Notch, NotchChannel
from jarvis.notch.scene import Scene
from jarvis.notch.stage import CANVAS_W, MAX_W, Stage, layout
from jarvis.platform.pixels import picture
from tests.conftest import REPO, FakeChannel


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def model(clock: Clock) -> NotchModel:
    return NotchModel(clock)


def request(request_id: str = "r1", summary: str = "Send it to Amma") -> ConfirmationRequest:
    return ConfirmationRequest(request_id, "send_whatsapp", summary, "digest", None, 30)


# The orb


def settle(state: str, level: float = 0.0, seconds: float = 3.0) -> Orb:
    orb = Orb()
    for _ in range(round(seconds * 30)):
        orb.step(1 / 30, state, level)
    return orb


def test_sphere_points_lie_on_the_sphere_and_are_spread_out() -> None:
    points = [sphere_point(i) for i in range(DOTS)]
    assert all(math.isclose(x * x + y * y + z * z, 1, abs_tol=1e-9) for x, y, z in points)
    nearest = min(math.dist(a, b) for i, a in enumerate(points) for b in points[:i])
    assert nearest > 0.2


def test_orbit_points_stay_on_their_orbit() -> None:
    for t in (0.0, 1.7, 40.0):
        for i in range(DOTS):
            assert math.isclose(math.hypot(*orbit_point(i, t)), 1, abs_tol=1e-9)


@pytest.mark.parametrize("state", sorted(LOOKS))
def test_every_state_keeps_its_dots_inside_the_box(state: str) -> None:
    orb = settle(state, level=1.0)
    dots = orb.dots()
    assert len(dots) == DOTS
    assert all(abs(d.x) <= 1.25 and abs(d.y) <= 1.25 and 0 <= d.alpha <= 1 for d in dots)


def test_thinking_leaves_the_sphere_for_the_orbits_and_comes_back() -> None:
    orb = settle("thinking")
    assert orb.weights[1] > 0.99
    for _ in range(90):
        orb.step(1 / 30, "idle")
    assert orb.weights[0] > 0.99


def test_waiting_for_a_yes_shows_a_ring_of_separate_dots() -> None:
    dots = [d for d in settle("confirm").dots() if d.alpha > 0.1]
    assert len(dots) == DOTS // RING_STEP
    radii = [math.hypot(d.x, d.y) for d in dots]
    assert max(radii) - min(radii) < 0.02


def test_a_louder_voice_makes_a_bigger_orb() -> None:
    def spread(level: float) -> float:
        return max(math.hypot(d.x, d.y) for d in settle("listening", level).dots())

    assert spread(1.0) > spread(0.0) * 1.15


def test_the_orb_moves_the_same_at_any_frame_rate() -> None:
    slow, fast = Orb(), Orb()
    for _ in range(15):
        slow.step(1 / 15, "thinking")
    for _ in range(60):
        fast.step(1 / 60, "thinking")
    assert slow.weights == pytest.approx(fast.weights, abs=1e-6)
    assert slow.color == fast.color


def test_a_stalled_frame_does_not_jump() -> None:
    orb = Orb()
    orb.step(60, "listening", 1)
    assert orb.t == pytest.approx(0.1)


def test_there_are_as_many_orbits_as_speeds() -> None:
    assert DOTS % ORBITS == 0
    assert DOTS % RING_STEP == 0


def test_the_phone_draws_the_same_orb() -> None:
    """The Android app has its own copy of the orb's numbers; they must not drift apart."""
    source = (
        REPO / "android/app/src/main/java/io/github/preeyastumulu/jarvis/core/Orb.kt"
    ).read_text(encoding="utf-8")
    names = {
        "IDLE": "idle",
        "LISTENING": "listening",
        "THINKING": "thinking",
        "WORKING": "tool",
        "CONFIRM": "confirm",
        "SPEAKING": "speaking",
        "ERROR": "error",
    }
    rows = re.findall(r"^ {4}([A-Z]+)\(([^)]+)\)[,;]", source, re.MULTILINE)
    assert {name for name, _ in rows} == set(names)
    for name, values in rows:
        sphere, orbits, ring, color, spin, size = (part.strip() for part in values.split(","))
        look = LOOKS[names[name]]
        number = int(color, 16)
        assert (number >> 16, number >> 8 & 0xFF, number & 0xFF) == look.color, name
        assert [float(v) for v in (sphere, orbits, ring, spin, size)] == [
            look.sphere,
            look.orbits,
            look.ring,
            look.spin,
            look.size,
        ], name
    for line in (
        f"DOTS = {DOTS}",
        f"RING_STEP = {RING_STEP}",
        f"LEAN = {ORBIT_LEAN}",
        f"TILT = {TILT}",
        f"doubleArrayOf({', '.join(str(s) for s in ORBIT_SPEEDS)})",
    ):
        assert line in source


# What it shows


def test_nothing_shows_until_something_happens(model: NotchModel) -> None:
    assert not model.view(0).visible


def test_a_spoken_command_from_start_to_finish(model: NotchModel, clock: Clock) -> None:
    model.on_event(VoiceStateChanged("listening"))
    model.on_event(VoiceLevel(0.8))
    model.on_event(TranscriptPartial("what's the"))
    view = model.view(0)
    assert (view.state, view.text, view.level) == ("listening", "what's the", 0.8)

    model.on_event(VoiceStateChanged("transcribing"))
    model.on_event(TurnStarted("t", "what's the weather", "voice"))
    model.on_event(ToolCallStarted("t", "c", "weather", {}, "safe"))
    view = model.view(0)
    assert (view.state, view.label, view.text) == ("tool", "Weather", "what's the weather")
    assert view.level == 0

    model.on_event(ToolCallFinished("t", "c", "weather", "auto", True, "27 degrees", 5))
    model.on_event(AgentStateChanged("t", "think", "thinking"))
    assert model.view(0).state == "thinking"
    model.on_event(AssistantMessage("t", "It's 27 degrees."))
    model.on_event(TurnFinished("t", "ok", 900))
    model.on_event(VoiceStateChanged("speaking"))
    assert (model.view(0).state, model.view(0).text) == ("speaking", "It's 27 degrees.")
    clock.now += 60  # a long answer stays for as long as it is being said
    assert model.view(0).visible
    model.on_event(VoiceStateChanged("idle"))
    clock.now += 2.5
    assert not model.view(0).visible


def test_a_typed_reply_stays_long_enough_to_read_then_goes(model: NotchModel, clock: Clock) -> None:
    model.on_event(TurnStarted("t", "hello", "web"))
    model.on_event(AssistantMessage("t", "x" * 100))
    model.on_event(TurnFinished("t", "ok", 10))
    clock.now += 5
    assert model.view(0).visible
    clock.now += 1
    assert not model.view(0).visible


def test_a_failed_tool_shows_why_but_a_no_is_not_a_failure(model: NotchModel) -> None:
    model.on_event(ToolCallFinished("t", "c", "ring_phone", "auto", False, "Not paired.", 5))
    assert (model.view(0).state, model.view(0).text) == ("error", "Not paired.")
    calm = NotchModel(Clock())
    calm.on_event(ToolCallFinished("t", "c", "ring_phone", "denied", False, "You said no.", 5))
    assert not calm.view(0).visible


def test_stopping_says_so_briefly(model: NotchModel, clock: Clock) -> None:
    model.on_event(TurnStarted("t", "hello", "web"))
    model.on_event(TurnFinished("t", "cancelled", 10))
    assert model.view(0).label == "Stopped"
    clock.now += 2
    assert not model.view(0).visible


def test_notifications_show_how_many_and_never_what(model: NotchModel) -> None:
    model.on_event(NotificationsArrived(2, ("WhatsApp",)))
    assert model.view(0).text == "2 new from WhatsApp"


def test_notifications_do_not_interrupt_a_command(model: NotchModel) -> None:
    model.on_event(TurnStarted("t", "hello", "web"))
    model.on_event(NotificationsArrived(2, ("WhatsApp",)))
    assert model.view(0).text == "hello"


def test_a_question_covers_everything_and_counts_down(model: NotchModel, clock: Clock) -> None:
    model.on_event(TurnStarted("t", "message mom", "voice"))
    model.on_event(ConfirmationRequested("t", request()))
    clock.now += 15
    view = model.view(0)
    assert (view.state, view.text, view.share) == ("confirm", "Send it to Amma", 0.5)
    assert [b.id for b in view.buttons] == ["yes", "no"]
    model.on_event(ConfirmationResolved("t", "r1", "confirmed"))
    assert not model.view(0).buttons


def test_a_card_ignores_clicks_until_you_could_have_read_it(
    model: NotchModel, clock: Clock
) -> None:
    model.on_event(ConfirmationRequested("t", request()))
    assert not model.view(0).armed
    assert model.pressed("yes") is None
    clock.now += ARM_S + 0.01
    assert model.view(0).armed
    assert model.pressed("yes") == ("r1", "yes")
    assert model.pressed("maybe") is None


def test_the_first_question_is_answered_first(model: NotchModel, clock: Clock) -> None:
    model.on_event(ConfirmationRequested("t", request("r1", "First")))
    model.on_event(ConfirmationRequested("t", request("r2", "Second")))
    clock.now += 1
    assert model.pressed("no") == ("r1", "no")
    model.on_event(ConfirmationResolved("t", "r1", "denied"))
    assert model.view(0).text == "Second"
    # It waited behind the first, so you see it only now: a double click must not answer it.
    assert not model.view(0).armed
    assert model.pressed("no") is None
    clock.now += ARM_S + 0.1
    assert model.pressed("no") == ("r2", "no")


def test_a_locked_pc_shows_no_content_and_takes_no_answer(clock: Clock) -> None:
    model = NotchModel(clock, locked=lambda: True)
    model.on_event(Announcement("focus", "Ravi wrote to you"))
    assert model.view(0).text == LOCKED_TEXT
    model.on_event(ConfirmationRequested("t", request()))
    clock.now += 5
    view = model.view(0)
    assert view.text == LOCKED_TEXT
    assert view.buttons == ()
    assert model.pressed("yes") is None


def test_timers_count_down_and_the_soonest_comes_first(model: NotchModel) -> None:
    model.set_timers([Timer("tea", 0, 400), Timer("oven", 0, 200)])
    oven, tea = model.view(wall=50).bubbles
    assert (oven.kind, oven.label, oven.left_s, oven.share) == ("timer", "oven", 150, 0.75)
    assert tea.label == "tea"
    assert [bubble.id for bubble in model.view(wall=250).bubbles] == [tea.id]
    assert model.view(wall=500).bubbles == ()


def test_only_a_few_bubbles_show_and_the_open_microphone_always_does(clock: Clock) -> None:
    model = NotchModel(clock)
    model.set_timers([Timer(str(i), 0, 100 + i) for i in range(5)])
    model.on_event(NotesChanged(True, 0))
    kinds = [bubble.kind for bubble in model.view(wall=30).bubbles]
    assert kinds == ["notes", "timer", "timer"]


def test_timers_can_be_turned_off(clock: Clock) -> None:
    model = NotchModel(clock, show_timers=False)
    model.set_timers([Timer("tea", 0, 400)])
    assert model.view(wall=50).bubbles == ()


def test_a_tool_shows_its_picture_and_then_a_check_mark(model: NotchModel, clock: Clock) -> None:
    model.on_event(TurnStarted("t", "how is the weather", "voice"))
    model.on_event(ToolCallStarted("t", "1", "weather", {}, "allow"))
    clock.now += 5  # for as long as it works
    assert model.view(0).icon == "sun"
    model.on_event(ToolCallFinished("t", "1", "weather", "allow", True, "", 5))
    assert model.view(0).icon == "check"
    clock.now += 2
    assert model.view(0).icon == ""


def test_a_quick_tool_shows_its_picture_long_enough_to_see(model: NotchModel, clock: Clock) -> None:
    model.on_event(TurnStarted("t", "how is the weather", "voice"))
    model.on_event(ToolCallStarted("t", "1", "weather", {}, "allow"))
    model.on_event(ToolCallFinished("t", "1", "weather", "allow", True, "", 5))
    clock.now += 0.5
    assert model.view(0).icon == "sun"
    clock.now += 0.5
    assert model.view(0).icon == "check"


def test_no_check_mark_for_what_failed_or_was_interrupted(model: NotchModel) -> None:
    model.on_event(TurnStarted("t", "how is the weather", "voice"))
    model.on_event(ToolCallStarted("t", "1", "weather", {}, "allow"))
    model.on_event(ToolCallFinished("t", "1", "weather", "allow", False, "No internet.", 5))
    assert model.view(0).icon == ""
    model.on_event(ToolCallStarted("t", "2", "weather", {}, "allow"))
    model.on_event(ToolCallFinished("t", "2", "weather", "allow", True, "", 5))
    model.on_event(VoiceStateChanged("listening"))
    assert model.view(0).icon == ""


def test_a_long_thought_gathers_into_the_orb(model: NotchModel, clock: Clock) -> None:
    model.on_event(VoiceStateChanged("thinking"))
    model.on_event(TurnStarted("t", "what is on my calendar", "voice"))
    assert "calendar" in model.view(0).text
    clock.now += 10
    view = model.view(0)
    assert view.visible
    assert view.state == "thinking"
    assert not view.text
    assert not view.label


# The painter


def test_wrap_fits_and_says_when_it_left_something_out() -> None:
    face = font(15)
    rows = wrap("one two three four five six seven eight nine ten " * 6, face, 200)
    assert len(rows) == MAX_LINES
    assert all(face.getlength(row) <= 200 for row in rows)
    assert rows[-1].endswith("...")
    assert wrap("short", face, 200) == ["short"]


def test_wrap_cuts_a_word_wider_than_the_panel() -> None:
    face = font(15)
    assert all(
        face.getlength(row) <= 120 for row in wrap("https://example.com/" + "a" * 90, face, 120)
    )


@pytest.mark.parametrize("scale", [1.0, 1.25, 2.0])
@pytest.mark.parametrize("sample", demo.SAMPLES)
def test_every_state_paints_inside_the_window(sample: View, scale: float) -> None:
    stage = Stage(scale)
    for _ in range(60):
        scene = stage.step(sample, 1 / 30)
    image = picture(PillowCanvas(stage.size, scale).paint(scene), stage.size)
    box = image.getchannel("A").getbbox()
    assert box is not None
    assert box[0] > 0
    assert box[2] < stage.size[0]
    assert box[3] < stage.size[1]
    assert set(stage.boxes) == {button.id for button in sample.buttons}
    for x0, y0, x1, y1 in stage.boxes.values():
        assert box[0] < x0 < x1 < box[2]
        assert box[1] < y0 < y1 < box[3]


def test_long_options_wrap_instead_of_running_off() -> None:
    buttons = tuple(Button(str(i), f"A rather long option {i}") for i in range(4))
    plan = layout(View("confirm", "Your OK?", "Which one?", buttons, visible=True))
    assert plan.width <= MAX_W
    assert all(box[2] <= MAX_W for *_, box in plan.buttons)
    assert len({box[1] for *_, box in plan.buttons}) > 1


@pytest.mark.parametrize(
    ("seconds", "text"), [(0, "0:00"), (9.2, "0:10"), (754, "12:34"), (3725, "1:02:05")]
)
def test_clock_text(seconds: float, text: str) -> None:
    assert clock_text(seconds) == text


def test_preview_saves_every_state(tmp_path: Path) -> None:
    path = demo.preview(tmp_path / "notch.png", scale=1.0)
    with Image.open(path) as sheet:
        assert sheet.size[0] == (Stage(1.0).size[0] - 2 * 144) * 2


# The window's thread, with a fake window


class FakeWindow:
    def __init__(self, size: tuple[int, int], on_mouse: object, hide_from_capture: bool) -> None:
        self.size, self.on_mouse = size, on_mouse
        self.hide_from_capture = hide_from_capture
        self.shown = 0
        self.mouse: tuple[int, int] | None = None
        self.visible = self.clickable = self.closed = False

    def show(self, image: Image.Image | bytes, x: int, y: int) -> None:
        if isinstance(image, bytes):
            assert len(image) == self.size[0] * self.size[1] * 4
        else:
            assert image.size == self.size
        self.shown += 1
        self.visible = True
        self.x, self.y = x, y

    def hide(self) -> None:
        self.visible = False

    def set_clickable(self, clickable: bool) -> None:
        self.clickable = clickable

    def cursor(self) -> tuple[int, int] | None:
        return self.mouse

    def click(self, box: tuple[int, int, int, int]) -> None:
        """Press and let go in the middle of a button."""
        x, y = (box[0] + box[2]) // 2, (box[1] + box[3]) // 2
        self.on_mouse("down", x, y)  # type: ignore[operator]
        self.on_mouse("up", x, y)  # type: ignore[operator]

    def pump(self) -> None:
        return None

    def close(self) -> None:
        self.closed = True


class FakeCanvas:
    """Draws nothing, and remembers what it was asked to draw."""

    name, fps_limit = "fake", 240

    def __init__(self, size: tuple[int, int], broken: threading.Event | None = None) -> None:
        self.blank = bytes(size[0] * size[1] * 4)
        self.broken, self.closed = broken, False
        self.scene = Scene()

    def paint(self, scene: Scene) -> bytes:
        if self.broken is not None and self.broken.is_set():
            raise OSError("the graphics driver was updated")
        self.scene = scene
        return self.blank

    def close(self) -> None:
        self.closed = True


class Rig:
    """A notch on a fake 1920 pixel screen."""

    def __init__(self, use: str = "", lip: bool = False) -> None:
        self.model = NotchModel(time.monotonic)
        self.channel = NotchChannel(self.model)
        self.windows: list[FakeWindow] = []
        self.canvases: list[FakeCanvas] = []
        self.chips: list[bool] = []
        self.broken = threading.Event()
        self.screen = (1920, 1.0)

        def factory(name: str, size: tuple[int, int], mouse: object, hide: bool) -> FakeWindow:
            self.windows.append(FakeWindow(size, mouse, hide))
            return self.windows[-1]

        def canvas(size: tuple[int, int], scale: float, *, chip: bool) -> FakeCanvas:
            self.chips.append(chip)
            self.canvases.append(FakeCanvas(size, self.broken if chip else None))
            return self.canvases[-1]

        self.notch = Notch(
            NotchSettings(fps=60, lip=lip),
            self.model,
            self.channel,
            window_factory=factory,
            screen=lambda: self.screen,
            screen_use=lambda: use,
            canvas_factory=canvas,
        )

    @property
    def window(self) -> FakeWindow:
        return self.windows[0]

    async def until(self, check: Callable[[], object], seconds: float = 5) -> None:
        deadline = time.monotonic() + seconds
        while not check():
            assert time.monotonic() < deadline, "the notch did not get there"
            await asyncio.sleep(0.01)


async def test_a_click_on_yes_answers_the_question() -> None:
    rig = Rig()
    assert await asyncio.to_thread(rig.notch.start)
    try:
        assert rig.window.hide_from_capture
        ask = asyncio.create_task(
            FirstAnswerChannel(FakeChannel(confirm=None), rig.channel).confirm(request())
        )
        await asyncio.sleep(0)
        rig.notch.on_event(ConfirmationRequested("t", request()))
        await rig.until(lambda: rig.window.clickable)
        assert rig.window.x == (1920 - CANVAS_W) // 2
        rig.window.click((0, 0, 10, 10))
        assert not ask.done()
        rig.window.click(rig.notch._boxes["yes"])
        assert await asyncio.wait_for(ask, 2) is True
        rig.notch.on_event(ConfirmationResolved("t", "r1", "confirmed", "notch"))
        await rig.until(lambda: not rig.window.visible)
        assert not rig.window.clickable
    finally:
        await asyncio.to_thread(rig.notch.close)
    assert rig.window.closed
    assert rig.canvases[0].closed
    assert not rig.channel.available


async def test_a_press_counts_only_when_it_ends_on_the_button_it_began_on() -> None:
    rig = Rig()
    await asyncio.to_thread(rig.notch.start)
    pressed: list[str] = []
    rig.channel.press = pressed.append  # type: ignore[assignment, method-assign]
    try:
        rig.notch.on_event(ConfirmationRequested("t", request()))
        await rig.until(lambda: rig.window.clickable)
        yes, no = rig.notch._boxes["yes"], rig.notch._boxes["no"]
        mouse = rig.window.on_mouse
        mouse("down", yes[0] + 5, yes[1] + 5)  # type: ignore[operator]
        mouse("up", no[0] + 5, no[1] + 5)  # type: ignore[operator]
        mouse("up", yes[0] + 5, yes[1] + 5)  # type: ignore[operator]
        mouse("down", yes[0] + 5, yes[1] + 5)  # type: ignore[operator]
        mouse("lost", 0, 0)  # type: ignore[operator]
        mouse("up", yes[0] + 5, yes[1] + 5)  # type: ignore[operator]
        assert pressed == []
        rig.window.click(yes)
        assert pressed == ["yes"]
    finally:
        await asyncio.to_thread(rig.notch.close)


async def test_a_finger_held_down_does_not_answer_the_next_question() -> None:
    rig = Rig()
    await asyncio.to_thread(rig.notch.start)
    pressed: list[str] = []
    rig.channel.press = pressed.append  # type: ignore[assignment, method-assign]
    try:
        rig.notch.on_event(ConfirmationRequested("t", request("r1")))
        rig.notch.on_event(ConfirmationRequested("t", request("r2")))
        await rig.until(lambda: rig.window.clickable)
        x, y = (rig.notch._boxes["yes"][i] + 5 for i in (0, 1))
        rig.window.on_mouse("down", x, y)  # type: ignore[operator]
        rig.notch.on_event(ConfirmationResolved("t", "r1", "confirmed", "voice"))
        await rig.until(lambda: not rig.window.clickable)
        await rig.until(lambda: rig.window.clickable)  # the second question, in the same place
        rig.window.on_mouse("up", x, y)  # type: ignore[operator]
        assert pressed == []
    finally:
        await asyncio.to_thread(rig.notch.close)


async def test_the_light_around_the_panel_lets_clicks_through() -> None:
    rig = Rig()
    await asyncio.to_thread(rig.notch.start)
    try:
        rig.notch.on_event(ConfirmationRequested("t", request()))
        await rig.until(lambda: rig.window.clickable)
        rig.window.mouse = (5, 5)
        await rig.until(lambda: not rig.window.clickable)
        x0, y0, *_ = rig.notch._boxes["yes"]
        rig.window.mouse = (x0 + 5, y0 + 5)
        await rig.until(lambda: rig.window.clickable)
    finally:
        await asyncio.to_thread(rig.notch.close)


async def test_a_resting_notch_is_not_painted_again() -> None:
    rig = Rig(lip=True)
    await asyncio.to_thread(rig.notch.start)
    try:
        await rig.until(lambda: rig.window.shown)
        await asyncio.sleep(0.2)
        before = rig.window.shown
        await asyncio.sleep(0.6)
        assert rig.window.shown == before
        assert rig.window.visible  # the lip
        rig.notch.on_event(VoiceStateChanged("listening"))
        await rig.until(lambda: rig.window.shown > before + 5)
    finally:
        await asyncio.to_thread(rig.notch.close)


async def test_a_graphics_driver_that_keeps_failing_is_left_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("jarvis.notch.presence.REOPEN_S", 0.01)
    rig = Rig(lip=True)
    rig.broken.set()
    await asyncio.to_thread(rig.notch.start)
    try:
        await rig.until(lambda: rig.windows and rig.windows[-1].shown)
        assert rig.chips == [True] * CHIP_TRIES + [False]
        assert all(canvas.closed for canvas in rig.canvases[:-1])
        assert rig.channel.available
    finally:
        await asyncio.to_thread(rig.notch.close)


async def test_a_question_with_options_returns_the_words() -> None:
    rig = Rig()
    await asyncio.to_thread(rig.notch.start)
    try:
        ask = asyncio.create_task(rig.channel.ask("Which one?", ["PostgreSQL", "SQLite"]))
        await rig.until(lambda: rig.window.clickable)
        rig.window.click(rig.notch._boxes["1"])
        assert await asyncio.wait_for(ask, 2) == "SQLite"
        assert not rig.model.view(0).buttons
    finally:
        await asyncio.to_thread(rig.notch.close)


async def test_the_notch_leaves_open_questions_to_the_other_channels() -> None:
    channel = NotchChannel(NotchModel(time.monotonic))
    channel.available = True
    with pytest.raises(RuntimeError):
        await channel.ask("What should it say?")
    race = FirstAnswerChannel(FakeChannel(answers=["hello"]), channel)
    assert await race.ask("What should it say?") == "hello"


async def test_without_a_window_it_drops_out_of_the_race() -> None:
    channel = NotchChannel(NotchModel(time.monotonic))
    race = FirstAnswerChannel(FakeChannel(confirm=True), channel)
    assert await race.confirm(request()) is True


async def test_over_a_full_screen_game_only_questions_show() -> None:
    rig = Rig(use="game")
    await asyncio.to_thread(rig.notch.start)
    try:
        rig.notch.on_event(Announcement("focus", "Your focus session is over."))
        await asyncio.sleep(0.3)
        assert rig.window.shown == 0
        rig.notch.on_event(ConfirmationRequested("t", request()))
        await rig.until(lambda: rig.window.visible)
    finally:
        await asyncio.to_thread(rig.notch.close)


async def test_the_pointer_travels_to_the_control_and_goes_away() -> None:
    rig = Rig()
    await asyncio.to_thread(rig.notch.start)
    try:
        await rig.notch.point(400, 300)
        await rig.until(lambda: len(rig.windows) == 2 and rig.windows[1].shown > 3)
        pointer = rig.windows[1]
        await rig.until(lambda: abs(pointer.x + pointer.size[0] / 2 - 400) <= 1)
        assert abs(pointer.y + pointer.size[1] / 2 - 300) <= 1
        assert not pointer.clickable
        await rig.until(lambda: not pointer.visible)
    finally:
        await asyncio.to_thread(rig.notch.close)
    assert pointer.closed


async def test_pointing_without_a_window_does_nothing() -> None:
    model = NotchModel(time.monotonic)
    await Notch(NotchSettings(), model, NotchChannel(model)).point(1, 1)


def test_a_desktop_that_cannot_show_it_is_not_an_error() -> None:
    def broken(*_: object) -> FakeWindow:
        raise OSError("no desktop")

    model = NotchModel(time.monotonic)
    channel = NotchChannel(model)
    notch = Notch(
        NotchSettings(), model, channel, window_factory=broken, screen=lambda: (1920, 1.0)
    )
    assert notch.start() is False
    assert isinstance(notch.error, OSError)
    notch.close()


# The real window. CI runs on Windows, so this is where the Win32 side is really exercised.


@pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")
def test_the_real_window_shows_a_picture_and_lets_clicks_through() -> None:
    from jarvis.platform import layered

    window = layered.LayeredWindow("JarvisNotchTest", 64, 32)
    try:
        window.show(Image.new("RGBA", (64, 32), (255, 0, 0, 128)), 0, 0)
        window.pump()
        style = layered.user32.GetWindowLongW(window.hwnd, layered.GWL_EXSTYLE)
        assert style & layered.WS_EX_LAYERED
        assert style & layered.WS_EX_TRANSPARENT
        window.set_clickable(True)
        style = layered.user32.GetWindowLongW(window.hwnd, layered.GWL_EXSTYLE)
        assert not style & layered.WS_EX_TRANSPARENT
        with pytest.raises(ValueError, match="not"):
            window.show(Image.new("RGBA", (10, 10)), 0, 0)
        window.show(bytes(64 * 32 * 4), 0, 0)
        with pytest.raises(ValueError, match="not"):
            window.show(bytes(12), 0, 0)
        window.hide()
    finally:
        window.close()


def test_pixels_are_premultiplied_blue_first() -> None:
    from jarvis.platform.pixels import pixels

    assert pixels(Image.new("RGBA", (1, 1), (200, 100, 50, 128))) == bytes([25, 50, 100, 128])


async def test_the_notch_moves_to_a_new_screen_and_survives_a_hiccup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("jarvis.notch.presence.REOPEN_S", 0.01)
    rig = Rig()
    assert await asyncio.to_thread(rig.notch.start)
    rig.notch.on_event(VoiceStateChanged("listening"))
    try:
        await rig.until(lambda: rig.window.shown)
        rig.screen = (2560, 1.5)  # an external monitor became the main one
        await rig.until(lambda: len(rig.windows) == 2 and rig.windows[1].shown)
        assert rig.windows[0].closed
        assert rig.windows[1].size[0] > rig.windows[0].size[0]
        assert rig.windows[1].x == (2560 - rig.windows[1].size[0]) // 2
        rig.broken.set()
        await rig.until(lambda: len(rig.windows) >= 3)  # it goes on trying, so maybe more
        rig.broken.clear()
        await rig.until(lambda: rig.windows[-1].shown)
        assert rig.windows[1].closed
        assert rig.channel.available
    finally:
        await asyncio.to_thread(rig.notch.close)
    assert rig.windows[-1].closed
    assert not rig.channel.available
