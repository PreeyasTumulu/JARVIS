"""Work in a window that is open, in words that no rule lists (core/open_windows.py, ADR-156)."""

from __future__ import annotations

import json

import pytest

from jarvis.core.open_windows import names_of, work_in
from tests.conftest import FakeDesktop, MakeApp, reply

PRACTICE = names_of("Practice", "Practice.exe", "Practice")
NOTEPAD = names_of("Notepad", "notepad.exe", "list.txt - Notepad")
WORD = names_of("Word", "WINWORD.EXE", "Report.docx - Word")
SETTINGS = names_of("Settings", "SystemSettings.exe", "Settings")
EXCEL = names_of("Excel", "EXCEL.EXE", "Budget.xlsx - Excel")
BRAVE = names_of("Brave", "brave.exe", "Mug shop - Brave")
SPOTIFY = names_of("Spotify", "Spotify.exe", "Spotify Free")
WHATSAPP = names_of("WhatsApp", "WhatsApp.Root.exe", "WhatsApp")
FILES = names_of("File Explorer", "explorer.exe", "Downloads - File Explorer")
OPEN = [PRACTICE, NOTEPAD, WORD, SETTINGS, EXCEL, BRAVE, SPOTIFY, WHATSAPP, FILES]


@pytest.mark.parametrize(
    ("said", "app", "task"),
    [
        # Named first: what comes after it is the work, whatever the verb
        ("in Practice, zoom in to 200%", "Practice", "zoom in to 200%"),
        ("in Practice zoom in to 200%", "Practice", "zoom in to 200%"),  # speech has no commas
        ("in the practice app, dark please", "Practice", "dark"),
        ("in notepad, hide the status bar", "Notepad", "hide the status bar"),
        ("in Word, make everything double spaced", "Word", "make everything double spaced"),
        ("in Settings, get rid of the lock screen ads", "Settings", None),
        ("in Excel, freeze the top line", "Excel", "freeze the top line"),
        # Named last, or in the middle: the whole sentence is the work
        ("mute the sounds in Practice", "Practice", None),
        ("undo my last three changes in Word", "Word", None),
        ("Practice, bigger text", "Practice", None),
        ("in Word, make this heading blue", "Word", "make this heading blue"),
        ("in Practice, I want bigger text, make it Large", "Practice", None),
        ("open the Reviews tab in Practice", "Practice", None),
        ("add a line for tomorrow to notepad", "Notepad", None),
        ("switch Practice to Hindi", "Practice", None),
        ("give Practice a darker look", "Practice", None),
    ],
)
def test_a_window_that_is_named(said: str, app: str, task: str | None) -> None:
    found = work_in(said, OPEN)
    assert found is not None
    assert found[0] == app
    assert found[1] == (task or found[1])
    assert task or found[1] in said


@pytest.mark.parametrize(
    "said",
    [
        "on this page, my city is Chennai",
        "get me the red mug on this page, with express delivery",
        "my card should not be saved on this site",
        "leave the phone number empty in this form",
    ],
)
def test_this_page_is_the_window_in_front(said: str) -> None:
    assert work_in(said, [BRAVE, PRACTICE]) == ("Brave", said)
    assert work_in(said, [WHATSAPP, BRAVE]) is None  # there it is a chat, with tools of its own


@pytest.mark.parametrize(
    "said",
    [
        # Questions, and things to read
        "what does it say in notepad",
        "in notepad, what is the last line",
        "read the text in notepad",
        "is dark mode on in Practice?",
        "summarize the report in Word",
        "what's the price on this page",
        "on this page, which mug is the cheapest",
        "find the return policy on this page",
        # Other work that happens to name a window
        "remind me to finish the report in Word",
        "message Ravi that the list is in notepad",
        "every time I open Practice, turn on dark mode",
        "send this to Ravi on this page",
        # What was said before is needed, and only the model knows it
        "do that in notepad",
        "put it in notepad",
        "in Practice, turn that off again",
        "work in Word for me",
        "do the same thing on this page",
        # The window itself
        "put Practice on the left half of the screen",
        "bring Practice to the front",
        "close Practice without saving",
        "go back to Practice",
        "open my list in notepad",
        "run the numbers in Excel",
        "commit my changes in Practice",
        "is Practice still running",
        # Apps with tools of their own
        "in Spotify, something calm for the evening",
        "tell Amma I'm late in WhatsApp",
        "in WhatsApp, answer Ravi with a yes",
        "in Brave, get me the cricket score",
        "in Excel, add a row with groceries and 450",
        # One text: the model writes it, and no plan is needed
        "write a poem about rain in notepad",
        "in notepad, write a poem about rain",
        # A word, not a window
        "practice makes perfect",
        "set my settings back",
        "in a word, no",
        "word of the day",
        "it is cold in here",
        "add milk to my shopping list",
        "in ten minutes, turn on the lights",
    ],
)
def test_what_is_no_work_in_a_window(said: str) -> None:
    assert work_in(said, OPEN) is None


def test_a_window_named_like_a_folder_or_a_mailbox_is_no_app() -> None:
    folder = names_of("Downloads", "someviewer.exe", "Downloads")
    assert work_in("clean up the mess in downloads", [folder]) is None
    assert work_in("in Downloads, tidy the list", [folder]) == ("Downloads", "tidy the list")


async def test_it_goes_to_the_task_runner_without_the_model(
    make_app: MakeApp, desktop: FakeDesktop
) -> None:
    desktop.add("Practice", "Practice.exe")
    h = make_app([reply('{"steps": [{"do": "stuck", "say": "no menu"}]}')] * 6)
    await h.app.agent.run_turn("can you mute the sounds in Practice, please")
    (row,) = [row for row in h.audit() if row["tool"] == "operate_app"]
    assert json.loads(row["args_json"])["task"] == "mute the sounds in Practice"


async def test_a_window_that_is_not_open_is_the_models_work(
    make_app: MakeApp, desktop: FakeDesktop
) -> None:
    desktop.add("Notepad", "notepad.exe")
    h = make_app([reply("Practice is not open.")])
    result = await h.app.agent.run_turn("mute the sounds in Practice")
    assert result.text == "Practice is not open."
