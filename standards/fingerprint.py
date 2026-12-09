"""Fingerprint functions so code copied from the old repos is recognised even with names changed."""

import ast
import hashlib
from pathlib import Path

MIN_STATEMENTS = 3  # tiny functions (one-line helpers) are too generic to fingerprint


class _Blank(ast.NodeTransformer):
    """Replace every name, argument and constant so renamed copies still match."""

    def visit_Name(self, node: ast.Name) -> ast.AST:
        """Blank variable names."""
        return ast.copy_location(ast.Name(id="_", ctx=node.ctx), node)

    def visit_arg(self, node: ast.arg) -> ast.AST:
        """Blank argument names and their type hints."""
        return ast.copy_location(ast.arg(arg="_"), node)

    def visit_Constant(self, node: ast.Constant) -> ast.AST:
        """Blank constants, including docstrings."""
        return ast.copy_location(ast.Constant(value=0), node)


def _body_without_docstring(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[ast.stmt]:
    """Return a function's statements, leaving out its docstring."""
    body = node.body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        body = body[1:]
    return body


def fingerprints(path: Path) -> dict[str, str]:
    """Return {fingerprint: function name} for every non-trivial function in a Python file."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError):
        return {}
    found = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            body = _body_without_docstring(node)
            if len(body) < MIN_STATEMENTS:
                continue
            blanked = [_Blank().visit(ast.parse(ast.unparse(stmt)).body[0]) for stmt in body]
            digest = hashlib.sha256("\n".join(ast.dump(s) for s in blanked).encode()).hexdigest()[:16]
            found[digest] = node.name
    return found
