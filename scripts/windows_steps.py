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
import ctypes
import re
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from jarvis.app import App, build_app
from jarvis.config import load_settings
from jarvis.platform import sendinput
from windows_tasks import Calculator, Pad, Page, Paint, Person, PracticeApp

State = dict[str, str]


@dataclass(frozen=True)
class Say:
    text: str
    changes: State  # what is different afterwards; nothing else may be
    answer: str  # what Jarvis has to say, as a pattern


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
        PracticeApp,
        [
            Say("in Practice, turn on dark mode", {"Dark mode": "true"}, "Dark mode is now on"),
            Say("in Practice, turn on dark mode", {}, "already on"),
            Say("in Practice, turn on the sounds", {}, "Sounds is already on"),
            Say("in Practice, turn the sounds off", {"Sounds": "false"}, "Sounds is now off"),
            Say("in Practice, choose Large as the text size", {"size": "large"}, "Chose Large"),
            Say("in Practice, set the language to Telugu", {"language": "telugu"}, "Chose Telugu"),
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
            Say("press control e in paint", {}, "Pressed Ctrl"),
            Say("in Paint, set the width to 800", {}, "Width.* is now 800"),
            Say("in Paint, set the height to 600", {}, "Height.* is now 600"),
            Say("click OK", {"canvas": "800 x 600"}, "Clicked OK"),
        ],
    ),
    (
        Calculator,
        [
            Say("put the calculator in scientific mode", {"mode": "scientific"}, "Pressed Alt"),
            Say("in Calculator, switch to standard", {"mode": "standard"}, "Pressed Alt"),
        ],
    ),
]


async def main() -> int:
    places = {place.__name__.lower(): (place, steps) for place, steps in STEPS}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", choices=places, help="one window instead of all of them")
    parser.add_argument("--out", type=Path, default=Path("results") / "steps.md")
    args = parser.parse_args()
    if ctypes.windll.shell32.IsUserAnAdmin():
        sendinput.is_elevated = lambda pid: False  # see scripts/windows_tasks.py
    person = Person()
    app = build_app(load_settings(), person)
    await app.services.apps.entries()  # as `jarvis serve` does before your first command
    rows: list[str] = []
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
        args.out.write_text("\n".join([*head, "|---|---|---|---|", *rows]) + "\n", "utf-8")

    for name in [args.only] if args.only else places:
        place, steps = places[name]
        window = None
        try:
            window = place("")
            await asyncio.sleep(1.5)
            for step in steps:
                row, right = await one(app, window, step)
                wrong += not right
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


async def one(app: App, window: Any, step: Say) -> tuple[str, bool]:
    before = window.state()
    began = time.perf_counter()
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
    return line, not faults


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
