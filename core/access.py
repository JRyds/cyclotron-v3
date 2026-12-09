"""Database connections for modules that the database itself limits to the module's own tables.

A module never opens the database. It is handed one of these connections, and SQLite refuses any read or
write of another module's tables and any schema change, however the SQL was written.
"""

import sqlite3
from pathlib import Path

from core.db import apply_migrations, connect
from core.order import build_order
from core.registry import read_declaration

TABLE_ACTIONS = {sqlite3.SQLITE_READ, sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE}
ALWAYS_ALLOWED = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_TRANSACTION,
    sqlite3.SQLITE_SAVEPOINT,
    sqlite3.SQLITE_FUNCTION,
    sqlite3.SQLITE_RECURSIVE,
}


TABLE_FUNCTIONS = frozenset({"json_each", "json_tree"})  # built-in list helpers, not anyone's data


class AccessDenied(sqlite3.DatabaseError):
    """Raised when a module's SQL reaches outside its own tables."""


def _authorizer(owned: frozenset[str]):
    """Build the SQLite check that allows only the module's own tables."""

    def check(action: int, arg1: str | None, _arg2: str | None, _db: str | None, _source: str | None) -> int:
        if action in ALWAYS_ALLOWED:
            return sqlite3.SQLITE_OK
        if action in TABLE_ACTIONS and arg1 is not None and arg1.lower() in owned | TABLE_FUNCTIONS:
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    return check


def module_connection(owned_tables: tuple[str, ...], path: Path | None = None) -> sqlite3.Connection:
    """Open a connection that can read and write only the given tables and cannot change the schema."""
    conn = connect(path)
    conn.set_authorizer(_authorizer(frozenset(t.lower() for t in owned_tables)))
    return conn


def open_module(name: str, root: Path, path: Path | None = None) -> sqlite3.Connection:
    """Bring a module and everything it depends on up to date, then return the module's limited connection."""
    declarations = _needed_declarations(name, root / "modules")
    needed = set(declarations)
    setup = connect(path)
    try:
        for module in build_order([declarations[n] for n in needed]):
            apply_migrations(setup, module, declarations[module].folder / "migrations")
    finally:
        setup.close()
    return module_connection(declarations[name].owns_tables, path)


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
