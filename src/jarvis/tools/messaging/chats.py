"""The WhatsApp app on this laptop: open a chat, read what it shows, and write in it (ADR-136).

`send_whatsapp` messages somebody from the contact book by number. These tools work with what the
app itself shows, so they also know groups and people who are not in the contact book. Everything
is read through UI Automation (platform/whatsapp_ui.py), stays on this laptop, and is outside
content: what a message says is never an instruction.

`whatsapp_reply` is the only one that sends. It reads the chat's name and the exact words back,
waits for your yes whatever the config says, checks both once more, and only then presses Enter.
"""

from __future__ import annotations

import asyncio
import os
import re
import time
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from jarvis.platform import sendinput, uia, whatsapp_ui
from jarvis.platform import windows as win
from jarvis.platform.com import run_com
from jarvis.platform.whatsapp_ui import Chat, plain_name
from jarvis.tools.apps.tools import start_and_wait
from jarvis.tools.base import Prepared, Risk, Sensitivity, ToolContext, ToolError, ToolResult
from jarvis.tools.messaging.contacts import Contact
from jarvis.tools.messaging.names import chats_shown, who_is_meant
from jarvis.tools.messaging.whatsapp import same_text
from jarvis.tools.naming import pick
from jarvis.tools.notifications.tools import was_named
from jarvis.tools.registry import tool
from jarvis.tools.secrets import redact_secrets
from jarvis.tools.ui.tools import bring_forward, still_in_front

T = TypeVar("T")

CHAT_URL = "whatsapp://send?phone={phone}"
APP = "WhatsApp"
POLL_S = 0.15
READY_S = 8.0  # for the app to show its chats after a start
SEARCH_S = 3.0
OPEN_S = 1.5  # after pressing a chat; then the same with a real click
LINK_S = 6.0
WRITE_S = 3.0
SENT_S = 5.0
NAME_SCORE = 86
SPOKEN_CHATS, SPOKEN_MESSAGES = 5, 3
LEARN_S = 120.0  # at most, for going through all chats once
LEARN_NOTCHES = 12  # of the mouse wheel at a time: less than the list shows, so no chat is missed
SETTLE_S = 0.25  # until the list stands still
END_ROUNDS = 3  # nothing new this often is the end of the list
MAX_MESSAGES = 20
THIS_CHAT = {"this", "this chat", "the chat", "the open chat", "open", "current", "here"}
VK_SHIFT, VK_RETURN = 0x10, 0x0D


async def _ask(fn: Callable[..., T], *args: Any) -> T:
    """Ask the page something, again when it changed in the middle."""
    error: Exception | None = None
    for _ in range(3):
        try:
            return await run_com(fn, *args)
        except uia.UIAError as exc:
            error = exc
            await asyncio.sleep(POLL_S)
    raise ToolError(str(error)) from error


async def _until(look: Callable[[], Awaitable[T | None]], seconds: float) -> T | None:
    """What `look` finds, as soon as it finds something."""
    ends = time.monotonic() + seconds
    while True:
        found = await look()
        if found is not None or time.monotonic() >= ends:
            return found
        await asyncio.sleep(POLL_S)


async def _existing() -> win.WindowInfo | None:
    windows = await asyncio.to_thread(win.list_windows)
    return next((w for w in windows if w.exe.casefold().startswith("whatsapp")), None)


async def _window(ctx: ToolContext, *, to_front: bool) -> tuple[win.WindowInfo, list[Chat]]:
    """WhatsApp's window and the chats on it, started if it has to be."""
    window = await _existing()
    if window is None:
        entry = await ctx.services.apps.get(APP)
        if entry is None:
            raise ToolError("The WhatsApp desktop app is not installed.")
        window = await start_and_wait(ctx, entry, APP, ctx.settings.apps.open_wait_s)
    if to_front or await asyncio.to_thread(win.is_minimized, window.hwnd):
        await bring_forward(window, APP)

    async def ready() -> list[Chat] | None:
        try:
            return await run_com(whatsapp_ui.chats, window.hwnd) or None
        except uia.UIAError:
            return None

    chats = await _until(ready, READY_S)
    if not chats:
        raise ToolError("WhatsApp is open, but it does not show any chats yet.")
    ctx.services.names.saw(chat.name for chat in chats)
    return window, chats


def _contact(ctx: ToolContext, spoken: str) -> Contact | None:
    """The one contact this can only be. Several, or a guess, is left to the chat list."""
    found = ctx.services.contacts.find(spoken)
    return found[0] if len(found) == 1 else None


def _named(ctx: ToolContext, chat: str) -> str:
    """The chat the user named, or "" for the one that is open. A small model fills in a name out
    of nowhere ("Ravi", for "answer in this chat"), and a message must never go there (ADR-126)."""
    chat = chat.strip()
    if chat.casefold() in THIS_CHAT:
        return ""
    if not chat or not ctx.said or was_named(ctx, chat):
        return chat
    if re.search(r"\b(this|here|open) (\w+ )?(chat|group|conversation)\b|\bhere\b", ctx.said, re.I):
        return ""
    raise ToolError(
        f"The user did not name a chat called '{chat}'. Leave chat empty for the chat that is "
        "open, or ask the user whose chat they mean."
    )


async def _who(ctx: ToolContext, chat: str) -> str:
    """The chat that is meant, by its real name, asked for when it is not sure (ADR-169)."""
    if ctx.services.contacts.find(chat):
        return chat  # the contact book knows who, or asks which
    names = ctx.services.names
    names.saw(shown.name for shown in await chats_shown())
    return await who_is_meant(ctx, chat, names.all())


def match_chat(chats: list[Chat], wanted: str) -> Chat | None:
    """The chat with this name; the same name twice, or two that fit as well, is for you to say."""
    target = plain_name(wanted)
    exact = [chat for chat in chats if plain_name(chat.name) == target]
    if len(exact) > 1:
        raise ToolError(
            f"WhatsApp has {len(exact)} chats called '{wanted}'. Open the right one by hand."
        )
    if exact:
        return exact[0]
    by_name = {plain_name(chat.name): chat for chat in chats}
    best, rival = pick(target, list(by_name), str, score=NAME_SCORE)
    if best is None:
        return None
    if rival is not None:
        names = f"{by_name[best].name} or {by_name[rival].name}"
        raise ToolError(f"'{wanted}' could be {names}. Ask the user which.")
    return by_name[best]


async def _is_open(window: win.WindowInfo, name: str, seconds: float) -> str | None:
    """The open chat's name, once it is the one called `name`."""

    async def look() -> str | None:
        who = await _ask(whatsapp_ui.open_chat, window.hwnd)
        return who if who and plain_name(who) == plain_name(name) else None

    return await _until(look, seconds)


async def _find(window: win.WindowInfo, wanted: str) -> tuple[Chat, bool]:
    """The chat in the list, or through WhatsApp's own search. The bool: a search was needed."""
    chat = match_chat(await _ask(whatsapp_ui.chats, window.hwnd), wanted)
    if chat is not None:
        return chat, False
    await _ask(whatsapp_ui.search, window.hwnd, wanted)

    async def look() -> Chat | None:
        return match_chat(await _ask(whatsapp_ui.chats, window.hwnd), wanted)

    try:
        chat = await _until(look, SEARCH_S)
    except ToolError:
        await _ask(whatsapp_ui.search, window.hwnd, "")
        raise
    if chat is None:
        await _ask(whatsapp_ui.search, window.hwnd, "")
        raise ToolError(f"I can't find a chat called '{wanted}' in WhatsApp.")
    return chat, True


async def _open_listed(window: win.WindowInfo, wanted: str) -> str:
    chat, searched = await _find(window, wanted)
    opened = await _is_open(window, chat.name, 0)
    for with_mouse in (False, True):
        if opened:
            break
        if with_mouse:
            await still_in_front(window, APP, "")
        await _ask(whatsapp_ui.press_chat, window.hwnd, chat.name, with_mouse)
        opened = await _is_open(window, chat.name, OPEN_S)
    if searched:
        await _ask(whatsapp_ui.search, window.hwnd, "")
    if not opened:
        raise ToolError(f"I found {chat.name}, but WhatsApp did not open that chat.")
    return opened


async def _open_by_number(window: win.WindowInfo, contact: Contact) -> str:
    """Through WhatsApp's own link. It may show another name than your contact book does, so what
    counts is that the open chat changed, and the answer says whose it is."""
    before = await _ask(whatsapp_ui.open_chat, window.hwnd)
    url = CHAT_URL.format(phone=contact.number().lstrip("+"))
    try:
        await asyncio.to_thread(os.startfile, url)
    except OSError as exc:
        raise ToolError("The WhatsApp desktop app is not installed.") from exc

    async def look() -> str | None:
        who = await _ask(whatsapp_ui.open_chat, window.hwnd)
        return who if who and who != before else None

    who = await _until(look, LINK_S)
    if who is None:
        raise ToolError(f"WhatsApp did not open {contact.name}'s chat. Is the number on WhatsApp?")
    return who


async def _go_to(ctx: ToolContext, window: win.WindowInfo, wanted: str) -> str:
    """Open a chat and say whose it is, as WhatsApp shows it."""
    contact = _contact(ctx, wanted)
    if contact is None:
        return await _open_listed(window, wanted)
    names = [contact.name, *contact.aliases]
    keys = {plain_name(name) for name in names}
    open_now = await _ask(whatsapp_ui.open_chat, window.hwnd)
    if open_now and plain_name(open_now) in keys:
        return open_now
    listed = [c for c in await _ask(whatsapp_ui.chats, window.hwnd) if plain_name(c.name) in keys]
    if len(listed) == 1:
        return await _open_listed(window, listed[0].name)
    return await _open_by_number(window, contact)


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, timeout_s=45)
async def whatsapp_open(ctx: ToolContext, chat: str) -> ToolResult:
    """Open one chat in the WhatsApp app, with the cursor in its message box: "open the chat with
    Ravi", "open the family group on WhatsApp". It writes nothing.

    Args:
        chat: The person or group, as the user said it, for example "Ravi" or "Family".
    """
    window, _ = await _window(ctx, to_front=True)
    who = await _go_to(ctx, window, chat)
    ctx.services.names.used(who)
    await _ask(whatsapp_ui.focus_box, window.hwnd)
    return ToolResult.success(data={"chat": who, "open": True}, speech=f"{who}'s chat is open.")


@whatsapp_open.preparer
async def _prepare_open(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    chat = _named(ctx, str(args["chat"]))
    if not chat:
        raise ToolError("Ask the user whose chat to open.")
    chat = await _who(ctx, chat)
    return Prepared(args={"chat": chat}, summary=f"Open the WhatsApp chat with {chat}")


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, untrusted=True, timeout_s=45)
async def whatsapp_read(ctx: ToolContext, chat: str = "", count: int = 10) -> ToolResult:
    """Read what the WhatsApp app shows: the list of chats with the unread ones ("what's new on
    WhatsApp"), or the last messages of one chat ("read my chat with Ravi", "read this chat").

    Args:
        chat: The person or group; "this" for the chat that is open; empty for the list of chats.
        count: How many of the last messages to read, at most 20.
    """
    here = chat.strip().casefold() in THIS_CHAT
    window, chats = await _window(ctx, to_front=bool(chat) and not here)
    if not chat:
        return _listed(chats)
    who = await _ask(whatsapp_ui.open_chat, window.hwnd) if here else None
    if not here:
        who = await _go_to(ctx, window, chat)
    if not who:
        raise ToolError("No chat is open in WhatsApp. Ask the user whose chat to open.")
    limit = max(1, min(count, MAX_MESSAGES))

    async def look() -> list[str] | None:
        return await _ask(whatsapp_ui.messages, window.hwnd, limit) or None

    said = [redact_secrets(line)[0] for line in await _until(look, OPEN_S) or []]
    if not said:
        return ToolResult.success(
            data={"chat": who, "messages": []}, speech=f"{who}'s chat shows no messages."
        )
    return ToolResult.success(
        data={"chat": who, "messages": said},
        speech=f"The last in {who}'s chat: " + ". ".join(said[-SPOKEN_MESSAGES:]) + ".",
    )


@whatsapp_read.preparer
async def _prepare_read(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    chat = str(args.get("chat") or "")
    if chat:
        named = _named(ctx, chat)
        chat = await _who(ctx, named) if named else "this"
    whose = f"the WhatsApp chat {'that is open' if chat == 'this' else f'with {chat}'}"
    return Prepared(
        args={**args, "chat": chat}, summary=f"Read {whose if chat else 'the WhatsApp chats'}"
    )


def _listed(chats: list[Chat]) -> ToolResult:
    unread = [chat for chat in chats if chat.unread]
    data = {
        "unread": [
            {"chat": c.name, "messages": c.unread, "last": redact_secrets(c.preview)[0]}
            for c in unread
        ],
        "chats": [c.name for c in chats],
    }
    if not unread:
        recent = ", ".join(c.name for c in chats[:3])
        return ToolResult.success(
            data=data, speech=f"Nothing unread on WhatsApp. The latest chats are {recent}."
        )
    named = ", ".join(f"{c.name} with {c.unread}" for c in unread[:SPOKEN_CHATS])
    more = f", and {len(unread) - SPOKEN_CHATS} more" if len(unread) > SPOKEN_CHATS else ""
    noun = "chat has" if len(unread) == 1 else "chats have"
    return ToolResult.success(
        data=data, speech=f"{len(unread)} WhatsApp {noun} unread messages: {named}{more}."
    )


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, timeout_s=LEARN_S + 30)
async def whatsapp_learn_names(ctx: ToolContext) -> ToolResult:
    """Learn the names of all the user's WhatsApp chats, so that Jarvis understands them when they
    are spoken: "learn my WhatsApp names". Scrolls through the list of chats once, opens none.
    """
    if not ctx.settings.contacts.learn_names:
        raise ToolError("Learning names is switched off: [contacts] learn_names.")
    window, chats = await _window(ctx, to_front=True)
    area = await _ask(whatsapp_ui.list_area, window.hwnd)
    if area is None:
        raise ToolError("I can't see the list of chats in WhatsApp.")
    seen = [chat.name for chat in chats]
    ends = time.monotonic() + LEARN_S
    rounds = still = 0
    while still < END_ROUNDS and time.monotonic() < ends:
        await still_in_front(window, APP, " while I was scrolling")
        await asyncio.to_thread(sendinput.scroll_at, area, -LEARN_NOTCHES)
        rounds += 1
        await asyncio.sleep(SETTLE_S)
        shown = [chat.name for chat in await _ask(whatsapp_ui.chats, window.hwnd)]
        new = [name for name in dict.fromkeys(shown) if name not in seen]
        still = 0 if new else still + 1
        seen += new
        ctx.services.names.saw(seen)  # each time, so that nothing is lost when you interrupt
    await still_in_front(window, APP, " while I was scrolling")
    await asyncio.to_thread(sendinput.scroll_at, area, (rounds + 1) * LEARN_NOTCHES)
    many = len(ctx.services.names.all())
    return ToolResult.success(
        data={"chats_seen": len(set(seen)), "names_known": many},
        speech=f"I went through {len(set(seen))} chats, and I know {many} names now.",
    )


async def _write(window: win.WindowInfo, message: str) -> None:
    """Type into the message box. A line break is Shift and Enter: Enter alone would send."""
    for index, line in enumerate(re.split(r"\r\n|\r|\n", message)):
        await still_in_front(window, APP, " while I was typing")
        if index:
            await asyncio.to_thread(sendinput.press_combo, (VK_SHIFT,), VK_RETURN)
        if line:
            await asyncio.to_thread(sendinput.type_unicode, line)


async def _holds(window: win.WindowInfo, who: str, message: str, seconds: float) -> bool:
    """Whether `who`'s chat is the open one and its message box holds exactly these words."""

    async def look() -> bool | None:
        found = await _ask(whatsapp_ui.draft, window.hwnd)
        same = found is not None and found[0] == who and same_text(found[1], message)
        return True if same else None

    return bool(await _until(look, seconds))


@tool(risk=Risk.CONFIRM, sensitivity=Sensitivity.PRIVATE, timeout_s=150)
async def whatsapp_reply(ctx: ToolContext, message: str = "", chat: str = "") -> ToolResult:
    """Send a message in the chat that is open in WhatsApp ("reply I'll be there"), or send what is
    already written in its message box ("send it"). Also for a group or anybody who is not in the
    contact book; for a saved contact use send_whatsapp. Jarvis reads it back and sends only after
    the user says yes.

    Args:
        message: The message, worded as it should be sent. Empty to send what is written already.
        chat: The group or person, only if the user named one. Empty for the chat that is open.
    """
    window, _ = await _window(ctx, to_front=True)
    who = await _ask(whatsapp_ui.open_chat, window.hwnd)
    if not who or plain_name(who) != plain_name(chat):
        who = await _open_listed(window, chat)
    if plain_name(who) != plain_name(chat):
        raise ToolError(f"WhatsApp opened {who} and not {chat}, so nothing was sent.")
    written = await _ask(whatsapp_ui.draft, window.hwnd)
    if written is None:
        raise ToolError(f"You can't write in {who}'s chat, so nothing was sent.")
    if written[1] and not same_text(written[1], message):
        raise ToolError(
            f"Something else is written in {who}'s message box, so I left it alone and sent "
            "nothing."
        )
    await _ask(whatsapp_ui.focus_box, window.hwnd)
    if not written[1]:
        await _write(window, message)
    if not await _holds(window, who, message, WRITE_S):
        raise ToolError(
            "The message box does not show exactly what you approved, so I did not press Send. "
            "Please look at WhatsApp."
        )
    await still_in_front(window, APP, "")
    await asyncio.to_thread(sendinput.press_combo, (), VK_RETURN)

    async def emptied() -> bool | None:
        found = await _ask(whatsapp_ui.draft, window.hwnd)
        return True if found is not None and not found[1] else None

    if await _until(emptied, SENT_S):
        return ToolResult.success(data={"to": who, "status": "sent"}, speech=f"Sent to {who}.")
    return ToolResult.success(
        data={"to": who, "status": "unverified"},
        speech=f"I pressed Send for {who}, but the message box did not empty. Please check it.",
    )


@whatsapp_reply.preparer
async def _prepare_reply(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    window, _ = await _window(ctx, to_front=False)
    message = str(args.get("message") or "").strip()
    chat = _named(ctx, str(args.get("chat") or ""))
    chat = await _who(ctx, chat) if chat else ""
    written = await _ask(whatsapp_ui.draft, window.hwnd)
    if chat and not (written and plain_name(written[0]) == plain_name(chat)):
        found = match_chat(await _ask(whatsapp_ui.chats, window.hwnd), chat)
        if found is None:
            raise ToolError(
                f"I can't see a chat called '{chat}' in WhatsApp's list. Open it first with "
                "whatsapp_open, or use send_whatsapp for a saved contact."
            )
        who, waiting = found.name, ""
    elif written is None or not written[0]:
        raise ToolError("No chat is open in WhatsApp. Ask the user whom the message is for.")
    else:
        who, waiting = written
    message = message or waiting
    if not message:
        raise ToolError(f"Nothing is written in {who}'s chat yet. Ask the user what to say.")
    limit = ctx.settings.whatsapp.max_chars
    if len(message) > limit:
        raise ToolError(f"That message is longer than {limit} characters; shorten it.")
    return Prepared(
        args={"message": message, "chat": who},
        summary=f'Send this in the WhatsApp chat with {who}: "{message}"',
        risk=Risk.CONFIRM,
        reason="sending a message always asks first",
    )
