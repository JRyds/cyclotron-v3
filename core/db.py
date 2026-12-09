"""SQLite connection and per-module migrations. Each module brings its own numbered .sql files."""

import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from core.config import db_path

MIN_SQLITE = (3, 38, 0)
MIGRATION_NAME = re.compile(r"^(\d{4})_[a-z0-9_]+\.sql$")
TRACKING_TABLE = """CREATE TABLE IF NOT EXISTS schema_migrations (
    module TEXT NOT NULL,
    version INTEGER NOT NULL,
    PRIMARY KEY (module, version)
) STRICT"""


class MigrationError(RuntimeError):
    """Raised when migrations are misnamed or SQLite is too old."""


def connect(path: Path | None = None) -> sqlite3.Connection:
    """Open the database with WAL, foreign keys on, and rows readable by column name."""
    if sqlite3.sqlite_version_info < MIN_SQLITE:
        raise MigrationError(f"SQLite {sqlite3.sqlite_version} is too old; 3.38.0+ is needed for STRICT tables")
    conn = sqlite3.connect(path or db_path())
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Commit on success and roll back on any error."""
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def _numbered(migrations_dir: Path) -> list[tuple[int, Path]]:
    """Return a module's migrations sorted by number, refusing misnamed files or gaps."""
    found = []
    for path in sorted(migrations_dir.glob("*.sql")) if migrations_dir.is_dir() else []:
        match = MIGRATION_NAME.match(path.name)
        if not match:
            raise MigrationError(f"Misnamed migration {path}")
        found.append((int(match.group(1)), path))
    for expected, (number, path) in enumerate(found, start=1):
        if number != expected:
            raise MigrationError(f"Migration {path} should be number {expected:04d}")
    return found


def apply_migrations(conn: sqlite3.Connection, module: str, migrations_dir: Path) -> list[int]:
    """Apply a module's not-yet-applied migrations in order and return the numbers applied."""
    conn.execute(TRACKING_TABLE)
    done = {row[0] for row in conn.execute("SELECT version FROM schema_migrations WHERE module = ?", (module,))}
    applied = []
    for number, path in _numbered(migrations_dir):
        if number in done:
            continue
        with transaction(conn):
            conn.executescript("BEGIN;" + path.read_text(encoding="utf-8"))
            conn.execute("INSERT INTO schema_migrations (module, version) VALUES (?, ?)", (module, number))
        applied.append(number)
    return applied
