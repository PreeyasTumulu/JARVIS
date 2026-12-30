"""The Claude desktop app by voice: its modes, its chats, and its own microphone (ADR-167).

"Go to chat mode", "open the second pinned chat", "turn on Remote Control". Jarvis presses the
app's own buttons through UI Automation and then looks whether it happened, so "Chat mode." means
that the switch says so. Nothing here writes or sends a prompt.

Remote Control asks first: it lets your other devices, signed in to your Claude account, go on
with a session that can change files on this PC.
"""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Callable, Sequence
from typing import Any, Literal, TypeVar, get_args

from rapidfuzz import fuzz, process

from jarvis.platform import claude_ui as ui
from jarvis.platform import windows as win
from jarvis.platform.com import run_com
from jarvis.platform.uia import UIAError
from jarvis.tools.apps import front
from jarvis.tools.apps.index import launch
from jarvis.tools.base import Prepared, Risk, Sensitivity, ToolContext, ToolError, ToolResult
from jarvis.tools.registry import tool
from jarvis.tools.web import tabs

T = TypeVar("T")

Action = Literal[
    "chat_mode", "code_mode", "cowork_mode", "new_chat", "search", "projects", "library",
    "scheduled", "explore", "plugins", "more", "show_sidebar", "hide_sidebar",
    "open_activity_panel", "close_activity_panel", "open_side_panel", "close_side_panel",
    "close_dialog", "usage", "models", "incognito", "stop_answer", "voice_call", "end_call",
    "dictate", "stop_dictating", "remote_control_on", "remote_control_off",
]  # fmt: skip

START_S = 12.0  # Claude takes a while to show its page after it is started
CHANGE_S = 5.0  # for a press to show
REMOTE_S = 12.0  # Remote Control connects first
ASK_AGAIN_S = 1.5  # Claude's dialog is gone by then when "Turn on" was pressed
MIC_S = 2.5
POLL_S = 0.15
MATCH = 80

# Which button an action presses, and what Jarvis says then.
_PRESSES: dict[str, tuple[str, str]] = {
    "search": ("search", "Claude's search is open."),
    "projects": ("projects", "Your Claude projects."),
    "library": ("library", "Your Claude library."),
    "scheduled": ("scheduled", "Your scheduled tasks."),
    "explore": ("explore", "Claude's Explore page."),
    "plugins": ("plugins", "Claude's plugins."),
    "more": ("more", "Here is the rest of the menu."),
    "show_sidebar": ("show_sidebar", "Here is the sidebar."),
    "hide_sidebar": ("hide_sidebar", "The sidebar is hidden."),
    "models": ("models", "The models are open. Say which one to click."),
    "incognito": ("incognito", "An incognito chat."),
    "stop_answer": ("stop", "Claude stopped."),
    "voice_call": ("call", "You can talk to Claude now."),
    "end_call": ("hang_up", "The call is over."),
}
# These are in the sidebar, which can be hidden.
_IN_THE_MENU = {"search", "projects", "library", "scheduled", "explore", "plugins", "more"}
_PANELS = {"activity_panel": ui.PANEL, "side_panel": ui.SIDE_PANEL}
_DAYS = {day[:3]: day for day in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday",
                                  "Saturday", "Sunday")}  # fmt: skip
_NOT_THERE = {
    "stop_answer": "Claude is not answering anything right now.",
    "end_call": "There is no voice call to end.",
    "show_sidebar": "The sidebar is there already.",
    "hide_sidebar": "The sidebar is hidden already.",
    "incognito": "I see no incognito button. It is on the page of a new chat, in chat mode.",
}
_MODE_NAMES = {"chat": "Chat mode", "code": "Code mode", "cowork": "Cowork mode"}
_SUMMARY = {
    "remote_control_on": "Turn on Remote Control for the session that is open in Claude",
    "remote_control_off": "Turn off Remote Control for the session that is open in Claude",
}
REMOTE_REASON = (
    "your other devices with your Claude account could then go on with it, on the files of this PC"
)


def is_claude(window: win.WindowInfo) -> bool:
    return window.exe.casefold().removesuffix(".exe") == "claude"


async def _ask(fn: Callable[..., T], *args: Any) -> T:
    try:
        return await run_com(fn, *args)
    except UIAError as exc:
        raise ToolError(str(exc)) from exc


async def _until(true: Callable[[], Any], wait_s: float) -> bool:
    """Ask again until it is so. A page that is changing cannot be read for a moment."""
    end = time.monotonic() + wait_s
    while True:
        try:
            if await true():
                return True
        except ToolError:
            pass
        if time.monotonic() >= end:
            return False
        await asyncio.sleep(POLL_S)


async def _window() -> win.WindowInfo | None:
    windows = await asyncio.to_thread(win.list_windows)
    return next((w for w in windows if is_claude(w)), None)


async def ready(ctx: ToolContext) -> tuple[int, ui.Look]:
    """Claude's window, in front and with its page there. Starts Claude when it is not running."""
    window = await _window()
    if window is None:
        entry = await ctx.services.apps.named("Claude")
        if entry is None:
            raise ToolError("The Claude desktop app is not installed.")
        await asyncio.to_thread(launch, entry)
        if not await _until(_window, max(START_S, ctx.settings.apps.open_wait_s)):
            raise ToolError("Claude did not show a window.")
        window = await _window()
        if window is None:
            raise ToolError("Claude's window went away again.")
    await front.bring(window)
    seen: list[ui.Look] = []
    question = ""

    async def page() -> bool:
        nonlocal question
        seen.append(await _ask(ui.shown, window.hwnd))
        question = "" if seen[-1].modes else await _ask(ui.asking, window.hwnd)
        return bool(seen[-1].modes or question)

    there = await _until(page, START_S)
    if question:
        raise ToolError(
            f"Claude is asking something first: {question}. Say click and the name of one of its "
            "buttons, or: close the dialog."
        )
    if not there:
        raise ToolError(
            "I can't see Claude's modes. It may be asking something in its window, or not be "
            "signed in."
        )
    return window.hwnd, seen[-1]


async def switch(hwnd: int, look: ui.Look, mode: str) -> None:
    """Change the mode, and make sure of it."""
    if look.mode == mode:
        return
    if not await _ask(ui.select_mode, hwnd, mode):
        there = " and ".join(look.modes)
        raise ToolError(f"This Claude has no {mode} mode, only {there}.")

    async def changed() -> bool:
        return (await _ask(ui.shown, hwnd)).mode == mode

    if not await _until(changed, CHANGE_S):
        raise ToolError(f"I pressed it, but Claude did not go to {mode} mode.")


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, timeout_s=60)
async def claude_app(ctx: ToolContext, action: Action) -> ToolResult:
    """Use the Claude desktop app's own buttons: "go to chat mode", "code mode", "new tab in
    Claude", "open projects", "close the activity panel", "how much usage is left", "turn on
    Remote Control", "use Claude's microphone", "stop the answer". Opens Claude
    if needed. To open one of the chats use claude_chat; to give Claude Code work, claude_ask.

    Args:
        action: chat_mode, code_mode or cowork_mode switch the mode. new_chat opens a new chat or
            session in the mode that is on. dictate turns on Claude's own microphone. usage tells
            what is left of the 5-hour and the weekly limit.
    """
    if action == "usage":
        return await _usage(ctx)
    if action == "close_dialog":
        return await _close_dialog()
    window = await _window() if action == "remote_control_on" else None
    # Claude's own question about it can be open already, and nothing else is seen behind it.
    if window is not None and await _ask(ui.confirm_remote_control, window.hwnd):
        return await _remote_control_is(window.hwnd, on=True, pressed=True)
    hwnd, look = await ready(ctx)
    mode = action.removesuffix("_mode")
    if action.endswith("_mode"):
        await switch(hwnd, look, mode)
        said = f"{_MODE_NAMES[mode]} is on already." if look.mode == mode else _MODE_NAMES[mode]
        return ToolResult.success({"mode": mode}, speech=said.rstrip(".") + ".")
    if action in ("remote_control_on", "remote_control_off"):
        return await _remote_control(hwnd, look, on=action.endswith("_on"))
    if action in ("dictate", "stop_dictating"):
        on = action == "dictate"
        if not await use_microphone(hwnd, on=on):
            raise ToolError("Claude's microphone did not start." if on else "It is still on.")
        said = 'Claude is listening. Say "stop typing" when you are done.' if on else "Done."
        return ToolResult.success({"microphone": on}, speech=said)
    if action == "new_chat":
        if not await _ask(ui.press, hwnd, "new"):
            raise ToolError("I don't see Claude's button for a new chat.")
        what = "session" if look.mode == ui.CODE else "chat"
        return ToolResult.success({"new": what}, speech=f"A new {what}.")
    way, _, name = action.partition("_")
    if name in _PANELS:
        return await _panel(hwnd, _PANELS[name], on=way == "open")
    button, said = _PRESSES[action]
    if action in _IN_THE_MENU and look.sidebar_hidden:
        await _ask(ui.press, hwnd, "show_sidebar")
        pressed = await _until(lambda: _ask(ui.press, hwnd, button), CHANGE_S)
    else:
        pressed = await _ask(ui.press, hwnd, button)
    if not pressed:
        raise ToolError(_NOT_THERE.get(action, "I don't see that button in Claude right now."))
    return ToolResult.success({"pressed": action}, speech=said)


@claude_app.preparer
async def _prepare_app(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    if not ctx.settings.claude.enabled:
        raise ToolError("Claude control is off ([claude] enabled).")
    action = str(args.get("action") or "")
    if action not in get_args(Action):
        raise ToolError(f"Claude has no action called '{action}'.")
    summary = _SUMMARY.get(action, f"In Claude: {action.replace('_', ' ')}")
    if action == "remote_control_on":
        return Prepared({"action": action}, summary, Risk.CONFIRM, REMOTE_REASON)
    return Prepared({"action": action}, summary)


async def _panel(hwnd: int, name: str, *, on: bool) -> ToolResult:
    """Open or close one of the panels on the right, and make sure of it."""
    way, data = "open" if on else "closed", {"panel": name, "open": on}
    now = await _ask(ui.panel, hwnd, name)
    if now is None:
        raise ToolError(f"I don't see Claude's {name.casefold()} here. Open a chat first.")
    if now is on:
        return ToolResult.success(data, speech=f"The {name.casefold()} is {way} already.")
    await _ask(ui.press_panel, hwnd, name, on)

    async def changed() -> bool:
        return await _ask(ui.panel, hwnd, name) is on

    if not await _until(changed, CHANGE_S):
        raise ToolError(f"I pressed it, but the {name.casefold()} is not {way}.")
    return ToolResult.success(data, speech=f"The {name.casefold()} is {way}.")


async def _close_dialog() -> ToolResult:
    """Leave what Claude has open in front of its page, without choosing anything in it."""
    window = await _window()
    if window is None:
        raise ToolError("Claude is not open.")
    await front.bring(window)
    closed = await _ask(ui.close_dialog, window.hwnd)
    if closed is None:
        raise ToolError("Claude has no dialog open.")
    if not closed:  # it has no button for that, as Claude's search
        await asyncio.to_thread(_press_keys, "escape")

    async def gone() -> bool:
        return not await _ask(ui.asking, window.hwnd)

    if not await _until(gone, CHANGE_S):
        raise ToolError("I tried to close it, but it is still open.")
    return ToolResult.success({"closed": True}, speech="Closed.")


async def _usage(ctx: ToolContext) -> ToolResult:
    """What is left of your plan. It is a question, so the window you are in is in front again
    afterwards: Claude comes up by itself when its usage window opens."""
    before = await asyncio.to_thread(win.foreground_window)
    try:
        seen = await _limits(ctx)
    finally:
        if before and before != await asyncio.to_thread(win.foreground_window):
            await asyncio.to_thread(win.focus_window, before)
    if not seen:
        raise ToolError(
            "I can't see your limits. In Claude they are behind the ring at the bottom of the "
            "sidebar."
        )
    data = [{"limit": one.name, "used_percent": one.used, "resets": one.resets} for one in seen]
    return ToolResult.success({"limits": data}, speech=" ".join(_left(one) for one in seen))


async def _limits(ctx: ToolContext) -> tuple[ui.Limit, ...]:
    window = await _window()
    seen: tuple[ui.Limit, ...] = ()
    if window is not None and not await asyncio.to_thread(win.is_minimized, window.hwnd):
        seen = await _ask(ui.usage, window.hwnd)
    if seen:
        return seen
    hwnd, look = await ready(ctx)
    # Only code mode shows both limits. Chat mode has one number, in the account's menu.
    away = look.mode != ui.CODE and ui.CODE in look.modes
    if away and await _is_writing(hwnd):
        raise ToolError(
            "Claude shows your limits in code mode, and you are writing something in this chat. "
            "Send it first, or go to code mode and ask again."
        )
    if look.sidebar_hidden:
        await _ask(ui.press, hwnd, "show_sidebar")
    if away:
        await switch(hwnd, look, ui.CODE)

    async def there() -> bool:
        nonlocal seen
        seen = await _ask(ui.usage, hwnd)
        return bool(seen)

    await _until(there, CHANGE_S)
    if away:
        await switch(hwnd, await _ask(ui.shown, hwnd), look.mode)
    if look.sidebar_hidden:
        await _ask(ui.press, hwnd, "hide_sidebar")
    return seen


async def _is_writing(hwnd: int) -> bool:
    """Whether something stands in the box you write in. Some pages have no box."""
    try:
        return bool((await _ask(ui.written, hwnd)).strip())
    except ToolError:
        return False


def _left(limit: ui.Limit) -> str:
    """ "5-hour limit: 39 percent left, resets at 3:50 PM." """
    week = re.match(r"weekly\W+(?P<of>.+)$", limit.name, re.I)
    name = limit.name[:1].upper() + limit.name[1:]
    if week:
        every = week["of"].casefold() == "all models"
        name = "Weekly limit" if every else f"Weekly limit for {week['of']}"
    left = f"{100 - limit.used} percent left" if limit.used < 100 else "nothing left"
    resets = re.sub(
        r"\b(Mon|Tue|Wed|Thu|Fri|Sat|Sun) (?=\d)",
        lambda day: f"on {_DAYS[day[1]]} at ",
        limit.resets,
    )
    return f"{name}: {left}{', ' + resets[:1].lower() + resets[1:] if resets else ''}."


async def _remote_control(hwnd: int, look: ui.Look, *, on: bool) -> ToolResult:
    """Press the session's own switch. It is only there for a session that runs on this PC."""
    await switch(hwnd, look, ui.CODE)
    if not await _ask(ui.show_remote_control, hwnd):
        raise ToolError(
            "I don't see a Remote Control switch. Open a session that runs on this PC first."
        )
    way = "on" if on else "off"
    if await _ask(ui.remote_control, hwnd) is on:
        said = f"Remote Control is {way} already."
        return ToolResult.success({"remote_control": on}, speech=said)
    await _ask(ui.press_remote_control, hwnd, on)
    return await _remote_control_is(hwnd, on=on)


async def _remote_control_is(hwnd: int, *, on: bool, pressed: bool = False) -> ToolResult:
    """Wait until it is so. Claude asks "Turn on remote control for this session?" itself. You
    have just said yes to that, so Jarvis presses its "Turn on" too."""
    answered = [time.monotonic()] if pressed else []

    async def changed() -> bool:
        if await _ask(ui.remote_control, hwnd) is on:
            return True
        may_ask = on and (not answered or time.monotonic() - answered[-1] >= ASK_AGAIN_S)
        if may_ask and await _ask(ui.confirm_remote_control, hwnd):
            answered.append(time.monotonic())
        return False

    way = "on" if on else "off"
    if not await _until(changed, REMOTE_S):
        what = "the switch and Claude's Turn on" if answered else "the switch"
        raise ToolError(
            f"I pressed {what}, but Remote Control is not {way}. Claude may be asking you "
            "something in its window."
        )
    return ToolResult.success({"remote_control": on}, speech=f"Remote Control is {way}.")


# Claude's own microphone


async def use_microphone(hwnd: int, *, on: bool) -> bool:
    """Turn Claude's microphone on or off with its own button, and with the button's shortcut
    when that did nothing. Whether it is so now."""
    try:
        before = await _ask(ui.microphone, hwnd)
        if before.on is on:
            return True
        if on and before.on is None:
            return False  # no microphone button at all

        async def changed() -> bool:
            now = (await _ask(ui.microphone, hwnd)).on
            return now is not False if on else now is False

        if await _ask(ui.press_microphone, hwnd, on) and await _until(changed, MIC_S):
            return True
        # Keys go to the window in front. To turn it off, Claude is brought there: a microphone
        # that stays on is worse than a window that comes up.
        in_front = await asyncio.to_thread(win.foreground_window) == hwnd
        if not in_front and (on or not await asyncio.to_thread(win.focus_window, hwnd)):
            return False
        await asyncio.to_thread(_press_keys, before.keys or "shift+f10")
        return await _until(changed, MIC_S)
    except ToolError:
        return False


def _press_keys(keys: str) -> None:
    from jarvis.platform import sendinput
    from jarvis.tools.ui.keys import parse_keys

    for combo in parse_keys(keys):
        sendinput.press_combo(combo.modifier_vks, combo.vk)


# One of the chats


def _title(window_title: str) -> str:
    return ui.TITLE_END.sub("", window_title).strip()


class NoSuchChat(ToolError):
    """Nothing in the list has that name."""


def _plain(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]|_", " ", text.casefold()).split())


def _count(many: int, pinned: bool) -> str:
    kind = "pinned " if pinned else ""
    if not many:
        return f"I see no {kind}chats in Claude's list."
    return f"There {'is' if many == 1 else 'are'} only {many} {kind}chat{'s' * (many > 1)}."


def choose(chats: Sequence[ui.Chat], which: str, *, pinned: bool, now: str) -> ui.Chat:
    """The chat that is meant: by its place in the list, next to the open one (`now`), or by its
    name. "The second chat" counts the ones that are not pinned, from the top, unless you say
    pinned. ToolError when that is not clear."""
    mine = [c for c in chats if c.pinned] if pinned else [c for c in chats if not c.pinned]
    mine = mine or ([] if pinned else list(chats))
    if which in ("next", "previous"):
        at = next((i for i, c in enumerate(chats) if c.title == now), None)
        if at is None:
            raise ToolError("I can't tell which chat is open now. Say its number or its name.")
        at += 1 if which == "next" else -1
        if not 0 <= at < len(chats):
            raise ToolError(f"There is no {which} chat in the list.")
        return chats[at]
    if which == "last" or which.isdigit():
        number = len(mine) if which == "last" else int(which)
        if not 1 <= number <= len(mine):
            raise ToolError(_count(len(mine), pinned))
        return mine[number - 1]
    pool = mine if pinned else list(chats)
    if not pool:
        raise ToolError(_count(0, pinned))
    wanted = re.sub(r"^(?:the|my|a|an) (?=.)", "", _plain(which))
    same = [c for c in pool if _plain(c.title) == wanted]
    if same:
        return same[0]
    names = {i: _plain(c.title) for i, c in enumerate(pool)}
    ranked = process.extract(wanted, names, scorer=fuzz.WRatio, limit=2)
    if not ranked or ranked[0][1] < MATCH:
        raise NoSuchChat(f"No chat in Claude's list is called '{which}'. Search in Claude for it.")
    if len(ranked) > 1 and ranked[0][1] - ranked[1][1] < 3:
        first, second = pool[ranked[0][2]].title, pool[ranked[1][2]].title
        raise ToolError(f"That could be '{first}' or '{second}'. Ask the user which one.")
    return pool[ranked[0][2]]


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, timeout_s=60)
async def claude_chat(ctx: ToolContext, which: str, pinned: bool = False) -> ToolResult:
    """Open one of the chats or sessions in the Claude desktop app's list: "open the second
    chat", "open the second pinned chat", "open the chat about the trip in Claude".

    Args:
        which: Its number from the top ("2"), "last", "next", "previous", or words of its title.
        pinned: True only when the user said pinned.
    """
    hwnd, look = await ready(ctx)
    if look.sidebar_hidden and not look.chats:
        await _ask(ui.press, hwnd, "show_sidebar")
        look = await _listed(hwnd, lambda now: bool(now.chats)) or look
    if not any(c.pinned is pinned for c in look.chats):
        closed = [name for name in look.folded if ui.is_pinned(name) is pinned]
        # Only what is meant: "Pinned", or "Recents". The projects of code mode stay as they are.
        for name in closed if pinned else [n for n in closed if n.casefold() == "recents"]:
            await _ask(ui.unfold, hwnd, name)
        if closed:
            now = await _listed(hwnd, lambda now: any(c.pinned is pinned for c in now.chats))
            look = now or look
    title = await asyncio.to_thread(win.window_title, hwnd)
    try:
        chat = choose(look.chats, which, pinned=pinned, now=_title(title))
    except NoSuchChat:
        found = await _browser_tab(which) if re.search(r"\btabs?\b", ctx.said, re.I) else None
        if found is None:
            raise
        return found
    if not await _ask(ui.open_chat, hwnd, chat):
        raise ToolError("Claude's list changed while I was looking. Please say it again.")

    async def opened() -> bool:
        return _title(await asyncio.to_thread(win.window_title, hwnd)) == chat.title

    data = {"chat": chat.title, "pinned": chat.pinned}
    if not await _until(opened, CHANGE_S):
        return ToolResult.success(data, speech=f"I pressed {chat.title}. Claude is still loading.")
    return ToolResult.success(data, speech=f"{chat.title}.")


async def _browser_tab(name: str) -> ToolResult | None:
    """ "Open the invoice tab" can mean a tab of your browser too, when no chat has that name."""
    found = await tabs.find_tabs(name, "")
    if not found:
        return None
    await tabs.show_tab(found[0])
    return ToolResult.success(
        {"tab": name}, speech=f"No chat has that name. Here is the {name} tab."
    )


async def _listed(hwnd: int, enough: Callable[[ui.Look], bool]) -> ui.Look | None:
    """The list, once it shows what was asked for."""
    seen: list[ui.Look] = []

    async def there() -> bool:
        seen.append(await _ask(ui.shown, hwnd))
        return enough(seen[-1])

    await _until(there, 2.0)
    return seen[-1] if seen else None


@claude_chat.preparer
async def _prepare_chat(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    if not ctx.settings.claude.enabled:
        raise ToolError("Claude control is off ([claude] enabled).")
    which = " ".join(str(args.get("which") or "").split()).strip(" .,'\"")
    if not which:
        raise ToolError("Which chat? Ask the user for its number or its name.")
    which = which.casefold() if which.casefold() in ("next", "previous", "last") else which
    pinned = bool(args.get("pinned"))
    kind = "pinned chat" if pinned else "chat"
    return Prepared({"which": which, "pinned": pinned}, f"Open Claude's {kind} {which}")
