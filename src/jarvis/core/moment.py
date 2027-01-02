"""The note of the moment: what Jarvis did last, the last list it showed you, and the task you
stopped (ADR-147).

"The second one", "again", and "no, the other one" mean nothing without what came before. An 8B
model had to work that out from the conversation, and guessed. This is kept in code instead, so
that core/follow_up.py can look it up before any model is asked.

It lives in memory only, holds one conversation's last few minutes, and is never written down,
logged, or sent anywhere: names of files, chats, and emails stand in it.
"""

from __future__ import annotations

import json
import time
from collections import deque
from collections.abc import Callable, Iterable, Mapping
from copy import copy
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from jarvis.core.executor import CallOutcome
    from jarvis.llm.types import ToolCall

Call = tuple[str, dict[str, Any]]

FRESH_S = 300.0  # "the second one" five minutes later is about something else
STOPPED_S = 1800.0  # "continue" is said after a phone call too
KEPT = 8
# They change nothing and list nothing, so "again" and "no, ..." are about what came before them.
_NOT_DONE = {"ask_user", "speak"}
_REFUSED = {"denied", "timeout", "blocked", "duplicate", "cancelled"}


@dataclass(frozen=True)
class Done:
    """One thing Jarvis did, or tried to do."""

    said: str
    tool: str
    args: dict[str, Any]
    data: Any = None
    error: str | None = None
    at: float = 0.0
    turn: int = 0

    @property
    def call(self) -> Call:
        return self.tool, self.args

    def get(self, name: str) -> str:
        """An argument, or else a value of the result, as text."""
        value = self.args.get(name)
        if value is None and isinstance(self.data, dict):
            value = self.data.get(name)
        return "" if value is None else str(value)


@dataclass(frozen=True)
class Item:
    """One thing in a list, and what can be done with it. The first is what "the second one" does
    when you do not say more."""

    name: str
    calls: Mapping[str, Call]

    @property
    def first(self) -> str:
        return next(iter(self.calls))


@dataclass(frozen=True)
class Stopped:
    """A request that was stopped before it was over, and the step it was at. `more`: the model was
    working on it, so other steps may have been left to do."""

    said: str
    call: Call | None = None
    more: bool = False
    at: float = 0.0


class Moment:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._done: deque[Done] = deque(maxlen=KEPT)
        self._stopped: Stopped | None = None
        self._turn = 0
        self._talked_at = float("-inf")
        self._latest = float("-inf")
        self.answer = ""  # the last thing Jarvis said, for "say that again"

    def copy(self) -> Moment:
        """The same past, and from here on its own future."""
        other = copy(self)
        other._done = self._done.copy()
        return other

    def _stamp(self) -> float:
        """The time, and always later than the one before: Windows' clock moves every 16 ms, and
        what came last must not be a tie."""
        self._latest = max(self._clock(), self._latest + 1e-6)
        return self._latest

    def over(
        self, said: str, outcomes: Iterable[CallOutcome], *, by_rule: bool, goes_on: bool = False
    ) -> None:
        """A turn is over. What you refused was not done, and what failed counts only when nothing
        worked: the model often gets a call right the second time. Of a rule's calls the last is
        what you asked for ("no, ten minutes" cancels one timer and sets another).

        `goes_on`: this is a later part of the request that came before it, in one sentence."""
        did = [
            outcome
            for outcome in outcomes
            if outcome.decision not in _REFUSED and outcome.call.name not in _NOT_DONE
        ]
        kept = [outcome for outcome in did if outcome.result.ok] or did[-1:]
        self._turn += not goes_on
        if not did:
            self._talked_at = self._stamp()
        for outcome in kept[-1:] if by_rule else kept:
            result = outcome.result
            self.add(
                said,
                outcome.call.name,
                arguments(outcome.call),
                result.data if result.ok else None,
                None if result.ok else result.error or "It did not work.",
            )

    def add(
        self, said: str, tool: str, args: dict[str, Any], data: Any = None, error: str | None = None
    ) -> None:
        self._done.append(Done(said, tool, args, data, error, self._stamp(), self._turn))

    def stop(self, said: str, call: Call | None, *, more: bool) -> None:
        self._stopped = Stopped(said, call, more, self._stamp())

    def clear(self) -> None:
        self._done.clear()
        self._stopped = None
        self._talked_at = float("-inf")
        self.answer = ""

    def go_on(self) -> None:
        """The stopped request was taken up again, so "continue" is not about it any more."""
        self._stopped = None

    @property
    def talked(self) -> bool:
        """The last answer was only words: a joke, an explanation, "which container?". What you say
        next is about that, and the model knows what it said."""
        latest = max(
            self._done[-1].at if self._done else float("-inf"),
            self._stopped.at if self._stopped else float("-inf"),
        )
        return self._talked_at > latest

    @property
    def age_s(self) -> float:
        """How long ago something was last done or stopped."""
        ends = [self._done[-1].at] if self._done else []
        ends += [self._stopped.at] if self._stopped else []
        return self._clock() - max(ends) if ends else float("inf")

    @property
    def last(self) -> Done | None:
        """What "again" and "it" are about."""
        done = self._done[-1] if self._done else None
        return done if done is not None and self._clock() - done.at <= FRESH_S else None

    @property
    def stopped(self) -> Stopped | None:
        """The request that was stopped, when nothing else has been done since."""
        stopped = self._stopped
        if stopped is None or self._clock() - stopped.at > STOPPED_S:
            return None
        return stopped if not self._done or self._done[-1].at <= stopped.at else None

    @property
    def subject(self) -> Done | None:
        """What "no, ..." corrects: the step that was stopped, or else what was done last."""
        stopped = self.stopped
        if stopped is not None and stopped.call is not None:
            return Done(stopped.said, *stopped.call, at=stopped.at)
        return None if stopped is not None else self.last

    def together(self, done: Done) -> int:
        """How many things that one request took."""
        return len(self.request(done))

    def request(self, done: Done) -> list[Done]:
        """All of what that one request did, in order."""
        return [d for d in self._done if d.turn == done.turn]

    def choices(self) -> list[Item]:
        """The last list that was shown or read out, when nothing but choosing from it followed."""
        found = self._list()
        return found[0] if found else []

    def picked(self) -> int | None:
        """Which one of that list was taken last."""
        found = self._list()
        return found[1] if found else None

    def _list(self) -> tuple[list[Item], int | None] | None:
        later: list[Call] = []
        for done in reversed(self._done):
            if self._clock() - done.at > FRESH_S:
                return None
            items = things(done)
            if not items:
                later.append(done.call)
                continue
            places = [
                next((n for n, item in enumerate(items) if call in item.calls.values()), None)
                for call in later
            ]
            if any(place is None for place in places):
                return None  # you have gone on to something else
            return items, places[0] if places else None
        return None

    def thing(self) -> Item | None:
        """What "it" is: the app, page, file, chat, or timer of the last thing done."""
        last = self.last
        if last is None:
            return None
        items = things(last)
        return items[0] if len(items) == 1 else None if items else _thing(last)

    def person(self) -> str | None:
        """Who "him", "her", and "them" are: the last person something was done with."""
        for done in reversed(self._done):
            if self._clock() - done.at > FRESH_S:
                return None
            for name in ("contact", "chat", "person", "sender"):
                who = done.get(name)
                if who and who not in ("this", "here"):
                    return who
        return None


def arguments(call: ToolCall) -> dict[str, Any]:
    try:
        args = json.loads(call.arguments or "{}")
    except json.JSONDecodeError:
        return {}
    return args if isinstance(args, dict) else {}


# Lists


def _file(path: str, name: str = "") -> Item:
    return Item(
        name or path.replace("/", "\\").rpartition("\\")[2],
        {
            "open": ("open_file", {"path": path}),
            "read": ("read_file", {"path": path}),
            "send": ("send_to_phone", {"item": path}),
        },
    )


def _email(mail: Mapping[str, Any]) -> Item:
    read: Call = ("read_email", {"message": str(mail.get("number"))})
    return Item(f"{mail.get('from', '')} {mail.get('subject', '')}", {"read": read, "open": read})


def _chat(name: str) -> Item:
    chat = {"chat": name}
    return Item(name, {"open": ("whatsapp_open", chat), "read": ("whatsapp_read", chat)})


def _chats(data: Mapping[str, Any]) -> list[Item]:
    """In the order they were read out: those with something new, then the rest."""
    unread = [str(chat["chat"]) for chat in data.get("unread", [])]
    rest = [str(name) for name in data.get("chats", []) if name not in unread]
    return [_chat(name) for name in (*unread, *rest)]


def _page(hit: Mapping[str, Any]) -> Item:
    address = {"url": str(hit["url"])}
    return Item(str(hit["title"]), {"open": ("open_url", address), "read": ("fetch_page", address)})


def _copied(entry: Mapping[str, Any]) -> Item:
    put: Call = ("clipboard_restore", {"position": entry["position"]})
    return Item(str(entry["text"]), {"copy": put, "open": put})


def _reminder(entry: Mapping[str, Any]) -> Item:
    return Item(str(entry["message"]), {"cancel": ("cancel_reminder", {"which": entry["message"]})})


def _session(project: str, title: str) -> Item:
    return Item(title, {"open": ("claude_open", {"project": project, "session": title})})


_LISTS: dict[str, Callable[[Any], list[Item]]] = {
    "find_file": lambda data: [_file(str(hit["path"]), str(hit["name"])) for hit in data],
    "web_search": lambda data: [_page(hit) for hit in data],
    "read_mail": lambda data: [_email(mail) for mail in data["emails"]],
    "whatsapp_read": lambda data: _chats(data) if "chats" in data else [],
    "clipboard_history": lambda data: [_copied(entry) for entry in data],
    "list_reminders": lambda data: [_reminder(entry) for entry in data],
    "claude_sessions": lambda data: [_session(data["project"], t) for t in data["sessions"]],
}


def things(done: Done) -> list[Item]:
    """What a tool listed, so that one of them can be chosen."""
    read = _LISTS.get(done.tool)
    if read is None or not done.data:
        return []
    try:
        return read(done.data)
    except (KeyError, TypeError):
        return []


# "It"

_APP_ARG = {
    "open_app": "name", "focus_app": "name", "close_app": "name", "arrange_window": "app",
    "type_text": "app", "click": "app", "press_keys": "app", "scroll": "app",
    "read_window_text": "app", "operate_app": "app",
}  # fmt: skip
_ON_A_PAGE = {"open_url", "search_site", "search_here", "play_youtube", "video_control"}
PLACES = {
    "minimize": "minimize", "maximize": "maximize", "restore": "restore", "left": "left",
    "right": "right", "top": "top", "bottom": "bottom", "other screen": "next_screen",
}  # fmt: skip


def app_calls(app: str) -> dict[str, Call]:
    """What can be done with an app by saying "it"."""
    return {
        "open": ("open_app", {"name": app}),
        "switch": ("focus_app", {"name": app}),
        "close": ("close_app", {"name": app}),
        "read": ("read_window_text", {"app": app}),
        **{word: ("arrange_window", {"app": app, "place": p}) for word, p in PLACES.items()},
    }


def _thing(done: Done) -> Item | None:
    tool = done.tool
    if done.error is not None:
        return None
    if tool in _APP_ARG:
        app = done.get(_APP_ARG[tool])
        return Item(app, app_calls(app)) if app and app.casefold() != "everything" else None
    if tool in ("open_file", "read_file", "vscode_open", "get_selected_file"):
        path = next((p for key in ("opened", "path") if (p := _value(done.data, key))), "")
        return _file(path) if path else None
    if tool in ("move_files", "rename_file") and isinstance(done.data, dict):
        moved = done.data.get("moved") or []
        return _file(str(moved[0]["to"])) if len(moved) == 1 else None
    if tool == "make_folder" and _value(done.data, "path"):
        return _file(_value(done.data, "path"))
    if tool in _ON_A_PAGE or (tool == "browser_tab" and done.get("action") != "close"):
        browser = {"browser": done.args["browser"]} if done.args.get("browser") else {}
        calls: dict[str, Call] = {"close": ("browser_tab", {"action": "close", **browser})}
        if done.args.get("url"):
            calls = {"open": done.call, "read": ("fetch_page", {"url": done.args["url"]}), **calls}
        return Item("the page", calls)
    if tool in ("set_timer", "set_reminder", "schedule_app") and _value(done.data, "id"):
        which = {"which": f"id:{_value(done.data, 'id')}"}
        return Item("the reminder", {"cancel": ("cancel_reminder", which)})
    if tool in ("whatsapp_open", "whatsapp_read") and done.get("chat"):
        return _chat(done.get("chat"))
    if tool == "write_email":
        return Item("the email", {"send off": ("send_email", {"to": _value(done.data, "to")})})
    if tool in ("add_event", "move_event"):
        return Item("the event", {"save": ("save_event", {})})
    if tool == "read_email" and done.get("message"):
        return Item("the email", {"read": done.call, "open": done.call})
    return None


def _value(data: Any, key: str) -> str:
    value = data.get(key) if isinstance(data, dict) else None
    return "" if value is None else str(value)
