import sqlite3
from contextlib import closing

import pytest

from jarvis.storage import migrations
from jarvis.storage.writer import DatabaseWriter, StorageError


def test_initial_migration_and_reopen_from_another_directory(tmp_path, monkeypatch):
    path = tmp_path / "runtime.db"
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)

    with DatabaseWriter(path, busy_timeout_ms=75) as writer:
        assert writer.read_state() is None
        connection = writer._owned_connection()
        settings = {
            pragma: connection.execute(f"PRAGMA {pragma}").fetchone()[0]
            for pragma in (
                "journal_mode",
                "synchronous",
                "foreign_keys",
                "busy_timeout",
            )
        }
        assert settings == {
            "journal_mode": "wal",
            "synchronous": 2,
            "foreign_keys": 1,
            "busy_timeout": 75,
        }
        started = writer.begin_run()

    with DatabaseWriter(path) as writer:
        assert writer.read_state().run_id == started.run_id
    with closing(sqlite3.connect(path)) as connection:
        assert connection.execute("PRAGMA user_version").fetchone() == (3,)
        assert connection.execute("PRAGMA application_id").fetchone() == (
            migrations.APPLICATION_ID,
        )
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO runtime_state (singleton, run_id, clean_exit) VALUES (2, 'x', 0)"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("UPDATE runtime_state SET checkpoint_sequence = 1")
    assert not list(elsewhere.iterdir())


def test_rejected_schema_does_not_change_database(tmp_path):
    path = tmp_path / "runtime.db"
    with closing(sqlite3.connect(path, autocommit=True)) as connection:
        connection.execute("CREATE TABLE unrelated (value INTEGER)")
        connection.execute("INSERT INTO unrelated VALUES (37)")

    for version, message in (
        (0, "Unrecognized unversioned"),
        (1, "does not belong to JARVIS"),
        (4, "Unsupported SQLite schema version"),
    ):
        with closing(sqlite3.connect(path, autocommit=True)) as connection:
            connection.execute(f"PRAGMA user_version = {version}")
        before = path.read_bytes()
        with pytest.raises(migrations.IncompatibleSchemaError, match=message):
            DatabaseWriter(path)
        assert path.read_bytes() == before
        with closing(sqlite3.connect(path)) as connection:
            assert connection.execute("PRAGMA journal_mode").fetchone() == ("delete",)
        assert list(tmp_path.iterdir()) == [path]


def test_migration_failure_rolls_back_ddl_and_version(tmp_path, monkeypatch):
    path = tmp_path / "runtime.db"
    migration = tmp_path / "migrations" / migrations.MIGRATIONS[0]
    migration.parent.mkdir()
    migration.write_text(
        "CREATE TABLE partial (x INTEGER); PRAGMA user_version = 1; INVALID SQL;",
        encoding="utf-8",
    )
    with monkeypatch.context() as patch:
        patch.setattr(migrations, "files", lambda package: tmp_path)
        with pytest.raises(StorageError, match="SQLite write failed"):
            DatabaseWriter(path)

    with closing(sqlite3.connect(path)) as connection:
        assert connection.execute("SELECT name FROM sqlite_schema").fetchall() == []
        assert connection.execute("PRAGMA user_version").fetchone() == (0,)
        assert connection.execute("PRAGMA application_id").fetchone() == (0,)
        assert connection.execute("PRAGMA journal_mode").fetchone() == ("delete",)
    with DatabaseWriter(path) as writer:
        assert writer.read_state() is None
