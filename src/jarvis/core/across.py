"""One request for several apps: "copy the total from Excel and write it in Notepad" (ADR-178).

Rules cut the request into parts, one for each app, in the order they were said. A part either
reads something ("the total") or does something, and "it" in a later part is what was read. What
was read is not put into the words a model sees: they say FOUND there, and the value comes in
when a step is carried out. So the model cannot get it wrong, and nothing a window says can tell
it what to do.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

FOUND = "FOUND"

_NAME = r"(?:the |my )?(?P<{0}>[a-z][\w.+#-]*(?: [\w.+#-]+){{0,2}}?)(?: app| window)?"
_WORK = (
    r"(?:write|type|put|paste|add|insert|enter|clear|erase|delete|remove|replace|draw|change|set|"
    r"make|create|resize|select|turn|switch|click|press|fill|format|rename|save|choose|pick|tick|"
    r"untick|check|uncheck|enable|disable|mark|multiply|divide|subtract|calculate|work out)"
)
_TAKE = r"(?:copy|take|get|grab|read|find|look up|note)"
_HAND = r"(?:send|message|text|tell|note down|note|make a note|take a note|jot down|jot)"
_VERB = rf"(?:open(?: up)?|launch|start|move|bring|transfer|{_WORK}|{_TAKE}|{_HAND})"
_JOIN = re.compile(rf"(?:\s*,?\s+(?:and then|then|and)\s+|\s*,\s*)(?={_VERB}\b|in )", re.I)
_MOVE = re.compile(
    r"^(?:copy|move|take|put|bring|get|transfer|add) (?P<what>.+?) "
    rf"(?:from|in) {_NAME.format('a')} (?:in|over |on)?to {_NAME.format('b')}$",
    re.I,
)
_OPEN = re.compile(
    rf"^(?:open(?: up)?|launch|start|go to|switch to|in) {_NAME.format('app')}$", re.I
)

_FIRST = re.compile(rf"^in {_NAME.format('app')},? (?P<rest>{_VERB}\b.+)$", re.I)
_LAST = re.compile(rf"^(?P<rest>.+) (?:in|into|to|from|on) {_NAME.format('app')}$", re.I)
_TAKES = re.compile(rf"^{_TAKE} (?P<what>.+)$", re.I)
_BACK = re.compile(
    r"\b(?:it|that(?! (?:it|the|this|my|i)\b)|this|them|those|"
    r"the (?:result|answer|total|sum|number|value|text|address|name|date|amount|price|same))\b",
    re.I,
)
_IT = re.compile(r"(?:it|that|this|them|those)", re.I)
_SAVES = re.compile(r"^(?:save|rename)\b", re.I)  # the document there, not what was read
_WORDS_IN_QUOTES = re.compile(r"[\"\u201c\u201d]")


@dataclass(frozen=True)
class Part:
    """`app`: where, or empty for something that has a tool of its own ("send it to Ravi")."""

    app: str
    do: str = ""  # with FOUND where the words point back; empty when it is only opened or read
    read: str = ""  # what to look for there, for a later part

    @property
    def uses(self) -> bool:
        return FOUND in self.do


def names_in(said: str) -> set[str]:
    """What may be the name of an app in this, for looking up. Nothing when it has one part."""
    clauses = _clauses(said)
    if len(clauses) == 1 and not _MOVE.match(clauses[0]):
        return set()
    found = set()
    for clause in clauses:
        for shape in (_MOVE, _OPEN, _FIRST, _LAST):
            if match := shape.match(clause):
                groups = match.groupdict()
                found |= {_plain(groups[key]) for key in ("a", "b", "app") if groups.get(key)}
    return found


def _plain(name: str) -> str:
    return " ".join(name.casefold().split())


def _clauses(said: str) -> list[str]:
    text = re.sub(r"[\s.!?]+$", "", " ".join(said.split()))
    return [clause.strip(" ,") for clause in _JOIN.split(text)]


def parts(said: str, apps: Mapping[str, str]) -> list[Part] | None:
    """The parts of a request for more than one app, or None when it is no such request. `apps`:
    what each name in it is called, for those that are apps."""
    if _WORDS_IN_QUOTES.search(said):
        return None  # words to write can say anything
    found: list[Part] = []
    for clause in _clauses(said):
        move = _MOVE.match(clause)
        if move and (a := apps.get(_plain(move["a"]))) and (b := apps.get(_plain(move["b"]))):
            found += [Part(a, read=move["what"]), Part(b, f"write {FOUND}")]
            continue
        opened = _OPEN.match(clause)
        if opened and (app := apps.get(_plain(opened["app"]))):
            found.append(Part(app))
            continue
        app, rest = "", clause
        for shape in (_FIRST, _LAST):
            match = shape.match(clause)
            if match and (named := apps.get(_plain(match["app"]))):
                app, rest = named, match["rest"]
                break
        if not app and re.match(rf"^{_HAND}\b", clause, re.I) and _BACK.search(clause):
            found.append(Part("", _BACK.sub(FOUND, clause, count=1)))
            continue
        if not app:
            if not found or not found[-1].app:
                return None  # nobody knows where
            app = found[-1].app
        before = found[-1] if found else None
        # "Write it and save it": within one app "it" is that app's own business.
        points = before is not None and (before.app != app or bool(before.read))
        found.append(_part(app, rest, points))
    return _whole(found)


def _part(app: str, rest: str, points: bool) -> Part:
    takes = _TAKES.match(rest)
    if takes and not _IT.fullmatch(takes["what"].strip()):
        return Part(app, read=takes["what"])
    points = points and not _SAVES.match(rest)
    return Part(app, _BACK.sub(FOUND, rest, count=1) if points else rest)


def _whole(found: list[Part]) -> list[Part] | None:
    """The same app twice in a row is one part, unless something is read in between. A part that
    points back needs something to point to."""
    done: list[Part] = []
    for part in found:
        before = done[-1] if done else None
        if before and part.app and part.app == before.app and not (part.read or before.read):
            words = " and ".join(word for word in (before.do, part.do) if word)
            done[-1] = Part(part.app, words)
        else:
            done.append(part)
    if len({part.app for part in done}) < 2 or not any(part.do for part in done):
        return None
    if re.match(r"^\w+ (?:it|that|this|them|those)\b", done[0].do, re.I):
        return None  # said before this request, so only the model knows what it is
    for at, part in enumerate(done):
        if not part.uses:
            continue
        if at == 0:
            return None
        if not any(earlier.read for earlier in done[:at]):
            before = done[at - 1]
            if not before.app or not before.do:
                return None
            done[at - 1] = Part(before.app, before.do, read="the result")
    return done
