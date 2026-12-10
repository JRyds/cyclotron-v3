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
    (mig / "0001_initial.sql").write_text("CREATE TABLE fit_file (id INTEGER PRIMARY KEY) STRICT;", encoding="utf-8")
    conn = connect(tmp_path / "t.db")
    assert apply_migrations(conn, "fit", mig) == [1]
    assert apply_migrations(conn, "fit", mig) == []
    (mig / "0002_more.sql").write_text("CREATE TABLE fit_lap (id INTEGER PRIMARY KEY) STRICT;", encoding="utf-8")
    assert apply_migrations(conn, "fit", mig) == [2]


def test_failed_migration_leaves_nothing(tmp_path: Path) -> None:
    mig = tmp_path / "migrations"
    mig.mkdir()
    (mig / "0001_bad.sql").write_text("CREATE TABLE a (id INTEGER) STRICT; CREATE TABLE broken (;", encoding="utf-8")
    conn = connect(tmp_path / "t.db")
    with pytest.raises(sqlite3.OperationalError):
        apply_migrations(conn, "fit", mig)
    assert conn.execute("SELECT name FROM sqlite_master WHERE name = 'a'").fetchone() is None


@pytest.mark.parametrize("names", [["1_initial.sql"], ["0002_skip.sql"]])
def test_misnamed_or_gapped_migrations_refused(tmp_path: Path, names: list[str]) -> None:
    mig = tmp_path / "migrations"
    mig.mkdir()
    for name in names:
        (mig / name).write_text("SELECT 1;", encoding="utf-8")
    with pytest.raises(MigrationError):
        apply_migrations(connect(tmp_path / "t.db"), "fit", mig)


def _migrations(tmp_path: Path, files: dict[str, str]) -> Path:
    mig = tmp_path / "migrations"
    mig.mkdir()
    for name, text in files.items():
        (mig / name).write_text(text, encoding="utf-8")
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
    (mig / "0001_x.sql").write_text("CREATE TABLE a2 (id INTEGER) STRICT;", encoding="utf-8")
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


HIDDEN_BEHIND_TEXT = {
    "comment marker in a string": (
        "CREATE TABLE a (id INTEGER);\nSELECT '/*';\nCOMMIT;\nSELECT '*/';\nCREATE TABLE b (;"
    ),
    "quoted case in a trigger": (
        'CREATE TABLE a (id INTEGER, "case" INTEGER);\n'
        'CREATE TRIGGER t AFTER INSERT ON a BEGIN SELECT "case" FROM a; END;\nCOMMIT;\nCREATE TABLE b (;'
    ),
    "end as a quoted name": 'CREATE TABLE a (id INTEGER, "end" INTEGER);\nCOMMIT;\nCREATE TABLE b (;',
}


@pytest.mark.parametrize("case", sorted(HIDDEN_BEHIND_TEXT))
def test_commit_hidden_by_strings_or_quoted_names_is_refused(tmp_path: Path, case: str) -> None:
    mig = _migrations(tmp_path, {"0001_x.sql": HIDDEN_BEHIND_TEXT[case]})
    conn = connect(tmp_path / "t.db")
    with pytest.raises(MigrationError, match="controls transactions"):
        apply_migrations(conn, "fit", mig)
    assert conn.execute("SELECT name FROM sqlite_master WHERE name = 'a'").fetchone() is None


def test_an_empty_or_missing_migrations_folder_applies_nothing(tmp_path: Path) -> None:
    conn = connect(tmp_path / "t.db")
    (tmp_path / "empty").mkdir()
    assert apply_migrations(conn, "fit", tmp_path / "empty") == []
    assert apply_migrations(conn, "fit", tmp_path / "absent") == []


def test_a_transaction_inside_an_open_one_keeps_the_outer_changes_open(tmp_path: Path) -> None:
    conn = connect(tmp_path / "t.db")
    conn.execute("CREATE TABLE a (id INTEGER) STRICT")
    conn.execute("INSERT INTO a VALUES (1)")
    with transaction(conn):
        conn.execute("INSERT INTO a VALUES (2)")
    with pytest.raises(ValueError), transaction(conn):
        conn.execute("INSERT INTO a VALUES (3)")
        raise ValueError("stop")
    assert conn.in_transaction
    assert [r[0] for r in conn.execute("SELECT id FROM a ORDER BY id")] == [1, 2]
    conn.rollback()
    assert conn.execute("SELECT COUNT(*) FROM a").fetchone()[0] == 0


def test_a_migration_can_touch_only_its_own_tables_and_names(tmp_path: Path) -> None:
    conn = connect(tmp_path / "t.db")
    conn.executescript("CREATE TABLE fit_files (id INTEGER, secret TEXT); INSERT INTO fit_files VALUES (1, 's');")
    conn.commit()
    for sql in [
        "CREATE TABLE health_x (a TEXT); INSERT INTO health_x SELECT secret FROM 'fit_files';",
        "CREATE TABLE secret_x (a TEXT);",
        "CREATE TABLE health_x (a TEXT); CREATE TRIGGER health_t AFTER INSERT ON fit_files BEGIN SELECT 1; END;",
        "DROP TABLE fit_files;",
    ]:
        mig = tmp_path / str(abs(hash(sql)))
        mig.mkdir()
        (mig / "0001_x.sql").write_text(sql, encoding="utf-8")
        with pytest.raises(sqlite3.DatabaseError, match="not authorized|prohibited"):
            apply_migrations(conn, "health", mig, ("health_x",))
    assert conn.execute("SELECT name FROM sqlite_master WHERE name LIKE '%_x'").fetchall() == []


def test_an_interrupt_inside_an_inner_transaction_undoes_only_its_part(tmp_path: Path) -> None:
    conn = connect(tmp_path / "t.db")
    conn.execute("CREATE TABLE a (id INTEGER) STRICT")
    conn.execute("INSERT INTO a VALUES (1)")
    with pytest.raises(KeyboardInterrupt), transaction(conn):
        conn.execute("INSERT INTO a VALUES (2)")
        raise KeyboardInterrupt
    assert [r[0] for r in conn.execute("SELECT id FROM a")] == [1]


LINKS_TO_ANOTHER_MODULE = {
    "foreign key": "CREATE TABLE health_x (fid INTEGER REFERENCES fit_files(id));",
    "view": "CREATE TABLE health_x (a INTEGER); CREATE VIEW health_v AS SELECT * FROM fit_files;",
    "trigger": (
        "CREATE TABLE health_x (a INTEGER);"
        "CREATE TRIGGER health_t AFTER INSERT ON health_x BEGIN SELECT id FROM fit_files; END;"
    ),
}


@pytest.mark.parametrize("case", sorted(LINKS_TO_ANOTHER_MODULE))
def test_a_migration_that_links_to_another_modules_table_is_refused(tmp_path: Path, case: str) -> None:
    conn = connect(tmp_path / "t.db")
    conn.execute("CREATE TABLE fit_files (id INTEGER PRIMARY KEY)")
    conn.commit()
    mig = _migrations(tmp_path, {"0001_x.sql": LINKS_TO_ANOTHER_MODULE[case]})
    with pytest.raises(MigrationError, match="tables it does not own"):
        apply_migrations(conn, "health", mig, ("health_x", "health_v"))
    assert conn.execute("SELECT name FROM sqlite_master WHERE name LIKE 'health%'").fetchall() == []


def test_a_module_cannot_create_a_table_another_module_owns_when_names_overlap(tmp_path: Path) -> None:
    conn = connect(tmp_path / "t.db")
    mig = _migrations(tmp_path, {"0001_x.sql": "CREATE TABLE fit_notes_entries (a INTEGER);"})
    with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
        apply_migrations(conn, "fit", mig, ("fit_files",))


def test_a_foreign_key_to_a_table_that_does_not_exist_yet_is_refused(tmp_path: Path) -> None:
    conn = connect(tmp_path / "t.db")
    mig = _migrations(tmp_path, {"0001_x.sql": "CREATE TABLE health_x (fid INTEGER REFERENCES fit_files(id));"})
    with pytest.raises(MigrationError, match="links to fit_files"):
        apply_migrations(conn, "health", mig, ("health_x",))


def test_a_column_sharing_a_table_name_is_allowed(tmp_path: Path) -> None:
    conn = connect(tmp_path / "t.db")
    conn.execute("CREATE TABLE fit_files (id INTEGER)")
    conn.commit()
    mig = _migrations(tmp_path, {"0001_x.sql": "CREATE TABLE health_x (fit_files INTEGER);"})
    assert apply_migrations(conn, "health", mig, ("health_x",)) == [1]


@pytest.mark.parametrize(
    "sql",
    [
        "CREATE TABLE health_a (id INTEGER); CREATE TABLE health_b (id INTEGER);"
        "CREATE VIEW health_v AS SELECT * FROM health_a, health_b, fit_files;",
        "CREATE TABLE health_a (id INTEGER);"
        "CREATE TRIGGER health_t AFTER INSERT ON health_a BEGIN UPDATE OR IGNORE fit_files SET id = 1; END;",
    ],
)
def test_links_in_long_from_lists_and_update_or_are_refused(tmp_path: Path, sql: str) -> None:
    conn = connect(tmp_path / "t.db")
    conn.execute("CREATE TABLE fit_files (id INTEGER)")
    conn.commit()
    with pytest.raises(MigrationError, match="links to fit_files"):
        apply_migrations(
            conn, "health", _migrations(tmp_path, {"0001_x.sql": sql}), ("health_a", "health_b", "health_v")
        )
