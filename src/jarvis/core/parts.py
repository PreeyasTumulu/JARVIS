"""A task in one window, cut into its parts (ADR-206).

"Write Dear team, and then insert the date from the Edit menu" are two things to do. The small
model plans one of them right almost every time, and pads the plan for both with steps and texts
nobody asked for. So they are cut here, by rule, and each part is planned by itself, when it is
its turn. In doubt nothing is cut: then the model reads the whole, as before.
"""

from __future__ import annotations

import re

_ACTS = re.compile(
    r"(?:please\s+)?(?:(?:right|double)[- ]click|click|press|hit|tap|push|choose|pick|select|open|"
    r"close|turn|switch|set|tick|untick|check|uncheck|enable|disable|write|type|jot|note|insert|"
    r"add|put|make|change|replace|delete|remove|clear|erase|drag|move|go|scroll|zoom|save|undo|"
    r"redo|copy|paste|cut|fill|enter|send|submit|search|look|find|sort|rename|print|increase|"
    r"decrease|mark|resize|rotate|create|start|stop|apply|expand|collapse)\b",
    re.I,
)
_WRITES = re.compile(r"(?:please\s+)?(?:write|type|jot|note|put down|enter)\b", re.I)
# Where one thing can end and the next begin. After "then" it surely is the next.
_JOIN = re.compile(
    r"[,.;]?\s+(?P<then>(?:and\s+)?(?:then|after that|afterwards|finally),?\s+)"
    r"|[,;]?\s+and\s+|[,.;]\s+",
    re.I,
)
# What is written can hold verbs itself: "write wash the rice and add water". These mean the window.
_AFTER_WRITING = re.compile(
    r"(?:please\s+)?(?:(?:right|double)[- ]click|click|press|hit|tap|choose|select|undo|zoom|"
    r"turn (?:on|off)|tick|untick)\b"
    r"|.*\b(?:menu|button|tab|tool ?bar|check ?box)\b",
    re.I,
)
_AFTER_THEN = re.compile(
    r"(?:please\s+)?(?:insert|open|pick|save|write|type|replace|go to|delete|make the|"
    r"(?:add|put) (?:the|today's) (?:date|time))\b",
    re.I,
)
# "Make it bold" needs to know what was written. "If" and "when" are no steps.
_LOOKS_BACK = re.compile(r"\b(?:it|its|them|their|that|this|these|those|ones?|both|there)\b", re.I)
_CONDITION = re.compile(r"\b(?:if|when|whenever|unless|until|while|once|instead)\b", re.I)
_PLACE = re.compile(r"(?:in|on|at|from|under|inside)\s[^,]{1,40},\s*", re.I)
_QUOTED = re.compile(r"\"[^\"]*\"|“[^”]*”|(?<!\w)'[^']*'(?!\w)")


def in_parts(task: str) -> list[str]:
    """The things to do, in order; only the task itself when it is one, or not sure."""
    if _CONDITION.search(_QUOTED.sub("", task)):
        return [task]
    hidden = _QUOTED.sub(lambda found: "#" * len(found[0]), task)
    joins = [join for join in _JOIN.finditer(hidden) if _ACTS.match(hidden, join.end())]
    parts, start = [], 0
    for number, join in enumerate(joins):
        place = _PLACE.match(hidden, start)
        first = _first_word(hidden, place.end() if place else start)
        if join.start() < first or not _ACTS.match(hidden, first):
            continue
        until = joins[number + 1].start() if number + 1 < len(joins) else len(hidden)
        coming = hidden[join.end() : until]
        if _LOOKS_BACK.search(coming):
            continue
        if _WRITES.match(hidden, first) and not (
            _AFTER_WRITING.match(coming) or (join["then"] and _AFTER_THEN.match(coming))
        ):
            continue
        parts.append(task[start : join.start()].strip())
        start = join.end()
    return [*parts, task[start:].strip()]


def _first_word(text: str, at: int) -> int:
    found = re.compile(r"\s*(?:first,?\s+)?", re.I).match(text, at)
    return found.end() if found else at
