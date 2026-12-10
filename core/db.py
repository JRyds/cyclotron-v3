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
from core.sql_text import plain_statements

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
        except Exception:
            conn.execute(f"ROLLBACK TO {name}")
            conn.execute(f"RELEASE {name}")
            raise
        conn.execute(f"RELEASE {name}")
        return
    try:
        yield conn
        conn.commit()
    except Exception:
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


def apply_migrations(conn: sqlite3.Connection, module: str, migrations_dir: Path) -> list[int]:
    """Apply a module's not-yet-applied migrations in order, each all-or-nothing, and return the numbers applied."""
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
            conn.executescript("BEGIN;" + text)
            conn.execute(
                "INSERT INTO schema_migrations (module, version, checksum) VALUES (?, ?, ?)",
                (module, number, _checksum(text)),
            )
        applied.append(number)
    return applied
