"""The router pipeline: ordered stages that may handle a request before any model sees it.

Taken from OpenVoiceOS's intent pipeline and Home Assistant's "prefer handling commands
locally" (docs/RESEARCH.md section 6.2, ADR-083). Each stage answers "this tool call" or "not
mine" within a time limit, and the first match wins. The last stage, "agent", is the model.
A match is only a proposed call: it enters the agent graph at the guard node and passes the
policy gate like any call the model makes, so a stage can never run a tool by itself.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

from jarvis.core.all_day import completed, hint, missing, small_answer, snooze_call
from jarvis.core.everyday import (
    Call,
    app_request,
    as_json,
    everyday_call,
    person_request,
    search_call,
)
from jarvis.core.fast_path import exact_call, teach_call
from jarvis.core.filing import IT, filing_call
from jarvis.core.follow_up import Front, Known, Meant, follow_up, standing
from jarvis.core.hands_on import (
    browse_call,
    claude_call,
    find_words,
    front_call,
    last_window_call,
    message_call,
    named_place,
    new_window_of,
    nothing_to_say,
    private_window_call,
    sends_it,
    step_in_window,
    whatsapp_call,
    word_from,
)
from jarvis.core.joined import (
    AS_SAID,
    CONTENT,
    NOT_FIRST,
    ON_SCREEN,
    WHOLE,
    alike,
    asks,
    cuts,
    ends_in_its_time,
    ends_open,
    goes_on,
    reminds,
    same_again,
    swallowed,
)
from jarvis.core.look_up import web_call
from jarvis.core.moment import Moment
from jarvis.core.open_windows import may_be_work, names_of, work_in
from jarvis.core.small_talk import readings, steady
from jarvis.core.spreadsheets import sheet_call
from jarvis.core.tool_routing import SELECTION_EDIT_COMMAND, steps_in_app, task_in_app
from jarvis.core.watching import play_call, player_call, search_here_call, tab_call
from jarvis.core.writing import event_call, mail_call
from jarvis.platform import windows as win
from jarvis.services import Services
from jarvis.tools.apps.commands import call_of, pick
from jarvis.tools.apps.front import CHAT_TITLE, has_tabs, in_front, runs_alone
from jarvis.tools.apps.index import AppEntry
from jarvis.tools.office.calculator import calculator_in_front, can_show
from jarvis.tools.registry import Registry
from jarvis.tools.system.arithmetic import spoken_math
from jarvis.tools.ui.across import read_parts
from jarvis.tools.ui.guard import BROWSERS, SENDS_WITH_ENTER
from jarvis.tools.web.addresses import installed_site, site_address, site_shown
from jarvis.voice.phrases import (
    is_stop_command,
    parse_yes,
    plain,
    polite_start,
    strip_wake_word,
)
from jarvis.voice.typing import is_literal, words_to_type

log = logging.getLogger(__name__)

AGENT = "agent"
CLOUD = "cloud"  # recorded as handled_by when a cloud model answered the agent stage
FAST_STAGES = ("in_app", "exact_phrase", "arithmetic", "follow_up", "template")
# These can go on ("note that ..."), so a pause may only be you thinking of the next word.
OPEN_ENDED = frozenset(
    {
        "take_note",
        "calculate",
        "calculator_show",
        "type_text",
        "rewrite_selection",
        "search_site",
        "search_here",
        "play_spotify",
        "send_whatsapp",
        "whatsapp_reply",
        "whatsapp_open",  # "open the chat with Ravi ... and say I'm late"
        "claude_new",
        "work_across_apps",
        "app_command",  # "go to line forty ... two"
        "click",  # "click reply ... all"
        "set_reminder",
        "set_timer",  # "an hour ... and ten minutes"
        "weather",  # "what's the weather ... in Delhi"
        "calendar_events",
        "tell_time",  # "what time is it ... in London"
        "power",  # "shut down ... in an hour"
        "find_file",  # "find my resume ... from last year"
        "remember",
    }
)


@dataclass(frozen=True)
class RouteRequest:
    text: str
    registry: Registry
    services: Services
    offer_pending: bool = False  # the last reply offered the morning briefing
    moment: Moment = field(default_factory=Moment)  # what came before (ADR-147)


@dataclass(frozen=True)
class Routed:
    """A stage's answer: run this tool with these JSON arguments, without the model. `meant` says
    more when one call is not all of it: several calls, a question, or what the model should
    read (core/follow_up.py)."""

    stage: str
    name: str = ""
    arguments: str = "{}"
    meant: Meant | None = None


StageFn = Callable[[RouteRequest], Awaitable[tuple[str, str] | Meant | None]]


_NO_THANKS = re.compile(
    r"(?:no|nope|nah|not now|not today|later|maybe later|skip it)(?: (?:thanks|thank you|later|"
    r"not (?:now|today)|maybe later|i'm good|it's fine))*"
)


async def exact_phrase(request: RouteRequest) -> tuple[str, str] | Meant | None:
    """Whole short commands ("pause the music", "hang up") and the answer to the briefing offer."""
    if request.offer_pending and parse_yes(request.text):
        return "briefing", "{}"
    if request.offer_pending and _NO_THANKS.fullmatch(plain(request.text)):
        return Meant(reply="Okay.")
    dropped = request.services.dropped.request(request.text)
    if dropped is not None:
        return dropped[0], json.dumps(dropped[1])
    return exact_call(request.text)


async def arithmetic(request: RouteRequest) -> tuple[str, str] | None:
    """A request that is only a sum (ADR-082)."""
    expression = spoken_math(request.text)  # the raw text: normalizing would drop + and *
    if expression is None:
        return None
    if can_show(expression) and await asyncio.to_thread(calculator_in_front):
        return "calculator_show", json.dumps({"expression": expression})  # you are looking at it
    return "calculate", json.dumps({"expression": expression})


_OPEN = re.compile(
    r"^(?:open(?: up)?|launch|start(?: up)?|run)\s+(?:the\s+)?(?P<app>[\w .+#-]{2,40}?)(?:\s+app)?$"
)
_MUTE = {"mute": True, "mute the volume": True, "unmute": False, "unmute the volume": False}
# "note that the plumber comes on tuesday", "jot down buy milk", "make a note: call the bank".
# The live test saw the model call take_note with read_notes' argument instead.
# "Add a note to call mom" is left to the model: "add a note to ..." can mean a calendar event
# or another app's notes (an MCP notes server, in a test), so those words need "that" or ":".
_NOTE = re.compile(
    r"^(?:please\s+)?(?:(?:note|jot)(?:\s+down)?(?:\s+that)?|write\s+down(?:\s+that)?|"
    r"(?:make|take|add)\s+a\s+note\s*(?:that|:))\s*:?\s+(?P<text>\S.{1,1999})$",
    re.I | re.S,
)


# "Type buy a pen in notepad", "in notepad, type buy a pen". Hermes described how to do it instead
# of doing it (2026-12-27). "Write a poem in notepad" wants one written, so only "type" counts.
_TYPE_IN = (
    re.compile(
        r"^(?:in|into) (?:the |my )?(?P<app>[\w .+#-]{2,40}?),? type (?:out )?(?P<text>.+)$",
        re.I | re.S,
    ),
    re.compile(
        r"^type (?:out )?(?P<text>.+) (?:in|into) (?:the |my )?(?P<app>[\w .+#-]{2,40}?)[.!]?$",
        re.I | re.S,
    ),
)


async def _type_in(request: RouteRequest) -> tuple[str, str] | None:
    raw = polite_start(strip_wake_word(" ".join(request.text.split())))
    if steps_in_app(raw):
        return None
    for shape in _TYPE_IN:
        match = shape.match(raw)
        if match is None or not is_literal(match["text"]):
            continue
        entry = await request.services.apps.named(match["app"])
        if entry is not None:
            args = {"app": entry.name, "text": match["text"].strip()}
            return "type_text", json.dumps(args, ensure_ascii=False)
    return None


async def meant(request: RouteRequest) -> Meant | None:
    """What leans on what came before, on the window you look at, or on what you told Jarvis to do
    from now on (core/follow_up.py)."""
    known = known_to(request)
    told = request.services.memory.standing()
    return await standing(request.text, told, known) or await follow_up(request.text, known)


def known_to(request: RouteRequest) -> Known:
    """What a follow-up can be about: the last things done, the window in front, apps, people, and
    the other rules."""
    names = _people(request)
    apps = request.services.apps

    async def command(text: str) -> Call | None:
        if is_stop_command(text):
            return None
        for stage in (exact_phrase, arithmetic, template):
            found = await stage(replace(request, text=text, offer_pending=False))
            if isinstance(found, Meant):
                return found.calls[0] if len(found.calls) == 1 else None
            if found is not None:
                return found[0], json.loads(found[1])
        return None

    async def front() -> Front | None:
        window = await asyncio.to_thread(in_front)
        if window is None:
            return None
        program = window.exe.casefold().removesuffix(".exe")
        page = has_tabs(window)
        return Front(
            await apps.window_name(window.title, window.exe),
            program,
            browser=page,
            youtube=page and site_shown(window.title) == "youtube",
        )

    async def app(spoken: str) -> str | None:
        entry = await apps.named(spoken)
        return entry.name if entry else None

    def person(spoken: str) -> str | None:
        return names.get(spoken.casefold().strip()) or request.services.names.surely(spoken)

    def now() -> datetime:
        return datetime.fromtimestamp(request.services.reminders.clock())

    return Known(request.moment, front, command, app, person, now)


async def template(request: RouteRequest) -> tuple[str, str] | Meant | None:
    """Commands with one slot, filled from what is on this laptop ("open {app}", "volume {n}").

    "open {app}" matches only when the app is an exact name or alias in the app index, so
    "open my report" still goes to the model, which knows files and sites. "Open youtube" is the
    site, also when Chrome put it in the Start menu as an app (ADR-142). On a fresh data folder the
    first scan of the Start menu outlives the stage's time limit, and that one request goes to the
    model.

    Everything else with one obvious meaning is in core/everyday.py.
    """
    # "note that ..." keeps the user's own words, case and punctuation, so it reads the raw text.
    note = _NOTE.match(strip_wake_word(request.text).strip())
    if note is not None and await _work_in_app(request, note[0]) is None:
        return "take_note", json.dumps({"text": note["text"].strip()}, ensure_ascii=False)
    typed = await _type_in(request)
    if typed is not None:
        return typed
    phrase = plain(request.text)
    if SELECTION_EDIT_COMMAND.match(phrase):  # "make this shorter": the instruction is the request
        instruction = strip_wake_word(request.text).strip()
        return "rewrite_selection", json.dumps({"instruction": instruction}, ensure_ascii=False)
    if phrase in _MUTE:
        return "set_volume", json.dumps({"mute": _MUTE[phrase]})
    apps = request.services.apps
    another = new_window_of(phrase)
    if another is not None and (entry := await apps.named(another)) is not None:
        return "open_app", json.dumps({"name": entry.name, "new_window": True})
    opened = _OPEN.match(phrase)
    if opened is not None:
        spoken = opened["app"].strip()
        entry = await apps.named(spoken)
        the_app = phrase.endswith(" app")
        address = _site_of(entry, spoken)
        if address is not None and not (the_app and entry is not None):
            return "open_url", json.dumps({"url": address})
        if entry is not None:
            return "open_app", json.dumps({"name": f"{entry.name} app" if address else entry.name})
    about = app_request(phrase)
    if about is not None:
        spoken, call = about
        entry = await apps.named(spoken)
        wanted = {"focus_app": "switch", "close_app": "close"}.get(call(spoken)[0])
        if wanted and _site_of(entry, spoken) and not await asyncio.to_thread(runs_alone, spoken):
            return as_json(("browser_tab", {"action": wanted, "tab": spoken}))
        if entry is not None:
            return as_json(call(entry.name))
    person = person_request(request.text)
    if person is not None:
        who, person_call = person
        contact = _people(request).get(who.casefold())
        if contact is not None:
            return as_json(person_call(contact))
    words = polite_start(strip_wake_word(" ".join(request.text.split())))
    left_out = _left_out(request, phrase, words)
    if left_out is not None:
        return left_out
    written = mail_call(words) or event_call(words)
    if written is not None and not _for_another_server(request):
        return as_json(written)
    sheet = await _in_a_sheet(request)
    if sheet is not None:
        return as_json(sheet)
    filing = _filing(request)
    if filing is not None:
        return as_json(filing)
    page = _MAIL_PAGE.match(phrase)
    if page is not None and not _for_another_server(request):
        _, _, where = request.services.mail.address.rpartition("@")
        return as_json(("open_url", {"url": _MAIL_PAGES.get(where.casefold(), _GMAIL)}))
    screen = await _on_screen(request, phrase)
    if screen is not None:
        return as_json(screen)
    words_here = find_words(words)
    if words_here is not None and (found := await _find_here(request, words_here)) is not None:
        return found
    reminders = request.services.reminders
    now = datetime.fromtimestamp(reminders.clock())
    everyday = everyday_call(request.text, now)
    if everyday is None:
        music = await _music(request)
        if music is not None:
            return music
        work = await _work_in_a_window(request) or hint(phrase, words)
        if work is None and reminders.rang is not None:
            item, at = reminders.rang
            work = snooze_call(phrase, (item.kind, item.message, reminders.clock() - at))
        if work is not None:
            return as_json(work)
        answer = small_answer(phrase)
        if answer:
            return Meant(reply=answer)
        facts = request.services.memory.texts()
        search = web_call(phrase, words, _people(request), facts)
        return as_json(search) if search and not _for_another_server(request) else None
    if everyday[0] != "open_url" and _for_another_server(request):
        return None
    return as_json(everyday)


# "Play some jazz" says no app. It is a request for music only when something says so, or when it
# is short: "play the video about rain" and "play with me" are something else.
_PLAY_MUSIC = re.compile(
    r"^(?:play|put on)(?: me)?(?: some| a bit of| a little)? (?P<q>(?!with\b|it\b|that\b|this\b|"
    r"the (?:video|movie|film|game)\b|(?:music|songs?|something|anything)$)[\w' &.-]+?)"
    r"(?: music| songs?)?[.!]?$",
    re.I,
)
_NOT_MUSIC = re.compile(
    r"\b(?:videos?|movies?|films?|games?|episodes?|trailers?|clips?|recordings?|slides?(?:how)?|"
    r"presentation|messages?|voice ?mails?|chess|cards|ludo|cricket|football|sudoku|solitaire|quiz|"
    r"dead|along|nice|my|on|in)\b",
    re.I,
)


async def _music(request: RouteRequest) -> Meant | None:
    """ "Play some jazz" does not need a model to pick a player: it is the one you told Jarvis to
    use, or else Spotify when that is installed, or else YouTube."""
    match = _PLAY_MUSIC.match(polite_start(strip_wake_word(" ".join(request.text.split()))))
    if match is None or _NOT_MUSIC.search(match["q"]):
        return None
    player = request.services.memory.standing().music
    if not player:
        player = "spotify" if await request.services.apps.named("spotify") else "youtube"
    return Meant(calls=((f"play_{player}", {"query": match["q"].strip()}),))


_MAIL_PAGE = re.compile(
    r"^(?:open(?: up)?|go to|take me to|bring up) (?:my |the )?(?:e ?mails?|mail(?: ?box)?|inbox)$"
)
_GMAIL = "https://mail.google.com"
_MAIL_PAGES = {
    "gmail.com": _GMAIL,
    **dict.fromkeys(("outlook.com", "hotmail.com", "live.com"), "https://outlook.live.com/mail/"),
    "yahoo.com": "https://mail.yahoo.com",
    "icloud.com": "https://www.icloud.com/mail",
    "proton.me": "https://mail.proton.me",
}


def _left_out(request: RouteRequest, phrase: str, raw: str) -> Meant | None:
    """ "Set a timer", "message Ravi": one short question, and the answer completes the command."""
    asks = missing(phrase)
    if asks is not None:
        question, whole = asks

        async def complete(answer: str) -> Meant | None:
            known = known_to(request)
            words = completed(whole, answer)
            call = await known.command(words)
            if call is not None:
                return Meant(calls=(call,))
            # "Open Notepad" answers nothing: it is a request of its own.
            return None if await known.command(answer) else Meant(request=words)

        return Meant(question=question, then=complete)
    names = _people(request)
    person = nothing_to_say(raw, names)
    if person is None:
        return None
    called, contact = person

    async def send(answer: str) -> Meant | None:
        call = message_call(f"message {called} saying {answer}", names)
        return Meant(calls=(call,)) if call else Meant(request=f"Message {contact}: {answer}")

    return Meant(question=f"What should I tell {contact}?", then=send)


async def _find_here(request: RouteRequest, words: str) -> Meant | None:
    """ "Find the word budget on this page": the app's own search box, and the words in it."""
    window = await asyncio.to_thread(in_front)
    if window is None:
        return None
    app = await request.services.apps.window_name(window.title, window.exe)
    return Meant(
        calls=(
            ("press_keys", {"app": app, "keys": "ctrl+f"}),
            ("type_text", {"app": app, "text": words}),
        )
    )


async def _in_a_sheet(request: RouteRequest) -> Call | None:
    """ "Sort by amount": a request for Excel while you look at it, or when you name the sheet."""
    found = sheet_call(polite_start(strip_wake_word(" ".join(request.text.split()))))
    if found is None or _for_another_server(request):
        return None
    call, says_so = found
    window = None if says_so else await asyncio.to_thread(in_front)
    in_excel = window is not None and window.exe.casefold().removesuffix(".exe") == "excel"
    return call if says_so or in_excel else None


def _filing(request: RouteRequest) -> Call | None:
    """Files to move, rename, or tidy up. "It" is the file of the last thing done, if that was
    one, and otherwise what is selected in File Explorer."""
    call = filing_call(polite_start(strip_wake_word(" ".join(request.text.split()))))
    if call is None or _for_another_server(request):
        return None
    tool, args = call
    thing = request.moment.thing()
    path = thing.calls["open"][1].get("path") if thing and "open" in thing.calls else None
    if path and tool == "move_files" and IT.match(args["files"][0]):
        return tool, {**args, "files": [path]}
    if path and tool == "rename_file" and IT.match(args["file"]):
        return tool, {**args, "file": path}
    return call


def _site_of(entry: AppEntry | None, spoken: str) -> str | None:
    """The address, when this is a site: no app is called that, or only one that a browser made
    of the site itself."""
    if entry is None:
        return site_address(spoken)
    return installed_site(entry.name) if entry.web_app else None


def _people(request: RouteRequest) -> dict[str, str]:
    """What the people in the contact book are called, and whom to ask for. A nickname that two
    of them share stays as it was said, so that the tool asks which one."""
    called: dict[str, set[str]] = {}
    for contact in request.services.contacts.all():
        for name in (contact.name, *contact.aliases):
            called.setdefault(name.casefold(), set()).add(contact.name)
    for heard, name in request.services.names.learned().items():
        if name.casefold() in called:  # "Cartique", which you said is Karthik
            called.setdefault(heard, {name})
    return {name: min(whose) if len(whose) == 1 else name for name, whose in called.items()}


async def _on_screen(request: RouteRequest, phrase: str) -> Call | None:
    """What is on the screen (core/hands_on.py): pages, WhatsApp, Claude, the window in front."""
    raw = polite_start(strip_wake_word(" ".join(request.text.split())))
    if _for_another_server(request):
        return None
    if await read_parts(request.services, raw) is not None:
        return "work_across_apps", {"task": raw}
    if (taught := await _taught(request, raw)) is not None:
        return taught
    if steps_in_app(raw):  # "in notepad, clear everything and write a list"
        return await _work_in_app(request, raw)
    names = _people(request)

    def known(who: str) -> str | None:
        return names.get(who.casefold().strip())

    window = await asyncio.to_thread(in_front)
    program = window.exe.casefold().removesuffix(".exe") if window is not None else ""
    in_whatsapp = program.startswith("whatsapp")
    page = window is not None and has_tabs(window)
    site = site_shown(window.title) if window is not None and page else None
    youtube = site == "youtube"
    call = (
        message_call(raw, names)
        or last_window_call(phrase)
        or private_window_call(phrase)
        or whatsapp_call(raw, known, in_front=in_whatsapp)
        or word_from(phrase, known)
        or claude_call(raw, in_front=program == "claude")
        or browse_call(raw)
        or tab_call(phrase, browser=page)
        or (player_call(phrase, raw) if youtube else None)
        or (play_call(raw, youtube=youtube) if search_call(raw) is None else None)
        or (search_here_call(raw, site) if page else None)
    )
    if call is not None:
        return call
    apps = request.services.apps
    step = step_in_window(raw, page=page)
    if step is not None:
        app = await _open_window(request, step.app, window)
        if app is not None:
            return step.tool, {"app": app, **step.args}
    elif (work := await _work_in_app(request, raw)) is not None:
        return work
    place = named_place(phrase)
    if place is not None:
        entry = await apps.named(place[1])
        exe = (apps.process_name(entry, entry.name) or "").casefold() if entry else ""
        if entry is not None:
            return front_call(place[0], entry.name, browser=exe in BROWSERS, program=exe)
        if not re.match(r"(?:click|tap)\b", phrase):
            return None  # no app: "click Save in Work address" names a button and its group
    if window is None:
        return None
    sends = program in SENDS_WITH_ENTER and sends_it(raw)
    browser = program in BROWSERS
    words = words_to_type(raw)
    here = front_call(phrase, program, browser=browser, program=program)
    if not sends and not words and here is None:
        return None  # not about this window, so it does not wait for the app list (ADR-141)
    app = await apps.window_name(window.title, window.exe)
    if words:
        return "type_text", {"app": app, "text": words}
    if sends:
        return "press_keys", {"app": app, "keys": "enter"}
    return front_call(phrase, app, browser=browser, program=program)


async def _work_in_a_window(request: RouteRequest) -> Call | None:
    """Something to do in a window that is open and named, in words no rule knows (ADR-156)."""
    said = polite_start(strip_wake_word(" ".join(request.text.split())))
    if not may_be_work(said) or _for_another_server(request):
        return None
    windows = await asyncio.to_thread(win.list_windows)
    name = request.services.apps.window_name
    shown = [
        names_of(await name(window.title, window.exe), window.exe, window.title)
        for window in windows
        if not window.title.startswith(CHAT_TITLE)
    ]
    found = work_in(said, shown)
    return ("operate_app", {"app": found[0], "task": found[1]}) if found else None


async def _taught(request: RouteRequest, said: str) -> Call | None:
    """ "Show me how to ... in Word", when Word is an app and not a place."""
    call = teach_call(plain(said))
    if call is None or call[1]["app"] == "front":
        return call
    app = str(call[1]["app"])
    entry = await request.services.apps.named(app)
    name = entry.name if entry else await _open_window(request, app, None)
    return (call[0], {**call[1], "app": name}) if name else None


async def _work_in_app(request: RouteRequest, said: str) -> Call | None:
    """Work in an app that is open and named first is for operate_app, which asks once."""
    found = task_in_app(said)
    app = await _open_window(request, found[0], None) if found else None
    return ("operate_app", {"app": app, "task": found[1]}) if found and app else None


async def _open_window(
    request: RouteRequest, spoken: str, front: win.WindowInfo | None
) -> str | None:
    """What to call the window that is meant: the one in front, or an app that is open. None when
    it is not: then the model opens it first."""
    apps = request.services.apps
    if not spoken:
        return await apps.window_name(front.title, front.exe) if front is not None else None
    windows = await asyncio.to_thread(win.list_windows)
    entry = await apps.named(spoken)
    program = (apps.process_name(entry, entry.name) or "") if entry else ""
    names = {name.casefold().removesuffix(".exe") for name in (spoken, program) if name}
    for window in windows:
        title = window.title.rpartition(" - ")[2].casefold().strip()
        if names & {window.exe.casefold().removesuffix(".exe"), title}:
            return entry.name if entry else await apps.window_name(window.title, window.exe)
    return None


def _for_another_server(request: RouteRequest) -> bool:
    """An MCP server is named or meant ("read my notes" with a notes server connected), so it is
    not clear whose notes, issues, or messages these are."""
    words = request.text.casefold()
    return any(tool.route is not None and tool.route.search(words) for tool in request.registry)


async def in_app(request: RouteRequest) -> tuple[str, str] | None:
    """A command of the app you are in or name, as its pack has it (ADR-202). It comes first: "mute
    me" is for the meeting while there is one, and "next slide" for the show."""
    hits = request.services.packs.meant(request.text)
    if not hits or _for_another_server(request):
        return None
    hit = await pick(hits)
    if hit is None or (hit.pack.name == "Gmail" and hit.does.anywhere and _mail_elsewhere(request)):
        return None
    return as_json(call_of(hit))


def _mail_elsewhere(request: RouteRequest) -> bool:
    """Your mail is known to be with somebody else than Google."""
    _, _, where = request.services.mail.address.rpartition("@")
    return _MAIL_PAGES.get(where.casefold(), _GMAIL) != _GMAIL


STAGES: dict[str, StageFn] = {
    "in_app": in_app,
    "exact_phrase": exact_phrase,
    "arithmetic": arithmetic,
    "follow_up": meant,
    "template": template,
}


# What a sentence means by itself, whatever was said before it.
ALONE = ("in_app", "exact_phrase", "arithmetic", "template")


class Reader:
    """Reads one request with the stages. A sentence that is cut in two is read several times, and
    its parts are read only once."""

    def __init__(self, request: RouteRequest, pipeline: Sequence[str], timeout_ms: int) -> None:
        self._request, self._timeout_ms = request, timeout_ms
        self._stages = [stage for stage in pipeline if stage != AGENT]
        self._known: dict[tuple[str, bool], Routed | None] = {}
        self._cut: dict[str, tuple[Routed | None, bool]] = {}
        self.timings: dict[str, int] = {}

    async def read(self, text: str, *, alone: bool = False) -> Routed | None:
        """What the first stage that knows this text makes of it."""
        key = (text, alone)
        if key not in self._known:
            self._known[key] = await self._read(text, alone=alone)
        return self._known[key]

    async def _read(self, text: str, *, alone: bool) -> Routed | None:
        request = replace(self._request, text=text)
        for stage in self._stages:
            if alone and stage not in ALONE:
                continue
            started = time.perf_counter()
            try:
                async with asyncio.timeout(self._timeout_ms / 1000):
                    found = await STAGES[stage](request)
            except TimeoutError:
                log.info("Router stage %s took longer than %d ms; skipped", stage, self._timeout_ms)
                found = None
            except Exception:
                log.exception("Router stage %s failed; skipped", stage)
                found = None
            took = int((time.perf_counter() - started) * 1000)
            self.timings[stage] = self.timings.get(stage, 0) + took
            if isinstance(found, Meant):
                if all(self._has(name) for name, _ in found.calls):
                    name, arguments = as_json(found.calls[0]) if found.calls else ("", "{}")
                    return Routed(stage, name, arguments, found)
            elif found is not None and self._has(found[0]):
                return Routed(stage, *found)
        return None

    def _has(self, tool: str) -> bool:
        return self._request.registry.get(tool) is not None

    async def whole(self, text: str) -> tuple[Routed | None, bool]:
        """What this text asks for, whether that is one thing or two, and whether the model should
        read it although a rule would take it."""
        first, doubtful = await self.cut(text)
        return first or (None if doubtful else await self.read(text)), doubtful

    async def cut(self, text: str) -> tuple[Routed | None, bool]:
        """(the first of two requests in this sentence, with the second to follow, or None; whether
        a rule would take both for one, so that the model should read it)."""
        if text not in self._cut:
            self._cut[text] = await self._cut_in_two(text)
        return self._cut[text]

    async def _cut_in_two(self, text: str) -> tuple[Routed | None, bool]:
        whole = await self.read(text)
        if whole is not None and whole.name in WHOLE:
            return None, False
        doubtful = False
        for cut in cuts(text):
            taken = whole is not None and swallowed(cut, _arguments(whole))
            if whole is not None and not taken:
                continue  # the rule knows what this "and" is for
            second = await self._is_command(cut.right)
            first = await self.read(cut.left)
            several = len(cut.right.split()) > 1
            if first is None or not _only_calls(first):
                doubtful = doubtful or (taken and second and several and asks(cut.right))
                continue
            if first.name in NOT_FIRST or goes_on(first.name, cut.right):
                continue
            if first.name in ("click", "drag") and not second and task_in_app(text):
                continue  # "in Practice, go to the Notes tab and write ...": one task in there
            rest = cut.right
            if first.name == "set_reminder" and not cut.strong:
                # "Remind me at 6 to call Mom and book tickets" is one. "... to call Mom at 6 and
                # open Notepad" may be for 6 or for now.
                rest = await self._same_again(cut.left, rest, first) or ""
                unclear = second or (asks(cut.right) and ends_in_its_time(cut.left))
                doubtful = doubtful or (not rest and unclear)
            elif not ends_open(cut.left, first.name, _arguments(first)):
                if not second and not asks(rest):
                    rest = await self._same_again(cut.left, rest, first) or ""
            elif first.name in CONTENT:
                rest = rest if cut.strong and second and several else ""
            elif not second or not (cut.strong or asks(rest)):
                doubtful = doubtful or (several and not cut.comma and (second or asks(rest)))
                rest = ""
            if rest and not (first.name in ON_SCREEN and not second):
                meant = first.meant or Meant(calls=((first.name, _arguments(first)),))
                meant = replace(meant, half=cut.left, rest=rest, whole=False, always=second)
                return replace(first, meant=meant), False
        return None, doubtful

    async def _is_command(self, text: str) -> bool:
        """Whether rules know this without knowing what came before it."""
        found = await self.read(text, alone=True)
        if found is not None:
            return _only_calls(found) and (found.name not in ON_SCREEN or asks(text))
        return (await self.cut(text))[0] is not None

    async def _same_again(self, left: str, right: str, first: Routed) -> str | None:
        """ "Open Notepad and Calculator": the second half with the verb of the first."""
        args = _arguments(first)
        about = args.get("message") if first.name == "set_reminder" else None
        if about and reminds(left):  # "remind me to call Mom at 6 and at 8"
            again = f" every {args['every']}" if args.get("every") else ""
            time = right.removeprefix("again ")
            for when in (time, f"at {time}"):
                later = f"remind me to {about}{again} {when}"
                found = (await self.cut(later))[0] or await self.read(later, alone=True)
                if found is not None and _arguments(found).get("message") == about:
                    return later
        for text in same_again(left, right):
            found = await self.read(text, alone=True) or (await self.cut(text))[0]
            if found is not None and alike(first.name, found.name) and _only_calls(found):
                return text
        return None


def _only_calls(found: Routed) -> bool:
    """Whether it is something to do at once, and no question or work for the model."""
    meant = found.meant
    return meant is None or bool(meant.calls and not meant.question and not meant.request)


def _arguments(found: Routed) -> dict[str, Any]:
    args = json.loads(found.arguments or "{}")
    return args if isinstance(args, dict) else {}


async def _your_steps(reader: Reader, request: RouteRequest) -> Routed | None:
    """ "Work time", when you told Jarvis that it means "open Notepad and play some music": the
    first of these steps, with the others to follow."""
    told = request.services.memory.standing()
    mine = told.phrase(polite_start(strip_wake_word(" ".join(request.text.split()))))
    if mine is None:
        return None
    first, _ = await reader.cut(told.in_your_words(mine))
    if first is None or first.meant is None:
        return None
    return replace(first, meant=replace(first.meant, always=True))


async def route(
    request: RouteRequest,
    pipeline: Sequence[str],
    timeout_ms: int,
    *,
    certain: bool = False,
    second: bool = False,
) -> tuple[Routed | None, dict[str, int]]:
    """The first stage that handles the request, and how long each stage took (ms).

    A sentence is read as it was said, and when no rule knows it, without what people put around
    a command. One that is two commands is cut between them (ADR-192). `certain`: only as it was
    said, to tell whether it is a command at all. `second`: the second half of a request, where
    words of your own do not start steps again, so that two of them cannot call each other."""
    reader = Reader(request, pipeline, timeout_ms)
    if "follow_up" in pipeline and not second:
        yours = await _your_steps(reader, request)
        if yours is not None:
            return yours, reader.timings
    ways = [steady(request.text)] if certain else readings(request.text)
    found = None
    for text in ways:
        found, doubtful = await reader.whole(text)
        if found is not None or doubtful:
            break
    one = found is not None and not (found.meant and found.meant.rest)
    if found is not None and one and found.name not in AS_SAID and text != ways[-1]:
        # "Double click the report now": the "now" is no part of its name.
        bare, _ = await reader.whole(ways[-1])
        if bare is not None and (bare.name == found.name or found.name in ON_SCREEN):
            found = bare
    return found, reader.timings
