"""S5: each module's schema lives only in its own migrations and every object it creates is declared and prefixed.

Which tables a module may read or write is enforced by the database itself (core/access.py), not by reading code.
"""

import ast
import re
from pathlib import Path

from core.db import MIGRATION_NAME
from core.registry import ModuleDeclaration
from core.sql_text import plain_sql, without_trigger_bodies
from standards.layout_rule import declarations
from standards.repo import parse, python_files
from standards.violation import Violation

CREATED = re.compile(
    r"\bcreate\s+(?:unique\s+)?(?:temp\s+|temporary\s+)?(?:virtual\s+)?(table|view|index|trigger)\s+"
    r"(?:if\s+not\s+exists\s+)?(?:\w+\.)?(\w+)"
)
RENAME = re.compile(r"\balter\s+table\s+\S+\s+rename\s+to\b")
DDL = re.compile(
    r"\bcreate\s+(?:unique\s+|temp\s+|temporary\s+|virtual\s+)*(table|index|view|trigger)\s+(?:if\s+not\s+exists\s+)?"
    r"[\w.]+\s*(\(|as\b|on\b|using\b|after\b|before\b|instead\b)"
    r"|\bdrop\s+(table|index|view|trigger)\s+(if\s+exists\s+)?[\w.]+\s*(;|$)"
    r"|\balter\s+table\s+[\w.]+\s+(add|drop|rename)\b"
)
SQL = re.compile(r"\b(select\s.+\sfrom|insert\s+into|update\s+\w+\s+set|delete\s+from)\b")
CORE_SQL_FILES = ("core/db.py", "core/sql_text.py", "core/access.py")  # the database plumbing itself


def _strings(path: Path) -> list[str]:
    """Return every string in a Python file except docstrings, as plain SQL text."""
    tree = parse(path)
    docstrings = {
        id(n.body[0].value)
        for n in ast.walk(tree)
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        and n.body
        and isinstance(n.body[0], ast.Expr)
        and isinstance(n.body[0].value, ast.Constant)
    }
    return [
        plain_sql(n.value)
        for n in ast.walk(tree)
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings
    ]


def _migration_problems(root: Path, d: ModuleDeclaration) -> tuple[list[str], set[str]]:
    """Return problems in a module's migrations folder and the tables they create."""
    problems, tables = [], set()
    folder = d.folder / "migrations"
    for path in sorted(folder.iterdir()) if folder.is_dir() else []:
        rel = path.relative_to(root)
        if not path.is_file() or not MIGRATION_NAME.match(path.name):
            problems.append(f"{rel} is not a correctly named migration (0001_name.sql)")
            continue
        text = without_trigger_bodies(plain_sql(path.read_text(encoding="utf-8-sig")))
        if RENAME.search(text):
            problems.append(f"{rel} renames a table; create the new table under a declared name instead")
        for kind, name in CREATED.findall(text):
            if not name.startswith(f"{d.name}_"):
                problems.append(f"{rel} creates {kind} {name}; names must start with {d.name}_")
            if kind in ("table", "view"):
                tables.add(name)
    return problems, tables


def _cross_module_references(root: Path, d: ModuleDeclaration, owner: dict[str, str]) -> list[str]:
    """Return migrations that name another module's table: foreign keys, triggers or views across modules."""
    problems = []
    folder = d.folder / "migrations"
    for path in sorted(folder.glob("*.sql")) if folder.is_dir() else []:
        text = plain_sql(path.read_text(encoding="utf-8-sig"))
        for table, module in sorted(owner.items()):
            if module != d.name and re.search(rf"\b{re.escape(table)}\b", text):
                problems.append(
                    f"{path.relative_to(root)} names {module}'s table {table}; modules refer to each other's "
                    "records by id only, with no foreign key, trigger or view across modules"
                )
    return problems


def _module_problems(root: Path, d: ModuleDeclaration, owner: dict[str, str]) -> list[str]:
    """Return every schema rule a single module breaks."""
    problems, created = _migration_problems(root, d)
    problems += _cross_module_references(root, d, owner)
    for path in sorted(d.folder.rglob("migrations")):
        if path.is_dir() and path != d.folder / "migrations":
            problems.append(f"{path.relative_to(root)}: migrations belong only in {d.name}/migrations/")
    for path in python_files(root, f"modules/{d.name}"):
        if any(DDL.search(text) for text in _strings(path)):
            problems.append(f"{path.relative_to(root)} changes the schema outside a migration")
    declared = {t.lower() for t in d.owns_tables}
    problems += [
        f"{d.name} declares table {t}; names must start with {d.name}_"
        for t in sorted(declared)
        if not t.startswith(f"{d.name}_")
    ]
    problems += [f"{d.name} creates undeclared table or view {t}" for t in sorted(created - declared)]
    problems += [f"{d.name} declares {t} but never creates it as a table or view" for t in sorted(declared - created)]
    return problems


def _outside_modules(root: Path) -> list[str]:
    """Return SQL found in core, app or tools, where no feature data may be touched."""
    problems = []
    for folder in ("core", "app", "tools"):
        for path in python_files(root, folder):
            rel = path.relative_to(root)
            if folder == "core" and str(rel) in CORE_SQL_FILES:
                continue
            if any(SQL.search(t) or DDL.search(t) for t in _strings(path)):
                problems.append(f"{rel} holds SQL; only modules touch data, through their own tables")
    return problems


def check_tables(root: Path) -> list[Violation]:
    """S5: schema only in each module's own migrations, every created object declared and prefixed, no SQL elsewhere."""
    decls = declarations(root)[0]
    owner: dict[str, str] = {}
    out = []
    for d in decls:
        for table in d.owns_tables:
            if table in owner:
                out.append(Violation("S5 tables", f"{table} claimed by {owner[table]} and {d.name}"))
            owner[table] = d.name
    for d in decls:
        out.extend(Violation("S5 tables", p) for p in _module_problems(root, d, owner))
    out.extend(Violation("S5 tables", p) for p in _outside_modules(root))
    return out
