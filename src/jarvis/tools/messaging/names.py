"""The names around you, and who you mean when you say one (ADR-169, ADR-170).

Speech recognition spells a name it was told about and guesses the others: "Karthik" came back as
"Cartique". So Jarvis keeps the names it sees: your contacts, and the chats WhatsApp shows. They
stay in the database on this PC, and only Whisper and the matching here ever read them.

A name that is not one of them, but near, is listened for a second time with only the nearest in
mind. A list has a danger of its own: Whisper then hears a name that nobody said. So what it heard
first has to sound like the name as well. When it does not, the tool asks "Did you mean Karthik?",
and your answer is remembered: the same mishearing is Karthik from then on.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from typing import TYPE_CHECKING

from jarvis.core.sounds import alike, latin, ranked, same_start, sound
from jarvis.platform import uia, whatsapp_ui
from jarvis.platform import windows as win
from jarvis.platform.com import run_com
from jarvis.platform.whatsapp_ui import Chat
from jarvis.storage.db import Database
from jarvis.tools.base import ToolContext, ToolError
from jarvis.tools.messaging.contacts import ContactBook, key
from jarvis.voice.phrases import NOBODY, parse_yes

if TYPE_CHECKING:
    from jarvis.services import Services

log = logging.getLogger(__name__)

LIKELY = 15  # names Whisper expects in any command; more would crowd out the command words
NEAREST = 20  # names it listens for the second time
MAX_NAMES = 2000  # kept; the ones not seen for longest go first
SURE = 85.0  # what was heard first sounds this much like the name: no question
SHORT = 6  # with fewer sounds one more or less is somebody else: "mon" is not Mohan
HEARD = 80.0  # and what was heard second is this name
ROUGHLY = 70.0  # a name from the hint was really said, and not only repeated
MAYBE = 55.0  # worth asking about
GAP = 5.0  # a second name this near makes it unclear
ASK_TIMEOUT_S = 60
_COUNT = re.compile(r"\s*\(\d+ [^)]*\)$")  # "Ravi (3 messages)"

_WORD = r"[^\W\d_][\w'\u2019.-]*"
_LEAD = r"(?:^\s*|[,.!?]\s*|\b(?:please|jarvis|you|and|then|to)\s+)"
_ON_IT = r"(?:on|in) (?:my )?whats ?app"
_ENDS = rf"(?=\s+(?:and|that|saying|about|for|at|to|{_ON_IT})\b|\s*[,.!?:]|\s*$)"
_WHO = rf"(?P<who>{_WORD}(?: {_WORD}){{0,3}}?)"
# A person comes here, and the sentence says where the name ends.
_CLOSED = (
    re.compile(
        rf"\b(?:chats?|conversation|messages?|texts?|e-?mails?|mails?|calls?|meeting|reply|hi|hello)"
        rf" (?:with|from|of|to|by) {_WHO}{_ENDS}",
        re.I,
    ),
    re.compile(
        rf"{_LEAD}(?:open|show|read|check|go to|switch to|bring up|pull up)(?: up| me| out)?"
        rf"(?: the| my)? {_WHO}(?:['\u2019]s|s['\u2019])? (?:chat|conversation|messages?)\b",
        re.I,
    ),
    re.compile(rf"{_LEAD}(?:open|show|go to|find|read|check)(?: up| me)? {_WHO} {_ON_IT}\b", re.I),
    re.compile(rf"\b(?:did|has|does) {_WHO} (?:say|said|send|sent|write|message|reply)\b", re.I),
    re.compile(  # "no, I meant Karthik"
        rf"^\s*no\b[, ]+(?:not \S+[, ]+)?(?:i (?:meant?|said) )?(?:to )?{_WHO}\s*[.!]?$", re.I
    ),
)
# A person comes first here, and what follows may be the message: "tell Ravi I'm late".
_OPEN = re.compile(
    rf"{_LEAD}(?:message|text|msg|whats ?app|ping|tell|ask|call|phone|ring|dial|video call|e-?mail|"
    rf"write to|reply to|send) (?P<who>{_WORD}(?: {_WORD}){{0,2}})",
    re.I,
)
_NO_NAME = re.compile(
    r"^(?:me|him|her|them|it|this|that|these|those|us|you|everyone|everybody|somebody|someone|"
    r"anyone|jarvis|claude|chatgpt|siri|whats ?app|the|a|an|my|new|last|latest|unread|all|any)\b|"
    r"\b(?:chat|conversation)$",
    re.I,
)


def _spans(text: str) -> list[tuple[int, int]]:
    """Where a person may be named in a sentence, the likeliest first."""
    found: list[tuple[int, int]] = []
    for shape in _CLOSED:
        for match in shape.finditer(text):
            who = re.sub(r"['\u2019]s?$", "", match["who"])
            found.append((match.start("who"), match.start("who") + len(who)))
    for match in _OPEN.finditer(text):
        words = list(re.finditer(r"\S+", match["who"]))
        start = match.start("who")
        found += [(start, start + word.end()) for word in words]
    # Whisper ends a sentence with a full stop, and that is no part of the name.
    trimmed = [(a, a + len(text[a:b].rstrip(".-'\u2019"))) for a, b in found]
    fine = [(a, b) for a, b in trimmed if not _NO_NAME.search(text[a:b])]
    return list(dict.fromkeys(fine))


def worth_keeping(name: str) -> bool:
    """A name, and not a number that is not in your phone."""
    letters = sum(ch.isalpha() for ch in name)
    return letters >= 2 and len(name) <= 60 and sum(ch.isdigit() for ch in name) < 5


def _is_name(heard: str, name: str) -> bool:
    """Near enough to use the name without asking."""
    if alike(heard, name) < SURE or not same_start(heard, name):
        return False
    said, called = sound(heard), sound(name)
    if " " not in heard.strip():
        called = sound(latin(name).split()[0])
    return said == called or min(len(said), len(called)) >= SHORT


class NameBook:
    """The names Jarvis has seen, and the mishearings it was told about."""

    def __init__(self, db: Database, contacts: ContactBook, *, keep: bool = True) -> None:
        self._db = db
        self._contacts = contacts
        self.keeps = keep  # [contacts] learn_names: off keeps to your contact book
        self._guesses: dict[str, str] = {}  # what was heard to what the second listen made of it
        self._heard_as: dict[str, str] = {}  # a name that was put in, to what was heard for it
        self._expected: tuple[str, ...] = ()  # names in a question that waits for an answer

    # What is known

    def all(self) -> list[str]:
        """Every name, the ones you use and see most lately first."""
        rows = self._db.execute(
            "SELECT name FROM known_names ORDER BY used_at DESC, seen_at DESC, name_key"
        )
        names = {key(latin(row["name"])): row["name"] for row in rows}
        for contact in self._contacts.all():
            names.setdefault(key(latin(contact.name)), contact.name)
        return list(names.values())

    def saw(self, names: Iterable[str]) -> None:
        """Names that an app on this PC shows you, the latest first, as WhatsApp lists them."""
        if not self.keeps:
            return
        now = time.time()
        clean = dict.fromkeys(" ".join(name.split()) for name in names)
        rows = [
            (key(latin(name)), name, now - place / 1000)
            for place, name in enumerate(clean)
            if worth_keeping(name)
        ]
        with self._db.transaction() as conn:
            conn.executemany(
                "INSERT INTO known_names (name_key, name, seen_at) VALUES (?, ?, ?) "
                "ON CONFLICT (name_key) DO UPDATE SET name = excluded.name, "
                "seen_at = excluded.seen_at",
                [row for row in rows if row[0]],
            )
            conn.execute(
                "DELETE FROM known_names WHERE name_key NOT IN (SELECT name_key FROM known_names "
                "ORDER BY MAX(used_at, seen_at) DESC LIMIT ?)",
                (MAX_NAMES,),
            )

    def used(self, name: str) -> None:
        """You had something to do with them, so they are likely to be named again."""
        if not self.keeps or not worth_keeping(name):
            return
        self._db.execute(
            "INSERT INTO known_names (name_key, name, seen_at, used_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (name_key) DO UPDATE SET used_at = excluded.used_at",
            (key(latin(name)), name, time.time(), time.time()),
        )

    def learn(self, heard: str, name: str) -> None:
        """From now on, `heard` is `name`."""
        said = key(heard)
        if not self.keeps or not said or said == key(latin(name)) or _NO_NAME.match(said):
            return
        if said in self._real() and said != key(latin(name)).split()[0]:
            return  # somebody else is really called that. Which of three Ravis is worth knowing
        self._db.execute(
            "INSERT OR REPLACE INTO heard_names (heard_key, name, learned_at) VALUES (?, ?, ?)",
            (said, name, time.time()),
        )

    def _real(self) -> set[str]:
        """What people are really called: whole names, first names, and nicknames."""
        names = {key(latin(name)) for name in self.all()}
        names |= {name.split()[0] for name in names if name}
        return names | {key(alias) for c in self._contacts.all() for alias in c.aliases}

    def learned(self) -> dict[str, str]:
        rows = self._db.execute("SELECT heard_key, name FROM heard_names ORDER BY learned_at DESC")
        return {row["heard_key"]: row["name"] for row in rows}

    def forget(self, name: str) -> int:
        """A name or a mishearing. How many entries went."""
        said = key(latin(name))
        gone = self._db.execute(
            "DELETE FROM known_names WHERE name_key = ? RETURNING name_key", (said,)
        )
        gone += self._db.execute(
            "DELETE FROM heard_names WHERE heard_key = ? OR name = ? RETURNING heard_key",
            (key(name), name),
        )
        return len(gone)

    def forget_all(self) -> None:
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM known_names")
            conn.execute("DELETE FROM heard_names")

    def named_in(self, text: str) -> bool:
        """Whether a sentence names somebody from here. Jarvis may have put the name in, so such a
        sentence never goes to a cloud model."""
        said = f" {key(text)} "
        real = self._real()
        if any(key(text[start:end]) in real for start, end in _spans(text)):
            return True
        return any(f" {key(latin(name))} " in said for name in self.all())

    # Listening

    def likely(self) -> list[str]:
        """Names Whisper should expect in any command."""
        return [latin(name) for name in (*self._expected, *self.all())[:LIKELY]]

    def hinted(self, text: str) -> str:
        """The name in the sentence that Whisper was told to expect, or nothing."""
        told = {key(name): name for name in reversed(self.likely())}
        firsts = {name_key.split()[0]: name for name_key, name in told.items() if name_key}
        for start, end in _spans(text):
            heard = key(text[start:end])
            if name := told.get(heard) or firsts.get(heard):
                return name if heard in told else name.split()[0]
        return ""

    def said(self, text: str, name: str) -> bool:
        """Whether something in the sentence sounds like this name."""
        return any(alike(text[start:end], name) >= ROUGHLY for start, end in _spans(text))

    @contextmanager
    def expecting(self, names: Sequence[str]) -> Iterator[None]:
        """While a question with these names waits for its answer."""
        self._expected = tuple(names)
        try:
            yield
        finally:
            self._expected = ()

    def settle(self, text: str) -> tuple[str, list[str]]:
        """What you taught Jarvis put right, and the names to listen for a second time: none when
        nobody is named, or when the name is known already."""
        spans = _spans(text)
        if not spans:
            return text, []
        names = self.all()
        if not names:
            return text, []
        learned, exact = self.learned(), self._real()
        for start, end in sorted(spans, key=lambda span: span[0] - span[1]):
            heard = key(text[start:end])
            if heard in exact:
                return text, []
            if heard in learned:
                name = latin(learned[heard])
                self._heard_as[key(name)] = text[start:end]
                return text[:start] + name + text[end:], []
        near = ranked([text[start:end] for start, end in spans], names)[:NEAREST]
        return text, [latin(name) for _, name in near]

    def decide(self, first: str, again: str) -> str:
        """The sentence, after it was heard once and then again with the nearest names in mind.
        The name goes in only when both times agree; otherwise it is kept for the question."""
        spoken = [again[start:end] for start, end in _spans(again)]
        best = ranked(spoken, self.all())
        spans = _spans(first)
        if not best or best[0][0] < HEARD or not spans:
            return first
        name = latin(best[0][1])
        rival = latin(best[1][1]) if len(best) > 1 and best[0][0] - best[1][0] < 1 else ""
        if rival and rival.split()[0] == name.split()[0]:
            name = name.split()[0]  # two of them: only the first name was said, so it asks which
        start, end = max(spans, key=lambda span: alike(first[span[0] : span[1]], name))
        heard = first[start:end]
        if _is_name(heard, name):
            self._heard_as[key(name)] = heard
            return first[:start] + name + first[end:]
        for a, b in spans:
            self._guesses[key(first[a:b])] = name
        return first

    def guess(self, heard: str) -> str | None:
        return self._guesses.get(key(heard))

    def corrected(self, wrong: str, right: str) -> None:
        """ "No, I meant Karthik", after Jarvis had taken it for somebody else."""
        self.learn(self._heard_as.get(key(latin(wrong)), wrong), right)

    def right(self, spoken: str) -> str:
        """The name this surely is, or the words as they are. For looking things up: it never
        asks."""
        return spoken if key(latin(spoken)) in self._real() else self.surely(spoken) or spoken

    def surely(self, spoken: str, pool: Sequence[str] | None = None) -> str | None:
        """The one name this is without asking, or None."""
        names = self.all() if pool is None else list(pool)
        said = key(latin(spoken))
        by_key = {key(latin(name)): name for name in names}
        if said in by_key:
            return by_key[said]
        learned = self.learned().get(key(spoken))
        if learned is not None:
            return by_key.get(key(latin(learned)), learned if pool is None else None)
        best = ranked([spoken], names)[:2]
        clear = len(best) == 1 or (len(best) == 2 and best[0][0] - best[1][0] >= GAP)
        if clear and _is_name(spoken, best[0][1]):
            return best[0][1]
        return None

    def candidates(self, spoken: str, pool: Sequence[str]) -> list[str]:
        """Up to two names worth asking about, the likelier first."""
        best = [name for score, name in ranked([spoken], pool)[:2] if score >= MAYBE]
        guess = self.guess(spoken)
        if guess is not None and key(latin(guess)) in {key(latin(name)) for name in pool}:
            best = [guess, *(name for name in best if name != guess)]
        return best[:2]


async def who_is_meant(ctx: ToolContext, spoken: str, pool: Sequence[str]) -> str:
    """The name in `pool` that you mean, or your own words when none is near. Asks when it is not
    sure, and remembers the answer."""
    from jarvis.core.follow_up import without_no  # it imports the tools

    book = ctx.services.names
    sure = book.surely(spoken, pool)
    if sure is not None:
        return sure
    names = book.candidates(spoken, pool)
    if not names:
        return spoken
    shown = {latin(name): name for name in names}
    question = f"Did you mean {' or '.join(shown)}?"
    try:
        with book.expecting(names):
            async with asyncio.timeout(ASK_TIMEOUT_S):
                answer = await ctx.channel.ask(question, [*shown, NOBODY])
    except TimeoutError:
        raise ToolError("There was no answer about who was meant, so nothing was done.") from None
    if answer == NOBODY:
        return spoken
    meant = shown.get(answer) or (names[0] if parse_yes(answer) else None)
    if meant is None:  # "no, Keerthi"
        rest = without_no(answer)[2].strip(" .,!?")
        meant = book.surely(rest, pool) if rest else None
    if meant is None:
        return spoken
    if len(names) == 1 or not parse_yes(answer) or answer in shown:
        book.learn(spoken, meant)  # a bare "yes" to two names does not say which
    return meant


async def watch_names(services: Services, every_s: float = 60) -> None:
    """While Jarvis runs: the names in WhatsApp's notifications, and in its chat list when the app
    is open. It only looks; nothing is opened, pressed, or brought to the front."""
    before: set[str] = set()
    while services.names.keeps:
        try:
            kept = await asyncio.to_thread(services.notifications.store.recent, include_read=True)
            seen = [_COUNT.sub("", n.title) for n in kept if n.app.casefold() == "whatsapp"]
            seen += [chat.name for chat in await chats_shown()]
            if set(seen) != before:
                before = set(seen)
                await asyncio.to_thread(services.names.saw, seen)
        except Exception as exc:  # never the names themselves in the log
            log.info("Could not look for new names (%s)", type(exc).__name__)
        await asyncio.sleep(every_s)


async def chats_shown() -> list[Chat]:
    """The chats WhatsApp shows now. Empty when it is closed, minimized, or busy."""
    windows = await asyncio.to_thread(win.list_windows)
    window = next((w for w in windows if w.exe.casefold().startswith("whatsapp")), None)
    if window is None or await asyncio.to_thread(win.is_minimized, window.hwnd):
        return []
    try:
        return await run_com(whatsapp_ui.chats, window.hwnd)
    except uia.UIAError:
        return []
