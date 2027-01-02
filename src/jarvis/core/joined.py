"""Two requests in one sentence: "open Notepad and play lofi beats on YouTube" (ADR-192).

A rule knows one command. With a second one behind "and", either no rule fitted and the model did
both, one slow step after the other, or the first command swallowed the second: a folder called
"Trips and open notepad". Here the sentence is cut where both sides are requests by themselves.

Only the first is decided at once. The second is read when the first is done, because by then
another window may be in front of you, and it goes the way of every request: a rule, or else the
model, which sees what was done.

Your own words stay whole. A message, a note, or a question for Claude may hold any "and", so there
only "and then" counts, and only before something that is a command for certain.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from jarvis.core.small_talk import says_nothing
from jarvis.voice.phrases import normalize

MAX_CUTS = 6  # a sentence with more of them is a story

_JOINT = re.compile(
    r"(?P<strong>(?:[.!;]\s+|,?\s+)(?:and\s+)?(?:after that|then|also|afterwards|finally)[\s,]+|"
    r"[.!;]\s+(?:and\s+)?)|(?P<weak>,?\s+(?:and|plus)\s+)|(?P<comma>,\s+)",
    re.I,
)
# How a request starts: what is to be done, or a question.
_ASKS = re.compile(
    r"^(?:(?:please|also|just|then|now)\s+)*(?:"
    r"open|close|quit|exit|launch|start|stop|run|play|pause|resume|skip|next|previous|mute|unmute|"
    r"turn|switch|set|make|put|move|bring|minimi[sz]e|maximi[sz]e|snap|lock|restart|shut|"
    r"send|message|text|tell|ask|call|ring|e-?mail|reply|answer|write|type|draft|note|take|"
    r"remind|schedule|add|create|book|cancel|delete|remove|rename|copy|paste|cut|save|undo|redo|"
    r"select|click|tap|press|scroll|go|search|google|look|find|check|show|read|translate|"
    r"remember|forget|focus|zoom|connect|disconnect|enable|disable|increase|decrease|raise|lower|"
    r"dim|sort|highlight|give|tell|help|let|bold|italici[sz]e|underline|cent(?:er|re)|align|format|"
    r"insert|archive|navigate|"
    r"summari[sz]e|explain|convert|calculate|download|upload|print|share|"
    r"what|what's|whats|when|when's|where|where's|who|who's|why|how|how's|which|is|are|do|does|did"
    r")\b",
    re.I,
)
_NAMES_IT = re.compile(r"^(?:call|name|label|title|mark) (?:it|that|this|them)\b", re.I)
_MAKES_IT = re.compile(r"^(?:make|set|put|repeat) (?:it|that)\b", re.I)
_REMIND = re.compile(r"^(?:.*?\b)?remind me (?:to|that|about)\b", re.I)
_REMIND_THEN = re.compile(r"^(?:.*?\b)?remind me\b", re.I)  # "remind me at 6 to call Mom"
_WAKE_ME = re.compile(r"^(?:wake|get) me up\b", re.I)
_ONE_MORE = re.compile(r"^(?:another(?: one)?|one more|a second one|one) ", re.I)

# Nothing of yours ends these, so what follows "and" is another request.
CLOSED = frozenset(
    {
        "open_app", "close_app", "focus_app", "open_url", "open_settings", "open_notes",
        "arrange_window", "browser_tab", "set_volume", "set_brightness", "set_theme",
        "set_wireless", "set_microphone", "set_timer", "media_control", "video_control",
        "screenshot", "lock_screen", "power", "keep_awake", "pc_status", "tell_time", "weather",
        "calculate", "calculator_show", "convert_currency", "crypto_price", "market_data",
        "convert_units", "empty_recycle_bin",
        "calendar_events", "read_mail", "read_notes", "read_notifications", "now_playing",
        "briefing", "ai_news", "scroll", "press_keys", "focus_start", "focus_end", "focus_status",
        "start_mode", "end_mode", "start_notes", "stop_notes", "take_photo", "show_lyrics",
        "hands_free", "undo_files", "undo_sheet", "sort_files", "ring_phone", "list_reminders",
        "cancel_reminder", "claude_app", "clipboard_restore", "hang_up",
    }
)  # fmt: skip
# These end in words that may hold anything.
CONTENT = frozenset(
    {
        "take_note", "send_whatsapp", "whatsapp_reply", "write_email", "send_email", "type_text",
        "set_reminder", "add_event", "claude_new", "claude_chat", "claude_ask",
        "reply_email", "rewrite_selection", "improve_prompt", "ask_user",
    }
)  # fmt: skip
# A search may well end in "now" or "thank you", and a band is called Duran Duran.
AS_SAID = CONTENT | {
    "search_here", "search_site", "web_search", "play_youtube", "call_contact", "calculate",
    "remember",
}  # fmt: skip
# What you tell Jarvis for later, and a task for several apps, are understood as a whole.
WHOLE = frozenset({"remember", "forget", "work_across_apps"})
# The model answers from what these read, and it has to see your question for that.
NOT_FIRST = WHOLE | {
    "read_window_text", "read_file", "fetch_page", "read_email", "get_selected_file",
    "read_screen", "web_search", "schedule_app",
}  # fmt: skip
# What these say is the answer to a question, so it is said also when the model ends the turn.
ANSWERS = frozenset(
    {
        "tell_time", "weather", "calculate", "calculator_show", "convert_currency", "crypto_price",
        "convert_units", "market_data", "calendar_events", "read_mail", "read_notes",
        "read_notifications",
        "now_playing", "pc_status", "focus_status", "list_reminders", "list_memories", "ai_news",
        "briefing", "sheet_total", "linked_phones", "list_tasks", "recall",
    }
)  # fmt: skip
# These are about the window in front, whichever that is by then.
ON_SCREEN = frozenset({"operate_app", "set_control", "app_command"})
_STAYS_OPEN = {"set_timer", "set_reminder", "add_event", "make_folder"}  # "... and call it Pasta"
# An app, a site, and a time are no words of yours: nothing that follows belongs to them.
_NAMED = frozenset({"app", "browser", "site", "start", "end", "at", "when", "day"})


@dataclass(frozen=True)
class Cut:
    """A place where one request may end and the next begin."""

    left: str
    right: str
    seam: str  # the word before, "and", and the word after, as they would stand in a swallowed text
    strong: bool = False  # "and then", or the end of a sentence
    comma: bool = False


def cuts(text: str) -> Iterator[Cut]:
    for count, match in enumerate(_JOINT.finditer(text)):
        left, right = text[: match.start()].strip(" ,"), text[match.end() :].strip(" ,")
        if count >= MAX_CUTS or not left or not right or says_nothing(left):
            continue
        words = (left.split()[-1], match.group(), right.split()[0])
        yield Cut(
            left,
            right,
            normalize(" ".join(words)),
            match["strong"] is not None,
            match["comma"] is not None,
        )


def asks(text: str) -> bool:
    """Whether this starts like a request of its own."""
    return _ASKS.match(text) is not None and _NAMES_IT.match(text) is None


def goes_on(tool: str, right: str) -> bool:
    """ "Set a timer for ten minutes and call it pasta": that says more about the first."""
    return _NAMES_IT.match(right) is not None or (
        tool in _STAYS_OPEN and _MAKES_IT.match(right) is not None
    )


def reminds(text: str) -> bool:
    return _REMIND_THEN.match(text) is not None


def ends_in_its_time(reminder: str) -> bool:
    """ "Remind me to call Mom at 6", and not "remind me at 6 to call Mom"."""
    return _REMIND.match(reminder) is not None


def _texts(args: dict[str, Any]) -> Iterator[str]:
    for value in args.values():
        for one in value if isinstance(value, list) else [value]:
            if isinstance(one, str):
                yield normalize(one)


def swallowed(cut: Cut, args: dict[str, Any]) -> bool:
    """Whether "and" went into a name, a search, or a text. When it did not, the rule knows what
    it stands for: "go to YouTube and search for lofi". A text that ends in "and" lost its rest to
    another part: "call Mom at 6 and", for tomorrow at 9."""
    return any(cut.seam in text or text.endswith(" and") for text in _texts(args))


def ends_open(left: str, tool: str, args: dict[str, Any]) -> bool:
    """Whether the first half ends in your own words, so that the rest may belong to them: "search
    for salt" and not "search for salt on YouTube"."""
    if tool in CLOSED or (tool == "open_file" and args.get("path") in _FOLDERS):
        return False
    said = normalize(left)
    yours = {name: value for name, value in args.items() if name not in _NAMED}
    return any(text and said.endswith(text) for text in _texts(yours))


_FOLDERS = ("downloads", "documents", "desktop", "pictures", "photos", "music", "videos")
# What one verb can stand for twice: "turn up the volume and the brightness".
_ALIKE = (
    {"open_app", "open_url", "open_settings", "open_file", "open_notes"},
    {"set_volume", "set_brightness", "set_wireless", "set_microphone", "set_theme"},
    {"tell_time", "weather", "calendar_events", "pc_status", "now_playing", "calculate"},
    {"crypto_price", "market_data"},
)


def alike(one: str, other: str) -> bool:
    return one == other or any(one in group and other in group for group in _ALIKE)


def same_again(left: str, right: str) -> Iterator[str]:
    """ "Open Notepad and Calculator", "the weather in Berlin and Paris", "remind me to call Mom at
    6 and call Dad at 7": what was said before the first counts for both."""
    remind = _REMIND.match(left)
    if remind is not None:
        yield f"{remind.group()} {re.sub(r'^(?:to|that|about) ', '', right, flags=re.I)}"
        return
    later = _REMIND_THEN.match(left)
    if later is not None:  # "... and at 7 to call Dad"; anything else is about the first
        yield f"{later.group()} {right}"
        return
    begin = left.split()
    bare = re.sub(r"^(?:the|my) ", "", right, flags=re.I)
    sizes = (3,) if _WAKE_ME.match(left) else (1, 2)
    found = [f"{' '.join(begin[:size])} {words}" for size in sizes for words in (bare, right)]
    found.append(f"{' '.join(begin[:-1])} {bare}")
    if len(begin) > 2 and right.casefold().startswith(f"{begin[-2].casefold()} "):
        found.append(f"{' '.join(begin[:-2])} {right}")  # "the time in London and in New York"
    before, to, _ = left.rpartition(" for ")
    if to:  # "set a timer for 5 minutes and 10 minutes"
        found.append(f"{before}{to}{bare}")
    if _ONE_MORE.match(right):  # "set a timer for 5 minutes and one for 10 minutes"
        found.append(f"{' '.join(begin[:3])} {_ONE_MORE.sub('', right)}")
    yield from dict.fromkeys(found if len(begin) > 1 else found[:2])
