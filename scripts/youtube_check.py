"""The browser tools on the real YouTube, in a browser window of their own (Phase 45).

Opens a muted window with an empty profile, then plays, skips, searches, and changes tabs with the
same code Jarvis uses, and looks at the page after every step. Your own tabs and windows are never
read: the tools are shown this one window and no other. It takes the front for about a minute, so
keep your hands off the keyboard meanwhile.

Usage:
    uv run python scripts/youtube_check.py
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx

from jarvis.config import load_settings
from jarvis.platform import sendinput, uia, web_page, windows
from jarvis.platform.browsers import find_brave, find_program
from jarvis.platform.com import run_com
from jarvis.tools.apps.front import has_tabs
from jarvis.tools.web import sites, tabs, youtube

ROOT = Path(__file__).resolve().parents[1]
RESULTS = "https://www.youtube.com/results?search_query=lofi+beats"
LONGEST_S = 170


class Skipped(Exception):
    """YouTube did not show what the check needs. Not Jarvis's fault, and not a pass either."""


class Window:
    """A browser window with a profile of its own, deleted afterwards."""

    def __init__(self, url: str) -> None:
        program = find_brave() or find_program("msedge") or find_program("chrome")
        if program is None:
            raise SystemExit("No Brave, Edge, or Chrome found.")
        self.profile = Path(tempfile.mkdtemp(prefix="youtube-check-"))
        self.command = [str(program), f"--user-data-dir={self.profile}", "--mute-audio"]
        self.command += ["--no-first-run", "--no-default-browser-check", "--window-size=1200,900"]
        before = {w.hwnd for w in windows.list_windows()}
        self.process = subprocess.Popen([*self.command, url])
        self.hwnd = 0
        end = time.monotonic() + 40
        while not self.hwnd and time.monotonic() < end:
            time.sleep(0.3)
            new = [w for w in windows.list_windows() if w.hwnd not in before and has_tabs(w)]
            self.hwnd = new[0].hwnd if new else 0
        if not self.hwnd:
            self.close()
            raise SystemExit("The browser window did not open.")
        self._all_windows = windows.list_windows

    def only(self) -> list[windows.WindowInfo]:
        return [w for w in self._all_windows() if w.hwnd == self.hwnd]

    def title(self) -> str:
        return next((w.title for w in self.only()), "")

    async def open_page(self, url: str, exe: str = "") -> bool:
        before = self.title()
        await asyncio.to_thread(subprocess.Popen, [*self.command, url])
        for _ in range(50):
            await asyncio.sleep(0.2)
            if self.title() != before:
                break
        return True

    def close(self) -> None:
        subprocess.run(
            ["taskkill", "/PID", str(self.process.pid), "/T", "/F"],
            capture_output=True,
            check=False,
        )
        time.sleep(1)
        shutil.rmtree(self.profile, ignore_errors=True)


class Check:
    def __init__(self, window: Window, ctx: Any) -> None:
        self.window, self.ctx = window, ctx
        self.lines: list[str] = []
        self.failed = 0
        self.data: dict[str, Any] = {}  # of the last tool that ran

    def note(self, ok: bool | None, name: str, text: str) -> None:
        self.failed += ok is False
        word = {True: "ok", False: "FAILED", None: "not checked"}[ok]
        self.lines.append(f"{word:11} {name}: {text}")
        print(self.lines[-1], flush=True)

    async def address(self) -> str:
        with contextlib.suppress(Exception):
            return await run_com(web_page.address, self.window.hwnd)
        return ""

    async def player(self) -> web_page.Player | None:
        with contextlib.suppress(Exception):
            return await run_com(web_page.player, self.window.hwnd)
        return None

    async def videos(self, before: list[web_page.Link] | None = None) -> list[web_page.Link]:
        """The videos on the page. After a search the old ones (`before`) stay for a moment."""
        old = {link.address for link in before or []}
        for _ in range(40):
            found = await self.listed()
            if len(found) > 3 and not old & {link.address for link in found[:3]}:
                return found
            windows.focus_window(self.window.hwnd)
            await asyncio.sleep(0.5)
        raise Skipped("YouTube showed no list of videos")

    async def listed(self) -> list[web_page.Link]:
        with contextlib.suppress(Exception):
            return youtube.videos(await run_com(web_page.links, self.window.hwnd))
        return []

    async def use(self, name: str, tool: Any, *, sure: bool = True, **args: Any) -> bool:
        """One call of a tool. `sure`: it has to have seen for itself that it worked."""
        started = time.perf_counter()
        try:
            result = await tool.fn(self.ctx, **args)
        except Exception as exc:
            self.note(False, name, f"{type(exc).__name__}: {exc}")
            return False
        self.data = result.data or {}
        ok = bool(self.data.get("checked", True)) or not sure
        said = f"{result.speech!r} in {time.perf_counter() - started:.1f} s"
        if ok:
            self.note(True, name, said)
            return True
        page = await self.page()
        if "not a bot" in page.replace("\u2019", "'"):  # then nobody can play it on this machine
            self.note(None, name, "YouTube wants a person to sign in here before it plays")
        else:
            self.note(False, name, said)
            front = windows.foreground_window() == self.window.hwnd
            self.lines.append(f"    in front: {front}, {await self.player()}")
            self.lines.append(f"    {await self.address()}: {page[:700]}")
        return False

    async def page(self) -> str:
        """The page's words. It is nobody's page, so they can be printed."""
        with contextlib.suppress(Exception):
            content, _ = await run_com(uia.read_window, self.window.hwnd, 6000)
            return " | ".join(content.lines)
        return ""

    async def came_to(self, part: str) -> bool:
        """Whether the page's address gets this in it. A page needs a moment to change."""
        for _ in range(20):
            if part in await self.address():
                return True
            await asyncio.sleep(0.25)
        return False

    async def run(self) -> None:
        second = youtube.at(await self.videos(), 2)
        await self.use("play the second video", youtube.play_youtube, position=2)
        same = await self.came_to(youtube.video_id(second.address))
        self.note(same, "it was the second one", "by its address")
        await self.use_player()
        before = await self.listed()  # the videos beside this one, if there are any
        await self.use("search for jazz piano", sites.search_here, query="jazz piano")
        found = await self.came_to("search_query=jazz")
        self.note(found, "the results are for jazz piano", "by the address")
        started = time.perf_counter()
        third = (await self.videos(before))[2]
        self.note(True, "the new list was there", f"{time.perf_counter() - started:.1f} s later")
        words = " ".join([w for w in youtube.title(third).split() if w.isalnum()][:3])
        await self.use("play a video by its title", youtube.play_youtube, query=words)
        source = f"{words!r}, by {self.data.get('from')}"
        self.note(self.data.get("from") == "the page", "it was found on the page", source)
        await self.use(
            "play a video by a search", youtube.play_youtube, query="how to tie a bow tie"
        )
        await self.use_tabs()

    async def use_player(self) -> None:
        now = await self.player()
        if now is None or not now.playing:
            self.note(None, "the player", "the video does not play here")
            return
        control = youtube.video_control
        await self.use("skip ahead 30 seconds", control, action="forward", amount=30)
        await self.use("go back 10 seconds", control, action="back", amount=10)
        for action in ("full_screen", "exit_full_screen", "mute", "unmute"):
            await self.use(action.replace("_", " "), control, action=action)
        if (await self.player() or now).captions is None:
            self.note(None, "captions", "this video has none")
        else:
            await self.use("captions on", control, action="captions_on")
            await self.use("captions off", control, action="captions_off")
        await self.use("theater mode", control, sure=False, action="theater")
        for speed in (2.0, 1.0):
            await self.use(f"speed {speed:g}", control, sure=False, action="speed", amount=speed)
            measured = await self.speed()
            right = None if measured is None else abs(measured - speed) < 0.4
            self.note(right, f"it plays at {speed:g}", f"measured {measured}")
        await self.use("start over", control, action="restart")

    async def speed(self) -> float | None:
        """Seconds of video in a second, from where the video is."""
        first, started = await self.player(), time.perf_counter()
        await asyncio.sleep(6)
        last, took = await self.player(), time.perf_counter() - started
        was = youtube.times(first.place) if first else None
        now = youtube.times(last.place) if last else None
        return round((now[0] - was[0]) / took, 2) if was and now else None

    async def use_tabs(self) -> None:
        before = len(await run_com(web_page.tabs, self.window.hwnd))
        self.note(before == 2, "the search opened a tab of its own", f"{before} tabs")
        tab = tabs.browser_tab
        await self.use("go to the first tab", tab, action="switch", tab="first")
        await self.use("go to the bow tie tab", tab, action="switch", tab="bow tie")
        await self.use("close the bow tie tab", tab, action="close", tab="bow tie")
        after = len(await run_com(web_page.tabs, self.window.hwnd))
        self.note(after == before - 1, "one tab fewer", f"{after} tabs")


async def nothing() -> None:
    """In place of pausing what plays: that could be your own music."""


async def check(window: Window) -> Check:
    settings = load_settings(ROOT / "config", include_local=False)
    async with httpx.AsyncClient() as http:
        services = SimpleNamespace(data=SimpleNamespace(api=SimpleNamespace(http=http)))
        done = Check(window, SimpleNamespace(settings=settings, services=services))
        try:
            await asyncio.wait_for(done.run(), LONGEST_S)
        except Skipped as exc:
            # Without any list at the start YouTube is not there for us; later it is a failure.
            done.note(False if done.lines else None, "the rest", str(exc))
        except Exception as exc:
            done.note(False, "the check itself", f"{type(exc).__name__}: {exc}")
        return done


def main() -> int:
    window = Window(RESULTS)
    windows.list_windows = window.only  # type: ignore[assignment]
    for module in (youtube, sites, tabs):
        module.open_page = window.open_page  # type: ignore[attr-defined]
    youtube.pause_others = nothing
    if sendinput.is_elevated(os.getpid()):  # GitHub's machines: then Windows blocks nothing
        sendinput.is_elevated = lambda pid: False
    try:
        done = asyncio.run(check(window))
    finally:
        window.close()
    if os.environ.get("GITHUB_ACTIONS") == "true":  # its log needs a sign-in to read
        kind = "error" if done.failed else "notice"
        text = "\n".join(done.lines).replace("%", "%25").replace("\n", "%0A")
        print(f"::{kind} title=YouTube check::{text}", flush=True)
    return 1 if done.failed else 0


if __name__ == "__main__":
    sys.exit(main())
