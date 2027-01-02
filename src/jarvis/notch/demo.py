"""`jarvis notch demo` plays every state on your screen without a running Jarvis, and
`jarvis notch preview` saves them all as one picture (that works on any machine)."""

from __future__ import annotations

import asyncio
import math
import time
from collections.abc import Iterator
from dataclasses import dataclass, replace
from pathlib import Path

from PIL import Image
from rich.console import Console

from jarvis.config import NotchSettings
from jarvis.core.channel import ConfirmationRequest
from jarvis.core.events import (
    AssistantMessage,
    ConfirmationRequested,
    ConfirmationResolved,
    Event,
    ReminderDue,
    StepsChanged,
    ToolCallFinished,
    ToolCallStarted,
    TranscriptPartial,
    TurnFinished,
    TurnStarted,
    VoiceLevel,
    VoiceStateChanged,
)
from jarvis.notch.draw import make_canvas
from jarvis.notch.model import (
    UNDO,
    Appointment,
    Around,
    Bubble,
    Button,
    Job,
    NotchModel,
    Song,
    Timer,
    View,
    yes_button,
)
from jarvis.notch.presence import Notch, NotchChannel
from jarvis.notch.stage import Stage
from jarvis.platform.pixels import picture
from jarvis.tools.base import FINAL

HEARD = "send the clipboard to my phone"
QUESTION = "Send what you copied to your phone"
OVEN = Bubble("oven", "timer", "oven", 754, 0.62)
TEA = Bubble("tea", "timer", "tea", 95, 0.3)
NOTES = Bubble("notes", "notes", "Taking notes", 372)
SONG = Bubble("song", "song", "Music", 12, text="Paper boats on a silver tide", press=True)
LOADING = Bubble("job 1", "job", "holiday.zip", 12, 0.62)
MEETING = Bubble("event", "event", "Design review", 240, 0.4, press=True)
MUTED = Bubble("mic", "mic", "Microphone off", 0, press=True)
GIVEN = (
    Button("sum", "Sum it up", primary=True),
    Button("phone", "Send to my phone"),
    Button("no", "Nothing"),
)
YES_NO = (Button("yes", "Yes", primary=True), Button("no", "No"))
DELETE = ConfirmationRequest(
    "delete", "click", "Delete the folder old notes", "", None, 10, final=FINAL
)
HOLD = (yes_button(DELETE), Button("no", "No"))
LINES = ((0.0, "Paper boats on a silver tide"), (4.0, "Carry the evening home"))
STEPS = ("Click New", 'Type "Sunday lunch" in Title', "Set Reminder to 10 minutes", "Click Save")
SAMPLES = (
    View("listening", "Listening", HEARD, level=0.7, visible=True),
    View("thinking", "Thinking", HEARD, visible=True),
    View("thinking", visible=True),
    View("tool", "Searching the web", "what's new in AI", icon="search", visible=True),
    View("tool", "Sending the message", "tell Asha I am late", icon="send", visible=True),
    View("confirm", "Your OK?", QUESTION, YES_NO, armed=True, share=0.6, visible=True),
    View("tool", steps=STEPS, at=2, visible=True),
    View("tool", steps=STEPS, at=1, away=True, visible=True),
    View("confirm", FINAL, DELETE.summary, HOLD, armed=True, full=0.45, visible=True),
    View("done", "All four done in six seconds", "It's saved.", (UNDO,), armed=True, visible=True),
    View("speaking", "Jarvis", "Sent what you copied to your phone.", level=0.5, visible=True),
    View("error", "Couldn't do that", "Your phone isn't paired yet.", visible=True),
    View("done", "Jarvis", "That's 432.", bubbles=(OVEN, NOTES), visible=True),
    View(bubbles=(OVEN, TEA, NOTES)),
    View(
        "listening",
        "Drop it here",
        "Then choose what I should do with it.",
        icon="folder",
        visible=True,
    ),
    View(
        "done",
        "You dropped report.pdf",
        "What should I do with it?",
        GIVEN,
        armed=True,
        visible=True,
    ),
    View(bubbles=(SONG, LOADING)),
    View(bubbles=(replace(SONG, text="", going=False), MUTED, MEETING)),
)


@dataclass(frozen=True)
class Press:
    """The orb goes there and presses, or rides along with that many letters."""

    x: float  # a share of the screen's width
    y: float
    letters: int = 0


HELD = "until you held the button"  # or for as long as the step says
Happening = Event | Timer | Press | Around | str
Script = Iterator[tuple[float, list[Happening]]]


def said(words: str) -> Script:
    """You, saying something."""
    yield 0.4, [VoiceStateChanged("listening")]
    parts = words.split()
    for i in range(4 * len(parts)):
        level = 0.35 + 0.4 * abs(math.sin(i * 1.3))
        yield 0.07, [VoiceLevel(level), TranscriptPartial(" ".join(parts[: 1 + i // 4]))]


def tool(name: str, seconds: float = 1.3) -> Script:
    """A tool that works for a while and succeeds."""
    yield seconds, [ToolCallStarted("demo", name, name, {}, "allow")]
    yield 1.0, [ToolCallFinished("demo", name, name, "allow", True, "", 0)]


def job() -> Script:
    """Working in an app: the orb goes out to do it, and the steps roll past."""
    asked = "put Sunday lunch in my calendar"
    yield 0.8, [VoiceStateChanged("thinking"), TurnStarted("demo", asked, "voice")]
    yield 0.2, [ToolCallStarted("demo", "job", "operate_app", {}, "allow")]
    places = (Press(0.3, 0.35), Press(0.42, 0.45, 26), Press(0.62, 0.55), Press(0.68, 0.72))
    for at, place in enumerate(places):
        yield 0.35, [StepsChanged("demo", STEPS, at)]
        yield 0.8, [place]
    yield 0.0, [StepsChanged("demo", STEPS, len(STEPS))]
    yield 0.0, [ToolCallFinished("demo", "job", "operate_app", "allow", True, "", 0)]
    yield 6.0, [AssistantMessage("demo", "It's saved.", True), TurnFinished("demo", "ok", 0)]
    yield 1.0, [VoiceStateChanged("idle")]


def reply(text: str, seconds: float) -> Script:
    yield (
        seconds,
        [
            VoiceStateChanged("speaking"),
            AssistantMessage("demo", text),
            TurnFinished("demo", "ok", 0),
        ],
    )
    yield 1.2, [VoiceStateChanged("idle")]


def script() -> Script:
    """(seconds to wait, what happens): a question, a timer, a few tools in a row, a job in an
    app, and something that has to be held."""
    yield from said(HEARD)
    yield 3.8, [VoiceStateChanged("thinking"), TurnStarted("demo", HEARD, "voice")]
    request = ConfirmationRequest("demo", "send_to_phone", QUESTION, "", None, 6)
    yield 4.0, [ConfirmationRequested("demo", request)]
    yield 0.0, [ConfirmationResolved("demo", "demo", "confirmed")]
    yield from tool("send_to_phone")
    yield from reply("Sent what you copied to your phone.", 2.6)
    yield 2.0, []

    timer = "set an oven timer for twenty seconds"
    yield from said(timer)
    yield 0.6, [VoiceStateChanged("thinking"), TurnStarted("demo", timer, "voice")]
    yield from tool("set_timer", 0.6)
    yield 0.0, [Timer("oven", time.time(), time.time() + 20)]
    yield from reply("Your oven timer is set.", 2.2)
    yield 1.5, []

    yield 0.8, [VoiceStateChanged("thinking"), TurnStarted("demo", "a busy morning", "voice")]
    for name in ("read_mail", "calendar_events", "weather", "play_spotify"):
        yield from tool(name, 0.9)
    yield from reply("Two mails, one meeting at ten, and it stays dry.", 3.0)
    yield 1.4, []
    yield 1.5, [ReminderDue(1, "timer", "Your oven timer is over.")]
    yield 5.0, []

    now = time.time()
    song = Song("Paper Boats", "The Lanterns", began=now, lines=LINES)
    for done in range(0, 101, 10):  # music, with a download beside it
        yield 0.7, [Around(song, (Job("1", "holiday.zip", done / 100),))]
    yield 3.0, [Around(event=Appointment("Design review", now + 240))]
    yield 3.0, [Around(mic_off=True)]
    yield 0.5, [Around()]

    yield from job()
    yield 1.5, []
    yield 0.3, [VoiceStateChanged("thinking"), TurnStarted("demo", DELETE.summary, "voice")]
    yield 10.0, [ConfirmationRequested("demo", DELETE), HELD]
    yield 0.0, [ConfirmationResolved("demo", DELETE.request_id, "confirmed")]
    yield from reply("That was only the demo: nothing is deleted.", 2.6)
    yield 1.5, []


def run_demo(settings: NotchSettings, console: Console, rounds: int = 1) -> int:
    model = NotchModel(time.monotonic, show_timers=settings.timers)
    notch = Notch(settings, model, NotchChannel(model))
    if not notch.start():
        console.print(f"[red]The notch could not start: {notch.error}[/red]")
        return 1
    console.print("Look at the top of your screen: this takes about a minute. Ctrl+C stops it.")
    console.print("The buttons react to your mouse, but here they answer nothing.")
    console.print("At the end it asks to delete something. Hold the red button to see it fill.")
    try:
        for _ in range(rounds):
            for wait, happenings in script():
                over = time.monotonic() + wait
                for item in happenings:
                    if isinstance(item, Timer):
                        model.set_timers([item])
                    elif isinstance(item, Around):
                        notch.show_around(item)
                    elif isinstance(item, Press):
                        press(notch, item)
                    elif isinstance(item, str):
                        while time.monotonic() < over and model.view(time.time()).full < 1:
                            time.sleep(0.05)
                        over = min(over, time.monotonic() + 0.5)
                    else:
                        notch.on_event(item)
                time.sleep(max(0.0, over - time.monotonic()))
    except KeyboardInterrupt:
        pass
    finally:
        notch.close()
    return 0


def press(notch: Notch, spot: Press) -> None:
    from jarvis.platform import layered

    width, height = layered.screen_width(), layered.screen_height()
    x, y = round(spot.x * width), round(spot.y * height)
    asyncio.run(notch.point(x, y))
    if spot.letters:
        notch.ride(x + spot.letters * 9, spot.letters * 0.03)
        time.sleep(spot.letters * 0.03)
    else:
        notch.tap()


def settled(view: View, stage: Stage, seconds: float = 3.0) -> bytes:
    """The picture a view comes to rest in."""
    canvas = make_canvas(stage.size, stage.scale)
    try:
        for _ in range(round(seconds * 30)):
            scene = stage.step(view, 1 / 30)
        return canvas.paint(scene)
    finally:
        canvas.close()


def preview(path: Path, scale: float = 1.5) -> Path:
    """Every state in one picture, on a plain background."""
    tiles = []
    for sample in SAMPLES:
        stage = Stage(scale)
        frame = picture(settled(sample, stage), stage.size)
        back = Image.new("RGBA", frame.size, (88, 112, 142, 255))
        back.alpha_composite(frame)
        side = round(144 * scale)  # nothing is drawn that far out in these
        tiles.append(back.crop((side, 0, frame.width - side, round(frame.height * 0.61))))
    w, h = tiles[0].size
    sheet = Image.new("RGB", (w * 2, h * math.ceil(len(tiles) / 2)))
    for i, tile in enumerate(tiles):
        sheet.paste(tile.convert("RGB"), ((i % 2) * w, (i // 2) * h))
    path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(path)
    return path
