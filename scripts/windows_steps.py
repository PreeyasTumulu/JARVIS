"""One step at a time in real windows, said the way people say it: does the window do it, and does
Jarvis say what happened?

These sentences need no model, so this takes minutes where scripts/windows_tasks.py takes a
quarter of an hour. It uses the same practice app, the same page in Edge, and the same Notepad, and
runs on GitHub, because it takes the mouse and the keyboard. Unlike the thirty tasks it is a check:
every line has to be right.

Usage:
    uv run python scripts/windows_steps.py --out results/steps.md
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import ctypes
import logging
import re
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, ClassVar

sys.path.insert(0, str(Path(__file__).resolve().parent))

from jarvis.app import App, build_app
from jarvis.config import load_settings
from jarvis.platform import sendinput, uia, windows
from jarvis.platform.com import run_com
from jarvis.tools.calendar import entry
from jarvis.tools.calendar.feed import Event
from jarvis.tools.mail import compose
from windows_tasks import Calculator, Pad, Page, Paint, Person, PracticeApp

State = dict[str, str]


@dataclass(frozen=True)
class Say:
    text: str
    changes: State  # what is different afterwards; nothing else may be
    answer: str  # what Jarvis has to say, as a pattern


class PadMenus(Pad):
    """The menus Windows itself draws, as in every older app."""


class NewPage(Page):
    """A page that has only just opened, where the browser is still busy with itself."""


class Mail(Page):
    """A page with the names that Gmail gives a new message, in place of Gmail (ADR-159)."""

    file, title = "start.html?sent=no", "Start page"

    def ready(self, app: App) -> None:
        """Everything that would go to Google goes to the practice page instead."""
        compose.COMPOSE = self.address + "mail.html"
        compose.GMAIL = replace(compose.GMAIL, host="127.0.0.1")
        entry.NEW = self.address + "calendar.html"
        entry.EDIT = self.address + "calendar.html?event={}"
        entry.GOOGLE = replace(entry.GOOGLE, host="127.0.0.1")
        for module in (compose, entry):
            module.open_page = self.open_page  # type: ignore[attr-defined]
        app.services.calendar.events = self.events  # type: ignore[method-assign]

    async def open_page(self, url: str, exe: str = "") -> bool:
        await asyncio.to_thread(subprocess.Popen, [*self.start, url])
        return True

    async def events(self, start: datetime, end: datetime) -> list[Event]:
        ten = datetime.now().replace(hour=10, minute=0, second=0, microsecond=0)
        first = (ten + timedelta(days=1)).astimezone()
        return [Event("Dentist", first, first + timedelta(minutes=45), False, edit_id="abc")]


class Calendar(Mail):
    """The same with the names of Google Calendar's page for an event."""

    file = "start.html?saved=no"


class Claude(Page):
    """A page with the names of the Claude desktop app's controls, in a window of its own that
    passes for the app (ADR-167). Its chats are made up."""

    file, title = "claude.html", "New chat - Claude"

    def __init__(self, text: str) -> None:
        listed = windows.list_windows

        def passes() -> list[windows.WindowInfo]:
            return [
                replace(w, exe="claude.exe") if w.title.endswith(" - Claude") else w
                for w in listed()
            ]

        windows.list_windows = passes
        super().__init__(text)

    def window(self, address: str) -> list[str]:
        return [f"--app={address}", "--window-size=1500,950"]


WORDS = [f"line {n} is right" for n in range(1, 9)]
STEPS: list[tuple[Callable[[str], Any], list[Say]]] = [
    (
        Pad,  # typing in Notepad works every time
        [
            Say(
                f"type {words}; in notepad",
                {"text": "".join(f"{w};" for w in WORDS[: n + 1])},
                "Typed it",
            )
            for n, words in enumerate(WORDS)
        ],
    ),
    (
        PadMenus,
        [
            step
            for on, off in (("true", "false"), ("false", "true")) * 2
            for step in (
                Say("in notepad, click Format", {}, "^Clicked Format"),
                Say("click Word Wrap", {"wrap": on}, "^Clicked Word Wrap"),
                Say("in notepad, click View", {}, "^Clicked View"),
                Say("click Status Bar", {"status bar": off}, "^Clicked Status Bar"),
            )
        ],
    ),
    (NewPage, [Say("click Coupons", {}, "clicked Coupons, but I see no change")] * 3),
    (
        PracticeApp,
        [
            Say("in Practice, turn on dark mode", {"Dark mode": "true"}, "Dark mode is now on"),
            Say("in Practice, turn on dark mode", {}, "already on"),
            Say("in Practice, turn on the sounds", {}, "Sounds is already on"),
            Say("in Practice, turn the sounds off", {"Sounds": "false"}, "Sounds is now off"),
            Say("in Practice, choose Large as the text size", {"size": "large"}, "Chose Large"),
            Say("in Practice, set the language to Telugu", {"language": "telugu"}, "Chose Telugu"),
            # The list is open already: what it shows then has to reach the app as well.
            Say("in Practice, click Language", {}, "licked Language"),
            Say("in Practice, set the language to French", {"language": "french"}, "Chose French"),
            Say("in Practice, click Language", {}, "licked Language"),
            Say("in Practice, set the language to Hindi", {"language": "hindi"}, "Chose Hindi"),
            Say("in Practice, press Refresh", {}, "clicked Refresh, but I see no change"),
            Say("in Practice, press Upgrade", {}, "greyed out"),
            Say("click Save in Work address", {"saved work": "1"}, "Clicked Save"),
            Say("in Practice, go to the Lists tab", {"tab": "lists"}, "Clicked Lists"),
            Say("double click Bread", {"opened": "bread"}, "Double-clicked Bread"),
            Say("right click Milk", {}, "Right-clicked Milk"),
            Say("click Mark important", {"important": "milk"}, "Clicked Mark important"),
            Say("drag Eggs to the Done list", {"done": "rice eggs"}, "Dragged Eggs to Done"),
        ],
    ),
    (
        Page,
        [
            Say("tick the newsletter box", {"newsletter": "true"}, "is now on"),
            Say("on this page, choose Express delivery", {"delivery": "express"}, "Chose Express"),
            Say("add the blue mug to the basket", {"basket": "blue"}, "Clicked Add to basket"),
            Say("on this page, open the shipping details", {"shipping": "true"}, "Clicked"),
            Say("turn off the email alerts on this page", {"alerts": "false"}, "is now off"),
            Say("click Reviews", {"tab": "reviews"}, "Clicked Reviews"),
            Say("click Coupons", {}, "clicked Coupons, but I see no change"),
        ],
    ),
    (
        Paint,
        [
            step
            for width, height in ((700, 500), (640, 480), (900, 650), (800, 600))
            for step in (
                Say("press control e in paint", {}, "Pressed Ctrl"),
                Say(f"in Paint, set the width to {width}", {}, f"Width.* is now {width}"),
                Say(f"in Paint, set the height to {height}", {}, f"Height.* is now {height}"),
                Say("click OK", {"canvas": f"{width} x {height}"}, "Clicked OK"),
            )
        ],
    ),
    (
        Calculator,
        [
            Say("put the calculator in scientific mode", {"mode": "scientific"}, "Pressed Alt"),
            Say("in Calculator, switch to standard", {"mode": "standard"}, "Pressed Alt"),
        ]
        * 4,  # it went wrong once in two runs of the same code
    ),
    (
        Claude,
        [
            Say("go to chat mode", {"mode": "chat"}, "^Chat mode"),
            Say("How much usage is left?", {}, "39 percent left.*Weekly limit: 15 percent left"),
            Say("Open Recent, second tab.", {"open": "moon landing essay"}, "^Moon landing"),
            Say("open the second pinned chat", {"open": "tax form"}, "^Tax form"),
            Say("Open Moon landing tab.", {"open": "moon landing essay"}, "^Moon landing"),
            Say("next tab", {"open": "exam plan"}, "^Exam plan"),
            Say("switch to new tab", {"open": "new chat"}, "^A new chat"),
            Say("switch to code mode", {"mode": "code"}, "^Code mode"),
            Say("open the first pinned chat", {"open": "release notes"}, "^Release notes"),
            Say("open the second session", {"open": "add a test"}, "^Add a test"),
            # Claude asks once more itself, and the yes was for exactly that.
            Say("turn on remote control", {"remote": "true", "asked": "1"}, "Control is on"),
            Say("turnoff remote control", {"remote": "false"}, "Control is off"),
            Say("Close Activity panel.", {"panel": "false"}, "^The activity panel is closed"),
            Say("open the activity panel", {"panel": "true"}, "^The activity panel is open"),
            Say("Open plug-ins tab", {"page": "plugins"}, "^Claude's plugins"),
            Say("open your library", {"page": "library"}, "^Your Claude library"),
            Say("open my scheduled", {"page": "scheduled"}, "^Your scheduled tasks"),
            Say("How much usage is left?", {}, "39 percent left.*Weekly limit: 15 percent left"),
            Say("click the search button", {"searching": "true"}, "search is open"),
            Say("close search", {"searching": "false"}, "^Closed"),
            Say("Open Projects tab.", {"page": "projects"}, "^Your Claude projects"),
            Say("open explore", {}, "asking something first: Finish setup"),
            Say("close the dialog", {"setup": "closed"}, "^Closed"),
            Say("open explore", {"page": "explore"}, "Explore page"),
            # This time it asks about something else with the same buttons.
            Say("Chrome, Remote Control.", {"asked": "2"}, "may be asking you something"),
        ],
    ),
    (
        Mail,
        [
            Say("ravi's email is ravi at example dot com", {}, "Saved ravi@example.com for ravi"),
            Say(
                "email ravi saying i will be late",
                {"sent": "ravi@example.com / I will be late / I will be late"},
                "^Sent to ravi",
            ),
            Say(
                "send an email to asha at example dot com about dinner saying it is at 8",
                {"sent": "asha@example.com / Dinner / It is at 8"},
                "^Sent to asha@example.com",
            ),
        ],
    ),
    (
        Calendar,
        [
            Say(
                "schedule a meeting tomorrow at 4",
                {"saved": "Meeting / in 1 days / 4:00pm / 5:00pm"},
                r"^Meeting is in your calendar: [^:]+, 4:00pm to 5:00pm\.$",  # no place
            ),
            Say(
                "put lunch with ravi at the corner cafe on my calendar tomorrow from 1 to 2:30",
                {"saved": "Lunch with ravi / in 1 days / 1:00pm / 2:30pm / the corner cafe"},
                "in your calendar",
            ),
            Say(
                "move the dentist to 5",
                {"saved": "Dentist / in 1 days / 5:00pm / 5:45pm"},
                "Dentist is in your calendar",
            ),
        ],
    ),
]


class Skipped(logging.Handler):
    """Router stages that took too long, so that the model got a sentence a rule could read, and
    what made Jarvis think that a window changed."""

    said: ClassVar[list[str]] = []

    def emit(self, record: logging.LogRecord) -> None:
        if re.match(r"Router stage|The window changed|.* should be in front", record.getMessage()):
            self.said.append(record.getMessage())


async def facts(window: Any, result: Any) -> str:
    """What there is to know after a wrong row. These are windows of ours on GitHub's machine:
    nothing of anybody's is in them."""

    def look() -> list[str]:
        front = windows.foreground_window()
        named = getattr(window, "title", "")
        mine = {w.pid for w in windows.list_windows() if named and named in w.title}
        out = [f"in front {front:#x} {windows.class_name(front)}"]
        for each in windows.list_windows():
            if each.pid in mine or each.hwnd == front:
                dialog = windows.with_dialog(each).hwnd
                out.append(f"window {each.hwnd:#x} '{each.title}' {each.class_name} -> {dialog:#x}")
        client = uia._get()
        with contextlib.suppress(Exception):
            focus = client.client.GetFocusedElement().BuildUpdatedCache(client.cache)
            shows = uia._text_of(focus, focus.CachedControlType)
            around = [hex(hwnd) for hwnd in uia._windows_around(focus)]
            what = f"{focus.CachedControlType} '{focus.CachedName}' {focus.CurrentClassName}"
            out.append(f"cursor in {what} of {around}, shows {shows!r}")
        with contextlib.suppress(Exception):
            out.append("popups " + ", ".join(windows.class_name(p) for p in windows.popups(front)))
            shown = uia.read_window(front, 2000)[0].controls
            out.append("controls " + ", ".join(f"{c.label}={c.state}" for c in shown[:25]))
        return out

    routed = getattr(result, "timings", {}).get("route_ms")
    return "; ".join([f"routing {routed} ms", *Skipped.said, *await run_com(look)])


async def main() -> int:
    places = {place.__name__.lower(): (place, steps) for place, steps in STEPS}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", choices=places, help="one window instead of all of them")
    parser.add_argument("--out", type=Path, default=Path("results") / "steps.md")
    args = parser.parse_args()
    if ctypes.windll.shell32.IsUserAnAdmin():
        sendinput.is_elevated = lambda pid: False  # see scripts/windows_tasks.py
    person = Person()
    # Before noon the first answer would end with an offer of the briefing.
    app = build_app(load_settings(overrides={"briefing": {"offer": False}}), person)
    logging.getLogger("jarvis").addHandler(Skipped())
    for name in ("jarvis.core.pipeline", "jarvis.tools.ui.seen", "jarvis.tools.ui.tools"):
        logging.getLogger(name).setLevel(logging.INFO)
    await app.services.apps.entries()  # as `jarvis serve` does before your first command
    rows: list[str] = []
    known: list[str] = []
    wrong = 0

    def add(row: str) -> None:
        rows.append(row)
        print(row, flush=True)
        head = [
            f"{len(rows) - wrong} of {len(rows)} right",
            "",
            "| Said | Result | Time | Answer |",
        ]
        args.out.parent.mkdir(parents=True, exist_ok=True)
        text = [*head, "|---|---|---|---|", *rows, "", *known]
        args.out.write_text("\n".join(text) + "\n", "utf-8")

    for name in [args.only] if args.only else places:
        place, steps = places[name]
        window = None
        try:
            window = place("")
            if isinstance(window, Mail):
                window.ready(app)
            await asyncio.sleep(1.5)
            for step in steps:
                Skipped.said.clear()
                row, right, why = await one(app, window, step)
                wrong += not right
                if why:
                    known.append(f"{step.text} -> {why}")
                add(row + (f" asked: {'; '.join(person.asked)}" if person.asked else ""))
                person.asked.clear()
        except FileNotFoundError as exc:
            add(f"| {name} | not checked | | {exc} |")
        except Exception as exc:
            wrong += 1
            add(f"| {name} | **no result** | | {type(exc).__name__}: {exc} |")
        finally:
            if window is not None:
                window.close()
                await asyncio.sleep(1)
    await app.aclose()
    return 1 if wrong else 0


async def one(app: App, window: Any, step: Say) -> tuple[str, bool, str]:
    before = window.state()
    began = time.perf_counter()
    result = None
    try:
        result = await app.agent.run_turn(step.text)
        said, by = result.text, result.handled_by
    except Exception as exc:
        said, by = f"{type(exc).__name__}: {exc}", ""
    took = time.perf_counter() - began
    await asyncio.sleep(0.5)
    now = window.state()
    differs = {k: v for k, v in now.items() if v != before.get(k)}
    faults = [f"{k} is {now.get(k)}" for k, v in step.changes.items() if now.get(k) != v]
    faults += [f"{k} became {v}" for k, v in differs.items() if k not in step.changes]
    if not re.search(step.answer, said, re.I):
        faults.append("another answer")
    if by != "template":
        faults.append(f"by {by}")
    verdict = "**" + "; ".join(faults) + "**" if faults else "right"
    line = f"| {step.text} | {verdict} | {took:.1f} s | {said[:150]} |".replace("\n", " ")
    return line, not faults, (await facts(window, result))[:1500] if faults else ""


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
