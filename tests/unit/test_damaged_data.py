"""Whatever happened to jarvis.db, Jarvis starts, and what can be read is kept (storage/db.py)."""

from __future__ import annotations

import random
import sqlite3
import stat
from collections.abc import Callable
from pathlib import Path

import pytest

from jarvis.storage.db import MIGRATIONS, REBUILT, SALVAGE_TABLES, Database
from jarvis.storage.repositories import AuditEntry, AuditLog, Preferences

ROWS = 400


@pytest.fixture(scope="module")
def good(tmp_path_factory: pytest.TempPathFactory) -> bytes:
    path = tmp_path_factory.mktemp("good") / "jarvis.db"
    db = Database(path)
    with db.transaction():
        for i in range(ROWS):
            Preferences(db).set(f"key {i}", "a value of some length")
            AuditLog(db).record(AuditEntry("s", f"t{i}", "tool", "allowed", True, result="x" * 300))
    db.close()
    return path.read_bytes()


def count(db: Database, table: str = "preferences") -> int:
    return int(db.execute(f"SELECT COUNT(*) FROM {table}")[0][0])


def works(path: Path) -> tuple[int, bool]:
    """It opens, it takes a new row, and nothing is wrong with it. (rows, was it repaired)"""
    db = Database(path)
    try:
        kept = count(db)
        Preferences(db).set(f"new {kept}", True)
        assert count(db) == kept + 1
        assert db.version >= len(MIGRATIONS)
        return kept, db.recovered_from is not None
    finally:
        db.close()


def test_every_table_is_saved_or_comes_back_by_itself() -> None:
    db = Database(":memory:")
    tables = {
        row[0]
        for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        if not row[0].startswith("sqlite_")
    }
    assert tables == {*SALVAGE_TABLES, *REBUILT}
    db.close()


@pytest.mark.parametrize(
    ("harm", "kept", "repaired"),
    [
        (lambda data: b"", 0, False),
        (lambda data: b"S", 0, True),
        (lambda data: b"this is a letter to a friend\n" * 400, 0, True),
        (lambda data: bytes(100) + data[100:], 0, True),
        (lambda data: data[: len(data) // 2], 1, True),
        (lambda data: data[: len(data) * 9 // 10], ROWS // 2, True),
    ],
    ids=["empty", "one letter", "a text", "no header", "half", "most"],
)
def test_a_broken_file(
    tmp_path: Path, good: bytes, harm: Callable[[bytes], bytes], kept: int, repaired: bool
) -> None:
    path = tmp_path / "jarvis.db"
    path.write_bytes(harm(good))
    rows, mended = works(path)
    assert rows >= kept
    assert mended is repaired
    assert works(path) == (rows + 1, False)  # and the next start finds nothing wrong


@pytest.mark.parametrize("seed", range(12))
def test_random_damage_never_stops_a_start(tmp_path: Path, good: bytes, seed: int) -> None:
    rng = random.Random(seed)
    data = bytearray(good)
    for _ in range(rng.choice([1, 20, 200])):
        at = rng.randrange(len(data) - 16)
        data[at : at + 16] = rng.randbytes(16)
    path = tmp_path / "jarvis.db"
    path.write_bytes(data)
    works(path)


def test_a_read_only_copy_is_taken_back(tmp_path: Path, good: bytes) -> None:
    path = tmp_path / "jarvis.db"
    path.write_bytes(good)
    path.chmod(stat.S_IREAD)
    assert works(path) == (ROWS, False)


def test_a_database_that_is_not_what_jarvis_left_there(tmp_path: Path) -> None:
    path = tmp_path / "jarvis.db"
    other = sqlite3.connect(path)
    other.execute("CREATE TABLE preferences (something_else TEXT)")
    other.close()
    assert works(path) == (0, True)
    moved = [one.name for one in tmp_path.glob("jarvis.db.corrupt-*")]
    assert len([name for name in moved if not name.endswith(("-wal", "-shm"))]) == 1


def test_a_newer_jarvis_was_here(tmp_path: Path, good: bytes) -> None:
    path = tmp_path / "jarvis.db"
    path.write_bytes(good)
    newer = sqlite3.connect(path)
    newer.execute(f"PRAGMA user_version = {len(MIGRATIONS) + 2}")
    newer.close()
    assert works(path) == (ROWS, False)


def test_text_that_is_no_text_any_more_can_still_be_read(tmp_path: Path, good: bytes) -> None:
    path = tmp_path / "jarvis.db"
    path.write_bytes(good.replace(b"a value of some", b"a \xff\xfelue of some"))
    db = Database(path)
    assert Preferences(db).get("key 7") == "a \ufffd\ufffdlue of some length"
    db.close()


def test_an_index_without_its_row_is_made_again(tmp_path: Path, good: bytes) -> None:
    """The check at the start does not look at indexes. Deleting such a row fails for ever."""
    path = tmp_path / "jarvis.db"
    path.write_bytes(good)

    def schema(sql: str, values: tuple[object, ...] = ()) -> list[tuple[object, ...]]:
        raw = sqlite3.connect(path, isolation_level=None)
        raw.execute("PRAGMA writable_schema=ON")
        rows = raw.execute(sql, values).fetchall()
        raw.close()
        return rows

    (index,) = schema("SELECT * FROM sqlite_master WHERE name = 'idx_audit_ts'")
    schema("DELETE FROM sqlite_master WHERE name = 'idx_audit_ts'")
    schema("UPDATE audit_log SET ts = 'later' WHERE turn_id = 't7'")  # the index does not see this
    schema("INSERT INTO sqlite_master VALUES (?, ?, ?, ?, ?)", index)
    db = Database(path)
    assert db.recovered_from is None
    db.execute("DELETE FROM audit_log WHERE turn_id = 't7'")
    assert count(db, "audit_log") == ROWS - 1
    assert db._reindexed
    assert db.execute("PRAGMA integrity_check(1)")[0][0] == "ok"
    db.close()


def test_saving_that_fails_takes_nothing_else_along(tmp_path: Path) -> None:
    """A backup or a virus scanner reads the file just when Jarvis saves."""
    path = tmp_path / "jarvis.db"
    db = Database(path)
    db.conn.execute("PRAGMA journal_mode = DELETE")  # the one where a reader is enough for it
    db.conn.execute("PRAGMA busy_timeout = 50")
    prefs = Preferences(db)
    prefs.set("before", 1)

    def save(name: str) -> None:
        with db.transaction() as conn:
            conn.execute("INSERT INTO preferences VALUES (?, '1', 'now')", (name,))

    with sqlite3.connect(path, isolation_level=None) as other:
        other.execute("BEGIN")
        other.execute("SELECT COUNT(*) FROM preferences").fetchone()
        for _ in range(2):
            with pytest.raises(sqlite3.OperationalError, match="database is locked"):
                save("meanwhile")
        other.execute("COMMIT")
    other.close()
    save("after")
    prefs.set("later", 1)
    db.close()
    again = Database(path)  # what was written after it must really be in the file
    assert {row[0] for row in again.execute("SELECT key FROM preferences")} == {
        "before",
        "after",
        "later",
    }
    again.close()
