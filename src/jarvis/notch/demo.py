"""`jarvis notch demo` plays every state on your screen without a running Jarvis, and
`jarvis notch preview` saves them all as one picture (that works on any machine)."""

from __future__ import annotations

import math
import time
from collections.abc import Iterator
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
    ToolCallFinished,
    ToolCallStarted,
    TranscriptPartial,
    TurnFinished,
    TurnStarted,
    VoiceLevel,
    VoiceStateChanged,
)
from jarvis.notch.draw import make_canvas
from jarvis.notch.model import Bubble, Button, NotchModel, Timer, View
from jarvis.notch.presence import Notch, NotchChannel
from jarvis.notch.stage import Stage
from jarvis.platform.pixels import picture

HEARD = "send the clipboard to my phone"
QUESTION = "Send what you copied to your phone"
OVEN = Bubble("oven", "timer", "oven", 754, 0.62)
TEA = Bubble("tea", "timer", "tea", 95, 0.3)
NOTES = Bubble("notes", "notes", "Taking notes", 372)
YES_NO = (Button("yes", "Yes", primary=True), Button("no", "No"))
SAMPLES = (
    View("listening", "Listening", HEARD, level=0.7, visible=True),
    View("thinking", "Thinking", HEARD, visible=True),
    View("thinking", visible=True),
    View("tool", "Searching the web", "what's new in AI", icon="search", visible=True),
    View("tool", "Sending the message", "tell Asha I am late", icon="send", visible=True),
    View("confirm", "Your OK?", QUESTION, YES_NO, armed=True, share=0.6, visible=True),
    View("speaking", "Jarvis", "Sent what you copied to your phone.", level=0.5, visible=True),
    View("error", "Couldn't do that", "Your phone isn't paired yet.", visible=True),
    View("done", "Jarvis", "That's 432.", bubbles=(OVEN, NOTES), visible=True),
    View(bubbles=(OVEN, TEA, NOTES)),
)


def said(words: str) -> Iterator[tuple[float, list[Event | Timer]]]:
    """You, saying something."""
    yield 0.4, [VoiceStateChanged("listening")]
    parts = words.split()
    for i in range(4 * len(parts)):
        level = 0.35 + 0.4 * abs(math.sin(i * 1.3))
        yield 0.07, [VoiceLevel(level), TranscriptPartial(" ".join(parts[: 1 + i // 4]))]


def tool(name: str, seconds: float = 1.3) -> Iterator[tuple[float, list[Event | Timer]]]:
    """A tool that works for a while and succeeds."""
    yield seconds, [ToolCallStarted("demo", name, name, {}, "allow")]
    yield 1.0, [ToolCallFinished("demo", name, name, "allow", True, "", 0)]


def reply(text: str, seconds: float) -> Iterator[tuple[float, list[Event | Timer]]]:
    yield (
        seconds,
        [
            VoiceStateChanged("speaking"),
            AssistantMessage("demo", text),
            TurnFinished("demo", "ok", 0),
        ],
    )
    yield 1.2, [VoiceStateChanged("idle")]


def script() -> Iterator[tuple[float, list[Event | Timer]]]:
    """(seconds to wait, what happens): a question, a timer, and a few tools in a row."""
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
    yield 7.0, []


def run_demo(settings: NotchSettings, console: Console, rounds: int = 1) -> int:
    model = NotchModel(time.monotonic, show_timers=settings.timers)
    notch = Notch(settings, model, NotchChannel(model))
    if not notch.start():
        console.print(f"[red]The notch could not start: {notch.error}[/red]")
        return 1
    console.print("Look at the top of your screen: this takes 45 seconds. Ctrl+C stops it.")
    console.print("The buttons react to your mouse, but here they answer nothing.")
    try:
        for _ in range(rounds):
            for wait, happenings in script():
                for item in happenings:
                    if isinstance(item, Timer):
                        model.set_timers([item])
                    else:
                        notch.on_event(item)
                time.sleep(wait)
    except KeyboardInterrupt:
        pass
    finally:
        notch.close()
    return 0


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
        tiles.append(back.crop((side, 0, frame.width - side, round(frame.height * 0.56))))
    w, h = tiles[0].size
    sheet = Image.new("RGB", (w * 2, h * math.ceil(len(tiles) / 2)))
    for i, tile in enumerate(tiles):
        sheet.paste(tile.convert("RGB"), ((i % 2) * w, (i // 2) * h))
    path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(path)
    return path
