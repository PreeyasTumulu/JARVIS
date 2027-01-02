"""One tool for what single apps can do, as their packs describe it (tools/apps/packs.py, ADR-202).

A command of Jarvis's own packs was looked at by a person and does one known thing, so it does not
ask like a free click or key press would. What closes or deletes still asks, and so does everything
in a pack of your own, by the rules for clicking and typing (tools/ui/guard.py).
"""

from __future__ import annotations

import asyncio
import contextlib
import re
from dataclasses import replace
from typing import Any
from urllib.parse import quote

from jarvis.platform import sendinput, uia
from jarvis.platform import windows as win
from jarvis.platform.com import run_com
from jarvis.tools.apps import front
from jarvis.tools.apps.packs import Command, Hit, Pack, Packs
from jarvis.tools.base import Prepared, Risk, Sensitivity, ToolContext, ToolError, ToolResult
from jarvis.tools.media.spotify import open_uri
from jarvis.tools.registry import Tool, tool
from jarvis.tools.ui import guard, seen
from jarvis.tools.ui.keys import KeyCombo, describe, parse_keys
from jarvis.tools.ui.tools import PASSWORD_REASON, bring_forward, read_controls, still_in_front
from jarvis.tools.web.tabs import OpenTab, find_tabs, open_page, show_tab

OPENS_S = 1.5  # how long a box may take to open, before anything is typed in it
POLL_S = 0.05
SETTLES_S = 0.2  # for what was typed, before the key after it
LOOK_S = 0.9  # how long a window may take to show that something happened
CHUNK = 50
MAX_WORDS = 500


def packs_of(ctx: ToolContext) -> Packs:
    return ctx.services.packs


def window_of(pack: Pack, windows: list[win.WindowInfo]) -> win.WindowInfo | None:
    """The app's window nearest to the front, or the one a pack prefers ("Meeting")."""
    own = [w for w in windows if pack.shows(w.exe, w.title, browser=front.has_tabs(w))]
    best = [w for w in own if pack.prefer and pack.prefer.casefold() in w.title.casefold()]
    return next(iter(best or own), None)


async def pick(hits: list[Hit]) -> Hit | None:
    """Which of these is meant: in an app that was named and is open, in the one you look at, in
    one that is open behind it ("mute me" works from everywhere), or what needs no window."""
    if not hits:
        return None
    windows: list[win.WindowInfo] = []
    if any(hit.named or hit.does.needs_window or not hit.does.anywhere for hit in hits):
        windows = [
            w
            for w in await asyncio.to_thread(win.list_windows)
            if not w.title.startswith(front.CHAT_TITLE)
        ]
    for hit in hits:
        if hit.named and window_of(hit.pack, windows) is not None:
            return hit
    for hit in hits:
        if window_of(hit.pack, windows[:1]) is not None:
            return hit
    for hit in hits:
        if hit.does.anywhere and (not hit.does.needs_window or await _is_open(hit.pack, windows)):
            return hit
    # Named and not open: the tool says so.
    return next((hit for hit in hits if hit.surely), None)


async def in_front_pack(packs: Packs) -> Pack | None:
    """The pack of the app you look at."""
    window = await asyncio.to_thread(front.in_front)
    return next((p for p in packs.packs if window and window_of(p, [window])), None)


def listing(tool: Tool, pack: Pack) -> Tool:
    """The tool with this app's commands in its description, for the model."""
    names = (
        f"{name} (words: {'a number' if '{n}' in does.say[0] else 'what to fill in'})"
        if does.fills
        else name
        for name, does in pack.commands.items()
    )
    return replace(
        tool, description=f"{tool.description} The commands of {pack.name}: {', '.join(names)}."
    )


async def _is_open(pack: Pack, windows: list[win.WindowInfo]) -> bool:
    """Also in a tab that is not the one shown: a meeting goes on behind what you present."""
    if window_of(pack, windows) is not None:
        return True
    return bool(pack.pages) and any(map(front.has_tabs, windows)) and await _tab(pack) is not None


async def _tab(pack: Pack) -> OpenTab | None:
    for page in pack.pages:
        for tab in await find_tabs(page):
            if pack.shows("", tab.name, browser=True):
                return tab
    return None


def call_of(hit: Hit) -> tuple[str, dict[str, Any]]:
    args = {"app": hit.pack.name, "command": hit.command}
    return "app_command", {**args, "words": hit.words} if hit.words else args


async def _window(pack: Pack) -> win.WindowInfo:
    window = window_of(pack, await asyncio.to_thread(win.list_windows))
    if window is not None:
        return window
    if (tab := await _tab(pack)) is not None:
        await show_tab(tab)
        return tab.window
    raise ToolError(f"{pack.name} is not open. Open it first.")


def _keys(keys: str, words: str) -> list[KeyCombo]:
    return parse_keys(keys.replace("{n}", ", ".join(words))) if keys else []


def _filled(text: str, words: str) -> str:
    return text.replace("{words}", words).replace("{n}", words)


def _begins(control: uia.Control, names: list[str]) -> bool:
    said = control.name.casefold()
    return any(re.match(rf"{re.escape(name.casefold())}(?!\w)", said) for name in names)


async def _tap(window: win.WindowInfo, app: str, combos: list[KeyCombo]) -> None:
    for combo in combos:
        await still_in_front(window, app, "")
        await asyncio.to_thread(sendinput.press_combo, combo.modifier_vks, combo.vk)


async def _spot(window: win.WindowInfo) -> uia.Control | None:
    """Where typed text would go."""
    with contextlib.suppress(uia.UIAError):
        return await run_com(uia.focused_control, window.hwnd)
    return None


async def _opened(window: win.WindowInfo, before: uia.Control | None) -> None:
    """Wait for the box that a key opens. If it stays shut, the words would go into your text."""
    for _ in range(round(OPENS_S / POLL_S)):
        await asyncio.sleep(POLL_S)
        now = await _spot(window)
        if now is not None and now != before:
            return
    if before is not None:
        raise ToolError("The box for that did not open, so I typed nothing.")


async def _type(window: win.WindowInfo, app: str, text: str) -> None:
    spot = await _spot(window)
    if spot is not None and spot.password:
        raise ToolError(f"Blocked: {PASSWORD_REASON}.")
    for start in range(0, len(text), CHUNK):
        await still_in_front(window, app, f" after {start} characters" if start else "")
        await asyncio.to_thread(sendinput.type_unicode, text[start : start + CHUNK])


async def _in_window(ctx: ToolContext, pack: Pack, does: Command, words: str) -> ToolResult:
    window = await _window(pack)
    await bring_forward(window, pack.name)
    data: dict[str, Any] = {"app": pack.name}
    combos = _keys(does.keys, words)
    done = ""
    if does.press or does.there:
        controls = [c for c in await read_controls(ctx, window) if c.kind != "text"]
        button = next((c for c in controls if c.enabled and _begins(c, does.press)), None)
        if button is not None:
            try:
                await run_com(uia.press, window.hwnd, button)
            except uia.UIAError as exc:
                raise ToolError(str(exc)) from exc
            return ToolResult.success({**data, "pressed": button.name}, speech=_said(does, words))
        if any(_begins(c, does.there) for c in controls):
            return ToolResult.success({**data, "already": True}, speech=does.already or does.said)
        if not combos:
            raise ToolError(f"I can't find {does.press[0]} in {pack.name}.")
        # The button is not where it used to be, or in another language, and the key only changes
        # it from one to the other. So it is pressed, and nothing is claimed.
        done = f"I pressed {describe(combos)} in {pack.name}, but I can't see what it did."
    before = None if does.quiet or done else await seen.look(ctx, window, read=False)
    spot = await _spot(window) if combos and (does.type or pack.leave) else None
    if spot is not None and pack.leave and not does.within and _begins(spot, [pack.not_in]):
        await _tap(window, pack.name, parse_keys(pack.leave))
        await asyncio.sleep(SETTLES_S)
        spot = await _spot(window)
    await _tap(window, pack.name, combos)
    if does.type:
        if combos:
            await _opened(window, spot)
        await _type(window, pack.name, _filled(does.type, words))
    if does.then:
        await asyncio.sleep(SETTLES_S)
        await _tap(window, pack.name, parse_keys(does.then))
    if before is not None and not await seen.changed(ctx, before, wait_s=LOOK_S):
        data["changed"] = False
        done = f"I did that in {pack.name}, but I see no change there. Have a look."
    return ToolResult.success(data, speech=done or _said(does, words))


def _said(does: Command, words: str) -> str:
    return _filled(does.said, words) or "Done."


async def _open(pack: Pack, does: Command, words: str) -> bool | None:
    address = _filled(does.open, quote(words, safe=""))
    if address.startswith("https://"):
        return await open_page(address)
    before = await front.windows_now()
    await asyncio.to_thread(open_uri, address)

    def belongs(window: win.WindowInfo) -> bool:
        return pack.shows(window.exe, window.title, browser=False)

    return await front.show(before, belongs)


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, egress=True, timeout_s=40)
async def app_command(ctx: ToolContext, app: str, command: str, words: str = "") -> ToolResult:
    """Use one of the app's own commands, such as "bold" in Word, "mute" in a meeting, or
    "go_to_line" in VS Code. Quicker and surer than clicking, when the app has such a command.

    Args:
        app: The app, for example "Word" or "Google Meet".
        command: The name of the command, exactly as it is listed for that app.
        words: What to fill in, only for a command that says so: a number, or what to look for.
    """
    pack, does = _find(ctx, app, command)
    if does.open:
        shown = await _open(pack, does, words)
        if not does.needs_window:
            speech = f"{_said(does, words)}{front.said(shown)}"
            return ToolResult.success({"app": pack.name, "opened": command}, speech=speech)
    return await _in_window(ctx, pack, does, words)


def _find(ctx: ToolContext, app: str, command: str) -> tuple[Pack, Command]:
    pack = packs_of(ctx).named(app)
    if pack is None:
        raise ToolError(f"I have no list of commands for {app}. Use click or press_keys there.")
    does = pack.commands.get(command)
    if does is None:
        raise ToolError(
            f"{pack.name} has no command {command!r}. It has {', '.join(pack.commands)}."
        )
    return pack, does


@app_command.preparer
async def _prepare_app_command(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    pack, does = _find(ctx, str(args["app"]), str(args["command"]).strip().casefold())
    name = next(key for key, one in pack.commands.items() if one is does)
    words = " ".join(str(args.get("words") or "").split())
    if does.fills and not words:
        raise ToolError(f"Ask the user what to fill in for {name.replace('_', ' ')}.")
    if "{n}" in does.say[0] and not re.fullmatch(r"\d{1,4}", words):
        raise ToolError("Ask the user which number.")
    if len(words) > MAX_WORDS:
        raise ToolError(f"That is more than {MAX_WORDS} characters.")
    words = words if does.fills else ""
    risk, reason = _rating(ctx, pack, does, words)
    what = name.replace("_", " ") + (f": {words}" if words else "")
    return Prepared(
        args={"app": pack.name, "command": name, **({"words": words} if words else {})},
        summary=f"{pack.name}: {what}",
        risk=risk,
        reason=reason,
    )


def _rating(ctx: ToolContext, pack: Pack, does: Command, words: str) -> tuple[Risk, str | None]:
    combos = [*_keys(does.keys, words), *_keys(does.then, "")]
    asks = (Risk.CONFIRM, "this is hard to take back") if does.asks else (Risk.SAFE, None)
    ratings = [asks, guard.keys_risk(combos)]
    for exe in pack.programs or ([""] if does.needs_window else []):
        in_app = guard.app_ui_risk(pack.name, exe, ctx.settings.safety)
        if in_app[0] is Risk.BLOCKED or (pack.yours and does.needs_window):
            ratings.append(in_app)
    if pack.yours:
        ratings += [guard.target_risk(name) for name in does.press]
        if does.then and pack.pages:
            ratings.append((Risk.CONFIRM, "Enter in a browser can send or submit something"))
    return guard.combine(*ratings)
