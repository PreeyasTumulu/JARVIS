"""YouTube in your own browser: find a video and play it, and use its player (ADR-144, ADR-145).

"Play the second video" and "play the one about rain" are about the page you look at, so its list of
videos is read and the link is pressed, in the same tab. Anything else is looked up on YouTube, and
the video opens in a tab of your default browser.

The titles on your page are never part of an answer: they say what you watch, and the people who
write them could write instructions to a model. The answers repeat your words, or a place in the
list.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
from collections.abc import Iterator
from typing import Any, Literal
from urllib.parse import parse_qs, quote_plus, urlsplit

from jarvis.platform import media, sendinput, uia, web_page
from jarvis.platform import windows as win
from jarvis.platform.com import run_com
from jarvis.platform.web_page import Link, Player
from jarvis.tools.apps import front
from jarvis.tools.base import Prepared, Risk, Sensitivity, ToolContext, ToolError, ToolResult
from jarvis.tools.naming import containing
from jarvis.tools.registry import tool
from jarvis.tools.ui.keys import parse_keys
from jarvis.tools.ui.tools import bring_forward, still_in_front
from jarvis.tools.web.addresses import SITES, site_shown
from jarvis.tools.web.fetch import download
from jarvis.tools.web.tabs import browser_exe, chosen_browser, find_tabs, open_page, show_tab

log = logging.getLogger(__name__)

HOME = "https://www.youtube.com"
WATCH = HOME + "/watch?v={}"
MAX_PAGE = 6 * 1024 * 1024  # a results page is one to two megabytes
PAGE_WAIT_S = 4.0  # for the list of videos on a page that was just opened or shown
PLAY_WAIT_S = 8.0
POLL_S = 0.3
PAUSED_FOR = 3  # looks at a paused player before play is pressed: it may only be loading
KEY_PAUSE_S = 0.04
MAX_SKIP_S = 600
TITLE_SCORE = 88  # how close a title has to be to what was said, when its words are not all there

_DATA = re.compile(r"var ytInitialData = (\{.*?\});</script>", re.S)
_ID = re.compile(r"^[\w-]{11}$")
_LENGTH = re.compile(r"(?:,?\s+\d+ (?:hour|minute|second)s?)+$", re.I)
_TIME = re.compile(r"(\d+) (hour|minute|second)s?", re.I)
_UNIT = {"hour": 3600, "minute": 60, "second": 1}
_NAMES = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth")


# What is on a page


def video_id(address: str) -> str:
    """The video a YouTube address plays, or ""."""
    parts = urlsplit(address)
    host = (parts.hostname or "").removeprefix("www.").removeprefix("m.")
    if host != "youtube.com" or parts.path != "/watch":
        return ""
    found = parse_qs(parts.query).get("v", [""])[0]
    return found if _ID.match(found) else ""


def videos(links: list[Link]) -> list[Link]:
    """The videos in a list as you see it, top to bottom. Adverts, mixes, and whole playlists are
    links to videos too: a video says how long it is, or is marked as a title and stands alone."""
    out: list[Link] = []
    seen: set[str] = set()
    for link in links:
        video = video_id(link.address)
        marked = link.id == "video-title" or "LockupMetadataViewModelTitle" in link.kind
        single = marked and "list=" not in link.address  # a live stream has no length
        if not video or video in seen or link.beside or not (_LENGTH.search(link.name) or single):
            continue
        seen.add(video)
        out.append(link)
    return out


def title(link: Link) -> str:
    return _LENGTH.sub("", link.name).strip()


def at(found: list[Link], position: int) -> Link:
    """The video in this place, counted from the first one on the screen."""
    shown = [i for i, link in enumerate(found) if link.visible] or list(range(len(found)))
    index = shown[-1] if position < 0 else shown[0] + position - 1
    if index >= len(found):
        raise ToolError(f"I can see only {len(found) - shown[0]} videos there.")
    return found[index]


# Looking a video up


async def look_up(ctx: ToolContext, query: str) -> list[str]:
    """The ids of the videos YouTube finds, best first. Empty when its page cannot be read."""
    page = await download(
        ctx.services.data.api.http, SITES["youtube"].replace("{q}", quote_plus(query)), MAX_PAGE
    )
    match = _DATA.search(page.body.decode("utf-8", errors="replace"))
    if match is None:
        log.warning("YouTube's results page has no list of videos where it used to be")
        return []
    try:
        found = list(_renderers(json.loads(match[1])))
    except ValueError:
        log.warning("YouTube's list of videos could not be read")
        return []
    return [video for video in dict.fromkeys(found) if _ID.match(video)]


def _renderers(part: Any) -> Iterator[str]:
    """Every ordinary result. Adverts and mixes have other names there."""
    if isinstance(part, dict):
        if "videoRenderer" in part:
            yield str(part["videoRenderer"].get("videoId") or "")
            return
        part = list(part.values())
    if isinstance(part, list):
        for item in part:
            yield from _renderers(item)


# Windows


def _shows_youtube(window: win.WindowInfo, exe: str = "") -> bool:
    return (
        front.has_tabs(window)
        and exe in ("", window.exe.casefold())
        and site_shown(window.title) == "youtube"
    )


async def _in_front(exe: str = "") -> win.WindowInfo | None:
    """The window you look at, when it shows YouTube."""
    window = await asyncio.to_thread(front.in_front)
    return window if window is not None and _shows_youtube(window, exe) else None


async def _youtube(exe: str) -> win.WindowInfo | None:
    """A window that shows YouTube, brought to the front: the page there cannot be read behind
    another window. A YouTube tab behind other tabs counts too."""
    windows = await asyncio.to_thread(win.list_windows)
    window = next((w for w in windows if _shows_youtube(w, exe)), None)
    if window is not None:
        await bring_forward(window, "YouTube")
        return window
    tabs = [tab for tab in await find_tabs("youtube", exe) if site_shown(tab.name) == "youtube"]
    if not tabs:
        return None
    await show_tab(tabs[0])
    return tabs[0].window


def _polls(seconds: float) -> range:
    return range(max(1, int(seconds / POLL_S)))


async def _list(window: win.WindowInfo) -> list[Link]:
    """The videos on the page. A page that was just shown needs a moment before it has any."""
    for _ in _polls(PAGE_WAIT_S):
        with contextlib.suppress(uia.UIAError):
            found = videos(await run_com(web_page.links, window.hwnd))
            if found:
                return found
        await asyncio.sleep(POLL_S)
    return []


async def on_page(window: win.WindowInfo) -> list[str]:
    """The addresses of the first videos on the page now."""
    with contextlib.suppress(uia.UIAError):
        return [link.address for link in videos(await run_com(web_page.links, window.hwnd))[:3]]
    return []


async def new_list(window: win.WindowInfo, before: list[str]) -> None:
    """Wait until a search shows its own videos. The old ones stay on the page for a second or two
    under the new address, and "play the first video" would play one of them."""
    for _ in _polls(PAGE_WAIT_S):
        now = await on_page(window)
        if now and now != before:
            return
        await asyncio.sleep(POLL_S)


async def pause_others() -> None:
    """Pause what plays now, so that the new video is not heard on top of it."""
    with contextlib.suppress(Exception):  # nothing plays, or Windows does not say
        state = await media.current()
        if state is not None and state.status == "playing":
            await media.control("pause")


async def _plays(video: str, exe: str = "") -> bool:
    """Wait for the player and press play when it does not start by itself, which depends on the
    browser. False when nothing says that the video plays."""
    paused, pressed = 0, False
    for _ in _polls(PLAY_WAIT_S):
        await asyncio.sleep(POLL_S)
        window = await asyncio.to_thread(front.in_front)
        if window is None or not front.has_tabs(window) or exe not in ("", window.exe.casefold()):
            continue  # you went on to something else, or the browser is not up yet
        with contextlib.suppress(uia.UIAError):
            if video_id(await run_com(web_page.address, window.hwnd)) != video:
                continue
            player = await run_com(web_page.player, window.hwnd)
            if player is not None and player.playing:
                return True
            paused += player is not None and player.playing is False
            if paused >= PAUSED_FOR and not pressed:
                await run_com(web_page.press_player, window.hwnd, "play")
                pressed = True
    return False


# Playing


def _called(position: int) -> str:
    if position < 0:
        return "the last video"
    return f"the {_NAMES[position - 1]} video" if position <= len(_NAMES) else f"video {position}"


def _answer(what: str, plays: bool, how: str, position: int = 0) -> ToolResult:
    data: dict[str, Any] = {"played": what, "from": how, "checked": plays}
    if position:
        data["position"] = position
    if plays:
        return ToolResult.success(data=data, speech=f"Playing {what}.")
    return ToolResult.success(
        data=data, speech=f"I opened {what}. If it isn't playing yet, say play."
    )


async def _press(
    ctx: ToolContext, window: win.WindowInfo, found: list[Link], link: Link, what: str
) -> ToolResult:
    shown = [video for video in found if video.visible] or found
    ctx.services.videos = [video_id(video.address) for video in found[found.index(shown[0]) :]]
    place = found.index(link) - found.index(shown[0]) + 1
    await pause_others()
    await still_in_front(window, "YouTube", "")
    try:
        await run_com(web_page.press_link, window.hwnd, link)
    except uia.UIAError as exc:
        raise ToolError(str(exc)) from exc
    return _answer(what, await _plays(video_id(link.address)), "the page", max(place, 0))


async def _instead(ctx: ToolContext, position: int, exe: str) -> ToolResult:
    """ "No, the second one": the page with that list is gone, so its videos were noted."""
    listed = ctx.services.videos
    if not listed:
        return await _by_place(ctx, position, exe)
    if position > len(listed):
        raise ToolError(f"There were only {len(listed)} videos there.")
    index = position - 1 if position > 0 else len(listed) - 1
    await pause_others()
    await open_page(WATCH.format(listed[index]), exe)
    return _answer(_called(position), await _plays(listed[index], exe), "the page", index + 1)


async def _by_place(ctx: ToolContext, position: int, exe: str) -> ToolResult:
    window = await _youtube(exe)
    if window is None:  # "open YouTube and play the first video"
        await open_page(HOME, exe)
        for _ in _polls(PAGE_WAIT_S):
            window = await _in_front(exe)
            if window is not None:
                break
            await asyncio.sleep(POLL_S)
    if window is None:
        raise ToolError("I opened YouTube, but its page did not come up.")
    found = await _list(window)
    if not found:
        raise ToolError("I can't see any videos on that YouTube page.")
    return await _press(ctx, window, found, at(found, position), _called(position))


async def _by_title(ctx: ToolContext, query: str, exe: str) -> ToolResult | None:
    """The video with these words in its title on the page you look at, or None."""
    window = await _in_front(exe)
    if window is None:
        return None
    try:
        found = videos(await run_com(web_page.links, window.hwnd))
    except uia.UIAError:
        return None
    best = containing(query, found, title, score=TITLE_SCORE)
    if not best:
        return None
    seen = [link for link in best if link.visible]
    return await _press(ctx, window, found, (seen or best)[0], query)


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PUBLIC, egress=True, timeout_s=45)
async def play_youtube(
    ctx: ToolContext, query: str = "", position: int = 0, browser: str = "", instead: bool = False
) -> ToolResult:
    """Play a YouTube video in the user's own browser: "play lofi beats on YouTube", "play the
    first video", "play the second one", "play the video about black holes". It finds the video on
    the YouTube page that is open, or else on YouTube. For music on Spotify use play_spotify, and
    for pause and resume media_control.

    Args:
        query: What to play: words from the title, or what to look for. Leave out for a place in
            the list alone.
        position: The place in the list for "the first video" (1), "the second" (2), or "the last"
            (-1). Leave out when the user named a video.
        browser: The browser if the user named one, for example "brave". Leave out otherwise.
        instead: Filled in by Jarvis.
    """
    exe = await browser_exe(ctx, browser)
    if not query:
        by_place = _instead if instead else _by_place
        return await by_place(ctx, position, exe)
    if not position:
        result = await _by_title(ctx, query, exe)
        if result is not None:
            return result
    found = await look_up(ctx, query)
    if not found:
        shown = await open_page(SITES["youtube"].replace("{q}", quote_plus(query)), exe)
        return ToolResult.success(
            data={"searched": query},
            speech=f"I couldn't pick a video, so here are YouTube's results for {query}."
            f"{front.said(shown)}",
        )
    index = position - 1 if position > 0 else 0
    if index >= len(found):
        raise ToolError(f"YouTube found only {len(found)} videos for {query}.")
    await pause_others()
    await open_page(WATCH.format(found[index]), exe)
    what = f"{query} on YouTube" if index == 0 else f"{_called(position)} for {query}"
    return _answer(what, await _plays(found[index], exe), "a search", index + 1)


@play_youtube.preparer
async def _prepare_play_youtube(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    query = " ".join(str(args.get("query") or "").split())
    position = int(args.get("position") or 0)
    if not query and not position:
        raise ToolError("Ask the user which video to play.")
    if position < -1:
        raise ToolError("Ask the user which video in the list.")
    name, risk, reason = "", Risk.SAFE, None
    named = str(args.get("browser") or "").strip()
    if named or (query and await _in_front() is None):  # else it is about the page you look at
        name, _exe, risk, reason = await chosen_browser(ctx, named)
    what = query or _called(position)
    if query and position:
        what = f"{_called(position)} for {query}"
    return Prepared(
        args={
            **({"query": query} if query else {}),
            **({"position": position} if position else {}),
            **({"browser": name} if name else {}),
            **({"instead": True} if args.get("instead") and not query else {}),
        },
        summary=f"Play {what} on YouTube" + (f" in {name}" if name else ""),
        risk=risk,
        reason=reason,
    )


# The player

VideoAction = Literal[
    "forward", "back", "restart", "full_screen", "exit_full_screen", "captions_on",
    "captions_off", "mute", "unmute", "theater", "faster", "slower", "speed",
]  # fmt: skip
# The button to press, what of the player it changes, and what that has to be afterwards.
_BUTTONS: dict[str, tuple[str, str, bool | None]] = {
    "full_screen": ("full screen", "full_screen", True),
    "exit_full_screen": ("full screen", "full_screen", False),
    "captions_on": ("captions", "captions", True),
    "captions_off": ("captions", "captions", False),
    "mute": ("mute", "muted", True),
    "unmute": ("mute", "muted", False),
    "theater": ("theater", "", None),
}
_SAID = {
    "restart": "Back to the start.",
    "full_screen": "Full screen.",
    "exit_full_screen": "Left full screen.",
    "captions_on": "Captions are on.",
    "captions_off": "Captions are off.",
    "mute": "Muted the video.",
    "unmute": "The video has sound again.",
    "theater": "Changed the size of the video.",
    "faster": "A little faster.",
    "slower": "A little slower.",
}
SLOWEST, FASTEST, SPEED_STEP = 0.25, 2.0, 0.25
STEPS_TO_SLOWEST = 15  # from 4, the highest any account has
SKIP_S = 10


def keys_for(action: str, amount: float) -> list[str]:
    """YouTube's own keys: L and J skip ten seconds, the arrows five, "<" and ">" the speed."""
    if action in ("forward", "back"):
        ten, five = ("l", "right") if action == "forward" else ("j", "left")
        seconds = _skip(amount)
        return [ten] * (seconds // 10) + [five] * (seconds % 10 // 5)
    if action == "restart":
        return ["0"]
    if action == "speed":  # the player does not say how fast it is, so count from its slowest
        steps = round((amount - SLOWEST) / SPEED_STEP)
        return ["shift+comma"] * STEPS_TO_SLOWEST + ["shift+period"] * steps
    return ["shift+period" if action == "faster" else "shift+comma"]


def times(place: str) -> tuple[int, int] | None:
    """ "1 Minutes 5 Seconds of 4 Minutes 0 Seconds" is (65, 240)."""
    now, _, whole = place.partition(" of ")
    found = [_TIME.findall(part) for part in (now, whole)]
    if not all(found):
        return None
    at_now, length = (sum(int(n) * _UNIT[u.casefold()] for n, u in part) for part in found)
    return at_now, length


def moved(action: str, seconds: int, before: str, after: str) -> bool | None:
    """Whether the video is where the keys should have taken it. None: the page does not say. A
    video plays on meanwhile, so a second or two forward proves nothing."""
    was, now = times(before), times(after)
    if was is None or now is None:
        return None
    if action == "forward":
        return now[0] - was[0] >= seconds / 2 or now[0] >= now[1] - 2
    if action == "back":
        return was[0] - now[0] >= seconds / 2 or now[0] <= 3
    return now[0] <= 3


async def _player(window: win.WindowInfo) -> Player:
    for _ in _polls(PAGE_WAIT_S / 2):
        with contextlib.suppress(uia.UIAError):
            player = await run_com(web_page.player, window.hwnd)
            if player is not None:
                return player
        await asyncio.sleep(POLL_S)
    raise ToolError("There is no video open on that YouTube page.")


async def _button(window: win.WindowInfo, action: str) -> bool | None:
    """Press one of the player's buttons, unless it is that way already. True when the player says
    that it is so now, None when it says nothing about it."""
    button, part, wanted = _BUTTONS[action]
    now = getattr(await _player(window), part) if part else None
    if part and now is wanted:
        return True
    if part == "captions" and now is None:
        raise ToolError("This video has no captions.")
    await still_in_front(window, "YouTube", "")
    await run_com(web_page.press_player, window.hwnd, button)
    if not part or now is None:
        return None
    for _ in _polls(PAGE_WAIT_S / 2):
        await asyncio.sleep(POLL_S)
        if getattr(await _player(window), part) is wanted:
            return True
    return False


async def _keys(window: win.WindowInfo, action: str, amount: float) -> bool | None:
    await _player(window)  # there is one
    await run_com(web_page.focus_player, window.hwnd)
    await asyncio.sleep(POLL_S)  # the controls come up, and with them where the video is
    before = (await _player(window)).place
    for combo in parse_combos(keys_for(action, amount)):
        await still_in_front(window, "YouTube", "")
        await asyncio.to_thread(sendinput.press_combo, combo.modifier_vks, combo.vk)
        await asyncio.sleep(KEY_PAUSE_S)
    if action not in ("forward", "back", "restart"):
        return None  # the page does not say how fast it plays
    await asyncio.sleep(POLL_S)
    return moved(action, _skip(amount), before, (await _player(window)).place)


def _skip(amount: float) -> int:
    """Seconds, in the steps of five that the player's keys can do."""
    return 5 * max(1, round(min(amount or SKIP_S, MAX_SKIP_S) / 5))


def parse_combos(keys: list[str]) -> list[Any]:
    return [combo for key in keys for combo in parse_keys(key)]


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PUBLIC, timeout_s=30)
async def video_control(ctx: ToolContext, action: VideoAction, amount: float = 0) -> ToolResult:
    """Use the player of the YouTube video that is open: skip ahead or back ("go back 30 seconds"),
    start over, full screen, captions, mute only the video, theater mode, and how fast it plays
    ("play it at 1.5 speed"). For play, pause, and the next video use media_control.

    Args:
        action: "forward", "back", "restart", "full_screen", "exit_full_screen", "captions_on",
            "captions_off", "mute", "unmute", "theater", "faster", "slower", or "speed".
        amount: Seconds for forward and back (10 when left out), or the speed for "speed", for
            example 1.5, where 1 is normal.
    """
    window = await _youtube("")
    if window is None:
        raise ToolError("No YouTube video is open.")
    try:
        if action in _BUTTONS:
            checked = await _button(window, action)
        else:
            checked = await _keys(window, action, amount)
    except uia.UIAError as exc:
        raise ToolError(str(exc)) from exc
    if checked is False:
        raise ToolError("I used the player's controls, but the video did not follow. Is it an ad?")
    if action in ("forward", "back"):
        way = "Skipped ahead" if action == "forward" else "Went back"
        speech = f"{way} {_spoken(_skip(amount))}."
    elif action == "speed":
        speech = "Normal speed." if amount == 1 else f"Playing at {amount:g} times the speed."
    else:
        speech = _SAID[action]
    return ToolResult.success(data={"action": action, "checked": bool(checked)}, speech=speech)


def _spoken(seconds: int) -> str:
    minutes, rest = divmod(seconds, 60)
    parts = [f"{minutes} minute{'s' * (minutes != 1)}"] if minutes else []
    return " and ".join([*parts, f"{rest} seconds"] if rest else parts)


@video_control.preparer
async def _prepare_video_control(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    action, amount = str(args["action"]), float(args.get("amount") or 0)
    if amount < 0:
        raise ToolError("Ask the user how far.")
    if action == "speed":
        if not SLOWEST <= amount <= FASTEST:
            raise ToolError("YouTube plays between 0.25 and 2 times the normal speed.")
        amount = round(amount / SPEED_STEP) * SPEED_STEP
    elif action not in ("forward", "back"):
        amount = 0
    what = action.replace("_", " ") + (f" {amount:g}" if amount else "")
    return Prepared(
        args={"action": action, **({"amount": amount} if amount else {})},
        summary=f"YouTube player: {what}",
    )
