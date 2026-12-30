"""How the notch moves and how it is drawn: springs, the stage, the pictures, and Direct3D."""

from __future__ import annotations

import itertools
import math
import sys
from collections.abc import Iterator

import pytest

from jarvis.notch.draw import PillowCanvas, make_canvas
from jarvis.notch.icons import ICONS, TOOL_ICONS, points
from jarvis.notch.model import Bubble, Button, View
from jarvis.notch.motion import Spring, share, towards
from jarvis.notch.orb import DOTS, ICON_SIZE, Orb
from jarvis.notch.scene import Blob, Canvas, Mark, Scene, Word
from jarvis.notch.stage import AWAY, BALL, TOP, Stage, layout
from jarvis.platform.pixels import picture
from jarvis.tools.catalog import build_registry

HELLO = View("done", "Jarvis", "Two meetings. The first is at ten.", visible=True)
LISTENING = View("listening", "Listening", "what have I got", level=0.5, visible=True)
YES_NO = (Button("yes", "Yes", primary=True), Button("no", "No"))
CARD = View("confirm", "Your OK?", "Send it?", YES_NO, armed=True, share=0.5, visible=True)
OVEN = Bubble("oven", "timer", "oven", 200, 0.5)
TEA = Bubble("tea", "timer", "tea", 300, 0.5)
NOTES = Bubble("notes", "notes", "Taking notes", 60)


def play(stage: Stage, view: View, seconds: float, fps: int = 60, **more: object) -> Scene:
    for _ in range(round(seconds * fps)):
        scene = stage.step(view, 1 / fps, **more)  # type: ignore[arg-type]
    return scene


# Springs


def test_a_spring_arrives_and_stops() -> None:
    spring = Spring(0, 0.3, 0.8)
    spring.go(100)
    for _ in range(120):
        spring.step(1 / 60)
    assert spring.still
    assert spring.value == 100


@pytest.mark.parametrize("damping", [0.6, 1.0])
def test_a_spring_is_the_same_at_any_frame_rate(damping: float) -> None:
    slow, fast = Spring(0, 0.3, damping), Spring(0, 0.3, damping)
    slow.go(100)
    fast.go(100)
    for _ in range(6):
        slow.step(1 / 30)
    for _ in range(48):
        fast.step(1 / 240)
    assert slow.value == pytest.approx(fast.value, abs=1e-6)
    assert slow.speed == pytest.approx(fast.speed, abs=1e-6)


def test_a_spring_that_is_sent_back_keeps_its_speed() -> None:
    spring = Spring(0, 0.3, 0.8)
    spring.go(100)
    for _ in range(4):
        spring.step(1 / 60)
    before, speed = spring.value, spring.speed
    spring.go(0)
    assert (spring.value, spring.speed) == (before, speed)
    assert spring.step(1 / 240) > before  # still going the old way for a moment


def test_share_and_towards_stay_in_their_range() -> None:
    assert [share(value, 10, 20) for value in (0, 15, 40)] == [0, 0.5, 1]
    value = 0.0
    for _ in range(100):
        value = towards(value, 1.0, 1 / 30, 12)
        assert 0 <= value <= 1
    assert value == 1.0


# Opening and closing


@pytest.mark.parametrize("scale", [1.0, 1.25, 1.5, 2.0])
def test_the_panel_settles_in_the_middle_on_whole_pixels(scale: float) -> None:
    stage = Stage(scale)
    play(stage, HELLO, 2)
    x0, y0, x1, _ = stage.panel()
    assert x0 + x1 == pytest.approx(stage.size[0], abs=1)
    assert y0 == round(TOP * scale)
    main = stage._main
    for edge in (main.left, main.top.value, main.w.value, main.h.value):
        assert edge * scale == pytest.approx(round(edge * scale), abs=1e-6)


def test_it_opens_and_closes_quickly() -> None:
    stage = Stage()
    play(stage, View(), 0.2)
    width = layout(HELLO, stage._measure).width
    play(stage, HELLO, 0.25)
    assert stage._main.w.value > width * 0.9
    assert stage._main.top.value > 0
    play(stage, HELLO, 2)
    play(stage, View(), 0.25)
    assert stage._main.top.value < -BALL * 0.8  # out of sight
    play(stage, View(), 1)
    assert stage.gone
    assert stage.still


def test_nothing_jumps_when_it_is_interrupted() -> None:
    stage = Stage()
    views = itertools.cycle([LISTENING, View(), HELLO, CARD, View()])
    before = None
    for view, frames in zip(views, (5, 7, 11, 9, 6, 4, 30, 3, 14, 8, 60), strict=False):
        for _ in range(frames):
            stage.step(view, 1 / 120)
            main = stage._main
            now = (main.top.value, main.w.value, main.h.value)
            # A drop that starts again above the edge may do so unseen.
            if before is not None and min(before[0], now[0]) > -BALL:
                assert all(abs(a - b) < 40 for a, b in zip(before, now, strict=True))
            before = now


def test_without_the_lip_a_closed_notch_shows_nothing() -> None:
    stage = Stage(lip=False)
    assert stage.empty
    play(stage, HELLO, 1)
    assert not stage.empty
    scene = play(stage, View(), 2)
    assert stage.empty
    assert scene.blobs == []
    assert not Stage(lip=True).empty


def test_a_long_pause_does_not_skip_the_movement() -> None:
    stage = Stage()
    stage.step(HELLO, 60.0)
    assert stage._main.w.value < 100


# Words


def test_more_of_a_sentence_keeps_its_words_and_adds_the_new_one() -> None:
    stage = Stage()
    play(stage, LISTENING, 1)
    kept = {id(text) for key, text in stage._texts.items() if key[0] == "text"}
    more = View("listening", "Listening", "what have I got today", visible=True)
    scene = play(stage, more, 0.05)
    assert kept < {id(text) for text in stage._texts.values()}
    alphas = {word.text: word.alpha for word in scene.words}
    assert alphas["got"] == 1
    assert alphas["today"] < 1


def test_another_sentence_starts_afresh_and_the_old_words_go() -> None:
    stage = Stage()
    play(stage, LISTENING, 1)
    play(stage, HELLO, 0.02)
    assert len(stage._old) == 5  # four words and the label
    scene = play(stage, HELLO, 1)
    assert stage._old == []
    assert [word.text for word in scene.words if word.px == 15] == HELLO.text.split()
    assert all(word.alpha == 1 for word in scene.words)


def test_a_word_said_twice_is_there_twice() -> None:
    stage = Stage()
    scene = play(stage, View("listening", "Listening", "no no no", visible=True), 1)
    assert len({word.x for word in scene.words if word.text == "no"}) == 3


# Buttons


def test_buttons_take_no_clicks_before_they_are_armed_or_while_closing() -> None:
    stage = Stage()
    asleep = View("confirm", "Your OK?", "Send it?", YES_NO, visible=True)
    play(stage, asleep, 1)
    assert stage.boxes == {}
    play(stage, CARD, 0.1)
    assert set(stage.boxes) == {"yes", "no"}
    stage.step(View(), 1 / 60)
    assert stage.boxes == {}


def test_a_button_lightens_under_the_mouse_and_shrinks_when_pressed() -> None:
    stage = Stage()

    def yes(scene: Scene) -> Mark:
        return next(mark for mark in scene.marks if mark.half_h > 10)  # drawn before No

    calm = yes(play(stage, CARD, 1))
    x0, y0, x1, y1 = stage.boxes["yes"]
    mouse = (x0 + x1) // 2, (y0 + y1) // 2
    over = yes(play(stage, CARD, 0.3, mouse=mouse))
    assert sum(over.color) > sum(calm.color)
    assert over.half_w == calm.half_w
    held = yes(play(stage, CARD, 0.3, mouse=mouse, held="yes"))
    assert held.half_w == pytest.approx(calm.half_w * 0.95, rel=0.01)
    assert stage.boxes["yes"] == (x0, y0, x1, y1)  # what you see shrinks, not what you hit


# Drops beside the panel


def test_a_timer_leaves_the_panel_and_flows_back() -> None:
    stage = Stage()
    play(stage, HELLO, 1)
    with_timer = View("done", "Jarvis", HELLO.text, bubbles=(OVEN,), visible=True)
    scene = play(stage, with_timer, 0.05)
    lip, panel, drop = scene.blobs
    assert abs(drop.x - panel.x) < panel.half_w  # it starts inside
    assert drop.pull > 20
    scene = play(stage, with_timer, 1.5)
    lip, panel, drop = scene.blobs
    assert drop.x - drop.half_w - (panel.x + panel.half_w) == pytest.approx(10, abs=1)
    assert panel.x == lip.x  # the panel never moves aside
    scene = play(stage, HELLO, 1.5)
    assert len(scene.blobs) == 2
    assert stage._main.w.still


def test_two_drops_hang_on_both_sides_and_three_when_the_panel_is_closed() -> None:
    stage = Stage()
    view = View("done", "Jarvis", "That's 432.", bubbles=(NOTES, OVEN, TEA), visible=True)
    lip, panel, *drops = play(stage, view, 2).blobs
    assert [drop.x > panel.x for drop in drops] == [True, False]
    lip, *drops = play(stage, View(bubbles=(NOTES, OVEN, TEA)), 2).blobs
    spots = sorted((drop.x - drop.half_w, drop.x + drop.half_w) for drop in drops)
    assert len(spots) == 3
    assert all(b[0] - a[1] >= 9 for a, b in itertools.pairwise(spots))
    assert sum(spots[0] + spots[-1]) / 4 == pytest.approx(lip.x, abs=12)


def test_a_countdown_does_not_shake_or_keep_the_notch_awake() -> None:
    stage = Stage()
    play(stage, View(bubbles=(OVEN,)), 2)
    assert stage.still
    widths = set()
    for left in (200, 199, 191, 111, 148):
        bubble = Bubble("oven", "timer", "oven", left, left / 400)
        widths.add(play(stage, View(bubbles=(bubble,)), 0.1).blobs[-1].half_w)
    assert len(widths) == 1


# Without movement


def test_calm_puts_everything_in_place_at_once() -> None:
    stage = Stage(calm=True)
    first = stage.step(HELLO, 1 / 60)
    last = play(stage, HELLO, 1)
    assert first.blobs == last.blobs
    assert [word[:5] for word in first.words] == [word[:5] for word in last.words]
    assert first.marks
    assert first.words[0].alpha < 1 == last.words[0].alpha
    card = stage.step(CARD, 1 / 60)
    assert card.blobs == play(stage, CARD, 1).blobs
    stage.step(View(bubbles=(OVEN,)), 1 / 60)
    assert stage.gone
    assert stage._main.top.value == AWAY


def test_calm_dots_do_not_spin() -> None:
    orb = Orb("listening")
    orb.step(1 / 60, "listening", calm=True)
    before = orb.dots()
    for _ in range(30):
        orb.step(1 / 60, "listening", 0.8, calm=True)
    assert orb.dots() == before


# Pictures


@pytest.mark.parametrize("name", sorted(ICONS))
def test_every_picture_uses_all_the_dots_and_stays_in_its_box(name: str) -> None:
    spots = points(name, DOTS)
    assert len(spots) == DOTS
    assert all(-1 <= x <= 1 and -1 <= y <= 1 for x, y in spots)
    assert max(y for _, y in spots) - min(y for _, y in spots) > 0.5


def test_pictures_belong_to_tools_that_exist() -> None:
    names = {tool.name for tool in build_registry()}
    assert set(TOOL_ICONS) <= names
    assert set(TOOL_ICONS.values()) <= set(ICONS)
    assert len(TOOL_ICONS) > len(names) * 0.9


def farthest(orb: Orb, name: str) -> float:
    """How far the worst dot is from the picture."""
    spots = [(x * ICON_SIZE, y * ICON_SIZE) for x, y in points(name, DOTS)]
    return max(min(math.dist((dot.x, dot.y), spot) for spot in spots) for dot in orb.dots())


def test_the_dots_fly_into_the_picture_and_back() -> None:
    orb = Orb("tool")
    for _ in range(90):
        orb.step(1 / 60, "tool", icon="mail")
    assert farthest(orb, "mail") < 0.02
    for _ in range(90):
        orb.step(1 / 60, "tool", icon="clock")  # straight into the next one
    assert farthest(orb, "clock") < 0.02
    for _ in range(120):
        orb.step(1 / 60, "tool")
    plain = Orb("tool")
    assert not any(orb._formed)
    assert len(orb.dots()) == len(plain.dots())


# Drawing. The software renderer is part of Windows, so this runs on CI without a graphics card.


@pytest.fixture(scope="module")
def direct3d() -> Iterator[Canvas]:
    if sys.platform != "win32":
        pytest.skip("needs Windows")
    from jarvis.notch.gpu import GpuCanvas

    canvas = GpuCanvas((256, 128), 1.0, software=True)
    yield canvas
    canvas.close()


def alpha(canvas: Canvas, scene: Scene, x: int, y: int) -> int:
    value = picture(canvas.paint(scene), (256, 128)).getpixel((x, y))
    assert isinstance(value, tuple)
    return int(value[3])


def test_two_near_drops_grow_a_neck_and_two_far_ones_do_not(direct3d: Canvas) -> None:
    def between(gap: float, pull: float) -> int:
        blobs = [Blob(128 + side * (30 + gap / 2), 64, 30, 30, 30, pull) for side in (-1, 1)]
        return alpha(direct3d, Scene(blobs=blobs), 128, 64)

    assert between(gap=6, pull=30) == 255
    assert between(gap=6, pull=1) < 200
    assert between(gap=60, pull=30) < 200


def test_a_panel_is_solid_and_the_corners_are_see_through(direct3d: Canvas) -> None:
    scene = Scene(blobs=[Blob(128, 64, 60, 24, 20, 1)], glow=(90, 200, 255), glow_share=0.3)
    image = picture(direct3d.paint(scene), (256, 128))
    middle = image.getpixel((128, 64))
    assert isinstance(middle, tuple)
    assert middle[3] == 255
    assert max(middle[:3]) < 30  # nearly black
    assert image.getpixel((2, 2)) == (0, 0, 0, 0)
    light = image.getpixel((128, 94))  # just below it
    assert isinstance(light, tuple)
    assert 0 < light[3] < 255


def test_words_and_dots_stay_inside_their_drop(direct3d: Canvas) -> None:
    white = (255, 255, 255)
    scene = Scene(
        blobs=[Blob(64, 64, 40, 20, 10, 1)],
        marks=[Mark(104, 64, 12, 12, 12, white, 1.0, clip=0)],
        words=[Word("WWWWWWWWWWWWWWWW", 15, True, 30, 54, white, 1.0, clip=0)],
    )
    image = picture(direct3d.paint(scene), (256, 128)).convert("RGBa")
    bright = image.getchannel("R").point(lambda value: 255 if value > 100 else 0).getbbox()
    assert bright is not None
    assert bright[0] >= 28
    assert 95 < bright[2] <= 106


@pytest.mark.parametrize("share", [0.0, 0.25, 0.5, 0.75, 1.0])
def test_a_held_button_fills_from_the_left(direct3d: Canvas, share: float) -> None:
    """Both painters, and the wave at the edge never says much more or less than it should."""
    red = Mark(128, 64, 80, 20, 20, (255, 0, 0), 1.0, 0.0, share)
    for canvas in (direct3d, PillowCanvas((256, 128), 1.0)):
        for wave in (0.0, 0.4, 1.1):
            image = picture(canvas.paint(Scene(marks=[red], wave=wave)), (256, 128))
            row = [image.getpixel((x, 64)) for x in range(48, 208)]
            filled = sum(isinstance(pixel, tuple) and pixel[3] > 127 for pixel in row)
            assert abs(filled - 160 * share) <= 14
            if share == 0.5:
                assert filled
                assert image.getpixel((52, 64)) != (0, 0, 0, 0)
                assert image.getpixel((200, 64)) == (0, 0, 0, 0)


def test_the_flying_orb_has_no_shadow_of_a_panel(direct3d: Canvas) -> None:
    dot = Scene(marks=[Mark(128, 64, 6, 6, 6, (255, 255, 255), 1.0)])
    image = picture(direct3d.paint(dot), (256, 128))
    assert image.getchannel("A").getbbox() is not None
    left, _, right, _ = image.getchannel("A").getbbox() or (0, 0, 0, 0)
    assert left >= 120
    assert right <= 136


def test_more_than_it_can_draw_is_left_out(direct3d: Canvas) -> None:
    dot = Mark(128, 64, 3, 3, 3, (255, 255, 255), 1.0)
    crowd = Scene(
        blobs=[Blob(128, 64, 60, 24, 20, 1)] * 20,
        marks=[dot] * 500,
        words=[Word(f"w{i}", 15, False, 10, 10, (255, 255, 255), 1.0) for i in range(300)],
    )
    assert len(direct3d.paint(crowd)) == 256 * 128 * 4
    for i in range(12):  # new words until the sheet of letters has been emptied
        words = [Word(f"number {i} {j}", 40, True, 0, 0, (9, 9, 9), 1.0) for j in range(60)]
        direct3d.paint(Scene(words=words))


def test_without_direct3d_pillow_draws(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_: object, **__: object) -> None:
        raise OSError("no such library")

    monkeypatch.setattr("jarvis.notch.gpu.GpuCanvas", broken)
    canvas = make_canvas((256, 128), 1.0)
    assert isinstance(canvas, PillowCanvas)
    scene = Scene(
        blobs=[Blob(128, 64, 60, 24, 20, 1)],
        marks=[Mark(90, 64, 8, 8, 8, (255, 0, 0), 1.0, 2.0, 0.5, 0)],
        words=[Word("Hello", 15, False, 110, 54, (255, 255, 255), 1.0, 0.95, 0)],
    )
    assert alpha(canvas, scene, 128, 64) == 255
    assert alpha(canvas, scene, 2, 2) == 0
    assert isinstance(make_canvas((8, 8), 1.0, chip=False), PillowCanvas)
