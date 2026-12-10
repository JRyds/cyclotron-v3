"""S6: no Python file over 400 lines and no function over 50 lines, anywhere in the repo."""

import ast
from pathlib import Path

from standards.repo import parse, python_files
from standards.violation import Violation

MAX_FILE_LINES = 400
MAX_FUNCTION_LINES = 50


def check_sizes(root: Path) -> list[Violation]:
    """S6: every Python file in the repo, tests included, stays within the size limits."""
    out = []
    for path in python_files(root):
        rel = path.relative_to(root).as_posix()
        if len(path.read_text(encoding="utf-8-sig", errors="replace").splitlines()) > MAX_FILE_LINES:
            out.append(Violation("S6 size", f"{rel} is over {MAX_FILE_LINES} lines"))
        for node in ast.walk(parse(path)):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                length = (node.end_lineno or node.lineno) - node.lineno + 1
                if length > MAX_FUNCTION_LINES:
                    out.append(Violation("S6 size", f"{rel}: {node.name} is {length} lines"))
    return out
