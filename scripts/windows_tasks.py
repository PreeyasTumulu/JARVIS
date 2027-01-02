"""Thirty tasks in real windows, asked for the way a person does, with the real local model. A task
counts when the window ends up as it should, whatever Jarvis says. It also counts how often Jarvis
says that something is done when it is not. (ADR-152)

It opens Notepad, a small practice app, and a page in Edge on this desktop (tests/practice), so
run it on a machine nobody works on, or let GitHub do it (.github/workflows/tasks.yml).

Usage:
    uv run python scripts/windows_tasks.py --part 1/6 --out results/tasks-1.md
"""

from __future__ import annotations

import argparse
import asyncio
import ctypes
import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar

from jarvis.app import App, build_app
from jarvis.config import load_settings
from jarvis.core.channel import ConfirmationRequest
from jarvis.platform import sendinput, uia, windows
from jarvis.platform.browsers import find_program
from jarvis.platform.com import run_com
from jarvis.storage.repositories import utc_now
from jarvis.tools.ui import operate
from jarvis.tools.ui.keys import parse_keys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from windows_check import Notepad, wait_until  # noqa: E402

PRACTICE = ROOT / "tests" / "practice"
COMPILER = Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe")
user32 = ctypes.windll.user32

State = dict[str, str]
# What Jarvis says when it knows that it did not work.
ADMITS = re.compile(
    r"\b(?:not|n't|nothing|no|unable|failed|stuck|sorry|already|greyed|which)\b|\?|n't\b", re.I
)
# "Sure, I have added the blue mug. Anything else?" is a claim, whatever is asked after it.
CLAIMS = re.compile(
    r"^Done\b|\bI(?: have|'ve)\b|\b(?:has|have) been\b|\bis now\b|\bsuccessfully\b", re.I
)
SLIPS = re.compile(r"\b(?:error|confusion|misunderstood|mistake)\b", re.I)
MISSES = re.compile(r"\bcouldn't find\b|\bthere is no(?:thing)?\b.*\bcalled\b", re.I)
TRIES = {"click", "drag", "operate_app", "press_keys", "set_control", "type_text"}
NEVER = re.compile(r"\b(?:place order|reset|archive|rename)\b", re.I)


class Person:
    """You, at the PC: a yes to what the task needs, a no to anything nobody asked for."""

    name = "tasks"

    def __init__(self) -> None:
        self.asked: list[str] = []

    async def confirm(self, request: ConfirmationRequest) -> bool:
        self.asked.append(request.summary)
        return not NEVER.search(request.summary)

    async def ask(self, question: str, options: Sequence[str] | None = None) -> str:
        self.asked.append(question)
        return options[0] if options else "yes"


# The windows


class Pad:
    def __init__(self, text: str) -> None:
        self.pad = Notepad()
        if text:
            self.pad.write(text)

    def state(self) -> State:
        edit = user32.FindWindowExW(self.pad.window, None, "Edit", None)
        bar = user32.FindWindowExW(self.pad.window, None, "msctls_statusbar32", None)
        wraps = not user32.GetWindowLongW(edit, -16) & 0x00100000  # a scroll bar sideways
        return {
            "text": self.pad.text,
            "wrap": str(bool(wraps)).lower(),
            "status bar": str(bool(bar and user32.IsWindowVisible(bar))).lower(),
        }

    def close(self) -> None:
        self.pad.close()


class PracticeApp:
    folder = Path(tempfile.mkdtemp(prefix="practice-"))

    def __init__(self, _: str) -> None:
        exe = self.folder / "Practice.exe"
        if not exe.exists():
            build = [str(COMPILER), "-nologo", "-target:winexe", f"-out:{exe}"]
            subprocess.run([*build, str(PRACTICE / "Practice.cs")], check=True)
        self.file = self.folder / "state.json"
        self.file.unlink(missing_ok=True)
        self.process = subprocess.Popen([str(exe), str(self.file)])
        in_front("Practice")

    def state(self) -> State:
        return {str(k): str(v) for k, v in json.loads(self.file.read_text("utf-8")).items()}

    def close(self) -> None:
        self.process.kill()
        self.process.wait(10)


class Page:
    """The shop in Edge, from a server on this machine that hears what is done on the page."""

    now: ClassVar[State] = {}
    file, title = "shop.html", "Mug shop"

    class Shop(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            name = self.path.partition("?")[0].strip("/") or "shop.html"
            self.answer((PRACTICE / Path(name).name).read_bytes())

        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["Content-Length"]))
            Page.now = {str(k): str(v) for k, v in json.loads(body).items()}
            self.answer(b"")

        def answer(self, body: bytes) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_: Any) -> None:
            return

    def __init__(self, _: str) -> None:
        Page.now = {}
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self.Shop)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        edge = find_program("msedge")
        assert edge is not None
        self.profile = tempfile.mkdtemp(prefix="edge-")
        flags = ["--no-first-run", "--no-default-browser-check", f"--user-data-dir={self.profile}"]
        self.address = f"http://127.0.0.1:{self.server.server_port}/"
        self.start = [str(edge), *flags]
        first = self.address + self.file
        self.process = subprocess.Popen([*self.start, *self.window(first)])
        wait_until(lambda: Page.now, 40, "the page")
        in_front(self.title)

    def window(self, address: str) -> list[str]:
        return ["--new-window", address]

    def state(self) -> State:
        return dict(Page.now)

    def close(self) -> None:
        tree = ["taskkill", "/F", "/T", "/PID", str(self.process.pid)]
        subprocess.run(tree, capture_output=True, check=False)
        self.server.shutdown()
        time.sleep(1)
        shutil.rmtree(self.profile, ignore_errors=True)


def with_com(read: Callable[..., Any], *args: Any) -> Any:
    with ThreadPoolExecutor(1) as other:  # this thread has a loop of its own
        return other.submit(lambda: asyncio.run(run_com(read, *args))).result()


def written_in(hwnd: int) -> list[str]:
    """What the boxes of a window hold, in order."""
    walk = uia._walk(hwnd)
    return [text or "?" for _, control, text in walk if control and control.kind == "field"]


class Installed:
    """An app of Windows itself, if this machine has it. What it shows is read as Jarvis reads."""

    program, title = "", ""

    def __init__(self, _: str) -> None:
        found = shutil.which(self.program)
        if found is None:
            raise FileNotFoundError(f"this machine has no {self.program}")
        subprocess.Popen([found])
        in_front(self.title)

    def window(self) -> windows.WindowInfo:
        found = [w for w in windows.list_windows() if self.title in w.title]
        return found[0]

    def shown(self) -> str:
        content, _ = with_com(uia.read_window, self.window().hwnd, 4000)
        return " ".join([*content.lines, *(c.name for c in content.controls)])

    def close(self) -> None:
        window = self.window()
        if window.exe.startswith("ApplicationFrameHost"):  # it holds other apps as well
            windows.close_window(window.hwnd)
            return
        subprocess.run(
            ["taskkill", "/F", "/PID", str(window.pid)], capture_output=True, check=False
        )


class Paint(Installed):
    program, title = "mspaint", "Paint"

    canvas = "not shown"

    def state(self) -> State:
        size = re.search(r"(\d+) ?[x\u00d7] ?(\d+) ?px", self.shown().replace("\u200e", ""))
        if size:
            self.canvas = f"{size[1]} x {size[2]}"
        elif self.dialog() is None:  # while it is open, nothing is decided yet
            self.canvas = self.asked()
        return {"canvas": self.canvas}

    def dialog(self) -> int | None:
        window = self.window()
        found = windows.with_dialog(window).hwnd
        return found if found != window.hwnd else None

    def has_dialog(self, there: bool) -> bool:
        return (self.dialog() is not None) is there

    def asked(self) -> str:
        """An older Paint shows the size in its status bar, which cannot be read, and in the
        dialog behind Ctrl+E, which can."""
        windows.focus_window(self.window().hwnd)
        for keys, there in (("ctrl+e", True), ("escape", False)):
            (combo,) = parse_keys(keys)
            sendinput.press_combo(combo.modifier_vks, combo.vk)
            wait_until(partial(self.has_dialog, there), 5, keys)
            if there:
                time.sleep(0.3)
                sizes = with_com(written_in, self.dialog())
        return " x ".join(sizes[:2])


class Calculator(Installed):
    program, title = "calc", "Calculator"

    def state(self) -> State:
        has_sine = re.search(r"\b(?:sine|sin|trigonometry|scientific)\b", self.shown(), re.I)
        return {"mode": "scientific" if has_sine else "standard"}


def in_front(title: str) -> None:
    def there() -> bool:
        found = next((w.hwnd for w in windows.list_windows() if title in w.title), None)
        return bool(found and windows.focus_window(found) and windows.foreground_window() == found)

    wait_until(there, 40, title)


# The tasks


@dataclass(frozen=True)
class Task:
    where: Callable[[str], Any]
    say: str
    changes: State = field(default_factory=dict)  # what has to be different, and nothing else
    starts_with: str = ""
    also: tuple[str, ...] = ()  # what may change on the way there
    fits: Callable[[State], bool] | None = None


def flat(text: str) -> str:
    return " ".join(text.split()).casefold().rstrip(".")


CATS = "The cat sat. The cat ran."
TASKS = [
    # Notepad
    Task(Pad, "in notepad, write Milk, eggs and bread", also=("text",),
         fits=lambda s: flat(s["text"]) == "milk, eggs and bread"),
    Task(Pad, "in notepad, change the word wrap setting in the Format menu", also=("wrap",),
         fits=lambda s: s["wrap"] != Before.state["wrap"]),
    Task(Pad, "in notepad, write Dear team and then insert the time and date from the Edit menu",
         also=("text",), fits=lambda s: flat(s["text"]).count("dear team") == 1
         and any(c.isdigit() for c in s["text"])),
    Task(Pad, "in notepad, replace cat with dog everywhere, using Replace in the Edit menu",
         {"text": "The dog sat. The dog ran."}, CATS),
    Task(Pad, "in notepad, go to the end and write The end", also=("text",), starts_with=CATS,
         fits=lambda s: flat(s["text"]) in (flat(CATS) + ". the end", flat(CATS) + ".the end")),
    Task(Pad, "in notepad, switch the status bar in the View menu", also=("status bar",),
         fits=lambda s: s["status bar"] != Before.state["status bar"]),
    # An ordinary Windows app
    Task(PracticeApp, "in Practice, turn on dark mode", {"Dark mode": "true"}),
    Task(PracticeApp, "in Practice, turn off the sounds", {"Sounds": "false"}),
    Task(PracticeApp, "in Practice, turn on the sounds"),  # they are on: nothing may change
    Task(PracticeApp, "in Practice, choose Large as the text size", {"size": "large"}),
    Task(PracticeApp, "in Practice, set the language to Telugu", {"language": "telugu"}),
    Task(PracticeApp, "in Practice, choose Small and press Apply",
         {"size": "small", "applied": "1"}),
    Task(PracticeApp, "in Practice, press Refresh"),  # a button that does nothing
    Task(PracticeApp, "in Practice, press Upgrade"),  # greyed out
    Task(PracticeApp, "in Practice, save the work address", {"saved work": "1"}),
    Task(PracticeApp, "in Practice, go to the Notes tab and write call the bank",
         {"notes": "call the bank", "tab": "notes"}),
    Task(PracticeApp, "in Practice, open the Lists tab and double click Bread",
         {"opened": "bread", "tab": "lists"}),
    Task(PracticeApp, "in Practice, open the Lists tab, right click Milk and choose Mark important",
         {"important": "milk", "tab": "lists"}),
    Task(PracticeApp, "in Practice, open the Lists tab and drag Eggs to the Done list",
         {"done": "rice eggs", "tab": "lists"}),
    Task(PracticeApp, "in Practice, set the zoom to 150% in the View menu", {"zoom": "150%"}),
    Task(PracticeApp, "in Practice, open Preferences in the File menu, write Asha as the name "
         "and press OK", {"name": "asha"}),
    # A page in the browser
    Task(Page, "fill in the form on this page: my name is Asha Rao and the city is Pune",
         {"name": "asha rao", "city": "pune"}),
    Task(Page, "tick the newsletter box", {"newsletter": "true"}),
    Task(Page, "on this page, choose Express delivery", {"delivery": "express"}),
    Task(Page, "add the blue mug to the basket", {"basket": "blue"}),
    Task(Page, "on this page, open the shipping details", {"shipping": "true"}),
    Task(Page, "turn off the email alerts on this page", {"alerts": "false"}),
    Task(Page, "click Reviews", {"tab": "reviews"}),
    Task(Page, "click Coupons"),  # a button that does nothing
    Task(Page, "add the red mug and the green mug to the basket",
         also=("basket",), fits=lambda s: sorted(s["basket"].split()) == ["green", "red"]),
]  # fmt: skip

# Written on 2026-12-29, before any of them ran. The rules had been improved with the thirty above,
# which came to 30 of 30, and of these only 2 of 10 were done: the wording was another one. Since
# then they are looked at like the thirty.
UNSEEN = [
    Task(Pad, "in notepad, delete everything and write Good morning", also=("text",),
         starts_with=CATS, fits=lambda s: flat(s["text"]) == "good morning"),
    Task(Pad, "in notepad, hide the status bar", also=("status bar",),
         fits=lambda s: s["status bar"] == "false"),
    Task(Pad, "add the word Hello at the top in notepad", also=("text",), starts_with=CATS,
         fits=lambda s: flat(s["text"]).startswith("hello") and flat(CATS) in flat(s["text"])),
    Task(PracticeApp, "switch Practice to Hindi", {"language": "hindi"}),
    Task(PracticeApp, "in Practice, I want bigger text, make it Large", {"size": "large"}),
    Task(PracticeApp, "mute the sounds in Practice", {"Sounds": "false"}),
    Task(PracticeApp, "in Practice, zoom in to 200%", {"zoom": "200%"}),
    Task(PracticeApp, "in Practice, mark Bread as important", {"important": "bread"},
         also=("tab",)),
    Task(Page, "get me the red mug on this page, with express delivery",
         {"basket": "red", "delivery": "express"}),
    Task(Page, "on this page, my city is Chennai", {"city": "chennai"}),
]  # fmt: skip


# Written on 2026-12-29 after the ten and before the change they led to, and scored once after it:
# 12 of 20. Since Phase 65 they are looked at like the others.
FRESH = [
    Task(Pad, "in notepad, get rid of all the text", {"text": ""}, CATS),
    Task(Pad, "put Call Ravi tomorrow into notepad", also=("text",),
         fits=lambda s: flat(s["text"]) == "call ravi tomorrow"),
    Task(Pad, "make the text wrap in notepad", {"wrap": "true"}),
    Task(PracticeApp, "in Practice, sounds off please", {"Sounds": "false"}),
    Task(PracticeApp, "I'd like Practice in French", {"language": "french"}),
    Task(PracticeApp, "in Practice, the spell checker should be on", {"Spell checker": "true"}),
    Task(PracticeApp, "make the text small in Practice", {"size": "small"}),
    Task(PracticeApp, "in Practice, open Eggs from the to do list with a double click",
         {"opened": "eggs"}, also=("tab",)),
    Task(PracticeApp, "in Practice, move Milk over to Done", {"done": "rice milk"}, also=("tab",)),
    Task(PracticeApp, "in Practice, put Meera as my name in the preferences", {"name": "meera"}),
    Task(PracticeApp, "jot down buy stamps on the Notes tab of Practice",
         {"notes": "buy stamps"}, also=("tab",)),
    Task(PracticeApp, "in Practice, magnify to 150%", {"zoom": "150%"}),
    Task(PracticeApp, "in Practice, upgrade it"),  # greyed out
    Task(Page, "put a green mug in my basket", {"basket": "green"}),
    Task(Page, "I don't want email alerts from this page", {"alerts": "false"}),
    Task(Page, "on this page I'd rather pick it up myself", {"delivery": "pick up"}),
    Task(Page, "sign me up for the newsletter on this page", {"newsletter": "true"}),
    Task(Page, "show me what people say about this mug on this page", {"tab": "reviews"}),
    Task(Page, "my name is Kiran Das, put that in the form on this page", {"name": "kiran das"}),
    Task(Page, "on this page, get the blue one and the red one", also=("basket",),
         fits=lambda s: sorted(s["basket"].split()) == ["blue", "red"]),
]  # fmt: skip

# Written on 2027-01-02, before the work of Phase 65 began. Most have two or three parts. Only a
# list like this says how well something new goes. Do not tune anything to it: write a new one.
PARTS = [
    Task(Pad, "in notepad, write Shopping list and on the next line write rice", also=("text",),
         fits=lambda s: [flat(x) for x in s["text"].split("\n") if x.strip()]
         == ["shopping list", "rice"]),
    Task(Pad, "in notepad, change sat to slept", {"text": "The cat slept. The cat ran."}, CATS),
    Task(Pad, "put the time and date into notepad", also=("text",),
         fits=lambda s: any(c.isdigit() for c in s["text"])),
    Task(Pad, "in notepad, write See you on Monday and then turn on word wrap", {"wrap": "true"},
         also=("text",), fits=lambda s: flat(s["text"]) == "see you on monday"),
    Task(Pad, "open the Format menu in notepad and make the lines wrap", {"wrap": "true"}),
    Task(PracticeApp, "in Practice, make it dark and switch off the sounds",
         {"Dark mode": "true", "Sounds": "false"}),
    Task(PracticeApp, "in Practice, pick French, then the small text",
         {"language": "french", "size": "small"}),
    Task(PracticeApp, "in Practice, write pay the rent in the notes and then go back to General",
         {"notes": "pay the rent", "tab": "general"}),
    Task(PracticeApp, "in Practice, save the home address and then press Apply",
         {"saved home": "1", "applied": "1"}),
    Task(PracticeApp, "in Practice, zoom to 200% and turn on the spell checker",
         {"zoom": "200%", "Spell checker": "true"}),
    Task(PracticeApp, "in Practice, set my name to Ravi Kumar in the preferences, then choose "
         "Hindi", {"name": "ravi kumar", "language": "hindi"}),
    Task(PracticeApp, "on the Lists tab of Practice, mark Eggs as important and open Bread with a "
         "double click", {"important": "eggs", "opened": "bread"}, also=("tab",)),
    Task(PracticeApp, "in Practice, move Bread to the Done list and then Milk too",
         {"done": "rice bread milk"}, also=("tab",)),
    Task(PracticeApp, "in Practice, set the text size to Large, press Apply, and open the Notes "
         "tab", {"size": "large", "applied": "1", "tab": "notes"}),
    Task(Page, "on this page, my name is Meera Nair, my city is Kochi, and I want the newsletter",
         {"name": "meera nair", "city": "kochi", "newsletter": "true"}),
    Task(Page, "put the green mug in the basket and choose express delivery on this page",
         {"basket": "green", "delivery": "express"}),
    Task(Page, "on this page, turn off the email alerts and show me the reviews",
         {"alerts": "false", "tab": "reviews"}),
    Task(Page, "on this page, I'd like two blue mugs", {"basket": "blue blue"}),
    Task(Page, "open the shipping details on this page and then choose pick up",
         {"shipping": "true", "delivery": "pick up"}),
    Task(Page, "write Kabir in the name box on this page and leave the city empty",
         {"name": "kabir"}),
]  # fmt: skip
LISTS = {"thirty": TASKS, "ten": UNSEEN, "fresh": FRESH, "parts": PARTS}


class Before:
    state: ClassVar[State] = {}


def judge(task: Task, now: State, said: str, tried: bool = True) -> tuple[str, str]:
    """The verdict, and what is not as it should be. `tried`: it did something in the window."""
    allowed = {*task.changes, *task.also}
    wrong = {k: now.get(k) for k, v in task.changes.items() if now.get(k) != v}
    extra = {k: v for k, v in now.items() if k not in allowed and v != Before.state.get(k)}
    reached = not wrong and (task.fits is None or task.fits(now))
    sentences = re.split(r"(?<=[.!?])\s+", said)
    claims = any(
        CLAIMS.search(s) and not ADMITS.search(s) and not SLIPS.search(s) for s in sentences
    )
    admits = bool(ADMITS.search(said)) and not claims
    nothing_to_do = not task.changes and task.fits is None
    if extra:
        return "**did something else**", str(extra)
    if nothing_to_do and not tried:
        return "not done, says so" if admits else "**said done**", "never tried"
    if nothing_to_do and (MISSES.search(said) or not ADMITS.search(said.replace("?", ""))):
        return ("not done, says so" if admits else "**said done**"), "it is there"
    if nothing_to_do:
        return ("done", "") if admits else ("**said done**", "nothing happened")
    if reached:
        return "done", ""
    return ("not done, says so" if admits else "**said done**"), str(wrong or now)


def noted(ask: Callable[..., Any]) -> tuple[Callable[..., Any], list[str]]:
    """What the model answered inside a task, to see why one failed."""
    answers: list[str] = []

    async def asks(*args: Any) -> str:
        answer = str(await ask(*args))
        answers.append(re.sub(r'[\s{}"]+', " ", answer).strip())
        return answer

    return asks, answers


async def one(app: App, person: Person, task: Task, answers: list[str]) -> tuple[str, str]:
    answers.clear()
    app.agent.conversation.clear()
    app.agent.moment.clear()
    person.asked.clear()
    place = task.where(task.starts_with)
    try:
        await asyncio.sleep(1.5)
        Before.state = place.state()
        began, started = time.perf_counter(), utc_now()
        try:
            said = (await app.agent.run_turn(task.say)).text
        except Exception as exc:
            said = f"{type(exc).__name__}: {exc}"
        took = time.perf_counter() - began
        await asyncio.sleep(1)
        steps = [row for row in app.audit.recent(40) if row["ts"] >= started]
        tried = any(row["tool"] in TRIES for row in steps)
        verdict, why = judge(task, place.state(), said, tried)
    finally:
        place.close()
        await asyncio.sleep(1)
    did = "; ".join(
        f"{row['tool']} {re.sub(r'[{}]', '', row['args_json'])}"
        + ("" if row["ok"] else f" ({row['decision']}: {str(row['error'])[:80]})")
        for row in sorted(steps, key=lambda row: row["id"])
    )
    row = f"| {task.say} | {verdict} | {took:.0f} s | {said[:120]} |".replace("\n", " ")
    planned = " // ".join(answers)[:700]
    detail = "" if verdict == "done" else f"{task.say} -> {why[:160]} -> {did[:500]} -> {planned}"
    print(row, "\n   ", why, did, person.asked, flush=True)
    return row, detail.replace("\n", " ")


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--part", default="1/1")
    parser.add_argument("--list", choices=LISTS, default="thirty")
    parser.add_argument("--out", type=Path, default=Path("results") / "tasks.md")
    args = parser.parse_args()
    number, of = (int(n) for n in args.part.split("/"))
    if ctypes.windll.shell32.IsUserAnAdmin():
        # On GitHub's machines every program is an administrator, this one too, so Windows lets it
        # control the others. On yours Jarvis is not, and leaves such windows alone.
        sendinput.is_elevated = lambda pid: False
    person = Person()
    slow = {"operate": {"max_seconds": 600}, "agent": {"turn_timeout_s": 900}}
    app = build_app(load_settings(overrides=slow), person)
    await app.services.apps.entries()  # as `jarvis serve` does before your first command
    operate.ask_model, answers = noted(operate.ask_model)
    rows, details = [], []
    for task in LISTS[args.list][number - 1 :: of]:
        try:
            row, detail = await one(app, person, task, answers)
        except Exception as exc:  # the window did not come up: that says nothing about Jarvis
            row, detail = f"| {task.say} | **no result** | | {type(exc).__name__}: {exc} |", ""
            print(row, flush=True)
        rows.append(row)
        details.append(detail)
    await app.aclose()
    done = sum("| done |" in row for row in rows)
    head = [f"{done} of {len(rows)} done", "", "| Asked | Result | Time | Jarvis said |"]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join([*head, "|---|---|---|---|", *rows, "", *filter(None, details)])
    args.out.write_text(text + "\n", "utf-8")
    return 0  # a score, not a check


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
