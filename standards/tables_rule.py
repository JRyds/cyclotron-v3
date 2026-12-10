"""S5: each module's schema lives only in its own migrations and every object it creates is declared and prefixed.

Which tables a module may read or write is enforced by the database itself (core/access.py), not by reading code.
"""

import ast
import re
from pathlib import Path

from core.db import MIGRATION_NAME, TRANSACTION_CONTROL
from core.registry import ModuleDeclaration
from core.sql_text import plain_sql, plain_statements, table_references
from standards.layout_rule import declarations
from standards.repo import ROOT_FILES, parse, python_files
from standards.violation import Violation

CREATED = re.compile(
    r"\bcreate\s+(?:unique\s+)?(?:temp\s+|temporary\s+)?(?:virtual\s+)?(table|view|index|trigger)\s+"
    r"(?:if\s+not\s+exists\s+)?(?:\w+\.)?(\w+)"
)
RENAME = re.compile(r"\balter\s+table\s+\S+\s+rename\s+to\b")
DDL = re.compile(
    r"\b(create|drop)\s+(?:unique\s+|temp\s+|temporary\s+|virtual\s+)*(table|index|view|trigger)\b"
    r"|\balter\s+table\b"
)
# SQL words as SQL is written, in capitals. Outside modules no string may hold one, however the string is built
# (joined, formatted or filled in later), since the pieces of SQL are themselves strings.
SQL_WORDS = re.compile(
    r"^\s*(SELECT|INSERT|UPDATE|REPLACE|CREATE|DROP|ALTER|PRAGMA|ATTACH|VACUUM|FROM|INTO|WHERE)\s*$"
    r"|\bSELECT\s+(\*|DISTINCT\b)|\b(SELECT|INSERT|UPDATE|DELETE|REPLACE)\b.*\b(FROM|INTO|SET|WHERE)\b"
    r"|\b(CREATE|DROP|ALTER)\s+(TEMP\s+|UNIQUE\s+)?(TABLE|INDEX|VIEW|TRIGGER)\b",
    re.DOTALL,
)  # a SQL keyword alone, or SQL-shaped text; a web method, a heading or a button label is not
SQL = re.compile(
    r"\b(select\s.+\sfrom|insert\s+(or\s+\w+\s+)?into|replace\s+into|update\s+(or\s+\w+\s+)?\w+\s+set|delete\s+from)\b"
)
CORE_SQL_FILES = ("core/db.py", "core/sql_text.py", "core/access.py")  # the database plumbing itself


def _joined(node: ast.expr) -> str | None:
    """Return the text a string expression builds: a literal, an f-string or literals joined with +, else None.

    The parts an f-string fills in at run time are shown as x, so f"CREATE TABLE {name} (...)" still reads as SQL.
    """
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(_filled(v) for v in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _joined(node.left), _joined(node.right)
        return left + right if left is not None and right is not None else None
    return None


def _filled(part: ast.expr) -> str:
    """Return the text one part of an f-string gives: its literal text, a literal filled in, or x."""
    if isinstance(part, ast.Constant):
        return str(part.value)
    if isinstance(part, ast.FormattedValue) and isinstance(part.value, ast.Constant):
        return str(part.value.value)
    return " x "


def _raw_strings(path: Path) -> list[str]:
    """Return every literal string in a Python file, docstrings and f-string pieces included, as written."""
    return [n.value for n in ast.walk(parse(path)) if isinstance(n, ast.Constant) and isinstance(n.value, str)]


def _strings(path: Path) -> list[str]:
    """Return every string a Python file builds, except docstrings, as plain SQL text.

    Literals, f-strings and literals joined with + are all read, the joined text as well as each part.
    """
    tree = parse(path)
    docstrings = {
        id(n.body[0].value)
        for n in ast.walk(tree)
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        and n.body
        and isinstance(n.body[0], ast.Expr)
        and isinstance(n.body[0].value, ast.Constant)
    }
    found = []
    for node in ast.walk(tree):
        text = _joined(node) if isinstance(node, (ast.Constant, ast.JoinedStr, ast.BinOp)) else None
        if text is not None and id(node) not in docstrings:
            found.append(plain_sql(text))
    return found


def _migration_problems(root: Path, d: ModuleDeclaration) -> tuple[list[str], set[str]]:
    """Return problems in a module's migrations folder and the tables they create."""
    problems, tables, numbers = [], set(), []
    folder = d.folder / "migrations"
    for path in sorted(folder.iterdir()) if folder.is_dir() else []:
        rel = path.relative_to(root).as_posix()
        match = MIGRATION_NAME.match(path.name)
        if not path.is_file() or not match:
            problems.append(f"{rel} is not a correctly named migration (0001_name.sql)")
            continue
        numbers.append(int(match.group(1)))
        statements = plain_statements(path.read_text(encoding="utf-8-sig"))
        if any(TRANSACTION_CONTROL.match(st) for st in statements):
            problems.append(f"{rel} controls transactions itself; each migration already runs in one transaction")
        text = " ; ".join(statements)
        if RENAME.search(text):
            problems.append(f"{rel} renames a table; create the new table under a declared name instead")
        for kind, name in CREATED.findall(text):
            if not name.startswith(f"{d.name}_"):
                problems.append(f"{rel} creates {kind} {name}; names must start with {d.name}_")
            if kind in ("table", "view"):
                tables.add(name)
    if numbers != list(range(1, len(numbers) + 1)):
        problems.append(f"{d.name} migrations are numbered {numbers}; they must run 1, 2, 3 ... with no gap or repeat")
    return problems, tables


def _cross_module_references(root: Path, d: ModuleDeclaration, owner: dict[str, str]) -> list[str]:
    """Return migrations that name another module's table: foreign keys, triggers or views across modules."""
    problems = []
    folder = d.folder / "migrations"
    for path in sorted(folder.glob("*.sql")) if folder.is_dir() else []:
        named = table_references(plain_sql(path.read_text(encoding="utf-8-sig")))
        for table, module in sorted(owner.items()):
            if module != d.name and table in named:
                rel = path.relative_to(root).as_posix()
                problems.append(
                    f"{rel} names {module}'s table {table}; modules refer to each other's "
                    "records by id only, with no foreign key, trigger or view across modules"
                )
    return problems


def _module_problems(root: Path, d: ModuleDeclaration, owner: dict[str, str]) -> list[str]:
    """Return every schema rule a single module breaks."""
    problems, created = _migration_problems(root, d)
    problems += _cross_module_references(root, d, owner)
    for path in sorted(d.folder.rglob("migrations")):
        if path.is_dir() and path != d.folder / "migrations":
            problems.append(f"{path.relative_to(root).as_posix()}: migrations belong only in {d.name}/migrations/")
    for path in python_files(root, f"modules/{d.name}"):
        if any(DDL.search(text) for text in _strings(path)):
            problems.append(f"{path.relative_to(root).as_posix()} changes the schema outside a migration")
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
    """Return SQL found in core, app, tools or the root conftest.py, where no feature data may be touched."""
    problems = []
    root_files = [root / name for name in ROOT_FILES if (root / name).is_file()]
    for folder in ("core", "app", "tools", None):
        for path in python_files(root, folder) if folder else root_files:
            rel = path.relative_to(root).as_posix()
            if folder == "core" and rel in CORE_SQL_FILES:
                continue
            if any(SQL.search(t) or DDL.search(t) for t in _strings(path)) or any(
                SQL_WORDS.search(t) for t in _raw_strings(path)
            ):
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
