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
    ToolCallStarted,
    TranscriptPartial,
    TurnFinished,
    TurnStarted,
    VoiceLevel,
    VoiceStateChanged,
)
from jarvis.notch.draw import Painter
from jarvis.notch.model import Button, Countdown, NotchModel, Timer, View
from jarvis.notch.orb import Orb
from jarvis.notch.presence import Notch, NotchChannel

HEARD = "send the clipboard to my phone"
QUESTION = "Send what you copied to your phone"
YES_NO = (Button("yes", "Yes", primary=True), Button("no", "No"))
SAMPLES = (
    View("listening", "Listening", HEARD, level=0.7, visible=True),
    View("thinking", "Thinking", HEARD, visible=True),
    View("tool", "Searching the web", "what's new in AI", visible=True),
    View("confirm", "Your OK?", QUESTION, YES_NO, armed=True, share=0.6, visible=True),
    View("speaking", "Jarvis", "Sent what you copied to your phone.", level=0.5, visible=True),
    View("error", "Couldn't do that", "Your phone isn't paired yet.", visible=True),
    View("done", "Jarvis", "That's 432.", timer=Countdown("oven", 754, 0.62), visible=True),
    View(timer=Countdown("oven", 754, 0.62)),
)


def script() -> Iterator[tuple[float, list[Event]]]:
    """(seconds to wait, events) for one spoken command, start to finish."""
    yield 0.6, [VoiceStateChanged("listening")]
    words = HEARD.split()
    for i in range(24):
        level = 0.35 + 0.4 * abs(math.sin(i * 1.3))
        yield 0.09, [VoiceLevel(level), TranscriptPartial(" ".join(words[: 1 + i // 4]))]
    yield 1.8, [VoiceStateChanged("thinking"), TurnStarted("demo", HEARD, "voice")]
    request = ConfirmationRequest("demo", "send_to_phone", QUESTION, "", None, 6)
    yield 4.0, [ConfirmationRequested("demo", request)]
    yield (
        1.6,
        [
            ConfirmationResolved("demo", "demo", "confirmed"),
            ToolCallStarted("demo", "1", "send_to_phone", {}, "confirm"),
        ],
    )
    yield (
        2.6,
        [
            VoiceStateChanged("speaking"),
            AssistantMessage("demo", "Sent what you copied to your phone."),
            TurnFinished("demo", "ok", 0),
        ],
    )
    yield 3.0, [VoiceStateChanged("idle")]


def run_demo(settings: NotchSettings, console: Console, rounds: int = 2) -> int:
    model = NotchModel(time.monotonic, show_timers=settings.timers)
    notch = Notch(settings, model, NotchChannel(model))
    if not notch.start():
        console.print(f"[red]The notch could not start: {notch.error}[/red]")
        return 1
    now = time.time()
    model.set_timers([Timer("oven", now, now + 95)])
    console.print("Look at the top of your screen. Ctrl+C stops the demo.")
    try:
        for _ in range(rounds):
            for wait, events in script():
                for event in events:
                    notch.on_event(event)
                time.sleep(wait)
    except KeyboardInterrupt:
        pass
    finally:
        notch.close()
    return 0


def preview(path: Path, scale: float = 1.5) -> Path:
    """Every state in one picture, on a plain background."""
    tiles = []
    for sample in SAMPLES:
        painter, orb = Painter(scale), Orb()
        for _ in range(75):  # let the size and the dots settle
            orb.step(1 / 30, sample.state, sample.level)
        for _ in range(30):
            orb.step(1 / 30, sample.state, sample.level)
            frame, _ = painter.paint(sample, orb, 1 / 30)
        back = Image.new("RGBA", frame.size, (88, 112, 142, 255))
        back.alpha_composite(frame)
        tiles.append(back.crop((0, 0, frame.width, round(frame.height * 0.6))))
    w, h = tiles[0].size
    sheet = Image.new("RGB", (w * 2, h * math.ceil(len(tiles) / 2)))
    for i, tile in enumerate(tiles):
        sheet.paste(tile.convert("RGB"), ((i % 2) * w, (i // 2) * h))
    path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(path)
    return path
