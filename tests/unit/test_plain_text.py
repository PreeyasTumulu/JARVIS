"""Half an emoji, and codes that steer a terminal (core/plain_text.py)."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from rich.console import Console

from jarvis.config import FilesSettings, ProviderSettings
from jarvis.console import ConsoleRenderer
from jarvis.core.events import AssistantMessage
from jarvis.core.plain_text import printable, whole, whole_all
from jarvis.llm.client import LLMClient
from jarvis.storage.db import Database
from jarvis.storage.repositories import AuditEntry, AuditLog
from tests.conftest import MakeApp, reply

HALF = "Cats \ud83d"  # a title that Windows cut in the middle of an emoji


def test_halves_go_and_whole_ones_stay() -> None:
    assert whole(HALF) == "Cats "
    assert whole("\udc31 \U0001f431 ok") == " \U0001f431 ok"
    assert whole_all({HALF: [HALF, {"n": 1, "t": (HALF,)}]}) == {
        "Cats ": ["Cats ", {"n": 1, "t": (HALF,)}]
    }
    same = "नोटपैड खोलो, café \U0001f431"
    assert whole(same) is same


def test_printable_keeps_lines_and_drops_codes() -> None:
    assert printable("a\r\nb\tc\x1b]52;c;AAAA\x07\x9b31md\x00") == "a\nb\tc]52;c;AAAA31md"


def test_the_database_takes_them() -> None:
    db = Database(":memory:")
    AuditLog(db).record(
        AuditEntry("s", "t", "list_windows", "allowed", True, args={"name": HALF}, result=[HALF])
    )
    (row,) = AuditLog(db).recent(5)
    assert json.loads(row["result_json"]) == ["Cats "]
    db.close()


@pytest.mark.parametrize("text", [f"what is {HALF}", "what is\x1b[31m this\x00"])
async def test_a_command_with_them_is_answered_and_remembered(make_app: MakeApp, text: str) -> None:
    h = make_app([reply(f"It is {HALF}.")])
    result = await h.app.agent.run_turn(text)
    assert result.text.startswith("It is")
    (row,) = h.app.history.recent()
    assert row["input_text"].isprintable()


def test_no_model_gets_half_an_emoji() -> None:
    client = LLMClient(ProviderSettings(base_url="http://127.0.0.1:1/v1", model="m"))
    asked = client._kwargs([{"role": "tool", "content": HALF}], None)["messages"]
    assert asked == [{"role": "tool", "content": "Cats "}]


def test_a_reply_cannot_steer_the_terminal() -> None:
    out = io.StringIO()
    render = ConsoleRenderer(Console(file=out, force_terminal=False, width=200))
    render(AssistantMessage("t", f"Hi \x1b]52;c;ZXZpbA==\x07 [bold]{HALF}[/bold]"))
    shown = out.getvalue()
    assert not {"\x1b", "\x07"} & set(shown)
    assert "[bold]Cats [/bold]" in shown


def test_a_file_name_that_cannot_be_stored_is_left_out(tmp_path: Path) -> None:
    from jarvis.tools.files.guard import FileGuard
    from jarvis.tools.files.index import FileIndex

    try:
        (tmp_path / f"{HALF}.txt").write_text("x", "utf-8")
    except (OSError, UnicodeError):
        pytest.skip("this file system takes no such name")
    (tmp_path / "cats.txt").write_text("x", "utf-8")
    db, cfg = Database(":memory:"), FilesSettings()
    index = FileIndex(db, FileGuard(cfg, roots=[tmp_path]), cfg)
    index._save(index._scan())
    assert [row[0] for row in db.execute("SELECT name FROM file_index")] == ["cats.txt"]
    db.close()
