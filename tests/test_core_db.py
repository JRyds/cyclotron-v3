"""Core database: settings, connection and per-module migrations."""

import sqlite3
from pathlib import Path

import pytest

from core.config import DATA_DIR_ENV, db_path
from core.db import MigrationError, apply_migrations, connect, transaction


def test_db_path_uses_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(DATA_DIR_ENV, str(tmp_path / "d"))
    assert db_path() == (tmp_path / "d" / "cyclotron.db").resolve()


def test_connection_settings(tmp_path: Path) -> None:
    conn = connect(tmp_path / "t.db")
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_migrations_apply_once_per_module(tmp_path: Path) -> None:
    mig = tmp_path / "migrations"
    mig.mkdir()
    (mig / "0001_initial.sql").write_text("CREATE TABLE fit_file (id INTEGER PRIMARY KEY) STRICT;")
    conn = connect(tmp_path / "t.db")
    assert apply_migrations(conn, "fit", mig) == [1]
    assert apply_migrations(conn, "fit", mig) == []
    (mig / "0002_more.sql").write_text("CREATE TABLE fit_lap (id INTEGER PRIMARY KEY) STRICT;")
    assert apply_migrations(conn, "fit", mig) == [2]


def test_failed_migration_leaves_nothing(tmp_path: Path) -> None:
    mig = tmp_path / "migrations"
    mig.mkdir()
    (mig / "0001_bad.sql").write_text("CREATE TABLE a (id INTEGER) STRICT; CREATE TABLE broken (;")
    conn = connect(tmp_path / "t.db")
    with pytest.raises(sqlite3.OperationalError):
        apply_migrations(conn, "fit", mig)
    assert conn.execute("SELECT name FROM sqlite_master WHERE name = 'a'").fetchone() is None


@pytest.mark.parametrize("names", [["1_initial.sql"], ["0002_skip.sql"]])
def test_misnamed_or_gapped_migrations_refused(tmp_path: Path, names: list[str]) -> None:
    mig = tmp_path / "migrations"
    mig.mkdir()
    for name in names:
        (mig / name).write_text("SELECT 1;")
    with pytest.raises(MigrationError):
        apply_migrations(connect(tmp_path / "t.db"), "fit", mig)


def _migrations(tmp_path: Path, files: dict[str, str]) -> Path:
    mig = tmp_path / "migrations"
    mig.mkdir()
    for name, text in files.items():
        (mig / name).write_text(text)
    return mig


def test_migration_with_commit_is_refused_and_leaves_nothing(tmp_path: Path) -> None:
    mig = _migrations(tmp_path, {"0001_x.sql": "CREATE TABLE a (id INTEGER) STRICT; COMMIT; CREATE TABLE b (;"})
    conn = connect(tmp_path / "t.db")
    with pytest.raises(MigrationError):
        apply_migrations(conn, "fit", mig)
    assert conn.execute("SELECT name FROM sqlite_master WHERE name = 'a'").fetchone() is None


def test_edited_migration_is_refused(tmp_path: Path) -> None:
    mig = _migrations(tmp_path, {"0001_x.sql": "CREATE TABLE a (id INTEGER) STRICT;"})
    conn = connect(tmp_path / "t.db")
    apply_migrations(conn, "fit", mig)
    (mig / "0001_x.sql").write_text("CREATE TABLE a2 (id INTEGER) STRICT;")
    with pytest.raises(MigrationError):
        apply_migrations(conn, "fit", mig)


def test_wrongly_cased_migration_file_is_refused(tmp_path: Path) -> None:
    mig = _migrations(tmp_path, {"0001_x.sql": "SELECT 1;", "0002_y.SQL": "SELECT 1;"})
    with pytest.raises(MigrationError):
        apply_migrations(connect(tmp_path / "t.db"), "fit", mig)


def test_open_unsaved_changes_are_not_committed_by_migrations(tmp_path: Path) -> None:
    mig = _migrations(tmp_path, {"0001_x.sql": "CREATE TABLE a (id INTEGER) STRICT;"})
    conn = connect(tmp_path / "t.db")
    conn.execute("CREATE TABLE pending (id INTEGER)")
    conn.execute("INSERT INTO pending VALUES (1)")
    with pytest.raises(MigrationError):
        apply_migrations(conn, "fit", mig)


def test_transaction_rolls_back_on_error(tmp_path: Path) -> None:
    conn = connect(tmp_path / "t.db")
    conn.execute("CREATE TABLE a (id INTEGER) STRICT")
    with pytest.raises(ValueError), transaction(conn):
        conn.execute("INSERT INTO a VALUES (1)")
        raise ValueError("stop")
    assert conn.execute("SELECT COUNT(*) FROM a").fetchone()[0] == 0


@pytest.mark.parametrize("hidden", ["-- finish\nCOMMIT;", "/* x */ COMMIT;"])
def test_commit_hidden_behind_a_comment_is_refused(tmp_path: Path, hidden: str) -> None:
    mig = _migrations(tmp_path, {"0001_x.sql": f"CREATE TABLE a (id INTEGER);\n{hidden}\nCREATE TABLE b (;"})
    conn = connect(tmp_path / "t.db")
    with pytest.raises(MigrationError):
        apply_migrations(conn, "fit", mig)
    assert conn.execute("SELECT name FROM sqlite_master WHERE name = 'a'").fetchone() is None


def test_deleted_migration_is_refused(tmp_path: Path) -> None:
    mig = _migrations(tmp_path, {"0001_x.sql": "CREATE TABLE a (id INTEGER) STRICT;"})
    conn = connect(tmp_path / "t.db")
    apply_migrations(conn, "fit", mig)
    (mig / "0001_x.sql").unlink()
    with pytest.raises(MigrationError):
        apply_migrations(conn, "fit", mig)


def test_trigger_with_end_is_allowed(tmp_path: Path) -> None:
    sql = (
        "CREATE TABLE a (id INTEGER, n INTEGER);\n"
        "CREATE TRIGGER t AFTER INSERT ON a BEGIN UPDATE a SET n = 1; END;\n"
        "INSERT INTO a VALUES (1, 0);\nSELECT 'done; end of ride';"
    )
    conn = connect(tmp_path / "t.db")
    assert apply_migrations(conn, "fit", _migrations(tmp_path, {"0001_x.sql": sql})) == [1]
    assert conn.execute("SELECT n FROM a").fetchone()[0] == 1
