"""Requests about the spreadsheet in front that have one meaning (ADR-158): totals, sorting,
highlighting, comparing, and charts. "Sort by amount" is one only while you look at Excel, or when
you name the spreadsheet; the pipeline knows which."""

from __future__ import annotations

import re
from typing import Any

Call = tuple[str, dict[str, Any]]

_HERE = re.compile(
    r"\s+(?:in|of|from|on)\s+(?:(?:this|the)\s+(?:excel\s+)?(?:sheet|spreadsheet|table|workbook|"
    r"file)|excel|here)$",
    re.I,
)
_NAMED = re.compile(
    r"\s+(?:in|of|from|on)\s+(?P<file>(?:my|the)\s+[\w&' -]+?\s+(?:sheet|spreadsheet|workbook|"
    r"excel file|excel sheet))$",
    re.I,
)
_HOW = {
    "total": "sum", "sum": "sum", "average": "average", "mean": "average", "number": "count",
    "count": "count", "highest": "highest", "biggest": "highest", "largest": "highest",
    "maximum": "highest", "lowest": "lowest", "smallest": "lowest", "minimum": "lowest",
}  # fmt: skip
_BY = r"(?:by|per|for each|for every)"
_TOTAL = re.compile(
    rf"^(?:what(?:'s|\s+is|\s+was|\s+are)|tell me|give me|show me|calculate|work out|add up)\s+"
    rf"(?:the\s+)?(?P<how>{'|'.join(_HOW)})s?\s+(?:of\s+)?(?:the\s+|all\s+)*(?P<column>.+?)"
    rf"(?:\s+{_BY}\s+(?P<by>.+?))?(?:\s+for\s+(?P<only>.+?))?$",
    re.I,
)
_ADD_UP = re.compile(r"^(?:add up|sum up|total)\s+(?:the\s+|all\s+)*(?P<column>.+?)$", re.I)
_SPENT = re.compile(
    r"^how much (?:did|have) (?:i|we) (?:spend|spent|pay|paid) (?:on|for) (?P<only>.+?)$", re.I
)
_ORDERS = (
    r"(?:(?P<down>(?:the\s+)?(?:highest|biggest|largest|newest|latest|most expensive|most)"
    r"(?:\s+first)?|descending|(?:from\s+)?(?:high(?:est)? to low(?:est)?|z to a|new to old))|"
    r"(?P<up>(?:the\s+)?(?:lowest|smallest|oldest|cheapest|earliest)(?:\s+first)?|ascending|"
    r"(?:from\s+)?(?:low(?:est)? to high(?:est)?|a to z|old to new)))"
)
_IT = (
    r"(?:(?:this|the|my|it|them|everything|all|rows?|table|sheet|list|data|spreadsheet|excel)\s+)*"
)
_SORT = re.compile(
    rf"^(?:(?:sort|order|arrange)\s+{_IT}by|put\s+{_IT}in\s+(?:the\s+)?order\s+(?:of|by))\s+"
    rf"(?:the\s+)?(?P<column>.+?)(?:,?\s+{_ORDERS}(?:\s+order)?)?$",
    re.I,
)
_COLOUR = r"(?:\s+(?:(?:in|with|as)\s+)?(?P<colour>yellow|red|green|blue|orange))?"
_MARK = re.compile(rf"^(?:highlight|mark|colou?r|shade)\s+(?P<what>.+?){_COLOUR}$", re.I)
_ANY = r"(?:(?:the|all|any|every|everything)\s+)*"
_IN = r"\s+(?:in|of)\s+(?:the\s+)?(?P<column>.+)"
_MAYBE_IN = r"(?:\s+(?:in|of))?\s+(?:the\s+)?(?P<column>.+)"
_N = r"(?P<n>\d+|two|three|four|five|ten)"
_WHERE = rf"{_ANY}(?:(?:rows?|cells?|lines?|ones)\s+)?where\s+(?:the\s+)?"
_THAT = r"(?:(?:that|which)\s+(?:is|are)\s+|is\s+|are\s+)?"
_PATTERNS: tuple[tuple[str, str], ...] = (
    ("different", r"(?:the\s+)?differences?\s+between\s+(?P<column>.+?)\s+and\s+(?P<value>.+)"),
    (
        "different",
        rf"{_WHERE}(?P<column>.+?)\s+and\s+(?P<value>.+?)\s+"
        r"(?:are different|differ|do(?:n't| not) match|are not the same)",
    ),
    (
        "duplicates",
        rf"{_ANY}(?:duplicates?|doubles?|repeated)(?:\s+(?:values|entries|names|rows|lines))?"
        rf"(?:{_IN})?",
    ),
    ("empty", rf"{_ANY}(?:empty|blank|missing)(?:\s+(?:cells?|values|ones))?{_IN}"),
    (
        "highest",
        rf"{_ANY}(?:top|highest|biggest|largest)(?:\s+{_N})?(?:\s+values?)?{_MAYBE_IN}",
    ),
    ("lowest", rf"{_ANY}(?:bottom|lowest|smallest)(?:\s+{_N})?(?:\s+values?)?{_MAYBE_IN}"),
    (
        "above",
        rf"(?:{_WHERE}|{_ANY})(?P<column>.+?)\s+{_THAT}"
        r"(?:above|over|more than|greater than|higher than|bigger than)\s+(?P<value>.+)",
    ),
    (
        "below",
        rf"(?:{_WHERE}|{_ANY})(?P<column>.+?)\s+{_THAT}"
        r"(?:below|under|less than|lower than|smaller than)\s+(?P<value>.+)",
    ),
    ("equal", rf"{_WHERE}(?P<column>.+?)\s+(?:is|says|equals)\s+(?P<value>.+)"),
)
_WHICH = [(which, re.compile(rf"^{pattern}$", re.I)) for which, pattern in _PATTERNS]
_COMPARE = re.compile(
    r"^compare\s+(?:the\s+)?(?:columns?\s+)?(?P<a>.+?)\s+(?:and|with|to|against)\s+(?P<b>.+?)$",
    re.I,
)
_CHART = re.compile(
    rf"^(?:(?:make|create|draw|show|add|give|build)\s+(?:me\s+)?(?:an?\s+)?"
    rf"(?:(?P<kind>pie|bar|line|column)\s+)?(?:(?:chart|graph)|"
    rf"(?P<table>pivot(?:\s+table)?|table|summary))\s+(?:of|for|with|showing)\s+|"
    rf"(?:chart|graph|plot|(?P<pivot>pivot|group|summari[sz]e|total))\s+)"
    rf"(?:the\s+)?(?:totals?\s+(?:of\s+)?)?(?P<column>.+?)\s+(?:{_BY}|over|against)\s+"
    rf"(?:the\s+)?(?P<by>.+?)$",
    re.I,
)
_SAYS_SO = re.compile(r"\b(?:sheet|spreadsheet|excel|workbook|pivot)\b", re.I)
_NUMBERS = {"two": "2", "three": "3", "four": "4", "five": "5", "ten": "10"}


def _column(text: str | None) -> str:
    return re.sub(r"^(?:the|each)\s+|\s+column$", "", (text or "").strip(), flags=re.I)


def sheet_call(text: str) -> tuple[Call, bool] | None:
    """The tool and its arguments, and whether the sentence itself says that a spreadsheet is
    meant. None when it is not a request about one."""
    said = " ".join(text.split()).rstrip(".!? ")
    named = _NAMED.search(said)
    here = _HERE.search(said)
    if named or here:
        said = said[: (named or here).start()]  # type: ignore[union-attr]
    call = _call(said)
    if call is None:
        return None
    tool, args = call
    if named:
        args["file"] = named["file"]
    return (tool, args), bool(named or here or _SAYS_SO.search(text))


def _call(said: str) -> Call | None:
    chart = _CHART.match(said)
    if chart:
        kind = "table" if chart["table"] or chart["pivot"] else (chart["kind"] or "").lower()
        by = _column(chart["by"])
        kind = kind or ("line" if by.casefold() in ("month", "year", "day") else "column")
        return "sheet_chart", {"values": _column(chart["column"]), "by": by, "kind": kind}
    spent = _SPENT.match(said)
    if spent:
        return "sheet_total", {"column": "", "only": spent["only"]}
    total = _TOTAL.match(said) or _ADD_UP.match(said)
    if total:
        found = total.groupdict()
        args = {
            "column": _column(found["column"]),
            "how": _HOW[(found.get("how") or "sum").lower()],
        }
        more = {"by": _column(found.get("by")), "only": found.get("only") or ""}
        return "sheet_total", {**args, **{name: value for name, value in more.items() if value}}
    order = _SORT.match(said)
    if order:
        return "sheet_sort", {
            "column": _column(order["column"]),
            "descending": order["down"] is not None,
        }
    compared = _COMPARE.match(said)
    if compared:
        a, b = _column(compared["a"]), _column(compared["b"])
        return "sheet_highlight", {"column": a, "which": "different", "value": b}
    mark = _MARK.match(said)
    return _marked(mark) if mark else None


def _marked(mark: re.Match[str]) -> Call | None:
    for which, pattern in _WHICH:
        match = pattern.match(mark["what"])
        if match is None:
            continue
        found = match.groupdict()
        value = found.get("value") or found.get("n") or ""
        args: dict[str, Any] = {
            "column": _column(found["column"]),
            "which": which,
        }
        if value:
            args["value"] = _NUMBERS.get(value.casefold(), _column(value))
        if mark["colour"]:
            args["colour"] = mark["colour"].lower()
        return "sheet_highlight", args
    return None
