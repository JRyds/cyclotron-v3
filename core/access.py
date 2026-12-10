"""Database connections for modules that the database itself limits to the module's own tables.

A module never opens the database. It is handed a ModuleConnection, which can only run statements that read or
write rows. SQLite's authorizer refuses any read or write of another module's tables and any schema change,
however the SQL was written. The SQLite connection underneath is never handed out, so the authorizer cannot be
switched off and the database cannot be copied out with sqlite3's backup or dump.
"""

import re
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from core.db import apply_migrations, connect
from core.order import build_order
from core.registry import read_declaration
from core.sql_text import plain_statements

TABLE_ACTIONS = {sqlite3.SQLITE_READ, sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE}
ALWAYS_ALLOWED = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_TRANSACTION,
    sqlite3.SQLITE_SAVEPOINT,
    sqlite3.SQLITE_FUNCTION,
    sqlite3.SQLITE_RECURSIVE,
}
TABLE_FUNCTIONS = frozenset({"json_each", "json_tree"})  # built-in list helpers, not anyone's data
ROW_STATEMENTS = re.compile(r"^(select|insert|update|delete|replace|with|values|savepoint|release|rollback to)\b")
DENIED_MESSAGES = ("not authorized", "prohibited", "authorization denied")


class AccessDenied(sqlite3.DatabaseError):
    """Raised when a module's SQL reaches outside its own tables or does more than read and write rows."""


def _authorizer(owned: frozenset[str]):
    """Build the SQLite check that allows only the module's own tables."""

    def check(action: int, arg1: str | None, _arg2: str | None, _db: str | None, _source: str | None) -> int:
        if action in ALWAYS_ALLOWED:
            return sqlite3.SQLITE_OK
        if action in TABLE_ACTIONS and arg1 is not None and arg1.lower() in owned | TABLE_FUNCTIONS:
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    return check


class Rows:
    """The result of a statement: its rows and, after an insert, the new row's id.

    The rows are read straight away and the cursor is let go, so nothing here leads back to the connection.
    """

    __slots__ = ("_rows", "_next", "lastrowid", "rowcount", "description")

    def __init__(self, cursor: sqlite3.Cursor) -> None:
        """Read every row and the statement's facts, keeping no link to the cursor."""
        self._rows = cursor.fetchall() if cursor.description else []
        self._next = 0
        self.lastrowid: int | None = cursor.lastrowid
        self.rowcount: int = cursor.rowcount
        self.description: Any = cursor.description

    def fetchone(self) -> Any:
        """Return the next row, or None."""
        rows = self.fetchmany(1)
        return rows[0] if rows else None

    def fetchmany(self, size: int = 1) -> list:
        """Return up to `size` more rows."""
        rows = self._rows[self._next : self._next + size]
        self._next += len(rows)
        return rows

    def fetchall(self) -> list:
        """Return all remaining rows."""
        return self.fetchmany(len(self._rows))

    def __iter__(self) -> Iterator:
        """Go through the remaining rows one at a time."""
        return iter(self.fetchall())


def _guarded(action: Any) -> Any:
    """Run a database action, turning SQLite's refusals into AccessDenied."""
    try:
        return action()
    except sqlite3.DatabaseError as exc:
        if isinstance(exc, AccessDenied) or not any(m in str(exc).lower() for m in DENIED_MESSAGES):
            raise
        raise AccessDenied(str(exc)) from exc


def _row_statement(sql: str) -> None:
    """Refuse anything but one statement that reads or writes rows (no schema, pragma, vacuum or reindex)."""
    statements = plain_statements(sql)
    if len(statements) != 1 or not ROW_STATEMENTS.match(statements[0]):
        raise AccessDenied(f"a module may run only one statement that reads or writes rows: {sql[:60]!r}")


class ModuleConnection:
    """A module's connection: one statement at a time, rows of its own tables only."""

    __slots__ = ("_conn",)

    def __init__(self, conn: sqlite3.Connection) -> None:
        """Keep the limited SQLite connection, which is never handed out."""
        self._conn = conn

    @property
    def in_transaction(self) -> bool:
        """True while changes are open and not yet committed."""
        return self._conn.in_transaction

    def execute(self, sql: str, parameters: Any = ()) -> Rows:
        """Run one statement that reads or writes the module's own rows."""
        _row_statement(sql)
        return _guarded(lambda: Rows(self._conn.execute(sql, parameters)))

    def executemany(self, sql: str, rows: Any) -> Rows:
        """Run one row statement once for each set of values."""
        _row_statement(sql)
        return _guarded(lambda: Rows(self._conn.executemany(sql, rows)))

    def commit(self) -> None:
        """Save open changes."""
        self._conn.commit()

    def rollback(self) -> None:
        """Throw away open changes."""
        self._conn.rollback()

    def close(self) -> None:
        """Close the connection."""
        self._conn.close()


def module_connection(owned_tables: tuple[str, ...], path: Path | None = None) -> ModuleConnection:
    """Open a connection that can read and write only the given tables and cannot change the schema."""
    return _limit(connect(path), owned_tables)


def _limit(conn: sqlite3.Connection, owned_tables: tuple[str, ...]) -> ModuleConnection:
    """Put SQLite's authorizer on a connection and wrap it so the authorizer can never be removed."""
    conn.set_authorizer(_authorizer(frozenset(t.lower() for t in owned_tables)))
    return ModuleConnection(conn)


def open_module(name: str, root: Path, path: Path | None = None) -> ModuleConnection:
    """Bring a module and everything it depends on up to date, then return the module's limited connection.

    The same connection is migrated and then limited, so an in-memory database keeps its tables.
    """
    declarations = _needed_declarations(name, root / "modules")
    conn = connect(path)
    try:
        for module in build_order(list(declarations.values())):
            found = declarations[module]
            apply_migrations(conn, module, found.folder / "migrations", found.owns_tables)
    except BaseException:
        conn.close()
        raise
    return _limit(conn, declarations[name].owns_tables)


def _needed_declarations(name: str, modules_dir: Path) -> dict:
    """Read the declarations of a module and everything it depends on, and no others."""
    found: dict = {}
    waiting = [name]
    while waiting:
        current = waiting.pop()
        if current not in found:
            found[current] = read_declaration(modules_dir / current)
            waiting.extend(found[current].depends_on)
    return found
