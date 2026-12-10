"""Third independent review: a real module built under the rules runs end to end, and its findings stay fixed."""

import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from core.access import module_connection, open_module
from core.db import apply_migrations, connect
from tests.helpers import ROOT, make_module, rules_broken

RIDES_SQL = """
CREATE TABLE rides_ride (id INTEGER PRIMARY KEY AUTOINCREMENT, minutes INTEGER NOT NULL, kind TEXT NOT NULL) STRICT;
CREATE TABLE rides_tag (ride_id INTEGER NOT NULL REFERENCES rides_ride(id) ON DELETE CASCADE, tag TEXT) STRICT;
CREATE INDEX rides_ride_kind ON rides_ride(kind);
CREATE VIEW rides_long AS SELECT id FROM rides_ride WHERE minutes > 120;
CREATE TRIGGER rides_ride_touch AFTER UPDATE OF minutes ON rides_ride
BEGIN
    UPDATE rides_ride SET kind = CASE WHEN NEW.minutes > 120 THEN 'long' ELSE NEW.kind END WHERE id = NEW.id;
END;
"""
RIDES_STORE = '''"""Rides data access."""

from core.db import Database, transaction


def add_ride(conn: Database, minutes: int, tags: list[str]) -> int:
    """Store a ride and its tags, returning its id."""
    with transaction(conn):
        ride_id = conn.execute(
            "INSERT INTO rides_ride (minutes, kind) VALUES (?, 'normal') RETURNING id", (minutes,)
        ).fetchone()[0]
        conn.executemany("INSERT INTO rides_tag VALUES (?, ?)", [(ride_id, t) for t in tags])
    return ride_id


def rides_tagged(conn: Database, tags: list[str]) -> list[int]:
    """Return ids of rides with any of the given tags."""
    sql = "SELECT DISTINCT ride_id FROM rides_tag WHERE tag IN (SELECT value FROM json_each(?)) ORDER BY 1"
    import json

    return [r[0] for r in conn.execute(sql, (json.dumps(tags),))]
'''
RIDES_INTERFACE = (
    '"""Rides."""\n\nfrom .store import add_ride, rides_tagged\n\n__all__ = ["add_ride", "rides_tagged"]\n'
)
RIDES_TEST = """import sqlite3

import pytest

from modules.rides.interface import add_ride, rides_tagged


def test_rides_end_to_end(module_db):
    ride = add_ride(module_db, 150, ["z2", "commute"])
    add_ride(module_db, 30, ["sprint"])
    module_db.execute("UPDATE rides_ride SET minutes = 151 WHERE id = ?", (ride,))
    assert module_db.execute("SELECT kind FROM rides_ride WHERE id = ?", (ride,)).fetchone()[0] == "long"
    assert [r[0] for r in module_db.execute("SELECT id FROM rides_long")] == [ride]
    assert rides_tagged(module_db, ["z2", "sprint"]) == [1, 2]
    module_db.execute("DELETE FROM rides_ride WHERE id = ?", (ride,))
    with pytest.raises(sqlite3.DatabaseError):
        module_db.execute("SELECT * FROM sqlite_master").fetchall()
"""


def _real_repo(tmp_path: Path) -> Path:
    """Copy this repo's core, standards, conftest and settings, then add the rides module."""
    repo = tmp_path / "repo"
    for part in ("core", "standards", "tests", "conftest.py", "pyproject.toml"):
        src = ROOT / part
        (shutil.copytree if src.is_dir() else shutil.copy)(src, repo / part)
    make_module(
        repo,
        "rides",
        tables=("rides_ride", "rides_tag", "rides_long"),
        exports=(),
        files={
            "migrations/0001_initial.sql": RIDES_SQL,
            "store.py": RIDES_STORE,
            "interface.py": RIDES_INTERFACE,
            "tests/test_rides_example.py": RIDES_TEST,
        },
    )
    (repo / "modules" / "rides" / "migrations" / "0001_initial.sql").write_text(RIDES_SQL, encoding="utf-8")
    return repo


def test_real_module_runs_end_to_end_and_meets_every_rule(tmp_path: Path) -> None:
    repo = _real_repo(tmp_path)
    assert rules_broken(repo) == set()
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "modules", "-p", "no:cacheprovider"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "1 passed" in result.stdout


def test_foreign_key_into_another_module_is_caught(tmp_path: Path) -> None:
    make_module(tmp_path, "rides", tables=("rides_ride",))
    sql = "CREATE TABLE notes_note (ride_id INTEGER REFERENCES rides_ride(id)) STRICT;"
    make_module(
        tmp_path, "notes", depends_on=("rides",), tables=("notes_note",), files={"migrations/0001_initial.sql": sql}
    )
    assert "S5 tables" in rules_broken(tmp_path)


@pytest.mark.parametrize(
    "code",
    [
        "import core.db\n\ncore.db.connect()\n",
        "from core import db\n\ndb.connect()\n",
        "import sqlite3\n\nsqlite3.connect('x.db')\n",
    ],
)
def test_module_opening_an_unrestricted_connection_is_caught(tmp_path: Path, code: str) -> None:
    make_module(tmp_path, "notes", files={"routes.py": code})
    assert "S3 imports" in rules_broken(tmp_path)


def test_unprefixed_trigger_name_is_caught(tmp_path: Path) -> None:
    sql = "CREATE TABLE notes_note (a) STRICT;\nCREATE TRIGGER bad_name AFTER INSERT ON notes_note BEGIN SELECT 1; END;"
    make_module(tmp_path, "notes", tables=("notes_note",), files={"migrations/0001_initial.sql": sql})
    assert "S5 tables" in rules_broken(tmp_path)


def test_half_built_module_does_not_break_other_modules(tmp_path: Path) -> None:
    make_module(tmp_path, "rides", tables=("rides_ride",))
    (tmp_path / "modules" / "notes").mkdir()
    conn = open_module("rides", tmp_path, tmp_path / "t.db")
    conn.execute("INSERT INTO rides_ride VALUES (1)")


GOOD = {
    "error message mentioning a table": "ERRORS = {'missing': 'Could not create summary table for this ride'}\n",
    "sqlite3 type hints": "import sqlite3\n\n\ndef f(row: sqlite3.Row) -> sqlite3.Row:\n    return row\n",
    "database type hint": "from core.db import Database\n\n\ndef f(conn: Database) -> Database:\n    return conn\n",
    "skipif with a running test": "",
}


@pytest.mark.parametrize("case", sorted(GOOD))
def test_good_code_is_accepted(tmp_path: Path, case: str) -> None:
    folder = make_module(tmp_path, "notes", files={"store.py": GOOD[case]})
    if case == "skipif with a running test":
        (folder / "tests" / "test_notes_example.py").write_text(
            "import pytest\n\n\n@pytest.mark.skipif(False, reason='x')\ndef test_ok():\n    assert True\n",
            encoding="utf-8",
        )
    assert rules_broken(tmp_path) == set()


def test_json_each_is_allowed_by_the_guard(tmp_path: Path) -> None:
    conn = connect(tmp_path / "t.db")
    mig = tmp_path / "m"
    mig.mkdir()
    (mig / "0001_x.sql").write_text("CREATE TABLE notes_note (tag TEXT) STRICT;", encoding="utf-8")
    apply_migrations(conn, "notes", mig)
    guarded = module_connection(("notes_note",), tmp_path / "t.db")
    guarded.execute("INSERT INTO notes_note VALUES ('a')")
    rows = guarded.execute("SELECT tag FROM notes_note WHERE tag IN (SELECT value FROM json_each(?))", ('["a"]',))
    assert [tuple(r) for r in rows] == [("a",)]
    with pytest.raises(sqlite3.DatabaseError):
        guarded.execute("SELECT * FROM pragma_table_info('notes_note')").fetchall()
