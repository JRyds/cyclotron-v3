"""Core database: settings, connection and per-module migrations."""

import sqlite3
from pathlib import Path

import pytest

from core.config import DATA_DIR_ENV, db_path
from core.db import MigrationError, apply_migrations, connect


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
