"""SQLite connection and per-module migrations. Each module brings its own numbered .sql files."""

import hashlib
import itertools
import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Protocol

from core.config import db_path
from core.sql_text import plain_sql, plain_statements, table_references

MIN_SQLITE = (3, 38, 0)
MIGRATION_NAME = re.compile(r"^(\d{4})_[a-z0-9_]+\.sql$")
TRANSACTION_CONTROL = re.compile(r"^\s*(begin|commit|end|rollback|savepoint|release)\b", re.IGNORECASE)
TRACKING_TABLE = """CREATE TABLE IF NOT EXISTS schema_migrations (
    module TEXT NOT NULL,
    version INTEGER NOT NULL,
    checksum TEXT NOT NULL,
    PRIMARY KEY (module, version)
) STRICT"""


class MigrationError(RuntimeError):
    """Raised when migrations are misnamed, edited after use, control transactions, or SQLite is too old."""


def connect(path: Path | None = None) -> sqlite3.Connection:
    """Open the database with WAL, foreign keys on, and rows readable by column name."""
    if sqlite3.sqlite_version_info < MIN_SQLITE:
        raise MigrationError(f"SQLite {sqlite3.sqlite_version} is too old; 3.38.0+ is needed for STRICT tables")
    conn = sqlite3.connect(path or db_path())
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


class Database(Protocol):
    """The connection a module is handed: it can read and write rows of its own tables, and nothing else."""

    @property
    def in_transaction(self) -> bool:
        """True while changes are open and not yet committed."""

    def execute(self, sql: str, parameters: Any = ()) -> Any:
        """Run one statement."""

    def executemany(self, sql: str, rows: Any) -> Any:
        """Run one statement once for each set of values."""

    def commit(self) -> None:
        """Save open changes."""

    def rollback(self) -> None:
        """Throw away open changes."""


_SAVEPOINTS = itertools.count(1)


@contextmanager
def transaction(conn: Database) -> Iterator[Database]:
    """Commit on success and roll back on any error.

    Inside a transaction the caller already has open, it works on a savepoint instead, so the caller's own
    changes are neither committed nor thrown away by it.
    """
    if conn.in_transaction:
        name = f"inner_{next(_SAVEPOINTS)}"
        conn.execute(f"SAVEPOINT {name}")
        try:
            yield conn
        except BaseException:  # an interrupt too: the savepoint is always undone
            conn.execute(f"ROLLBACK TO {name}")
            conn.execute(f"RELEASE {name}")
            raise
        conn.execute(f"RELEASE {name}")
        return
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def _numbered(migrations_dir: Path) -> list[tuple[int, Path, str]]:
    """Return (number, file, text) for a module's migrations, refusing misnamed files, gaps and transaction control."""
    files = sorted(p for p in migrations_dir.iterdir() if p.is_file()) if migrations_dir.is_dir() else []
    found = []
    for path in files:
        match = MIGRATION_NAME.match(path.name)
        if not match:
            raise MigrationError(f"Misnamed file in migrations: {path}")
        text = path.read_text(encoding="utf-8-sig")
        if any(TRANSACTION_CONTROL.match(statement) for statement in plain_statements(text)):
            raise MigrationError(f"{path} controls transactions itself; migrations run inside one transaction")
        found.append((int(match.group(1)), path, text))
    for expected, (number, path, _) in enumerate(found, start=1):
        if number != expected:
            raise MigrationError(f"Migration {path} should be number {expected:04d}")
    return found


def _checksum(text: str) -> str:
    """Return the fingerprint of a migration's text, used to refuse edits after it has run."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _migration_authorizer(module: str, owned: frozenset[str]):
    """Build the SQLite check for one module's migrations: its own tables and its own prefixed objects only.

    However the SQL is quoted or hidden, the database itself refuses a migration that reads or writes another
    module's table, or creates, changes or drops anything not named with the module's prefix.
    """
    prefix = f"{module}_"
    creates = {
        sqlite3.SQLITE_CREATE_TABLE, sqlite3.SQLITE_CREATE_VIEW, sqlite3.SQLITE_DROP_TABLE, sqlite3.SQLITE_DROP_VIEW,
    }  # fmt: skip
    on_table = {
        sqlite3.SQLITE_CREATE_INDEX, sqlite3.SQLITE_CREATE_TRIGGER, sqlite3.SQLITE_DROP_INDEX,
        sqlite3.SQLITE_DROP_TRIGGER,
    }  # fmt: skip
    rows = {sqlite3.SQLITE_READ, sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE}
    always = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE, sqlite3.SQLITE_SAVEPOINT}
    schema = {"sqlite_master", "sqlite_schema", "sqlite_sequence"}  # SQLite's own bookkeeping as tables are made

    def check(action: int, arg1: str | None, arg2: str | None, _db: str | None, _source: str | None) -> int:
        name, table = (arg1 or "").lower(), (arg2 or "").lower()
        allowed = (
            action in always
            or (action == sqlite3.SQLITE_TRANSACTION and name == "begin")  # only the BEGIN apply_migrations adds
            or (action in creates and (name in owned or name in schema))
            or (action in on_table and name.startswith((prefix, "sqlite_autoindex_")) and table in owned)
            or (action == sqlite3.SQLITE_ALTER_TABLE and table in owned)
            or (action == sqlite3.SQLITE_REINDEX and name.startswith((prefix, "sqlite_autoindex_")))
            or (action in rows and (name in owned or name in schema or name in ("json_each", "json_tree")))
        )
        return sqlite3.SQLITE_OK if allowed else sqlite3.SQLITE_DENY

    return check


def _other_modules_named(conn: sqlite3.Connection, owned: frozenset[str]) -> list[str]:
    """Return the module's foreign keys, views and triggers that point at a table it does not own.

    Such a link ties two modules together (a foreign key would stop the other module deleting its own rows), so a
    migration that makes one is refused. Foreign keys are read from SQLite itself, so one pointing at a table that
    does not exist yet is caught too.
    """
    rows = conn.execute("SELECT type, name, tbl_name, sql FROM sqlite_master WHERE sql IS NOT NULL").fetchall()
    tables = {r["name"].lower() for r in rows if r["type"] in ("table", "view")}
    problems = []
    for row in (r for r in rows if r["tbl_name"].lower() in owned):
        if row["type"] == "table":
            linked = {
                k["table"].lower() for k in conn.execute("SELECT * FROM pragma_foreign_key_list(?)", (row["name"],))
            }
        else:
            linked = table_references(plain_sql(row["sql"])) & tables
        problems += [f"{row['type']} {row['name']} links to {t}" for t in sorted(linked - owned)]
    return problems


def apply_migrations(
    conn: sqlite3.Connection, module: str, migrations_dir: Path, owned: tuple[str, ...] | None = None
) -> list[int]:
    """Apply a module's not-yet-applied migrations in order, each all-or-nothing, and return the numbers applied.

    Given the tables the module owns, SQLite itself limits each migration to those tables and to objects named
    with the module's prefix (open_module always gives them).
    """
    if conn.in_transaction:
        raise MigrationError("Unsaved changes are open on this connection; migrations would commit them")
    conn.execute(TRACKING_TABLE)
    done = {
        row["version"]: row["checksum"]
        for row in conn.execute("SELECT version, checksum FROM schema_migrations WHERE module = ?", (module,))
    }
    files = _numbered(migrations_dir)
    missing = sorted(set(done) - {number for number, _, _ in files})
    if missing:
        raise MigrationError(f"{module}: migrations {missing} ran before but their files are gone")
    applied = []
    for number, path, text in files:
        if number in done:
            if done[number] != _checksum(text):
                raise MigrationError(f"{path} was changed after it ran; add a new migration instead")
            continue
        with transaction(conn):
            if owned is not None:
                conn.set_authorizer(_migration_authorizer(module, frozenset(t.lower() for t in owned)))
            try:
                conn.executescript("BEGIN;" + text)
            finally:
                conn.set_authorizer(None)
            named = _other_modules_named(conn, frozenset(t.lower() for t in owned)) if owned is not None else []
            if named:
                raise MigrationError(f"{path} links {module} to tables it does not own: {'; '.join(named)}")
            conn.execute(
                "INSERT INTO schema_migrations (module, version, checksum) VALUES (?, ?, ?)",
                (module, number, _checksum(text)),
            )
        applied.append(number)
    return applied
