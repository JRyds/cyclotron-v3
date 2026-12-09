"""Fingerprint functions statement by statement, so copied code is recognised even when renamed or partly edited."""

import ast
import copy
import hashlib
from pathlib import Path

MIN_STATEMENTS = 3  # functions with fewer statements are too generic to compare


class _Blank(ast.NodeTransformer):
    """Replace every name, argument and constant, and drop pass, so renamed or padded copies still match."""

    def visit_Name(self, node: ast.Name) -> ast.AST:
        """Blank variable names."""
        return ast.copy_location(ast.Name(id="_", ctx=node.ctx), node)

    def visit_arg(self, node: ast.arg) -> ast.AST:
        """Blank argument names and their type hints."""
        return ast.copy_location(ast.arg(arg="_"), node)

    def visit_Constant(self, node: ast.Constant) -> ast.AST:
        """Blank constants, including docstrings."""
        return ast.copy_location(ast.Constant(value=0), node)

    def visit_Pass(self, node: ast.Pass) -> None:
        """Drop pass statements added only to change a fingerprint."""
        return None


def _statements(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[ast.stmt]:
    """Return every statement inside a function, nested ones included, without its docstring or pass."""
    body = node.body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        body = body[1:]
    found = []
    for stmt in body:
        found.extend(s for s in ast.walk(stmt) if isinstance(s, ast.stmt) and not isinstance(s, ast.Pass))
    return found


MIN_EXPRESSION_NODES = 5  # smaller expressions are too common to say anything about copying


def _hash(node: ast.AST) -> str:
    """Return a short hash of one statement or expression with all names and values blanked."""
    blanked = _Blank().visit(copy.deepcopy(node))
    return hashlib.sha256(_canonical(blanked).encode()).hexdigest()[:12]


def _canonical(node: object) -> str:
    """Describe a syntax tree the same way on every Python version (ast.dump output changes between versions)."""
    if isinstance(node, ast.AST):
        fields = [
            f"{name}={_canonical(value)}"
            for name in node._fields
            if (value := getattr(node, name, None)) is not None and value != []
        ]
        return f"{type(node).__name__}({','.join(fields)})"
    if isinstance(node, list):
        return "[" + ",".join(_canonical(item) for item in node) + "]"
    return repr(node)


def _units(statements: list[ast.stmt]) -> set[str]:
    """Return hashes of every statement and every non-trivial expression, so one edited line changes little."""
    units = {_hash(s) for s in statements}
    for stmt in statements:
        for node in ast.walk(stmt):
            if isinstance(node, ast.expr) and sum(1 for _ in ast.walk(node)) >= MIN_EXPRESSION_NODES:
                units.add(_hash(node))
    return units


def _named_functions(tree: ast.Module) -> list[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]]:
    """Return every function with its qualified name (Class.method), numbering repeats so none overwrite."""
    found: list[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]] = []
    seen: dict[str, int] = {}

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = f"{prefix}{child.name}"
                if not isinstance(child, ast.ClassDef):
                    seen[name] = seen.get(name, 0) + 1
                    found.append((name if seen[name] == 1 else f"{name}#{seen[name]}", child))
                visit(child, name + ".")
            else:
                visit(child, prefix)

    visit(tree, "")
    return found


def _read(path: Path) -> ast.Module | None:
    """Parse a file, or return None if it is not valid Python."""
    try:
        return ast.parse(path.read_text(encoding="utf-8-sig"))
    except (SyntaxError, UnicodeDecodeError):
        return None


def function_fingerprints(path: Path) -> dict[str, list[str]]:
    """Return {qualified function name: unit hashes} for every non-trivial function in a Python file."""
    tree = _read(path)
    found = {}
    for name, node in _named_functions(tree) if tree else []:
        statements = _statements(node)
        if len(statements) >= MIN_STATEMENTS:
            found[name] = sorted(_units(statements))
    return found


def file_units(path: Path) -> set[str]:
    """Return the unit hashes of a whole file, functions and top-level code together, to catch split-up copies."""
    tree = _read(path)
    if tree is None:
        return set()
    statements = [s for s in ast.walk(tree) if isinstance(s, ast.stmt) and not isinstance(s, ast.Pass)]
    statements = [
        s
        for s in statements
        if not isinstance(s, (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
    ]
    return _units(statements)


def is_copy(new: list[str], old: list[str], common: set[str], share: float = 0.6, least: int = MIN_STATEMENTS) -> bool:
    """Return True if a new function shares at least `share` of an old function's distinctive statements."""
    old_distinct = set(old) - common
    shared = set(new) & old_distinct
    return len(shared) >= least and len(shared) >= share * len(old_distinct)
