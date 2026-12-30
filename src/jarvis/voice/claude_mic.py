"""Claude's own microphone for typing by voice (ADR-168).

Say "type" while Claude is the window in front, and Claude writes down what you say instead of
Jarvis. Jarvis goes on listening, on this PC, only for how it ends: "stop typing", "send it", or
nothing said for a while. Claude hears those words too and writes them down, so they are taken
back out of its box.

What Claude's microphone hears goes to Anthropic, like a prompt. Jarvis's own typing by voice
stays on this PC: `[claude] microphone = "jarvis"` uses that in Claude as well.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time

from jarvis.config import ClaudeSettings
from jarvis.platform import claude_ui as ui
from jarvis.platform import sendinput
from jarvis.platform import windows as win
from jarvis.platform.com import run_com
from jarvis.platform.uia import UIAError
from jarvis.tools.dev.claude_app import is_claude, use_microphone
from jarvis.voice.phrases import plain
from jarvis.voice.typing import starts_typing

log = logging.getLogger(__name__)

SETTLE_S = 4.0  # how long the last words may take to appear after the microphone is off
STILL_S = 0.5  # the box is finished when nothing changed for this long
POLL_S = 0.15
MAX_TAKEN_BACK = 120  # letters; more than this is not a short command
VK_CONTROL, VK_END, VK_BACK = 0x11, 0x23, 0x08

_ITS_MIC = re.compile(
    r"^(?:(?:start|use|open|turn on|switch on|go to|switch to) )?(?:the )?(?:claude'?s? )?"
    r"(?:own |default |built ?in )?(?:mic|microphone|dictat(?:e|ion)(?: mode)?)$"
)
_WORD = re.compile(r"\w+(?:['\u2019]\w+)*")
_CALLED = re.compile(r"(?:^|[\s,.;:!?])\s*(?:(?:hey|okay|ok|hi) )?jarvis[\s,.;:!?]*$", re.I)


def wants_it(text: str) -> bool:
    """ "Type", or "use Claude's mic". Both only mean this while Claude is in front."""
    return starts_typing(text) or _ITS_MIC.match(plain(text)) is not None


def without(written: str, command: str) -> str:
    """What stands in the box without the command at its end, as Claude heard it: the same words,
    whatever its capitals and full stops, and "Hey Jarvis" before them. Unchanged when the box
    does not end with these words."""
    wanted = [word.casefold() for word in _WORD.findall(command)]
    there = list(_WORD.finditer(written))
    if not wanted or [w[0].casefold() for w in there[-len(wanted) :]] != wanted:
        return written
    kept = written[: there[-len(wanted)].start()]
    return _CALLED.sub("", kept).rstrip(" ,;:")


class ClaudeMic:
    def __init__(self, cfg: ClaudeSettings) -> None:
        self._cfg = cfg

    async def begin(self, text: str) -> int | None:
        """Turn it on. Claude's window, or None: then this is not for Claude, or its microphone
        did not start, and Jarvis types what you say itself."""
        if not self._cfg.enabled or self._cfg.microphone != "claude" or not wants_it(text):
            return None
        window = await asyncio.to_thread(_claude_in_front)
        if window is None and "claude" in plain(text):
            window = await asyncio.to_thread(_bring_claude)
        if window is None:
            return None
        if await use_microphone(window, on=True):
            return window
        log.info("Claude's microphone did not start")
        await use_microphone(window, on=False)
        return None

    async def listening(self, window: int) -> bool:
        """Whether it is still on, and Claude still what you look at. Claude ends it by itself
        too, and so can you."""
        if await asyncio.to_thread(win.foreground_window) != window:
            return False
        try:
            return (await run_com(ui.microphone, window)).on is not False
        except UIAError:
            return True  # the page was changing; ask again later

    async def end(self, window: int, command: str = "") -> bool:
        """Turn it off, and take `command` back out of the box. False when it may still be on."""
        off = await use_microphone(window, on=False)
        if not off or not command:
            return off
        try:
            written = await self._finished(window)
            kept = without(written, command)
            letters = len(written) - len(kept)
            if 0 < letters <= MAX_TAKEN_BACK:
                await self._take_back(window, letters)
        except UIAError as exc:
            log.info("The command stays in Claude's box: %s", exc)
        return True

    async def _finished(self, window: int) -> str:
        """The text in the box, once the last words have arrived."""
        end = time.monotonic() + SETTLE_S
        text, since = await run_com(ui.written, window), time.monotonic()
        while time.monotonic() < end and time.monotonic() - since < STILL_S:
            await asyncio.sleep(POLL_S)
            now = await run_com(ui.written, window)
            if now != text:
                text, since = now, time.monotonic()
        return text

    async def _take_back(self, window: int, letters: int) -> None:
        await run_com(ui.focus_box, window)
        for at in range(letters + 1):
            if await asyncio.to_thread(win.foreground_window) != window:
                return  # keys go to the window in front, and that can change in between
            keys = ([], VK_BACK) if at else ([VK_CONTROL], VK_END)
            await asyncio.to_thread(sendinput.press_combo, *keys)


def _bring_claude() -> int | None:
    window = next((w for w in win.list_windows() if is_claude(w)), None)
    return window.hwnd if window is not None and win.focus_window(window.hwnd) else None


def _claude_in_front() -> int | None:
    hwnd = win.foreground_window()
    window = next((w for w in win.list_windows() if w.hwnd == hwnd), None)
    return hwnd if window is not None and is_claude(window) else None
