"""Use Jarvis the way you do, on a real Windows desktop, and say what works.

Starts the real `jarvis serve`, presses the real hotkeys, plays spoken sentences into the
microphone, and looks at what lands in Notepad, in the notes folder, and on the screen. It needs a
sound card whose output is also its microphone: the "Windows check" workflow installs a virtual
cable for that. On a PC with ordinary speakers the microphone has to hear them.

It never touches your own data: settings, database, and notes live in a folder of their own.
Quit Jarvis first, because the hotkeys can only belong to one of them.

Usage:
    uv run python scripts/windows_check.py --out check-results
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import ctypes
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import numpy as np
import sounddevice as sd
from PIL import ImageGrab
from rapidfuzz import fuzz

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from jarvis.config import NotchSettings, default_data_dir  # noqa: E402
from jarvis.core.channel import ConfirmationRequest  # noqa: E402
from jarvis.core.events import ConfirmationRequested  # noqa: E402
from jarvis.notch.model import NotchModel  # noqa: E402
from jarvis.notch.presence import Notch, NotchChannel  # noqa: E402
from jarvis.platform import layered, uia, windows  # noqa: E402
from jarvis.platform.browsers import find_program  # noqa: E402
from jarvis.platform.com import run_com  # noqa: E402
from jarvis.tools.base import FINAL  # noqa: E402
from voice_selftest import sapi_speech, silence  # noqa: E402

user32 = ctypes.windll.user32
user32.FindWindowW.restype = user32.GetDlgItem.restype = ctypes.c_void_p
user32.GetDlgItem.argtypes = [ctypes.c_void_p, ctypes.c_int]
CTRL, ALT, KEY_UP = 0x11, 0x12, 2
RATE = 16_000
WAKE_TRIES = 5
# Two voices out of one loudspeaker, equally loud, which no room does to you: about half the calls
# are lost in the other voice. So this only says whether it works at all, and how often.
OVER_TRIES, OVER_MOST, OVER_ENOUGH = 5, 10, 1
# It repeats this, which takes a while, and it does not say its own name.
LONG_ANSWER = (
    "Remind me in two hours to water the plants in the garden, feed the cat, and bring the "
    "bins out to the street before the rain comes."
)
SENTENCE = "The quarterly report is ready, and I will send it to the whole team on Friday morning."
LONG = (
    "Let us move the review to Thursday afternoon. The design is almost finished.",
    "Two people still have to check the numbers in the second table.",
    "After that we can send everything to the customer.",
)


PAGE = """<!doctype html><title>Marked text check</title><p>Not this one.</p>
<p id="this">Black holes bend light.</p><p>Nor this one.</p>
<script>onload = () => getSelection().selectAllChildren(document.getElementById("this"))</script>"""


class Failed(Exception):
    pass


def check(condition: object, message: str) -> None:
    if not condition:
        raise Failed(message)


def annotate(name: str, note: str, level: str = "error") -> None:
    """On GitHub, say it on the run's own page. Its log needs a sign-in to read."""
    if os.environ.get("GITHUB_ACTIONS") == "true":
        text = f"{name}: {note[:2500]}".replace("%", "%25").replace("\r", "").replace("\n", "%0A")
        print(f"::{level} title=Windows check::{text}", flush=True)


def alike(wanted: str, got: str) -> float:
    def words(text: str) -> str:
        return " ".join(re.findall(r"[a-z0-9]+", text.casefold()))

    return float(fuzz.ratio(words(wanted), words(got)))


def wait_until(condition: Callable[[], Any], timeout: float, what: str) -> Any:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = condition()
        if value:
            return value
        time.sleep(0.02)
    raise Failed(f"waited {timeout:.0f} s for {what}")


# Hands and voice


def key(code: int, up: bool = False) -> None:
    user32.keybd_event(code, 0, KEY_UP if up else 0, 0)


@contextlib.contextmanager
def held(letter: str) -> Iterator[None]:
    """Ctrl+Alt+letter, down for as long as the block runs."""
    for code in (CTRL, ALT, ord(letter)):
        key(code)
    try:
        yield
    finally:
        for code in (ord(letter), ALT, CTRL):
            key(code, up=True)


def tap(letter: str) -> None:
    with held(letter):
        time.sleep(0.09)


_clips: dict[str, np.ndarray] = {}


def tap_plain(code: int) -> None:
    key(code)
    time.sleep(0.05)
    key(code, up=True)


def say(text: str, after: float = 0.0) -> None:
    """Play a sentence into the cable, which is also the microphone."""
    if text not in _clips:
        _clips[text] = sapi_speech(text)
    audio = np.concatenate([_clips[text], silence(after)]) if after else _clips[text]
    sd.play(audio, RATE, blocking=True)


def wait_for_silence(jarvis: Jarvis, quiet_s: float = 2.0, timeout: float = 40) -> None:
    """Until Jarvis has finished talking.

    Here the microphone is the speakers, so it also hears itself, pauses, finds that it was only
    itself, and goes on (ADR-177). That pause is not the end, and it can be long on a slow computer,
    so Jarvis has to say that it rests as well."""
    levels: list[float] = []
    with sd.InputStream(
        samplerate=RATE,
        channels=1,
        dtype="int16",
        blocksize=1600,
        callback=lambda d, *_: levels.append(float(np.sqrt(np.mean(d.astype(float) ** 2)))),
    ):
        need = round(quiet_s * 10)
        time.sleep(1.5)  # a reply takes a moment to begin
        wait_until(
            lambda: len(levels) > need and max(levels[-need:]) < 20 and jarvis.rests(),
            timeout,
            "Jarvis to be quiet",
        )


# Things to look at


def open_calculator_once() -> None:
    """The first start of an app on a new Windows takes seconds more than every one after it."""
    subprocess.Popen(["calc.exe"])
    wait_until(lambda: user32.FindWindowW(None, "Calculator"), 30, "Calculator, the first time")
    time.sleep(1)
    subprocess.run(["taskkill", "/F", "/IM", "CalculatorApp.exe"], check=False)
    time.sleep(1)


class Jarvis:
    """The real program, with folders of its own."""

    def __init__(self, folder: Path, models: Path) -> None:
        self.folder = folder
        self.data = folder / "data"
        self.notes = folder / "notes"
        self.config = folder / "config"
        self.log = self.data / "logs" / "jarvis.log"
        self.output = folder / "console.txt"
        self.process: subprocess.Popen[bytes] | None = None
        for path in (self.data, self.notes, self.config):
            path.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / "config" / "jarvis.toml", self.config / "jarvis.toml")
        link = self.data / "models"
        if not link.exists():
            subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(models)], check=True)
        self.configure()

    def configure(self, extra: str = "") -> None:
        (self.config / "local.toml").write_text(
            f"data_dir = '{self.data}'\n"
            f"[notes]\nfolder = '{self.notes}'\n"
            '[dictation]\nwords = ["LangGraph", "Supabase", "Karjat"]\n'
            '[dictation.snippets]\n"my work address" = "221B Baker Street, London"\n'
            f"{extra}",
            encoding="utf-8",
        )

    @property
    def environment(self) -> dict[str, str]:
        return {**os.environ, "JARVIS_CONFIG_DIR": str(self.config), "PYTHONUNBUFFERED": "1"}

    def command(self, *args: str) -> list[str]:
        return [sys.executable, "-m", "jarvis", *args]

    def run(self, *args: str, timeout: float = 120) -> str:
        done = subprocess.run(
            self.command(*args),
            env=self.environment,
            capture_output=True,
            timeout=timeout,
            cwd=ROOT,
        )
        return (done.stdout + done.stderr).decode("utf-8", "replace")

    def start(self, *args: str) -> None:
        self.mark = len(self.text())
        self.process = subprocess.Popen(
            self.command("--verbose", "serve", *args),
            env=self.environment,
            stdin=subprocess.DEVNULL,
            stdout=self.output.open("ab"),
            stderr=subprocess.STDOUT,
            cwd=ROOT,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
        )

    def text(self) -> str:
        return self.log.read_text("utf-8", "replace") if self.log.exists() else ""

    def wait_for(self, pattern: str, timeout: float, since: int | None = None) -> re.Match[str]:
        start = self.mark if since is None else since
        found = wait_until(
            lambda: re.search(pattern, self.text()[start:]), timeout, f"/{pattern}/ in the log"
        )
        assert isinstance(found, re.Match)
        return found

    def here(self) -> int:
        return len(self.text())

    def rests(self) -> bool:
        states = re.findall(r"Voice: \w+, then (\w+)", self.text())
        return not states or states[-1] in ("idle", "muted")

    def ran(self) -> list[tuple[str, str]]:
        """Every tool that ran, and why it could, from Jarvis's own audit log."""
        with contextlib.closing(sqlite3.connect(self.data / "jarvis.db", timeout=5)) as db:
            return list(db.execute("SELECT tool, decision FROM audit_log ORDER BY id"))

    def trouble(self, tool: str) -> str:
        """Why the last run of a tool did not work, or "". Everything in it is the check's own."""
        with contextlib.closing(sqlite3.connect(self.data / "jarvis.db", timeout=5)) as db:
            ok, args, error = db.execute(
                "SELECT ok, args_json, error FROM audit_log WHERE tool = ? ORDER BY id DESC",
                (tool,),
            ).fetchone()
            return "" if ok else f"{args}: {error}"

    def commands(self) -> list[tuple[str, str]]:
        """What it understood, and how that ended, from its own history."""
        with contextlib.closing(sqlite3.connect(self.data / "jarvis.db", timeout=5)) as db:
            return list(db.execute("SELECT input_text, status FROM command_history ORDER BY id"))

    def stop(self) -> None:
        if self.process is not None and self.process.poll() is None:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.process.pid)], check=False)
            self.process.wait(10)


class Notepad:
    def __init__(self) -> None:
        subprocess.Popen(["notepad.exe"])
        self.window = wait_until(
            lambda: next((w.hwnd for w in windows.list_windows() if "Notepad" in w.title), None),
            20,
            "Notepad",
        )
        self.focus()

    def focus(self) -> None:
        wait_until(
            lambda: (
                windows.focus_window(self.window) and windows.foreground_window() == self.window
            ),
            10,
            "Notepad in front",
        )

    @property
    def text(self) -> str:
        edit = user32.FindWindowExW(self.window, None, "Edit", None) or user32.FindWindowExW(
            self.window, None, "RichEditD2DPT", None
        )
        size = user32.SendMessageW(edit, 0x000E, 0, 0) + 1
        buffer = ctypes.create_unicode_buffer(size)
        user32.SendMessageW(edit, 0x000D, size, buffer)
        return buffer.value

    def write(self, text: str) -> None:
        edit = user32.FindWindowExW(self.window, None, "Edit", None)
        user32.SendMessageW(edit, 0x000C, 0, text)

    def clear(self) -> None:
        self.write("")

    def close(self) -> None:
        self.clear()
        pid = windows.window_pid(self.window)
        subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, check=False)


# The checks


NO_HELLO = "[voice]\nfirst_minute = false\n"


class Checks:
    def __init__(self, out: Path) -> None:
        self.out = out
        self.rows: list[tuple[str, str, str]] = []
        self.jarvis = Jarvis(out / "jarvis", default_data_dir() / "models")
        self.jarvis.configure(NO_HELLO)  # it would talk into the checks
        self.notepad: Notepad | None = None

    def picture(self, name: str) -> None:
        with contextlib.suppress(OSError):
            ImageGrab.grab(all_screens=True).save(self.out / f"{name}.png")

    def run(self, name: str, step: Callable[[], str]) -> bool:
        print(f"-- {name}", flush=True)
        try:
            note, verdict = step(), "pass"
        except Exception as exc:
            note, verdict = f"{type(exc).__name__}: {exc}", "FAIL"
            if not isinstance(exc, Failed):
                traceback.print_exc()
            self.picture("failed-" + re.sub(r"\W+", "-", name))
            annotate(name, note)
        print(f"   {verdict}: {note}", flush=True)
        self.rows.append((name, verdict, note))
        return verdict == "pass"

    # Sound

    def sound(self) -> str:
        device_in, device_out = sd.query_devices(kind="input"), sd.query_devices(kind="output")
        heard: list[np.ndarray] = []
        clip = sapi_speech("Testing the sound card.")
        with sd.InputStream(
            samplerate=RATE,
            channels=1,
            dtype="int16",
            callback=lambda d, *_: heard.append(d.copy()),
        ) as stream:
            lag = stream.latency
            sd.play(clip, RATE, blocking=True)
            time.sleep(0.6)
        level = float(np.sqrt(np.mean(np.concatenate(heard).astype(float) ** 2)))
        check(level > 50, f"the microphone does not hear the speakers (level {level:.0f})")
        return (
            f"in {device_in['name']!r}, out {device_out['name']!r}, level {level:.0f}, "
            f"microphone {lag * 1000:.0f} ms behind"
        )

    def microphone_tail(self) -> str:
        """How long after something is said the microphone hands it over."""
        begun = time.perf_counter()
        frames: list[tuple[float, np.ndarray]] = []
        beep = (np.sin(np.arange(RATE // 5) * 2 * np.pi * 700 / RATE) * 12000).astype(np.int16)
        with sd.InputStream(
            samplerate=RATE,
            channels=1,
            dtype="int16",
            blocksize=1280,
            callback=lambda d, *_: frames.append((time.perf_counter(), d.copy())),
        ):
            time.sleep(0.8)
            sd.play(beep, RATE, blocking=True)  # returns when the last of it has been played
            ended = time.perf_counter()
            time.sleep(1.0)
        loud = [at for at, data in frames if np.abs(data).max() > 2000]
        check(loud, "the beep was not heard")
        return (
            f"the end of a sound arrives {(loud[-1] - ended) * 1000:.0f} ms after it was played "
            f"(first frame {(frames[0][0] - begun) * 1000:.0f} ms after opening)"
        )

    # What you marked, for "explain this"

    @staticmethod
    def _marked(window: int, wanted: str) -> str:
        """As Jarvis reads it. A browser needs a moment before it tells Windows about its page."""
        got = ""

        def there() -> bool:
            nonlocal got
            got = asyncio.run(run_com(uia.selected_text, window, 4000))
            return bool(got)

        with contextlib.suppress(Failed):
            wait_until(there, 15, "the marked text")
        check(got == wanted, f"marked {wanted!r}, Jarvis read {got!r}")
        return f"read {got!r}"

    def marked_in_notepad(self) -> str:
        pad = Notepad()
        try:
            pad.write("The first line.\r\nThe second line.")
            edit = user32.FindWindowExW(pad.window, None, "Edit", None)
            user32.SendMessageW(edit, 0x00B1, 17, 33)  # from the second line's start to its end
            return self._marked(pad.window, "The second line.")
        finally:
            pad.close()

    def marked_on_a_page(self) -> str:
        browser = find_program("msedge") or find_program("chrome")
        check(browser, "no browser here")
        folder = Path(tempfile.mkdtemp(prefix="marked-"))
        (folder / "page.html").write_text(PAGE, "utf-8")
        quiet = ["--no-first-run", "--no-default-browser-check", f"--user-data-dir={folder / 'p'}"]
        page = (folder / "page.html").as_uri()
        process = subprocess.Popen([str(browser), *quiet, "--new-window", page])
        try:
            window = wait_until(
                lambda: next(
                    (w.hwnd for w in windows.list_windows() if "Marked text check" in w.title), None
                ),
                40,
                "the page",
            )
            windows.focus_window(window)
            return self._marked(window, "Black holes bend light.")
        finally:
            self.picture("marked-on-a-page")
            tree = ["taskkill", "/F", "/T", "/PID", str(process.pid)]
            subprocess.run(tree, capture_output=True, check=False)
            time.sleep(1)
            shutil.rmtree(folder, ignore_errors=True)

    # Starting

    def start(self) -> str:
        began = time.perf_counter()
        self.jarvis.start("--wake")
        ready = self.jarvis.wait_for(r"Jarvis [\d.]+ is ready on port \d+", 90)
        serving = time.perf_counter() - began
        models = self.jarvis.wait_for(r"Speech models ready in ([\d.]+) s", 180)
        total = time.perf_counter() - began
        failed = re.findall(r"Could not register hotkey (\w+)", self.jarvis.text())
        check(not failed, f"hotkeys Windows refused: {failed}")
        return f"{ready[0]} after {serving:.1f} s; speech models after {total:.1f} s ({models[1]})"

    # Dictation

    def _dictated(self, wanted: str, act: Callable[[], None], timeout: float = 30) -> str:
        assert self.notepad is not None
        pad = self.notepad
        pad.clear()
        pad.focus()
        act()
        let_go = time.perf_counter()
        wait_until(lambda: pad.text, timeout, "text in Notepad")
        waited = time.perf_counter() - let_go
        time.sleep(0.7)
        got = pad.text
        score = alike(wanted, got)
        check(score >= 85, f"wanted {wanted!r}, got {got!r}")
        return f"{waited * 1000:.0f} ms after letting go ({score:.0f}% the same): {got!r}"

    def dictation_held(self) -> str:
        def act() -> None:
            with held("D"):
                time.sleep(0.35)
                say(SENTENCE)

        return self._dictated(SENTENCE, act)

    def dictation_to_the_last_word(self) -> str:
        """Letting go the moment the last word is out must not cost the last word."""
        words = "Please send the invoice to the finance department before the end of October."
        lost = []
        for _ in range(3):
            note = self._dictated(words, lambda: self._hold_and_say(words))
            if "october" not in note.casefold():
                lost.append(note)
        check(not lost, f"the last word is missing: {lost}")
        return "the last word arrived 3 times of 3"

    @staticmethod
    def _hold_and_say(text: str) -> None:
        with held("D"):
            say(text)

    def dictation_hands_free(self) -> str:
        def act() -> None:
            tap("D")
            time.sleep(0.4)
            for part in LONG:
                say(part, after=0.9)
            tap("D")

        return self._dictated(" ".join(LONG), act, 60)

    def dictation_words(self) -> str:
        return self._dictated(
            "We use LangGraph and Supabase in the new project.",
            lambda: self._hold_and_say("We use lang graph and supa base in the new project."),
        )

    def dictation_snippet(self) -> str:
        return self._dictated(
            "221B Baker Street, London", lambda: self._hold_and_say("My work address.")
        )

    def clipboard_comes_back(self) -> str:
        from jarvis.platform import clipboard

        clipboard.set_text("what I copied before")
        self._dictated(SENTENCE, lambda: self._hold_and_say(SENTENCE))
        time.sleep(0.5)
        kept = clipboard.get_text()
        check(kept == "what I copied before", f"the clipboard now holds {kept!r}")
        return "the clipboard has what was copied before"

    # Commands

    def _command(self, tool: str, act: Callable[[], None], timeout: float = 30) -> str:
        before, since = len(self.jarvis.ran()), self.jarvis.here()
        said = len(self.jarvis.commands())
        act()
        done = time.perf_counter()
        try:
            wait_until(lambda: tool in dict(self.jarvis.ran()[before:]), timeout, f"{tool} to run")
        except Failed as exc:
            heard = re.findall(r"(?:heard|Transcript).*", self.jarvis.text()[since:])
            heard += [f"understood {text!r}" for text, _ in self.jarvis.commands()[said:]]
            raise Failed(f"{exc}; ran {self.jarvis.ran()[before:]}, log: {heard[:3]}") from None
        return f"{tool} ran {(time.perf_counter() - done) * 1000:.0f} ms after the last word"

    def command_held(self) -> str:
        def act() -> None:
            with held("J"):
                time.sleep(0.3)
                say("What time is it?")

        return self._command("tell_time", act)

    def points_at(self) -> str:
        """The orb flies to what you asked for, and nothing is pressed (ADR-180)."""

        def act() -> None:
            with held("J"):
                time.sleep(0.3)
                say("Where is the file menu in Notepad?")

        wait_for_silence(self.jarvis)
        assert self.notepad is not None
        self.notepad.focus()
        took = self._command("show_me_how", act, 40)
        why = self.jarvis.trouble("show_me_how")
        check(not why, f"the orb did not go there: {why}")
        return took

    def app_while_talking(self) -> str:
        """The app that comes first is there before the sentence is over (ADR-179)."""
        wait_for_silence(self.jarvis)
        open_calculator_once()
        before, opened = len(self.jarvis.ran()), []
        asked = len(self.jarvis.commands())
        began = time.perf_counter()

        def watch() -> None:
            with contextlib.suppress(Failed):
                wait_until(lambda: "open_app" in dict(self.jarvis.ran()[before:]), 25, "the app")
                opened.append(time.perf_counter() - began)

        watcher = threading.Thread(target=watch)
        with held("J"):
            time.sleep(0.3)
            watcher.start()
            say(
                "Open Calculator and then work out how much money I have left at the end of this "
                "month, when I pay the rent, the electricity, and the food, and put some aside."
            )
            said = time.perf_counter() - began
        watcher.join()
        check(bool(opened), "Calculator did not open while the sentence was said")
        check(opened[0] < said, f"opened after {opened[0]:.1f} s, and the sentence took {said:.1f}")
        # There is no language model here, so the answer to the rest takes a while to fail, and the
        # next check would talk over it.
        wait_until(lambda: len(self.jarvis.commands()) > asked, 60, "the end of that request")
        return f"Calculator opened after {opened[0]:.1f} s of a sentence of {said:.1f} s"

    def command_tapped(self) -> str:
        def act() -> None:
            tap("J")
            time.sleep(0.4)
            say("How much battery do I have?")

        wait_for_silence(self.jarvis)  # the reply to the one before
        return self._command("pc_status", act)

    def wake_word(self) -> str:
        """Several times, because where the name falls between two pieces of sound is chance."""
        waited, missed = [], []
        for _ in range(WAKE_TRIES):
            wait_for_silence(self.jarvis)
            since, before = self.jarvis.here(), len(self.jarvis.commands())
            try:
                note = self._command(
                    "tell_time", lambda: say("Hey Jarvis, what's the date today?"), 15
                )
                waited.append(re.sub(r"\D*(\d+) ms.*", r"\1", note))
            except Failed:
                # The words are the check's own, so they may be shown. Jarvis never logs them.
                heard = self.jarvis.commands()[before:]
                missed.append("\n".join([f"heard {heard}", *self._voice_lines(since)]))
        said = f"{len(waited)} of {WAKE_TRIES}, after {', '.join(waited)} ms"
        check(not missed, f"{said}; {self._wake_score()}\n" + "\n---\n".join(missed))
        return said

    def over_its_voice(self) -> str:
        """It hears its name while it speaks (ADR-196)."""
        waited: list[str] = []
        missed: list[str] = []
        for n in range(OVER_MOST):
            if n >= OVER_TRIES and len(waited) >= OVER_ENOUGH:
                break
            wait_for_silence(self.jarvis)
            since = self.jarvis.here()
            with held("J"):
                time.sleep(0.3)
                say(LONG_ANSWER)
            self.jarvis.wait_for("then speaking", 30, since)
            time.sleep(0.8)
            since, before = self.jarvis.here(), len(self.jarvis.commands())
            try:
                note = self._command(
                    "tell_time", lambda: say("Hey Jarvis, what's the date today?"), 12
                )
                waited.append(re.sub(r"\D*(\d+) ms.*", r"\1", note))
            except Failed:
                heard = self.jarvis.commands()[before:]
                missed.append("\n".join([f"heard {heard}", *self._voice_lines(since)]))
        said = f"{len(waited)} of {len(waited) + len(missed)}, after {', '.join(waited)} ms"
        check(len(waited) >= OVER_ENOUGH, f"{said}\n" + "\n---\n".join(missed))
        return said

    def _voice_lines(self, since: int) -> list[str]:
        lines = self.jarvis.text()[since:].splitlines()
        return [line[11:170] for line in lines if "jarvis.voice" in line][:20]

    @staticmethod
    def _wake_score() -> str:
        """What the model alone makes of this voice, without the microphone in between."""
        from jarvis.voice.wake import WakeWordDetector

        detector = WakeWordDetector("hey_jarvis", default_data_dir() / "models", verifier=False)
        clip = _clips["Hey Jarvis, what's the date today?"]
        audio = np.concatenate([silence(2.0), clip, silence(1.0)])
        best = max(detector.score(audio[i : i + 1280]) for i in range(0, len(audio) - 1279, 1280))
        return f"the model alone scores this voice {best:.2f}"

    def better_ear(self) -> str:
        """Asked for and agreed to by voice, downloaded, used, and taken away again (ADR-203)."""
        wait_for_silence(self.jarvis)
        since = self.jarvis.here()
        self._ask_held("Hear me better.")
        self.jarvis.wait_for(r"then awaiting_answer", 30, since)
        time.sleep(0.3)
        self._command("hear_better", lambda: say("Yes."), 400)
        why = self.jarvis.trouble("hear_better")
        check(not why, f"it did not come: {why}")
        wait_for_silence(self.jarvis)
        since = self.jarvis.here()
        kept, tapped = self.command_held(), self.command_tapped()
        wait_for_silence(self.jarvis)
        called = self._command("tell_time", lambda: say("Hey Jarvis, what's the date today?"), 15)
        took = re.findall(r"The quick ear took ([\d.]+) s", self.jarvis.text()[since:])
        check(took, "the quick ear was never asked")
        wait_for_silence(self.jarvis)
        self._command("hear_better", lambda: self._ask_held("Go back to the old hearing."))
        return f"{kept}; {tapped}; called: {called}; the ear took {', '.join(took[:5])} s"

    @staticmethod
    def _ask_held(text: str) -> None:
        with held("J"):
            time.sleep(0.3)
            say(text)

    def stop_key(self) -> str:
        wait_for_silence(self.jarvis)
        since = self.jarvis.here()
        tap("J")
        time.sleep(0.5)
        tap("X")
        time.sleep(1.5)
        trouble = re.findall(r"ERROR .*", self.jarvis.text()[since:])
        check(not trouble, f"errors: {trouble[:3]}")
        return "no errors"

    # Notes

    def notes(self) -> str:
        wait_for_silence(self.jarvis)
        folder = self.jarvis.notes / "Meetings"
        before = set(folder.glob("*.md")) if folder.exists() else set()
        since = self.jarvis.here()
        tap("N")
        began = self.jarvis.wait_for(r"Taking notes \(the PC's sound: (yes|no)\)", 20, since)
        why = re.findall(r"The PC's sound cannot be recorded: .*", self.jarvis.text()[since:])
        if began[1] != "yes":
            tap("N")
            raise Failed(f"the PC's sound was not recorded: {why}")
        for part in (*LONG, SENTENCE):
            say(part, after=1.2)
        time.sleep(1)
        tap("N")

        def finished() -> Path | None:
            new = set(folder.glob("*.md")) - before if folder.exists() else set()
            return next((p for p in new if "still listening" not in p.read_text("utf-8")), None)

        try:
            path = wait_until(finished, 90, "the finished notes")
        except Failed as exc:
            raise Failed("\n".join([str(exc), *self._voice_lines(since)])) from exc
        time.sleep(1)
        path = path if path.exists() else max(folder.glob("*.md"), key=lambda p: p.stat().st_mtime)
        text = path.read_text("utf-8")
        (self.out / "notes.md").write_text(text, "utf-8")
        for part in (*LONG, SENTENCE):
            piece = part.split(".")[0]
            count = sum(
                fuzz.partial_ratio(piece.casefold(), line.casefold()) > 80
                for line in text.splitlines()
            )
            check(count >= 1, f"not in the notes: {part!r}\n{text}")
            check(count < 2, f"twice in the notes: {part!r}\n{text}")
        them = len(re.findall(r"Them", text))
        return f"{path.name}: every sentence once, {them} marked Them"

    # The screen

    def notch(self) -> str:
        """Hidden from captures as set, and there when that is off."""
        hidden = self._notch_pixels("hidden", hide=True)
        shown = self._notch_pixels("shown", hide=False)
        check(shown > 2000, f"the notch is not on the screen ({shown} pixels changed)")
        check(hidden < 200, f"the notch shows in a screenshot ({hidden} pixels changed)")
        return f"{shown} pixels when it may be captured, {hidden} when it may not"

    def _notch_pixels(self, name: str, *, hide: bool) -> int:
        self.jarvis.configure(f"[notch]\nhide_from_capture = {str(hide).lower()}\n")
        before = np.asarray(ImageGrab.grab().convert("L"), dtype=int)
        process = subprocess.Popen(
            self.jarvis.command("notch", "demo"), env=self.jarvis.environment, cwd=ROOT
        )
        most = 0
        try:
            for index in range(14):
                time.sleep(0.7)
                image = ImageGrab.grab()
                now = np.asarray(image.convert("L"), dtype=int)
                top = np.abs(now - before)[: now.shape[0] // 3]
                changed = int((top > 25).sum())
                if changed > most:
                    most = changed
                    image.crop((0, 0, image.width, image.height // 3)).save(
                        self.out / f"notch-{name}.png"
                    )
                if index in (4, 8, 12) and not hide:
                    image.crop((0, 0, image.width, image.height // 3)).save(
                        self.out / f"notch-{name}-{index}.png"
                    )
            check(process.poll() is None, "the demo ended by itself")
        finally:
            process.kill()
        self.jarvis.configure()
        return most

    def held_button(self) -> str:
        """What cannot be undone: a click on the notch's button does nothing, holding it does."""
        layered.make_thread_dpi_aware()
        model = NotchModel(time.monotonic)
        channel = NotchChannel(model)
        notch = Notch(NotchSettings(), model, channel)
        check(notch.start(), f"the notch did not start: {notch.error}")
        request = ConfirmationRequest("held", "click", "Delete this", "", None, 60, final=FINAL)

        def mouse(flags: int) -> None:
            user32.mouse_event(flags, 0, 0, 0, 0)
            time.sleep(0.15)

        async def answered() -> str:
            asked = asyncio.create_task(channel.confirm(request))
            await asyncio.sleep(0)
            notch.on_event(ConfirmationRequested("t", request))
            await asyncio.sleep(1.5)
            x0, y0, x1, y1 = notch.buttons["yes"]
            left = (layered.screen_width() - notch.width) // 2
            user32.SetCursorPos(left + (x0 + x1) // 2, (y0 + y1) // 2)
            await asyncio.to_thread(mouse, 2)
            await asyncio.to_thread(mouse, 4)
            await asyncio.sleep(1.5)
            check(not asked.done(), "a click was enough")
            await asyncio.to_thread(mouse, 2)
            await asyncio.sleep(0.5)
            self.picture("held-button")
            check(not asked.done(), "half a second was enough")
            try:
                check(await asyncio.wait_for(asked, 3), "it was taken for a no")
            finally:
                await asyncio.to_thread(mouse, 4)
            return "a click did nothing, holding it for a second did"

        try:
            return asyncio.run(answered())
        finally:
            notch.close()

    def text_cursor(self) -> str:
        """Where the orb goes when Jarvis types: to the end of the text, and it moves along."""
        notepad = Notepad()
        try:
            notepad.write("Hello")
            tap_plain(0x23)  # End
            time.sleep(0.3)
            first = asyncio.run(run_com(uia.typing_area, notepad.window))
            notepad.write("Hello there, this is a longer line")
            tap_plain(0x23)
            time.sleep(0.3)
            then = asyncio.run(run_com(uia.typing_area, notepad.window))
            window = (ctypes.c_long * 4)()
            user32.GetWindowRect(notepad.window, window)
            if not first or not then:
                raise Failed(f"Notepad does not say where: {first}, {then}")
            check(then[0] > first[0] + 60, f"it did not move along: {first}, {then}")
            check(window[1] < then[1] < window[3], f"{then} is not in {list(window)}")
            return f"{first} and then {then}"
        finally:
            notepad.close()

    # The first time

    def first_minute(self) -> str:
        """Somebody starts Jarvis for the first time, reads what to say, and says it."""
        new = Jarvis(self.out / "first", default_data_dir() / "models")

        def printed(words: str) -> bool:
            return words in new.output.read_text("utf-8", "replace")

        def hello() -> bool:
            window = user32.FindWindowW("JarvisHello", None)
            return bool(window and user32.IsWindowVisible(window))

        new.start("--wake")
        try:
            wait_until(hello, 180, "the hello on the screen")
            began = time.perf_counter()
            time.sleep(2.2)
            middle = np.asarray(ImageGrab.grab().convert("L"), dtype=int)
            self.picture("first-hello")
            wait_until(lambda: not hello(), 15, "the hello to end")
            lasted = time.perf_counter() - began
            check(not user32.FindWindowW("JarvisDark", None), "the screen stays dark")
            wait_until(lambda: printed("Try this, 1 of 3"), 30, "the first thing to try")
            wait_for_silence(new)
            self.picture("first-thing-to-try")
            with held("J"):
                time.sleep(0.3)
                say("What time is it?")
            try:
                wait_until(lambda: printed("Try this, 2 of 3"), 30, "the second thing to try")
            except Failed as exc:
                shown = new.output.read_text("utf-8", "replace").splitlines()[-25:]
                raise Failed("\n".join([str(exc), *shown, *new.text().splitlines()[-25:]])) from exc
            minute = time.perf_counter() - began
            check(np.median(middle) < 60, f"the screen was not dark: {np.median(middle):.0f}")
            check(minute < 60, f"the first thing worked after {minute:.0f} s")
            return f"hello for {lasted:.1f} s; the first thing worked after {minute:.0f} s"
        finally:
            new.stop()

    # Opening

    def shortcut(self) -> str:
        said = self.jarvis.run("shortcut", "enable")
        status = self.jarvis.run("shortcut", "status")
        check("ctrl+alt+o" in (said + status).casefold(), f"{said} {status}")
        return " ".join(status.split())

    def open_twice(self) -> str:
        """The key pressed twice, or at login and by hand: one Jarvis, and a page that answers."""
        first = [
            subprocess.Popen(
                self.jarvis.command("serve"),
                env=self.jarvis.environment,
                stdin=subprocess.DEVNULL,
                stdout=(self.out / f"twice-{n}.txt").open("wb"),
                stderr=subprocess.STDOUT,
                cwd=ROOT,
            )
            for n in range(2)
        ]
        try:
            time.sleep(25)
            alive = [p for p in first if p.poll() is None]
            check(len(alive) == 1, f"{len(alive)} of 2 are running")
            status = self.jarvis.run("ui")
            check("Opened" in status, f"jarvis ui says: {status}")
            return "one runs, the other left, and the chat window opens"
        finally:
            for process in first:
                process.kill()

    def mistake_in_the_settings(self) -> str:
        """From the Start menu there is no console to say it in, so a window has to."""
        jarvis = Jarvis(self.out / "mistake", default_data_dir() / "models")
        jarvis.configure("[voice\nfirst_minute = false\n")
        unseen = subprocess.Popen(
            [str(Path(sys.executable).with_name("pythonw.exe")), "-m", "jarvis", "serve"],
            env=jarvis.environment,
            cwd=ROOT,
            creationflags=subprocess.DETACHED_PROCESS,
        )
        try:
            window = wait_until(
                lambda: user32.FindWindowW("#32770", "Jarvis"), 60, "a window that says it"
            )
            time.sleep(0.5)
            self.picture("mistake")
            words = ctypes.create_unicode_buffer(2000)
            user32.SendMessageW(user32.GetDlgItem(window, 0xFFFF), 0x000D, len(words), words)
            check("local.toml" in words.value, f"it does not name the file: {words.value}")
            check("line 8" in words.value, f"it does not say where: {words.value}")
            user32.PostMessageW(window, 0x0111, 7, 0)  # the No button
            code = unseen.wait(20)
            check(code == 2, f"Jarvis ended with {code}")
            return " ".join(words.value.split())
        finally:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(unseen.pid)], capture_output=True, check=False
            )

    def shortcut_key(self) -> str:
        """Windows itself listens for this key, with no Jarvis running."""

        def running() -> bool:
            listed = subprocess.run(["tasklist"], capture_output=True, text=True).stdout
            return "pythonw" in listed or "uvw" in listed

        check(not running(), "a Jarvis is running already")
        time.sleep(2)
        tap("O")
        wait_until(running, 30, "Windows to start Jarvis (does this desktop run Explorer?)")
        return "Windows started Jarvis"

    def everything(self, *, shortcut: bool) -> int:
        voice = self.run("the microphone hears the speakers", self.sound)
        if voice:
            self.run("how late the microphone is", self.microphone_tail)
        self.run("the notch, and screenshots without it", self.notch)
        self.run("a button that has to be held", self.held_button)
        self.run("where the text goes", self.text_cursor)
        self.run("what you marked in Notepad", self.marked_in_notepad)
        self.run("what you marked on a page", self.marked_on_a_page)
        try:
            if self.run("jarvis serve --wake starts", self.start) and voice:
                self.notepad = Notepad()
                self.run("hold to dictate", self.dictation_held)
                self.run("let go right after the last word", self.dictation_to_the_last_word)
                self.run("tap to dictate, tap to finish", self.dictation_hands_free)
                self.run("your own words", self.dictation_words)
                self.run("a snippet", self.dictation_snippet)
                self.run("the clipboard comes back", self.clipboard_comes_back)
                self.run("hold to talk", self.command_held)
                self.run("tap to talk", self.command_tapped)
                self.run("where something is", self.points_at)
                self.run("an app opens while you talk", self.app_while_talking)
                self.run("Hey Jarvis", self.wake_word)
                self.run("Hey Jarvis while it talks", self.over_its_voice)
                self.run("the better ear", self.better_ear)
                self.run("the stop key", self.stop_key)
                self.run("the notetaker", self.notes)
        finally:
            if self.notepad is not None:
                self.notepad.close()
            self.jarvis.stop()
        if voice:
            self.run("the first minute", self.first_minute)
        self.run("started twice at once", self.open_twice)
        self.run("a typing mistake in the settings", self.mistake_in_the_settings)
        if shortcut and self.run("the key that opens Jarvis is set", self.shortcut):
            self.run("the key that opens Jarvis", self.shortcut_key)
        errors = re.findall(r"^.* (?:ERROR|CRITICAL) .*$", self.jarvis.text(), re.M)
        lines = ["| Check | Result | What happened |", "|---|---|---|"]
        lines += [f"| {a} | {b} | {c.replace('|', '/')[:400]} |" for a, b, c in self.rows]
        lines += ["", f"Errors in the log: {len(errors)}", *(f"- {e[:300]}" for e in errors[:20])]
        (self.out / "results.md").write_text("\n".join(lines) + "\n", "utf-8")
        print("\n".join(lines))
        annotate("Results", "\n".join(f"{b}: {a}: {c[:110]}" for a, b, c in self.rows), "notice")
        return sum(verdict != "pass" for _, verdict, _ in self.rows)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("check-results"))
    parser.add_argument(
        "--shortcut", action="store_true", help="also set and press the key that opens Jarvis"
    )
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    return min(1, Checks(out).everything(shortcut=args.shortcut))


if __name__ == "__main__":
    raise SystemExit(main())
