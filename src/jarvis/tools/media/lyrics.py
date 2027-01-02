"""The words of the song that is playing, in the notch (Phase 59, ADR-185).

They come from LRCLIB (lrclib.net), which is free and needs no account. It has to be told the song
and the artist, so what you listen to leaves the PC: nothing is asked before you said yes once.
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

import httpx

from jarvis.tools.base import Prepared, Risk, Sensitivity, ToolContext, ToolError, ToolResult
from jarvis.tools.registry import tool

log = logging.getLogger(__name__)

LYRICS_KEY = "notch_lyrics"  # the preference
URL = "https://lrclib.net/api/get"
MAX_LINE, MAX_LINES = 120, 400
Lines = tuple[tuple[float, str], ...]
_LINE = re.compile(r"^\[(\d{1,3}):(\d{2}(?:\.\d{1,3})?)\](.*)$")


def read_lines(text: str) -> Lines:
    """ "[01:02.50] words" to (62.5, "words")."""
    found = []
    for row in text.splitlines()[:MAX_LINES]:
        match = _LINE.match(row.strip())
        if match is not None:
            words = " ".join(match[3].split())[:MAX_LINE]
            found.append((int(match[1]) * 60 + float(match[2]), words))
    return tuple(sorted(found))


class Lyrics:
    """Remembers the words of the last song, and looks up each song once."""

    def __init__(self, http: httpx.AsyncClient | None = None) -> None:
        self._http = http
        self._song: tuple[str, str] | None = None
        self._lines: Lines = ()
        self._asking: asyncio.Task[None] | None = None

    def of(self, title: str, artist: str) -> Lines:
        """Its words as far as they are known. A new song is looked up meanwhile."""
        if not title or not artist:  # a film or a podcast
            return ()
        if (title, artist) != self._song:
            self._song, self._lines = (title, artist), ()
            if self._asking is not None:
                self._asking.cancel()
            self._asking = asyncio.create_task(self._ask(title, artist), name="lyrics")
        return self._lines

    async def _ask(self, title: str, artist: str) -> None:
        http = self._http or httpx.AsyncClient(timeout=10)
        try:
            answer = await http.get(
                URL,
                params={"track_name": title, "artist_name": artist},
                headers={"User-Agent": "Jarvis"},
            )
            if answer.status_code == 200:
                self._lines = read_lines(str(answer.json().get("syncedLyrics") or ""))
        except (httpx.HTTPError, ValueError, AttributeError) as exc:
            log.debug("No lyrics: %s", type(exc).__name__)
        finally:
            if self._http is None:
                await http.aclose()


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE)
async def show_lyrics(ctx: ToolContext, on: bool = True) -> ToolResult:
    """Show the words of the song that is playing at the top of the screen, for "show me the
    lyrics", or stop showing them.

    Args:
        on: false for "no more lyrics".
    """
    prefs = ctx.services.prefs
    if prefs is None:
        raise ToolError("I can't keep settings right now.")
    prefs.set(LYRICS_KEY, on)
    if not on:
        return ToolResult.success(speech="No more lyrics.")
    if not (ctx.settings.notch.enabled and ctx.settings.notch.music):
        return ToolResult.success(speech="I will, once the notch shows music again.")
    return ToolResult.success(speech="I'll show the words of each song, when there are any.")


@show_lyrics.preparer
async def _prepare_lyrics(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    if not args.get("on", True):
        return Prepared(args=args, summary="Stop showing lyrics")
    prefs = ctx.services.prefs
    if prefs is not None and prefs.get(LYRICS_KEY, False):
        return Prepared(args=args, summary="Show lyrics")
    return Prepared(
        args=args,
        summary="Show lyrics. For that I send the name and the artist of each song you play to "
        "lrclib.net",
        risk=Risk.CONFIRM,
    )
