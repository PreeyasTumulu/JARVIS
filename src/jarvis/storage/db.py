"""SQLite connection, schema migrations (tracked with PRAGMA user_version), and recovery from a
damaged file (moved aside untouched, readable rows copied into a fresh database)."""

from __future__ import annotations

import logging
import os
import sqlite3
import stat
import threading
import time
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager, suppress
from datetime import datetime
from pathlib import Path
from typing import Any

from jarvis.core.plain_text import whole_all

log = logging.getLogger(__name__)

# Append new migrations to the end. Never edit one that has shipped.
CHECK_WAIT_S = 5.0  # for another Jarvis to finish writing, before looking at the file

MIGRATIONS: list[str] = [
    # 1: preferences, command history, audit log
    """
    CREATE TABLE preferences (
        key TEXT PRIMARY KEY,
        value_json TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );

    CREATE TABLE command_history (
        id INTEGER PRIMARY KEY,
        ts TEXT NOT NULL,
        session_id TEXT NOT NULL,
        turn_id TEXT NOT NULL UNIQUE,
        source TEXT NOT NULL,
        input_text TEXT NOT NULL,
        response_text TEXT,
        status TEXT NOT NULL,
        model TEXT,
        iterations INTEGER NOT NULL DEFAULT 0,
        latency_ms INTEGER
    );

    CREATE TABLE audit_log (
        id INTEGER PRIMARY KEY,
        ts TEXT NOT NULL,
        session_id TEXT NOT NULL,
        turn_id TEXT NOT NULL,
        call_id TEXT,
        tool TEXT NOT NULL,
        args_json TEXT,
        risk TEXT,
        decision TEXT NOT NULL,
        confirmed_via TEXT,
        ok INTEGER NOT NULL,
        result_json TEXT,
        error TEXT,
        duration_ms INTEGER
    );

    CREATE INDEX idx_audit_ts ON audit_log (ts);
    CREATE INDEX idx_audit_turn ON audit_log (turn_id);
    CREATE INDEX idx_history_ts ON command_history (ts);
    """,
    # 2: per-stage timings (stt_ms, llm_ms, first_tool_ms, turn_ms, ...) as JSON
    """
    ALTER TABLE command_history ADD COLUMN timings_json TEXT;
    """,
    # 3: persistent app and file indexes
    """
    CREATE TABLE app_index (
        normalized TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        kind TEXT NOT NULL,
        target TEXT NOT NULL,
        exe TEXT
    );

    CREATE TABLE file_index (
        path TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        normalized TEXT NOT NULL,
        is_dir INTEGER NOT NULL,
        size INTEGER NOT NULL,
        modified REAL NOT NULL
    );

    CREATE TABLE index_meta (
        name TEXT PRIMARY KEY,
        built_at TEXT NOT NULL,
        item_count INTEGER NOT NULL
    );
    """,
    # 4: data API cache, and timers and reminders
    """
    CREATE TABLE api_cache (
        key TEXT PRIMARY KEY,
        value_json TEXT NOT NULL,
        fetched_at REAL NOT NULL,
        expires_at REAL NOT NULL
    );

    CREATE TABLE reminders (
        id INTEGER PRIMARY KEY,
        kind TEXT NOT NULL,
        message TEXT NOT NULL,
        due_at REAL NOT NULL,
        created_at REAL NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        fired_at REAL
    );

    CREATE INDEX idx_reminders_due ON reminders (status, due_at);
    """,
    # 5: contacts and their spoken aliases (an alias may name several people on purpose)
    """
    CREATE TABLE contacts (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        name_key TEXT NOT NULL UNIQUE,
        phone TEXT NOT NULL,
        notes TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    );

    CREATE TABLE contact_aliases (
        alias_key TEXT NOT NULL,
        alias TEXT NOT NULL,
        contact_id INTEGER NOT NULL REFERENCES contacts (id) ON DELETE CASCADE,
        PRIMARY KEY (alias_key, contact_id)
    );
    """,
    # 6: notifications from allowed apps (private; deleted after notifications.keep_days)
    """
    CREATE TABLE notifications (
        id INTEGER PRIMARY KEY,
        win_id INTEGER NOT NULL,
        app_id TEXT NOT NULL,
        app TEXT NOT NULL,
        title TEXT NOT NULL,
        body TEXT NOT NULL,
        created_at TEXT NOT NULL,
        seen_at TEXT NOT NULL,
        read_at TEXT,
        UNIQUE (app_id, win_id, created_at)
    );

    CREATE INDEX idx_notifications_created ON notifications (created_at);
    """,
    # 7: things the user asked Jarvis to remember, and cloud requests counted per day
    """
    CREATE TABLE memories (
        id INTEGER PRIMARY KEY,
        text TEXT NOT NULL,
        created_at TEXT NOT NULL
    );

    CREATE TABLE cloud_usage (
        day TEXT NOT NULL,
        provider TEXT NOT NULL,
        requests INTEGER NOT NULL DEFAULT 0,
        prompt_tokens INTEGER NOT NULL DEFAULT 0,
        completion_tokens INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (day, provider)
    );
    """,
    # 8: vectors for searching memories and past commands by meaning (Phase 14)
    """
    CREATE TABLE embeddings (
        kind TEXT NOT NULL,
        ref_id INTEGER NOT NULL,
        model TEXT NOT NULL,
        vector BLOB NOT NULL,
        PRIMARY KEY (kind, ref_id, model)
    );
    """,
    # 9: which router stage answered each turn and made each call (Phase 24, ADR-083)
    """
    ALTER TABLE command_history ADD COLUMN handled_by TEXT;
    ALTER TABLE audit_log ADD COLUMN handled_by TEXT;
    ALTER TABLE memories ADD COLUMN kind TEXT NOT NULL DEFAULT 'user';
    """,
    # 10: scheduled app actions ("close Spotify in 20 minutes", Phase 26, ADR-087)
    """
    ALTER TABLE reminders ADD COLUMN action_json TEXT;
    """,
    # 11: email addresses in the contact book (Phase 48, ADR-159); a phone may be missing then
    """
    ALTER TABLE contacts ADD COLUMN email TEXT NOT NULL DEFAULT '';
    """,
    # 12: names WhatsApp showed on this PC, and what a misheard name turned out to be (ADR-169)
    """
    CREATE TABLE known_names (
        name_key TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        seen_at REAL NOT NULL,
        used_at REAL NOT NULL DEFAULT 0
    );

    CREATE TABLE heard_names (
        heard_key TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        learned_at REAL NOT NULL
    );
    """,
]


def statements(script: str) -> Iterator[str]:
    """A script one statement at a time (executescript would end the transaction around it)."""
    statement = ""
    for line in script.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            yield statement
            statement = ""
    if statement.strip():
        yield statement


class Database:
    """One SQLite connection shared by the event loop and worker threads.

    Statements go through `execute` / `executemany` (each holds the lock), and multi-statement
    changes use `transaction()`, so background indexing can write while the agent keeps working.
    """

    def __init__(self, path: Path | str) -> None:
        self.path = path
        self.recovered_from: Path | None = None  # set when a damaged file was moved aside
        self.journal_mode = "memory"
        self.lock = threading.RLock()
        self._reindexed = False
        if isinstance(path, Path):
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.is_file() and not os.access(path, os.W_OK):
                path.chmod(stat.S_IREAD | stat.S_IWRITE)  # put back from a read-only copy
            if path.exists() and not healthy(path):
                self.recovered_from = set_aside(path)
        self._open()
        try:
            self.migrate()
        except sqlite3.DatabaseError as exc:
            if not isinstance(path, Path) or self.recovered_from or _code(exc) not in _NOT_OURS:
                raise
            # SQLite can read it, and it is not what Jarvis left there.
            self.conn.close()
            self.recovered_from = set_aside(path)
            self._open()
            self.migrate()
        if self.recovered_from is not None:
            saved = salvage(self.recovered_from, self)
            log.warning(
                "Jarvis's database was damaged. It was moved to %s and a new one was started; "
                "%s rows were copied over. Indexes rebuild themselves.",
                self.recovered_from,
                sum(saved.values()),
            )

    def _open(self) -> None:
        # Autocommit mode; multi-statement changes use explicit transactions.
        self.conn = sqlite3.connect(str(self.path), isolation_level=None, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        if str(self.path) != ":memory:":
            self.journal_mode = self._set_journal_mode()
        self.conn.execute("PRAGMA foreign_keys=ON")
        # Deleted text is overwritten, not just unlinked.
        self.conn.execute("PRAGMA secure_delete=ON")

    def _set_journal_mode(self) -> str:
        """WAL where it is safe, the rollback journal where SQLite has the WAL-reset bug.

        SQLite 3.7.0 to 3.51.2 can corrupt a WAL database when two connections (here, two
        Jarvis processes, such as the one started at login and `jarvis ask`) write or
        checkpoint at the same instant. That damaged jarvis.db twice (ADR-048). The rollback
        journal is not affected. Switching needs the file to itself, so if another Jarvis
        holds it open, the mode it has stays until the next start.
        """
        wanted = "wal" if wal_is_safe(sqlite3.sqlite_version_info) else "delete"
        mode = "the mode it has"
        ends = time.monotonic() + CHECK_WAIT_S
        # SQLite does not wait by itself for this one. While another Jarvis has the journal open it
        # says "locked", or on Windows "disk I/O error", because the file cannot be deleted. If
        # the disk is really broken, the next statement says so.
        while True:
            try:
                row = self.conn.execute(f"PRAGMA journal_mode={wanted}").fetchone()
                mode = str(row[0]).lower()
                break
            except sqlite3.OperationalError:
                if time.monotonic() > ends:
                    break
                time.sleep(0.02)
        if mode != wanted:
            log.warning("Could not switch the database to %s mode; it stays in %s", wanted, mode)
        return mode

    @property
    def version(self) -> int:
        row = self.conn.execute("PRAGMA user_version").fetchone()
        return int(row[0])

    def migrate(self) -> None:
        """One step at a time, each looked at again once nobody else can write: two Jarvises
        started together (at login and by hand) both find a step missing, and only one does it."""
        while self.version < len(MIGRATIONS):
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                number = self.version + 1
                if number <= len(MIGRATIONS):
                    for statement in statements(MIGRATIONS[number - 1]):
                        self.conn.execute(statement)
                    self.conn.execute(f"PRAGMA user_version = {number}")
                self.conn.execute("COMMIT")
            except BaseException:
                self._roll_back()
                raise

    def execute(self, sql: str, params: Sequence[Any] = ()) -> list[sqlite3.Row]:
        with self.lock:
            try:
                return self.conn.execute(sql, params).fetchall()
            except UnicodeEncodeError:  # half an emoji, from a title that Windows cut
                return self.conn.execute(sql, whole_all(list(params))).fetchall()
            except sqlite3.DatabaseError as exc:
                if not self._mended(exc):
                    raise
                return self.conn.execute(sql, params).fetchall()

    def _mended(self, exc: sqlite3.DatabaseError) -> bool:
        """A bad spot that the check at the start does not see: text that is no text any more, or
        an index without one of its rows, which is made again from the table. Worth one more try."""
        if "Could not decode" in str(exc):
            self.conn.text_factory = _readable
            return True
        if _code(exc) != sqlite3.SQLITE_CORRUPT or self._reindexed:
            return False
        self._reindexed = True
        log.warning("The database has a bad spot; making its indexes again", exc_info=exc)
        self.conn.execute("REINDEX")
        return True

    def executemany(self, sql: str, rows: Iterable[Sequence[Any]]) -> None:
        with self.lock:
            self.conn.executemany(sql, rows)

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """All of it or nothing, also when the saving itself fails: a virus scanner or a backup
        that reads the file is enough for "database is locked". A transaction left open then takes
        everything along that is written after it."""
        with self.lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                yield self.conn
                self.conn.execute("COMMIT")
            except BaseException:
                self._roll_back()
                raise

    def _roll_back(self) -> None:
        if self.conn.in_transaction:  # SQLite may have done it already, when the disk is full
            self.conn.execute("ROLLBACK")

    def close(self) -> None:
        with self.lock:
            self.conn.close()


def wal_is_safe(version: tuple[int, int, int]) -> bool:
    """Whether this SQLite has the WAL-reset fix (3.51.3, or the backports 3.50.7 and 3.44.6)."""
    return (
        version >= (3, 51, 3)
        or (3, 50, 7) <= version < (3, 51, 0)
        or (3, 44, 6) <= version < (3, 45, 0)
    )


# What is worth copying out of a damaged database. The rest (REBUILT) comes back by itself.
SALVAGE_TABLES = (
    "preferences",
    "command_history",
    "audit_log",
    "reminders",
    "contacts",
    "contact_aliases",
    "notifications",
    "memories",
    "cloud_usage",
    "known_names",
    "heard_names",
)
REBUILT = ("app_index", "file_index", "index_meta", "api_cache", "embeddings")
# The second when SQLite's own message quotes the damaged part.
_BROKEN = (sqlite3.DatabaseError, UnicodeDecodeError)
_NOT_OURS = (sqlite3.SQLITE_ERROR, sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB)


def _code(exc: sqlite3.Error) -> int:
    return int(getattr(exc, "sqlite_errorcode", 0)) & 0xFF


def _busy(exc: sqlite3.Error) -> bool:
    """Someone else is using the database right now, and nothing is wrong with it."""
    return _code(exc) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


def _readable(raw: bytes) -> str:
    return raw.decode("utf-8", "replace")


def healthy(path: Path) -> bool:
    """Whether SQLite can read every page of the file (a quick check takes milliseconds).

    One that another Jarvis is writing to right now is busy, not damaged."""
    try:
        conn = sqlite3.connect(str(path), timeout=CHECK_WAIT_S)
        try:
            return bool(conn.execute("PRAGMA quick_check(1)").fetchone()[0] == "ok")
        finally:
            conn.close()
    except sqlite3.OperationalError as exc:
        return _busy(exc)
    except _BROKEN:
        return False


def set_aside(path: Path) -> Path:
    """Rename a damaged database (and its WAL files) out of the way, untouched."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = path.with_name(f"{path.name}.corrupt-{stamp}")
    for suffix in ("", "-wal", "-shm"):
        source = Path(f"{path}{suffix}")
        if source.exists():
            source.replace(Path(f"{target}{suffix}"))
    return target


def salvage(broken: Path, db: Database) -> dict[str, int]:
    """Copy every row that can still be read from a damaged database into a fresh one."""
    saved: dict[str, int] = {}
    try:
        old = sqlite3.connect(f"file:{broken.as_posix()}?mode=ro", uri=True)
    except sqlite3.DatabaseError:
        return saved
    old.text_factory = _readable
    try:
        with suppress(*_BROKEN):
            old.execute("PRAGMA writable_schema=ON")  # also reads a file that was cut short
        for table in SALVAGE_TABLES:
            with db.transaction():  # one write to the disk for each table, not for each row
                saved[table] = _copy_rows(old, db, table)
    finally:
        old.close()
    return saved


def _copy_rows(old: sqlite3.Connection, db: Database, table: str) -> int:
    columns = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
    copied = 0
    try:
        cursor = old.execute(f"SELECT * FROM {table}")
        names = [name for name in (d[0] for d in cursor.description) if name in columns]
        insert = (
            f"INSERT OR IGNORE INTO {table} ({', '.join(names)}) "
            f"VALUES ({', '.join('?' for _ in names)})"
        )
        positions = [i for i, d in enumerate(cursor.description) if d[0] in columns]
        for row in cursor:  # one by one, so that the last good row before a hole is kept too
            db.execute(insert, [row[i] for i in positions])
            copied += 1
    except _BROKEN as exc:
        log.warning("Stopped copying %s after %d rows: %s", table, copied, exc)
    return copied
