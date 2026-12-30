"""Work in a spreadsheet that is open in Excel: totals, sorting, highlighting, charts (ADR-158).

- Everything happens in the workbook you look at, through Excel itself, so you see it. A closed
  one is opened first. Jarvis never saves it: closing without saving takes everything back.
- Excel forgets its undo history when another program changes something, so Ctrl+Z does not help.
  `undo_sheet` takes back the last change that Jarvis made.
- Columns are found by what stands above them. A line of totals at the bottom is left where it is
  and not counted.
- The arithmetic is done here and not by a model.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, TypeVar

from rapidfuzz import fuzz

from jarvis.platform.com import run_com
from jarvis.tools.base import Prepared, Risk, Sensitivity, ToolContext, ToolError, ToolResult
from jarvis.tools.files.index import normalize
from jarvis.tools.office.sheets import _excel_workbook, _running_excels, cell_value, find_sheet
from jarvis.tools.registry import tool

T = TypeVar("T")

OPEN_WAIT_S = 25
MAX_ROWS = 20_000
MAX_MARKED = 2_000
MAX_GROUPS = 200
SAID_GROUPS = 5
ALIKE = 80  # how alike a said column and its title have to be, out of 100
NOT_SAVED = "It is not saved yet."

ASCENDING, DESCENDING, HAS_HEADER, NO_HEADER, NO_FILL = 1, 2, 1, 2, -4142
CHARTS = {"column": 51, "bar": 57, "line": 4, "pie": 5}
COLOURS = {
    "yellow": 0x99FFFF, "red": 0xC7CEFF, "green": 0xCEEFC6, "blue": 0xF7EBDD, "orange": 0x9CD5FF,
}  # fmt: skip
_TOTAL = re.compile(r"^(?:grand |sub ?)?totals?:?$|^sum:?$", re.I)
_MONEY = re.compile(r"\b(?:amount|cost|price|spent|paid|value|total)s?\b", re.I)
_PERIODS = {"month": "%Y-%m", "year": "%Y", "day": "%Y-%m-%d"}
_BAD_SHEET_NAME = re.compile(r"[\[\]:*?/\\']")

How = Literal["sum", "average", "count", "highest", "lowest"]
Which = Literal[
    "duplicates", "empty", "above", "below", "equal", "contains", "highest", "lowest", "different"
]
Chart = Literal["column", "bar", "line", "pie", "table"]


@dataclass(frozen=True)
class Table:
    """The table on a sheet: its titles, its rows, and where it stands."""

    sheet: Any
    top: int  # the row of the first line of data
    left: int
    titles: list[str]
    rows: list[list[Any]]

    def column(self, spoken: str) -> int:
        """Which column is meant: by its title, its letter ("column C"), or nearly its title."""
        if not spoken.strip():
            return self.numbers()
        said = normalize(re.sub(r"^(?:the\s+)?(?:column\s+)?|\s+column$", "", spoken.strip()))
        titles = [normalize(title) for title in self.titles]
        for wanted in (said, said.removesuffix("s"), f"{said}s", re.sub(r"ies$", "y", said)):
            if wanted in titles:
                return titles.index(wanted)
        letter = re.fullmatch(r"(?:the )?column ([a-z])", " ".join(spoken.casefold().split()))
        if letter and 0 <= (at := ord(letter[1]) - ord("a") + 1 - self.left) < len(titles):
            return at
        scores = [fuzz.token_set_ratio(said, title) if title else 0 for title in titles]
        best = max(scores, default=0)
        if said and best >= ALIKE and scores.count(best) == 1:
            return scores.index(best)
        listed = ", ".join(title for title in self.titles if title) or "no titles"
        raise ToolError(f"There is no column called {spoken}. The columns are: {listed}.")

    def values(self, column: int) -> list[Any]:
        return [row[column] for row in self.rows]

    def numbers(self) -> int:
        """The column with the amounts, when nobody said which."""
        filled = [
            at
            for at, _ in enumerate(self.titles)
            if any(isinstance(v, int | float) and not isinstance(v, bool) for v in self.values(at))
        ]
        about_money = [at for at in filled if _MONEY.search(self.titles[at])]
        for found in (about_money, filled):
            if len(found) == 1:
                return found[0]
        raise ToolError(f"Ask the user which column: {', '.join(filter(None, self.titles))}.")

    def dates(self) -> int:
        """The first column with dates in it, for "by month"."""
        for at, _ in enumerate(self.titles):
            filled = [value for value in self.values(at) if value is not None]
            if filled and sum(isinstance(v, datetime) for v in filled) > len(filled) / 2:
                return at
        raise ToolError("There is no column with dates in this table.")


@dataclass(frozen=True)
class Change:
    """What Jarvis did last in a workbook, and how to take it back."""

    workbook: str
    what: str
    back: Callable[[Any], None] = field(repr=False)


_last: Change | None = None


def _remember(change: Change | None) -> None:
    global _last
    _last = change


# Reading (on the COM thread)


def _grid(area: Any) -> list[list[Any]]:
    value = area.Value
    if not isinstance(value, tuple):
        return [[value]]
    return [list(row) for row in value]


def _blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def read_table(sheet: Any, active: Any = None) -> Table:
    """The table around the cell you are in, or else the first one on the sheet."""
    areas = [active.CurrentRegion] if active is not None else []
    used = sheet.UsedRange
    corner = next(
        (
            used.Cells(r, c)
            for r in range(1, min(used.Rows.Count, 30) + 1)
            for c in range(1, min(used.Columns.Count, 30) + 1)
            if not _blank(used.Cells(r, c).Value)
        ),
        None,
    )
    if corner is not None:
        areas.append(corner.CurrentRegion)
    for area in areas:
        if area.Rows.Count > MAX_ROWS:
            raise ToolError(f"This table has more than {MAX_ROWS} rows. That is too many for me.")
        found = table_in(sheet, _grid(area), int(area.Row), int(area.Column))
        if found is not None:
            return found
    raise ToolError("I see no table on this sheet: no titles with rows under them.")


def table_in(sheet: Any, grid: list[list[Any]], row: int, column: int) -> Table | None:
    """Titles and rows. A heading above the titles, and totals at the bottom, are not part of it."""
    wide = max((sum(not _blank(v) for v in line) for line in grid), default=0)

    def is_titles(line: list[Any]) -> bool:
        filled = [value for value in line if not _blank(value)]
        return len(filled) * 2 > wide and all(isinstance(value, str) for value in filled)

    at = next((n for n, line in enumerate(grid[:-1]) if is_titles(line)), None)
    if at is None:
        return None
    rows = grid[at + 1 :]
    while rows and any(isinstance(v, str) and _TOTAL.match(v.strip()) for v in rows[-1]):
        rows.pop()
    if wide < 2 and all(isinstance(value, str) or _blank(value) for row in rows for value in row):
        return None  # a list of words: nothing says whether the first one is a title
    titles = ["" if value is None else str(value).strip() for value in grid[at]]
    return Table(sheet, row + at + 1, column, titles, rows) if rows else None


# Working out


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        plain = re.sub(r"^[^\d-]{0,4}(?=[\d-])", "", value.strip())  # "Rs. 450", "$12"
        number = cell_value(plain)
        return float(number) if isinstance(number, int | float) else None
    return float(value) if hasattr(value, "as_integer_ratio") else None  # Decimal: currency cells


def work_out(values: list[Any], how: str) -> float:
    if how == "count":
        return float(sum(not _blank(value) for value in values))
    numbers = [n for value in values if (n := _number(value)) is not None]
    if not numbers:
        raise ToolError("There are no numbers in that column.")
    if how == "average":
        return sum(numbers) / len(numbers)
    if how in ("highest", "lowest"):
        return max(numbers) if how == "highest" else min(numbers)
    return sum(numbers)


def said_number(value: float) -> str:
    return f"{round(value, 2):,.2f}".rstrip("0").rstrip(".")


def _name(value: Any, period: str = "") -> str:
    if isinstance(value, datetime):
        return value.strftime(_PERIODS.get(period, "%Y-%m-%d"))
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return "(empty)" if _blank(value) else " ".join(str(value).split())


def grouped(table: Table, column: int, by: str, how: str) -> tuple[str, list[tuple[str, float]]]:
    """The totals for each category, or for each month. Biggest first, months in their order."""
    period = by.strip().casefold()
    at = table.dates() if period in _PERIODS else table.column(by)
    groups: dict[str, list[Any]] = defaultdict(list)
    names: dict[str, str] = {}
    for row in table.rows:
        if all(_blank(value) for value in row):
            continue
        name = _name(row[at], period)
        key = names.setdefault(name.casefold(), name)  # "Food" and "food" are one
        groups[key].append(row[column])
    if len(groups) > MAX_GROUPS:
        raise ToolError(f"{table.titles[at]} has {len(groups)} different values. Too many to show.")
    found = []
    for name, values in groups.items():
        with contextlib.suppress(ToolError):  # a group without a number in it
            found.append((name, work_out(values, how)))
    if not found:
        raise ToolError(f"There are no numbers in {table.titles[column]}.")
    in_order = period in _PERIODS or any(isinstance(v, datetime) for v in table.values(at))
    found.sort(key=(lambda pair: pair[0]) if in_order else (lambda pair: -pair[1]))
    return period.capitalize() if period in _PERIODS else table.titles[at], found


def _same(value: Any, wanted: str) -> bool:
    if _name(value).casefold() == wanted.casefold():
        return True
    left, right = _number(value), _number(wanted)
    return left is not None and left == right


def to_mark(table: Table, column: int, which: str, value: str) -> list[int]:
    """Which rows of a column are meant."""
    cells = table.values(column)
    if which == "empty":
        return [i for i, cell in enumerate(cells) if _blank(cell)]
    if which == "duplicates":
        count: dict[str, int] = defaultdict(int)
        for cell in cells:
            count[_name(cell).casefold()] += 1
        return [i for i, c in enumerate(cells) if not _blank(c) and count[_name(c).casefold()] > 1]
    if which == "different":
        other = table.values(table.column(value))
        return [
            i
            for i, (a, b) in enumerate(zip(cells, other, strict=True))
            if not (_same(a, _name(b)) or (_blank(a) and _blank(b)))
        ]
    if which == "contains":
        return [i for i, cell in enumerate(cells) if value.casefold() in _name(cell).casefold()]
    if which == "equal":
        return [i for i, cell in enumerate(cells) if _same(cell, value)]
    numbers = [(i, n) for i, cell in enumerate(cells) if (n := _number(cell)) is not None]
    if not numbers:
        raise ToolError(f"There are no numbers in {table.titles[column]}.")
    limit = _number(value) if value else None
    if which in ("above", "below"):
        if limit is None:
            raise ToolError(f"Ask the user: {which} which number?")
        return [i for i, n in numbers if (n > limit if which == "above" else n < limit)]
    first = max(1, int(limit or 1))
    ordered = sorted(numbers, key=lambda pair: pair[1], reverse=which == "highest")
    edge = ordered[min(first, len(ordered)) - 1][1]
    return [i for i, n in numbers if (n >= edge if which == "highest" else n <= edge)]


def marks(table: Table, column: str, which: str, value: str) -> tuple[list[int], list[int], str]:
    """The columns and the rows to colour, and what to call them. Duplicates without a column are
    rows that are the same all through, and then the whole row is meant."""
    if which == "duplicates" and not column.strip():
        rows = [tuple(_name(cell).casefold() for cell in row) for row in table.rows]
        again = [i for i, row in enumerate(rows) if any(row) and rows.count(row) > 1]
        return list(range(len(table.titles))), again, "row"
    at = table.column(column)
    return [at], to_mark(table, at, which, value), "cell"


# Changing (on the COM thread)


def letters(column: int) -> str:
    out = ""
    while column:
        column, rest = divmod(column - 1, 26)
        out = chr(ord("A") + rest) + out
    return out


def _areas(cells: list[str]) -> list[str]:
    """ "C3,C7,C9": as many cells in one call as Excel takes, which is 255 characters."""
    out = [""]
    for cell in cells:
        if len(out[-1]) + len(cell) > 240:
            out.append("")
        out[-1] += f",{cell}" if out[-1] else cell
    return [area for area in out if area]


def _range(sheet: Any, top: int, left: int, bottom: int, right: int) -> Any:
    return sheet.Range(sheet.Cells(top, left), sheet.Cells(bottom, right))


def _reorder(sheet: Any, area: tuple[int, int, int, int], key: int, order: int, extra: Any) -> Any:
    """Sort an area by one of its columns, with `extra` beside it going along. What `extra` looks
    like afterwards comes back. One of Excel's own tables sorts itself: it takes in whatever is
    written beside it, and its titles would be sorted too."""
    top, left, bottom, right = area
    own = sheet.Cells(top, left).ListObject
    column = own.ListColumns.Add() if own is not None else None
    beside = _range(sheet, top, right + 1, bottom, right + 1)
    try:
        beside.Value = extra
        if own is not None:
            fields = own.Sort.SortFields
            fields.Clear()
            fields.Add(Key=_range(sheet, top, key, bottom, key), SortOn=0, Order=order)
            own.Sort.Header = HAS_HEADER
            own.Sort.Apply()
            fields.Clear()
        else:
            _range(sheet, top, left, bottom, right + 1).Sort(
                Key1=sheet.Cells(top, key), Order1=order, Header=NO_HEADER
            )
        return tuple((row[0],) for row in _grid(beside))
    finally:
        if column is not None:
            column.Delete()
        else:
            beside.ClearContents()


def sort_table(table: Table, column: int, descending: bool) -> Callable[[Any], None]:
    """Sort the rows. Their old places go into the empty column beside the table for a moment, so
    that they can be put back exactly, with their colours."""
    sheet, name = table.sheet, str(table.sheet.Name)
    right = table.left + len(table.titles) - 1
    area = (table.top, table.left, table.top + len(table.rows) - 1, right)
    beside = _range(sheet, area[0] - 1, right + 1, area[2], right + 1)
    if any(not _blank(row[0]) for row in _grid(beside)):
        raise ToolError("Something stands right beside this table, so I can't sort it safely.")
    numbers = tuple((float(n),) for n in range(1, len(table.rows) + 1))
    order = DESCENDING if descending else ASCENDING
    places = _reorder(sheet, area, table.left + column, order, numbers)

    def back(workbook: Any) -> None:
        _reorder(workbook.Worksheets(name), area, right + 1, ASCENDING, places)

    return back


def fill(table: Table, columns: list[int], rows: list[int], colour: int) -> Callable[[Any], None]:
    """Colour cells, and remember what colour each of them had."""
    sheet, name = table.sheet, str(table.sheet.Name)
    named = [letters(table.left + column) for column in columns]
    before: list[tuple[str, int | None]] = []
    for area in _areas([f"{letter}{table.top + row}" for row in rows for letter in named]):
        cells = sheet.Range(area)
        if cells.Interior.ColorIndex == NO_FILL:
            before.append((area, None))
        else:
            for cell in area.split(","):
                inside = sheet.Range(cell).Interior
                none = inside.ColorIndex == NO_FILL
                before.append((cell, None if none else int(inside.Color)))
        cells.Interior.Color = colour

    def back(workbook: Any) -> None:
        same = workbook.Worksheets(name)
        for area, was in before:
            inside = same.Range(area).Interior
            if was is None:
                inside.ColorIndex = NO_FILL
            else:
                inside.Color = was

    return back


def _free_sheet_name(workbook: Any, wanted: str) -> str:
    names = {str(sheet.Name).casefold() for sheet in workbook.Sheets}
    base = _BAD_SHEET_NAME.sub(" ", wanted).strip()[:28] or "Totals"
    name, number = base, 2
    while name.casefold() in names:
        name, number = f"{base} {number}", number + 1
    return name


def add_totals(
    table: Table, title: str, titles: tuple[str, str], groups: list[tuple[str, float]], chart: str
) -> tuple[str, Callable[[Any], None]]:
    """A new sheet with a small table, and a chart of it. Your own sheet stays as it is."""
    workbook = table.sheet.Parent
    new = workbook.Worksheets.Add(After=table.sheet)
    new.Name = _free_sheet_name(workbook, title)
    name, last = str(new.Name), len(groups) + 1
    _range(new, 1, 1, last, 1).NumberFormat = "@"  # "2026-11" is a month here and not a date
    _range(new, 1, 1, last, 2).Value = (titles, *groups)
    new.Range("A1:B1").Font.Bold = True
    new.Columns("A:B").AutoFit()
    if chart != "table":
        shape = new.Shapes.AddChart2(-1, CHARTS[chart], 220, 15, 480, 300)
        shape.Chart.SetSourceData(_range(new, 1, 1, last, 2))
        shape.Chart.HasTitle = True
        shape.Chart.ChartTitle.Text = title
        if chart != "pie":
            shape.Chart.HasLegend = False

    def back(workbook: Any) -> None:
        application = workbook.Application
        alerts = application.DisplayAlerts
        application.DisplayAlerts = False  # "Do you want to delete this sheet?"
        try:
            workbook.Worksheets(name).Delete()
        finally:
            application.DisplayAlerts = alerts

    return name, back


# From the tools to Excel


def _on_table(path: str, work: Callable[[Any, Table], T]) -> T | None:
    """Do something with the table of a workbook. None when that is not open. An empty path means
    the workbook in front."""
    import pywintypes

    try:
        if path:
            workbook = _excel_workbook(Path(path)) or _by_name(path)
        else:
            open_ones = (excel.ActiveWorkbook for excel in _running_excels())
            workbook = next((book for book in open_ones if book is not None), None)
        if workbook is None:
            return None
        sheet = workbook.ActiveSheet
        active = workbook.Windows(1).ActiveCell if workbook.Windows.Count else None
        return work(workbook, read_table(sheet, active))
    except pywintypes.com_error as exc:
        raise ToolError(_excel_says(exc)) from exc


def _by_name(name: str) -> Any | None:
    """A workbook that was never saved, or lies in OneDrive, has no path on this laptop."""
    for excel in _running_excels():
        for workbook in excel.Workbooks:
            if str(workbook.FullName).casefold() == name.casefold():
                return workbook
    return None


def _excel_says(exc: Any) -> str:
    details = getattr(exc, "excepinfo", None)
    text = str(details[2]).strip() if details and details[2] else ""
    if getattr(exc, "hresult", 0) in (-2147418111, -2146777998):  # call rejected, or a cell is open
        return (
            "Excel is busy. Finish the cell you are typing in, or close its dialog, and ask again."
        )
    return f"Excel did not do that: {text or 'it gave no reason'}"


async def with_table(ctx: ToolContext, file: str, work: Callable[[Any, Table], T]) -> T:
    """The same, and a closed workbook is opened in Excel first."""

    def once() -> T | None:
        return _on_table(file, work)

    found = await run_com(once)
    if found is not None:
        return found
    if not file:
        raise ToolError("No workbook is open in Excel. Ask the user which spreadsheet they mean.")
    if Path(file).is_absolute():
        await asyncio.to_thread(os.startfile, file)  # type: ignore[attr-defined,unused-ignore]
        for _ in range(OPEN_WAIT_S * 2):
            await asyncio.sleep(0.5)
            found = await run_com(once)
            if found is not None:
                return found
    raise ToolError(f"{Path(file).name} did not open in Excel.")


def _book(workbook: Any) -> str:
    return str(workbook.FullName)


async def _which_file(ctx: ToolContext, spoken: str | None) -> str:
    """The path of the workbook that was named, or nothing for the one in front."""
    said = (spoken or "").strip()
    if not said or re.fullmatch(
        r"(?:this|the|my|it)(?: (?:sheet|spreadsheet|table|file))?", said, re.I
    ):
        return ""
    if "://" in said:
        return said
    if not Path(said).is_absolute() and (book := await run_com(_by_title, said)) is not None:
        return book
    check = ctx.services.files.guard.check(await find_sheet(ctx, said))
    if check.risk is Risk.BLOCKED:
        raise ToolError(check.reason or f"{check.path.name} is not allowed.")
    return str(check.path)


def _by_title(spoken: str) -> str | None:
    """An open workbook with this name."""
    said = normalize(re.sub(r"\b(?:my|the|sheet|spreadsheet|excel|file|workbook)\b", " ", spoken))
    for excel in _running_excels():
        for workbook in excel.Workbooks:
            if said and normalize(Path(str(workbook.Name)).stem) == said:
                return _book(workbook)
    return None


def _shown(path: str) -> str:
    return re.split(r"[\\/]", path)[-1]


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, timeout_s=60)
async def sheet_total(
    ctx: ToolContext,
    column: str,
    how: How = "sum",
    by: str = "",
    only: str = "",
    file: str = "",
) -> ToolResult:
    """Work something out from a spreadsheet: "what is the total of Amount", "how much did I spend
    on groceries", "the average by category". Changes nothing.

    Args:
        column: The column with the numbers. Empty if the user named none.
        how: How they come together.
        by: A column to group by, or "month" or "year".
        only: Only the rows that say this somewhere, for example "groceries".
        file: Only if the user names one. Otherwise it is the open sheet.
    """

    def work(workbook: Any, table: Table) -> ToolResult:
        at = table.column(column)
        rows = table.rows
        if only:
            rows = [row for row in rows if any(_same(cell, only) for cell in row)] or [
                row for row in rows if any(only.casefold() in _name(c).casefold() for c in row)
            ]
            if not rows:
                raise ToolError(f"No row says {only}.")
        part = Table(table.sheet, table.top, table.left, table.titles, rows)
        what = {"sum": "total", "average": "average", "count": "number"}.get(how, how)
        title = table.titles[at]
        data: dict[str, Any] = {"file": _shown(_book(workbook)), "column": title, "how": how}
        if by:
            _, groups = grouped(part, at, by, how)
            told = ", ".join(f"{name}: {said_number(n)}" for name, n in groups[:SAID_GROUPS])
            rest = len(groups) - SAID_GROUPS
            more = f", and {rest} more" if rest > 0 else ""
            return ToolResult.success(
                data={**data, "groups": [{"name": n, "value": v} for n, v in groups]},
                speech=f"The {what} of {title} by {by}: {told}{more}.",
            )
        value = work_out(part.values(at), how)
        about = f" for {only}" if only else ""
        return ToolResult.success(
            data={**data, "value": value, "rows": len(rows)},
            speech=f"The {what} of {title}{about} is {said_number(value)}.",
        )

    return await with_table(ctx, file, work)


@sheet_total.preparer
async def _prepare_total(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    path = await _which_file(ctx, args.get("file"))
    return Prepared(args={**args, "file": path}, summary=f"Work out {args['column']}")


async def _asked(ctx: ToolContext, args: dict[str, Any], say: Callable[[Table], str]) -> Prepared:
    """Look at the table before asking, so that a column that is not there is said at once, and
    so that the yes is for the workbook that was in front."""
    path = await _which_file(ctx, args.get("file"))
    book, what = await with_table(ctx, path, lambda workbook, table: (_book(workbook), say(table)))
    return Prepared(
        args={**args, "file": book},
        summary=f"{what} in {_shown(book)}",
        risk=Risk.CONFIRM,
        reason="it changes a spreadsheet of yours",
    )


@tool(risk=Risk.CONFIRM, sensitivity=Sensitivity.PRIVATE, timeout_s=90)
async def sheet_sort(
    ctx: ToolContext, column: str, descending: bool = False, file: str = ""
) -> ToolResult:
    """Sort the rows of a spreadsheet in Excel by one column: "sort by amount, highest first".

    Args:
        column: The title of the column to sort by.
        descending: True for highest, newest, or Z first.
        file: Only if the user names one. Otherwise it is the open sheet.
    """

    def work(workbook: Any, table: Table) -> ToolResult:
        at = table.column(column)
        back = sort_table(table, at, descending)
        _remember(Change(_book(workbook), "the sorting", back))
        order = "from high to low" if descending else "from low to high"
        return ToolResult.success(
            data={"file": _shown(_book(workbook)), "rows": len(table.rows)},
            speech=f"Sorted {len(table.rows)} rows by {table.titles[at]}, {order}. {NOT_SAVED}",
        )

    return await with_table(ctx, file, work)


@sheet_sort.preparer
async def _prepare_sort(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    order = ", highest first" if args.get("descending") else ""

    def say(table: Table) -> str:
        title = table.titles[table.column(args["column"])]
        return f"Sort {len(table.rows)} rows by {title}{order}"

    return await _asked(ctx, args, say)


@tool(risk=Risk.CONFIRM, sensitivity=Sensitivity.PRIVATE, timeout_s=90)
async def sheet_highlight(
    ctx: ToolContext,
    which: Which,
    column: str = "",
    value: str = "",
    colour: Literal["yellow", "red", "green", "blue", "orange"] = "yellow",
    file: str = "",
) -> ToolResult:
    """Colour cells of one column in Excel: "highlight the duplicates in Name", "mark amounts
    above 500 in red", "show where Planned and Actual are different".

    Args:
        which: Which cells.
        column: The title of the column. Leave it out for rows that are there twice.
        value: The number or text to compare with; how many for highest and lowest; the title of
            the other column for different.
        colour: The colour, if the user named one.
        file: Only if the user names one. Otherwise it is the open sheet.
    """

    def work(workbook: Any, table: Table) -> ToolResult:
        columns, rows, one = marks(table, column, which, value)
        where = f" in {table.titles[columns[0]]}" if one == "cell" else ""
        if not rows:
            return ToolResult.success(
                data={"marked": 0},
                speech=f"There are none{where}, so I changed nothing.",
            )
        if len(rows) * len(columns) > MAX_MARKED:
            count = len(rows) * len(columns)
            raise ToolError(f"That is {count} cells. I colour up to {MAX_MARKED}.")
        back = fill(table, columns, rows, COLOURS[colour])
        _remember(Change(_book(workbook), "the colour", back))
        cells = f"1 {one}" if len(rows) == 1 else f"{len(rows)} {one}s"
        return ToolResult.success(
            data={"file": _shown(_book(workbook)), "marked": len(rows)},
            speech=f"Coloured {cells}{where} {colour}. {NOT_SAVED}",
        )

    return await with_table(ctx, file, work)


@sheet_highlight.preparer
async def _prepare_highlight(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    def say(table: Table) -> str:
        value = args.get("value") or ""
        columns, rows, one = marks(table, args.get("column") or "", args["which"], value)
        what = " ".join(part for part in (args["which"], args.get("value") or "") if part)
        colour = args.get("colour") or "yellow"
        where = f" in {table.titles[columns[0]]}" if one == "cell" else ""
        return f"Colour {len(rows)} {one}s{where} {colour} ({what})"

    return await _asked(ctx, args, say)


@tool(risk=Risk.CONFIRM, sensitivity=Sensitivity.PRIVATE, timeout_s=90)
async def sheet_chart(
    ctx: ToolContext,
    values: str,
    by: str,
    kind: Chart = "column",
    how: How = "sum",
    file: str = "",
) -> ToolResult:
    """Make a chart, or a table of totals, from a spreadsheet in Excel, on a new sheet: "a pie
    chart of amount by category", "a table of hours per person".

    Args:
        values: The title of the column with the numbers.
        by: The column to group by, or "month" or "year".
        kind: The kind of chart, or "table" for the totals alone.
        how: How the numbers of one group come together.
        file: Only if the user names one. Otherwise it is the open sheet.
    """

    def work(workbook: Any, table: Table) -> ToolResult:
        at = table.column(values)
        group, found = grouped(table, at, by, how)
        title = f"{table.titles[at]} by {group}"
        name, back = add_totals(table, title, (group, table.titles[at]), found, kind)
        _remember(Change(_book(workbook), f"the sheet {name}", back))
        what = "a table" if kind == "table" else f"a {kind} chart"
        csv = _book(workbook).casefold().endswith(".csv")
        keep = "Save it as an Excel workbook to keep it: a csv file can't." if csv else NOT_SAVED
        return ToolResult.success(
            data={"sheet": name, "groups": [{"name": n, "value": v} for n, v in found]},
            speech=f"Made {what} of {title} on a new sheet. {keep}",
        )

    return await with_table(ctx, file, work)


@sheet_chart.preparer
async def _prepare_chart(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    def say(table: Table) -> str:
        at = table.column(args["values"])
        group, _ = grouped(table, at, args["by"], args.get("how") or "sum")
        kind = args.get("kind") or "column"
        what = "a table" if kind == "table" else f"a {kind} chart"
        return f"Make {what} of {table.titles[at]} by {group} on a new sheet"

    return await _asked(ctx, args, say)


@tool(risk=Risk.CONFIRM, sensitivity=Sensitivity.PRIVATE, timeout_s=60)
async def undo_sheet(ctx: ToolContext) -> ToolResult:
    """Take back the last thing Jarvis did in Excel: a sorting, a colour, or a chart."""
    change = _last
    if change is None:
        return ToolResult.failure("There is nothing in Excel to take back.")

    def work(workbook: Any, table: Table) -> bool:
        change.back(workbook)
        return True

    if await run_com(_on_table, change.workbook, work) is None:
        return ToolResult.failure(f"{_shown(change.workbook)} is not open any more.")
    _remember(None)
    return ToolResult.success(speech=f"I took back {change.what} in {_shown(change.workbook)}.")


@undo_sheet.preparer
async def _prepare_undo(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    if _last is None:
        raise ToolError("There is nothing in Excel to take back.")
    summary = f"Take back {_last.what} in {_shown(_last.workbook)}"
    return Prepared(args={}, summary=summary, risk=Risk.CONFIRM, reason="it changes a spreadsheet")
