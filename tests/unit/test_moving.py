"""Moving, renaming, and grouping files, and putting them back (ADR-157), in a temporary folder."""

from __future__ import annotations

import os
import time
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from jarvis.core.filing import filing_call
from jarvis.tools.base import ToolError
from jarvis.tools.files import moving, selection
from jarvis.tools.files.moving import _WHEN, _since, clean_name, free_name, new_name
from tests.conftest import FakeChannel, FakeDesktop, Harness, MakeApp, reply

DOWNLOADS = {
    "march bill.pdf": b"1",
    "april bill.pdf": b"2",
    "cat.jpg": b"3",
    "Screenshot 2026-12-01.png": b"4",
    "song.mp3": b"5",
    "movie.crdownload": b"6",
    "game.lnk": b"7",
    "my secret.txt": b"8",
}


def fill(root: Path) -> Path:
    downloads = root / "Downloads"
    (root / "Documents" / "Trips").mkdir(parents=True)
    downloads.mkdir()
    for name, data in DOWNLOADS.items():
        (downloads / name).write_bytes(data)
    (root / "Documents" / "Resume.docx").write_bytes(b"cv")
    return downloads


def names(folder: Path) -> set[str]:
    return {path.name for path in folder.iterdir()}


@pytest.fixture
def places(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Windows' own folders, inside the test's allowed folder."""

    def place(guard: Any, spoken: str) -> Path | None:
        name = spoken.casefold().removeprefix("my ").removeprefix("the ").removesuffix(" folder")
        found = guard.roots[0] / name.capitalize()
        return found if name in ("documents", "downloads", "desktop") else None

    monkeypatch.setattr(moving, "known_place", place)
    monkeypatch.setattr(selection, "explorer_windows", dict)


def ready(make_app: MakeApp, yes: bool = True) -> tuple[Harness, Path]:
    h = make_app([reply("The model.")] * 4, channel=FakeChannel(confirm=yes))
    return h, fill(h.files_root)


@pytest.mark.parametrize(
    ("said", "tool", "args"),
    [
        (
            "move my resume to Documents",
            "move_files",
            {"files": ["my resume"], "to": "Documents"},
        ),
        (
            "put all the PDFs in Downloads into a folder called Bills",
            "move_files",
            {"files": ["all the PDFs in Downloads"], "to": "a folder called Bills"},
        ),
        (
            "move the screenshots on my desktop to the Pictures folder",
            "move_files",
            {"files": ["the screenshots on my desktop"], "to": "the Pictures folder"},
        ),
        ("move it to the desktop", "move_files", {"files": ["it"], "to": "the desktop"}),
        ("rename report.docx to Final", "rename_file", {"file": "report.docx", "name": "Final"}),
        (
            "make a new folder called Trips on my desktop",
            "make_folder",
            {"name": "Trips", "where": "my desktop"},
        ),
        ("create a folder called Tax 2026", "make_folder", {"name": "Tax 2026"}),
        ("tidy up my downloads", "sort_files", {"folder": "my downloads", "by": "kind"}),
        (
            "sort my downloads folder by month",
            "sort_files",
            {"folder": "my downloads folder", "by": "month"},
        ),
        ("put the files back", "undo_files", {}),
        ("undo the last move", "undo_files", {}),
        # Not about files
        ("move Milk to Done", None, None),
        ("put Notepad on the left", None, None),
        ("move this window to the desktop", None, None),
        ("rename this tab to Work", None, None),
        ("rename the sheet to March", None, None),
        ("put some music on", None, None),
        ("add milk to my shopping list", None, None),
        ("sort the list by name", None, None),
        ("move the meeting to 5", None, None),
        ("put it on the other screen", None, None),
    ],
)
def test_what_is_a_request_about_files(said: str, tool: str | None, args: Any) -> None:
    assert filing_call(said) == ((tool, args) if tool else None)


async def test_a_file_moves_after_a_yes_and_comes_back(make_app: MakeApp, places: None) -> None:
    h, downloads = ready(make_app)
    result = await h.app.agent.run_turn("move march bill.pdf to Documents")
    assert "Moved march bill.pdf to Documents" in result.text
    assert "Move march bill.pdf from Downloads to Documents" in h.channel.requests[0].summary
    assert (h.files_root / "Documents" / "march bill.pdf").read_bytes() == b"1"
    back = await h.app.agent.run_turn("undo that")
    assert "Put march bill.pdf back" in back.text
    assert names(downloads) == set(DOWNLOADS)


async def test_no_means_that_nothing_moves(make_app: MakeApp, places: None) -> None:
    h, downloads = ready(make_app, yes=False)
    await h.app.agent.run_turn("put all the PDFs in Downloads into a folder called Bills")
    assert len(h.channel.requests) == 1
    assert names(downloads) == set(DOWNLOADS)


async def test_a_kind_of_file_goes_into_a_new_folder(make_app: MakeApp, places: None) -> None:
    h, downloads = ready(make_app)
    await h.app.agent.run_turn("put all the PDFs in Downloads into a folder called Bills")
    assert names(downloads / "Bills") == {"march bill.pdf", "april bill.pdf"}
    asked = h.channel.requests[0].summary
    assert "2 files from Downloads to a new folder Bills in Downloads" in asked
    await h.app.agent.run_turn("put the files back")
    assert names(downloads) == set(DOWNLOADS)  # and the folder is gone again


async def test_files_by_what_their_names_say(make_app: MakeApp, places: None) -> None:
    h, _ = ready(make_app)
    await h.app.agent.run_turn("move all bills in Downloads to the Trips folder")
    trips = h.files_root / "Documents" / "Trips"
    assert names(trips) == {"march bill.pdf", "april bill.pdf"}


async def test_nothing_is_overwritten(make_app: MakeApp, places: None) -> None:
    h, downloads = ready(make_app)
    (h.files_root / "Documents" / "cat.jpg").write_bytes(b"another cat")
    await h.app.agent.run_turn("move cat.jpg in Downloads to Documents")
    if not (h.files_root / "Documents" / "cat (2).jpg").exists():  # said with its full path
        await h.app.agent.run_turn(f"move {downloads / 'cat.jpg'} to Documents")
    assert (h.files_root / "Documents" / "cat.jpg").read_bytes() == b"another cat"
    assert (h.files_root / "Documents" / "cat (2).jpg").read_bytes() == b"3"


async def test_a_folder_is_tidied_up_by_kind(make_app: MakeApp, places: None) -> None:
    h, downloads = ready(make_app)
    result = await h.app.agent.run_turn("tidy up my downloads")
    assert "Sorted 5 files in Downloads" in result.text
    assert names(downloads / "Pictures") == {"cat.jpg", "Screenshot 2026-12-01.png"}
    assert names(downloads / "Documents") == {"march bill.pdf", "april bill.pdf"}
    # what is unfinished, a shortcut, or looks like a secret stays
    assert {"movie.crdownload", "game.lnk", "my secret.txt"} <= names(downloads)
    await h.app.agent.run_turn("undo that")
    assert names(downloads) == set(DOWNLOADS)


async def test_renaming_keeps_the_kind_of_file(make_app: MakeApp, places: None) -> None:
    h, _ = ready(make_app)
    await h.app.agent.run_turn("rename Resume.docx to Resume 2027")
    assert "Resume 2027.docx" in names(h.files_root / "Documents")


async def test_making_a_folder_needs_no_yes(make_app: MakeApp, places: None) -> None:
    h, _ = ready(make_app)
    result = await h.app.agent.run_turn("make a folder called Goa in Documents")
    assert (h.files_root / "Documents" / "Goa").is_dir()
    assert "Made the folder Goa in Documents" in result.text
    assert h.channel.requests == []


async def test_the_selected_files_are_meant(
    make_app: MakeApp, places: None, desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, downloads = ready(make_app)
    window = desktop.add("Downloads", "explorer", "CabinetWClass")
    chosen = [str(downloads / "cat.jpg"), str(downloads / "song.mp3")]
    monkeypatch.setattr(
        selection, "explorer_windows", lambda: {window.hwnd: (str(downloads), chosen)}
    )
    await h.app.agent.run_turn("move the selected files to the Trips folder")
    assert names(h.files_root / "Documents" / "Trips") == {"cat.jpg", "song.mp3"}


@pytest.mark.parametrize(
    "said",
    [
        "move my secret.txt to Documents",
        "move C:/Windows/win.ini to Documents",
        "move march bill.pdf to C:/Windows",
    ],
)
async def test_the_folder_guard_holds_on_both_ends(
    make_app: MakeApp, places: None, said: str
) -> None:
    h, downloads = ready(make_app)
    tool_args = {"files": [said.split(" to ")[0][5:]], "to": said.split(" to ")[1]}
    h.llm._script = [reply("", ("move_files", tool_args)), reply("Not allowed.")]
    await h.app.agent.run_turn("please file this away as I said")
    assert h.channel.requests == []
    assert names(downloads) == set(DOWNLOADS)


async def test_main_folders_stay_where_they_are(make_app: MakeApp, places: None) -> None:
    h, _ = ready(make_app)
    call = ("move_files", {"files": [str(h.files_root)], "to": "Documents"})
    h.llm._script = [reply("", call), reply("It stays.")]
    await h.app.agent.run_turn("please file this away as I said")
    assert h.channel.requests == []


async def test_a_file_in_use_stays_and_is_named(
    make_app: MakeApp, places: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, downloads = ready(make_app)
    real = os.rename

    def rename(source: Path, target: Path) -> None:
        if Path(source).name == "march bill.pdf":
            raise PermissionError(13, "in use", str(source), 32)
        real(source, target)

    monkeypatch.setattr(os, "rename", rename)
    result = await h.app.agent.run_turn("put all the PDFs in Downloads into a folder called Bills")
    assert "march bill.pdf is open in another program" in result.text
    assert names(downloads / "Bills") == {"april bill.pdf"}
    monkeypatch.setattr(os, "rename", real)
    await h.app.agent.run_turn("undo that")  # only what went comes back
    assert names(downloads) == set(DOWNLOADS)


async def test_the_index_knows_the_new_place(make_app: MakeApp, places: None) -> None:
    h, _ = ready(make_app)
    files = h.app.services.files
    assert (await files.search("march bill"))[0].path.endswith("Downloads\\march bill.pdf")
    await h.app.agent.run_turn("move march bill.pdf to Documents")
    assert (await files.search("march bill"))[0].path.endswith("Documents\\march bill.pdf")


def test_names_that_windows_accepts() -> None:
    assert clean_name("meeting notes dot txt") == "meeting notes.txt"
    for bad in ("a/b", "con", "what?", "  "):
        with pytest.raises(ToolError):
            clean_name(bad)


def test_a_new_name_does_not_convert_a_file(tmp_path: Path) -> None:
    path = tmp_path / "report.docx"
    path.write_bytes(b"x")
    assert new_name(path, "Version 2.1") == "Version 2.1.docx"
    assert new_name(path, "Final.docx") == "Final.docx"
    with pytest.raises(ToolError, match="does not turn it into"):
        new_name(path, "report.pdf")


def test_a_name_that_is_taken_gets_a_number(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_bytes(b"x")
    assert free_name(tmp_path / "a.txt").name == "a (2).txt"
    assert free_name(tmp_path / "a.txt", [tmp_path / "a (2).txt"]).name == "a (3).txt"


@pytest.mark.parametrize(
    ("said", "yes", "no"),
    [
        ("from last month", date(2026, 11, 3), date(2026, 12, 1)),
        ("from this week", date(2026, 12, 28), date(2026, 12, 27)),
        ("older than two months", date(2026, 10, 1), date(2026, 12, 1)),
        ("from yesterday", date(2026, 12, 28), date(2026, 12, 29)),
        ("from last year", date(2025, 5, 5), date(2026, 5, 5)),
    ],
)
def test_the_time_that_was_said(said: str, yes: date, no: date) -> None:
    match = _WHEN.search(said)
    assert match is not None
    fits = _since(match, date(2026, 12, 29))
    assert fits(yes)
    assert not fits(no)


async def test_only_old_files_go(make_app: MakeApp, places: None) -> None:
    h, downloads = ready(make_app)
    old = time.time() - 100 * 86400
    os.utime(downloads / "cat.jpg", (old, old))
    said = "move the pictures in Downloads older than two months to the Trips folder"
    await h.app.agent.run_turn(said)
    assert names(h.files_root / "Documents" / "Trips") == {"cat.jpg"}
