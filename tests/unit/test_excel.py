"""Totals, sorting, highlighting, and charts in Excel (ADR-158). The rules and the arithmetic run
everywhere; the last tests need the real Excel, hidden and with a scratch workbook (-m excel)."""

from __future__ import annotations

import gc
from collections.abc import Callable, Iterator
from datetime import datetime
from typing import Any

import pytest

from jarvis.core.spreadsheets import sheet_call
from jarvis.tools.base import ToolError
from jarvis.tools.office import excel
from jarvis.tools.office.excel import Table, grouped, table_in, to_mark, work_out
from tests.conftest import FakeChannel, FakeDesktop, Harness, MakeApp, reply

GRID: list[list[Any]] = [
    ["My budget 2026", None, None, None],
    ["Date", "Category", "Amount", "Planned"],
    [datetime(2026, 11, 3), "Food", 450.0, 400.0],
    [datetime(2026, 11, 9), "Rent", 12000.0, 12000.0],
    [datetime(2026, 12, 1), "food", 300.5, 350.0],
    [datetime(2026, 12, 5), "Travel", 900.0, 1000.0],
    [datetime(2026, 12, 24), "Gifts", None, 1500.0],
    ["Total", None, 13650.5, None],
]


def the_table() -> Table:
    table = table_in(None, GRID, 1, 1)
    assert table is not None
    return table


def total(column: str, **more: str) -> tuple[str, dict[str, Any]]:
    return "sheet_total", {"column": column, "how": "sum", **more}


def mark(column: str, which: str, **more: str) -> tuple[str, dict[str, Any]]:
    return "sheet_highlight", {"column": column, "which": which, **more}


def chart(values: str, by: str, kind: str) -> tuple[str, dict[str, Any]]:
    return "sheet_chart", {"values": values, "by": by, "kind": kind}


@pytest.mark.parametrize(
    ("said", "call"),
    [
        ("what's the total of amount", total("amount")),
        ("what is the total amount by category", total("amount", by="category")),
        ("what is the average price", ("sheet_total", {"column": "price", "how": "average"})),
        ("add up the hours column", total("hours")),
        ("how much did I spend on groceries", ("sheet_total", {"column": "", "only": "groceries"})),
        ("sort by amount", ("sheet_sort", {"column": "amount", "descending": False})),
        (
            "sort this sheet by date, newest first",
            ("sheet_sort", {"column": "date", "descending": True}),
        ),
        ("sort the rows by name a to z", ("sheet_sort", {"column": "name", "descending": False})),
        (
            "sort the table by amount from high to low",
            ("sheet_sort", {"column": "amount", "descending": True}),
        ),
        ("highlight the duplicates in name", mark("name", "duplicates")),
        ("mark the duplicate rows in this sheet", mark("", "duplicates")),
        ("highlight the duplicates in red", mark("", "duplicates", colour="red")),
        ("highlight amounts above 500 in red", mark("amounts", "above", value="500", colour="red")),
        ("mark every amount that is less than 100", mark("amount", "below", value="100")),
        ("highlight the top 3 amounts", mark("amounts", "highest", value="3")),
        ("highlight the lowest price", mark("price", "lowest")),
        (
            "highlight the rows where amount is more than 500",
            mark("amount", "above", value="500"),
        ),
        (
            "mark the row where the name is ravi in yellow",
            mark("name", "equal", value="ravi", colour="yellow"),
        ),
        ("colour the empty cells in phone yellow", mark("phone", "empty", colour="yellow")),
        ("highlight the empty cells in the phone column", mark("phone", "empty")),
        (
            "highlight where status is paid in green",
            mark("status", "equal", value="paid", colour="green"),
        ),
        ("highlight where planned and actual differ", mark("planned", "different", value="actual")),
        ("compare planned and amount", mark("planned", "different", value="amount")),
        ("make a pie chart of amount by category", chart("amount", "category", "pie")),
        ("chart the sales by month", chart("sales", "month", "line")),
        ("create a bar graph of hours per person", chart("hours", "person", "bar")),
        ("make a pivot table of amount by category", chart("amount", "category", "table")),
        (
            "put this excel table in order of price",
            ("sheet_sort", {"column": "price", "descending": False}),
        ),
        (
            "put it in order of date, newest first",
            ("sheet_sort", {"column": "date", "descending": True}),
        ),
        ("put the kettle on", None),
        ("sort my downloads", None),
        ("mark Bread as important", None),
        ("what's the weather", None),
        ("play the top song", None),
    ],
)  # fmt: skip
def test_what_is_asked_of_a_sheet(said: str, call: Any) -> None:
    found = sheet_call(said)
    assert (found[0] if found else None) == call
    assert found is None or found[1] is any(word in said for word in ("sheet", "pivot", "excel"))


def test_a_sheet_that_is_named() -> None:
    call = sheet_call("sort by amount in my budget sheet")
    assert call == (
        ("sheet_sort", {"column": "amount", "descending": False, "file": "my budget sheet"}),
        True,
    )


def test_the_table_without_its_heading_and_its_totals() -> None:
    table = the_table()
    assert table.titles == ["Date", "Category", "Amount", "Planned"]
    assert (table.top, len(table.rows)) == (3, 5)
    assert table_in(None, [["a note", None], ["another", None]], 1, 1) is None


@pytest.mark.parametrize(
    ("said", "column"),
    [("amount", 2), ("the Amounts column", 2), ("column B", 1), ("categories", 1), ("dates", 0)],
)
def test_a_column_is_found_by_what_people_call_it(said: str, column: int) -> None:
    assert the_table().column(said) == column


def test_a_column_that_is_not_there_is_not_guessed() -> None:
    with pytest.raises(ToolError, match="The columns are: Date, Category, Amount, Planned"):
        the_table().column("salary")


def test_the_arithmetic() -> None:
    table = the_table()
    assert work_out(table.values(2), "sum") == 13650.5
    assert work_out(table.values(2), "average") == 13650.5 / 4  # an empty cell is not a zero
    assert work_out(table.values(1), "count") == 5
    assert work_out(["Rs. 450", "1,200", "n/a"], "sum") == 1650
    assert grouped(table, 2, "category", "sum") == (
        "Category",
        [("Rent", 12000.0), ("Travel", 900.0), ("Food", 750.5)],  # "Food" and "food" are one
    )
    assert grouped(table, 2, "month", "sum") == (
        "Month",
        [("2026-11", 12450.0), ("2026-12", 1200.5)],
    )


def test_rows_that_are_there_twice() -> None:
    table = the_table()
    assert excel.marks(table, "", "duplicates", "") == ([0, 1, 2, 3], [], "row")
    table.rows.append([str(cell).upper() if cell == "Rent" else cell for cell in table.rows[1]])
    assert excel.marks(table, "", "duplicates", "")[1] == [1, 5]
    assert excel.marks(table, "category", "duplicates", "")[::2] == ([1], "cell")


def test_which_cells_are_marked() -> None:
    table = the_table()
    assert to_mark(table, 1, "duplicates", "") == [0, 2]
    assert to_mark(table, 2, "empty", "") == [4]
    assert to_mark(table, 2, "above", "400") == [0, 1, 3]
    assert to_mark(table, 2, "highest", "2") == [1, 3]
    assert to_mark(table, 2, "different", "planned") == [0, 2, 3, 4]
    assert to_mark(table, 1, "equal", "rent") == [1]
    with pytest.raises(ToolError, match="which number"):
        to_mark(table, 2, "above", "")


class Book:
    FullName = "C:\\Sheets\\budget.xlsx"


@pytest.fixture
def in_excel(monkeypatch: pytest.MonkeyPatch, desktop: FakeDesktop) -> list[str]:
    """Excel is in front with the table above. What is changed there is written down."""
    did: list[str] = []
    desktop.add("budget.xlsx - Excel", "EXCEL.EXE")

    def on_table(path: str, work: Callable[[Any, Table], Any]) -> Any:
        return work(Book(), the_table()) if path in ("", Book.FullName) else None

    def changes(what: str) -> Callable[..., Any]:
        def change(table: Table, *args: Any) -> Any:
            did.append(f"{what} {args}")
            return lambda workbook: did.append(f"{what} taken back")

        return change

    monkeypatch.setattr(excel, "_on_table", on_table)
    monkeypatch.setattr(excel, "_by_title", lambda spoken: None)
    monkeypatch.setattr(excel, "sort_table", changes("sort"))
    monkeypatch.setattr(excel, "fill", changes("fill"))
    monkeypatch.setattr(excel, "_last", None)
    return did


def talk(make_app: MakeApp, yes: bool = True) -> Harness:
    return make_app([reply("The model.")] * 4, channel=FakeChannel(confirm=yes))


async def test_a_question_changes_nothing_and_needs_no_yes(
    make_app: MakeApp, in_excel: list[str]
) -> None:
    h = talk(make_app)
    result = await h.app.agent.run_turn("what's the total of amount")
    assert result.text == "The total of Amount is 13,650.5."
    spent = await h.app.agent.run_turn("how much did I spend on food")
    assert spent.text == "The total of Amount for food is 750.5."
    assert h.channel.requests == []


async def test_sorting_asks_and_can_be_taken_back(make_app: MakeApp, in_excel: list[str]) -> None:
    h = talk(make_app)
    result = await h.app.agent.run_turn("sort by amount, highest first")
    assert h.channel.requests[0].summary == ("Sort 5 rows by Amount, highest first in budget.xlsx")
    assert "It is not saved yet" in result.text
    back = await h.app.agent.run_turn("undo that")
    assert back.text == "I took back the sorting in budget.xlsx."
    assert in_excel == ["sort (2, True)", "sort taken back"]


async def test_a_no_changes_nothing(make_app: MakeApp, in_excel: list[str]) -> None:
    h = talk(make_app, yes=False)
    await h.app.agent.run_turn("highlight amounts above 400 in red")
    assert "Colour 3 cells in Amount red (above 400)" in h.channel.requests[0].summary
    assert in_excel == []


async def test_a_wrong_column_is_said_before_any_question(
    make_app: MakeApp, in_excel: list[str]
) -> None:
    h = talk(make_app)
    await h.app.agent.run_turn("sort by salary")
    assert h.channel.requests == []
    assert in_excel == []


async def test_sort_by_amount_means_nothing_in_another_window(
    make_app: MakeApp, in_excel: list[str], desktop: FakeDesktop
) -> None:
    desktop.windows.clear()
    desktop.add("Mug shop - Brave", "brave.exe")
    result = await talk(make_app).app.agent.run_turn("sort by amount")
    assert result.handled_by == "agent"


# With the real Excel


@pytest.fixture
def book() -> Iterator[Any]:
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    app = win32com.client.DispatchEx("Excel.Application")  # its own process, never yours
    app.DisplayAlerts = False
    try:
        yield app.Workbooks.Add()
    finally:
        for workbook in list(app.Workbooks):
            workbook.Close(SaveChanges=False)
        app.Quit()
        del app
        gc.collect()


def looks(sheet: Any) -> tuple[Any, list[int]]:
    colours = [int(sheet.Cells(r, c).Interior.Color) for r in range(1, 9) for c in range(1, 8)]
    return sheet.Range("A1:H9").Formula, colours


@pytest.mark.excel
def test_excel_sorts_colours_and_draws_and_takes_it_back(book: Any) -> None:
    sheet = book.ActiveSheet
    sheet.Range("A1:D8").Value = tuple(tuple(row) for row in GRID)
    sheet.Range("C8").Formula = "=SUM(C3:C7)"
    sheet.Range("G3").Value = "beside it"
    sheet.Range("B4").Interior.Color = 255
    before = looks(sheet)
    table = excel.read_table(sheet, sheet.Range("C4"))
    back = excel.sort_table(table, 2, True)
    amounts = [row[0] for row in sheet.Range("C3:C7").Value]
    assert amounts == [12000.0, 900.0, 450.0, 300.5, None]
    assert int(sheet.Range("B3").Interior.Color) == 255  # the colour went with its row
    back(book)
    assert looks(sheet) == before
    back = excel.fill(table, [1, 2], [0, 1, 2], excel.COLOURS["yellow"])
    assert int(sheet.Range("B4").Interior.Color) == excel.COLOURS["yellow"]
    back(book)
    assert looks(sheet) == before
    group, found = grouped(table, 2, "category", "sum")
    name, back = excel.add_totals(table, "Amount by Category", (group, "Amount"), found, "pie")
    drawn = book.Worksheets(name).ChartObjects(1).Chart
    assert (drawn.ChartType, drawn.SeriesCollection(1).Values) == (5, (12000.0, 900.0, 750.5))
    back(book)
    assert (book.Worksheets.Count, looks(sheet)) == (1, before)


@pytest.mark.excel
def test_a_table_of_excels_own_keeps_its_titles(book: Any) -> None:
    sheet = book.ActiveSheet
    sheet.Range("B2:C5").Value = (("Name", "Age"), ("Asha", 31), ("Ravi", 25), ("Meera", 40))
    sheet.Range("F4").Value = "further right"
    own = sheet.ListObjects.Add(1, sheet.Range("B2:C5"), None, 1)
    before = (looks(sheet), own.Range.Address)
    back = excel.sort_table(excel.read_table(sheet, sheet.Range("B3")), 1, False)
    rows = sheet.Range("B2:C5").Value
    assert rows == (("Name", "Age"), ("Ravi", 25), ("Asha", 31), ("Meera", 40))
    back(book)
    assert (looks(sheet), own.Range.Address) == before
