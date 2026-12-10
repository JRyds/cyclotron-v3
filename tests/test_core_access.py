"""A module's connection can reach only its own tables, however the SQL is written. Enforced by SQLite itself."""

import sqlite3
from pathlib import Path

import pytest

from core.access import AccessDenied, module_connection, open_module
from core.db import apply_migrations, connect
from tests.helpers import make_module


@pytest.fixture
def db(tmp_path: Path) -> Path:
    """Make a database with a fit table, a health table and a health view over its own table."""
    path = tmp_path / "t.db"
    conn = connect(path)
    for name, sql in {
        "fit": "CREATE TABLE fit_file (id INTEGER PRIMARY KEY) STRICT;",
        "health": "CREATE TABLE health_day (id INTEGER PRIMARY KEY) STRICT;"
        "CREATE VIEW health_shared AS SELECT * FROM health_day;",
    }.items():
        mig = tmp_path / name
        mig.mkdir()
        (mig / "0001_initial.sql").write_text(sql, encoding="utf-8")
        apply_migrations(conn, name, mig)
    conn.execute("INSERT INTO fit_file VALUES (1)")
    conn.execute("INSERT INTO health_day VALUES (1)")
    conn.commit()
    return path


def test_own_tables_work(db: Path) -> None:
    conn = module_connection(("health_day",), db)
    conn.execute("INSERT INTO health_day VALUES (2)")
    assert conn.execute("SELECT COUNT(*) FROM health_day").fetchone()[0] == 2
    assert conn.execute("SELECT COUNT(*) FROM health_shared").fetchone()[0] == 2


T = "fit"
REFUSED = {
    "plain read": "SELECT * FROM fit_file",
    "upper case": "SELECT * FROM FIT_FILE",
    "quoted": 'SELECT * FROM "fit_file"',
    "schema prefix": "SELECT * FROM main.fit_file",
    "comma join": "SELECT * FROM health_day, fit_file",
    "f-string": f"SELECT * FROM {T}_file",
    "concatenation": "SELECT * FROM fit_" + "file",
    "write": "INSERT INTO fit_file VALUES (9)",
    "delete": "DELETE FROM fit_file",
    "drop": "DROP TABLE fit_file",
    "create": "CREATE TABLE health_new (a)",
    "index": "CREATE INDEX health_ix ON health_day(id)",
    "rename": "ALTER TABLE health_day RENAME TO days",
    "schema listing": "SELECT * FROM sqlite_master",
    "pragma": "PRAGMA table_info(fit_file)",
    "attach": "ATTACH DATABASE ':memory:' AS other",
}


@pytest.mark.parametrize("case", sorted(REFUSED))
def test_other_modules_tables_and_schema_changes_are_refused(db: Path, case: str) -> None:
    conn = module_connection(("health_day",), db)
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute(REFUSED[case]).fetchall()


def test_view_over_another_modules_table_is_refused(db: Path) -> None:
    conn = module_connection(("fit_file",), db)
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("SELECT * FROM health_shared").fetchall()


@pytest.mark.parametrize("method", ["iterdump", "backup", "set_authorizer", "serialize", "executescript", "cursor"])
def test_the_connection_cannot_be_dumped_copied_or_unlocked(db: Path, method: str) -> None:
    conn = module_connection(("health_day",), db)
    assert not hasattr(conn, method)


def test_open_module_migrates_it_and_its_dependencies(tmp_path: Path) -> None:
    make_module(tmp_path, "fit", tables=("fit_file",))
    make_module(tmp_path, "health", depends_on=("fit",), tables=("health_day",))
    conn = open_module("health", tmp_path, tmp_path / "t.db")
    conn.execute("INSERT INTO health_day VALUES (1)")
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("SELECT * FROM fit_file").fetchall()
    tables = {r[0] for r in connect(tmp_path / "t.db").execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"fit_file", "health_day"} <= tables


def test_a_refusal_is_access_denied(db: Path) -> None:
    conn = module_connection(("health_day",), db)
    with pytest.raises(AccessDenied):
        conn.execute("SELECT * FROM fit_file")


@pytest.mark.parametrize("sql", ["REINDEX", "VACUUM", "ANALYZE", "PRAGMA foreign_keys = OFF", "BEGIN", "COMMIT",
                                 "CREATE TEMP TABLE t (a)", "SELECT 1; SELECT 2", "EXPLAIN SELECT 1"])  # fmt: skip
def test_only_statements_that_read_or_write_rows_run(db: Path, sql: str) -> None:
    conn = module_connection(("health_day",), db)
    with pytest.raises(AccessDenied):
        conn.execute(sql)


def test_a_trigger_on_an_own_table_cannot_write_another_modules_table(tmp_path: Path) -> None:
    conn = connect(tmp_path / "t.db")
    conn.executescript(
        "CREATE TABLE fit_file (id INTEGER, n INTEGER); INSERT INTO fit_file VALUES (1, 0);"
        "CREATE TABLE health_day (id INTEGER);"
        "CREATE TRIGGER health_t AFTER INSERT ON health_day BEGIN UPDATE fit_file SET n = 9; END;"
    )
    limited = module_connection(("health_day",), tmp_path / "t.db")
    with pytest.raises(AccessDenied):
        limited.execute("INSERT INTO health_day VALUES (1)")
    assert conn.execute("SELECT n FROM fit_file").fetchone()[0] == 0


def test_open_module_keeps_an_in_memory_database(tmp_path: Path) -> None:
    make_module(tmp_path, "fit", tables=("fit_file",))
    conn = open_module("fit", tmp_path, Path(":memory:"))
    conn.execute("INSERT INTO fit_file VALUES (1)")
    assert conn.execute("SELECT COUNT(*) FROM fit_file").fetchone()[0] == 1


def test_open_module_migrates_every_module_down_a_chain(tmp_path: Path) -> None:
    make_module(tmp_path, "fit", tables=("fit_file",))
    make_module(tmp_path, "health", depends_on=("fit",), tables=("health_day",))
    make_module(tmp_path, "plan", depends_on=("health",), tables=("plan_week",))
    make_module(tmp_path, "weather", tables=("weather_day",))
    open_module("plan", tmp_path, tmp_path / "t.db").close()
    tables = {r[0] for r in connect(tmp_path / "t.db").execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"fit_file", "health_day", "plan_week"} <= tables and "weather_day" not in tables


def test_results_hold_no_link_back_to_the_connection(db: Path) -> None:
    rows = module_connection(("health_day",), db).execute("SELECT id FROM health_day")
    assert not any(isinstance(getattr(rows, n, None), (sqlite3.Cursor, sqlite3.Connection)) for n in rows.__slots__)
    assert [r[0] for r in rows] == [1]
