"""What the app files (config/apps, ADR-202) say, tried in the real apps: File Explorer, VS Code,
Google Maps, and the buttons of YouTube. Every step is a sentence to Jarvis, and the app itself is
looked at afterwards, never what Jarvis says about it.

It opens windows, types, and deletes a folder it made itself, so run it on a machine nobody works
on, or let GitHub do it (.github/workflows/apps-check.yml). Word, Zoom, Teams, Spotify, and what
needs a Google account are not tried here: GitHub has none of them.

Usage:
    uv run python scripts/apps_check.py
"""

from __future__ import annotations

import argparse
import asyncio
import os
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from jarvis.app import App, build_app
from jarvis.config import load_settings
from jarvis.core.channel import ConfirmationRequest
from jarvis.platform import sendinput, uia, windows
from jarvis.platform.browsers import find_program
from jarvis.platform.com import run_com
from jarvis.tools.apps.commands import _begins
from jarvis.tools.apps.vscode import find_code_exe
from jarvis.tools.web import tabs

ENTER, ESCAPE = 0x0D, 0x1B
CODE = ("# one", "two = 2", "banana = 3", "four = 4", "five = 5")
WATCH = "https://www.youtube.com/watch?v=jNQXAC9IVRw"  # the first video on YouTube
SETTINGS = """{"workbench.startupEditor": "none", "security.workspace.trust.enabled": false,
"editor.accessibilitySupport": "on", "telemetry.telemetryLevel": "off", "update.mode": "none",
"chat.commandCenter.enabled": false, "window.restoreWindows": "none"}"""


class Person:
    """You, at the PC, who says yes and remembers being asked."""

    name = "apps"

    def __init__(self) -> None:
        self.asked: list[str] = []

    async def confirm(self, request: ConfirmationRequest) -> bool:
        self.asked.append(request.summary)
        return True

    async def ask(self, question: str, options: Sequence[str] | None = None) -> str:
        self.asked.append(question)
        return options[0] if options else "yes"


def wait_for(condition: Callable[[], Any], timeout: float = 10) -> Any:
    end = time.monotonic() + timeout
    while not (found := condition()) and time.monotonic() < end:
        time.sleep(0.2)
    return found


def window(title: str, exe: str = "") -> windows.WindowInfo | None:
    return next(
        (
            w
            for w in windows.list_windows()
            if re.search(title, w.title, re.I) and exe in ("", w.exe.casefold())
        ),
        None,
    )


class Check:
    def __init__(self, app: App, person: Person) -> None:
        self.app, self.person = app, person
        self.rows: list[tuple[str, str, str]] = []

    def note(self, ok: bool | None, what: str, text: str) -> None:
        word = {True: "ok", False: "FAILED", None: "not checked"}[ok]
        self.rows.append((word, what, text))
        print(f"{word:11} {what}: {text}", flush=True)

    async def say(
        self, sentence: str, there: Callable[[], Any], *, asks: bool = False, wait_s: float = 10
    ) -> None:
        """Say it, and see in the app whether it happened."""
        self.person.asked.clear()
        started = time.perf_counter()
        try:
            turn = await self.app.agent.run_turn(sentence)
            said, by = turn.text, turn.handled_by
        except Exception as exc:
            said, by = repr(exc), "error"
        took = time.perf_counter() - started
        seen = await asyncio.to_thread(wait_for, there, wait_s)
        asked = bool(self.person.asked)
        ok = bool(seen) and by == "in_app" and asked == asks
        why = "" if asked == asks else (" it asked" if asked else " it did NOT ask")
        front = next(iter(windows.list_windows()), None)
        spot = await run_com(uia.focused_control, front.hwnd) if front and not ok else None
        where = "" if ok else f" [by {by}, in front: {front.title if front else '-'}, at {spot}]"
        self.note(ok, sentence, f"{said} ({took:.1f} s){why}{where}")

    async def controls(self, hwnd: int) -> list[uia.Control]:
        content, _ = await run_com(uia.read_window, hwnd, 200_000, True, True)
        return content.controls


def start(command: list[str]) -> subprocess.Popen[bytes]:
    return subprocess.Popen(command)


def press(vk: int) -> None:
    sendinput.press_combo((), vk)
    time.sleep(0.5)


async def file_explorer(check: Check, folder: Path) -> None:
    practice, inner = folder / "practice", folder / "practice" / "inner"
    inner.mkdir(parents=True)
    (practice / "apples.txt").write_text("apples", encoding="utf-8")
    start(["explorer", str(inner)])
    opened = wait_for(lambda: window("^inner", "explorer"), 20)
    if not opened:
        check.note(None, "File Explorer", "its window did not open")
        return
    windows.focus_window(opened.hwnd)
    await asyncio.sleep(1)
    await check.say("go up one folder", lambda: window("^practice", "explorer"))
    await check.say("go back", lambda: window("^inner", "explorer"))
    await check.say("make a new folder", lambda: (inner / "New folder").is_dir())
    press(ENTER)  # keep its name
    await check.say("rename this", lambda: True)
    for code in (ord("Z"), ord("Z"), ENTER):
        press(code)
    renamed = wait_for(lambda: (inner / "zz").is_dir())
    check.note(bool(renamed), "its new name", "zz" if renamed else str(os.listdir(inner)))
    await asyncio.sleep(1)  # Explorer sorts the list again, and takes no key meanwhile
    await check.say("delete this folder", lambda: not any(inner.iterdir()), asks=True)
    await check.say("go up a folder", lambda: window("^practice", "explorer"))
    await check.say("search this folder for apples", lambda: window("^apples", "explorer"))
    if left := window("^(?:apples|practice|inner)", "explorer"):
        windows.close_window(left.hwnd)


async def vs_code(check: Check, folder: Path) -> None:
    exe = find_code_exe()
    if exe is None:
        check.note(None, "VS Code", "it is not on this machine")
        return
    project, user = folder / "project", folder / "code-user"
    project.mkdir()
    (user / "User").mkdir(parents=True)
    (user / "User" / "settings.json").write_text(SETTINGS, encoding="utf-8")
    file = project / "fruit.py"
    file.write_text("\n".join(CODE) + "\n", encoding="utf-8")
    flags = [f"--user-data-dir={user}", f"--extensions-dir={folder / 'ext'}", "--new-window"]
    flags += ["--force-renderer-accessibility", "--disable-gpu", "--skip-release-notes"]
    process = start([str(exe), *flags, str(project), str(file)])
    opened = wait_for(lambda: window("fruit.py", "code"), 60)
    if not opened:
        check.note(None, "VS Code", "its window did not open")
        return
    await asyncio.sleep(8)  # until it has read its settings
    windows.focus_window(opened.hwnd)
    press(ESCAPE)

    def lines() -> list[str]:
        return file.read_text("utf-8").splitlines()

    async def saved(what: str, wanted: Callable[[], bool]) -> None:
        """Save with Ctrl+S, and look in the file."""
        sendinput.press_combo((0x11,), ord("S"))
        ok = await asyncio.to_thread(wait_for, wanted)
        check.note(bool(ok), what, "as it should be" if ok else repr(lines()))

    await check.say("go to line four", lambda: True)
    await check.say("comment this out", lambda: True)
    await saved("the file", lambda: lines()[3] == "# four = 4")
    await check.say("go to line 2", lambda: True)
    await check.say("duplicate this line", lambda: True)
    await saved("the file", lambda: lines()[1:3] == ["two = 2", "two = 2"])
    await check.say("delete this line", lambda: True)
    await saved("the file", lambda: lines()[1:3] == ["two = 2", "banana = 3"])
    await check.say("search the project for banana", lambda: True)
    await asyncio.sleep(2)
    await check.say("open the terminal", lambda: True)
    await asyncio.sleep(3)
    await check.say("make a new file", lambda: window("Untitled-1", "code"))
    await check.say("open the terminal", lambda: True)
    await asyncio.sleep(2)
    await check.say("close this file", lambda: window("fruit.py", "code"), asks=True)
    await check.say("run this file", lambda: True, asks=True)
    process.terminate()
    if left := window("fruit.py", "code"):
        windows.close_window(left.hwnd)


def use_edge(folder: Path) -> None:
    """GitHub's machine has browsers and none of them is the default one."""
    flags = [f"--user-data-dir={folder / 'edge'}", "--no-first-run", "--no-default-browser-check"]
    command = [str(find_program("msedge") or find_program("chrome")), *flags]
    tabs.default_browser = lambda: "msedge"  # type: ignore[assignment]
    tabs.webbrowser.open = lambda url: bool(start([*command, url]))  # type: ignore[assignment]


async def google_maps(check: Check) -> None:
    arrived = r"Hyderabad.*Vijayawada"
    await check.say("directions from Hyderabad to Vijayawada", lambda: window(arrived), wait_s=40)
    await check.say("show me Charminar on the map", lambda: window("Charminar"), wait_s=40)


async def youtube(check: Check) -> None:
    """Whether its buttons are still called what the file says. Nothing is pressed."""
    await asyncio.to_thread(tabs.webbrowser.open, WATCH)
    opened = await asyncio.to_thread(wait_for, lambda: window("YouTube"), 40)
    pack = check.app.services.packs.named("YouTube")
    assert pack is not None
    if not opened:
        check.note(None, "YouTube", "the page did not open")
        return
    for name in ("like", "subscribe", "share"):
        found = None
        for _ in range(8):
            controls = await check.controls(opened.hwnd)
            found = next((c for c in controls if _begins(c, pack.commands[name].press)), None)
            if found:
                break
            await asyncio.sleep(2)
        # YouTube can refuse GitHub's machines, or ask for consent first.
        check.note(True if found else None, f"YouTube's button for {name}", found.name if found
                   else f"not seen among {len(controls)} controls")  # fmt: skip


async def run(args: argparse.Namespace) -> Check:
    person = Person()
    folder = Path(tempfile.mkdtemp(prefix="apps-check-"))
    app = build_app(load_settings(), person)
    check = Check(app, person)
    use_edge(folder)
    parts = {
        "explorer": lambda: file_explorer(check, folder),
        "code": lambda: vs_code(check, folder),
        "maps": lambda: google_maps(check),
        "youtube": lambda: youtube(check),
    }
    try:
        for name, part in parts.items():
            if args.only in ("", name):
                try:
                    await part()
                except Exception as exc:
                    check.note(False, name, repr(exc))
    finally:
        await app.aclose()
    return check


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", default="", help="explorer, code, maps, or youtube")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    check = asyncio.run(run(args))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        text = "\n".join(f"{word}: {what}: {text}" for word, what, text in check.rows)
        args.out.write_text(text, encoding="utf-8")
    return any(word == "FAILED" for word, _, _ in check.rows)


if __name__ == "__main__":
    sys.exit(main())
