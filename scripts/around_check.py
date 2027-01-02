"""What goes on around Jarvis, tried on a real Windows desktop (Phase 59): a file dragged from
Explorer onto the notch, Explorer's own copy window, a download, music from a browser, and the
switches for the microphone and the radios.

It moves the mouse and mutes the microphone, so it is for a PC nobody works on: the "Windows check"
workflow runs it on GitHub.

Usage:
    uv run python scripts/around_check.py --out around-results
"""

from __future__ import annotations

import argparse
import asyncio
import ctypes
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
import wave
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from PIL import ImageGrab

from jarvis.config import NotchSettings
from jarvis.notch.around import Downloads, Percentages, list_downloads
from jarvis.notch.model import Around, NotchModel, Song
from jarvis.notch.presence import Notch, NotchChannel
from jarvis.platform import camera, layered, media, radios, uia, volume, windows
from jarvis.platform.browsers import find_program
from jarvis.platform.com import run_com

user32 = ctypes.windll.user32
TITLE, ARTIST = "Paper Boats", "The Lanterns"
PAGE = f"""<!doctype html><title>A made-up song</title><audio id="a" src="song.wav" loop></audio>
<script>onload = () => {{
  navigator.mediaSession.metadata = new MediaMetadata({{title: "{TITLE}", artist: "{ARTIST}"}});
  document.getElementById("a").play();
}}</script>"""


Program = subprocess.Popen[bytes]


class Failed(Exception):
    pass


def start_program(*command: str) -> Program:
    return subprocess.Popen(command)


def check(condition: object, message: str) -> None:
    if not condition:
        raise Failed(message)


async def until(look: Callable[[], Awaitable[Any]], seconds: float, what: str) -> Any:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        found = await look()
        if found:
            return found
        await asyncio.sleep(0.2)
    raise Failed(f"waited {seconds:.0f} s for {what}")


async def window_named(words: str, class_name: str = "") -> int:
    async def look() -> int:
        for window in await asyncio.to_thread(windows.list_windows):
            if words in window.title and class_name in window.class_name:
                return window.hwnd
        return 0

    return int(await until(look, 30, f"a window called {words}"))


def item_area(hwnd: int, name: str) -> tuple[int, int, int, int] | None:
    for element in uia._elements(hwnd):
        if str(element.CachedName).startswith(name):
            box = element.CachedBoundingRectangle
            if box.right - box.left > 10:
                return box.left, box.top, box.right, box.bottom
    return None


class Checks:
    def __init__(self, out: Path) -> None:
        self.out = out
        self.folder = Path(tempfile.mkdtemp(prefix="around-"))
        self.rows: list[str] = []

    def picture(self, name: str) -> None:
        image = ImageGrab.grab()
        image.crop((0, 0, image.width, image.height // 2)).save(self.out / f"{name}.png")

    async def run(self, name: str, step: Callable[[], Awaitable[str]]) -> None:
        print(f"-- {name}", flush=True)
        try:
            row = f"pass: {name}: {await step()}"
        except Exception as exc:
            if not isinstance(exc, Failed):
                traceback.print_exc()
            self.picture("failed-" + re.sub(r"\W+", "-", name))
            row = f"FAIL: {name}: {type(exc).__name__}: {exc}"
        print(row, flush=True)
        self.rows.append(row)

    async def dropped(self) -> str:
        """Pick the file up in Explorer, carry it to the top of the screen, and let go."""
        file = self.folder / "carry-me.txt"
        file.write_text("The numbers are good.", encoding="utf-8")
        model = NotchModel(time.monotonic)
        notch = Notch(NotchSettings(hide_from_capture=False), model, NotchChannel(model))
        got: list[list[str]] = []
        notch.on_drop(got.append)
        check(await asyncio.to_thread(notch.start), f"the notch did not start: {notch.error}")
        start_program("explorer.exe", f"/select,{file}")
        hwnd = await window_named(self.folder.name)
        try:
            await asyncio.to_thread(windows.focus_window, hwnd)
            user32.MoveWindow(hwnd, 60, 260, 800, 440, True)
            await asyncio.sleep(1.5)
            box = await until(lambda: run_com(item_area, hwnd, "carry-me"), 15, "the file")
            start = box[0] + 30, (box[1] + box[3]) // 2
            end = layered.screen_width() // 2, 24
            check(not notch._model.view(time.time()).visible, "the notch was there before")
            seen = await asyncio.to_thread(self._carry, start, end, notch)
            check(seen, "the notch did not offer to take it")

            async def there() -> bool:
                return bool(got)

            await until(there, 5, "the file in the notch")
            # The path may be spelled the short way here (RUNNER~1), and Explorer writes it out.
            check(len(got) == 1 and len(got[0]) == 1, f"it got {got}")
            same = await asyncio.to_thread(os.path.samefile, got[0][0], file)
            check(same, f"it got another file: {got}")
            await asyncio.sleep(0.5)
            check(not notch._model.view(time.time()).visible, "it still says drop it here")
            check(file.exists(), "the file is gone from its folder")
            return "the notch opened for it and got its path; the file stayed where it was"
        finally:
            await asyncio.to_thread(notch.close)
            user32.PostMessageW(hwnd, 0x0010, 0, 0)

    def _carry(self, start: tuple[int, int], end: tuple[int, int], notch: Notch) -> bool:
        user32.SetCursorPos(*start)
        time.sleep(0.3)
        user32.mouse_event(2, 0, 0, 0, 0)
        try:
            time.sleep(0.2)
            for turn in range(1, 41):
                x, y = (round(a + (b - a) * turn / 40) for a, b in zip(start, end, strict=True))
                user32.SetCursorPos(x, y)
                user32.mouse_event(1, 0, 0, 0, 0)
                time.sleep(0.025)
            offered = False
            for _ in range(30):
                user32.mouse_event(1, 1, 0, 0, 0)
                time.sleep(0.05)
                user32.mouse_event(1, -1 & 0xFFFFFFFF, 0, 0, 0)
                time.sleep(0.05)
                offered = offered or notch._model.view(time.time()).label == "Drop it here"
            self.picture("drop-it-here")
            return offered
        finally:
            user32.mouse_event(4, 0, 0, 0, 0)

    async def copying(self) -> str:
        """Explorer copies a big file, and its window tells how far it is."""
        big, target = self.folder / "big.bin", self.folder / "copy"
        target.mkdir()
        with big.open("wb") as file:
            for _ in range(5000):
                file.write(os.urandom(1_000_000))
        script = (
            f"$s = New-Object -ComObject Shell.Application; $s.NameSpace('{target}')"
            f".CopyHere('{big}'); Start-Sleep 60"
        )
        helper = start_program("powershell.exe", "-NoProfile", "-Command", script)
        titles, shares, seen, done = Percentages(), list[float](), set[str](), list[str]()
        try:
            end = time.monotonic() + 75
            while time.monotonic() < end and not done:
                listed = await asyncio.to_thread(windows.list_windows)
                seen |= {f"{w.title} [{w.class_name}]" for w in listed if "%" in w.title}
                jobs, over = titles.look(listed, time.monotonic())
                shares += [job.share or 0 for job in jobs if job.name == "Copying"]
                if len(shares) == 3:
                    self.picture("copying")
                done += [one.name for one in over]
                if (target / "big.bin").exists() and not jobs and shares:
                    break
                await asyncio.sleep(0.3)
        finally:
            helper.kill()
        check(shares, f"no progress was seen; windows with a percentage: {sorted(seen)[:5]}")
        check(shares == sorted(shares), f"it went back: {shares}")
        percent = [round(share * 100) for share in shares]
        return (
            f"{len(shares)} looks, from {percent[0]} to {percent[-1]} percent; at the end: {done}"
        )

    async def downloading(self) -> str:
        """A real download with the browser that is here, from a server of our own."""
        browser = find_program("msedge") or find_program("chrome")
        check(browser, "no browser here")
        size = 30_000_000

        async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            await reader.readuntil(b"\r\n\r\n")
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Type: application/octet-stream\r\n"
                b'Content-Disposition: attachment; filename="lecture-notes.bin"\r\n'
                b"Content-Length: %d\r\n\r\n" % size
            )
            for _ in range(30):
                writer.write(bytes(size // 30))
                await writer.drain()
                await asyncio.sleep(0.5)
            writer.close()

        server = await asyncio.start_server(serve, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        profile, folder = self.folder / "profile", Path.home() / "Downloads"
        process = self._browse(str(browser), profile, f"http://127.0.0.1:{port}/file")
        loads, names, details, done = Downloads(), set[str](), list[str](), list[str]()
        try:
            end = time.monotonic() + 60
            while time.monotonic() < end and not done:
                listing = await asyncio.to_thread(list_downloads, folder)
                names |= {name for name in listing if name.endswith((".crdownload", ".part"))}
                jobs, over = loads.look(listing, time.monotonic())
                details += [job.detail for job in jobs]
                done += [one.path for one in over]
                await asyncio.sleep(1)
        finally:
            server.close()
            self._end(process)
        check(details, f"no download was seen; unfinished files: {sorted(names)}")
        check(done == ["lecture-notes.bin"], f"at the end it said {done}")
        (folder / "lecture-notes.bin").unlink(missing_ok=True)
        return f"{details[0]} to {details[-1]}, then {done[0]} (as {sorted(names)[0]} on the way)"

    async def music(self) -> str:
        """A page plays a song with a name, and a click on the bubble pauses it."""
        browser = find_program("msedge") or find_program("chrome")
        check(browser, "no browser here")
        with wave.open(str(self.folder / "song.wav"), "wb") as song:
            song.setparams((1, 2, 8000, 0, "NONE", ""))
            song.writeframes(b"\x00\x08\x00\xf8" * 8000 * 20)
        (self.folder / "song.html").write_text(PAGE, encoding="utf-8")
        page = (self.folder / "song.html").as_uri()
        flag = "--autoplay-policy=no-user-gesture-required"
        process = self._browse(str(browser), self.folder / "music", page, flag)
        try:

            async def playing() -> media.MediaState | None:
                state = await media.current(details=True)
                return (
                    state if state and (state.title, state.status) == (TITLE, "playing") else None
                )

            first = await until(playing, 40, "the song")
            await asyncio.sleep(3)
            second = await media.current(details=True)
            if second is None:
                raise Failed("the song went away")
            moved = second.position_s - first.position_s
            check(2 < moved < 5, f"in 3 seconds the song went on by {moved:.1f} s")
            await self._show(Song(first.title, first.artist, began=time.time() - first.position_s))
            await media.control("toggle")

            async def paused() -> bool:
                state = await media.current()
                return state is not None and state.status == "paused"

            await until(paused, 5, "the pause")
            return f"{first.title} by {first.artist} in {first.app}, {moved:.1f} s on after 3 s"
        finally:
            self._end(process)

    async def _show(self, song: Song) -> None:
        """A picture of every bubble, for whoever looks at the results."""
        model = NotchModel(time.monotonic)
        notch = Notch(NotchSettings(hide_from_capture=False), model, NotchChannel(model))
        check(await asyncio.to_thread(notch.start), f"the notch did not start: {notch.error}")
        try:
            for name, what in (("music", Around(song=song)), ("mic", Around(mic_off=True))):
                notch.show_around(what)
                await asyncio.sleep(2)
                self.picture(f"bubble-{name}")
                check(len(notch.buttons) == 1, f"the {name} bubble cannot be pressed")
        finally:
            await asyncio.to_thread(notch.close)

    async def microphone(self) -> str:
        found = await run_com(volume.mute_microphones, True)
        check(found, "there is no microphone here")
        check(await run_com(volume.microphone_muted), "it is not muted")
        await run_com(volume.mute_microphones, False)
        check(not await run_com(volume.microphone_muted), "it is still muted")
        return f"{found} off and on again"

    async def switches(self) -> str:
        """This PC has no radios and no camera: what is said then."""
        states = {kind: await radios.is_on(kind) for kind in ("wifi", "bluetooth")}
        try:
            await camera.take_picture(self.folder / "photo.jpg")
            photo = "a photo was taken"
        except camera.CameraError as exc:
            photo = str(exc)
        return f"{states}; camera: {photo}"

    def _browse(self, browser: str, profile: Path, page: str, *more: str) -> Program:
        quiet = ["--no-first-run", "--no-default-browser-check", f"--user-data-dir={profile}"]
        return start_program(browser, *quiet, *more, "--new-window", page)

    def _end(self, process: Program) -> None:
        tree = ["taskkill", "/F", "/T", "/PID", str(process.pid)]
        subprocess.run(tree, capture_output=True, check=False)
        time.sleep(1)

    async def everything(self) -> int:
        await self.run("a file dropped on the notch", self.dropped)
        await self.run("music from a browser", self.music)
        await self.run("a download", self.downloading)
        await self.run("Explorer copies a big file", self.copying)
        await self.run("the microphone", self.microphone)
        await self.run("the radios and the camera", self.switches)
        shutil.rmtree(self.folder, ignore_errors=True)
        (self.out / "results.md").write_text("\n".join(self.rows) + "\n", encoding="utf-8")
        if os.environ.get("GITHUB_ACTIONS") == "true":
            text = "\n".join(self.rows).replace("%", "%25").replace("\r", "").replace("\n", "%0A")
            print(f"::notice title=Around::{text[:3900]}", flush=True)
        return int(any(row.startswith("FAIL") for row in self.rows))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("around-results"))
    out: Path = parser.parse_args().out
    out.mkdir(parents=True, exist_ok=True)
    layered.make_thread_dpi_aware()
    return asyncio.run(Checks(out).everything())


if __name__ == "__main__":
    sys.exit(main())
