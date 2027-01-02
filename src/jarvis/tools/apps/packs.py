"""What Jarvis knows about single apps: one file per app, in config/apps (ADR-202).

A pack says how an app is recognized, what people say in it, and what that does: keys, a button by
its name, an address. The file is data, so an app can be taught without a line of code, and your own
packs go in the folder `apps` next to your data.

How people say it is written in a small language:

    [make] (this|it) bold      "[...]" may be left out, "(a|b)" is one of these
    go to slide {n}            a number, also in words
    find {words}               whatever you say there, as you said it
"""

from __future__ import annotations

import logging
import re
import tomllib
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from jarvis.config import REPO_ROOT
from jarvis.core.amounts import as_digits
from jarvis.tools.base import ToolError
from jarvis.tools.ui.keys import parse_keys
from jarvis.voice.phrases import bare

log = logging.getLogger(__name__)

FOLDER = REPO_ROOT / "config" / "apps"
SLOTS = ("{words}", "{n}")
# What a pack may open. Anything else ("file:", "ms-msdt:") can run a program.
SCHEMES = ("https://", "spotify:", "ms-settings:")
_TOKEN = re.compile(r"[\[\]()|]|\{\w+\}|[^\s\[\]()|{}]+")
_WORD = re.compile(r"[\w']+")
_INNER = re.compile(r"[\[(]([^\[\]()]*)[\])]")
_SLOT_PATTERNS = {"{words}": r" (?P<words>\S.*?)", "{n}": r" (?P<n>\d{1,4})"}
_SIGNS = {"[": "(?:", "(": "(?:", "]": ")?", ")": ")", "|": "|"}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Command(_Strict):
    """One thing the app can do. What is given is done in this order."""

    say: list[str] = Field(min_length=1)
    unless: list[str] = []  # not when one of these words is in what fills {words}
    open: str = ""  # an address; {words} is put into it
    press: list[str] = []  # a button, by how its name begins: the first of these that is there
    keys: str = ""  # only when there is no such button, if `press` is given too
    type: str = ""  # usually "{words}"
    then: str = ""  # keys after that
    said: str = ""  # what Jarvis answers
    there: list[str] = []  # a button that is only there when it is so already
    already: str = ""  # what to say then
    asks: bool = False  # Jarvis asks first
    anywhere: bool = False  # also when the app is neither named nor in front
    quiet: bool = False  # nothing changes in the window, so that is not checked
    within: bool = False  # meant for the box that the pack otherwise leaves first (`not_in`)

    @model_validator(mode="after")
    def _makes_sense(self) -> Command:
        if not (self.open or self.press or self.keys or self.type):
            raise ValueError("it does nothing: give open, press, keys, or type")
        if self.open and not self.open.startswith(SCHEMES):
            raise ValueError(f"it may only open {', '.join(SCHEMES)}")
        does = f"{self.open} {self.keys} {self.type}"
        for template in self.say:
            _check_template(template)
            for slot in SLOTS:
                if (slot in template) != (slot in does):
                    raise ValueError(f"{template!r} and what it does do not agree about {slot}")
        for keys in (self.keys, self.then):
            if keys:
                try:
                    parse_keys(keys.replace("{n}", "1"))
                except ToolError as exc:
                    raise ValueError(str(exc)) from exc
        return self

    @property
    def needs_window(self) -> bool:
        return bool(self.press or self.keys or self.type)

    @property
    def fills(self) -> bool:
        return any(slot in self.say[0] for slot in SLOTS)

    def takes(self, words: str) -> bool:
        """Whether these words can be meant: nobody drives "to sleep"."""
        return not {word.casefold() for word in self.unless} & set(_WORD.findall(words.casefold()))


def _check_template(template: str) -> None:
    re.compile(pattern(template))
    if re.search(r"\{(?!words\}|n\})", template):
        raise ValueError(f"{template!r} has a slot that is neither {' nor '.join(SLOTS)}")


class Pack(_Strict):
    name: str
    also: list[str] = []  # what people call it
    programs: list[str] = []  # its .exe, without ".exe"
    pages: list[str] = []  # for a site: what stands in the title of its pages
    prefer: str = ""  # of several windows, the one with this in its title ("Meeting")
    not_in: str = ""  # a box that keeps most keys for itself, by how its name begins ("Terminal")
    leave: str = ""  # the keys that lead out of it, pressed first
    commands: dict[str, Command]
    yours: bool = False  # from your own folder: then the rules for clicking and typing apply

    @model_validator(mode="after")
    def _has_a_window(self) -> Pack:
        if not (self.programs or self.pages) and any(
            command.needs_window for command in self.commands.values()
        ):
            raise ValueError("it has keys to press, and no programs or pages to press them in")
        if bool(self.not_in) != bool(self.leave):
            raise ValueError("not_in and leave belong together")
        if self.leave:
            try:
                parse_keys(self.leave)
            except ToolError as exc:
                raise ValueError(str(exc)) from exc
        return self

    def shows(self, exe: str, title: str, *, browser: bool) -> bool:
        """Whether this window is the app. `browser`: an ordinary browser window, with tabs."""
        if exe.casefold().removesuffix(".exe") in {name.casefold() for name in self.programs}:
            return True
        if not self.pages:
            return False
        wanted = {page.casefold() for page in self.pages}
        return any(part.strip().casefold() in wanted for part in _PARTS.split(title))


_LOOSE = re.compile(r"(?:my|the) ")
_PARTS = re.compile("\\s[-|\u2013\u2014]\\s|\\s*[:\u00b7]\\s+")


def pattern(template: str) -> str:
    """The template as a pattern for a text with a space in front of every word."""
    out = []
    for token in _TOKEN.findall(template):
        sign = _SIGNS.get(token) or _SLOT_PATTERNS.get(token)
        out.append(sign or " " + re.escape(token))
    return f"^{''.join(out)}$"


def spoken(template: str) -> Iterator[str]:
    """Every sentence a template stands for, with the slots left in."""
    found = _INNER.search(template)
    if found is None:
        yield " ".join(template.split())
        return
    ways = [*found[1].split("|"), *([""] if found[0][0] == "[" else [])]
    for way in ways:
        yield from spoken(f"{template[: found.start()]} {way} {template[found.end() :]}")


@dataclass(frozen=True)
class Hit:
    pack: Pack
    command: str
    words: str = ""
    named: bool = False  # the app was named
    surely: bool = False  # by a name that no other app has: "Word", and not "the meeting"

    @property
    def does(self) -> Command:
        return self.pack.commands[self.command]


@dataclass(frozen=True)
class _Rule:
    pack: Pack
    command: str
    shape: re.Pattern[str]
    counts: bool  # it has a number in it


@dataclass
class Packs:
    """All packs, and what a sentence means in them."""

    packs: tuple[Pack, ...]
    _rules: list[_Rule] = field(init=False)
    _names: dict[str, list[Pack]] = field(init=False)

    def __post_init__(self) -> None:
        self._rules = [
            _Rule(pack, name, re.compile(pattern(template), re.I), "{n}" in template)
            for pack in self.packs
            for name, command in pack.commands.items()
            for template in command.say
        ]
        self._names = {}
        for pack in self.packs:
            for name in dict.fromkeys((pack.name, *pack.also)):
                self._names.setdefault(name.casefold(), []).append(pack)
        names = "|".join(sorted(map(re.escape, self._names), key=len, reverse=True)) or "(?!)"
        name = rf"(?:the |my |our |this )?(?P<app>{names})(?: app| window| tab)?"
        self._first = re.compile(rf"^(?:in|on|with) {name}[, ]\s*(?P<what>.+)$", re.I)
        self._last = re.compile(rf"^(?P<what>.+?),? (?:in|on|with|using|of) {name}$", re.I)
        # "My mail" and "the meeting" are no names, and "word" is a word.
        sure = [n for n, own in self._names.items() if len(own) == 1 and not _LOOSE.match(n)]
        sure.sort(key=len, reverse=True)
        self._inside = re.compile(
            rf"\b(?:in|on|with|using|into|to|from) (?:the |my )?"
            rf"(?P<app>{'|'.join(map(re.escape, sure)) or '(?!)'})\b",
            re.I,
        )

    def named(self, name: str) -> Pack | None:
        found = self._names.get(" ".join(name.casefold().split()))
        return found[0] if found else None

    def meant(self, said: str) -> list[Hit]:
        """The commands this sentence could be, before anybody has looked which app is in front.
        One that names its app comes first."""
        text = bare(said)
        hits: list[Hit] = []
        for shape in (self._first, self._last):
            place = shape.match(text)
            if place is not None:
                hits += self._find(place["what"], self._names[place["app"].casefold()])
        return hits + self._find(text)

    def _find(self, text: str, packs: Sequence[Pack] | None = None) -> list[Hit]:
        text = " ".join(text.split()).strip(" ,")
        counted = as_digits(text)
        out = []
        for rule in self._rules:
            if packs is not None and rule.pack not in packs:
                continue
            match = rule.shape.match(" " + (counted if rule.counts else text))
            if match is not None:
                slots = match.groupdict()
                words = (slots.get("words") or slots.get("n") or "").strip()
                if rule.pack.commands[rule.command].takes(words):
                    surely = packs is not None and len(packs) == 1
                    out.append(Hit(rule.pack, rule.command, words, packs is not None, surely))
        return out

    def mentioned(self, text: str) -> Pack | None:
        """The app a sentence names, wherever in it: "make the title bold in Word and ..."."""
        found = self._inside.search(text)
        return self._names[found["app"].casefold()][0] if found else None


def read_pack(path: Path, *, yours: bool) -> Pack:
    """Raises ValueError with what is wrong, in words for the person who wrote the file."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        return Pack.model_validate({**data, "yours": yours})
    except ValidationError as exc:
        first = exc.errors()[0]
        where = " > ".join(str(part) for part in first["loc"])
        raise ValueError(f"{path.name}: {where}: {first['msg']}") from exc
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise ValueError(f"{path.name}: {exc}") from exc


@lru_cache(maxsize=1)
def built_in() -> tuple[Pack, ...]:
    return tuple(read_pack(path, yours=False) for path in sorted(FOLDER.glob("*.toml")))


def load(own: Path | None = None) -> Packs:
    """Jarvis's packs and yours. One of yours with the name of a built-in pack takes its place, and
    one that cannot be read is left out, with a line in the log."""
    mine: list[Pack] = []
    for path in sorted(own.glob("*.toml")) if own is not None and own.is_dir() else []:
        try:
            mine.append(read_pack(path, yours=True))
        except (ValueError, OSError) as exc:
            log.warning("Your app file was left out: %s", exc)
    names = {pack.name.casefold() for pack in mine}
    return Packs((*mine, *(pack for pack in built_in() if pack.name.casefold() not in names)))
