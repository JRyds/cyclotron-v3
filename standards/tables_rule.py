"""S5: each module creates exactly its declared tables, only in migrations, and never touches another module's."""

import ast
import re
from pathlib import Path

from standards.declaration import ModuleDeclaration
from standards.layout_rule import declarations
from standards.repo import parse, python_files
from standards.violation import Violation

CREATE = re.compile(
    r"create\s+(?:temp\s+|temporary\s+)?(?:virtual\s+)?table\s+(?:if\s+not\s+exists\s+)?(?:\w+\.)?(\w+)"
)
DDL_IN_CODE = re.compile(r"\b(create|drop|alter)\s+(\w+\s+)*?(table|index|view|trigger)\b")
EXECUTE_CALLS = {"execute", "executemany", "executescript"}
TEXT_SUFFIXES_SKIPPED = {".md", ".pyc"}


def normalise_sql(text: str) -> str:
    """Lower-case SQL and remove quoting and schema prefixes so every way of naming a table looks the same."""
    text = text.lower()
    text = re.sub(r'["`\[\]]', "", text)
    return re.sub(r"\b(main|temp)\.", "", text)


def _string_constants(tree: ast.Module) -> list[str]:
    """Return every string in a file except docstrings."""
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                docstrings.add(id(first.value))
    return [
        n.value
        for n in ast.walk(tree)
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings
    ]


def _non_constant_sql_calls(tree: ast.Module) -> list[int]:
    """Return line numbers of execute calls whose SQL is built at runtime instead of written out in full."""
    constants = {
        t.id
        for n in tree.body
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)
        for t in n.targets
        if isinstance(t, ast.Name)
    }
    lines = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in EXECUTE_CALLS:
            sql = node.args[0] if node.args else None
            plain = isinstance(sql, ast.Constant) and isinstance(sql.value, str)
            named = isinstance(sql, ast.Name) and sql.id in constants
            if not (plain or named):
                lines.append(node.lineno)
    return lines


def _module_texts(root: Path, d: ModuleDeclaration) -> list[tuple[Path, str, bool]]:
    """Return (file, normalised SQL-bearing text, is a migration) for every file a module holds."""
    texts = []
    for path in sorted(p for p in d.folder.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
        if path.suffix in TEXT_SUFFIXES_SKIPPED:
            continue
        if path.suffix == ".py":
            text = "\n".join(_string_constants(parse(path)))
        else:
            text = path.read_text(encoding="utf-8", errors="replace")
        texts.append((path, normalise_sql(text), path.parent.name == "migrations" and path.suffix == ".sql"))
    return texts


def _module_problems(root: Path, d: ModuleDeclaration, owner: dict[str, str]) -> list[str]:
    """Return every table rule a single module breaks."""
    problems = []
    created: set[str] = set()
    for path, text, is_migration in _module_texts(root, d):
        rel = path.relative_to(root)
        if is_migration:
            created.update(CREATE.findall(text))
        elif DDL_IN_CODE.search(text):
            problems.append(f"{rel} creates, drops or alters schema outside a migration")
        for table, module in owner.items():
            if module != d.name and re.search(rf"\b{re.escape(table)}\b", text):
                problems.append(f"{rel} uses {module}'s table {table}")
    for path in python_files(root, f"modules/{d.name}"):
        for line in _non_constant_sql_calls(parse(path)):
            problems.append(f"{path.relative_to(root)}:{line} builds SQL at runtime; write it out in full")
    problems += [
        f"{d.name} table {t} must start with {d.name}_ so it cannot be confused with another module's"
        for t in d.owns_tables
        if not t.startswith(f"{d.name}_")
    ]
    problems += [f"{d.name} creates undeclared table {t}" for t in sorted(created - set(d.owns_tables))]
    problems += [f"{d.name} declares {t} but never creates it" for t in sorted(set(d.owns_tables) - created)]
    return problems


def check_tables(root: Path) -> list[Violation]:
    """S5: tables are declared, created only in their own module's migrations, and used only by that module."""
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
    return out
