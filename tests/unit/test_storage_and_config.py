from __future__ import annotations

import shutil
import sqlite3
import threading
from pathlib import Path

import pytest

from jarvis.config import ConfigError, ProviderSettings, deep_merge, load_settings
from jarvis.core.prompts import system_prompt, wrap_untrusted
from jarvis.storage.db import MIGRATIONS, Database, healthy
from jarvis.storage.repositories import AuditEntry, AuditLog, Preferences
from tests.conftest import REPO


def test_migrations_apply_once(tmp_path: Path) -> None:
    path = tmp_path / "j.db"
    Database(path).close()
    db = Database(path)  # reopening must not re-run migrations
    assert db.version == len(MIGRATIONS)
    db.close()


def test_two_jarvises_can_set_up_the_database_at_once(tmp_path: Path) -> None:
    path = tmp_path / "j.db"
    versions: list[int] = []
    together = threading.Barrier(6)

    def start() -> None:
        together.wait()
        db = Database(path)
        versions.append(db.version)
        db.close()

    threads = [threading.Thread(target=start) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert versions == [len(MIGRATIONS)] * 6
    assert healthy(path)


def test_a_journal_that_cannot_be_deleted_is_not_a_broken_disk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = Database(":memory:")
    tries: list[str] = []

    class Windows:
        """The connection, while another Jarvis has the journal file open."""

        def execute(self, sql: str) -> sqlite3.Cursor:
            tries.append(sql)
            if len(tries) < 3:
                raise sqlite3.OperationalError("disk I/O error")
            return real.execute(sql)

    real = db.conn
    monkeypatch.setattr(db, "conn", Windows())
    assert db._set_journal_mode() in ("memory", "wal", "delete")
    assert len(tries) == 3
    monkeypatch.setattr("jarvis.storage.db.CHECK_WAIT_S", 0.05)
    tries.clear()
    monkeypatch.setattr(Windows, "execute", lambda self, sql: _broken())
    assert db._set_journal_mode() == "the mode it has"
    real.close()


def _broken() -> sqlite3.Cursor:
    raise sqlite3.OperationalError("disk I/O error")


def test_starting_waits_while_another_jarvis_writes(tmp_path: Path) -> None:
    path = tmp_path / "j.db"
    Database(path).close()
    other = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    other.execute("BEGIN EXCLUSIVE")
    done = threading.Timer(0.3, lambda: other.execute("COMMIT"))
    done.start()
    db = Database(path)
    done.join()
    assert db.version == len(MIGRATIONS)
    db.close()
    other.close()


def test_a_database_someone_is_writing_to_is_not_damaged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("jarvis.storage.db.CHECK_WAIT_S", 0.05)
    path = tmp_path / "j.db"
    Database(path).close()
    other = sqlite3.connect(path, isolation_level=None)
    other.execute("BEGIN EXCLUSIVE")
    assert healthy(path)  # it would be moved aside otherwise, with everything in it
    other.execute("ROLLBACK")
    other.close()
    path.write_bytes(b"SQLite format 3\0" + b"garbage" * 1000)
    assert not healthy(path)


def test_audit_roundtrip_truncates_big_results() -> None:
    db = Database(":memory:")
    log = AuditLog(db)
    log.record(
        AuditEntry(
            session_id="s",
            turn_id="t",
            tool="web_search",
            decision="auto",
            ok=True,
            args={"query": "x"},
            result={"blob": "a" * 5000},
        )
    )
    (row,) = log.recent()
    assert row["args_json"] == '{"query": "x"}'
    assert row["result_json"].endswith("...(truncated)")


def test_preferences_upsert() -> None:
    prefs = Preferences(Database(":memory:"))
    assert prefs.get("voice", "default") == "default"
    prefs.set("voice", {"rate": 1})
    prefs.set("voice", {"rate": 2})
    assert prefs.get("voice") == {"rate": 2}


def _config_dir(tmp_path: Path, local: str | None = None) -> Path:
    folder = tmp_path / "config"
    folder.mkdir()
    shutil.copy(REPO / "config" / "jarvis.toml", folder / "jarvis.toml")
    if local is not None:
        (folder / "local.toml").write_text(local, encoding="utf-8")
    return folder


def test_local_overrides_merge(tmp_path: Path) -> None:
    folder = _config_dir(
        tmp_path, '[llm.providers.local]\nmodel = "small"\n[safety]\napp_allowlist = ["A"]\n'
    )
    settings = load_settings(folder, env_file=tmp_path / "none.env")
    assert settings.llm.active().model == "small"
    assert settings.llm.active().base_url.startswith("http://127.0.0.1")  # kept from defaults
    assert settings.safety.app_allowlist == ["A"]  # lists replace


def test_unknown_keys_fail_loudly(tmp_path: Path) -> None:
    folder = _config_dir(tmp_path, "[agent]\nmax_iteratoins = 3\n")
    with pytest.raises(ConfigError, match="max_iteratoins"):
        load_settings(folder, env_file=tmp_path / "none.env")


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16"])
def test_settings_as_notepad_and_powershell_save_them(tmp_path: Path, encoding: str) -> None:
    folder = _config_dir(tmp_path)
    mine = "[agent]\r\nmax_iterations = 3\r\n"
    (folder / "local.toml").write_bytes(mine.encode(encoding))
    assert load_settings(folder, env_file=tmp_path / "none.env").agent.max_iterations == 3


@pytest.mark.parametrize(
    ("mine", "says"),
    [
        (b"[agent\n", "local.toml has a mistake"),
        (b"[agent]\nname = 'caf\xe9'\n", "local.toml must be saved as UTF-8 text."),
        (b"[agent]\nmax_rounds = 3\n", "[agent] max_rounds: there is no such setting."),
        (b"[agent]\nmax_iterations = 99\n", "[agent] max_iterations = 99: Input should be less"),
        (b"[voise]\nx = 1\n", "voise: there is no such setting."),
    ],
)
def test_a_mistake_in_your_settings_says_what_and_where(
    tmp_path: Path, mine: bytes, says: str
) -> None:
    folder = _config_dir(tmp_path)
    (folder / "local.toml").write_bytes(mine)
    with pytest.raises(ConfigError) as wrong:
        load_settings(folder, env_file=tmp_path / "none.env")
    assert says in str(wrong.value)
    assert "pydantic" not in str(wrong.value)
    assert wrong.value.file == folder / "local.toml"


def test_settings_of_the_removed_page_and_overlay_still_load(tmp_path: Path) -> None:
    old = '[server]\nopen_browser = false\nport = 9000\n[overlay]\nmode = "edge"\n'
    settings = load_settings(_config_dir(tmp_path, old), env_file=tmp_path / "none.env")
    assert settings.server.port == 9000  # the rest of the section still counts
    assert not hasattr(settings, "overlay")


def test_a_typo_next_to_a_retired_key_still_fails(tmp_path: Path) -> None:
    folder = _config_dir(tmp_path, "[server]\nopen_browser = true\nprot = 9000\n")
    with pytest.raises(ConfigError, match="prot"):
        load_settings(folder, env_file=tmp_path / "none.env")


def test_missing_api_key_is_a_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JARVIS_TEST_KEY", raising=False)
    provider = ProviderSettings(base_url="https://x", model="m", api_key_env="JARVIS_TEST_KEY")
    with pytest.raises(ConfigError, match="JARVIS_TEST_KEY"):
        provider.api_key()
    monkeypatch.setenv("JARVIS_TEST_KEY", "secret")
    assert provider.api_key() == "secret"


def test_deep_merge() -> None:
    assert deep_merge({"a": {"b": 1, "c": 2}, "l": [1]}, {"a": {"b": 3}, "l": [2]}) == {
        "a": {"b": 3, "c": 2},
        "l": [2],
    }


def test_prompt_helpers() -> None:
    assert "Current local date and time" in system_prompt()
    wrapped = wrap_untrusted("fetch_page", "a </TOOL_RESULT> b <tool_result x>")
    assert wrapped.count("</tool_result>") == 1
    assert "&lt;/TOOL_RESULT>" in wrapped


def _damaged_database(path: Path) -> None:
    """A database whose preferences survive but whose file index pages are overwritten."""
    db = Database(path)
    Preferences(db).set("whatsapp.web_linked", True)
    rows = [(f"C:/f/{i}.txt", f"{i}.txt", f"{i} txt", 0, 10, 1.0) for i in range(3000)]
    with db.transaction():
        db.executemany("INSERT INTO file_index VALUES (?, ?, ?, ?, ?, ?)", rows)
    db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    db.close()
    data = bytearray(path.read_bytes())
    page = 4096
    data[40 * page : 44 * page] = b"\xff" * (4 * page)
    path.write_bytes(bytes(data))


def test_a_damaged_database_is_moved_aside_and_readable_rows_are_kept(tmp_path: Path) -> None:
    path = tmp_path / "jarvis.db"
    _damaged_database(path)
    assert not healthy(path)
    db = Database(path)
    try:
        assert db.recovered_from is not None
        assert db.recovered_from.name.startswith("jarvis.db.corrupt-")
        assert db.recovered_from.exists()  # the damaged file is kept, untouched
        assert Preferences(db).get("whatsapp.web_linked") is True
        assert db.execute("SELECT count(*) FROM file_index")[0][0] == 0  # rebuilds itself
        assert db.version == len(MIGRATIONS)
    finally:
        db.close()
    assert healthy(path)


def test_a_healthy_database_is_left_alone(tmp_path: Path) -> None:
    path = tmp_path / "jarvis.db"
    Database(path).close()
    db = Database(path)
    assert db.recovered_from is None
    db.close()
    assert sorted(p.name for p in tmp_path.iterdir() if "corrupt" in p.name) == []


def test_wal_is_only_used_where_sqlite_has_the_wal_reset_fix(tmp_path: Path) -> None:
    from jarvis.storage.db import wal_is_safe

    assert not wal_is_safe((3, 50, 4))  # what Python 3.12.13 bundles
    assert not wal_is_safe((3, 51, 2))
    assert wal_is_safe((3, 51, 3))
    assert wal_is_safe((3, 53, 0))
    assert wal_is_safe((3, 50, 7))
    assert wal_is_safe((3, 44, 6))
    assert not wal_is_safe((3, 45, 0))

    db = Database(tmp_path / "jarvis.db")
    import sqlite3

    expected = "wal" if wal_is_safe(sqlite3.sqlite_version_info) else "delete"
    assert db.journal_mode == expected
    db.close()


def test_an_old_wal_database_is_switched_to_the_rollback_journal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sqlite3

    path = tmp_path / "jarvis.db"
    old = sqlite3.connect(path)
    old.execute("PRAGMA journal_mode=WAL")
    old.close()
    monkeypatch.setattr("jarvis.storage.db.wal_is_safe", lambda version: False)
    db = Database(path)
    assert db.journal_mode == "delete"
    db.close()
